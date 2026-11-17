from datetime import date, timedelta
from django.db.models import Count, Sum, Q
from django.utils import timezone
from dateutil.relativedelta import relativedelta
from rooms.models import Building, Room, Bed
from maintenance.models import DamageReport
from billing.models import InvoiceMeta
from attendance.models import AttendanceSession
from .models import AnalyticsSetting


def calculate_analytics_summary(
    user_can_view_revenue=True,
    user_can_view_occupancy=True,
    user_can_view_maintenance=True,
    user_can_view_attendance=True,
):
    """
    Menghitung agregasi data analytics di server sesuai PRD Bab 5 & Bab 21.2.
    Gedung tersembunyi (visible=False) tidak dihitung (Aturan B8).
    Menyesuaikan visualisasi dan data menurut hak akses role masing-masing.
    """
    setting = AnalyticsSetting.get_settings()
    today = timezone.localdate()

    # Inisialisasi nilai awal
    occupancy_pct = None
    kamar_tersedia = None
    tersedia_pct = None
    kamar_terisi = None
    terisi_pct = None
    kamar_hold = None
    hold_pct = None
    exec_rooms = 0
    std_rooms = 0
    room_status_dict = {}
    room_types_dict = {}
    building_occupancy = []

    kamar_rusak = None
    rusak_pct = None
    repair_completed_pct = None
    damages_per_building = []
    monthly_damage_trend = []

    invoice_paid_pct = None
    revenue_this_month = None
    monthly_revenue_trend = []

    attendance_14_days = []
    shifts_summary = {}

    visible_buildings = Building.objects.filter(visible=True, is_asrama=True)
    visible_rooms = Room.objects.filter(building__visible=True, building__is_asrama=True)
    visible_beds = Bed.objects.filter(room__building__visible=True, room__building__is_asrama=True)

    # 1. Filter Kamar & Bed pada Gedung Visible (Jika diizinkan Okupansi)
    if user_can_view_occupancy:
        total_rooms = visible_rooms.count()
        total_beds = visible_beds.count()
        occupied_beds = visible_beds.filter(is_occupied=True).count()
        
        room_status_counts = visible_rooms.values('status').annotate(count=Count('id'))
        status_map = {item['status']: item['count'] for item in room_status_counts}
        
        kamar_tersedia = status_map.get(Room.STATUS_TERSEDIA, 0)
        kamar_terisi = status_map.get(Room.STATUS_TERISI, 0)
        kamar_rusak_val = status_map.get(Room.STATUS_RUSAK, 0)
        kamar_hold = status_map.get(Room.STATUS_HOLD, 0)

        occupancy_pct = round((occupied_beds / total_beds * 100), 1) if total_beds > 0 else 0
        tersedia_pct = round((kamar_tersedia / total_rooms * 100), 1) if total_rooms > 0 else 0
        terisi_pct = round((kamar_terisi / total_rooms * 100), 1) if total_rooms > 0 else 0
        hold_pct = round((kamar_hold / total_rooms * 100), 1) if total_rooms > 0 else 0

        exec_rooms = visible_rooms.filter(building__room_type=Building.TYPE_EXECUTIVE).count()
        std_rooms = visible_rooms.filter(building__room_type=Building.TYPE_STANDARD).count()

        room_status_dict = {
            'tersedia': kamar_tersedia,
            'terisi': kamar_terisi,
            'rusak': kamar_rusak_val,
            'hold': kamar_hold,
        }
        room_types_dict = {
            'Executive': exec_rooms,
            'Standard': std_rooms,
        }

        for b in visible_buildings:
            b_beds = Bed.objects.filter(room__building=b)
            b_total_beds = b_beds.count()
            b_occ_beds = b_beds.filter(is_occupied=True).count()
            b_pct = round((b_occ_beds / b_total_beds * 100), 1) if b_total_beds > 0 else 0
            building_occupancy.append({
                'building': b.name,
                'room_type': b.room_type,
                'total_rooms': b.rooms.count(),
                'total_beds': b_total_beds,
                'occupied_beds': b_occ_beds,
                'occupancy_pct': b_pct
            })

    # 2. Status Pemeliharaan & Kerusakan (Jika diizinkan Pemeliharaan)
    if user_can_view_maintenance:
        total_rooms = visible_rooms.count()
        room_status_counts = visible_rooms.values('status').annotate(count=Count('id'))
        status_map = {item['status']: item['count'] for item in room_status_counts}
        kamar_rusak = status_map.get(Room.STATUS_RUSAK, 0)
        rusak_pct = round((kamar_rusak / total_rooms * 100), 1) if total_rooms > 0 else 0

        total_damages = DamageReport.objects.count()
        completed_damages = DamageReport.objects.filter(progress=DamageReport.PROGRESS_SELESAI).count()
        repair_completed_pct = round((completed_damages / total_damages * 100), 1) if total_damages > 0 else 0

        for b in visible_buildings:
            cnt = DamageReport.objects.filter(room__building=b).count()
            damages_per_building.append({'building': b.name, 'count': cnt})

    # 3. Invoice & Keuangan (Jika diizinkan Keuangan)
    invoices_qs = InvoiceMeta.objects.filter(deleted_at__isnull=True)
    if user_can_view_revenue:
        total_invoices = invoices_qs.count()
        paid_invoices = invoices_qs.filter(paid_status=InvoiceMeta.PAID_LUNAS).count()
        invoice_paid_pct = round((paid_invoices / total_invoices * 100), 1) if total_invoices > 0 else 0

        first_day_this_month = today.replace(day=1)
        revenue_this_month = invoices_qs.filter(
            paid_status=InvoiceMeta.PAID_LUNAS,
            paid_at__date__gte=first_day_this_month
        ).aggregate(total=Sum('total_due'))['total'] or 0

    # 4. Tren Bulanan sesuai trend_range (3, 6, 12 bulan)
    months_range = setting.trend_range
    if user_can_view_maintenance or user_can_view_revenue:
        for i in range(months_range - 1, -1, -1):
            target_month_date = today - relativedelta(months=i)
            m_start = target_month_date.replace(day=1)
            next_month = m_start + relativedelta(months=1)
            m_end = next_month - timedelta(days=1)
            month_label = m_start.strftime('%b %Y')

            # Tren Kerusakan
            if user_can_view_maintenance:
                reported = DamageReport.objects.filter(reported_at__date__gte=m_start, reported_at__date__lte=m_end).count()
                repaired = DamageReport.objects.filter(completed_at__date__gte=m_start, completed_at__date__lte=m_end).count()
                monthly_damage_trend.append({
                    'month': month_label,
                    'reported': reported,
                    'completed': repaired
                })

            # Tren Pendapatan
            if user_can_view_revenue:
                rev_paid = invoices_qs.filter(
                    paid_status=InvoiceMeta.PAID_LUNAS,
                    paid_at__date__gte=m_start,
                    paid_at__date__lte=m_end
                ).aggregate(total=Sum('total_due'))['total'] or 0

                rev_unpaid = invoices_qs.filter(
                    paid_status=InvoiceMeta.PAID_BELUM,
                    created_at__date__gte=m_start,
                    created_at__date__lte=m_end
                ).aggregate(total=Sum('total_due'))['total'] or 0

                monthly_revenue_trend.append({
                    'month': month_label,
                    'paid': float(rev_paid),
                    'unpaid': float(rev_unpaid)
                })

    # 5. Kehadiran 14 Hari Terakhir (Jika diizinkan Presensi)
    if user_can_view_attendance:
        past_14_days = [today - timedelta(days=d) for d in range(13, -1, -1)]
        for d in past_14_days:
            cnt = AttendanceSession.objects.filter(work_date=d).count()
            attendance_14_days.append({
                'date': d.strftime('%d/%m'),
                'count': cnt
            })

        shift_counts = AttendanceSession.objects.filter(
            work_date__gte=today - timedelta(days=14)
        ).values('shift').annotate(count=Count('id'))
        shifts_summary = {s['shift']: s['count'] for s in shift_counts}

    return {
        'cards': {
            'occupancy_pct': occupancy_pct,
            'target_occupancy': setting.target_occupancy if user_can_view_occupancy else None,
            'kamar_tersedia': kamar_tersedia,
            'tersedia_pct': tersedia_pct,
            'kamar_terisi': kamar_terisi,
            'terisi_pct': terisi_pct,
            'kamar_hold': kamar_hold,
            'hold_pct': hold_pct,
            'kamar_rusak': kamar_rusak,
            'rusak_pct': rusak_pct,
            'repair_completed_pct': repair_completed_pct,
            'invoice_paid_pct': invoice_paid_pct,
            'revenue_this_month': float(revenue_this_month) if user_can_view_revenue and revenue_this_month is not None else None,
            'target_revenue': float(setting.target_revenue) if user_can_view_revenue else None,
        },
        'proportions': {
            'room_status': room_status_dict,
            'room_types': room_types_dict,
            'damages_per_building': damages_per_building,
        },
        'building_occupancy': building_occupancy,
        'trends': {
            'trend_range': months_range,
            'damages': monthly_damage_trend,
            'revenue': monthly_revenue_trend,
            'attendance_14_days': attendance_14_days,
            'shifts': shifts_summary,
        },
        'permissions': {
            'occupancy': user_can_view_occupancy,
            'maintenance': user_can_view_maintenance,
            'revenue': user_can_view_revenue,
            'attendance': user_can_view_attendance,
        },
        'revenue_allowed': user_can_view_revenue,
        'target_occupancy': setting.target_occupancy,
        'target_revenue': float(setting.target_revenue),
    }
