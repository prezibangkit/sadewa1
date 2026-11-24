"""
Layanan inti Jadwal Piket Asrama:
- Inisialisasi & pengelolaan skema jadwal bulanan
- Perhitungan offset seimbang & distribusi otomatis jadwal shift ke akun personel
- Integrasi lookup jadwal harian & mingguan untuk menu Presensi Petugas
- Penyusunan konteks matriks bulanan & rekapitulasi beban kerja persis seperti format standar SADEWA
"""

import calendar
import datetime
from django.db import transaction
from django.utils import timezone

from .models import (
    AttendanceSession,
    DutySchedulePlan,
    DutySchedulePersonnel,
    DutyScheduleEntry,
    SCHEME_PRESETS,
    default_shift_definitions,
)
from .holidays_id import (
    get_holidays_for_month,
    get_day_name_id,
    get_month_name_id,
    get_month_short_id,
)

# Urutan baku kode shift untuk tampilan & kolom Cek
ORDERED_SHIFT_CODES = ['P', 'S', 'M', 'F1', 'F2', 'L']

SHIFT_BADGE_STYLES = {
    'P': {
        'bg': 'bg-sky-100',
        'text': 'text-sky-800',
        'border': 'border-sky-300',
        'solid': 'bg-sky-600 text-white',
        'hex_bg': 'E0F2FE',
        'hex_fg': '075985',
    },
    'S': {
        'bg': 'bg-amber-100',
        'text': 'text-amber-800',
        'border': 'border-amber-300',
        'solid': 'bg-amber-500 text-white',
        'hex_bg': 'FEF3C7',
        'hex_fg': '92400E',
    },
    'M': {
        'bg': 'bg-indigo-100',
        'text': 'text-indigo-800',
        'border': 'border-indigo-300',
        'solid': 'bg-indigo-600 text-white',
        'hex_bg': 'E0E7FF',
        'hex_fg': '3730A3',
    },
    'F1': {
        'bg': 'bg-teal-100',
        'text': 'text-teal-800',
        'border': 'border-teal-300',
        'solid': 'bg-teal-600 text-white',
        'hex_bg': 'CCFBF1',
        'hex_fg': '115E59',
    },
    'F2': {
        'bg': 'bg-purple-100',
        'text': 'text-purple-800',
        'border': 'border-purple-300',
        'solid': 'bg-purple-600 text-white',
        'hex_bg': 'F3E8FF',
        'hex_fg': '6B21A8',
    },
    'L': {
        'bg': 'bg-slate-100',
        'text': 'text-slate-500',
        'border': 'border-slate-200',
        'solid': 'bg-slate-500 text-white',
        'hex_bg': 'F1F5F9',
        'hex_fg': '64748B',
    },
}


def build_default_title(year, month):
    return f"JADWAL SHIFT KERJA BULAN {get_month_name_id(month).upper()} {year}"


def build_scheme_description(preset_key, personnel_count, pattern_str=''):
    preset = SCHEME_PRESETS.get(preset_key)
    if preset:
        desc = preset['description_template'].format(count=personnel_count)
        if preset_key == 'custom' and pattern_str:
            desc = f"{desc} | Pola: {pattern_str}"
        return desc
    return f"Skema Jadwal Piket Asrama | {personnel_count} Personil"


def compute_balanced_offsets(num_personnel, cycle_length):
    """
    Menghitung offset rotasi awal yang merata agar cakupan shift harian
    terdistribusi seimbang untuk jumlah personel berapa pun.
    Untuk 8 personel & siklus 8 hari (P,P,S,S,M,M,L,L): offset [0,1,2,3,4,5,6,7]
    menghasilkan tepat 2 Pagi, 2 Siang, 2 Malam, 2 Libur setiap hari.
    """
    if num_personnel <= 0 or cycle_length <= 0:
        return []
    if num_personnel == cycle_length:
        return list(range(cycle_length))
    return [int(round(i * cycle_length / num_personnel)) % cycle_length for i in range(num_personnel)]


def get_prev_month(year, month):
    if month == 1:
        return year - 1, 12
    return year, month - 1


def get_next_month(year, month):
    if month == 12:
        return year + 1, 1
    return year, month + 1


