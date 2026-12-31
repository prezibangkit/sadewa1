import json
from django.http import JsonResponse
from django.shortcuts import redirect
from django.contrib import messages
from .permissions import can_view, can_do, resolve_path_permissions, get_request_permission_cache

PUBLIC_PATH_PREFIXES = (
    '/login/',
    '/register/',
    '/logout/',
    '/akun/ganti-password/',
    '/akun/kembali-admin/',
    '/pesan-kamar/',
    '/pinjam-barang/',
    '/diklat/',
    '/pesan-makanan/',
    '/makanan/public-qr.png',
    '/api/food/public/',
    '/api/availability/',
    '/api/bookings/public/',
    '/api/diklat/',
    '/api/display/live/',
    '/api/display/slides-content/',
    '/api/rooms/summary/',
    '/static/',
    '/media/',
    '/sw.js',
    '/manifest.json',
    '/favicon.ico',
    '/admin/',
)


class RoleAccessControlMiddleware:
    """
    Middleware penegakan hak akses Role (Lihat, Ubah, Tambah, Hapus)
    pada Menubar, Sub Menu, dan Tabel yang dikonfigurasi oleh Super Admin.
    Admin / Super Admin selalu memiliki akses penuh tanpa pembatasan.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path or '/'

        # Lewati rute publik
        for prefix in PUBLIC_PATH_PREFIXES:
            if path.startswith(prefix):
                return self.get_response(request)

        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated:
            return self.get_response(request)

        is_impersonating = bool(request.session.get('is_impersonating') and request.session.get('impersonator_id'))
        if is_impersonating:
            user._is_impersonated_by_admin = True
            if path.startswith('/administrasi/akun/'):
                return self.get_response(request)

        # Penegakan masa sewa aktif khusus penghuni asrama (lewati jika Admin sedang menerobos masuk)
        if user.is_authenticated and request.session.get('is_resident') and not is_impersonating:
            check_out_str = request.session.get('resident_check_out')
            check_in_str = request.session.get('resident_check_in')
            if check_out_str:
                from django.utils import timezone
                import datetime
                try:
                    today = timezone.localdate()
                    co_date = datetime.date.fromisoformat(check_out_str)
                    ci_date = datetime.date.fromisoformat(check_in_str) if check_in_str else None
                    if today > co_date or (ci_date and today < ci_date):
                        from django.contrib.auth import logout
                        from accounts.services import cleanup_expired_resident_accounts
                        logout(request)
                        cleanup_expired_resident_accounts(today=today)
                        messages.warning(
                            request,
                            'Masa sewa/menginap Anda sudah tidak aktif. Akun dan sesi login penghuni telah dinonaktifkan.'
                        )
                        return redirect('login_resident')
                except Exception:
                    pass

        # Super Admin / Admin selalu bebas mengakses seluruh fitur dan endpoint
        if user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin':
            return self.get_response(request)

        # Evaluasi endpoint API internal untuk role selain Admin
        perm_cache = get_request_permission_cache(request, user)
        if path.startswith('/api/'):
            api_rule = self._resolve_api_rule(path, request)
            if api_rule:
                submenu_key, table_key, action = api_rule
                allowed = can_do(user, submenu_key, action, cache=perm_cache) and (
                    can_do(user, table_key, action, cache=perm_cache) if table_key else True
                )
                if not allowed and path.startswith('/api/display/config/'):
                    from .models import DisplayAccess
                    user_role = getattr(user, 'role', '')
                    if user_role and DisplayAccess.objects.filter(role__iexact=user_role, controls_own=True).exists():
                        allowed = True
                if not allowed:
                    action_labels = {
                        'view': 'Lihat',
                        'edit': 'Ubah',
                        'add': 'Tambah',
                        'delete': 'Hapus',
                    }
                    lbl = action_labels.get(action, action)
                    return JsonResponse(
                        {'error': f'Akses ditolak: Role Anda tidak memiliki izin "{lbl}" pada modul/tabel ini.'},
                        status=403
                    )
            return self.get_response(request)

        # Evaluasi halaman (Menubar / Sub Menu / Tabel) untuk role selain Admin
        page_access = resolve_path_permissions(user, path, cache=perm_cache)
        if not page_access:
            return self.get_response(request)

        # Cek hak akses Lihat (GET)
        if request.method in ('GET', 'HEAD', 'OPTIONS'):
            if not page_access['view'] and path != '/':
                messages.error(
                    request,
                    'Akses ditolak: Role Anda tidak memiliki izin "Lihat" untuk membuka menu tersebut.'
                )
                return redirect('dashboard')
            return self.get_response(request)

        # Cek hak akses Aksi (POST / PUT / PATCH / DELETE) pada halaman
        req_action = self._detect_post_action(request)
        if not page_access.get(req_action, True):
            action_labels = {
                'view': 'Lihat',
                'edit': 'Ubah',
                'add': 'Tambah',
                'delete': 'Hapus',
            }
            lbl = action_labels.get(req_action, req_action)
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', '') or request.content_type == 'application/json':
                return JsonResponse(
                    {'error': f'Akses ditolak: Role Anda tidak memiliki izin "{lbl}" pada menu/tabel ini.'},
                    status=403
                )
            messages.error(
                request,
                f'Akses ditolak: Role Anda tidak memiliki izin "{lbl}" pada menu atau tabel ini.'
            )
            return redirect(path)

        return self.get_response(request)

    def _detect_post_action(self, request):
        if request.method == 'DELETE':
            return 'delete'
        if request.method in ('PUT', 'PATCH'):
            return 'edit'

        if (
            request.path.startswith('/informasi/inventaris/rumah-tangga/keluar/')
            or request.path.startswith('/kehadiran/rekap/export/')
            or request.path.startswith('/kehadiran/jadwal-piket/export/')
            or request.path.startswith('/informasi/dokumen/nodin/export-draft/')
        ):
            return 'view'

        act_param = str(
            request.POST.get('action')
            or request.POST.get('action_type')
            or ''
        ).lower().strip()

        if act_param in ('delete', 'bulk_delete', 'hapus', 'remove', 'cancel', 'batalkan', 'deactivate'):
            return 'delete'
        if act_param in ('edit', 'ubah', 'update', 'update_condition_percentage', 'update_role', 'approve', 'confirm', 'status', 'update_menu_permissions', 'mark_all_read', 'read', 'mark_read'):
            return 'edit'
        if act_param in ('order', 'pesan', 'vote', 'vote_poll', 'filter', 'search'):
            return 'view'
        return 'add'

    def _resolve_api_rule(self, path, request):
        method = request.method.upper()
        if method in ('GET', 'HEAD', 'OPTIONS'):
            return None

        if path.startswith('/api/rooms/create/') or '/beds/create/' in path:
            return ('mapping_room', 'room_management', 'add')
        if path.startswith('/api/rooms/') and path.endswith('/delete/'):
            return ('mapping_room', 'room_management', 'delete')
        if path.startswith('/api/rooms/'):
            return ('mapping_room', 'tbl_mapping_room', 'edit')
        if path.startswith('/api/buildings/'):
            return ('dashboard', 'tbl_dashboard_summary', 'edit')
        if path.startswith('/api/bookings/bulk-checkin/'):
            return ('bulk_checkin', 'tbl_bulk_checkin', 'add')
        if path.startswith('/api/bookings/to-requests/'):
            if path.endswith('/to-requests/'):
                return ('to_quota_list', 'tbl_to_quota', 'add')
            return ('to_quota_list', 'tbl_to_quota', 'edit')
        if path.startswith('/api/bookings/'):
            return ('booking_list', 'tbl_booking_list', 'edit')
        if path.startswith('/api/tariffs/'):
            return ('rent_recap', 'tariffs', 'edit')
        if path.startswith('/api/invoices/'):
            return ('invoices', 'tbl_invoices', 'edit')
        if path.startswith('/api/damage-reports/'):
            return ('repair_status', 'tbl_repair_status', 'edit')
        if path.startswith('/api/food/poll/'):
            return ('food_poll', 'tbl_food_poll', 'add')
        if path.startswith('/api/food/orders/'):
            return ('paid_food_orders', 'tbl_paid_food_orders', 'edit')
        if path.startswith('/api/analytics/settings/'):
            return ('analytics', 'tbl_analytics', 'edit')
        if path.startswith('/api/classrooms/'):
            if '/layout/' in path:
                return ('classroom_manage', 'tbl_classroom_layout', 'edit')
            if path.startswith('/api/classrooms/usages/'):
                if method == 'DELETE' or path.endswith('/delete/'):
                    return ('classroom_schedule', 'tbl_classroom_usage', 'delete')
                if method in ('PUT', 'PATCH') or path.endswith('/update/'):
                    return ('classroom_schedule', 'tbl_classroom_usage', 'edit')
                return ('classroom_schedule', 'tbl_classroom_usage', 'add')
            if method == 'DELETE' or path.endswith('/delete/'):
                return ('classroom_manage', 'tbl_classroom_list', 'delete')
            if method in ('PUT', 'PATCH') or path.endswith('/update/'):
                return ('classroom_manage', 'tbl_classroom_list', 'edit')
            return ('classroom_manage', 'tbl_classroom_list', 'add')
        if path.startswith('/api/display/'):
            return ('display_fullscreen', 'display_settings', 'edit')
        return None
