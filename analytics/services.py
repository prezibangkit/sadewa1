from datetime import date, datetime, timedelta
from django.db.models import Count, Sum, Q
from django.utils import timezone
from dateutil.relativedelta import relativedelta
from rooms.models import Building, Room, Bed, RoomHold
from bookings.models import Reservation, BookingRequest, ActualCheckout
from maintenance.models import DamageReport
from billing.models import InvoiceMeta
from attendance.models import AttendanceSession
from .models import AnalyticsSetting

INDONESIAN_DAYS = [
    'Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu'
]

INDONESIAN_MONTHS_SHORT = [
    '', 'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun',
    'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'
]

MAX_OCCUPANCY_RANGE_DAYS = 731


def _parse_single_date(val, field_label):
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    if not s:
        return None
    try:
        return datetime.strptime(s, '%Y-%m-%d').date()
    except ValueError:
        raise ValueError(f"Format {field_label} tidak valid. Gunakan format YYYY-MM-DD.")


def parse_occupancy_date_range(start_date=None, end_date=None):
    """
    Memvalidasi dan menormalisasi rentang tanggal filter okupansi.
    Mengembalikan tuple: (start_date, end_date, is_filtered).
    """
    s_date = _parse_single_date(start_date, "tanggal mulai")
    e_date = _parse_single_date(end_date, "tanggal selesai")

    if s_date is None and e_date is None:
        return None, None, False

    if s_date is not None and e_date is None:
        e_date = s_date
    elif e_date is not None and s_date is None:
        s_date = e_date

    if s_date > e_date:
        raise ValueError("Tanggal mulai tidak boleh lebih besar dari tanggal selesai.")

    num_days = (e_date - s_date).days + 1
    if num_days > MAX_OCCUPANCY_RANGE_DAYS:
        raise ValueError(f"Rentang periode maksimal {MAX_OCCUPANCY_RANGE_DAYS} hari (2 tahun).")

    return s_date, e_date, True


def _format_num(val):
    """Mengubah float bulat (mis. 12.0) menjadi int (12) agar tampil rapi."""
    if isinstance(val, float) and val.is_integer():
        return int(val)
    return val


def _format_room_bed_label(room_key, building_name, room_number, bed_code):
    bldg = (building_name or '').strip()
    rm = (room_number or room_key or '').strip()
    if bldg and rm.startswith(bldg + '-'):
        base = rm
    elif bldg and rm:
        base = f"{bldg}-{rm}"
    else:
        base = room_key or rm or bldg or '-'
    bed = (bed_code or '').strip()
    if bed:
        return f"{base} Bed {bed}"
    return base


