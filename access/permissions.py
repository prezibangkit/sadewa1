import re
from .models import MenuPermission, ActionPermission, DisplayAccess, FoodAccess

# =============================================================================
# HIRARKI HAK AKSES SADEWA: MENUBAR, SUB MENU, DAN TABEL
# Setiap objek memiliki kontrol 4 aksi: Lihat (view), Ubah (edit), Tambah (add), Hapus (delete)
# =============================================================================

ACCESS_CATALOG = [
    # -------------------------------------------------------------------------
    # 1. MENUBAR: UTAMA
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_utama',
        'label': 'Menubar: Utama',
        'category': 'menubar',
        'menubar_key': 'menubar_utama',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'dashboard',
        'label': 'Sub Menu: Dashboard Utama',
        'category': 'submenu',
        'menubar_key': 'menubar_utama',
        'parent_key': 'menubar_utama',
        'level': 0,
    },
    {
        'key': 'tbl_dashboard_summary',
        'label': 'Tabel: Ringkasan Okupansi & Gedung (Dashboard)',
        'category': 'table',
        'menubar_key': 'menubar_utama',
        'parent_key': 'dashboard',
        'level': 0,
    },
    {
        'key': 'analytics',
        'label': 'Sub Menu: Diagram Keseluruhan',
        'category': 'submenu',
        'menubar_key': 'menubar_utama',
        'parent_key': 'menubar_utama',
        'level': 2,
    },
    {
        'key': 'tbl_analytics',
        'label': 'Tabel: Statistik & Target Pendapatan',
        'category': 'table',
        'menubar_key': 'menubar_utama',
        'parent_key': 'analytics',
        'level': 2,
    },
    {
        'key': 'display_fullscreen',
        'label': 'Sub Menu: Layar Display Live',
        'category': 'submenu',
        'menubar_key': 'menubar_utama',
        'parent_key': 'menubar_utama',
        'level': 0,
    },
    {
        'key': 'display_settings',
        'label': 'Tabel: Konfigurasi Layar Display Live',
        'category': 'table',
        'menubar_key': 'menubar_utama',
        'parent_key': 'display_fullscreen',
        'level': 1,
    },
    {
        'key': 'notification_history',
        'label': 'Sub Menu: Riwayat Notifikasi',
        'category': 'submenu',
        'menubar_key': 'menubar_utama',
        'parent_key': 'menubar_utama',
        'level': 0,
    },
    {
        'key': 'tbl_notification_history',
        'label': 'Tabel: Log Notifikasi Sistem',
        'category': 'table',
        'menubar_key': 'menubar_utama',
        'parent_key': 'notification_history',
        'level': 0,
    },
    {
        'key': 'notification_settings',
        'label': 'Tabel: Pengaturan Notifikasi & Gateway WA',
        'category': 'table',
        'menubar_key': 'menubar_utama',
        'parent_key': 'notification_history',
        'level': 1,
    },

    # -------------------------------------------------------------------------
    # 2. MENUBAR: KAMAR & HUNIAN
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_kamar',
        'label': 'Menubar: Kamar & Hunian',
        'category': 'menubar',
        'menubar_key': 'menubar_kamar',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'mapping_room',
        'label': 'Sub Menu: Mapping Room',
        'category': 'submenu',
        'menubar_key': 'menubar_kamar',
        'parent_key': 'menubar_kamar',
        'level': 0,
    },
    {
        'key': 'tbl_mapping_room',
        'label': 'Tabel: Daftar & Peta Kamar / Bed',
        'category': 'table',
        'menubar_key': 'menubar_kamar',
        'parent_key': 'mapping_room',
        'level': 0,
    },
    {
        'key': 'room_management',
        'label': 'Tabel: Manajemen Data Kamar & Gedung',
        'category': 'table',
        'menubar_key': 'menubar_kamar',
        'parent_key': 'mapping_room',
        'level': 0,
    },
    {
        'key': 'room_history',
        'label': 'Sub Menu: Riwayat Kamar',
        'category': 'submenu',
        'menubar_key': 'menubar_kamar',
        'parent_key': 'menubar_kamar',
        'level': 0,
    },
    {
        'key': 'tbl_room_history',
        'label': 'Tabel: Riwayat Hunian & Log Aktivitas Kamar',
        'category': 'table',
        'menubar_key': 'menubar_kamar',
        'parent_key': 'room_history',
        'level': 0,
    },

    # -------------------------------------------------------------------------
    # 3. MENUBAR: CLASSROOM
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_classroom',
        'label': 'Menubar: Classroom',
        'category': 'menubar',
        'menubar_key': 'menubar_classroom',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'classroom_dashboard',
        'label': 'Sub Menu: Dashboard Manajemen Ruang Kelas',
        'category': 'submenu',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'menubar_classroom',
        'level': 0,
    },
    {
        'key': 'tbl_classroom_dashboard',
        'label': 'Tabel: Ringkasan & Okupansi Ruang Kelas',
        'category': 'table',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'classroom_dashboard',
        'level': 0,
    },
    {
        'key': 'classroom_manage',
        'label': 'Sub Menu: Daftar & Denah Kelas',
        'category': 'submenu',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'menubar_classroom',
        'level': 0,
    },
    {
        'key': 'tbl_classroom_list',
        'label': 'Tabel: Manajemen Ruang Kelas & Kapasitas',
        'category': 'table',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'classroom_manage',
        'level': 0,
    },
    {
        'key': 'tbl_classroom_layout',
        'label': 'Tabel: Perancang Posisi Meja & Tempat Duduk',
        'category': 'table',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'classroom_manage',
        'level': 0,
    },
    {
        'key': 'classroom_schedule',
        'label': 'Sub Menu: Jadwal Penggunaan Kelas',
        'category': 'submenu',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'menubar_classroom',
        'level': 0,
    },
    {
        'key': 'tbl_classroom_usage',
        'label': 'Tabel: Jadwal Penggunaan Ruang Kelas (Diklat)',
        'category': 'table',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'classroom_schedule',
        'level': 0,
    },
    {
        'key': 'classroom_analytics',
        'label': 'Sub Menu: Diagram Analitik Penggunaan Kelas',
        'category': 'submenu',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'menubar_classroom',
        'level': 0,
    },
    {
        'key': 'tbl_classroom_analytics',
        'label': 'Tabel: Analitik & Ekspor Okupansi Ruang Kelas',
        'category': 'table',
        'menubar_key': 'menubar_classroom',
        'parent_key': 'classroom_analytics',
        'level': 0,
    },

    # -------------------------------------------------------------------------
    # 4. MENUBAR: PEMESANAN
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_pemesanan',
        'label': 'Menubar: Pemesanan',
        'category': 'menubar',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'current_trainings',
        'label': 'Sub Menu: Diklat Saat Ini',
        'category': 'submenu',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'menubar_pemesanan',
        'level': 0,
    },
    {
        'key': 'tbl_current_trainings',
        'label': 'Tabel: Daftar Diklat Saat Ini (Peserta & PIC)',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'current_trainings',
        'level': 0,
    },
    {
        'key': 'booking_list',
        'label': 'Sub Menu: Daftar Pemesanan',
        'category': 'submenu',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'menubar_pemesanan',
        'level': 2,
    },
    {
        'key': 'tbl_booking_list',
        'label': 'Tabel: Daftar Pemesanan Kamar',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'booking_list',
        'level': 2,
    },
    {
        'key': 'bulk_checkin',
        'label': 'Sub Menu: Check In Massal',
        'category': 'submenu',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'menubar_pemesanan',
        'level': 2,
    },
    {
        'key': 'tbl_bulk_checkin',
        'label': 'Tabel: Check In Massal & Alokasi Kamar',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'bulk_checkin',
        'level': 2,
    },
    {
        'key': 'to_quota_list',
        'label': 'Sub Menu: Kuota Kamar Diklat (TO)',
        'category': 'submenu',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'menubar_pemesanan',
        'level': 3,
    },
    {
        'key': 'tbl_to_quota',
        'label': 'Tabel: Pengajuan Kuota Kamar Diklat (TO)',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'to_quota_list',
        'level': 3,
    },
    {
        'key': 'tbl_to_participants',
        'label': 'Tabel: Daftar Peserta Diklat / Penghuni (TO)',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'to_quota_list',
        'level': 3,
    },
    {
        'key': 'actual_checkout',
        'label': 'Sub Menu: Checkout Aktual',
        'category': 'submenu',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'menubar_pemesanan',
        'level': 2,
    },
    {
        'key': 'tbl_actual_checkout',
        'label': 'Tabel: Checkout Aktual Penghuni',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'actual_checkout',
        'level': 2,
    },
    {
        'key': 'public_booking',
        'label': 'Sub Menu: Tautan Publik Pemesanan',
        'category': 'submenu',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'menubar_pemesanan',
        'level': 0,
    },
    {
        'key': 'booking_create',
        'label': 'Tabel: Form & Cek Status Pemesanan Publik',
        'category': 'table',
        'menubar_key': 'menubar_pemesanan',
        'parent_key': 'public_booking',
        'level': 0,
    },

    # -------------------------------------------------------------------------
    # 4. MENUBAR: KEUANGAN
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_keuangan',
        'label': 'Menubar: Keuangan',
        'category': 'menubar',
        'menubar_key': 'menubar_keuangan',
        'parent_key': None,
        'level': 2,
    },
    {
        'key': 'invoices',
        'label': 'Sub Menu: Invoice & Kwitansi',
        'category': 'submenu',
        'menubar_key': 'menubar_keuangan',
        'parent_key': 'menubar_keuangan',
        'level': 2,
    },
    {
        'key': 'tbl_invoices',
        'label': 'Tabel: Daftar Invoice & Kwitansi',
        'category': 'table',
        'menubar_key': 'menubar_keuangan',
        'parent_key': 'invoices',
        'level': 2,
    },
    {
        'key': 'rent_recap',
        'label': 'Sub Menu: Rekap Sewa',
        'category': 'submenu',
        'menubar_key': 'menubar_keuangan',
        'parent_key': 'menubar_keuangan',
        'level': 0,
    },
    {
        'key': 'tbl_rent_recap',
        'label': 'Tabel: Rekapitulasi Sewa Kamar',
        'category': 'table',
        'menubar_key': 'menubar_keuangan',
        'parent_key': 'rent_recap',
        'level': 0,
    },
    {
        'key': 'tariffs',
        'label': 'Tabel: Pengaturan Tarif Kamar',
        'category': 'table',
        'menubar_key': 'menubar_keuangan',
        'parent_key': 'rent_recap',
        'level': 1,
    },

    # -------------------------------------------------------------------------
    # 5. MENUBAR: PRESENSI
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_presensi',
        'label': 'Menubar: Presensi',
        'category': 'menubar',
        'menubar_key': 'menubar_presensi',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'today_officers',
        'label': 'Sub Menu: Petugas Hari Ini',
        'category': 'submenu',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'menubar_presensi',
        'level': 0,
    },
    {
        'key': 'tbl_today_officers',
        'label': 'Tabel: Daftar Petugas Jaga Hari Ini',
        'category': 'table',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'today_officers',
        'level': 0,
    },
    {
        'key': 'duty_schedule',
        'label': 'Sub Menu: Jadwal Piket Asrama',
        'category': 'submenu',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'menubar_presensi',
        'level': 0,
    },
    {
        'key': 'tbl_duty_schedule',
        'label': 'Tabel: Matriks & Pengaturan Jadwal Piket Asrama',
        'category': 'table',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'duty_schedule',
        'level': 0,
    },
    {
        'key': 'attendance',
        'label': 'Sub Menu: Presensi Petugas',
        'category': 'submenu',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'menubar_presensi',
        'level': 0,
    },
    {
        'key': 'tbl_attendance',
        'label': 'Tabel: Riwayat Presensi Harian Petugas',
        'category': 'table',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'attendance',
        'level': 0,
    },
    {
        'key': 'attendance_recap',
        'label': 'Sub Menu: Rekap Kehadiran',
        'category': 'submenu',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'menubar_presensi',
        'level': 1,
    },
    {
        'key': 'tbl_attendance_recap',
        'label': 'Tabel: Rekapitulasi Kehadiran Bulanan',
        'category': 'table',
        'menubar_key': 'menubar_presensi',
        'parent_key': 'attendance_recap',
        'level': 1,
    },

    # -------------------------------------------------------------------------
    # 6. MENUBAR: PEMELIHARAAN
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_pemeliharaan',
        'label': 'Menubar: Pemeliharaan',
        'category': 'menubar',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'damage_report',
        'label': 'Sub Menu: Lapor Kerusakan',
        'category': 'submenu',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'menubar_pemeliharaan',
        'level': 0,
    },
    {
        'key': 'tbl_damage_report',
        'label': 'Tabel: Formulir & Data Lapor Kerusakan',
        'category': 'table',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'damage_report',
        'level': 0,
    },
    {
        'key': 'repair_status',
        'label': 'Sub Menu: Status Perbaikan',
        'category': 'submenu',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'menubar_pemeliharaan',
        'level': 0,
    },
    {
        'key': 'tbl_repair_status',
        'label': 'Tabel: Daftar Status Perbaikan Kerusakan',
        'category': 'table',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'repair_status',
        'level': 0,
    },
    {
        'key': 'workorders',
        'label': 'Sub Menu: Lapor PA',
        'category': 'submenu',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'menubar_pemeliharaan',
        'level': 2,
    },
    {
        'key': 'tbl_workorders',
        'label': 'Tabel: LAPOR PA (Laporan Petugas Asrama)',
        'category': 'table',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'workorders',
        'level': 2,
    },
    {
        'key': 'facility_care',
        'label': 'Sub Menu: Perawatan Fasilitas',
        'category': 'submenu',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'menubar_pemeliharaan',
        'level': 2,
    },
    {
        'key': 'tbl_facility_care',
        'label': 'Tabel: Laporan Perawatan Titik Fasilitas',
        'category': 'table',
        'menubar_key': 'menubar_pemeliharaan',
        'parent_key': 'facility_care',
        'level': 2,
    },

    # -------------------------------------------------------------------------
    # 7. MENUBAR: KONSUMSI
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_konsumsi',
        'label': 'Menubar: Konsumsi',
        'category': 'menubar',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'food_menu',
        'label': 'Sub Menu: Menu Makanan',
        'category': 'submenu',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'menubar_konsumsi',
        'level': 0,
    },
    {
        'key': 'tbl_food_menu',
        'label': 'Tabel: Daftar Menu Makanan Harian',
        'category': 'table',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'food_menu',
        'level': 0,
    },
    {
        'key': 'food_poll',
        'label': 'Sub Menu: Polling Makanan',
        'category': 'submenu',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'menubar_konsumsi',
        'level': 0,
    },
    {
        'key': 'tbl_food_poll',
        'label': 'Tabel: Hasil Perolehan Polling Makanan',
        'category': 'table',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'food_poll',
        'level': 0,
    },
    {
        'key': 'food_allergies',
        'label': 'Sub Menu: Data Alergi',
        'category': 'submenu',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'menubar_konsumsi',
        'level': 0,
    },
    {
        'key': 'tbl_food_allergies',
        'label': 'Tabel: Daftar Alergi Makanan Penghuni',
        'category': 'table',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'food_allergies',
        'level': 0,
    },
    {
        'key': 'paid_food',
        'label': 'Sub Menu: Makanan Berbayar',
        'category': 'submenu',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'menubar_konsumsi',
        'level': 0,
    },
    {
        'key': 'tbl_paid_food',
        'label': 'Tabel: Katalog Makanan Berbayar',
        'category': 'table',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'paid_food',
        'level': 0,
    },
    {
        'key': 'paid_food_orders',
        'label': 'Sub Menu: Pesanan Masuk',
        'category': 'submenu',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'menubar_konsumsi',
        'level': 0,
    },
    {
        'key': 'tbl_paid_food_orders',
        'label': 'Tabel: Daftar Pesanan Masuk Makanan',
        'category': 'table',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'paid_food_orders',
        'level': 0,
    },
    {
        'key': 'food_qc',
        'label': 'Sub Menu: QC Permakanan',
        'category': 'submenu',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'menubar_konsumsi',
        'level': 0,
    },
    {
        'key': 'tbl_food_qc',
        'label': 'Tabel: Inspeksi QC Permakanan Peserta',
        'category': 'table',
        'menubar_key': 'menubar_konsumsi',
        'parent_key': 'food_qc',
        'level': 0,
    },

    # -------------------------------------------------------------------------
    # 8. MENUBAR: INFORMASI
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_informasi',
        'label': 'Menubar: Informasi',
        'category': 'menubar',
        'menubar_key': 'menubar_informasi',
        'parent_key': None,
        'level': 0,
    },
    {
        'key': 'facilities',
        'label': 'Sub Menu: Fasilitas Asrama',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'tbl_facilities',
        'label': 'Tabel: Daftar Fasilitas Asrama',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'facilities',
        'level': 0,
    },
    {
        'key': 'documentation',
        'label': 'Sub Menu: Dokumentasi',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'tbl_documentation',
        'label': 'Tabel: Galeri Dokumentasi Kegiatan',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'documentation',
        'level': 0,
    },
    {
        'key': 'documents',
        'label': 'Sub Menu: Dokumen & SOP',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 1,
    },
    {
        'key': 'tbl_documents',
        'label': 'Tabel: Arsip Dokumen & SOP',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'documents',
        'level': 1,
    },
    {
        'key': 'inventory',
        'label': 'Sub Menu: Inventaris',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'inventory_rooms',
        'label': 'Sub Menu: Daftar Inventaris Ruangan',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'tbl_inventory_rooms',
        'label': 'Tabel: Inventaris Ruangan Kamar',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'inventory_rooms',
        'level': 0,
    },
    {
        'key': 'inventory_household',
        'label': 'Sub Menu: Barang Rumah Tangga',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'household_stock_in',
        'label': 'Tabel: Tambah Barang Baru & Input Barang Masuk',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'inventory_household',
        'level': 0,
    },
    {
        'key': 'tbl_inventory_household',
        'label': 'Tabel: Stok & Pengambilan Barang Rumah Tangga',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'inventory_household',
        'level': 0,
    },
    {
        'key': 'tbl_inventory',
        'label': 'Tabel: Daftar Inventaris Barang',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'inventory',
        'level': 0,
    },
    {
        'key': 'item_loans',
        'label': 'Sub Menu: Peminjaman Barang Asrama',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'tbl_item_loans',
        'label': 'Tabel: Daftar & Formulir Peminjaman Barang Asrama',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'item_loans',
        'level': 0,
    },
    {
        'key': 'item_handovers',
        'label': 'Sub Menu: Serah Terima Barang Asrama',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 0,
    },
    {
        'key': 'tbl_item_handovers',
        'label': 'Tabel: Berita Acara Serah Terima Barang Asrama',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'item_handovers',
        'level': 0,
    },
    {
        'key': 'overtime_report',
        'label': 'Sub Menu: Laporan Lembur',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 1,
    },
    {
        'key': 'tbl_overtime',
        'label': 'Tabel: Daftar Laporan Lembur',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'overtime_report',
        'level': 1,
    },
    {
        'key': 'need_report',
        'label': 'Sub Menu: Laporan Kebutuhan',
        'category': 'submenu',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'menubar_informasi',
        'level': 1,
    },
    {
        'key': 'tbl_needs',
        'label': 'Tabel: Daftar Pengajuan Kebutuhan Barang',
        'category': 'table',
        'menubar_key': 'menubar_informasi',
        'parent_key': 'need_report',
        'level': 1,
    },

    # -------------------------------------------------------------------------
    # 9. MENUBAR: ADMINISTRASI
    # -------------------------------------------------------------------------
    {
        'key': 'menubar_administrasi',
        'label': 'Menubar: Administrasi',
        'category': 'menubar',
        'menubar_key': 'menubar_administrasi',
        'parent_key': None,
        'level': 1,
    },
    {
        'key': 'accounts',
        'label': 'Sub Menu: Manajemen Akun',
        'category': 'submenu',
        'menubar_key': 'menubar_administrasi',
        'parent_key': 'menubar_administrasi',
        'level': 1,
    },
    {
        'key': 'tbl_accounts',
        'label': 'Tabel: Daftar Akun Pengguna & Role',
        'category': 'table',
        'menubar_key': 'menubar_administrasi',
        'parent_key': 'accounts',
        'level': 1,
    },
    {
        'key': 'access_settings',
        'label': 'Sub Menu: Pengaturan Hak Akses',
        'category': 'submenu',
        'menubar_key': 'menubar_administrasi',
        'parent_key': 'menubar_administrasi',
        'level': 1,
    },
    {
        'key': 'tbl_access_settings',
        'label': 'Tabel: Matriks Hak Akses Role (Menubar, Sub Menu, Tabel)',
        'category': 'table',
        'menubar_key': 'menubar_administrasi',
        'parent_key': 'access_settings',
        'level': 1,
    },
]