def _infer_continue_offset_for_officer(officer_id, year, month, pattern):
    """
    Mencoba melanjutkan posisi siklus rotasi dari akhir bulan sebelumnya
    agar transisi antar bulan mulus bagi personel yang sama.
    """
    if not pattern:
        return None
    prev_y, prev_m = get_prev_month(year, month)
    _, prev_last_day = calendar.monthrange(prev_y, prev_m)
    prev_plan = DutySchedulePlan.objects.filter(year=prev_y, month=prev_m).first()
    if not prev_plan:
        return None

    prev_person = DutySchedulePersonnel.objects.filter(plan=prev_plan, officer_id=officer_id).first()
    if not prev_person:
        return None

    # Jika pola rotasinya sama, cukup hitung offset matematis langsung dari bulan sebelumnya
    if prev_plan.get_pattern_list() == pattern:
        return (prev_person.rotation_offset + prev_last_day) % len(pattern)

    # Jika pola berbeda, cocokkan 2 hari terakhir bulan lalu dengan pola baru
    last_date = datetime.date(prev_y, prev_m, prev_last_day)
    prev_entries = list(
        DutyScheduleEntry.objects.filter(
            plan=prev_plan,
            officer_id=officer_id,
            work_date__gte=last_date - datetime.timedelta(days=2),
            work_date__lte=last_date,
        ).order_by('work_date').values_list('shift_code', flat=True)
    )
    if prev_entries:
        last_code = prev_entries[-1]
        for idx, code in enumerate(pattern):
            if code == last_code:
                return (idx + 1) % len(pattern)
    return None


def _resolve_shift_code_for_date(raw_code, work_date, holidays_map, avoid_morning_on_weekdays=False):
    """
    Menerapkan aturan 'Hindari Shift Pagi (P) selain Sabtu, Minggu, dan Tanggal Merah'.
    Jika aturan aktif dan tanggal merupakan hari kerja biasa (Senin–Jumat bukan tanggal merah),
    maka shift 'P' diubah otomatis menjadi 'L' (tidak ada piket Pagi).
    Pada hari Sabtu, Minggu, dan Tanggal Merah (Libur Nasional / Cuti Bersama), shift 'P' tetap aktif.
    """
    if avoid_morning_on_weekdays and raw_code == 'P':
        is_weekend = work_date.weekday() >= 5
        is_holiday = work_date in holidays_map
        if not is_weekend and not is_holiday:
            return 'L'
    return raw_code


