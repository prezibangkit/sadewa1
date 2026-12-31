from django.db.models.signals import post_save, post_delete, m2m_changed
from .models import ChangeStamp


def _safe_bump(*components):
    try:
        ChangeStamp.bump_many(*components)
    except Exception:
        # Hindari mengganggu transaksi utama (misalnya saat migrasi awal)
        pass


def _make_model_receiver(components, skip_login_only=False):
    def _receiver(sender, **kwargs):
        if kwargs.get('raw'):
            return
        if skip_login_only:
            update_fields = kwargs.get('update_fields')
            if update_fields is not None and set(update_fields) <= {'last_login'}:
                return
        _safe_bump(*components)

    return _receiver


def _today_menu_m2m_receiver(sender, action, **kwargs):
    if action in ('post_add', 'post_remove', 'post_clear'):
        _safe_bump('food')


def _sync_display_access_on_role_save(sender, instance, **kwargs):
    if kwargs.get('raw'):
        return
    role_code = (getattr(instance, 'code', '') or '').strip()
    if not role_code:
        return
    try:
        from access.models import DisplayAccess
        is_admin_role = role_code.lower() == 'admin'
        da, created = DisplayAccess.objects.get_or_create(
            role=role_code,
            defaults={
                'can_open': is_admin_role,
                'controls_own': is_admin_role,
            },
        )
        if is_admin_role and (not da.can_open or not da.controls_own):
            da.can_open = True
            da.controls_own = True
            da.save(update_fields=['can_open', 'controls_own'])
    except Exception:
        pass
    _safe_bump('config')


def _cleanup_display_access_on_role_delete(sender, instance, **kwargs):
    role_code = (getattr(instance, 'code', '') or '').strip()
    if not role_code or role_code.lower() in ('admin', 'global'):
        return
    try:
        from access.models import DisplayAccess
        from .models import DisplayConfig
        DisplayAccess.objects.filter(role=role_code).delete()
        DisplayConfig.objects.filter(scope=role_code).delete()
    except Exception:
        pass
    _safe_bump('config')


