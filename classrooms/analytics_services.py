import datetime
from collections import defaultdict
from django.utils import timezone

from .models import Classroom, ClassroomUsage


def build_classroom_analytics_report(start_date=None, end_date=None, classroom_id=None, training_name=''):
    """
    Menghitung analitik & okupansi penggunaan ruang kelas secara menyeluruh
    berdasarkan filter:
    - Periode tanggal (start_date s.d. end_date)
    - Ruang kelas tertentu (classroom_id, opsional)
    - Nama diklat (training_name substring match, opsional)
    """
    today = timezone.localdate()
    if start_date is None and end_date is None:
        start_date = today.replace(day=1)
        next_month = (start_date.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
        end_date = next_month - datetime.timedelta(days=1)
    elif start_date is None:
        start_date = end_date
    elif end_date is None:
        end_date = start_date

    if end_date < start_date:
        start_date, end_date = end_date, start_date

    total_days = max(1, (end_date - start_date).days + 1)
    if total_days > 366:
        end_date = start_date + datetime.timedelta(days=365)
        total_days = 366

    classrooms_qs = Classroom.objects.order_by('order', 'name')
    selected_classroom = None
    if classroom_id:
        try:
            cid = int(classroom_id)
            selected_classroom = classrooms_qs.filter(pk=cid).first()
            if selected_classroom:
                classrooms_qs = classrooms_qs.filter(pk=cid)
        except (TypeError, ValueError):
            selected_classroom = None

    classrooms = list(classrooms_qs)
    classroom_ids = [c.id for c in classrooms]
    total_classrooms = len(classrooms)
    total_capacity = sum(c.capacity for c in classrooms)

    usages_qs = (
        ClassroomUsage.objects.select_related('classroom', 'created_by')
        .filter(
            classroom_id__in=classroom_ids,
            start_date__lte=end_date,
            end_date__gte=start_date,
        )
        .order_by('start_date', 'start_time', 'classroom__order', 'classroom__name')
    )

    clean_training = (training_name or '').strip()
    if clean_training:
        usages_qs = usages_qs.filter(training_name__icontains=clean_training)

    usages = list(usages_qs)

    # Pemetaan per tanggal & per ruang kelas dalam periode
    date_list = [start_date + datetime.timedelta(days=i) for i in range(total_days)]
    occupied_by_date = {d: set() for d in date_list}
    participants_by_date = {d: 0 for d in date_list}
    used_days_by_classroom = {c.id: set() for c in classrooms}
    usages_by_classroom = {c.id: [] for c in classrooms}

    mode_counts = {'diklat': 0, 'custom': 0}
    layout_counts = defaultdict(int)
    training_agg = {}

    detail_rows = []
    for u in usages:
        eff_start = max(start_date, u.start_date)
        eff_end = min(end_date, u.end_date)
        days_in_period = max(1, (eff_end - eff_start).days + 1)

        cur = eff_start
        while cur <= eff_end:
            if cur in occupied_by_date:
                occupied_by_date[cur].add(u.classroom_id)
                participants_by_date[cur] += int(u.participants_count or 0)
            if u.classroom_id in used_days_by_classroom:
                used_days_by_classroom[u.classroom_id].add(cur)
            cur += datetime.timedelta(days=1)

        if u.classroom_id in usages_by_classroom:
            usages_by_classroom[u.classroom_id].append(u)

        mode_key = u.usage_mode if u.usage_mode in mode_counts else 'custom'
        mode_counts[mode_key] += 1

        layout_label = u.effective_layout_label or 'Rows / Columns (Klasikal)'
        layout_counts[layout_label] += 1

        t_key = (u.training_name or '').strip().lower()
        if t_key not in training_agg:
            training_agg[t_key] = {
                'training_name': u.training_name.strip(),
                'sessions_count': 0,
                'class_days': 0,
                'classrooms': set(),
                'total_participants': 0,
                'modes': set(),
                'first_date': u.start_date,
                'last_date': u.end_date,
            }
        t_rec = training_agg[t_key]
        t_rec['sessions_count'] += 1
        t_rec['class_days'] += days_in_period
        t_rec['classrooms'].add(u.classroom.name)
        t_rec['total_participants'] += int(u.participants_count or 0)
        t_rec['modes'].add(u.get_usage_mode_display())
        if u.start_date < t_rec['first_date']:
            t_rec['first_date'] = u.start_date
        if u.end_date > t_rec['last_date']:
            t_rec['last_date'] = u.end_date

        cap = u.classroom.capacity if u.classroom_id else 0
        seat_pct = round((u.participants_count / cap) * 100, 1) if (cap > 0 and u.participants_count > 0) else 0.0
        detail_rows.append({
            'id': u.id,
            'classroom_id': u.classroom_id,
            'classroom_name': u.classroom.name,
            'classroom_code': u.classroom.code,
            'classroom_location': u.classroom.location,
            'classroom_capacity': cap,
            'training_name': u.training_name,
            'usage_mode': u.usage_mode,
            'usage_mode_label': u.get_usage_mode_display(),
            'source_ref': u.source_ref,
            'start_date': u.start_date.isoformat(),
            'end_date': u.end_date.isoformat(),
            'start_date_fmt': u.start_date.strftime('%d/%m/%Y'),
            'end_date_fmt': u.end_date.strftime('%d/%m/%Y'),
            'start_time': u.start_time.strftime('%H:%M') if u.start_time else '',
            'end_time': u.end_time.strftime('%H:%M') if u.end_time else '',
            'duration_days': u.duration_days,
            'days_in_period': days_in_period,
            'pic_name': u.pic_name,
            'participants_count': u.participants_count,
            'seat_fill_pct': seat_pct,
            'over_capacity': bool(cap > 0 and u.participants_count > cap),
            'effective_layout_label': layout_label,
            'notes': u.notes,
            'running_state': u.get_running_state(today),
        })

    # Tren harian
    daily_trend = []
    peak_day = {'date': '', 'date_label': '-', 'occupied': 0, 'occupancy_pct': 0.0}
    total_used_class_days = 0
    for d in date_list:
        occ = len(occupied_by_date[d])
        total_used_class_days += occ
        pct = round((occ / total_classrooms) * 100, 1) if total_classrooms > 0 else 0.0
        part = participants_by_date[d]
        seat_pct = round((part / total_capacity) * 100, 1) if total_capacity > 0 else 0.0
        row = {
            'date': d.isoformat(),
            'date_label': d.strftime('%d/%m'),
            'date_full': d.strftime('%d/%m/%Y'),
            'occupied': occ,
            'available': max(0, total_classrooms - occ),
            'occupancy_pct': pct,
            'participants': part,
            'seat_pct': min(seat_pct, 200.0),
        }
        daily_trend.append(row)
        if occ > peak_day['occupied'] or (occ == peak_day['occupied'] and pct > peak_day['occupancy_pct']):
            peak_day = {
                'date': d.isoformat(),
                'date_label': d.strftime('%d/%m/%Y'),
                'occupied': occ,
                'occupancy_pct': pct,
            }

    # Rekap per ruang kelas
    classroom_breakdown = []
    for c in classrooms:
        used_d = len(used_days_by_classroom.get(c.id, set()))
        occ_pct = round((used_d / total_days) * 100, 1) if total_days > 0 else 0.0
        c_usages = usages_by_classroom.get(c.id, [])
        c_participants = sum(int(u.participants_count or 0) for u in c_usages)
        non_zero_parts = [u.participants_count for u in c_usages if u.participants_count > 0]
        avg_part = round(sum(non_zero_parts) / len(non_zero_parts), 1) if non_zero_parts else 0.0
        avg_fill = round((avg_part / c.capacity) * 100, 1) if (c.capacity > 0 and avg_part > 0) else 0.0
        unique_t = len({(u.training_name or '').strip().lower() for u in c_usages if u.training_name})

        classroom_breakdown.append({
            'id': c.id,
            'name': c.name,
            'code': c.code,
            'location': c.location or '-',
            'capacity': c.capacity,
            'layout_type_label': c.get_layout_type_display(),
            'sessions_count': len(c_usages),
            'unique_trainings_count': unique_t,
            'used_days': used_d,
            'idle_days': max(0, total_days - used_d),
            'total_days': total_days,
            'occupancy_pct': occ_pct,
            'total_participants': c_participants,
            'avg_participants': avg_part,
            'avg_seat_fill_pct': avg_fill,
        })

    classroom_breakdown.sort(key=lambda x: (-x['occupancy_pct'], -x['sessions_count'], x['name']))

    # Rekap per Nama Diklat
    training_breakdown = []
    for rec in training_agg.values():
        training_breakdown.append({
            'training_name': rec['training_name'],
            'sessions_count': rec['sessions_count'],
            'class_days': rec['class_days'],
            'classrooms_list': ', '.join(sorted(rec['classrooms'])),
            'classrooms_count': len(rec['classrooms']),
            'total_participants': rec['total_participants'],
            'modes_str': ', '.join(sorted(rec['modes'])),
            'first_date': rec['first_date'].strftime('%d/%m/%Y'),
            'last_date': rec['last_date'].strftime('%d/%m/%Y'),
        })
    training_breakdown.sort(key=lambda x: (-x['class_days'], -x['sessions_count'], x['training_name']))

    total_possible_class_days = total_classrooms * total_days
    avg_occupancy_pct = (
        round((total_used_class_days / total_possible_class_days) * 100, 1)
        if total_possible_class_days > 0
        else 0.0
    )

    fill_samples = [r['seat_fill_pct'] for r in detail_rows if r['seat_fill_pct'] > 0]
    avg_seat_fill_pct = round(sum(fill_samples) / len(fill_samples), 1) if fill_samples else 0.0

    layout_breakdown = [
        {'label': lbl, 'count': cnt}
        for lbl, cnt in sorted(layout_counts.items(), key=lambda x: (-x[1], x[0]))
    ]

    summary = {
        'total_classrooms': total_classrooms,
        'total_capacity': total_capacity,
        'total_days': total_days,
        'total_possible_class_days': total_possible_class_days,
        'total_used_class_days': total_used_class_days,
        'avg_occupancy_pct': avg_occupancy_pct,
        'peak_day': peak_day,
        'total_usages': len(detail_rows),
        'unique_trainings_count': len(training_breakdown),
        'total_participants': sum(r['participants_count'] for r in detail_rows),
        'avg_seat_fill_pct': avg_seat_fill_pct,
        'mode_diklat_count': mode_counts['diklat'],
        'mode_custom_count': mode_counts['custom'],
    }

    return {
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'start_date_fmt': start_date.strftime('%d/%m/%Y'),
        'end_date_fmt': end_date.strftime('%d/%m/%Y'),
        'classroom_id': selected_classroom.id if selected_classroom else None,
        'classroom_name': selected_classroom.name if selected_classroom else 'Semua Ruang Kelas',
        'training_name_filter': clean_training,
        'summary': summary,
        'daily_trend': daily_trend,
        'classroom_breakdown': classroom_breakdown,
        'training_breakdown': training_breakdown,
        'layout_breakdown': layout_breakdown,
        'detail_rows': detail_rows,
    }
