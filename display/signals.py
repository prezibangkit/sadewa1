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


def connect_display_signals():
    """
    Menghubungkan sinyal perubahan data seluruh model yang tampil di layar Display
    agar setiap penambahan, perubahan, atau penghapusan data langsung menaikkan
    versi ChangeStamp dan memicu pembaruan otomatis pada Display.
    """
    from rooms.models import Building, Room, Bed, RoomHold, RoomHistory
    from bookings.models import (
        BookingRequest, Reservation, TOAssignment,
        InternalOrder, ActualCheckout, BookingSetting,
    )
    from food.models import (
        FoodMenu, TodayMenu, MenuPoll, FoodAllergy,
        PaidFoodItem, PaidFoodOrder, PaidFoodOrderLine, FoodQCInspection,
    )
    from info.models import Facility, Documentation, Document, InventoryItem, RoomItemType
    from maintenance.models import DamageReport
    from workorders.models import LaporPAReport, WorkEntry
    from facilitycare.models import CareReport, CareState, CareTemplate, FacilityMaintenanceReport
    from attendance.models import AttendanceSession
    from accounts.models import User
    from analytics.models import AnalyticsSetting
    from billing.models import InvoiceMeta, RoomTariff
    from access.models import DisplayAccess, MenuPermission, ActionPermission
    from .models import DisplayConfig, DashboardColumnConfig

    model_component_map = [
        # Kamar, Gedung, Okupansi, Mapping Room, Riwayat Kamar
        (Building, ('sync', 'analytics', 'inventory')),
        (Room, ('sync', 'analytics', 'inventory')),
        (Bed, ('sync', 'analytics')),
        (RoomHold, ('sync', 'analytics')),
        (RoomHistory, ('room_history', 'sync')),

        # Pemesanan & Diklat Saat Ini
        (BookingRequest, ('trainings', 'sync', 'analytics')),
        (Reservation, ('trainings', 'sync', 'analytics')),
        (TOAssignment, ('trainings', 'sync', 'analytics')),
        (InternalOrder, ('trainings', 'sync')),
        (ActualCheckout, ('trainings', 'sync', 'analytics')),
        (BookingSetting, ('trainings', 'sync')),

        # Konsumsi & Dapur
        (FoodMenu, ('food', 'poll')),
        (TodayMenu, ('food',)),
        (MenuPoll, ('poll',)),
        (FoodAllergy, ('allergies',)),
        (PaidFoodItem, ('paid_food',)),
        (PaidFoodOrder, ('paid_food_orders',)),
        (PaidFoodOrderLine, ('paid_food_orders',)),
        (FoodQCInspection, ('food_qc',)),

        # Informasi, Fasilitas, Dokumentasi, Dokumen SOP, Inventaris
        (Facility, ('facility',)),
        (Documentation, ('documentation',)),
        (Document, ('document',)),
        (InventoryItem, ('inventory',)),
        (RoomItemType, ('inventory',)),

        # Pemeliharaan, Lapor Kerusakan, Perawatan Fasilitas
        (DamageReport, ('sync', 'analytics', 'workorders')),
        (LaporPAReport, ('workorders',)),
        (WorkEntry, ('workorders',)),
        (CareReport, ('facility_care',)),
        (CareState, ('facility_care',)),
        (CareTemplate, ('facility_care',)),
        (FacilityMaintenanceReport, ('facility_care',)),

        # Presensi & Petugas Hari Ini
        (AttendanceSession, ('today_officers', 'analytics')),

        # Pengaturan Analytics & Keuangan
        (AnalyticsSetting, ('analytics',)),
        (InvoiceMeta, ('analytics',)),
        (RoomTariff, ('analytics',)),

        # Konfigurasi & Hak Akses Display
        (DisplayConfig, ('config',)),
        (DashboardColumnConfig, ('columns',)),
        (DisplayAccess, ('config',)),
        (MenuPermission, ('config',)),
        (ActionPermission, ('config',)),
    ]

    for model_cls, components in model_component_map:
        receiver = _make_model_receiver(components)
        uid_base = f"display_live_{model_cls._meta.label_lower}"
        post_save.connect(receiver, sender=model_cls, weak=False, dispatch_uid=f"{uid_base}_save")
        post_delete.connect(receiver, sender=model_cls, weak=False, dispatch_uid=f"{uid_base}_delete")

    # Profil petugas (nama, foto profil, no WA, NIK, role) tanpa memicu bump saat login biasa
    user_receiver = _make_model_receiver(('today_officers',), skip_login_only=True)
    post_save.connect(user_receiver, sender=User, weak=False, dispatch_uid="display_live_accounts.user_save")
    post_delete.connect(user_receiver, sender=User, weak=False, dispatch_uid="display_live_accounts.user_delete")

    # Perubahan relasi M2M TodayMenu.menus (tambah / hapus / ubah daftar menu harian)
    m2m_changed.connect(
        _today_menu_m2m_receiver,
        sender=TodayMenu.menus.through,
        weak=False,
        dispatch_uid="display_live_food.todaymenu_menus_m2m",
    )