ACCESS_CATALOG_BY_KEY = {item['key']: item for item in ACCESS_CATALOG}

DEFAULT_MENU_LEVELS = {item['key']: item['level'] for item in ACCESS_CATALOG}

MENUBAR_GROUPS = [
    ('menubar_utama', '1. Menubar Utama'),
    ('menubar_kamar', '2. Menubar Kamar & Hunian'),
    ('menubar_classroom', '3. Menubar Classroom'),
    ('menubar_pemesanan', '4. Menubar Pemesanan'),
    ('menubar_keuangan', '5. Menubar Keuangan'),
    ('menubar_presensi', '6. Menubar Presensi'),
    ('menubar_pemeliharaan', '7. Menubar Pemeliharaan'),
    ('menubar_konsumsi', '8. Menubar Konsumsi'),
    ('menubar_informasi', '9. Menubar Informasi'),
    ('menubar_administrasi', '10. Menubar Administrasi'),
]

CLASSROOM_MENU_KEYS = {
    'menubar_classroom',
    'classroom_dashboard',
    'tbl_classroom_dashboard',
    'classroom_manage',
    'tbl_classroom_list',
    'tbl_classroom_layout',
    'classroom_schedule',
    'tbl_classroom_usage',
    'classroom_analytics',
    'tbl_classroom_analytics',
}

