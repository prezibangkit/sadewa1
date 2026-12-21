import json
import re
from .permissions import (
    can_view,
    can_do,
    ACCESS_CATALOG,
    resolve_path_permissions,
    get_request_permission_cache,
)

_SUPERUSER_PERMS = {item['key']: True for item in ACCESS_CATALOG}
_SUPERUSER_CRUD = {
    item['key']: {'view': True, 'edit': True, 'add': True, 'delete': True}
    for item in ACCESS_CATALOG
}
_SUPERUSER_PAGE_ACCESS = {
    'menubar_key': None,
    'submenu_key': None,
    'table_key': None,
    'view': True,
    'view_table': True,
    'edit': True,
    'add': True,
    'delete': True,
}
_SUPERUSER_PAGE_ACCESS_JSON = json.dumps(_SUPERUSER_PAGE_ACCESS)


def _format_room_and_bed(room, bed=None):
    if not room:
        return ''
    building_name = (room.building.name or '').strip() if getattr(room, 'building', None) else ''
    room_number = (room.number or '').strip()
    if building_name and room_number:
        base = f"{building_name}-{room_number}"
    else:
        base = (getattr(room, 'key', '') or room_number or building_name).strip()
    bed_code = (getattr(bed, 'code', '') or '').strip() if bed else ''
    return f"{base}{bed_code}" if base else ''


def _resolve_user_sidebar_room_info(request, user):
    """
    Khusus role User (internal): mengembalikan nama penghuni beserta nama gedung &
    nomor kamar/bed sesuai kode reservasi untuk ditampilkan di sidebar sebelum Dashboard Utama.
    Contoh format: "Mas Bang (Arjuna-103B)".
    """
    if not user or not getattr(user, 'is_authenticated', False) or getattr(user, 'is_superuser', False):
        return None
    if str(getattr(user, 'role', '')).strip().lower() != 'user':
        return None

    res_code = (getattr(user, 'reservation_code', '') or '').strip()
    if not res_code and hasattr(request, 'session'):
        res_code = (request.session.get('resident_code') or '').strip()

    display_name = (getattr(user, 'full_name', '') or getattr(user, 'username', '')).strip()
    room_label = ''

    if res_code:
        try:
            from bookings.models import Reservation, BookingRequest

            res = (
                Reservation.objects.select_related('room', 'room__building', 'bed')
                .filter(code__iexact=res_code)
                .first()
            )
            if res:
                if res.guest_name and res.guest_name.strip():
                    display_name = res.guest_name.strip()
                room_label = _format_room_and_bed(res.room, res.bed)
            else:
                bk = (
                    BookingRequest.objects.filter(code__iexact=res_code)
                    .prefetch_related('reservations__room__building', 'reservations__bed')
                    .first()
                )
                if bk:
                    if not display_name and bk.requester_name:
                        display_name = bk.requester_name.strip()
                    all_rsvs = list(bk.reservations.all())
                    active_rsvs = [
                        r for r in all_rsvs
                        if r.status == BookingRequest.STATUS_KONFIRMASI and r.room
                    ]
                    target_rsvs = active_rsvs or [r for r in all_rsvs if r.room]
                    labels = list(dict.fromkeys(
                        _format_room_and_bed(r.room, r.bed) for r in target_rsvs
                    ))
                    room_label = ', '.join(lbl for lbl in labels if lbl)
        except Exception:
            room_label = ''

    if not room_label and hasattr(request, 'session'):
        session_room = (request.session.get('resident_room') or '').strip()
        if session_room:
            room_label = re.sub(r'\s*\(Bed\s+([^)]+)\)', r'\1', session_room, flags=re.IGNORECASE).strip()

    if not room_label:
        return None

    return {
        'display_name': display_name,
        'room_label': room_label,
        'formatted': f"{display_name} ({room_label})",
        'reservation_code': res_code,
    }


def user_permissions(request):
    """
    Menyediakan helper permission (Lihat, Ubah, Tambah, Hapus) untuk Menubar,
    Sub Menu, dan Tabel di semua template Django.
    """
    user = getattr(request, 'user', None)
    if not user or not getattr(user, 'is_authenticated', False):
        empty_access = {
            'menubar_key': None,
            'submenu_key': None,
            'table_key': None,
            'view': False,
            'view_table': False,
            'edit': False,
            'add': False,
            'delete': False,
        }
        return {
            'user_perms': {},
            'user_crud': {},
            'current_page_access': empty_access,
            'current_page_access_json': json.dumps(empty_access),
            'user_sidebar_room_info': None,
            'can_view': lambda key: False,
            'can_do': lambda key, act: False,
            'can_view_menu': lambda key: False,
            'can_do_action': lambda key, act: False,
        }

    user = request.user
    if hasattr(request, 'session') and request.session.get('is_impersonating'):
        user._is_impersonated_by_admin = True

    if getattr(user, 'is_superuser', False):
        return {
            'user_perms': _SUPERUSER_PERMS,
            'user_crud': _SUPERUSER_CRUD,
            'current_page_access': _SUPERUSER_PAGE_ACCESS,
            'current_page_access_json': _SUPERUSER_PAGE_ACCESS_JSON,
            'user_sidebar_room_info': None,
            'can_view_menu': lambda key: True,
            'can_do_action': lambda key, act: True,
        }

    cache = get_request_permission_cache(request, user)
    perms = {}
    crud = {}
    for item in ACCESS_CATALOG:
        key = item['key']
        v = can_view(user, key, cache=cache)
        perms[key] = v
        crud[key] = {
            'view': v,
            'edit': can_do(user, key, 'edit', cache=cache) if v else False,
            'add': can_do(user, key, 'add', cache=cache) if v else False,
            'delete': can_do(user, key, 'delete', cache=cache) if v else False,
        }

    user_role = getattr(user, 'role', '')
    if user_role:
        from .models import DisplayAccess
        da = (
            DisplayAccess.objects.filter(role=user_role).first()
            or DisplayAccess.objects.filter(role__iexact=user_role).first()
        )
        if da:
            if da.can_open or da.controls_own:
                perms['display_fullscreen'] = True
                if 'display_fullscreen' in crud:
                    crud['display_fullscreen']['view'] = True
            if da.controls_own:
                perms['display_settings'] = True
                crud['display_settings'] = {'view': True, 'edit': True, 'add': True, 'delete': True}

    page_access = resolve_path_permissions(user, request.path, cache=cache) or _SUPERUSER_PAGE_ACCESS
    user_sidebar_room_info = _resolve_user_sidebar_room_info(request, user)

    return {
        'user_perms': perms,
        'user_crud': crud,
        'current_page_access': page_access,
        'current_page_access_json': json.dumps(page_access),
        'user_sidebar_room_info': user_sidebar_room_info,
        'can_view_menu': lambda key: can_view(user, key, cache=cache),
        'can_do_action': lambda key, act: can_do(user, key, act, cache=cache),
    }
