import hashlib
import json
import sys
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny
from rest_framework import status
from django.shortcuts import render, redirect
from django.template.loader import render_to_string
from django.urls import reverse
from django.http import HttpResponse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Count
from django.utils import timezone

from .models import (
    DisplayConfig, DashboardColumnConfig, ChangeStamp,
    SADEWA_MENU_GROUPS, AVAILABLE_SLIDE_TEMPLATES, default_display_slides
)
from access.models import DisplayAccess
from access.permissions import can_do
from food.models import TodayMenu, PaidFoodItem, FoodAllergy, MenuPoll, FoodQCInspection, FoodMenu, PaidFoodOrder
from info.models import Facility, Documentation, Document, InventoryItem
from workorders.models import LaporPAReport
from rooms.models import RoomHistory, Room, Building
from facilitycare.models import CareReport


SLIDE_PARTIAL_TEMPLATES = {
    'today_menu': 'display/partials/slide_today_menu.html',
    'facilities': 'display/partials/slide_facilities.html',
    'documentation': 'display/partials/slide_documentation.html',
    'paid_food': 'display/partials/slide_paid_food.html',
    'allergies': 'display/partials/slide_allergies.html',
    'trainings': 'display/partials/slide_trainings.html',
    'mapping_room': 'display/partials/slide_mapping_room.html',
    'room_history': 'display/partials/slide_room_history.html',
    'food_poll': 'display/partials/slide_food_poll.html',
    'food_qc': 'display/partials/slide_food_qc.html',
    'paid_food_orders': 'display/partials/slide_paid_food_orders.html',
    'documents': 'display/partials/slide_documents.html',
    'inventory_rooms': 'display/partials/slide_inventory_rooms.html',
    'workorders': 'display/partials/slide_workorders.html',
    'facility_care': 'display/partials/slide_facility_care.html',
    'today_officers': 'display/partials/slide_today_officers.html',
}


def get_live_versions_snapshot():
    """
    Mengembalikan (versions_dict, server_date_iso, deterministic_etag) untuk sinkronisasi live Display.
    """
    today_iso = timezone.localdate().isoformat()
    stamps = ChangeStamp.objects.all().order_by('component')
    versions = {stamp.component: int(stamp.version) for stamp in stamps}
    payload_str = json.dumps({'versions': versions, 'server_date': today_iso}, sort_keys=True)
    etag_hash = hashlib.md5(payload_str.encode('utf-8')).hexdigest()
    etag = f'"{etag_hash}"'
    return versions, today_iso, etag


