import json
from .permissions import (
    can_view,
    can_do,
    ACCESS_CATALOG,
    resolve_path_permissions,
    build_permission_cache,
)


def user_permissions(request):
    """
    Menyediakan helper permission (Lihat, Ubah, Tambah, Hapus) untuk Menubar,
    Sub Menu, dan Tabel di semua template Django (hanya 2 query DB per request).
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
            'can_view': lambda key: False,
            'can_do': lambda key, act: False,
            'can_view_menu': lambda key: False,
            'can_do_action': lambda key, act: False,
        }

    user = request.user
    if hasattr(request, 'session') and request.session.get('is_impersonating'):
        user._is_impersonated_by_admin = True
    cache = build_permission_cache()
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

    page_access = resolve_path_permissions(user, request.path, cache=cache) or {
        'menubar_key': None,
        'submenu_key': None,
        'table_key': None,
        'view': True,
        'view_table': True,
        'edit': True,
        'add': True,
        'delete': True,
    }

    return {
        'user_perms': perms,
        'user_crud': crud,
        'current_page_access': page_access,
        'current_page_access_json': json.dumps(page_access),
        'can_view_menu': lambda key: can_view(user, key, cache=cache),
        'can_do_action': lambda key, act: can_do(user, key, act, cache=cache),
    }