@transaction.atomic
def distribute_schedule_entries(plan, overwrite_manual=True, rebalance_offsets=False, continue_from_prev=False):
    """
    Mendistribusikan jadwal piket otomatis ke seluruh akun personel dalam `plan`
    untuk seluruh hari pada bulan & tahun `plan`.
    """
    personnel_list = list(plan.personnel.select_related('officer').order_by('order', 'id'))
    pattern = plan.get_pattern_list()
    cycle_len = len(pattern)
    _, num_days = calendar.monthrange(plan.year, plan.month)
    avoid_morning = bool(getattr(plan, 'avoid_morning_on_weekdays', False))
    holidays_map = get_holidays_for_month(plan.year, plan.month) if avoid_morning else {}

    if not personnel_list:
        DutyScheduleEntry.objects.filter(plan=plan).delete()
        return 0

    if rebalance_offsets:
        offsets = compute_balanced_offsets(len(personnel_list), cycle_len)
        for p, off in zip(personnel_list, offsets):
            if p.rotation_offset != off:
                p.rotation_offset = off
                p.save(update_fields=['rotation_offset'])
    elif continue_from_prev:
        for p in personnel_list:
            cont_off = _infer_continue_offset_for_officer(p.officer_id, plan.year, plan.month, pattern)
            if cont_off is not None and p.rotation_offset != cont_off:
                p.rotation_offset = cont_off
                p.save(update_fields=['rotation_offset'])

    # Ambil entri eksisting agar bisa mempertahankan override manual jika diminta
    existing_map = {
        (e.officer_id, e.work_date): e
        for e in DutyScheduleEntry.objects.filter(plan=plan)
    }

    # Hapus entri untuk officer yang tidak lagi terdaftar di plan ini
    active_officer_ids = {p.officer_id for p in personnel_list}
    DutyScheduleEntry.objects.filter(plan=plan).exclude(officer_id__in=active_officer_ids).delete()

    to_create = []
    to_update = []
    for p in personnel_list:
        offset = int(p.rotation_offset or 0) % cycle_len
        for day in range(1, num_days + 1):
            work_date = datetime.date(plan.year, plan.month, day)
            raw_code = pattern[(offset + (day - 1)) % cycle_len]
            shift_code = _resolve_shift_code_for_date(raw_code, work_date, holidays_map, avoid_morning)
            existing = existing_map.get((p.officer_id, work_date))
            if existing:
                if not overwrite_manual and existing.is_manual_override:
                    # Tetap pastikan FK personnel sinkron
                    if existing.personnel_id != p.id:
                        existing.personnel = p
                        to_update.append(existing)
                    continue
                if (
                    existing.shift_code != shift_code
                    or existing.is_manual_override
                    or existing.personnel_id != p.id
                ):
                    existing.personnel = p
                    existing.shift_code = shift_code
                    existing.is_manual_override = False
                    to_update.append(existing)
            else:
                to_create.append(
                    DutyScheduleEntry(
                        plan=plan,
                        personnel=p,
                        officer_id=p.officer_id,
                        work_date=work_date,
                        shift_code=shift_code,
                        is_manual_override=False,
                    )
                )

    if to_create:
        DutyScheduleEntry.objects.bulk_create(to_create, batch_size=500)
    if to_update:
        DutyScheduleEntry.objects.bulk_update(
            to_update, ['personnel', 'shift_code', 'is_manual_override'], batch_size=500
        )

    return len(personnel_list) * num_days


@transaction.atomic
def sync_personnel_schedule(plan, personnel_obj):
    """
    Membuat / memperbarui distribusi jadwal hanya untuk satu personel tertentu
    (misal saat Admin menambahkan personel baru atau mengubah offsetnya).
    """
    pattern = plan.get_pattern_list()
    cycle_len = len(pattern)
    _, num_days = calendar.monthrange(plan.year, plan.month)
    offset = int(personnel_obj.rotation_offset or 0) % cycle_len
    avoid_morning = bool(getattr(plan, 'avoid_morning_on_weekdays', False))
    holidays_map = get_holidays_for_month(plan.year, plan.month) if avoid_morning else {}

    existing_map = {
        e.work_date: e
        for e in DutyScheduleEntry.objects.filter(plan=plan, officer_id=personnel_obj.officer_id)
    }

    to_create = []
    to_update = []
    for day in range(1, num_days + 1):
        work_date = datetime.date(plan.year, plan.month, day)
        raw_code = pattern[(offset + (day - 1)) % cycle_len]
        shift_code = _resolve_shift_code_for_date(raw_code, work_date, holidays_map, avoid_morning)
        ex = existing_map.get(work_date)
        if ex:
            ex.personnel = personnel_obj
            ex.shift_code = shift_code
            ex.is_manual_override = False
            to_update.append(ex)
        else:
            to_create.append(
                DutyScheduleEntry(
                    plan=plan,
                    personnel=personnel_obj,
                    officer_id=personnel_obj.officer_id,
                    work_date=work_date,
                    shift_code=shift_code,
                    is_manual_override=False,
                )
            )
    if to_create:
        DutyScheduleEntry.objects.bulk_create(to_create, batch_size=100)
    if to_update:
        DutyScheduleEntry.objects.bulk_update(to_update, ['personnel', 'shift_code', 'is_manual_override'], batch_size=100)