def build_display_slide_context(slide_ids=None, today=None):
    """
    Menyiapkan data konteks untuk slide-slide Display yang diminta (atau seluruh slide jika slide_ids=None).
    Digunakan bersama oleh display_fullscreen_view dan DisplaySlidesContentAPIView agar tampilan selalu identik.
    """
    if today is None:
        today = timezone.localdate()

    requested = set(SLIDE_PARTIAL_TEMPLATES.keys()) if slide_ids is None else (set(slide_ids) & set(SLIDE_PARTIAL_TEMPLATES.keys()))
    ctx = {'today': today}

    if 'today_menu' in requested:
        today_menus_qs = TodayMenu.objects.filter(date=today).prefetch_related('menus')
        ctx['today_menus_dict'] = {tm.meal_time: tm for tm in today_menus_qs}

    if 'facilities' in requested:
        ctx['facilities'] = Facility.objects.all().order_by('order', 'name')[:8]

    if 'documentation' in requested:
        ctx['documentations'] = Documentation.objects.all().order_by('order', '-id')[:8]

    if 'paid_food' in requested:
        ctx['paid_items'] = PaidFoodItem.objects.filter(is_available=True).order_by('category', 'name')[:8]

    if 'allergies' in requested:
        ctx['allergies'] = FoodAllergy.objects.all().order_by('-id')[:6]

    if 'trainings' in requested:
        from bookings.views import get_current_trainings_data
        current_trainings_data = get_current_trainings_data(selected_date=today, status_filter='running')
        running_trainings = current_trainings_data.get('running_trainings', [])
        ctx['current_trainings'] = [
            item for item in running_trainings
            if item.get('running_state') == 'running'
            and item.get('has_training_name')
            and (item.get('training_name') or '').strip() not in ('', '-', '--', '—')
            and item.get('check_in') is not None
            and item.get('check_out') is not None
            and item['check_in'] <= today <= item['check_out']
        ]

    if 'food_poll' in requested:
        active_food_menus = list(FoodMenu.objects.filter(is_active=True))
        vote_map = dict(
            MenuPoll.objects.filter(date=today)
            .values_list('menu_id')
            .annotate(cnt=Count('id'))
        )
        ctx['poll_results'] = [{'menu': m, 'votes': vote_map.get(m.id, 0)} for m in active_food_menus]

    if 'food_qc' in requested:
        ctx['qc_inspections'] = FoodQCInspection.objects.filter(date=today).select_related('inspector').order_by('meal_time')

    if 'documents' in requested:
        ctx['documents'] = Document.objects.all().order_by('-updated_at')[:6]

    if 'workorders' in requested:
        ctx['workorders'] = LaporPAReport.objects.select_related('officer').order_by('-created_at')[:6]

    if 'room_history' in requested:
        ctx['room_histories'] = RoomHistory.objects.select_related(
            'room', 'room__building', 'bed', 'by_user'
        ).order_by('-created_at')[:8]

    if 'paid_food_orders' in requested:
        ctx['paid_orders'] = PaidFoodOrder.objects.all().order_by('-created_at')[:6]

    if 'inventory_rooms' in requested:
        ctx['inventory_items'] = InventoryItem.objects.select_related('room').order_by('-updated_at')[:8]

    if 'facility_care' in requested:
        ctx['care_reports'] = CareReport.objects.select_related(
            'care_state__building', 'care_state__template', 'officer'
        ).order_by('-check_date', '-created_at')[:6]

    if 'today_officers' in requested:
        from attendance.models import AttendanceSession
        today_officers_qs = AttendanceSession.objects.select_related('officer').filter(
            work_date=today
        ).order_by('-departure_at', '-id')
        today_officers = []
        for s in today_officers_qs:
            s.officer_name = (
                s.officer.full_name
                if (s.officer and s.officer.full_name)
                else (s.officer.username if s.officer else getattr(s, 'officer_name_snapshot', 'Petugas'))
            )
            s.officer_phone = s.officer.phone_wa if (s.officer and s.officer.phone_wa) else ''
            s.is_on_duty = bool(s.departure_at and not s.return_at)
            s.has_profile_photo = False
            s.profile_photo_url = ''
            if s.officer and s.officer.profile_photo:
                try:
                    s.profile_photo_url = s.officer.profile_photo.url
                    s.has_profile_photo = True
                except Exception:
                    pass
            s.attendance_photo_url = ''
            if s.departure_photo:
                try:
                    s.attendance_photo_url = s.departure_photo.url
                except Exception:
                    pass
            elif s.return_photo:
                try:
                    s.attendance_photo_url = s.return_photo.url
                except Exception:
                    pass
            s.photo_url = s.profile_photo_url or s.attendance_photo_url
            today_officers.append(s)
        ctx['today_officers'] = today_officers

    if 'mapping_room' in requested:
        from rooms.views import get_mapping_buildings_data
        ctx['mapping_buildings'] = get_mapping_buildings_data()

    return ctx


class DisplayLiveVersionAPIView(APIView):
    """
    Endpoint pembaruan data live Display (F-DP-4, Bab 21.1).
    Mengembalikan peta versi ChangeStamp seluruh komponen beserta tanggal server.
    Mendukung ETag deterministik / 304 Not Modified untuk menghemat bandwidth.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        if 'test' not in sys.argv:
            try:
                from bookings.services import process_auto_checkin_checkout
                process_auto_checkin_checkout(force=False)
            except Exception:
                pass

        versions, server_date, etag = get_live_versions_snapshot()
        if_none_match = request.headers.get('If-None-Match')
        if if_none_match == etag:
            resp_304 = HttpResponse(status=304)
            resp_304['ETag'] = etag
            resp_304['Cache-Control'] = 'no-cache, must-revalidate'
            return resp_304

        response = Response({'versions': versions, 'server_date': server_date})
        response['ETag'] = etag
        response['Cache-Control'] = 'no-cache, must-revalidate'
        return response


class DisplaySlidesContentAPIView(APIView):
    """
    Endpoint pembaruan konten HTML per slide secara real-time tanpa reload halaman penuh.
    Hanya mengambil dan merender slide yang terdampak perubahan data.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        raw_slides = request.query_params.get('slides', '').strip()
        if raw_slides:
            requested = [
                sid.strip() for sid in raw_slides.split(',')
                if sid.strip() in SLIDE_PARTIAL_TEMPLATES
            ]
        else:
            requested = list(SLIDE_PARTIAL_TEMPLATES.keys())

        today = timezone.localdate()
        ctx = build_display_slide_context(requested, today=today)
        rendered = {}
        for sid in requested:
            rendered[sid] = render_to_string(SLIDE_PARTIAL_TEMPLATES[sid], ctx, request=request)

        response = Response({
            'slides': rendered,
            'server_date': today.isoformat(),
        })
        response['Cache-Control'] = 'no-store, no-cache, must-revalidate'
        return response


