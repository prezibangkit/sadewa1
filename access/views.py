from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import MenuPermission, ActionPermission, DisplayAccess, FoodAccess
from .permissions import DEFAULT_MENU_LEVELS
from accounts.models import User
from display.models import ChangeStamp


@login_required
def access_settings_view(request):
    """
    Halaman Pengaturan Hak Akses Menu dan Aksi (F-IN-3, Bab 7, Bab 18).
    Hanya Admin yang dapat menyimpan.
    """
    if not (request.user.is_superuser or request.user.role == User.ADMIN):
        messages.error(request, 'Hanya Admin yang memiliki hak akses ke Pengaturan Hak Akses.')
        return redirect('dashboard')

    roles = [r[0] for r in User.ROLE_CHOICES]
    menu_keys = sorted(DEFAULT_MENU_LEVELS.keys())

    if request.method == 'POST':
        action_type = request.POST.get('action_type')

        if action_type == 'update_menu_permissions':
            # Update menu visibility per role
            for role in roles:
                for key in menu_keys:
                    field_name = f"perm_{role}_{key}"
                    val = request.POST.get(field_name)
                    # Jika val ada maka diizinkan (True), jika tidak ada maka dibatasi (False)
                    allowed = True if val == 'on' else False
                    
                    MenuPermission.objects.update_or_create(
                        role=role,
                        menu_key=key,
                        defaults={
                            'level': DEFAULT_MENU_LEVELS.get(key, 0),
                            'custom_allowed': allowed,
                        }
                    )

            ChangeStamp.bump('sync')
            messages.success(request, 'Hak akses menu berhasil diperbarui dan disimpan di database server.')
            return redirect('access_settings')

    # Buat matrix per role & menu
    matrix = {}
    for role in roles:
        matrix[role] = {}
        for key in menu_keys:
            perm = MenuPermission.objects.filter(role=role, menu_key=key).first()
            if perm and perm.custom_allowed is not None:
                matrix[role][key] = perm.custom_allowed
            else:
                lvl = DEFAULT_MENU_LEVELS.get(key, 0)
                if lvl == 0:
                    matrix[role][key] = True
                elif lvl == 1:
                    matrix[role][key] = (role == 'Admin')
                elif lvl == 2:
                    matrix[role][key] = (role in ['Admin', 'Petugas', 'UPU'])

    return render(request, 'access/settings.html', {
        'roles': roles,
        'menu_keys': menu_keys,
        'matrix': matrix,
    })
