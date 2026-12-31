import datetime
import json
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from access.permissions import can_do, can_view, get_request_permission_cache
from .analytics_services import build_classroom_analytics_report
from .export_utils import (
    build_classroom_export_filename,
    generate_classroom_analytics_excel,
    generate_classroom_analytics_pdf,
)
from .layout_presets import count_layout_seats, generate_preset_layout, sanitize_layout_config
from .models import Classroom, ClassroomSetting, ClassroomUsage


def _is_super_admin(user):
    return bool(
        user
        and getattr(user, 'is_authenticated', False)
        and (user.is_superuser or str(getattr(user, 'role', '')).strip().lower() == 'admin')
    )


def _get_classroom_permissions(request):
    user = request.user
    if _is_super_admin(user):
        return {
            'can_add_classroom': True,
            'can_edit_classroom': True,
            'can_delete_classroom': True,
            'can_edit_layout': True,
            'can_add_usage': True,
            'can_edit_usage': True,
            'can_delete_usage': True,
        }
    cache = get_request_permission_cache(request, user)
    return {
        'can_add_classroom': can_do(user, 'classroom_manage', 'add', cache=cache) and can_do(user, 'tbl_classroom_list', 'add', cache=cache),
        'can_edit_classroom': can_do(user, 'classroom_manage', 'edit', cache=cache) and can_do(user, 'tbl_classroom_list', 'edit', cache=cache),
        'can_delete_classroom': can_do(user, 'classroom_manage', 'delete', cache=cache) and can_do(user, 'tbl_classroom_list', 'delete', cache=cache),
        'can_edit_layout': can_do(user, 'classroom_manage', 'edit', cache=cache) and can_do(user, 'tbl_classroom_layout', 'edit', cache=cache),
        'can_add_usage': can_do(user, 'classroom_schedule', 'add', cache=cache) and can_do(user, 'tbl_classroom_usage', 'add', cache=cache),
        'can_edit_usage': can_do(user, 'classroom_schedule', 'edit', cache=cache) and can_do(user, 'tbl_classroom_usage', 'edit', cache=cache),
        'can_delete_usage': can_do(user, 'classroom_schedule', 'delete', cache=cache) and can_do(user, 'tbl_classroom_usage', 'delete', cache=cache),
    }


def _parse_json_body(request):
    if request.content_type and 'application/json' in request.content_type:
        try:
            raw = request.body.decode('utf-8') if request.body else '{}'
            data = json.loads(raw or '{}')
            return data if isinstance(data, dict) else {}
        except (ValueError, TypeError):
            return {}
    return request.POST.dict()


def _parse_date(val):
    if not val:
        return None
    if isinstance(val, datetime.date):
        return val
    try:
        return datetime.date.fromisoformat(str(val).strip())
    except ValueError:
        return None


def _parse_time(val):
    if not val:
        return None
    if isinstance(val, datetime.time):
        return val
    text = str(val).strip()
    if not text:
        return None
    for fmt in ('%H:%M', '%H:%M:%S'):
        try:
            return datetime.datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    return None


def _collect_diklat_options(user=None, selected_date=None):
    """
    Mengambil daftar diklat dari modul pemesanan/TO/reservasi SADEWA
    (Sedang Berjalan & Akan Datang diutamakan, lalu Selesai) untuk dipakai pada
    mode penjadwalan 'Sesuai Periode Diklat'.
    """
    try:
        from bookings.views import get_current_trainings_data
        data = get_current_trainings_data(
            selected_date=selected_date or timezone.localdate(),
            status_filter='all',
            search_q='',
            user=user,
        )
        all_items = data.get('all_trainings', []) or []
    except Exception:
        all_items = []

    options = []
    seen_keys = set()
    for item in all_items:
        name = (item.get('training_name') or '').strip()
        ci = item.get('check_in')
        co = item.get('check_out')
        if not name or not ci or not co:
            continue
        ci_iso = ci.isoformat() if isinstance(ci, datetime.date) else str(ci)
        co_iso = co.isoformat() if isinstance(co, datetime.date) else str(co)
        source_type = str(item.get('source_type') or '')
        code = str(item.get('code') or '')
        dedupe = (name.lower(), ci_iso, co_iso, code)
        if dedupe in seen_keys:
            continue
        seen_keys.add(dedupe)

        state = str(item.get('running_state') or 'upcoming')
        state_label = {
            'running': 'Sedang Berjalan',
            'upcoming': 'Akan Datang',
            'completed': 'Selesai',
        }.get(state, state)

        options.append({
            'id': f"{source_type}:{code or name}",
            'training_name': name,
            'start_date': ci_iso,
            'end_date': co_iso,
            'duration_days': int(item.get('duration_days') or 1),
            'participants_count': int(item.get('participants_count') or 0),
            'pic_name': (item.get('pic_name') or '').strip() if item.get('pic_name') not in ('-', None) else '',
            'source_type': source_type,
            'source_ref': code,
            'running_state': state,
            'state_label': state_label,
        })
    return options