CLASSROOM_USAGE_MENU_KEYS = {
    'classroom_schedule',
    'tbl_classroom_usage',
}

CRUD_ACTIONS = [
    ('view', 'Lihat'),
    ('edit', 'Ubah'),
    ('add', 'Tambah'),
    ('delete', 'Hapus'),
]

TO_RESTRICTED_MENUS = {
    'facilities', 'tbl_facilities',
    'food_menu', 'tbl_food_menu',
    'food_poll', 'tbl_food_poll',
    'documentation', 'tbl_documentation',
}

PATH_ACCESS_MAP = [
    ('/administrasi/hak-akses/', 'access_settings', 'tbl_access_settings'),
    ('/administrasi/backup-gdrive/', 'access_settings', 'tbl_access_settings'),
    ('/administrasi/role/', 'accounts', 'tbl_accounts'),
    ('/administrasi/akun/live/', 'accounts', 'tbl_accounts'),
    ('/administrasi/akun/', 'accounts', 'tbl_accounts'),
    ('/kamar/mapping/', 'mapping_room', 'tbl_mapping_room'),
    ('/kamar/riwayat/', 'room_history', 'tbl_room_history'),
    ('/classroom/analitik/', 'classroom_analytics', 'tbl_classroom_analytics'),
    ('/classroom/jadwal/', 'classroom_schedule', 'tbl_classroom_usage'),
    ('/classroom/daftar/', 'classroom_manage', 'tbl_classroom_list'),
    ('/classroom/', 'classroom_dashboard', 'tbl_classroom_dashboard'),
    ('/pemesanan/diklat-saat-ini/', 'current_trainings', 'tbl_current_trainings'),
    ('/pemesanan/daftar/', 'booking_list', 'tbl_booking_list'),
    ('/pemesanan/checkin-massal/', 'bulk_checkin', 'tbl_bulk_checkin'),
    ('/pemesanan/diklat-to/', 'to_quota_list', 'tbl_to_quota'),
    ('/pemesanan/checkout-aktual/', 'actual_checkout', 'tbl_actual_checkout'),
    ('/keuangan/invoice/', 'invoices', 'tbl_invoices'),
    ('/keuangan/rekap-sewa/', 'rent_recap', 'tbl_rent_recap'),
    ('/kehadiran/petugas-hari-ini/', 'today_officers', 'tbl_today_officers'),
    ('/kehadiran/jadwal-piket/', 'duty_schedule', 'tbl_duty_schedule'),
    ('/kehadiran/presensi/', 'attendance', 'tbl_attendance'),
    ('/kehadiran/rekap/', 'attendance_recap', 'tbl_attendance_recap'),
    ('/kehadiran/rekap/delete/', 'attendance_recap', 'tbl_attendance_recap'),
    ('/pemeliharaan/lapor-kerusakan/', 'damage_report', 'tbl_damage_report'),
    ('/pemeliharaan/status-perbaikan/', 'repair_status', 'tbl_repair_status'),
    ('/pemeliharaan/lembar-kerja/', 'workorders', 'tbl_workorders'),
    ('/pemeliharaan/perawatan-fasilitas/', 'facility_care', 'tbl_facility_care'),
    ('/makanan/menu/', 'food_menu', 'tbl_food_menu'),
    ('/makanan/polling/', 'food_poll', 'tbl_food_poll'),
    ('/makanan/alergi/', 'food_allergies', 'tbl_food_allergies'),
    ('/makanan/berbayar/', 'paid_food', 'tbl_paid_food'),
    ('/makanan/pesanan/', 'paid_food_orders', 'tbl_paid_food_orders'),
    ('/makanan/qc/', 'food_qc', 'tbl_food_qc'),
    ('/informasi/fasilitas/', 'facilities', 'tbl_facilities'),
    ('/informasi/dokumentasi/', 'documentation', 'tbl_documentation'),
    ('/informasi/dokumen/', 'documents', 'tbl_documents'),
    ('/informasi/inventaris/ruangan/', 'inventory_rooms', 'tbl_inventory_rooms'),
    ('/informasi/inventaris/rumah-tangga/masuk/', 'inventory_household', 'household_stock_in'),
    ('/informasi/inventaris/rumah-tangga/keluar/', 'inventory_household', 'tbl_inventory_household'),
    ('/informasi/inventaris/rumah-tangga/', 'inventory_household', 'tbl_inventory_household'),
    ('/informasi/inventaris/', 'inventory', 'tbl_inventory'),
    ('/informasi/peminjaman-barang/', 'item_loans', 'tbl_item_loans'),
    ('/informasi/serah-terima-barang/', 'item_handovers', 'tbl_item_handovers'),
    ('/informasi/lembur/', 'overtime_report', 'tbl_overtime'),
    ('/informasi/kebutuhan/', 'need_report', 'tbl_needs'),
    ('/diagram/', 'analytics', 'tbl_analytics'),
    ('/display/pengaturan/', 'display_fullscreen', 'display_settings'),
    ('/display/', 'display_fullscreen', 'display_settings'),
    ('/notifications/pengaturan/', 'notification_history', 'notification_settings'),
    ('/notifications/delete/', 'notification_history', 'tbl_notification_history'),
    ('/notifications/', 'notification_history', 'tbl_notification_history'),
]