@transaction.atomic
def copy_plan_from_previous_month(target_year, target_month, user=None, continue_rotation=True):
    """
    Menyalin skema jadwal dan daftar personel dari bulan sebelumnya ke bulan target,
    lalu otomatis mendistribusikan jadwalnya.
    """
    prev_y, prev_m = get_prev_month(target_year, target_month)
    prev_plan = DutySchedulePlan.objects.filter(year=prev_y, month=prev_m).first()
    if not prev_plan:
        return None, 'Jadwal bulan sebelumnya tidak ditemukan.'

    prev_personnel = list(prev_plan.personnel.select_related('officer').order_by('order', 'id'))
    if not prev_personnel:
        return None, 'Jadwal bulan sebelumnya belum memiliki daftar personel.'

    plan, _ = DutySchedulePlan.objects.update_or_create(
        year=target_year,
        month=target_month,
        defaults={
            'title': build_default_title(target_year, target_month),
            'scheme_preset': prev_plan.scheme_preset,
            'scheme_description': build_scheme_description(
                prev_plan.scheme_preset, len(prev_personnel), prev_plan.rotation_pattern
            ),
            'rotation_pattern': prev_plan.rotation_pattern,
            'shift_definitions': prev_plan.get_shift_definitions(),
            'enforce_attendance': prev_plan.enforce_attendance,
            'avoid_morning_on_weekdays': prev_plan.avoid_morning_on_weekdays,
            'updated_by': user,
        },
    )

    # Ganti personel target dengan personel dari bulan sebelumnya
    plan.personnel.all().delete()
    pattern = plan.get_pattern_list()
    for idx, pp in enumerate(prev_personnel):
        if continue_rotation:
            cont_off = _infer_continue_offset_for_officer(pp.officer_id, target_year, target_month, pattern)
            offset = cont_off if cont_off is not None else pp.rotation_offset
        else:
            offset = pp.rotation_offset
        DutySchedulePersonnel.objects.create(
            plan=plan,
            officer=pp.officer,
            display_name=pp.display_name,
            order=idx,
            rotation_offset=offset,
        )

    distribute_schedule_entries(plan, overwrite_manual=True)
    return plan, None


def get_officer_schedule_for_date(user, target_date=None):
    """
    Mengambil jadwal piket terdistribusi untuk akun `user` pada `target_date` (default hari ini).
    Digunakan langsung oleh halaman Presensi Petugas untuk menyinkronkan shift otomatis.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return None

    target_date = target_date or timezone.localdate()
    entry = (
        DutyScheduleEntry.objects.select_related('plan', 'personnel')
        .filter(officer=user, work_date=target_date)
        .first()
    )
    if not entry:
        return None

    plan = entry.plan
    defs = plan.get_shift_definitions()
    code = entry.shift_code
    shift_info = defs.get(code, default_shift_definitions().get(code, {}))
    attendance_shift = (shift_info.get('attendance_shift') or '').strip()
    is_off_duty = (code == 'L' or not attendance_shift)

    return {
        'entry': entry,
        'plan': plan,
        'work_date': target_date,
        'shift_code': code,
        'shift_name': shift_info.get('name', code),
        'shift_time': shift_info.get('time', '-'),
        'shift_hours': shift_info.get('hours', 0),
        'attendance_shift': attendance_shift,
        'is_off_duty': is_off_duty,
        'enforce_attendance': bool(plan.enforce_attendance),
        'badge': SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L']),
    }


def get_officer_upcoming_schedule(user, start_date=None, days=7):
    """
    Mengambil jadwal piket terdistribusi akun `user` untuk `days` hari ke depan (termasuk start_date).
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return []

    start_date = start_date or timezone.localdate()
    end_date = start_date + datetime.timedelta(days=days - 1)

    entries = {
        e.work_date: e
        for e in DutyScheduleEntry.objects.select_related('plan').filter(
            officer=user,
            work_date__gte=start_date,
            work_date__lte=end_date,
        )
    }
    if not entries:
        return []

    # Kumpulkan hari libur untuk bulan-bulan yang tercakup
    months_needed = {(start_date + datetime.timedelta(days=i)).year * 100 + (start_date + datetime.timedelta(days=i)).month for i in range(days)}
    holidays = {}
    for ym in months_needed:
        y, m = divmod(ym, 100)
        holidays.update(get_holidays_for_month(y, m))

    # Cek status presensi yang sudah diisi
    att_map = {
        a.work_date: a
        for a in AttendanceSession.objects.filter(
            officer=user,
            work_date__gte=start_date,
            work_date__lte=end_date,
        )
    }

    items = []
    for i in range(days):
        dt = start_date + datetime.timedelta(days=i)
        e = entries.get(dt)
        if not e:
            continue
        defs = e.plan.get_shift_definitions()
        info = defs.get(e.shift_code, default_shift_definitions().get(e.shift_code, {}))
        hol = holidays.get(dt)
        att = att_map.get(dt)
        items.append({
            'date': dt,
            'day_name': get_day_name_id(dt),
            'is_today': dt == start_date,
            'is_weekend': dt.weekday() >= 5,
            'holiday_name': hol['name'] if hol else '',
            'shift_code': e.shift_code,
            'shift_name': info.get('name', e.shift_code),
            'shift_time': info.get('time', '-'),
            'is_off_duty': e.shift_code == 'L',
            'badge': SHIFT_BADGE_STYLES.get(e.shift_code, SHIFT_BADGE_STYLES['L']),
            'attendance': att,
        })
    return items