def connect_display_signals():
    """
    Menghubungkan sinyal perubahan data seluruh model yang tampil di layar Display
    agar setiap penambahan, perubahan, atau penghapusan data langsung menaikkan
    versi ChangeStamp dan memicu pembaruan otomatis pada Display.
    """
    from rooms.models import Building, Room, Bed, RoomHold, RoomHistory
    from classrooms.models import Classroom, ClassroomUsage
    from bookings.models import (
        BookingRequest, Reservation, TOAssignment,
        InternalOrder, ActualCheckout, BookingSetting, BookingFormPhoto,
    )
    from food.models import (
        FoodMenu, TodayMenu, MenuPoll, FoodAllergy,
        PaidFoodItem, PaidFoodOrder, PaidFoodOrderLine, FoodQCInspection,
    )
    from info.models import (
        Facility, Documentation, Document, InventoryItem, RoomItemType,
        HouseholdItem, HouseholdStockIn, HouseholdStockOut,
        ItemLoan, ItemHandover, OvertimeReport, NeedReport, NotaDinas,
    )
    from maintenance.models import DamageReport
    from workorders.models import LaporPAReport, WorkEntry
    from facilitycare.models import CareReport, CareState, CareTemplate, FacilityMaintenanceReport
    from attendance.models import (
        AttendanceSession, DutySchedulePlan, DutySchedulePersonnel,
        DutyScheduleEntry, DutyHoliday,
    )
    from accounts.models import User, RoleDefinition
    from analytics.models import AnalyticsSetting
    from billing.models import InvoiceMeta, RoomTariff, InvoiceSetting
    from notifications.models import InAppNotification, NotificationLog, NotificationSetting
    from access.models import DisplayAccess, MenuPermission, ActionPermission
    from .models import DisplayConfig, DashboardColumnConfig

    model_component_map = [
        # Kamar, Gedung, Okupansi, Mapping Room, Riwayat Kamar
        (Building, ('sync', 'analytics', 'inventory')),
        (Room, ('sync', 'analytics', 'inventory')),
        (Bed, ('sync', 'analytics')),
        (RoomHold, ('sync', 'analytics')),
        (RoomHistory, ('room_history', 'sync')),

        # Classroom (Ruang Kelas)
        (Classroom, ('classrooms',)),
        (ClassroomUsage, ('classrooms',)),

        # Pemesanan & Diklat Saat Ini
        (BookingRequest, ('trainings', 'bookings', 'sync', 'analytics')),
        (Reservation, ('trainings', 'bookings', 'billing', 'sync', 'analytics')),
        (TOAssignment, ('trainings', 'bookings', 'sync', 'analytics')),
        (InternalOrder, ('trainings', 'bookings', 'sync')),
        (ActualCheckout, ('trainings', 'bookings', 'sync', 'analytics')),
        (BookingSetting, ('trainings', 'public_booking', 'sync')),
        (BookingFormPhoto, ('public_booking',)),

        # Konsumsi & Dapur
        (FoodMenu, ('food', 'poll')),
        (TodayMenu, ('food',)),
        (MenuPoll, ('poll',)),
        (FoodAllergy, ('allergies',)),
        (PaidFoodItem, ('paid_food',)),
        (PaidFoodOrder, ('paid_food_orders',)),
        (PaidFoodOrderLine, ('paid_food_orders',)),
        (FoodQCInspection, ('food_qc',)),

        # Informasi, Fasilitas, Dokumentasi, Dokumen SOP, NODIN, Inventaris, Peminjaman, BAST, Lembur, Kebutuhan
        (Facility, ('facility',)),
        (Documentation, ('documentation',)),
        (Document, ('document',)),
        (NotaDinas, ('nodin',)),
        (InventoryItem, ('inventory',)),
        (RoomItemType, ('inventory',)),
        (HouseholdItem, ('inventory_household',)),
        (HouseholdStockIn, ('inventory_household',)),
        (HouseholdStockOut, ('inventory_household',)),
        (ItemLoan, ('item_loans',)),
        (ItemHandover, ('item_handovers',)),
        (OvertimeReport, ('overtime_reports',)),
        (NeedReport, ('need_reports',)),

        # Pemeliharaan, Lapor Kerusakan, Status Perbaikan, Lapor PA, Perawatan Fasilitas
        (DamageReport, ('maintenance', 'sync', 'analytics', 'workorders')),
        (LaporPAReport, ('workorders',)),
        (WorkEntry, ('workorders',)),
        (CareReport, ('facility_care',)),
        (CareState, ('facility_care',)),
        (CareTemplate, ('facility_care',)),
        (FacilityMaintenanceReport, ('facility_care',)),

        # Presensi, Petugas Hari Ini & Jadwal Piket
        (AttendanceSession, ('today_officers', 'attendance', 'analytics')),
        (DutySchedulePlan, ('duty_schedule',)),
        (DutySchedulePersonnel, ('duty_schedule',)),
        (DutyScheduleEntry, ('duty_schedule',)),
        (DutyHoliday, ('duty_schedule',)),

        # Pengaturan Analytics & Keuangan
        (AnalyticsSetting, ('analytics',)),
        (InvoiceMeta, ('billing', 'analytics')),
        (RoomTariff, ('billing', 'public_booking', 'analytics')),
        (InvoiceSetting, ('billing',)),

        # Notifikasi
        (InAppNotification, ('notifications',)),
        (NotificationLog, ('notifications',)),
        (NotificationSetting, ('notification_settings',)),

        # Konfigurasi & Hak Akses Display
        (DisplayConfig, ('config',)),
        (DashboardColumnConfig, ('columns',)),
        (DisplayAccess, ('config', 'access_settings')),
        (MenuPermission, ('config', 'access_settings')),
        (ActionPermission, ('config', 'access_settings')),
    ]

    for model_cls, components in model_component_map:
        receiver = _make_model_receiver(components)
        uid_base = f"display_live_{model_cls._meta.label_lower}"
        post_save.connect(receiver, sender=model_cls, weak=False, dispatch_uid=f"{uid_base}_save")
        post_delete.connect(receiver, sender=model_cls, weak=False, dispatch_uid=f"{uid_base}_delete")

    # Sinkronisasi otomatis DisplayAccess saat ada penambahan / perubahan / penghapusan RoleDefinition
    post_save.connect(
        _sync_display_access_on_role_save,
        sender=RoleDefinition,
        weak=False,
        dispatch_uid="display_sync_roledefinition_save",
    )
    post_delete.connect(
        _cleanup_display_access_on_role_delete,
        sender=RoleDefinition,
        weak=False,
        dispatch_uid="display_sync_roledefinition_delete",
    )

    # Profil petugas & daftar akun tanpa memicu bump saat login biasa
    user_receiver = _make_model_receiver(('today_officers', 'accounts'), skip_login_only=True)
    post_save.connect(user_receiver, sender=User, weak=False, dispatch_uid="display_live_accounts.user_save")
    post_delete.connect(user_receiver, sender=User, weak=False, dispatch_uid="display_live_accounts.user_delete")

    # Perubahan relasi M2M TodayMenu.menus (tambah / hapus / ubah daftar menu harian)
    m2m_changed.connect(
        _today_menu_m2m_receiver,
        sender=TodayMenu.menus.through,
        weak=False,
        dispatch_uid="display_live_food.todaymenu_menus_m2m",
    )