def _normalize_role(role_val):
    if not role_val:
        return ''
    r = str(role_val).strip()
    role_map = {
        'admin': 'Admin',
        'petugas': 'Petugas',
        'keuangan': 'Keuangan',
        'monitoring': 'Monitoring',
        'qc permakanan': 'QC Permakanan',
        'qc_permakanan': 'QC Permakanan',
        'qc makanan': 'QC Permakanan',
        'upu': 'UPU',
        'cs': 'CS',
        'teknisi': 'Teknisi',
        'user': 'User',
        'viewer': 'Viewer',
        'kitchen': 'Kitchen',
        'penjual': 'Penjual',
        'to': 'TO',
    }
    if r.lower() in role_map:
        return role_map[r.lower()]
    try:
        from accounts.models import RoleDefinition
        rd = RoleDefinition.get_by_code(r, case_insensitive=True)
        if rd:
            return rd.code
    except Exception:
        pass
    return r


def build_permission_cache(roles=None):
    """
    Memuat seluruh MenuPermission dan ActionPermission dalam 2 query database
    menggunakan values_list (tanpa overhead instansiasi ribuan objek ORM)
    agar evaluasi matriks seluruh Menubar, Sub Menu, dan Tabel berjalan instan.
    """
    mp_qs = MenuPermission.objects.all()
    ap_qs = ActionPermission.objects.all()
    if roles:
        role_set = set(roles)
        if 'UPU' in role_set:
            role_set.add('Petugas')
        mp_qs = mp_qs.filter(role__in=list(role_set))
        ap_qs = ap_qs.filter(role__in=list(role_set))

    view_map = {
        (role, menu_key): custom_allowed
        for role, menu_key, custom_allowed in mp_qs.values_list('role', 'menu_key', 'custom_allowed')
    }
    action_map = {
        (role, menu_key, action): allowed
        for role, menu_key, action, allowed in ap_qs.values_list('role', 'menu_key', 'action', 'allowed')
    }

    return {'view_map': view_map, 'action_map': action_map}