def build_schedule_matrix_context(plan, year, month, current_user=None):
    """
    Menyusun seluruh struktur data untuk halaman Jadwal Piket Asrama maupun Export Excel/PDF:
    - Daftar personel berurutan
    - Daftar baris harian (Tanggal, Hari, sel per personel, Cek P/S/M/F1/F2/L, Keterangan & Tanggal Merah)
    - Footer total per kolom personel
    - Rekapitulasi beban kerja personil (termasuk status pada setiap Hari Libur Nasional di bulan itu)
    - Ringkasan pribadi akun yang sedang login (Jadwal Saya)
    """
    today = timezone.localdate()
    _, num_days = calendar.monthrange(year, month)
    month_name = get_month_name_id(month)
    month_short = get_month_short_id(month)
    holidays_map = get_holidays_for_month(year, month)

    shift_defs = plan.get_shift_definitions() if plan else default_shift_definitions()
    pattern_list = plan.get_pattern_list() if plan else ['P', 'P', 'S', 'S', 'M', 'M', 'L', 'L']
    personnel_list = (
        list(plan.personnel.select_related('officer').order_by('order', 'id'))
        if plan
        else []
    )

    entries_map = {}
    used_codes = set(pattern_list)
    if plan:
        for e in DutyScheduleEntry.objects.filter(plan=plan):
            entries_map[(e.officer_id, e.work_date)] = e
            used_codes.add(e.shift_code)

    # Tentukan kode shift aktif yang tampil pada kolom Cek & Footer (selalu sertakan P, S, M, L; tambahkan F1/F2 jika digunakan)
    active_work_codes = ['P', 'S', 'M']
    if 'F1' in used_codes:
        active_work_codes.append('F1')
    if 'F2' in used_codes:
        active_work_codes.append('F2')
    active_all_codes = active_work_codes + ['L']

    # Data presensi aktual bulan ini untuk indikator realisasi
    start_dt = datetime.date(year, month, 1)
    end_dt = datetime.date(year, month, num_days)
    officer_ids = [p.officer_id for p in personnel_list]
    attendance_map = {}
    if officer_ids:
        for att in AttendanceSession.objects.filter(
            officer_id__in=officer_ids,
            work_date__gte=start_dt,
            work_date__lte=end_dt,
        ):
            attendance_map[(att.officer_id, att.work_date)] = att

    # Daftar hari libur nasional/cuti bersama bulan ini (untuk kolom Status Tanggal Merah pada Rekap Beban Kerja)
    holiday_list = []
    for dt, h_info in holidays_map.items():
        short_label = f"{dt.day} {month_short}"
        holiday_list.append({
            'date': dt,
            'day_num': dt.day,
            'day_name': get_day_name_id(dt),
            'short_label': short_label,
            'name': h_info['name'],
            'category': h_info['category'],
            'source': h_info['source'],
            'id': h_info.get('id'),
        })

    # Inisialisasi counter per personel
    per_person_stats = {
        p.officer_id: {
            'personnel': p,
            'counts': {c: 0 for c in active_all_codes},
            'total_work_days': 0,
            'total_off_days': 0,
            'estimated_hours': 0,
            'scheduled_until_today': 0,
            'attended_count': 0,
            'holiday_statuses': [],
        }
        for p in personnel_list
    }

    rows = []
    for day in range(1, num_days + 1):
        dt = datetime.date(year, month, day)
        day_name = get_day_name_id(dt)
        is_weekend = dt.weekday() >= 5
        hol_info = holidays_map.get(dt)
        is_holiday = hol_info is not None

        if is_holiday:
            cat_label = 'Libur Nasional'
            if hol_info['category'] == 'cuti_bersama':
                cat_label = 'Cuti Bersama'
            elif hol_info['category'] == 'lokal':
                cat_label = 'Libur Asrama'
            keterangan = f"{cat_label} ({hol_info['name']})"
        elif is_weekend:
            keterangan = 'Akhir Pekan'
        else:
            keterangan = ''

        row_counts = {c: 0 for c in active_all_codes}
        cells = []
        for p in personnel_list:
            entry = entries_map.get((p.officer_id, dt))
            code = entry.shift_code if entry else 'L'
            if code not in row_counts:
                row_counts[code] = 0
            row_counts[code] += 1

            st = per_person_stats[p.officer_id]
            st['counts'][code] = st['counts'].get(code, 0) + 1
            hours = int(shift_defs.get(code, {}).get('hours', 0) or 0)
            if code == 'L':
                st['total_off_days'] += 1
            else:
                st['total_work_days'] += 1
                st['estimated_hours'] += hours

            att = attendance_map.get((p.officer_id, dt))
            has_attended = bool(att and att.departure_at)
            has_completed = bool(att and att.return_at)
            if code != 'L' and dt <= today:
                st['scheduled_until_today'] += 1
                if has_attended:
                    st['attended_count'] += 1

            cells.append({
                'personnel_id': p.id,
                'officer_id': p.officer_id,
                'officer_name': p.label_name,
                'is_current_user': bool(current_user and p.officer_id == current_user.id),
                'shift_code': code,
                'shift_name': shift_defs.get(code, {}).get('name', code),
                'shift_time': shift_defs.get(code, {}).get('time', '-'),
                'is_manual': bool(entry and entry.is_manual_override),
                'badge': SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L']),
                'has_attended': has_attended,
                'has_completed': has_completed,
                'attendance_shift': att.shift if att else '',
            })

        rows.append({
            'date': dt,
            'date_iso': dt.isoformat(),
            'day_num': day,
            'day_name': day_name,
            'is_today': dt == today,
            'is_weekend': is_weekend,
            'is_holiday': is_holiday,
            'holiday_name': hol_info['name'] if hol_info else '',
            'holiday_category': hol_info['category'] if hol_info else '',
            'keterangan': keterangan,
            'cells': cells,
            'counts': row_counts,
            'count_list': [row_counts.get(c, 0) for c in active_all_codes],
        })

    # Status per personel pada setiap Hari Libur Nasional di bulan ini
    for p in personnel_list:
        st = per_person_stats[p.officer_id]
        for h in holiday_list:
            entry = entries_map.get((p.officer_id, h['date']))
            code = entry.shift_code if entry else 'L'
            status_text = 'Libur' if code == 'L' else f'Masuk ({code})'
            st['holiday_statuses'].append({
                'date': h['date'],
                'short_label': h['short_label'],
                'holiday_name': h['name'],
                'shift_code': code,
                'status_text': status_text,
                'is_off': code == 'L',
            })

    # Susun baris footer per kolom (persis seperti CSV)
    footer_rows = []
    label_map = {
        'P': 'Total Shift Pagi (P)',
        'S': 'Total Shift Siang (S)',
        'M': 'Total Shift Malam (M)',
        'F1': 'Total Full time 1 (F1)',
        'F2': 'Total Full time 2 (F2)',
    }
    for code in active_work_codes:
        footer_rows.append({
            'key': f'shift_{code}',
            'label': label_map.get(code, f'Total Shift {code}'),
            'values': [per_person_stats[p.officer_id]['counts'].get(code, 0) for p in personnel_list],
            'row_class': 'bg-slate-50',
        })
    footer_rows.append({
        'key': 'total_work',
        'label': 'Total Hari Masuk',
        'values': [per_person_stats[p.officer_id]['total_work_days'] for p in personnel_list],
        'row_class': 'bg-blue-50/70 font-bold text-blue-900',
    })
    footer_rows.append({
        'key': 'total_off',
        'label': 'Total Hari Libur (L)',
        'values': [per_person_stats[p.officer_id]['total_off_days'] for p in personnel_list],
        'row_class': 'bg-slate-100/80 text-slate-700',
    })

    # Susun tabel Rekapitulasi Beban Kerja Personil
    workload_rows = []
    grand_totals = {
        'counts': {c: 0 for c in active_work_codes},
        'total_work_days': 0,
        'total_off_days': 0,
        'estimated_hours': 0,
        'scheduled_until_today': 0,
        'attended_count': 0,
    }
    for idx, p in enumerate(personnel_list, 1):
        st = per_person_stats[p.officer_id]
        work_counts_list = [st['counts'].get(c, 0) for c in active_work_codes]
        for c in active_work_codes:
            grand_totals['counts'][c] += st['counts'].get(c, 0)
        grand_totals['total_work_days'] += st['total_work_days']
        grand_totals['total_off_days'] += st['total_off_days']
        grand_totals['estimated_hours'] += st['estimated_hours']
        grand_totals['scheduled_until_today'] += st['scheduled_until_today']
        grand_totals['attended_count'] += st['attended_count']

        workload_rows.append({
            'no': idx,
            'personnel': p,
            'officer': p.officer,
            'name': p.label_name,
            'username': p.officer.username,
            'role': p.officer.role,
            'is_current_user': bool(current_user and p.officer_id == current_user.id),
            'counts': st['counts'],
            'work_counts_list': work_counts_list,
            'total_work_days': st['total_work_days'],
            'total_off_days': st['total_off_days'],
            'estimated_hours': st['estimated_hours'],
            'holiday_statuses': st['holiday_statuses'],
            'scheduled_until_today': st['scheduled_until_today'],
            'attended_count': st['attended_count'],
        })
    grand_totals['work_counts_list'] = [grand_totals['counts'].get(c, 0) for c in active_work_codes]

    # Ringkasan jadwal milik user yang sedang login
    my_summary = None
    if current_user and current_user.id in per_person_stats:
        st = per_person_stats[current_user.id]
        my_today_entry = entries_map.get((current_user.id, today)) if (year == today.year and month == today.month) else None
        my_summary = {
            'personnel': st['personnel'],
            'counts': st['counts'],
            'total_work_days': st['total_work_days'],
            'total_off_days': st['total_off_days'],
            'estimated_hours': st['estimated_hours'],
            'attended_count': st['attended_count'],
            'scheduled_until_today': st['scheduled_until_today'],
            'today_code': my_today_entry.shift_code if my_today_entry else None,
            'today_info': shift_defs.get(my_today_entry.shift_code, {}) if my_today_entry else None,
        }

    # Daftar legend kode shift
    shift_legend = []
    for code in active_all_codes:
        info = shift_defs.get(code, {})
        shift_legend.append({
            'code': code,
            'name': info.get('name', code),
            'time': info.get('time', '-'),
            'hours': info.get('hours', 0),
            'badge': SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L']),
        })

    plan_title = (plan.title if plan and plan.title else build_default_title(year, month))
    if plan and plan.scheme_description:
        plan_subtitle = plan.scheme_description
    else:
        preset_key = plan.scheme_preset if plan else '3_shift_6_2'
        plan_subtitle = build_scheme_description(preset_key, len(personnel_list), ','.join(pattern_list))

    return {
        'plan': plan,
        'year': year,
        'month': month,
        'month_name': month_name,
        'month_short': month_short,
        'num_days': num_days,
        'today': today,
        'plan_title': plan_title,
        'plan_subtitle': plan_subtitle,
        'pattern_list': pattern_list,
        'pattern_str': ','.join(pattern_list),
        'shift_defs': shift_defs,
        'active_work_codes': active_work_codes,
        'active_all_codes': active_all_codes,
        'shift_legend': shift_legend,
        'personnel_list': personnel_list,
        'rows': rows,
        'footer_rows': footer_rows,
        'holiday_list': holiday_list,
        'workload_rows': workload_rows,
        'grand_totals': grand_totals,
        'my_summary': my_summary,
    }