def _compute_period_occupancy_matrix(
    buildings,
    start_date,
    end_date,
    target_occupancy,
    today,
    include_details=False,
):
    """
    Menghitung matriks okupansi bed & kamar harian pada rentang [start_date, end_date] (inklusif).
    Sumber data:
    1. Reservation (status selain Batal & Menunggu; termasuk Sudah Dikonfirmasi, Selesai, Check Out Dipercepat).
    2. ActualCheckout tanpa reservation (data checkout historis/manual yang reservasinya terhapus).
    3. Bed.is_occupied=True pada tanggal hari ini (untuk hunian manual tanpa reservasi aktif).
    """
    building_ids = [b.id for b in buildings]
    building_map = {b.id: b for b in buildings}
    num_days = (end_date - start_date).days + 1
    date_list = [start_date + timedelta(days=i) for i in range(num_days)]

    rooms = list(
        Room.objects.filter(building_id__in=building_ids)
        .select_related('building')
        .order_by('building__order', 'building__name', 'number')
    )
    beds = list(
        Bed.objects.filter(room__building_id__in=building_ids)
        .select_related('room', 'room__building')
        .order_by('room__building__order', 'room__building__name', 'room__number', 'code')
    )

    room_info = {}
    rooms_by_bldg = {b_id: 0 for b_id in building_ids}
    rusak_room_ids = set()
    exec_rooms = 0
    std_rooms = 0

    for rm in rooms:
        b_type = rm.building.room_type
        room_info[rm.id] = {
            'building_id': rm.building_id,
            'room_type': b_type,
            'status': rm.status,
            'key': rm.key,
        }
        rooms_by_bldg[rm.building_id] = rooms_by_bldg.get(rm.building_id, 0) + 1
        if rm.status == Room.STATUS_RUSAK:
            rusak_room_ids.add(rm.id)
        if b_type == Building.TYPE_EXECUTIVE:
            exec_rooms += 1
        elif b_type == Building.TYPE_STANDARD:
            std_rooms += 1

    bed_info = {}
    beds_by_bldg = {b_id: 0 for b_id in building_ids}
    exec_total_beds = 0
    std_total_beds = 0

    for bed in beds:
        b_id = bed.room.building_id
        b_type = bed.room.building.room_type
        bed_info[bed.id] = {
            'room_id': bed.room_id,
            'building_id': b_id,
            'building_name': bed.room.building.name,
            'room_key': bed.room.key,
            'room_number': bed.room.number,
            'bed_code': bed.code,
            'room_type': b_type,
            'is_occupied': bed.is_occupied,
            'current_occupant': bed.current_occupant,
        }
        beds_by_bldg[b_id] = beds_by_bldg.get(b_id, 0) + 1
        if b_type == Building.TYPE_EXECUTIVE:
            exec_total_beds += 1
        elif b_type == Building.TYPE_STANDARD:
            std_total_beds += 1

    total_rooms = len(rooms)
    total_beds = len(beds)

    # Set bed terisi dan kamar terisi per tanggal
    occupied_beds_by_date = {d: set() for d in date_list}
    occupied_rooms_by_date = {d: set() for d in date_list}
    stays_per_bldg = {b_id: 0 for b_id in building_ids}
    stay_details = []
    seen_stay_signatures = set()

    # 1. Data Reservasi (Sumber utama periode historis, saat ini, dan mendatang)
    rsv_qs = (
        Reservation.objects.filter(
            room__building_id__in=building_ids,
            check_in__lte=end_date,
            check_out__gt=start_date,
        )
        .exclude(status__in=[BookingRequest.STATUS_BATAL, BookingRequest.STATUS_MENUNGGU])
        .select_related('room', 'room__building', 'bed')
        .order_by('check_in', 'room__building__order', 'room__number', 'bed__code')
    )
    reservations = list(rsv_qs)

    # Ambil waktu checkout aktual jika ada reservasi Check Out Dipercepat
    early_co_ids = [
        r.id for r in reservations
        if r.status == BookingRequest.STATUS_CHECKOUT_CEPAT
    ]
    early_co_map = {}
    if early_co_ids:
        for aco in ActualCheckout.objects.filter(reservation_id__in=early_co_ids).order_by('actual_checkout_at'):
            if aco.reservation_id not in early_co_map and aco.actual_checkout_at:
                early_co_map[aco.reservation_id] = timezone.localtime(aco.actual_checkout_at).date()

    next_after_end = end_date + timedelta(days=1)

    for rsv in reservations:
        if rsv.bed_id not in bed_info:
            continue
        eff_in = rsv.check_in
        eff_out = rsv.check_out
        if rsv.id in early_co_map:
            early_date = early_co_map[rsv.id]
            if early_date < eff_out:
                eff_out = max(eff_in + timedelta(days=1), early_date)
        if eff_out <= eff_in:
            eff_out = eff_in + timedelta(days=1)

        ov_start = max(eff_in, start_date)
        ov_end_excl = min(eff_out, next_after_end)
        if ov_start >= ov_end_excl:
            continue

        b_info = bed_info[rsv.bed_id]
        cur = ov_start
        nights_in_period = 0
        while cur < ov_end_excl:
            occupied_beds_by_date[cur].add(rsv.bed_id)
            occupied_rooms_by_date[cur].add(b_info['room_id'])
            nights_in_period += 1
            cur += timedelta(days=1)

        stays_per_bldg[b_info['building_id']] = stays_per_bldg.get(b_info['building_id'], 0) + 1
        seen_stay_signatures.add((rsv.bed_id, eff_in, eff_out))

        if include_details:
            stay_details.append({
                'code': rsv.code or '-',
                'guest_name': (rsv.guest_name or '-').strip(),
                'institution': (rsv.institution or '-').strip() or '-',
                'training_name': (rsv.training_name or '-').strip() or '-',
                'building': b_info['building_name'],
                'room_bed': _format_room_bed_label(
                    b_info['room_key'], b_info['building_name'], b_info['room_number'], b_info['bed_code']
                ),
                'room_type': b_info['room_type'],
                'check_in': eff_in.strftime('%d/%m/%Y'),
                'check_out': eff_out.strftime('%d/%m/%Y'),
                'check_in_iso': eff_in.isoformat(),
                'nights_in_period': nights_in_period,
                'status': rsv.status or 'Sudah Dikonfirmasi',
                'source': rsv.source or 'Internal',
            })

    # 2. Data ActualCheckout tanpa Reservation (agar data historis yang reservasinya terhapus tetap akurat)
    orphan_checkouts = (
        ActualCheckout.objects.filter(
            reservation__isnull=True,
            room__building_id__in=building_ids,
            check_in__lte=end_date,
            scheduled_checkout__gt=start_date,
        )
        .select_related('room', 'room__building', 'bed')
        .order_by('check_in', 'room__building__order', 'room__number')
    )
    for aco in orphan_checkouts:
        if aco.bed_id not in bed_info:
            continue
        eff_in = aco.check_in
        eff_out = aco.scheduled_checkout
        if aco.actual_checkout_at:
            actual_d = timezone.localtime(aco.actual_checkout_at).date()
            if actual_d < eff_out:
                eff_out = max(eff_in + timedelta(days=1), actual_d)
        if eff_out <= eff_in:
            eff_out = eff_in + timedelta(days=1)

        if (aco.bed_id, eff_in, eff_out) in seen_stay_signatures:
            continue

        ov_start = max(eff_in, start_date)
        ov_end_excl = min(eff_out, next_after_end)
        if ov_start >= ov_end_excl:
            continue

        b_info = bed_info[aco.bed_id]
        cur = ov_start
        nights_in_period = 0
        while cur < ov_end_excl:
            occupied_beds_by_date[cur].add(aco.bed_id)
            occupied_rooms_by_date[cur].add(b_info['room_id'])
            nights_in_period += 1
            cur += timedelta(days=1)

        stays_per_bldg[b_info['building_id']] = stays_per_bldg.get(b_info['building_id'], 0) + 1
        seen_stay_signatures.add((aco.bed_id, eff_in, eff_out))

        if include_details:
            stay_details.append({
                'code': f"CO-{aco.id}",
                'guest_name': (aco.guest_name or '-').strip(),
                'institution': '-',
                'training_name': '-',
                'building': b_info['building_name'],
                'room_bed': _format_room_bed_label(
                    b_info['room_key'], b_info['building_name'], b_info['room_number'], b_info['bed_code']
                ),
                'room_type': b_info['room_type'],
                'check_in': eff_in.strftime('%d/%m/%Y'),
                'check_out': eff_out.strftime('%d/%m/%Y'),
                'check_in_iso': eff_in.isoformat(),
                'nights_in_period': nights_in_period,
                'status': 'Selesai (Checkout)',
                'source': aco.source or 'Checkout',
            })

    # 3. Bed terisi secara manual pada hari ini (jika today masuk dalam rentang filter)
    if start_date <= today <= end_date:
        for b_id_key, b_info in bed_info.items():
            if b_info['is_occupied'] and b_id_key not in occupied_beds_by_date[today]:
                occupied_beds_by_date[today].add(b_id_key)
                occupied_rooms_by_date[today].add(b_info['room_id'])
                stays_per_bldg[b_info['building_id']] = stays_per_bldg.get(b_info['building_id'], 0) + 1
                if include_details:
                    stay_details.append({
                        'code': 'MANUAL',
                        'guest_name': (b_info['current_occupant'] or 'Penghuni Manual').strip(),
                        'institution': '-',
                        'training_name': '-',
                        'building': b_info['building_name'],
                        'room_bed': _format_room_bed_label(
                            b_info['room_key'], b_info['building_name'], b_info['room_number'], b_info['bed_code']
                        ),
                        'room_type': b_info['room_type'],
                        'check_in': today.strftime('%d/%m/%Y'),
                        'check_out': (today + timedelta(days=1)).strftime('%d/%m/%Y'),
                        'check_in_iso': today.isoformat(),
                        'nights_in_period': 1,
                        'status': 'Aktif Manual',
                        'source': 'Manual',
                    })

    # 4. Data RoomHold pada periode filter (untuk proporsi kamar Hold yang realistis)
    hold_rooms_by_date = {d: set() for d in date_list}
    holds = RoomHold.objects.filter(
        room__building_id__in=building_ids,
        start__date__lte=end_date,
    ).filter(Q(end__isnull=True) | Q(end__date__gte=start_date))

    for h in holds:
        if h.room_id not in room_info:
            continue
        h_start = timezone.localtime(h.start).date() if h.start else start_date
        if h.end:
            h_end = timezone.localtime(h.end).date()
        else:
            h_end = end_date if h.is_active else h_start
        ov_s = max(h_start, start_date)
        ov_e = min(h_end, end_date)
        cur = ov_s
        while cur <= ov_e:
            hold_rooms_by_date[cur].add(h.room_id)
            cur += timedelta(days=1)

    # Jika today masuk periode, pastikan kamar yang saat ini berstatus HOLD juga terhitung pada today
    if start_date <= today <= end_date:
        for rm_id, r_inf in room_info.items():
            if r_inf['status'] == Room.STATUS_HOLD:
                hold_rooms_by_date[today].add(rm_id)

    # 5. Agregasi Harian, Per Gedung, dan Per Tipe Kamar
    daily_trend = []
    occ_bed_nights_by_bldg = {b_id: 0 for b_id in building_ids}
    occ_room_nights_by_bldg = {b_id: 0 for b_id in building_ids}
    total_occ_bed_nights = 0
    total_exec_occ_bed_nights = 0
    total_std_occ_bed_nights = 0

    sum_terisi_rooms = 0
    sum_hold_rooms = 0
    sum_rusak_rooms = 0
    sum_tersedia_rooms = 0

    peak_day = None
    min_day = None

    for d in date_list:
        occ_beds_set = occupied_beds_by_date[d]
        occ_rooms_set = occupied_rooms_by_date[d]

        day_occ_beds = len(occ_beds_set)
        day_occ_rooms = len(occ_rooms_set)
        day_exec_occ = 0
        day_std_occ = 0

        for bid in occ_beds_set:
            b_inf = bed_info[bid]
            bldg_id = b_inf['building_id']
            occ_bed_nights_by_bldg[bldg_id] = occ_bed_nights_by_bldg.get(bldg_id, 0) + 1
            if b_inf['room_type'] == Building.TYPE_EXECUTIVE:
                day_exec_occ += 1
            elif b_inf['room_type'] == Building.TYPE_STANDARD:
                day_std_occ += 1

        for rid in occ_rooms_set:
            bldg_id = room_info[rid]['building_id']
            occ_room_nights_by_bldg[bldg_id] = occ_room_nights_by_bldg.get(bldg_id, 0) + 1

        day_hold_set = hold_rooms_by_date[d] - occ_rooms_set
        day_rusak_set = rusak_room_ids - occ_rooms_set - day_hold_set
        day_tersedia = max(0, total_rooms - day_occ_rooms - len(day_hold_set) - len(day_rusak_set))

        sum_terisi_rooms += day_occ_rooms
        sum_hold_rooms += len(day_hold_set)
        sum_rusak_rooms += len(day_rusak_set)
        sum_tersedia_rooms += day_tersedia

        total_occ_bed_nights += day_occ_beds
        total_exec_occ_bed_nights += day_exec_occ
        total_std_occ_bed_nights += day_std_occ

        day_occ_pct = round((day_occ_beds / total_beds * 100), 1) if total_beds > 0 else 0.0
        day_exec_pct = round((day_exec_occ / exec_total_beds * 100), 1) if exec_total_beds > 0 else 0.0
        day_std_pct = round((day_std_occ / std_total_beds * 100), 1) if std_total_beds > 0 else 0.0

        day_item = {
            'date': d.isoformat(),
            'date_display': d.strftime('%d/%m/%Y'),
            'short_label': f"{d.day:02d} {INDONESIAN_MONTHS_SHORT[d.month]}",
            'day_name': INDONESIAN_DAYS[d.weekday()],
            'occupied_beds': day_occ_beds,
            'available_beds': max(0, total_beds - day_occ_beds),
            'total_beds': total_beds,
            'occupied_rooms': day_occ_rooms,
            'available_rooms': day_tersedia,
            'total_rooms': total_rooms,
            'occupancy_pct': day_occ_pct,
            'exec_occupied_beds': day_exec_occ,
            'exec_total_beds': exec_total_beds,
            'exec_occupancy_pct': day_exec_pct,
            'std_occupied_beds': day_std_occ,
            'std_total_beds': std_total_beds,
            'std_occupancy_pct': day_std_pct,
            'target_reached': day_occ_pct >= target_occupancy,
        }
        daily_trend.append(day_item)

        if peak_day is None or day_occ_pct > peak_day['occupancy_pct']:
            peak_day = {
                'date': day_item['date'],
                'date_display': day_item['date_display'],
                'occupancy_pct': day_occ_pct,
                'occupied_beds': day_occ_beds,
            }
        if min_day is None or day_occ_pct < min_day['occupancy_pct']:
            min_day = {
                'date': day_item['date'],
                'date_display': day_item['date_display'],
                'occupancy_pct': day_occ_pct,
                'occupied_beds': day_occ_beds,
            }

    capacity_bed_nights = total_beds * num_days
    capacity_room_nights = total_rooms * num_days

    occupancy_pct = round((total_occ_bed_nights / capacity_bed_nights * 100), 1) if capacity_bed_nights > 0 else 0.0
    avg_occupied_beds = round(total_occ_bed_nights / num_days, 1) if num_days > 0 else 0.0
    avg_occupied_rooms = round(sum_terisi_rooms / num_days, 1) if num_days > 0 else 0.0
    avg_tersedia_rooms = round(sum_tersedia_rooms / num_days, 1) if num_days > 0 else 0.0
    avg_hold_rooms = round(sum_hold_rooms / num_days, 1) if num_days > 0 else 0.0
    avg_rusak_rooms = round(sum_rusak_rooms / num_days, 1) if num_days > 0 else 0.0

    tersedia_pct = round((sum_tersedia_rooms / capacity_room_nights * 100), 1) if capacity_room_nights > 0 else 0.0
    terisi_pct = round((sum_terisi_rooms / capacity_room_nights * 100), 1) if capacity_room_nights > 0 else 0.0
    hold_pct = round((sum_hold_rooms / capacity_room_nights * 100), 1) if capacity_room_nights > 0 else 0.0
    rusak_pct = round((sum_rusak_rooms / capacity_room_nights * 100), 1) if capacity_room_nights > 0 else 0.0

    building_occupancy = []
    for b in buildings:
        b_rooms = rooms_by_bldg.get(b.id, 0)
        b_beds = beds_by_bldg.get(b.id, 0)
        b_cap_bn = b_beds * num_days
        b_occ_bn = occ_bed_nights_by_bldg.get(b.id, 0)
        b_occ_rn = occ_room_nights_by_bldg.get(b.id, 0)
        b_avg_beds = round(b_occ_bn / num_days, 1) if num_days > 0 else 0.0
        b_avg_rooms = round(b_occ_rn / num_days, 1) if num_days > 0 else 0.0
        b_pct = round((b_occ_bn / b_cap_bn * 100), 1) if b_cap_bn > 0 else 0.0
        building_occupancy.append({
            'building_id': b.id,
            'building': b.name,
            'room_type': b.room_type,
            'total_rooms': b_rooms,
            'total_beds': b_beds,
            'capacity_bed_nights': b_cap_bn,
            'occupied_bed_nights': b_occ_bn,
            'available_bed_nights': max(0, b_cap_bn - b_occ_bn),
            'avg_occupied_beds': _format_num(b_avg_beds),
            'avg_occupied_rooms': _format_num(b_avg_rooms),
            'occupied_beds': _format_num(b_avg_beds),
            'occupancy_pct': b_pct,
            'target_reached': b_pct >= target_occupancy,
            'total_stays': stays_per_bldg.get(b.id, 0),
        })

    exec_cap_bn = exec_total_beds * num_days
    std_cap_bn = std_total_beds * num_days
    room_type_occupancy = [
        {
            'room_type': Building.TYPE_EXECUTIVE,
            'total_rooms': exec_rooms,
            'total_beds': exec_total_beds,
            'capacity_bed_nights': exec_cap_bn,
            'occupied_bed_nights': total_exec_occ_bed_nights,
            'avg_occupied_beds': _format_num(round(total_exec_occ_bed_nights / num_days, 1)) if num_days > 0 else 0,
            'occupancy_pct': round((total_exec_occ_bed_nights / exec_cap_bn * 100), 1) if exec_cap_bn > 0 else 0.0,
        },
        {
            'room_type': Building.TYPE_STANDARD,
            'total_rooms': std_rooms,
            'total_beds': std_total_beds,
            'capacity_bed_nights': std_cap_bn,
            'occupied_bed_nights': total_std_occ_bed_nights,
            'avg_occupied_beds': _format_num(round(total_std_occ_bed_nights / num_days, 1)) if num_days > 0 else 0,
            'occupancy_pct': round((total_std_occ_bed_nights / std_cap_bn * 100), 1) if std_cap_bn > 0 else 0.0,
        },
    ]

    if include_details:
        stay_details.sort(key=lambda x: (x['check_in_iso'], x['building'], x['room_bed']))

    return {
        'num_days': num_days,
        'total_rooms': total_rooms,
        'total_beds': total_beds,
        'capacity_bed_nights': capacity_bed_nights,
        'occupied_bed_nights': total_occ_bed_nights,
        'available_bed_nights': max(0, capacity_bed_nights - total_occ_bed_nights),
        'avg_occupied_beds': _format_num(avg_occupied_beds),
        'avg_occupied_rooms': _format_num(avg_occupied_rooms),
        'occupancy_pct': occupancy_pct,
        'target_occupancy': target_occupancy,
        'target_reached': occupancy_pct >= target_occupancy,
        'kamar_tersedia': _format_num(avg_tersedia_rooms),
        'tersedia_pct': tersedia_pct,
        'kamar_terisi': _format_num(avg_occupied_rooms),
        'terisi_pct': terisi_pct,
        'kamar_hold': _format_num(avg_hold_rooms),
        'hold_pct': hold_pct,
        'kamar_rusak': _format_num(avg_rusak_rooms),
        'rusak_pct': rusak_pct,
        'room_status': {
            'tersedia': _format_num(avg_tersedia_rooms),
            'terisi': _format_num(avg_occupied_rooms),
            'hold': _format_num(avg_hold_rooms),
            'rusak': _format_num(avg_rusak_rooms),
        },
        'room_types': {
            'Executive': exec_rooms,
            'Standard': std_rooms,
        },
        'building_occupancy': building_occupancy,
        'room_type_occupancy': room_type_occupancy,
        'daily_trend': daily_trend,
        'peak_day': peak_day,
        'min_day': min_day,
        'total_stays': sum(stays_per_bldg.values()),
        'details': stay_details,
    }