def get_request_permission_cache(request, user=None):
    """
    Mengambil atau membuat cache hak akses per-request yang hanya memuat role pengguna
    yang sedang login, sehingga tidak ada query berulang antara middleware, view, dan context processor.
    """
    if request is None:
        return None
    cache = getattr(request, '_perm_cache', None)
    if cache is not None:
        return cache
    u = user or getattr(request, 'user', None)
    if u and getattr(u, 'is_authenticated', False):
        if getattr(u, 'is_superuser', False):
            cache = {'view_map': {}, 'action_map': {}}
        else:
            role = _normalize_role(getattr(u, 'role', ''))
            cache = build_permission_cache(roles=[role] if role else None)
        request._perm_cache = cache
        return cache
    return None


def is_classroom_manager_role(role):
    """
    Mengembalikan True jika role adalah Super Admin ('Admin') atau 'Admin Asrama'
    (baik melalui kode role maupun nama tampilan di RoleDefinition).
    """
    if not role:
        return False
    norm = re.sub(r'[\s_-]+', ' ', str(role).strip().lower())
    if norm in ('admin', 'super admin', 'superadmin', 'admin asrama', 'adminasrama'):
        return True
    try:
        from accounts.models import RoleDefinition
        rd = RoleDefinition.get_by_code(str(role).strip(), case_insensitive=True)
        if rd:
            rd_name = re.sub(r'[\s_-]+', ' ', str(rd.name or '').strip().lower())
            if rd_name in ('super admin', 'superadmin', 'admin asrama', 'adminasrama'):
                return True
    except Exception:
        pass
    return False