def _serialize_classroom(classroom, ref_date=None, usages_list=None):
    today = ref_date or timezone.localdate()
    usages = usages_list if usages_list is not None else list(classroom.usages.all())

    active_usages = [u for u in usages if u.start_date <= today <= u.end_date]
    upcoming_usages = sorted(
        [u for u in usages if u.start_date > today],
        key=lambda x: (x.start_date, x.start_time or datetime.time.min),
    )

    return {
        'id': classroom.id,
        'name': classroom.name,
        'code': classroom.code,
        'location': classroom.location,
        'capacity': classroom.capacity,
        'description': classroom.description,
        'layout_type': classroom.layout_type,
        'layout_type_label': classroom.layout_display_name,
        'custom_layout_name': classroom.custom_layout_name,
        'layout_config': classroom.layout_config or generate_preset_layout(classroom.layout_type, classroom.capacity),
        'layout_seats_count': classroom.layout_seats_count,
        'layout_desks_count': classroom.layout_desks_count,
        'is_active': classroom.is_active,
        'order': classroom.order,
        'is_occupied_on_date': bool(active_usages),
        'active_usages': [_serialize_usage(u, today) for u in active_usages],
        'next_usage': _serialize_usage(upcoming_usages[0], today) if upcoming_usages else None,
        'upcoming_count': len(upcoming_usages),
    }


def _serialize_usage(usage, ref_date=None):
    state = usage.get_running_state(ref_date)
    state_labels = {
        'running': 'Sedang Berjalan',
        'upcoming': 'Akan Datang',
        'completed': 'Selesai',
    }
    return {
        'id': usage.id,
        'classroom_id': usage.classroom_id,
        'classroom_name': usage.classroom.name if usage.classroom_id else '',
        'classroom_capacity': usage.classroom.capacity if usage.classroom_id else 0,
        'usage_mode': usage.usage_mode,
        'usage_mode_label': usage.get_usage_mode_display(),
        'training_name': usage.training_name,
        'source_type': usage.source_type,
        'source_ref': usage.source_ref,
        'start_date': usage.start_date.isoformat(),
        'end_date': usage.end_date.isoformat(),
        'start_time': usage.start_time.strftime('%H:%M') if usage.start_time else '',
        'end_time': usage.end_time.strftime('%H:%M') if usage.end_time else '',
        'duration_days': usage.duration_days,
        'pic_name': usage.pic_name,
        'participants_count': usage.participants_count,
        'over_capacity': bool(usage.classroom_id and usage.participants_count > usage.classroom.capacity),
        'layout_type': usage.layout_type,
        'effective_layout_label': usage.effective_layout_label,
        'notes': usage.notes,
        'running_state': state,
        'state_label': state_labels.get(state, state),
    }


