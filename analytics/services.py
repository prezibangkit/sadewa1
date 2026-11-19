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

    visible_buildings = list(Building.objects.filter(visible=True, is_asrama=True))

    total_rooms = 0
    status_map = {}
    room_counts_by_bldg = {}
    exec_rooms = 0
    std_rooms = 0

    if user_can_view_occupancy or user_can_view_maintenance:
        room_agg = (
            Room.objects.filter(building__visible=True, building__is_asrama=True)
            .values('building_id', 'building__room_type', 'status')
            .annotate(count=Count('id'))
        )
        for item in room_agg:
            cnt = item['count']
            st = item['status']
            b_id = item['building_id']
            r_type = item['building__room_type']
            total_rooms += cnt
            status_map[st] = status_map.get(st, 0) + cnt
            room_counts_by_bldg[b_id] = room_counts_by_bldg.get(b_id, 0) + cnt
            if r_type == Building.TYPE_EXECUTIVE:
                exec_rooms += cnt
            elif r_type == Building.TYPE_STANDARD:
                std_rooms += cnt

    # 1. Filter Kamar & Bed pada Gedung Visible (Jika diizinkan Okupansi)
    if user_can_view_occupancy:
        bed_agg = (
            Bed.objects.filter(room__building__visible=True, room__building__is_asrama=True)
            .values('room__building_id', 'is_occupied')
            .annotate(count=Count('id'))
        )
        total_beds = 0
        occupied_beds = 0
        bed_counts_by_bldg = {}
        for item in bed_agg:
            b_id = item['room__building_id']
            cnt = item['count']
            occ = item['is_occupied']
            total_beds += cnt
            b_entry = bed_counts_by_bldg.setdefault(b_id, {'total': 0, 'occupied': 0})
            b_entry['total'] += cnt
            if occ:
                occupied_beds += cnt
                b_entry['occupied'] += cnt

        kamar_tersedia = status_map.get(Room.STATUS_TERSEDIA, 0)
        kamar_terisi = status_map.get(Room.STATUS_TERISI, 0)
        kamar_rusak_val = status_map.get(Room.STATUS_RUSAK, 0)
        kamar_hold = status_map.get(Room.STATUS_HOLD, 0)

        occupancy_pct = round((occupied_beds / total_beds * 100), 1) if total_beds > 0 else 0
        tersedia_pct = round((kamar_tersedia / total_rooms * 100), 1) if total_rooms > 0 else 0
        terisi_pct = round((kamar_terisi / total_rooms * 100), 1) if total_rooms > 0 else 0
        hold_pct = round((kamar_hold / total_rooms * 100), 1) if total_rooms > 0 else 0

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
            b_beds_info = bed_counts_by_bldg.get(b.id, {'total': 0, 'occupied': 0})
            b_total_beds = b_beds_info['total']
            b_occ_beds = b_beds_info['occupied']
            b_pct = round((b_occ_beds / b_total_beds * 100), 1) if b_total_beds > 0 else 0
            building_occupancy.append({
                'building': b.name,
                'room_type': b.room_type,
                'total_rooms': room_counts_by_bldg.get(b.id, 0),
                'total_beds': b_total_beds,
                'occupied_beds': b_occ_beds,
                'occupancy_pct': b_pct
            })

    # 2. Status Pemeliharaan & Kerusakan (Jika diizinkan Pemeliharaan)
    if user_can_view_maintenance:
        kamar_rusak = status_map.get(Room.STATUS_RUSAK, 0)
        rusak_pct = round((kamar_rusak / total_rooms * 100), 1) if total_rooms > 0 else 0

        dmg_totals = DamageReport.objects.aggregate(
            total=Count('id'),
            completed=Count('id', filter=Q(progress=DamageReport.PROGRESS_SELESAI)),
        )
        total_damages = dmg_totals['total'] or 0
        completed_damages = dmg_totals['completed'] or 0
        repair_completed_pct = round((completed_damages / total_damages * 100), 1) if total_damages > 0 else 0

        dmg_by_bldg = dict(
            DamageReport.objects.filter(room__building__visible=True, room__building__is_asrama=True)
            .values_list('room__building_id')
            .annotate(cnt=Count('id'))
        )
        for b in visible_buildings:
            damages_per_building.append({'building': b.name, 'count': dmg_by_bldg.get(b.id, 0)})

    # 3. Invoice & Keuangan (Jika diizinkan Keuangan)
    invoices_qs = InvoiceMeta.objects.filter(deleted_at__isnull=True)
    if user_can_view_revenue:
        first_day_this_month = today.replace(day=1)
        inv_totals = invoices_qs.aggregate(
            total_invoices=Count('id'),
            paid_invoices=Count('id', filter=Q(paid_status=InvoiceMeta.PAID_LUNAS)),
            revenue_this_month=Sum(
                'total_due',
                filter=Q(paid_status=InvoiceMeta.PAID_LUNAS, paid_at__date__gte=first_day_this_month),
            ),
        )
        total_invoices = inv_totals['total_invoices'] or 0
        paid_invoices = inv_totals['paid_invoices'] or 0
        invoice_paid_pct = round((paid_invoices / total_invoices * 100), 1) if total_invoices > 0 else 0
        revenue_this_month = inv_totals['revenue_this_month'] or 0

    # 4. Tren Bulanan sesuai trend_range (3, 6, 12 bulan) dalam 1 query agregasi per tabel
    months_range = setting.trend_range
    if user_can_view_maintenance or user_can_view_revenue:
        month_windows = []
        for i in range(months_range - 1, -1, -1):
            target_month_date = today - relativedelta(months=i)
            m_start = target_month_date.replace(day=1)
            next_month = m_start + relativedelta(months=1)
            m_end = next_month - timedelta(days=1)
            month_windows.append((i, m_start, m_end, m_start.strftime('%b %Y')))

        if user_can_view_maintenance and month_windows:
            dmg_agg_kwargs = {}
            for idx, m_start, m_end, _ in month_windows:
                dmg_agg_kwargs[f'rep_{idx}'] = Count('id', filter=Q(reported_at__date__gte=m_start, reported_at__date__lte=m_end))
                dmg_agg_kwargs[f'cmp_{idx}'] = Count('id', filter=Q(completed_at__date__gte=m_start, completed_at__date__lte=m_end))
            dmg_trend_res = DamageReport.objects.aggregate(**dmg_agg_kwargs)
            for idx, _, _, month_label in month_windows:
                monthly_damage_trend.append({
                    'month': month_label,
                    'reported': dmg_trend_res.get(f'rep_{idx}') or 0,
                    'completed': dmg_trend_res.get(f'cmp_{idx}') or 0,
                })

        if user_can_view_revenue and month_windows:
            rev_agg_kwargs = {}
            for idx, m_start, m_end, _ in month_windows:
                rev_agg_kwargs[f'paid_{idx}'] = Sum(
                    'total_due',
                    filter=Q(paid_status=InvoiceMeta.PAID_LUNAS, paid_at__date__gte=m_start, paid_at__date__lte=m_end),
                )
                rev_agg_kwargs[f'unpaid_{idx}'] = Sum(
                    'total_due',
                    filter=Q(paid_status=InvoiceMeta.PAID_BELUM, created_at__date__gte=m_start, created_at__date__lte=m_end),
                )
            rev_trend_res = invoices_qs.aggregate(**rev_agg_kwargs)
            for idx, _, _, month_label in month_windows:
                monthly_revenue_trend.append({
                    'month': month_label,
                    'paid': float(rev_trend_res.get(f'paid_{idx}') or 0),
                    'unpaid': float(rev_trend_res.get(f'unpaid_{idx}') or 0),
                })

    # 5. Kehadiran 14 Hari Terakhir (Jika diizinkan Presensi)
    if user_can_view_attendance:
        past_14_days = [today - timedelta(days=d) for d in range(13, -1, -1)]
        att_by_date = dict(
            AttendanceSession.objects.filter(work_date__gte=past_14_days[0], work_date__lte=past_14_days[-1])
            .values_list('work_date')
            .annotate(cnt=Count('id'))
        )
        for d in past_14_days:
            attendance_14_days.append({
                'date': d.strftime('%d/%m'),
                'count': att_by_date.get(d, 0)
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
