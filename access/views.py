from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from .models import MenuPermission, ActionPermission
from .permissions import (
    ACCESS_CATALOG,
    MENUBAR_GROUPS,
    CRUD_ACTIONS,
    get_role_view_permission,
    get_role_action_permission,
    build_permission_cache,
)
from accounts.models import User
from display.models import ChangeStamp


@login_required
def access_settings_view(request):
    """
    Halaman Pengaturan Hak Akses oleh Super Admin:
    Mengontrol akses setiap Role pada seluruh Menubar, Sub Menu, dan Tabel
    untuk 4 hak aksi: Lihat (view), Ubah (edit), Tambah (add), dan Hapus (delete).
    """
    if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'):
        messages.error(request, 'Hanya Super Admin yang memiliki hak akses ke Pengaturan Hak Akses.')
        return redirect('dashboard')

    role_tuples = list(User.get_role_choices())
    roles = [r[0] for r in role_tuples]
    role_meta = [
        {
            'code': r[0],
            'label': 'Super Admin' if r[0] == 'Admin' else r[1],
            'badge': 'Super Admin' if r[0] == 'Admin' else r[0],
        }
        for r in role_tuples
    ]
    menu_keys = [item['key'] for item in ACCESS_CATALOG]
    selected_role_tab = request.GET.get('role') or request.POST.get('active_role_tab') or 'ALL'

    if request.method == 'POST':
        action_type = request.POST.get('action_type', 'update_rbac_permissions')
        target_role = request.POST.get('target_role', 'ALL')
        is_full_crud = request.POST.get('rbac_mode') == 'full_crud'

        if action_type == 'reset_defaults':
            with transaction.atomic():
                if target_role and target_role != 'ALL' and target_role in roles:
                    MenuPermission.objects.filter(role=target_role).delete()
                    ActionPermission.objects.filter(role=target_role).delete()
                    role_lbl = 'Super Admin' if target_role == 'Admin' else target_role
                    messages.success(request, f"Hak akses untuk role '{role_lbl}' berhasil dikembalikan ke pengaturan bawaan.")
                else:
                    MenuPermission.objects.all().delete()
                    ActionPermission.objects.all().delete()
                    messages.success(request, 'Seluruh pengaturan hak akses berhasil dikembalikan ke pengaturan bawaan.')
            ChangeStamp.bump('sync')
            return redirect(f"{request.path}?role={selected_role_tab}")

        if action_type in ('update_menu_permissions', 'update_rbac_permissions'):
            roles_to_update = [target_role] if (target_role and target_role != 'ALL' and target_role in roles) else roles

            with transaction.atomic():
                MenuPermission.objects.filter(role__in=roles_to_update).delete()
                if is_full_crud:
                    ActionPermission.objects.filter(role__in=roles_to_update).delete()

                mp_to_create = []
                ap_to_create = []

                for role in roles_to_update:
                    for item in ACCESS_CATALOG:
                        key = item['key']

                        # Proteksi mutlak Super Admin pada menu administrasi hak akses agar tidak terkunci
                        if role == 'Admin' and key in ('menubar_administrasi', 'access_settings', 'tbl_access_settings'):
                            mp_to_create.append(
                                MenuPermission(role=role, menu_key=key, level=item['level'], custom_allowed=True)
                            )
                            if is_full_crud:
                                for act in ('edit', 'add', 'delete'):
                                    ap_to_create.append(
                                        ActionPermission(role=role, menu_key=key, action=act, allowed=True)
                                    )
                            continue

                        if is_full_crud:
                            view_val = request.POST.get(f"perm_{role}_{key}_view") == 'on'
                        else:
                            view_val = request.POST.get(f"perm_{role}_{key}") == 'on'

                        mp_to_create.append(
                            MenuPermission(role=role, menu_key=key, level=item['level'], custom_allowed=view_val)
                        )

                        if is_full_crud:
                            for act in ('edit', 'add', 'delete'):
                                raw_act = request.POST.get(f"perm_{role}_{key}_{act}") == 'on'
                                allowed_act = raw_act and view_val
                                ap_to_create.append(
                                    ActionPermission(role=role, menu_key=key, action=act, allowed=allowed_act)
                                )

                MenuPermission.objects.bulk_create(mp_to_create)
                if is_full_crud and ap_to_create:
                    ActionPermission.objects.bulk_create(ap_to_create)

            ChangeStamp.bump('sync')
            if target_role and target_role != 'ALL':
                role_lbl = 'Super Admin' if target_role == 'Admin' else target_role
                messages.success(
                    request,
                    f"Pengaturan hak akses (Lihat, Ubah, Tambah, Hapus) untuk role '{role_lbl}' berhasil disimpan."
                )
            else:
                messages.success(
                    request,
                    'Seluruh matriks hak akses berhasil disimpan.'
                )
            return redirect(f"{request.path}?role={selected_role_tab}")

    # Bangun struktur hirarki Menubar -> Sub Menu -> Tabel menggunakan cache
    cache = build_permission_cache(roles=roles)
    matrix = {r: {} for r in roles}
    grouped_catalog = []

    for mb_key, mb_title in MENUBAR_GROUPS:
        group_items = []
        for item in ACCESS_CATALOG:
            if item['menubar_key'] != mb_key:
                continue
            key = item['key']
            role_perms = []
            for r_info in role_meta:
                r_code = r_info['code']
                is_locked = (r_code == 'Admin' and key in ('menubar_administrasi', 'access_settings', 'tbl_access_settings'))
                v_perm = get_role_view_permission(r_code, key, cache=cache)
                e_perm = get_role_action_permission(r_code, key, 'edit', cache=cache)
                a_perm = get_role_action_permission(r_code, key, 'add', cache=cache)
                d_perm = get_role_action_permission(r_code, key, 'delete', cache=cache)

                matrix[r_code][key] = v_perm
                role_perms.append({
                    'role': r_code,
                    'role_label': r_info['label'],
                    'view': v_perm,
                    'edit': e_perm,
                    'add': a_perm,
                    'delete': d_perm,
                    'is_locked': is_locked,
                })

            group_items.append({
                'key': key,
                'label': item['label'],
                'category': item['category'],
                'menubar_key': item['menubar_key'],
                'parent_key': item['parent_key'] or '',
                'level': item['level'],
                'role_perms': role_perms,
            })

        grouped_catalog.append({
            'menubar_key': mb_key,
            'menubar_title': mb_title,
            'items': group_items,
        })

    return render(request, 'access/settings.html', {
        'roles': roles,
        'role_meta': role_meta,
        'menu_keys': menu_keys,
        'matrix': matrix,
        'grouped_catalog': grouped_catalog,
        'crud_actions': CRUD_ACTIONS,
        'selected_role_tab': selected_role_tab,
    })