@login_required
def classroom_dashboard_view(request):
    """
    Dashboard Manajemen Ruang Kelas:
    Halaman pembuka modul Classroom yang menampilkan okupansi ruang kelas hari ini/tanggal pantau,
    okupansi kapasitas kursi, okupansi rata-rata bulan berjalan, status tiap kelas,
    grafik proyeksi okupansi 7 hari ke depan, serta jadwal aktif & mendatang.
    """
    today = timezone.localdate()
    selected_date = _parse_date(request.GET.get('date')) or today
    perms = _get_classroom_permissions(request)

    all_classrooms = list(Classroom.objects.prefetch_related('usages').order_by('order', 'name'))
    total_classrooms = len(all_classrooms)
    total_capacity = sum(c.capacity for c in all_classrooms)

    classroom_status_list = []
    occupied_count = 0
    active_participants_total = 0
    active_usages_today = []
    upcoming_usages_list = []

    for cls_obj in all_classrooms:
        usages = list(cls_obj.usages.all())
        ser = _serialize_classroom(cls_obj, ref_date=selected_date, usages_list=usages)
        day_participants = sum(u['participants_count'] for u in ser['active_usages'])
        seat_fill_pct = round((day_participants / cls_obj.capacity) * 100, 1) if (cls_obj.capacity > 0 and day_participants > 0) else 0.0
        ser['day_participants'] = day_participants
        ser['seat_fill_pct'] = min(seat_fill_pct, 100.0)
        ser['raw_seat_fill_pct'] = seat_fill_pct
        classroom_status_list.append(ser)

        if ser['is_occupied_on_date']:
            occupied_count += 1
            active_participants_total += day_participants
            active_usages_today.extend(ser['active_usages'])

        for u in usages:
            if u.start_date > selected_date:
                upcoming_usages_list.append(_serialize_usage(u, ref_date=selected_date))

    upcoming_usages_list.sort(key=lambda x: (x['start_date'], x['start_time'] or ''))
    available_count = max(0, total_classrooms - occupied_count)
    room_occupancy_pct = round((occupied_count / total_classrooms) * 100, 1) if total_classrooms > 0 else 0.0
    seat_occupancy_pct = round((active_participants_total / total_capacity) * 100, 1) if total_capacity > 0 else 0.0

    # Proyeksi okupansi 7 hari ke depan (mulai dari selected_date)
    week_end = selected_date + datetime.timedelta(days=6)
    week_report = build_classroom_analytics_report(start_date=selected_date, end_date=week_end)

    # Ringkasan okupansi bulan berjalan
    month_start = selected_date.replace(day=1)
    next_month = (month_start.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    month_end = next_month - datetime.timedelta(days=1)
    month_report = build_classroom_analytics_report(start_date=month_start, end_date=month_end)

    diklat_options = _collect_diklat_options(user=request.user, selected_date=selected_date)

    dashboard_summary = {
        'total_classrooms': total_classrooms,
        'total_capacity': total_capacity,
        'occupied_count': occupied_count,
        'available_count': available_count,
        'room_occupancy_pct': room_occupancy_pct,
        'active_participants_total': active_participants_total,
        'seat_occupancy_pct': seat_occupancy_pct,
        'active_usages_count': len(active_usages_today),
        'upcoming_usages_count': len(upcoming_usages_list),
        'month_avg_occupancy_pct': month_report['summary']['avg_occupancy_pct'],
        'month_total_usages': month_report['summary']['total_usages'],
        'month_used_class_days': month_report['summary']['total_used_class_days'],
    }

    context = {
        'dashboard_summary': dashboard_summary,
        'classroom_status_list': classroom_status_list,
        'all_classrooms_simple': [{'id': c.id, 'name': c.name, 'capacity': c.capacity} for c in all_classrooms],
        'active_usages_today': active_usages_today,
        'upcoming_usages': upcoming_usages_list[:8],
        'week_trend_json': json.dumps(week_report['daily_trend']),
        'month_breakdown_top': month_report['classroom_breakdown'][:6],
        'selected_date': selected_date,
        'today': today,
        'is_today': selected_date == today,
        'month_label': month_start.strftime('%B %Y'),
        'diklat_options': diklat_options,
        'diklat_options_json': json.dumps(diklat_options),
        'usage_layout_choices': ClassroomUsage.LAYOUT_OVERRIDE_CHOICES,
        'perms_cls': perms,
    }
    return render(request, 'classrooms/dashboard.html', context)


@login_required
def classroom_list_view(request):
    """
    Halaman Utama Menubar Classroom: Daftar Ruang Kelas, Kapasitas, Preview Denah,
    dan Status Penggunaan Kelas oleh Diklat.
    """
    today = timezone.localdate()
    selected_date = _parse_date(request.GET.get('date')) or today
    search_q = (request.GET.get('q') or '').strip()
    status_filter = (request.GET.get('status') or 'all').strip().lower()

    perms = _get_classroom_permissions(request)
    classrooms_qs = Classroom.objects.prefetch_related('usages').order_by('order', 'name')
    all_classrooms = list(classrooms_qs)

    classroom_cards = []
    occupied_count = 0
    total_capacity = 0
    for cls_obj in all_classrooms:
        total_capacity += cls_obj.capacity
        usages = list(cls_obj.usages.all())
        serialized = _serialize_classroom(cls_obj, ref_date=selected_date, usages_list=usages)
        if serialized['is_occupied_on_date']:
            occupied_count += 1

        if search_q:
            q_low = search_q.lower()
            match_usage = any(q_low in u['training_name'].lower() for u in serialized['active_usages'])
            if (
                q_low not in cls_obj.name.lower()
                and q_low not in (cls_obj.location or '').lower()
                and q_low not in (cls_obj.code or '').lower()
                and q_low not in (cls_obj.description or '').lower()
                and not match_usage
            ):
                continue

        if status_filter == 'occupied' and not serialized['is_occupied_on_date']:
            continue
        if status_filter == 'available' and serialized['is_occupied_on_date']:
            continue

        serialized['layout_config_json'] = json.dumps(serialized['layout_config'])
        classroom_cards.append(serialized)

    diklat_options = _collect_diklat_options(user=request.user, selected_date=selected_date)
    active_usages_today = (
        ClassroomUsage.objects.select_related('classroom')
        .filter(start_date__lte=selected_date, end_date__gte=selected_date)
        .order_by('classroom__order', 'classroom__name', 'start_time')
    )

    summary = {
        'total_classrooms': len(all_classrooms),
        'total_capacity': total_capacity,
        'occupied_count': occupied_count,
        'available_count': max(0, len(all_classrooms) - occupied_count),
        'active_usages_count': active_usages_today.count(),
    }

    classroom_setting = ClassroomSetting.get_setting()
    is_super_admin = _is_super_admin(request.user)
    show_add_classroom_button_for_user = is_super_admin or (
        perms['can_add_classroom'] and classroom_setting.show_add_classroom_button
    )

    context = {
        'classrooms': classroom_cards,
        'all_classrooms_simple': [{'id': c.id, 'name': c.name, 'capacity': c.capacity} for c in all_classrooms],
        'summary': summary,
        'selected_date': selected_date,
        'today': today,
        'is_today': selected_date == today,
        'search_q': search_q,
        'status_filter': status_filter,
        'layout_choices': Classroom.LAYOUT_CHOICES,
        'usage_layout_choices': ClassroomUsage.LAYOUT_OVERRIDE_CHOICES,
        'diklat_options': diklat_options,
        'diklat_options_json': json.dumps(diklat_options),
        'perms_cls': perms,
        'is_super_admin': is_super_admin,
        'classroom_setting': classroom_setting,
        'show_add_classroom_button_for_user': show_add_classroom_button_for_user,
    }
    return render(request, 'classrooms/list.html', context)


@login_required
def classroom_designer_view(request, pk):
    """
    Halaman Perancang Posisi Meja & Tempat Duduk (Interactive Seating Layout Designer)
    untuk suatu ruang kelas: Rows/Columns, U-Shape, Double U-Shape, Groups, Theater, Boardroom, Custom.
    """
    classroom = get_object_or_404(Classroom.objects.prefetch_related('usages'), pk=pk)
    today = timezone.localdate()
    perms = _get_classroom_permissions(request)

    usages = list(classroom.usages.all())
    active_usages = [u for u in usages if u.start_date <= today <= u.end_date]
    upcoming_usages = sorted(
        [u for u in usages if u.start_date > today],
        key=lambda x: (x.start_date, x.start_time or datetime.time.min),
    )[:5]

    layout_config = classroom.layout_config
    if not isinstance(layout_config, dict) or not layout_config.get('items'):
        preset_type = classroom.layout_type if classroom.layout_type != Classroom.LAYOUT_CUSTOM else Classroom.LAYOUT_ROWS
        layout_config = generate_preset_layout(preset_type, classroom.capacity)
        layout_config['layout_type'] = classroom.layout_type
    else:
        layout_config = dict(layout_config)
        layout_config['layout_type'] = classroom.layout_type
        layout_config['custom_layout_name'] = classroom.custom_layout_name if classroom.layout_type == Classroom.LAYOUT_CUSTOM else ''

    all_classrooms = Classroom.objects.order_by('order', 'name')
    diklat_options = _collect_diklat_options(user=request.user, selected_date=today)

    context = {
        'classroom': classroom,
        'all_classrooms': all_classrooms,
        'layout_config_json': json.dumps(layout_config),
        'layout_choices': Classroom.LAYOUT_CHOICES,
        'usage_layout_choices': ClassroomUsage.LAYOUT_OVERRIDE_CHOICES,
        'active_usages': active_usages,
        'upcoming_usages': upcoming_usages,
        'diklat_options': diklat_options,
        'diklat_options_json': json.dumps(diklat_options),
        'today': today,
        'perms_cls': perms,
    }
    return render(request, 'classrooms/designer.html', context)


@login_required
def classroom_schedule_view(request):
    """
    Halaman Jadwal Penggunaan Ruang Kelas:
    Menampilkan dan mengelola penggunaan ruang kelas berdasarkan Periode Diklat atau Custom Tanggal & Nama Diklat.
    """
    today = timezone.localdate()
    selected_date = _parse_date(request.GET.get('date')) or today
    status_filter = (request.GET.get('status') or 'active_upcoming').strip().lower()
    classroom_filter = (request.GET.get('classroom') or '').strip()
    search_q = (request.GET.get('q') or '').strip()

    perms = _get_classroom_permissions(request)
    all_classrooms = list(Classroom.objects.order_by('order', 'name'))

    usages_qs = ClassroomUsage.objects.select_related('classroom', 'created_by').order_by(
        'start_date', 'start_time', 'classroom__order', 'classroom__name'
    )
    all_usages = list(usages_qs)

    running_list = []
    upcoming_list = []
    completed_list = []
    for u in all_usages:
        ser = _serialize_usage(u, ref_date=selected_date)
        if ser['running_state'] == 'running':
            running_list.append(ser)
        elif ser['running_state'] == 'upcoming':
            upcoming_list.append(ser)
        else:
            completed_list.append(ser)

    if status_filter == 'running':
        filtered = list(running_list)
    elif status_filter == 'upcoming':
        filtered = list(upcoming_list)
    elif status_filter == 'completed':
        filtered = list(reversed(completed_list))
    elif status_filter == 'all':
        filtered = running_list + upcoming_list + list(reversed(completed_list))
    else:
        # default: active_upcoming (Sedang Berjalan + Akan Datang)
        status_filter = 'active_upcoming'
        filtered = running_list + upcoming_list

    if classroom_filter.isdigit():
        cid = int(classroom_filter)
        filtered = [u for u in filtered if u['classroom_id'] == cid]

    if search_q:
        ql = search_q.lower()
        filtered = [
            u for u in filtered
            if ql in u['training_name'].lower()
            or ql in u['classroom_name'].lower()
            or ql in u['pic_name'].lower()
            or ql in u['source_ref'].lower()
            or ql in u['notes'].lower()
        ]

    diklat_options = _collect_diklat_options(user=request.user, selected_date=selected_date)

    summary = {
        'running_count': len(running_list),
        'upcoming_count': len(upcoming_list),
        'completed_count': len(completed_list),
        'total_count': len(all_usages),
        'classrooms_count': len(all_classrooms),
    }

    context = {
        'usages': filtered,
        'usages_json': json.dumps(filtered),
        'all_classrooms': all_classrooms,
        'summary': summary,
        'selected_date': selected_date,
        'today': today,
        'is_today': selected_date == today,
        'status_filter': status_filter,
        'classroom_filter': classroom_filter,
        'search_q': search_q,
        'diklat_options': diklat_options,
        'diklat_options_json': json.dumps(diklat_options),
        'usage_layout_choices': ClassroomUsage.LAYOUT_OVERRIDE_CHOICES,
        'perms_cls': perms,
    }
    return render(request, 'classrooms/schedule.html', context)


# =============================================================================
# API ENDPOINTS (CRUD RUANG KELAS, DENAH MEJA/KURSI, DAN JADWAL PENGGUNAAN)
# =============================================================================

@login_required
@require_POST
def api_classroom_toggle_add_button(request):
    """
    API khusus Super Admin untuk menyembunyikan (hide) atau memunculkan kembali (unhide)
    tombol 'Tambah Kelas' pada baner Daftar Ruang Kelas bagi role lain.
    Saat disembunyikan, tombol 'Tambah Kelas' hanya tetap terlihat oleh Super Admin.
    """
    if not _is_super_admin(request.user):
        return JsonResponse(
            {'error': 'Hanya Super Admin yang berhak menyembunyikan atau menampilkan tombol Tambah Kelas.'},
            status=403,
        )

    data = _parse_json_body(request)
    setting = ClassroomSetting.get_setting()
    visible = data.get('visible')
    if visible is not None:
        setting.show_add_classroom_button = str(visible).strip().lower() in ('1', 'true', 'on', 'yes')
    else:
        setting.show_add_classroom_button = not setting.show_add_classroom_button

    setting.updated_by = request.user
    setting.save()

    return JsonResponse({
        'status': 'ok',
        'success': True,
        'show_add_classroom_button': setting.show_add_classroom_button,
        'message': (
            "Tombol 'Tambah Kelas' berhasil dimunculkan kembali untuk role berizin."
            if setting.show_add_classroom_button
            else "Tombol 'Tambah Kelas' berhasil disembunyikan dari role lain (hanya terlihat oleh Super Admin)."
        ),
    })


@login_required
@require_POST
def api_classroom_create(request):
    perms = _get_classroom_permissions(request)
    if not perms['can_add_classroom']:
        return JsonResponse(
            {'error': 'Hanya Super Admin dan Admin Asrama (atau role berizin) yang dapat menambahkan ruang kelas.'},
            status=403,
        )
    if not _is_super_admin(request.user) and not ClassroomSetting.get_setting().show_add_classroom_button:
        return JsonResponse(
            {'error': 'Tombol Tambah Kelas saat ini disembunyikan oleh Super Admin sehingga hanya Super Admin yang dapat menambahkan ruang kelas.'},
            status=403,
        )

    data = _parse_json_body(request)
    name = str(data.get('name') or '').strip()
    if not name:
        return JsonResponse({'error': 'Nama kelas wajib diisi.'}, status=400)

    if Classroom.objects.filter(name__iexact=name).exists():
        return JsonResponse({'error': f"Nama kelas '{name}' sudah terdaftar."}, status=400)

    try:
        capacity = int(data.get('capacity') or 30)
        if capacity < 1 or capacity > 500:
            return JsonResponse({'error': 'Kapasitas kelas harus antara 1 hingga 500 kursi.'}, status=400)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Kapasitas kelas harus berupa angka yang valid.'}, status=400)

    code = str(data.get('code') or '').strip()[:30]
    location = str(data.get('location') or '').strip()[:150]
    description = str(data.get('description') or '').strip()
    layout_type = str(data.get('layout_type') or Classroom.LAYOUT_ROWS).strip().lower()
    valid_layouts = {k for k, _ in Classroom.LAYOUT_CHOICES}
    if layout_type not in valid_layouts:
        layout_type = Classroom.LAYOUT_ROWS

    preset_type = layout_type if layout_type != Classroom.LAYOUT_CUSTOM else Classroom.LAYOUT_ROWS
    layout_config = generate_preset_layout(preset_type, capacity)

    cls_obj = Classroom.objects.create(
        name=name,
        code=code,
        location=location,
        capacity=capacity,
        description=description,
        layout_type=layout_type,
        layout_config=layout_config,
        created_by=request.user,
        updated_by=request.user,
    )

    return JsonResponse({
        'status': 'ok',
        'message': f"Ruang kelas '{cls_obj.name}' (Kapasitas {cls_obj.capacity} kursi) berhasil ditambahkan.",
        'classroom': _serialize_classroom(cls_obj),
    }, status=201)


@login_required
@require_POST
def api_classroom_update(request, pk):
    perms = _get_classroom_permissions(request)
    if not perms['can_edit_classroom']:
        return JsonResponse(
            {'error': 'Hanya Super Admin dan Admin Asrama (atau role berizin) yang dapat mengubah data ruang kelas.'},
            status=403,
        )

    cls_obj = get_object_or_404(Classroom, pk=pk)
    data = _parse_json_body(request)

    name = str(data.get('name') or cls_obj.name).strip()
    if not name:
        return JsonResponse({'error': 'Nama kelas wajib diisi.'}, status=400)
    if Classroom.objects.filter(name__iexact=name).exclude(pk=cls_obj.pk).exists():
        return JsonResponse({'error': f"Nama kelas '{name}' sudah digunakan kelas lain."}, status=400)

    try:
        capacity = int(data.get('capacity', cls_obj.capacity))
        if capacity < 1 or capacity > 500:
            return JsonResponse({'error': 'Kapasitas kelas harus antara 1 hingga 500 kursi.'}, status=400)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Kapasitas kelas harus berupa angka yang valid.'}, status=400)

    cls_obj.name = name
    if 'code' in data:
        cls_obj.code = str(data.get('code') or '').strip()[:30]
    if 'location' in data:
        cls_obj.location = str(data.get('location') or '').strip()[:150]
    if 'description' in data:
        cls_obj.description = str(data.get('description') or '').strip()
    cls_obj.capacity = capacity

    new_layout_type = str(data.get('layout_type') or cls_obj.layout_type).strip().lower()
    valid_layouts = {k for k, _ in Classroom.LAYOUT_CHOICES}
    if new_layout_type in valid_layouts:
        cls_obj.layout_type = new_layout_type

    regenerate = str(data.get('regenerate_layout') or '').lower() in ('1', 'true', 'yes', 'on')
    if regenerate:
        preset_type = cls_obj.layout_type if cls_obj.layout_type != Classroom.LAYOUT_CUSTOM else Classroom.LAYOUT_ROWS
        cls_obj.layout_config = generate_preset_layout(preset_type, cls_obj.capacity)
    elif isinstance(cls_obj.layout_config, dict):
        cfg = dict(cls_obj.layout_config)
        cfg['layout_type'] = cls_obj.layout_type
        if cls_obj.layout_type != Classroom.LAYOUT_CUSTOM:
            cfg['custom_layout_name'] = ''
        cls_obj.layout_config = cfg

    cls_obj.updated_by = request.user
    cls_obj.save()

    return JsonResponse({
        'status': 'ok',
        'message': f"Data ruang kelas '{cls_obj.name}' berhasil diperbarui.",
        'classroom': _serialize_classroom(cls_obj),
    })


@login_required
@require_POST
def api_classroom_delete(request, pk):
    perms = _get_classroom_permissions(request)
    if not perms['can_delete_classroom']:
        return JsonResponse(
            {'error': 'Hanya Super Admin dan Admin Asrama (atau role berizin) yang dapat menghapus ruang kelas.'},
            status=403,
        )

    cls_obj = get_object_or_404(Classroom, pk=pk)
    cls_name = cls_obj.name
    cls_obj.delete()
    return JsonResponse({
        'status': 'ok',
        'message': f"Ruang kelas '{cls_name}' berhasil dihapus.",
    })


@login_required
@require_POST
def api_classroom_layout_save(request, pk):
    perms = _get_classroom_permissions(request)
    if not perms['can_edit_layout']:
        return JsonResponse(
            {'error': 'Hanya Super Admin dan Admin Asrama (atau role berizin) yang dapat merancang dan menyimpan denah meja & tempat duduk.'},
            status=403,
        )

    cls_obj = get_object_or_404(Classroom, pk=pk)
    data = _parse_json_body(request)

    raw_layout = data.get('layout_config')
    if isinstance(raw_layout, str):
        try:
            raw_layout = json.loads(raw_layout)
        except ValueError:
            return JsonResponse({'error': 'Format JSON denah tidak valid.'}, status=400)

    layout_type = str(data.get('layout_type') or (raw_layout.get('layout_type') if isinstance(raw_layout, dict) else cls_obj.layout_type)).strip().lower()
    valid_layouts = {k for k, _ in Classroom.LAYOUT_CHOICES}
    if layout_type not in valid_layouts:
        layout_type = Classroom.LAYOUT_CUSTOM

    raw_custom_name = data.get('custom_layout_name')
    if raw_custom_name is None and isinstance(raw_layout, dict):
        raw_custom_name = raw_layout.get('custom_layout_name')
    custom_layout_name = str(raw_custom_name or '').strip()[:80]
    if layout_type != Classroom.LAYOUT_CUSTOM:
        custom_layout_name = ''

    clean_layout = sanitize_layout_config(
        raw_layout,
        fallback_type=layout_type,
        fallback_capacity=cls_obj.capacity,
    )
    clean_layout['layout_type'] = layout_type
    clean_layout['custom_layout_name'] = custom_layout_name

    cls_obj.layout_type = layout_type
    cls_obj.layout_config = clean_layout

    sync_capacity = str(data.get('sync_capacity') or '').lower() in ('1', 'true', 'yes', 'on')
    seats_total = count_layout_seats(clean_layout)
    if sync_capacity and seats_total >= 1:
        cls_obj.capacity = seats_total

    cls_obj.updated_by = request.user
    cls_obj.save()

    return JsonResponse({
        'status': 'ok',
        'message': f"Denah '{cls_obj.name}' ({cls_obj.layout_display_name}, {seats_total} kursi) berhasil disimpan.",
        'layout_type': cls_obj.layout_type,
        'layout_type_label': cls_obj.layout_display_name,
        'custom_layout_name': cls_obj.custom_layout_name,
        'layout_seats_count': seats_total,
        'capacity': cls_obj.capacity,
        'layout_config': clean_layout,
    })


@login_required
@require_POST
def api_classroom_layout_preset(request, pk):
    cls_obj = get_object_or_404(Classroom, pk=pk)
    data = _parse_json_body(request)
    layout_type = str(data.get('layout_type') or Classroom.LAYOUT_ROWS).strip().lower()
    try:
        capacity = int(data.get('capacity') or cls_obj.capacity)
    except (TypeError, ValueError):
        capacity = cls_obj.capacity

    options = data.get('options') if isinstance(data.get('options'), dict) else {}
    preset = generate_preset_layout(layout_type, capacity, options=options)
    return JsonResponse({
        'status': 'ok',
        'layout_config': preset,
        'layout_seats_count': count_layout_seats(preset),
    })


def _validate_and_extract_usage_payload(data, exclude_pk=None):
    try:
        classroom_id = int(data.get('classroom_id') or 0)
    except (TypeError, ValueError):
        return None, 'Ruang kelas wajib dipilih.'

    classroom = Classroom.objects.filter(pk=classroom_id).first()
    if not classroom:
        return None, 'Ruang kelas tidak ditemukan.'

    usage_mode = str(data.get('usage_mode') or ClassroomUsage.MODE_DIKLAT).strip().lower()
    if usage_mode not in (ClassroomUsage.MODE_DIKLAT, ClassroomUsage.MODE_CUSTOM):
        usage_mode = ClassroomUsage.MODE_CUSTOM

    training_name = str(data.get('training_name') or '').strip()
    if not training_name:
        return None, 'Nama diklat / kegiatan wajib diisi.'

    start_date = _parse_date(data.get('start_date'))
    end_date = _parse_date(data.get('end_date'))
    if not start_date or not end_date:
        return None, 'Tanggal mulai dan tanggal selesai wajib diisi dengan format yang valid.'
    if end_date < start_date:
        return None, 'Tanggal selesai tidak boleh lebih awal dari tanggal mulai.'

    start_time = _parse_time(data.get('start_time'))
    end_time = _parse_time(data.get('end_time'))
    if (start_time and not end_time) or (end_time and not start_time):
        return None, 'Jika jam diisi, lengkapi Jam Mulai dan Jam Selesai sekaligus.'
    if start_time and end_time and end_time <= start_time:
        return None, 'Jam selesai harus lebih akhir dari jam mulai.'

    try:
        participants_count = max(0, int(data.get('participants_count') or 0))
    except (TypeError, ValueError):
        participants_count = 0

    layout_type = str(data.get('layout_type') or '').strip().lower()
    valid_layouts = {k for k, _ in ClassroomUsage.LAYOUT_OVERRIDE_CHOICES}
    if layout_type not in valid_layouts:
        layout_type = ''

    # Cek bentrok jadwal ruang kelas
    conflicts = ClassroomUsage.find_conflicts(
        classroom_id=classroom.id,
        start_date=start_date,
        end_date=end_date,
        start_time=start_time,
        end_time=end_time,
        exclude_pk=exclude_pk,
    )
    if conflicts:
        c0 = conflicts[0]
        time_info = f" ({c0.start_time.strftime('%H:%M')}-{c0.end_time.strftime('%H:%M')})" if (c0.start_time and c0.end_time) else ''
        return None, (
            f"Jadwal bentrok di kelas '{classroom.name}' dengan '{c0.training_name}' "
            f"pada {c0.start_date.strftime('%d/%m/%Y')} s.d. {c0.end_date.strftime('%d/%m/%Y')}{time_info}."
        )

    return {
        'classroom': classroom,
        'usage_mode': usage_mode,
        'training_name': training_name[:200],
        'source_type': str(data.get('source_type') or '').strip()[:30] if usage_mode == ClassroomUsage.MODE_DIKLAT else '',
        'source_ref': str(data.get('source_ref') or '').strip()[:100] if usage_mode == ClassroomUsage.MODE_DIKLAT else '',
        'start_date': start_date,
        'end_date': end_date,
        'start_time': start_time,
        'end_time': end_time,
        'pic_name': str(data.get('pic_name') or '').strip()[:150],
        'participants_count': participants_count,
        'layout_type': layout_type,
        'notes': str(data.get('notes') or '').strip(),
    }, None


@login_required
def classroom_analytics_view(request):
    """
    Halaman Diagram Analitik Penggunaan Kelas:
    Filter berdasarkan periode tanggal, ruang kelas, dan nama diklat,
    dilengkapi diagram interaktif Chart.js dan tombol ekspor PDF/Excel.
    """
    today = timezone.localdate()
    default_start = today.replace(day=1)
    next_month = (default_start.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    default_end = next_month - datetime.timedelta(days=1)

    start_date = _parse_date(request.GET.get('start_date')) or default_start
    end_date = _parse_date(request.GET.get('end_date')) or default_end
    classroom_filter = (request.GET.get('classroom') or '').strip()
    training_filter = (request.GET.get('training_name') or '').strip()

    report_data = build_classroom_analytics_report(
        start_date=start_date,
        end_date=end_date,
        classroom_id=classroom_filter if classroom_filter.isdigit() else None,
        training_name=training_filter,
    )

    all_classrooms = list(Classroom.objects.order_by('order', 'name'))
    training_suggestions = list(
        ClassroomUsage.objects.values_list('training_name', flat=True)
        .distinct()
        .order_by('training_name')
    )
    perms = _get_classroom_permissions(request)

    context = {
        'report': report_data,
        'report_json': json.dumps(report_data),
        'all_classrooms': all_classrooms,
        'training_suggestions': training_suggestions,
        'classroom_filter': classroom_filter,
        'training_filter': training_filter,
        'today': today,
        'perms_cls': perms,
    }
    return render(request, 'classrooms/analytics.html', context)


@login_required
def classroom_analytics_export_view(request):
    """
    Endpoint ekspor Laporan Analitik & Okupansi Penggunaan Ruang Kelas ke Excel (.xlsx) atau PDF (.pdf)
    mengikuti filter periode tanggal, ruang kelas, dan nama diklat yang dipilih pengguna.
    """
    today = timezone.localdate()
    default_start = today.replace(day=1)
    next_month = (default_start.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
    default_end = next_month - datetime.timedelta(days=1)

    start_date = _parse_date(request.GET.get('start_date')) or default_start
    end_date = _parse_date(request.GET.get('end_date')) or default_end
    classroom_filter = (request.GET.get('classroom') or '').strip()
    training_filter = (request.GET.get('training_name') or '').strip()
    export_fmt = (request.GET.get('format') or 'excel').strip().lower()

    report_data = build_classroom_analytics_report(
        start_date=start_date,
        end_date=end_date,
        classroom_id=classroom_filter if classroom_filter.isdigit() else None,
        training_name=training_filter,
    )
    generated_by = (getattr(request.user, 'full_name', '') or getattr(request.user, 'username', '')).strip()

    if export_fmt == 'pdf':
        pdf_buf = generate_classroom_analytics_pdf(report_data, generated_by=generated_by)
        filename = build_classroom_export_filename(report_data, 'pdf')
        response = HttpResponse(pdf_buf.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    excel_buf = generate_classroom_analytics_excel(report_data, generated_by=generated_by)
    filename = build_classroom_export_filename(report_data, 'xlsx')
    response = HttpResponse(
        excel_buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
@require_POST
def api_classroom_usage_create(request):
    perms = _get_classroom_permissions(request)
    if not perms['can_add_usage']:
        return JsonResponse(
            {'error': 'Hanya Super Admin, Admin Asrama, dan PJ Kelas (atau role berizin) yang dapat menjadwalkan penggunaan ruang kelas.'},
            status=403,
        )

    data = _parse_json_body(request)
    payload, err = _validate_and_extract_usage_payload(data)
    if err:
        return JsonResponse({'error': err}, status=400)

    usage = ClassroomUsage.objects.create(
        **payload,
        created_by=request.user,
        updated_by=request.user,
    )

    return JsonResponse({
        'status': 'ok',
        'message': f"Penggunaan '{usage.classroom.name}' untuk '{usage.training_name}' berhasil dijadwalkan.",
        'usage': _serialize_usage(usage),
    }, status=201)


@login_required
@require_POST
def api_classroom_usage_update(request, pk):
    perms = _get_classroom_permissions(request)
    if not perms['can_edit_usage']:
        return JsonResponse(
            {'error': 'Hanya Super Admin, Admin Asrama, dan PJ Kelas (atau role berizin) yang dapat mengubah jadwal penggunaan ruang kelas.'},
            status=403,
        )

    usage = get_object_or_404(ClassroomUsage, pk=pk)
    data = _parse_json_body(request)
    payload, err = _validate_and_extract_usage_payload(data, exclude_pk=usage.pk)
    if err:
        return JsonResponse({'error': err}, status=400)

    for field, val in payload.items():
        setattr(usage, field, val)
    usage.updated_by = request.user
    usage.save()

    return JsonResponse({
        'status': 'ok',
        'message': f"Jadwal penggunaan '{usage.classroom.name}' untuk '{usage.training_name}' berhasil diperbarui.",
        'usage': _serialize_usage(usage),
    })


@login_required
@require_POST
def api_classroom_usage_delete(request, pk):
    perms = _get_classroom_permissions(request)
    if not perms['can_delete_usage']:
        return JsonResponse(
            {'error': 'Hanya Super Admin, Admin Asrama, dan PJ Kelas (atau role berizin) yang dapat menghapus jadwal penggunaan ruang kelas.'},
            status=403,
        )

    usage = get_object_or_404(ClassroomUsage, pk=pk)
    label = f"{usage.classroom.name} - {usage.training_name}"
    usage.delete()

    return JsonResponse({
        'status': 'ok',
        'message': f"Jadwal penggunaan '{label}' berhasil dihapus.",
    })