def get_occupancy_report_data(
    start_date=None,
    end_date=None,
    building_id=None,
    room_type=None,
    include_details=True,
):
    """
    Menyusun paket data lengkap okupansi asrama sesuai filter periode tanggal,
    gedung, dan tipe kamar (digunakan oleh export Excel & PDF maupun API).
    Jika filter tanggal tidak diisi, otomatis mengambil data Realtime Hari Ini.
    """
    setting = AnalyticsSetting.get_settings()
    today = timezone.localdate()

    parsed_start, parsed_end, is_filtered = parse_occupancy_date_range(start_date, end_date)
    eff_start = parsed_start if is_filtered else today
    eff_end = parsed_end if is_filtered else today

    all_visible_buildings = list(Building.objects.filter(visible=True, is_asrama=True).order_by('order', 'name'))
    filtered_buildings = list(all_visible_buildings)

    selected_building_name = 'Semua Gedung'
    selected_building_id = None
    if building_id is not None and str(building_id).strip() != '':
        try:
            b_id_int = int(building_id)
            matched = [b for b in filtered_buildings if b.id == b_id_int]
            if matched:
                filtered_buildings = matched
                selected_building_id = b_id_int
                selected_building_name = matched[0].name
        except (ValueError, TypeError):
            pass

    selected_room_type = ''
    if room_type and str(room_type).strip() in (Building.TYPE_EXECUTIVE, Building.TYPE_STANDARD):
        selected_room_type = str(room_type).strip()
        filtered_buildings = [b for b in filtered_buildings if b.room_type == selected_room_type]

    matrix = _compute_period_occupancy_matrix(
        buildings=filtered_buildings,
        start_date=eff_start,
        end_date=eff_end,
        target_occupancy=setting.target_occupancy,
        today=today,
        include_details=include_details,
    )

    num_days = matrix['num_days']
    if is_filtered:
        if eff_start == eff_end:
            period_label = f"{eff_start.strftime('%d/%m/%Y')} (1 Hari)"
        else:
            period_label = f"{eff_start.strftime('%d/%m/%Y')} s.d. {eff_end.strftime('%d/%m/%Y')} ({num_days} Hari)"
    else:
        period_label = f"Realtime Hari Ini ({today.strftime('%d/%m/%Y')})"

    return {
        'is_filtered': is_filtered,
        'mode': 'period' if is_filtered else 'realtime',
        'start_date': eff_start.isoformat(),
        'end_date': eff_end.isoformat(),
        'start_date_display': eff_start.strftime('%d/%m/%Y'),
        'end_date_display': eff_end.strftime('%d/%m/%Y'),
        'period_label': period_label,
        'num_days': num_days,
        'building_id': selected_building_id,
        'building_name': selected_building_name,
        'room_type': selected_room_type or 'Semua Tipe',
        'room_type_value': selected_room_type,
        'target_occupancy': setting.target_occupancy,
        'summary': {
            'total_rooms': matrix['total_rooms'],
            'total_beds': matrix['total_beds'],
            'capacity_bed_nights': matrix['capacity_bed_nights'],
            'occupied_bed_nights': matrix['occupied_bed_nights'],
            'available_bed_nights': matrix['available_bed_nights'],
            'avg_occupied_beds': matrix['avg_occupied_beds'],
            'avg_occupied_rooms': matrix['avg_occupied_rooms'],
            'occupancy_pct': matrix['occupancy_pct'],
            'target_occupancy': setting.target_occupancy,
            'target_reached': matrix['target_reached'],
            'total_stays': matrix['total_stays'],
            'peak_day': matrix['peak_day'],
            'min_day': matrix['min_day'],
            'kamar_tersedia': matrix['kamar_tersedia'],
            'tersedia_pct': matrix['tersedia_pct'],
            'kamar_terisi': matrix['kamar_terisi'],
            'terisi_pct': matrix['terisi_pct'],
            'kamar_hold': matrix['kamar_hold'],
            'hold_pct': matrix['hold_pct'],
            'kamar_rusak': matrix['kamar_rusak'],
            'rusak_pct': matrix['rusak_pct'],
        },
        'building_occupancy': matrix['building_occupancy'],
        'room_type_occupancy': matrix['room_type_occupancy'],
        'daily_trend': matrix['daily_trend'],
        'details': matrix['details'],
        'available_buildings': [
            {'id': b.id, 'name': b.name, 'room_type': b.room_type}
            for b in all_visible_buildings
        ],
    }