def is_pj_kelas_role(role):
    """
    Mengembalikan True jika role adalah 'PJ Kelas' (Penanggung Jawab Kelas),
    baik melalui kode role maupun nama tampilan pada RoleDefinition.
    """
    if not role:
        return False
    norm = re.sub(r'[\s_-]+', ' ', str(role).strip().lower())
    if norm in ('pj kelas', 'pjkelas', 'penanggung jawab kelas'):
        return True
    try:
        from accounts.models import RoleDefinition
        rd = RoleDefinition.get_by_code(str(role).strip(), case_insensitive=True)
        if rd:
            rd_name = re.sub(r'[\s_-]+', ' ', str(rd.name or '').strip().lower())
            if rd_name in ('pj kelas', 'pjkelas', 'penanggung jawab kelas'):
                return True
    except Exception:
        pass
    return False


def is_classroom_scheduler_role(role):
    """
    Role yang secara bawaan berhak mengisi, mengubah, dan menghapus jadwal
    penggunaan ruang kelas: Super Admin, Admin Asrama, dan PJ Kelas.
    """
    return is_classroom_manager_role(role) or is_pj_kelas_role(role)


def get_default_view_for_role(role, menu_key):
    """
    Menghitung hak akses Lihat (view) bawaan untuk setiap role
    sehingga seluruh menubar dan modul operasional aktif sesuai fungsinya.
    """
    role = _normalize_role(role)
    if role == 'Admin':
        return True

    # Aturan B12: Role TO tidak mengakses Fasilitas, Menu Makanan, Polling, Dokumentasi
    if role == 'TO' and menu_key in TO_RESTRICTED_MENUS:
        return False

    level = DEFAULT_MENU_LEVELS.get(menu_key, 0)

    # Level 1: Khusus Admin, namun Keuangan dapat mengelola tarif kamar secara bawaan
    if level == 1:
        if role == 'Keuangan' and menu_key in ('tariffs', 'tbl_tariffs', 'tbl_invoices'):
            return True
        if role == 'Monitoring' and menu_key in ('accounts', 'tbl_accounts'):
            return True
        return role == 'Admin'

    # Level 2: Admin, Petugas, Keuangan, Monitoring, UPU, CS (Analytics, Booking List, Checkout Aktual, Invoices, Work Orders, Perawatan)
    if level == 2:
        return role in ('Admin', 'Petugas', 'Keuangan', 'Monitoring', 'UPU', 'CS')

    # Level 3: Admin, Petugas, Keuangan, Monitoring, UPU, CS, dan Training Officer (TO) (Kuota Kamar Diklat TO)
    if level == 3:
        return role in ('Admin', 'Petugas', 'Keuangan', 'Monitoring', 'UPU', 'CS', 'TO')

    # Level 0 (Level umum):
    # Petugas, Keuangan, Monitoring, UPU, CS, Teknisi, User, TO, Penjual, Kitchen, QC Permakanan, Viewer, PJ Kelas
    if role in ('Admin', 'Petugas', 'Keuangan', 'Monitoring', 'UPU', 'CS') or is_classroom_manager_role(role):
        return True

    # Role PJ Kelas: fokus pada Dashboard Utama, seluruh Menubar Classroom, dan Diklat Saat Ini
    if is_pj_kelas_role(role):
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        if mb == 'menubar_classroom':
            return True
        return menu_key in (
            'menubar_utama', 'dashboard', 'tbl_dashboard_summary',
            'notification_history', 'tbl_notification_history',
            'menubar_pemesanan', 'current_trainings', 'tbl_current_trainings',
        )

    # Menu informasi Petugas Hari Ini, Jadwal Piket Asrama (dan grup menubar_presensi), Classroom serta Diklat Saat Ini dapat dilihat oleh seluruh role aktif secara bawaan
    if menu_key in ('menubar_presensi', 'today_officers', 'tbl_today_officers', 'duty_schedule', 'tbl_duty_schedule', 'current_trainings', 'tbl_current_trainings'):
        return True

    if role == 'Teknisi':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        return mb in ('menubar_utama', 'menubar_kamar', 'menubar_classroom', 'menubar_pemeliharaan', 'menubar_informasi')

    if role == 'TO':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        if mb in ('menubar_utama', 'menubar_pemesanan', 'menubar_kamar', 'menubar_classroom'):
            return True
        return menu_key in ('dashboard', 'to_quota_list', 'booking_list', 'actual_checkout', 'public_booking', 'mapping_room', 'room_history')

    if role == 'Penjual':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        return mb in ('menubar_utama', 'menubar_konsumsi')

    if role == 'Kitchen':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        return mb in ('menubar_utama', 'menubar_konsumsi')

    if role == 'QC Permakanan':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        return mb in ('menubar_utama', 'menubar_konsumsi', 'menubar_informasi', 'menubar_presensi')

    if role == 'Viewer':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        return mb in ('menubar_utama', 'menubar_kamar', 'menubar_classroom') and menu_key in (
            'menubar_utama', 'dashboard', 'display_fullscreen',
            'menubar_kamar', 'mapping_room', 'room_history',
            'menubar_classroom', 'classroom_dashboard', 'tbl_classroom_dashboard',
            'classroom_manage', 'tbl_classroom_list', 'tbl_classroom_layout',
            'classroom_schedule', 'tbl_classroom_usage',
            'classroom_analytics', 'tbl_classroom_analytics',
        )

    if role == 'User':
        meta = ACCESS_CATALOG_BY_KEY.get(menu_key, {})
        mb = meta.get('menubar_key', menu_key)
        return mb in ('menubar_utama', 'menubar_kamar', 'menubar_classroom', 'menubar_presensi', 'menubar_pemeliharaan', 'menubar_konsumsi', 'menubar_informasi')

    return True