class DisplayConfigAPIView(APIView):
    """
    Mengambil dan menyimpan konfigurasi slideshow Display (F-DP-1, F-DP-2, B16).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        scope = request.query_params.get('scope', 'global')
        config = DisplayConfig.objects.filter(scope=scope).first()
        if not config:
            config, _ = DisplayConfig.objects.get_or_create(scope='global')
        return Response({
            'scope': config.scope,
            'control_mode': config.control_mode,
            'auto_scroll': config.auto_scroll,
            'default_duration': config.default_duration,
            'default_transition': config.default_transition,
            'slides': config.slides,
            'version': config.version,
            'updated_at': config.updated_at,
        })

    def put(self, request):
        if not request.user.is_authenticated:
            return Response({'error': 'Autentikasi diperlukan.'}, status=status.HTTP_401_UNAUTHORIZED)

        is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
        user_role = getattr(request.user, 'role', '')
        scope = request.data.get('scope', 'global')

        # Cek wewenang
        if not is_admin:
            access = _get_display_access_for_role(user_role)
            if not (access and access.controls_own and scope == user_role):
                return Response({'error': 'Tidak memiliki hak mengubah konfigurasi Display ini.'}, status=status.HTTP_403_FORBIDDEN)

        config, _ = DisplayConfig.objects.get_or_create(scope=scope)

        if 'control_mode' in request.data and is_admin:
            config.control_mode = request.data.get('control_mode')
        if 'auto_scroll' in request.data:
            config.auto_scroll = bool(request.data.get('auto_scroll'))
        if 'default_duration' in request.data:
            try:
                config.default_duration = max(3, min(300, int(request.data.get('default_duration'))))
            except (ValueError, TypeError):
                pass
        if 'default_transition' in request.data:
            config.default_transition = request.data.get('default_transition')

        slides = request.data.get('slides')
        if slides is not None:
            config.slides = slides

        try:
            config.save()
            ChangeStamp.bump('config')
            return Response({
                'message': 'Konfigurasi Display berhasil disimpan.',
                'scope': config.scope,
                'control_mode': config.control_mode,
                'auto_scroll': config.auto_scroll,
                'default_duration': config.default_duration,
                'default_transition': config.default_transition,
                'slides': config.slides,
                'version': config.version,
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


def _get_display_access_for_role(role_code):
    """Mencari DisplayAccess untuk kode role (exact match dengan fallback case-insensitive)."""
    if not role_code:
        return None
    return (
        DisplayAccess.objects.filter(role=role_code).first()
        or DisplayAccess.objects.filter(role__iexact=role_code).first()
    )


def sync_display_access_roles():
    """
    Menyinkronkan daftar DisplayAccess secara otomatis terhadap seluruh RoleDefinition
    (role bawaan sistem + seluruh role tambahan/kustom) serta role aktif pada tabel User.
    Mengembalikan (role_entries, role_access_list) yang terurut rapi.
    """
    from accounts.models import RoleDefinition, User

    RoleDefinition.ensure_default_roles()

    roles_by_code = {}
    for rd in RoleDefinition.objects.all().order_by('-is_system', 'name'):
        code = (rd.code or '').strip()
        if not code:
            continue
        roles_by_code[code] = {
            'code': code,
            'label': 'Super Admin' if code == 'Admin' else (rd.name or code),
            'description': (rd.description or '').strip(),
            'is_system': bool(rd.is_system),
        }

    # Pastikan role apa pun yang masih digunakan oleh akun User juga selalu ikut terdaftar
    existing_lower = {c.lower() for c in roles_by_code.keys()}
    for u_role in User.objects.exclude(role='').values_list('role', flat=True).distinct():
        code = (u_role or '').strip()
        if code and code.lower() not in existing_lower:
            roles_by_code[code] = {
                'code': code,
                'label': 'Super Admin' if code.lower() == 'admin' else code,
                'description': '',
                'is_system': False,
            }
            existing_lower.add(code.lower())

    def _sort_key(entry):
        is_admin_entry = entry['code'].lower() == 'admin'
        return (
            0 if is_admin_entry else (1 if entry['is_system'] else 2),
            entry['label'].lower(),
        )

    role_entries = sorted(roles_by_code.values(), key=_sort_key)
    active_codes = {e['code'] for e in role_entries}

    # Bersihkan baris DisplayAccess yatim (misal role lama/custom yang sudah dihapus)
    if active_codes:
        DisplayAccess.objects.exclude(role__in=active_codes).delete()

    existing_da = {da.role: da for da in DisplayAccess.objects.filter(role__in=active_codes)}
    role_access_list = []
    for entry in role_entries:
        code = entry['code']
        is_admin_entry = code.lower() == 'admin'
        da = existing_da.get(code)
        if da is None:
            da, _ = DisplayAccess.objects.get_or_create(
                role=code,
                defaults={
                    'can_open': is_admin_entry,
                    'controls_own': is_admin_entry,
                },
            )
        elif is_admin_entry and (not da.can_open or not da.controls_own):
            da.can_open = True
            da.controls_own = True
            da.save(update_fields=['can_open', 'controls_own'])

        da.display_name = entry['label']
        da.role_description = entry['description']
        da.is_system_role = entry['is_system']
        role_access_list.append(da)

    return role_entries, role_access_list


class DashboardColumnsAPIView(APIView):
    """
    Konfigurasi kolom tabel Dashboard (F-DK-2, B14).
    Minimal satu kolom harus aktif. Hanya Admin yang boleh mengubah.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        col_config = DashboardColumnConfig.objects.first()
        if not col_config:
            col_config = DashboardColumnConfig.objects.create()
        return Response({
            'columns': col_config.columns,
            'version': col_config.version,
        })

    def put(self, request):
        if not (request.user.is_authenticated and (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin')):
            return Response({'error': 'Hanya Admin yang dapat menyimpan konfigurasi kolom.'}, status=status.HTTP_403_FORBIDDEN)

        col_config = DashboardColumnConfig.objects.first()
        if not col_config:
            col_config = DashboardColumnConfig()

        columns = request.data.get('columns')
        if columns is not None:
            col_config.columns = columns

        try:
            col_config.save()
            ChangeStamp.bump('columns')
            return Response({
                'message': 'Konfigurasi kolom Dashboard berhasil disimpan.',
                'columns': col_config.columns,
                'version': col_config.version,
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


def display_fullscreen_view(request):
    """
    Halaman tayangan layar Display monitor / Smart TV (PRD Bab 6).
    Mendukung konfigurasi terpusat atau per-role, auto scroll, arah transisi ke atas/ke samping,
    serta komponen interaktif real-time.
    """
    global_config = DisplayConfig.objects.filter(scope='global').first()
    if not global_config:
        global_config = DisplayConfig.objects.create(scope='global')

    requested_scope = request.GET.get('scope')
    if not requested_scope:
        if global_config.control_mode == DisplayConfig.CONTROL_ROLE and request.user.is_authenticated:
            user_role = getattr(request.user, 'role', '')
            if user_role and DisplayConfig.objects.filter(scope=user_role).exists():
                requested_scope = user_role
            else:
                requested_scope = 'global'
        else:
            requested_scope = 'global'

    config = DisplayConfig.objects.filter(scope=requested_scope).first()
    if not config:
        config = global_config

    today = timezone.localdate()
    slide_ctx = build_display_slide_context(None, today=today)
    initial_versions, initial_server_date, _ = get_live_versions_snapshot()
    from analytics.models import AnalyticsSetting
    analytics_setting = AnalyticsSetting.get_settings()
    target_occupancy = analytics_setting.target_occupancy
    display_cards = analytics_setting.get_display_cards_map()
    display_charts = analytics_setting.get_display_charts_map()

    # Evaluasi hak akses diagram untuk scope/user saat ini
    from access.permissions import can_view, get_role_view_permission, build_permission_cache, get_request_permission_cache
    user = request.user if request.user.is_authenticated else None
    if user:
        is_admin_user = user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
        perm_cache = None if is_admin_user else get_request_permission_cache(request, user)
        disp_can_occupancy = is_admin_user or can_view(user, 'menubar_kamar', cache=perm_cache) or can_view(user, 'dashboard', cache=perm_cache)
        disp_can_maintenance = is_admin_user or can_view(user, 'menubar_pemeliharaan', cache=perm_cache) or can_view(user, 'damage_report', cache=perm_cache)
        disp_can_revenue = is_admin_user or can_view(user, 'menubar_keuangan', cache=perm_cache) or can_view(user, 'invoices', cache=perm_cache)
        disp_can_attendance = is_admin_user or (can_view(user, 'menubar_presensi', cache=perm_cache) and can_view(user, 'attendance', cache=perm_cache))
    elif requested_scope and requested_scope.lower() != 'global':
        r = requested_scope
        is_admin_role = str(r).lower() == 'admin'
        perm_cache = None if is_admin_role else build_permission_cache(roles=[r])
        disp_can_occupancy = is_admin_role or get_role_view_permission(r, 'menubar_kamar', cache=perm_cache) or get_role_view_permission(r, 'dashboard', cache=perm_cache)
        disp_can_maintenance = is_admin_role or get_role_view_permission(r, 'menubar_pemeliharaan', cache=perm_cache) or get_role_view_permission(r, 'damage_report', cache=perm_cache)
        disp_can_revenue = is_admin_role or get_role_view_permission(r, 'menubar_keuangan', cache=perm_cache) or get_role_view_permission(r, 'invoices', cache=perm_cache)
        disp_can_attendance = is_admin_role or (get_role_view_permission(r, 'menubar_presensi', cache=perm_cache) and get_role_view_permission(r, 'attendance', cache=perm_cache))
    else:
        disp_can_occupancy = True
        disp_can_maintenance = True
        disp_can_revenue = False
        disp_can_attendance = True

    is_admin = request.user.is_authenticated and (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin')
    can_manage = is_admin
    if request.user.is_authenticated and not can_manage:
        da = _get_display_access_for_role(getattr(request.user, 'role', ''))
        if da and da.controls_own:
            can_manage = True

    context = {
        'scope': requested_scope,
        'config': config,
        'global_config': global_config,
        'slides': config.slides,
        'slides_json': json.dumps(config.slides),
        'initial_versions_json': json.dumps(initial_versions),
        'initial_server_date': initial_server_date,
        'can_manage_display': can_manage,
        'target_occupancy': target_occupancy,
        'display_cards': display_cards,
        'display_charts': display_charts,
        'disp_can_occupancy': disp_can_occupancy,
        'disp_can_maintenance': disp_can_maintenance,
        'disp_can_revenue': disp_can_revenue,
        'disp_can_attendance': disp_can_attendance,
    }
    context.update(slide_ctx)

    response = render(request, 'display/fullscreen.html', context)
    response['Cache-Control'] = 'no-store, no-cache, must-revalidate'
    return response


@login_required
def display_settings_view(request):
    """
    Halaman Pengaturan & Kontrol Layar Display (Smart TV / Monitor).
    - Kontrol display: Admin (terpusat) atau masing-masing role (mandiri)
    - Pengaturan pemilihan menu dan sub menu yang dijadikan slide
    - Pengaturan durasi per slide (3 - 300 detik)
    - Pengaturan Auto Scroll (on/off)
    - Pengaturan arah scroll / transisi per slide: Ke Samping (Horizontal) atau Ke Atas (Vertikal)
    """
    is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
    user_role = getattr(request.user, 'role', '')

    user_display_access = _get_display_access_for_role(user_role)
    can_control = is_admin or (user_display_access and user_display_access.controls_own) or can_do(request.user, 'display_settings', 'view')

    if not can_control:
        messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah pengaturan Display.')
        return redirect('dashboard')

    role_entries, role_access_list = sync_display_access_roles()
    role_labels_by_code = {r['code']: r['label'] for r in role_entries}

    requested_scope = request.GET.get('scope', 'global')
    if not is_admin:
        requested_scope = user_role

    config = DisplayConfig.objects.filter(scope=requested_scope).first()
    if not config:
        config = DisplayConfig.objects.create(scope=requested_scope)

    global_config = DisplayConfig.objects.filter(scope='global').first()
    if not global_config:
        global_config = DisplayConfig.objects.create(scope='global')

    if request.method == 'POST':
        action = request.POST.get('action')

        # 1. Update Mode Kontrol Display (Admin vs Role)
        if action == 'update_control_mode':
            if not is_admin:
                messages.error(request, 'Hanya Admin yang dapat mengubah mode kontrol display.')
                return redirect(f"{reverse('display_settings')}?scope={requested_scope}")

            control_mode = request.POST.get('control_mode', DisplayConfig.CONTROL_ADMIN)
            if control_mode in [DisplayConfig.CONTROL_ADMIN, DisplayConfig.CONTROL_ROLE]:
                global_config.control_mode = control_mode
                global_config.save()
                config.control_mode = control_mode
                config.save()
                ChangeStamp.bump('config')
                label = 'Terpusat oleh Admin' if control_mode == 'admin' else 'Masing-Masing Role'
                messages.success(request, f"Mode kontrol display berhasil diubah menjadi: {label}.")
            return redirect(f"{reverse('display_settings')}?scope={requested_scope}")

        # 2. Update Hak Akses Role Display (seluruh role dinamis dari RoleDefinition & User)
        elif action == 'update_role_access':
            if not is_admin:
                messages.error(request, 'Hanya Admin yang dapat mengubah hak akses role.')
                return redirect(f"{reverse('display_settings')}?scope={requested_scope}")

            for entry in role_entries:
                r = entry['code']
                can_open = request.POST.get(f'can_open_{r}') in ['1', 'on', 'true']
                controls_own = request.POST.get(f'controls_own_{r}') in ['1', 'on', 'true']
                if r.lower() == 'admin':
                    can_open = True
                    controls_own = True
                DisplayAccess.objects.update_or_create(
                    role=r,
                    defaults={'can_open': can_open, 'controls_own': controls_own}
                )
            ChangeStamp.bump('config')
            messages.success(request, "Pengaturan hak buka dan kontrol mandiri role berhasil disimpan!")
            return redirect(f"{reverse('display_settings')}?scope={requested_scope}")

        # 3. Update Konfigurasi Slide (Menu, Submenu, Durasi, Auto Scroll, Transisi Arah)
        elif action == 'update_slides_config':
            config.auto_scroll = request.POST.get('auto_scroll') in ['1', 'on', 'true']
            try:
                def_dur = int(request.POST.get('default_duration', 15) or 15)
                config.default_duration = max(3, min(300, def_dur))
            except (ValueError, TypeError):
                config.default_duration = 15

            def_trans = request.POST.get('default_transition', 'horizontal')
            if def_trans in ['horizontal', 'vertical', 'fade']:
                config.default_transition = def_trans

            slides_payload = request.POST.get('slides_json')
            new_slides = []

            if slides_payload:
                try:
                    parsed_slides = json.loads(slides_payload)
                    seen_ids = set()
                    for idx, item in enumerate(parsed_slides):
                        s_id = str(item.get('id', '')).strip()
                        if not s_id:
                            s_id = f"slide_{idx+1}"

                        base_id = s_id
                        counter = 1
                        while s_id in seen_ids:
                            s_id = f"{base_id}_{counter}"
                            counter += 1
                        seen_ids.add(s_id)

                        s_label = str(item.get('label', s_id))[:100]
                        try:
                            s_dur = int(item.get('duration', config.default_duration) or config.default_duration)
                            s_dur = max(3, min(300, s_dur))
                        except (ValueError, TypeError):
                            s_dur = config.default_duration

                        s_trans = item.get('transition', config.default_transition)
                        if s_trans not in ['horizontal', 'vertical', 'fade']:
                            s_trans = config.default_transition

                        s_auto = item.get('auto_scroll', True)
                        if isinstance(s_auto, str):
                            s_auto = s_auto.lower() in ['1', 'true', 'on']

                        s_enabled = item.get('enabled', True)
                        if isinstance(s_enabled, str):
                            s_enabled = s_enabled.lower() in ['1', 'true', 'on']

                        new_slides.append({
                            'id': s_id,
                            'label': s_label,
                            'menu_name': item.get('menu_name', 'Menu Asrama'),
                            'submenu_name': item.get('submenu_name', s_label),
                            'enabled': s_enabled,
                            'duration': s_dur,
                            'transition': s_trans,
                            'auto_scroll': s_auto,
                            'order': idx + 1,
                        })
                except Exception:
                    pass

            # Fallback jika slides_json tidak digunakan
            if not new_slides:
                slide_ids = request.POST.getlist('slide_id')
                seen_ids = set()
                for idx, s_id in enumerate(slide_ids, 1):
                    if not s_id:
                        s_id = f"slide_{idx}"
                    base_id = s_id
                    c_idx = 1
                    while s_id in seen_ids:
                        s_id = f"{base_id}_{c_idx}"
                        c_idx += 1
                    seen_ids.add(s_id)

                    s_label = request.POST.get(f'label_{s_id}', s_id)[:100]
                    s_enabled = request.POST.get(f'enabled_{s_id}') in ['1', 'on', 'true']
                    try:
                        s_dur = int(request.POST.get(f'duration_{s_id}', config.default_duration) or config.default_duration)
                        s_dur = max(3, min(300, s_dur))
                    except (ValueError, TypeError):
                        s_dur = config.default_duration

                    s_trans = request.POST.get(f'transition_{s_id}', config.default_transition)
                    if s_trans not in ['horizontal', 'vertical', 'fade']:
                        s_trans = config.default_transition

                    s_auto = request.POST.get(f'auto_scroll_{s_id}') in ['1', 'on', 'true']
                    m_name = request.POST.get(f'menu_name_{s_id}', 'Menu Asrama')
                    sm_name = request.POST.get(f'submenu_name_{s_id}', s_label)

                    new_slides.append({
                        'id': s_id,
                        'label': s_label,
                        'menu_name': m_name,
                        'submenu_name': sm_name,
                        'enabled': s_enabled,
                        'duration': s_dur,
                        'transition': s_trans,
                        'auto_scroll': s_auto,
                        'order': idx,
                    })

            if new_slides:
                config.slides = new_slides

            try:
                config.save()
                ChangeStamp.bump('config')
                messages.success(request, f"Pengaturan tayangan display ({requested_scope}) berhasil disimpan!")
            except Exception as e:
                messages.error(request, f"Gagal menyimpan konfigurasi: {e}")

            return redirect(f"{reverse('display_settings')}?scope={requested_scope}")

        # 4. Reset Slides ke Bawaan
        elif action == 'reset_slides':
            config.slides = default_display_slides()
            config.auto_scroll = True
            config.default_duration = 15
            config.default_transition = 'horizontal'
            config.save()
            ChangeStamp.bump('config')
            messages.success(request, f"Daftar slide display ({requested_scope}) berhasil direset ke susunan awal!")
            return redirect(f"{reverse('display_settings')}?scope={requested_scope}")

    if is_admin:
        available_scopes = [{'key': 'global', 'label': 'Global (Seluruh Layar Display)'}]
        for entry in role_entries:
            if entry['code'].lower() != 'admin':
                available_scopes.append({
                    'key': entry['code'],
                    'label': f"Display Khusus Role: {entry['label']}",
                })
    else:
        user_role_label = role_labels_by_code.get(user_role, user_role)
        available_scopes = [{
            'key': user_role,
            'label': f"Display Khusus Role: {user_role_label}",
        }]

    return render(request, 'display/settings.html', {
        'config': config,
        'global_config': global_config,
        'selected_scope': requested_scope,
        'available_scopes': available_scopes,
        'role_access_list': role_access_list,
        'is_admin': is_admin,
        'menu_groups': SADEWA_MENU_GROUPS,
        'menu_groups_json': json.dumps(SADEWA_MENU_GROUPS),
        'all_submenus': AVAILABLE_SLIDE_TEMPLATES,
        'all_submenus_json': json.dumps(AVAILABLE_SLIDE_TEMPLATES),
        'available_slide_templates': json.dumps(AVAILABLE_SLIDE_TEMPLATES),
        'slides_json': json.dumps(config.slides),
    })