def calculate_analytics_summary(
    user_can_view_revenue=True,
    user_can_view_occupancy=True,
    user_can_view_maintenance=True,
    user_can_view_attendance=True,
    start_date=None,
    end_date=None,
    building_id=None,
    room_type=None,
):
    """
    Menghitung agregasi data analytics di server sesuai PRD Bab 5 & Bab 21.2.
    Gedung tersembunyi (visible=False) tidak dihitung (Aturan B8).
    Menyesuaikan visualisasi dan data menurut hak akses role masing-masing.
    Mendukung filter periode tanggal (start_date, end_date), gedung, dan tipe kamar pada okupansi.
    """
    setting = AnalyticsSetting.get_settings()
    today = timezone.localdate()

    parsed_start, parsed_end, is_date_filtered = parse_occupancy_date_range(start_date, end_date)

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
    occupancy_analytics = None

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

    all_visible_buildings = list(Building.objects.filter(visible=True, is_asrama=True).order_by('order', 'name'))
    filtered_buildings = list(all_visible_buildings)

    selected_building_id = None
    selected_building_name = 'Semua Gedung'
    if building_id is not None and str(building_id).strip() != '':
        try:
            b_id_int = int(building_id)
            matched = [b for b in filtered_buildings if b.id == b_id_int]
            if matched:
                filtered_buildings = matched
                selected_building_id = b_id_int
                selected_building_name = matched[0].name
        except (ValueError, TypeError):
            pass

    selected_room_type = ''
    if room_type and str(room_type).strip() in (Building.TYPE_EXECUTIVE, Building.TYPE_STANDARD):
        selected_room_type = str(room_type).strip()
        filtered_buildings = [b for b in filtered_buildings if b.room_type == selected_room_type]

    filtered_building_ids = [b.id for b in filtered_buildings]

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
        if is_date_filtered:
            matrix = _compute_period_occupancy_matrix(
                buildings=filtered_buildings,
                start_date=parsed_start,
                end_date=parsed_end,
                target_occupancy=setting.target_occupancy,
                today=today,
                include_details=False,
            )
            occupancy_pct = matrix['occupancy_pct']
            kamar_tersedia = matrix['kamar_tersedia']
            tersedia_pct = matrix['tersedia_pct']
            kamar_terisi = matrix['kamar_terisi']
            terisi_pct = matrix['terisi_pct']
            kamar_hold = matrix['kamar_hold']
            hold_pct = matrix['hold_pct']
            room_status_dict = matrix['room_status']
            room_types_dict = matrix['room_types']
            building_occupancy = matrix['building_occupancy']

            num_days = matrix['num_days']
            period_label = (
                f"{parsed_start.strftime('%d/%m/%Y')} (1 Hari)"
                if parsed_start == parsed_end
                else f"{parsed_start.strftime('%d/%m/%Y')} s.d. {parsed_end.strftime('%d/%m/%Y')} ({num_days} Hari)"
            )

            occupancy_analytics = {
                'is_filtered': True,
                'mode': 'period',
                'start_date': parsed_start.isoformat(),
                'end_date': parsed_end.isoformat(),
                'start_date_display': parsed_start.strftime('%d/%m/%Y'),
                'end_date_display': parsed_end.strftime('%d/%m/%Y'),
                'period_label': period_label,
                'num_days': num_days,
                'building_id': selected_building_id,
                'building_name': selected_building_name,
                'room_type': selected_room_type or 'Semua Tipe',
                'room_type_value': selected_room_type,
                'summary': {
                    'total_rooms': matrix['total_rooms'],
                    'total_beds': matrix['total_beds'],
                    'capacity_bed_nights': matrix['capacity_bed_nights'],
                    'occupied_bed_nights': matrix['occupied_bed_nights'],
                    'available_bed_nights': matrix['available_bed_nights'],
                    'avg_occupied_beds': matrix['avg_occupied_beds'],
                    'avg_occupied_rooms': matrix['avg_occupied_rooms'],
                    'occupancy_pct': matrix['occupancy_pct'],
                    'target_occupancy': setting.target_occupancy,
                    'target_reached': matrix['target_reached'],
                    'total_stays': matrix['total_stays'],
                    'peak_day': matrix['peak_day'],
                    'min_day': matrix['min_day'],
                },
                'room_type_occupancy': matrix['room_type_occupancy'],
                'daily_trend': matrix['daily_trend'],
                'available_buildings': [
                    {'id': b.id, 'name': b.name, 'room_type': b.room_type}
                    for b in all_visible_buildings
                ],
            }
        else:
            # Mode Realtime (tanpa filter periode tanggal) - kompatibel 100% dengan Display & perilaku sebelumnya
            occ_rooms_qs = Room.objects.filter(building_id__in=filtered_building_ids)
            occ_room_agg = (
                occ_rooms_qs
                .values('building_id', 'building__room_type', 'status')
                .annotate(count=Count('id'))
            )
            occ_total_rooms = 0
            occ_status_map = {}
            occ_room_counts_by_bldg = {}
            occ_exec_rooms = 0
            occ_std_rooms = 0
            for item in occ_room_agg:
                cnt = item['count']
                st = item['status']
                b_id = item['building_id']
                r_type = item['building__room_type']
                occ_total_rooms += cnt
                occ_status_map[st] = occ_status_map.get(st, 0) + cnt
                occ_room_counts_by_bldg[b_id] = occ_room_counts_by_bldg.get(b_id, 0) + cnt
                if r_type == Building.TYPE_EXECUTIVE:
                    occ_exec_rooms += cnt
                elif r_type == Building.TYPE_STANDARD:
                    occ_std_rooms += cnt

            bed_agg = (
                Bed.objects.filter(room__building_id__in=filtered_building_ids)
                .values('room__building_id', 'room__building__room_type', 'is_occupied')
                .annotate(count=Count('id'))
            )
            total_beds = 0
            occupied_beds = 0
            bed_counts_by_bldg = {}
            exec_beds_total = 0
            exec_beds_occ = 0
            std_beds_total = 0
            std_beds_occ = 0

            for item in bed_agg:
                b_id = item['room__building_id']
                r_type = item['room__building__room_type']
                cnt = item['count']
                occ = item['is_occupied']
                total_beds += cnt
                b_entry = bed_counts_by_bldg.setdefault(b_id, {'total': 0, 'occupied': 0})
                b_entry['total'] += cnt
                if r_type == Building.TYPE_EXECUTIVE:
                    exec_beds_total += cnt
                    if occ:
                        exec_beds_occ += cnt
                elif r_type == Building.TYPE_STANDARD:
                    std_beds_total += cnt
                    if occ:
                        std_beds_occ += cnt
                if occ:
                    occupied_beds += cnt
                    b_entry['occupied'] += cnt

            kamar_tersedia = occ_status_map.get(Room.STATUS_TERSEDIA, 0)
            kamar_terisi = occ_status_map.get(Room.STATUS_TERISI, 0)
            kamar_rusak_val = occ_status_map.get(Room.STATUS_RUSAK, 0)
            kamar_hold = occ_status_map.get(Room.STATUS_HOLD, 0)

            occupancy_pct = round((occupied_beds / total_beds * 100), 1) if total_beds > 0 else 0
            tersedia_pct = round((kamar_tersedia / occ_total_rooms * 100), 1) if occ_total_rooms > 0 else 0
            terisi_pct = round((kamar_terisi / occ_total_rooms * 100), 1) if occ_total_rooms > 0 else 0
            hold_pct = round((kamar_hold / occ_total_rooms * 100), 1) if occ_total_rooms > 0 else 0

            room_status_dict = {
                'tersedia': kamar_tersedia,
                'terisi': kamar_terisi,
                'rusak': kamar_rusak_val,
                'hold': kamar_hold,
            }
            room_types_dict = {
                'Executive': occ_exec_rooms,
                'Standard': occ_std_rooms,
            }

            for b in filtered_buildings:
                b_beds_info = bed_counts_by_bldg.get(b.id, {'total': 0, 'occupied': 0})
                b_total_beds = b_beds_info['total']
                b_occ_beds = b_beds_info['occupied']
                b_pct = round((b_occ_beds / b_total_beds * 100), 1) if b_total_beds > 0 else 0
                building_occupancy.append({
                    'building_id': b.id,
                    'building': b.name,
                    'room_type': b.room_type,
                    'total_rooms': occ_room_counts_by_bldg.get(b.id, 0),
                    'total_beds': b_total_beds,
                    'capacity_bed_nights': b_total_beds,
                    'occupied_bed_nights': b_occ_beds,
                    'available_bed_nights': max(0, b_total_beds - b_occ_beds),
                    'avg_occupied_beds': b_occ_beds,
                    'occupied_beds': b_occ_beds,
                    'occupancy_pct': b_pct,
                    'target_reached': b_pct >= setting.target_occupancy,
                })

            # Tren harian 14 hari terakhir sebagai tampilan awal grafik tren okupansi harian
            default_trend_start = today - timedelta(days=13)
            trend_14_matrix = _compute_period_occupancy_matrix(
                buildings=filtered_buildings,
                start_date=default_trend_start,
                end_date=today,
                target_occupancy=setting.target_occupancy,
                today=today,
                include_details=False,
            )

            occupancy_analytics = {
                'is_filtered': bool(selected_building_id or selected_room_type),
                'mode': 'realtime',
                'start_date': None,
                'end_date': None,
                'start_date_display': today.strftime('%d/%m/%Y'),
                'end_date_display': today.strftime('%d/%m/%Y'),
                'period_label': f"Realtime Hari Ini ({today.strftime('%d/%m/%Y')})",
                'num_days': 1,
                'building_id': selected_building_id,
                'building_name': selected_building_name,
                'room_type': selected_room_type or 'Semua Tipe',
                'room_type_value': selected_room_type,
                'summary': {
                    'total_rooms': occ_total_rooms,
                    'total_beds': total_beds,
                    'capacity_bed_nights': total_beds,
                    'occupied_bed_nights': occupied_beds,
                    'available_bed_nights': max(0, total_beds - occupied_beds),
                    'avg_occupied_beds': occupied_beds,
                    'avg_occupied_rooms': kamar_terisi,
                    'occupancy_pct': occupancy_pct,
                    'target_occupancy': setting.target_occupancy,
                    'target_reached': occupancy_pct >= setting.target_occupancy,
                    'total_stays': occupied_beds,
                    'peak_day': trend_14_matrix['peak_day'],
                    'min_day': trend_14_matrix['min_day'],
                },
                'room_type_occupancy': [
                    {
                        'room_type': Building.TYPE_EXECUTIVE,
                        'total_rooms': occ_exec_rooms,
                        'total_beds': exec_beds_total,
                        'capacity_bed_nights': exec_beds_total,
                        'occupied_bed_nights': exec_beds_occ,
                        'avg_occupied_beds': exec_beds_occ,
                        'occupancy_pct': round((exec_beds_occ / exec_beds_total * 100), 1) if exec_beds_total > 0 else 0.0,
                    },
                    {
                        'room_type': Building.TYPE_STANDARD,
                        'total_rooms': occ_std_rooms,
                        'total_beds': std_beds_total,
                        'capacity_bed_nights': std_beds_total,
                        'occupied_bed_nights': std_beds_occ,
                        'avg_occupied_beds': std_beds_occ,
                        'occupancy_pct': round((std_beds_occ / std_beds_total * 100), 1) if std_beds_total > 0 else 0.0,
                    },
                ],
                'daily_trend': trend_14_matrix['daily_trend'],
                'available_buildings': [
                    {'id': b.id, 'name': b.name, 'room_type': b.room_type}
                    for b in all_visible_buildings
                ],
            }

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
        for b in all_visible_buildings:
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
        'occupancy_analytics': occupancy_analytics,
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
        'display_visibility': {
            'cards': setting.get_display_cards_map(),
            'charts': setting.get_display_charts_map(),
        },
    }