def get_role_view_permission(role, menu_key, cache=None):
    """
    Mengevaluasi izin Lihat (view) untuk nama role tertentu pada menu_key
    (Menubar, Sub Menu, atau Tabel).
    Pengaturan Hak Akses selalu aktif untuk Super Admin / Admin agar tidak terkunci.
    """
    role = _normalize_role(role)

    # Super Admin / Admin selalu memiliki hak akses penuh ke halaman Pengaturan Hak Akses
    if role == 'Admin' and menu_key in ('menubar_administrasi', 'access_settings', 'tbl_access_settings'):
        return True

    if cache is not None:
        view_map = cache['view_map']
        val = view_map.get((role, menu_key))
        if val is not None:
            return val

        if role == 'UPU':
            val_petugas = view_map.get(('Petugas', menu_key))
            if val_petugas is not None:
                return val_petugas

        return get_default_view_for_role(role, menu_key)

    perm = MenuPermission.objects.filter(role=role, menu_key=menu_key).first()
    if perm and perm.custom_allowed is not None:
        return perm.custom_allowed

    if role == 'UPU':
        perm_petugas = MenuPermission.objects.filter(role='Petugas', menu_key=menu_key).first()
        if perm_petugas and perm_petugas.custom_allowed is not None:
            return perm_petugas.custom_allowed

    return get_default_view_for_role(role, menu_key)


