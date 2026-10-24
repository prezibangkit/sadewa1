from .models import MenuPermission, ActionPermission, DisplayAccess, FoodAccess

DEFAULT_MENU_LEVELS = {
    'dashboard': 0,
    'analytics': 2,
    'mapping_room': 0,
    'room_management': 0,
    'room_history': 0,
    'booking_create': 0,
    'booking_list': 2,
    'tariffs': 1,
    'invoices': 2,
    'rent_recap': 0,
    'attendance': 0,
    'attendance_recap': 1,
    'damage_report': 0,
    'repair_status': 0,
    'facility_care': 2,
    'workorders': 2,
    'food_menu': 0,
    'food_poll': 0,
    'paid_food': 0,
    'facilities': 0,
    'documentation': 0,
    'documents': 1,
    'inventory': 1,
    'overtime_report': 1,
    'need_report': 1,
    'accounts': 1,
    'access_settings': 1,
    'display_settings': 1,
}

TO_RESTRICTED_MENUS = {'facilities', 'food_menu', 'food_poll', 'documentation'}


def can_view(user, menu_key):
    """
    Evaluasi hak akses melihat menu sesuai PRD Bab 7 & 18:
    1. Admin selalu punya akses penuh.
    2. User belum login atau belum disetujui (inactive/pending) -> False.
    3. Cek custom override di MenuPermission.
    4. Aturan role khusus:
       - Viewer & Kitchen mulai dari kosong (kecuali diizinkan custom).
       - TO tidak mengakses menu terlarang (B12).
       - UPU mewarisi hak Petugas bila tidak ada custom override.
    5. Fallback ke default level (0: semua, 1: admin, 2: admin & petugas).
    """
    if not user or not user.is_authenticated:
        return False

    if user.is_superuser or user.role == 'Admin':
        return True

    if user.status != 'active':
        return False

    # B12: Role TO tidak mengakses Fasilitas, Menu Makanan, Polling, Dokumentasi
    if user.role == 'TO' and menu_key in TO_RESTRICTED_MENUS:
        return False

    role = user.role
    effective_role = 'Petugas' if role == 'UPU' else role

    # Cek override eksplisit untuk role pengguna
    perm = MenuPermission.objects.filter(role=role, menu_key=menu_key).first()
    if perm and perm.custom_allowed is not None:
        return perm.custom_allowed

    # Jika UPU dan belum ada custom, cek izin Petugas
    if role == 'UPU':
        perm_petugas = MenuPermission.objects.filter(role='Petugas', menu_key=menu_key).first()
        if perm_petugas and perm_petugas.custom_allowed is not None:
            return perm_petugas.custom_allowed

    # Khusus Viewer dan Kitchen: default kosong jika tidak dibuka eksplisit
    if role in ('Viewer', 'Kitchen'):
        return False

    # Fallback ke default level
    level = DEFAULT_MENU_LEVELS.get(menu_key, 0)
    if level == 0:
        return True
    elif level == 1:
        return user.role == 'Admin'
    elif level == 2:
        return effective_role in ('Admin', 'Petugas')

    return False


def can_do(user, menu_key, action):
    """
    Evaluasi hak aksi (add, edit, delete) per menu per role (PRD Bab 7, B17).
    Aturan B17: Bawaan diizinkan, dan HANYA bisa membatasi. Admin selalu penuh.
    """
    if not user or not user.is_authenticated:
        return False

    if user.is_superuser or user.role == 'Admin':
        return True

    if not can_view(user, menu_key):
        return False

    # Cek pembatasan di ActionPermission
    action_perm = ActionPermission.objects.filter(
        role=user.role,
        menu_key=menu_key,
        action=action
    ).first()

    if action_perm is not None:
        return action_perm.allowed

    # Bawaan diizinkan jika belum dibatasi
    return True