def get_role_action_permission(role, menu_key, action, cache=None):
    """
    Mengevaluasi izin aksi (view, edit, add, delete) untuk nama role tertentu
    pada menu_key (Menubar, Sub Menu, atau Tabel).
    """
    role = _normalize_role(role)
    act_map = {
        'lihat': 'view',
        'view': 'view',
        'ubah': 'edit',
        'edit': 'edit',
        'tambah': 'add',
        'add': 'add',
        'hapus': 'delete',
        'delete': 'delete',
    }
    norm_action = act_map.get(str(action).lower(), str(action).lower())

    if norm_action == 'view':
        return get_role_view_permission(role, menu_key, cache=cache)

    if role == 'Admin' and menu_key in ('menubar_administrasi', 'access_settings', 'tbl_access_settings'):
        return True

    # Jika role tidak memiliki izin Lihat, otomatis tidak dapat Ubah / Tambah / Hapus
    if not get_role_view_permission(role, menu_key, cache=cache):
        return False

    if cache is not None:
        action_map = cache['action_map']
        val = action_map.get((role, menu_key, norm_action))
        if val is not None:
            return val
        if norm_action == 'view':
            return get_role_view_permission(role, menu_key, cache=cache)
        if menu_key in CLASSROOM_USAGE_MENU_KEYS:
            return is_classroom_scheduler_role(role)
        if menu_key in CLASSROOM_MENU_KEYS:
            return is_classroom_manager_role(role)
        if role in ('User', 'Viewer', 'Monitoring') or is_pj_kelas_role(role):
            return False
        return get_role_view_permission(role, menu_key, cache=cache)

    action_perm = ActionPermission.objects.filter(
        role=role,
        menu_key=menu_key,
        action=norm_action
    ).first()
    if action_perm is not None:
        return action_perm.allowed

    # Bawaan: aksi lihat mengikuti izin lihat.
    # Khusus Jadwal Penggunaan Classroom: Super Admin, Admin Asrama, dan PJ Kelas dapat mengisi/ubah/hapus.
    # Khusus Manajemen Kelas & Denah Classroom: hanya Super Admin & Admin Asrama secara bawaan.
    if norm_action == 'view':
        return get_role_view_permission(role, menu_key, cache=cache)
    if menu_key in CLASSROOM_USAGE_MENU_KEYS:
        return is_classroom_scheduler_role(role)
    if menu_key in CLASSROOM_MENU_KEYS:
        return is_classroom_manager_role(role)
    if role in ('User', 'Viewer', 'Monitoring') or is_pj_kelas_role(role):
        return False
    return get_role_view_permission(role, menu_key, cache=cache)


def can_view(user, menu_key, cache=None):
    """
    Evaluasi hak akses Lihat (view) untuk objek User pada Menubar, Sub Menu, atau Tabel.
    Superuser selalu bernilai True.
    """
    if not user or not user.is_authenticated:
        return False

    if getattr(user, 'status', 'active') != 'active' and not user.is_superuser and not getattr(user, '_is_impersonated_by_admin', False):
        return False

    # Superuser selalu memiliki akses penuh tanpa pembatasan
    if user.is_superuser:
        return True

    role = _normalize_role(getattr(user, 'role', ''))
    return get_role_view_permission(role, menu_key, cache=cache)


def can_do(user, menu_key, action, cache=None):
    """
    Evaluasi hak akses aksi (view/lihat, edit/ubah, add/tambah, delete/hapus)
    untuk objek User pada Menubar, Sub Menu, atau Tabel.
    Superuser selalu bernilai True.
    """
    if not user or not user.is_authenticated:
        return False

    if getattr(user, 'status', 'active') != 'active' and not user.is_superuser and not getattr(user, '_is_impersonated_by_admin', False):
        return False

    if user.is_superuser:
        return True

    role = _normalize_role(getattr(user, 'role', ''))
    return get_role_action_permission(role, menu_key, action, cache=cache)


def resolve_path_permissions(user, path, cache=None):
    """
    Menentukan konteks hak akses (Lihat, Ubah, Tambah, Hapus) pada URL aktif
    baik untuk level Menubar, Sub Menu, maupun Tabel.
    """
    if not user or not user.is_authenticated:
        return None

    if user.is_superuser:
        return {
            'menubar_key': None,
            'submenu_key': None,
            'table_key': None,
            'view': True,
            'view_table': True,
            'edit': True,
            'add': True,
            'delete': True,
        }

    submenu_key = 'dashboard' if path == '/' else None
    table_key = 'tbl_dashboard_summary' if path == '/' else None

    if not submenu_key:
        if path.startswith('/classroom/') and '/denah/' in path:
            submenu_key = 'classroom_manage'
            table_key = 'tbl_classroom_layout'
        else:
            for prefix, sm_key, tbl_key in PATH_ACCESS_MAP:
                if path.startswith(prefix):
                    submenu_key = sm_key
                    table_key = tbl_key
                    break

    if not submenu_key:
        return None

    meta = ACCESS_CATALOG_BY_KEY.get(submenu_key, {})
    menubar_key = meta.get('menubar_key', 'menubar_utama')

    can_view_menubar = can_view(user, menubar_key, cache=cache)
    can_view_submenu = can_view(user, submenu_key, cache=cache)
    can_view_table = can_view(user, table_key, cache=cache) if table_key else can_view_submenu

    can_edit = can_do(user, submenu_key, 'edit', cache=cache) and (can_do(user, table_key, 'edit', cache=cache) if table_key else True)
    can_add = can_do(user, submenu_key, 'add', cache=cache) and (can_do(user, table_key, 'add', cache=cache) if table_key else True)
    can_delete = can_do(user, submenu_key, 'delete', cache=cache) and (can_do(user, table_key, 'delete', cache=cache) if table_key else True)

    # Seluruh pengguna terautentikasi dapat membuka katalog makanan berbayar dan riwayat pesanannya
    if submenu_key in ('paid_food', 'paid_food_orders'):
        can_view_submenu = True
        can_view_table = True
        can_add = True
        can_edit = True

    # Hormati izin DisplayAccess (Boleh Buka Display & Boleh Mengatur Display Mandiri) untuk semua role
    if submenu_key == 'display_fullscreen':
        user_role = getattr(user, 'role', '')
        if user_role:
            da = (
                DisplayAccess.objects.filter(role=user_role).first()
                or DisplayAccess.objects.filter(role__iexact=user_role).first()
            )
            if da:
                if da.can_open and not path.startswith('/display/pengaturan/'):
                    can_view_submenu = True
                if da.controls_own:
                    can_view_submenu = True
                    can_view_table = True
                    can_edit = True
                    can_add = True
                    can_delete = True

    return {
        'menubar_key': menubar_key,
        'submenu_key': submenu_key,
        'table_key': table_key,
        'view': can_view_submenu,
        'view_table': can_view_table,
        'edit': can_edit,
        'add': can_add,
        'delete': can_delete,
    }
