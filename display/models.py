from django.db import models
from django.core.exceptions import ValidationError


# =============================================================================
# KATALOG MENU & SUBMENU SADEWA UNTUK SLIDE DISPLAY MONITOR
# =============================================================================
SADEWA_MENU_GROUPS = [
    {
        'menu_key': 'menubar_utama',
        'menu_name': 'Utama',
        'icon': 'fa-solid fa-house text-blue-400',
        'submenus': [
            {
                'id': 'dashboard',
                'label': 'Status Okupansi Kamar Asrama',
                'menu_name': 'Utama',
                'submenu_name': 'Dashboard',
                'description': 'Menampilkan persentase okupansi keseluruhan, jumlah kamar tersedia, terisi, hold, rusak, dan tabel rincian gedung.',
                'default_duration': 15,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'analytics',
                'label': 'Diagram Capaian & Kinerja Operasional',
                'menu_name': 'Utama',
                'submenu_name': 'Diagram Keseluruhan',
                'description': 'Grafik proporsi status kamar (doughnut) dan okupansi per gedung vs target okupansi (bar/line chart).',
                'default_duration': 15,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'notification_history',
                'label': 'Riwayat Notifikasi Sistem & Lonceng',
                'menu_name': 'Utama',
                'submenu_name': 'Riwayat Notifikasi',
                'description': 'Daftar notifikasi terbaru dari pemesanan kamar, pesanan makanan, laporan kerusakan, dan info sistem.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_kamar',
        'menu_name': 'Kamar & Hunian',
        'icon': 'fa-solid fa-bed text-emerald-400',
        'submenus': [
            {
                'id': 'mapping_room',
                'label': 'Denah & Mapping Kamar Asrama',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Mapping Room',
                'description': 'Visualisasi denah penataan kamar dan ranjang tidur penghuni asrama secara lengkap per gedung & lantai.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'room_history',
                'label': 'Riwayat & Status Kamar',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Riwayat Kamar',
                'description': 'Catatan pergantian status kamar dan riwayat hunian terkini.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_classroom',
        'menu_name': 'Classroom',
        'icon': 'fa-solid fa-chalkboard-user text-amber-400',
        'submenus': [
            {
                'id': 'classroom_dashboard',
                'label': 'Dashboard Ruang Kelas BP3 Curug',
                'menu_name': 'Classroom',
                'submenu_name': 'Dashboard Ruang Kelas',
                'description': 'Ringkasan ketersediaan ruang kelas hari ini, jumlah kelas terpakai, tersedia, kapasitas kursi, dan diklat berjalan.',
                'default_duration': 15,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'classroom_manage',
                'label': 'Daftar & Denah Ruang Kelas',
                'menu_name': 'Classroom',
                'submenu_name': 'Daftar & Denah Kelas',
                'description': 'Katalog ruang kelas lengkap dengan lokasi, kapasitas kursi, dan konfigurasi tipe tata letak meja/kursi.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'classroom_schedule',
                'label': 'Jadwal Penggunaan Ruang Kelas',
                'menu_name': 'Classroom',
                'submenu_name': 'Jadwal Penggunaan Kelas',
                'description': 'Daftar jadwal penggunaan ruang kelas yang sedang berjalan dan akan datang lengkap dengan PIC & jumlah peserta.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'classroom_analytics',
                'label': 'Diagram Analitik & Okupansi Kelas',
                'menu_name': 'Classroom',
                'submenu_name': 'Diagram Analitik Kelas',
                'description': 'Statistik tingkat okupansi ruang kelas bulan berjalan, rincian pemakaian per kelas, dan rekap per diklat.',
                'default_duration': 15,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_pemesanan',
        'menu_name': 'Pemesanan',
        'icon': 'fa-solid fa-calendar-check text-cyan-400',
        'submenus': [
            {
                'id': 'trainings',
                'label': 'Jadwal Diklat & Kegiatan Aktif',
                'menu_name': 'Pemesanan',
                'submenu_name': 'Diklat Saat Ini',
                'description': 'Daftar nama kegiatan diklat yang sedang berlangsung di BP3 Curug, tanggal pelaksanaan, dan estimasi peserta.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'booking_list',
                'label': 'Daftar Pemesanan Kamar Asrama',
                'menu_name': 'Pemesanan',
                'submenu_name': 'Daftar Pemesanan',
                'description': 'Ringkasan status pengajuan pemesanan kamar (Menunggu / Dikonfirmasi) dan daftar booking terbaru.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'bulk_checkin',
                'label': 'Monitoring Check In Massal',
                'menu_name': 'Pemesanan',
                'submenu_name': 'Check In Massal',
                'description': 'Daftar rombongan dan alokasi kamar yang diproses melalui fitur Check In Massal.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'to_quota_list',
                'label': 'Kuota Kamar Diklat (Training Officer)',
                'menu_name': 'Pemesanan',
                'submenu_name': 'Kuota Kamar Diklat (TO)',
                'description': 'Status pengajuan dan alokasi kuota kamar diklat oleh Training Officer (TO).',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'actual_checkout',
                'label': 'Log Checkout Aktual Penghuni',
                'menu_name': 'Pemesanan',
                'submenu_name': 'Checkout Aktual',
                'description': 'Daftar catatan keluar/checkout aktual penghuni kamar asrama terbaru.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'public_booking',
                'label': 'Informasi & Tautan Pemesanan Publik',
                'menu_name': 'Pemesanan',
                'submenu_name': 'Tautan Publik',
                'description': 'Panduan pemesanan kamar online, jam operasional Check-In/Check-Out, tarif kamar aktif, dan galeri kamar.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_keuangan',
        'menu_name': 'Keuangan',
        'icon': 'fa-solid fa-file-invoice-dollar text-green-400',
        'submenus': [
            {
                'id': 'invoices',
                'label': 'Daftar Invoice & Kwitansi Sewa',
                'menu_name': 'Keuangan',
                'submenu_name': 'Invoice & Kwitansi',
                'description': 'Ringkasan status pembayaran tagihan sewa kamar (Lunas / Belum Lunas) dan daftar invoice terbaru.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'rent_recap',
                'label': 'Rekapitulasi Sewa & Tarif Kamar',
                'menu_name': 'Keuangan',
                'submenu_name': 'Rekap Sewa',
                'description': 'Ringkasan rekap sewa kamar bulan berjalan, tarif resmi Executive/Standard/Extra Bed, dan kolektibilitas.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_presensi',
        'menu_name': 'Presensi',
        'icon': 'fa-solid fa-id-badge text-emerald-400',
        'submenus': [
            {
                'id': 'today_officers',
                'label': 'Petugas Jaga Asrama Hari Ini',
                'menu_name': 'Presensi',
                'submenu_name': 'Petugas Hari Ini',
                'description': 'Menampilkan daftar petugas jaga hari ini dari data presensi: Nama Petugas, Shift, No WA/Telpon, dan Foto.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'duty_schedule',
                'label': 'Jadwal Piket Asrama',
                'menu_name': 'Presensi',
                'submenu_name': 'Jadwal Piket Asrama',
                'description': 'Jadwal piket shift petugas asrama hari ini dan beberapa hari ke depan sesuai skema rotasi aktif.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'attendance',
                'label': 'Log Presensi Petugas Jaga',
                'menu_name': 'Presensi',
                'submenu_name': 'Presensi Petugas',
                'description': 'Riwayat kehadiran masuk dan pulang petugas jaga asrama terbaru beserta shift dan lokasi.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'attendance_recap',
                'label': 'Rekap Kehadiran Bulanan Petugas',
                'menu_name': 'Presensi',
                'submenu_name': 'Rekap Kehadiran',
                'description': 'Rekapitulasi total sesi kehadiran dan distribusi shift per petugas pada bulan berjalan.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_pemeliharaan',
        'menu_name': 'Pemeliharaan',
        'icon': 'fa-solid fa-screwdriver-wrench text-rose-400',
        'submenus': [
            {
                'id': 'damage_report',
                'label': 'Laporan Kerusakan Fasilitas & Kamar',
                'menu_name': 'Pemeliharaan',
                'submenu_name': 'Lapor Kerusakan',
                'description': 'Daftar laporan kerusakan kamar dan fasilitas asrama yang masuk beserta pelapor dan status penanganan.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'repair_status',
                'label': 'Status Perbaikan & Progres Teknisi',
                'menu_name': 'Pemeliharaan',
                'submenu_name': 'Status Perbaikan',
                'description': 'Ringkasan progres perbaikan (Menunggu, Sedang Dikerjakan, Selesai) dan tindakan teknisi terkini.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'workorders',
                'label': 'LAPOR PA (Laporan Petugas Asrama)',
                'menu_name': 'Pemeliharaan',
                'submenu_name': 'Lapor PA',
                'description': 'Pemantauan lembar kerja dan laporan harian petugas asrama (LAPOR PA).',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'facility_care',
                'label': 'Perawatan Fasilitas Asrama',
                'menu_name': 'Pemeliharaan',
                'submenu_name': 'Perawatan Fasilitas',
                'description': 'Jadwal dan catatan pembersihan serta pemeliharaan rutin sarana dan prasarana asrama.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_konsumsi',
        'menu_name': 'Konsumsi',
        'icon': 'fa-solid fa-utensils text-amber-400',
        'submenus': [
            {
                'id': 'today_menu',
                'label': 'Sajian Menu Makanan Hari Ini',
                'menu_name': 'Konsumsi',
                'submenu_name': 'Menu Makanan',
                'description': 'Informasi hidangan sarapan pagi, makan siang, dan makan malam yang disajikan dapur asrama BP3 Curug hari ini.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': True,
            },
            {
                'id': 'food_poll',
                'label': 'Hasil Polling Makanan Harian',
                'menu_name': 'Konsumsi',
                'submenu_name': 'Polling Makanan',
                'description': 'Perolehan suara dan preferensi menu makanan harian peserta diklat / penghuni asrama.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'food_qc',
                'label': 'Quality Control (QC) Permakanan',
                'menu_name': 'Konsumsi',
                'submenu_name': 'QC Permakanan',
                'description': 'Lembar inspeksi mutu dan higienitas sajian makanan per sesi makan oleh petugas QC.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'allergies',
                'label': 'Informasi Alergi Makanan Tamu',
                'menu_name': 'Konsumsi',
                'submenu_name': 'Data Alergi',
                'description': 'Catatan pantangan dan alergi makanan peserta diklat untuk perhatian petugas dapur.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'paid_food',
                'label': 'Kantin & Makanan Berbayar Asrama',
                'menu_name': 'Konsumsi',
                'submenu_name': 'Makanan Berbayar',
                'description': 'Katalog produk makanan/minuman berbayar beserta foto, harga tertera, dan panduan scan QRIS resmi.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'paid_food_orders',
                'label': 'Daftar Transaksi Pesanan Masuk',
                'menu_name': 'Konsumsi',
                'submenu_name': 'Pesanan Masuk',
                'description': 'Status pemrosesan pesanan makanan berbayar dan nomor antrean pemesan.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_informasi',
        'menu_name': 'Fasilitas dan Dokumentasi',
        'icon': 'fa-solid fa-circle-info text-teal-400',
        'submenus': [
            {
                'id': 'facilities',
                'label': 'Fasilitas Asrama BP3 Curug',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Fasilitas Asrama',
                'description': 'Galeri fasilitas asrama lengkap dengan foto, nama, kapasitas, dan jam operasional.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'documentation',
                'label': 'Galeri Dokumentasi Kegiatan Asrama',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Dokumentasi',
                'description': 'Sorotan foto-foto dokumentasi aktivitas diklat dan kegiatan penghuni asrama.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': True,
            },
            {
                'id': 'documents',
                'label': 'Dokumen Asrama & Standar SOP',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Dokumen & SOP',
                'description': 'Informasi tata tertib, SOP asrama, dan berkas panduan penghuni.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'nodin_list',
                'label': 'Daftar Nota Dinas (NODIN)',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Nota Dinas (NODIN)',
                'description': 'Daftar arsip surat Nota Dinas Unit Asrama terbaru beserta nomor surat, tanggal, dan perihal.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'inventory_rooms',
                'label': 'Inventaris Kamar & Ruangan',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Daftar Inventaris Ruangan',
                'description': 'Rekapitulasi inventaris perlengkapan kamar dan aset asrama beserta kondisi barang.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'inventory_household',
                'label': 'Stok Barang Rumah Tangga Asrama',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Barang Rumah Tangga',
                'description': 'Pemantauan stok barang rumah tangga & bahan habis pakai (Aman, Menipis, Habis).',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'item_loans',
                'label': 'Peminjaman Barang Asrama',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Peminjaman Barang',
                'description': 'Daftar peminjaman barang asrama yang sedang dipinjam, terlambat, maupun sudah dikembalikan.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'item_handovers',
                'label': 'Serah Terima Barang (BAST)',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Serah Terima Barang',
                'description': 'Daftar Berita Acara Serah Terima Barang (BAST) terbaru beserta pihak penyerah dan penerima.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'overtime_reports',
                'label': 'Laporan Lembur Petugas',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Laporan Lembur',
                'description': 'Daftar pengajuan dan status persetujuan laporan lembur petugas asrama.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'need_reports',
                'label': 'Laporan Kebutuhan Barang Asrama',
                'menu_name': 'Fasilitas dan Dokumentasi',
                'submenu_name': 'Laporan Kebutuhan',
                'description': 'Daftar usulan pengadaan dan kebutuhan barang asrama berdasarkan tingkat urgensi.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_administrasi',
        'menu_name': 'Administrasi',
        'icon': 'fa-solid fa-user-shield text-purple-400',
        'submenus': [
            {
                'id': 'account_management',
                'label': 'Ringkasan Manajemen Akun Pengguna',
                'menu_name': 'Administrasi',
                'submenu_name': 'Manajemen Akun',
                'description': 'Statistik total akun aktif, menunggu persetujuan, nonaktif, dan distribusi akun per peran.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'role_management',
                'label': 'Daftar Role & Peran Sistem',
                'menu_name': 'Administrasi',
                'submenu_name': 'Manajemen Role',
                'description': 'Daftar seluruh peran bawaan dan peran tambahan pada SADEWA beserta jumlah pengguna tiap peran.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'live_users',
                'label': 'Pemantauan Akun Sedang Live',
                'menu_name': 'Administrasi',
                'submenu_name': 'Akun Sedang Live',
                'description': 'Daftar pengguna yang sedang aktif mengakses SADEWA secara real-time beserta perangkat & menu terakhir.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'access_settings',
                'label': 'Ringkasan Pengaturan Hak Akses',
                'menu_name': 'Administrasi',
                'submenu_name': 'Pengaturan Hak Akses',
                'description': 'Ringkasan konfigurasi hak akses menu, aksi CRUD, dan wewenang layar display per role.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'backup_gdrive',
                'label': 'Status Backup & Recall Google Drive',
                'menu_name': 'Administrasi',
                'submenu_name': 'Backup & Recall Drive',
                'description': 'Ringkasan status sinkronisasi backup database & arsip media Google Drive serta kesehatan penyimpanan.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'notification_settings',
                'label': 'Status Pengaturan WA & Lonceng',
                'menu_name': 'Administrasi',
                'submenu_name': 'Pengaturan WA & Lonceng',
                'description': 'Ringkasan status aktif/nonaktif saluran notifikasi lonceng dan WhatsApp gateway per kategori.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
        ]
    },
]


def get_all_submenus_flat():
    flat_list = []
    for g in SADEWA_MENU_GROUPS:
        for s in g['submenus']:
            flat_list.append(s)
    return flat_list


AVAILABLE_SLIDE_TEMPLATES = get_all_submenus_flat()


def default_display_slides():
    slides = []
    for idx, tpl in enumerate(AVAILABLE_SLIDE_TEMPLATES, 1):
        slides.append({
            'id': tpl['id'],
            'label': tpl['label'],
            'menu_name': tpl['menu_name'],
            'submenu_name': tpl['submenu_name'],
            'enabled': tpl.get('default_enabled', False),
            'duration': tpl.get('default_duration', 12),
            'transition': tpl.get('default_transition', 'horizontal'),
            'auto_scroll': True,
            'order': idx,
        })
    return slides


def default_dashboard_columns():
    return {
        'gedung': True,
        'jenis': True,
        'kamar': True,
        'terisi': True,
        'tersedia': True,
        'hold': True,
        'bed': True,
        'okupansi': True,
        'visibilitas': True,
    }


class DisplayConfig(models.Model):
    """
    Konfigurasi tayangan layar Display (PRD Bab 6, 17.6, B16, 21.1).
    Mendukung pengaturan mode kontrol (Admin vs Role), menu/submenu yang tampil,
    durasi, auto scroll, serta arah transisi per slide (ke atas / ke samping).
    """
    CONTROL_ADMIN = 'admin'
    CONTROL_ROLE = 'role'
    CONTROL_CHOICES = [
        (CONTROL_ADMIN, 'Terpusat (Admin)'),
        (CONTROL_ROLE, 'Masing-Masing Role'),
    ]

    TRANSITION_HORIZONTAL = 'horizontal'
    TRANSITION_VERTICAL = 'vertical'
    TRANSITION_FADE = 'fade'
    TRANSITION_CHOICES = [
        (TRANSITION_HORIZONTAL, 'Ke Samping (Horizontal)'),
        (TRANSITION_VERTICAL, 'Ke Atas (Vertikal)'),
        (TRANSITION_FADE, 'Pudar (Fade In)'),
    ]

    scope = models.CharField(max_length=50, default='global', unique=True, verbose_name="Cakupan (global / role)")
    control_mode = models.CharField(max_length=20, choices=CONTROL_CHOICES, default=CONTROL_ADMIN, verbose_name="Mode Kontrol Display")
    auto_scroll = models.BooleanField(default=True, verbose_name="Auto Scroll")
    default_duration = models.IntegerField(default=15, verbose_name="Durasi Default (detik)")
    default_transition = models.CharField(max_length=20, choices=TRANSITION_CHOICES, default=TRANSITION_HORIZONTAL, verbose_name="Arah Transisi / Scroll Default")
    slides = models.JSONField(default=default_display_slides, verbose_name="Daftar Slide (JSON)")
    version = models.IntegerField(default=1, verbose_name="Versi Konfigurasi")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Konfigurasi Display"
        verbose_name_plural = "Konfigurasi Display"

    def clean(self):
        # Validasi Aturan B16: Durasi 3-300 detik, label maks 100 char, ID unik
        seen_ids = set()
        for slide in self.slides:
            slide_id = slide.get('id')
            label = slide.get('label', '')
            duration = slide.get('duration', self.default_duration)

            if not slide_id or slide_id in seen_ids:
                raise ValidationError(f"ID Slide '{slide_id}' harus unik dan tidak boleh kosong.")
            seen_ids.add(slide_id)

            if len(label) > 100:
                raise ValidationError("Label slide maksimal 100 karakter.")

            if not (3 <= duration <= 300):
                raise ValidationError(f"Durasi slide '{label}' harus antara 3 hingga 300 detik.")

            trans = slide.get('transition')
            if trans not in ['horizontal', 'vertical', 'fade']:
                slide['transition'] = self.default_transition

            if 'auto_scroll' not in slide:
                slide['auto_scroll'] = self.auto_scroll

    def save(self, *args, **kwargs):
        self.clean()
        self.version += 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Display Config ({self.scope}) - v{self.version}"


class DashboardColumnConfig(models.Model):
    """
    Konfigurasi kolom tabel Ringkasan Okupansi Gedung di Dashboard (F-DK-2, B14).
    Aturan B14: Minimal satu kolom harus tetap tampil.
    """
    columns = models.JSONField(default=default_dashboard_columns, verbose_name="Visibilitas Kolom")
    version = models.IntegerField(default=1, verbose_name="Versi")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Konfigurasi Kolom Dashboard"
        verbose_name_plural = "Konfigurasi Kolom Dashboard"

    def clean(self):
        # Aturan B14: Minimal satu kolom harus aktif
        has_active = any(bool(v) for v in self.columns.values())
        if not has_active:
            raise ValidationError("Minimal satu kolom tabel Dashboard harus tetap tampil.")

    def save(self, *args, **kwargs):
        self.clean()
        self.version += 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Dashboard Columns - v{self.version}"


class ChangeStamp(models.Model):
    """
    Stempel versi komponen untuk pembaruan real time Display (F-DP-4, Bab 17.6, 21.1).
    Komponen: sync, config, columns, analytics, menu, today, poll, paid, dok, fas.
    """
    component = models.CharField(max_length=50, unique=True, verbose_name="Nama Komponen")
    version = models.BigIntegerField(default=1, verbose_name="Versi Data")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Change Stamp"
        verbose_name_plural = "Change Stamps"

    @classmethod
    def bump_many(cls, *component_names):
        from django.db import IntegrityError
        from django.db.models import F
        from django.utils import timezone

        unique_names = [name for name in dict.fromkeys(component_names) if name]
        if not unique_names:
            return

        now = timezone.now()
        updated = cls.objects.filter(component__in=unique_names).update(
            version=F('version') + 1,
            updated_at=now,
        )
        if updated < len(unique_names):
            existing = set(
                cls.objects.filter(component__in=unique_names).values_list('component', flat=True)
            )
            for name in unique_names:
                if name not in existing:
                    try:
                        obj, created = cls.objects.get_or_create(
                            component=name,
                            defaults={'version': 2},
                        )
                        if not created:
                            cls.objects.filter(pk=obj.pk).update(
                                version=F('version') + 1,
                                updated_at=now,
                            )
                    except IntegrityError:
                        cls.objects.filter(component=name).update(
                            version=F('version') + 1,
                            updated_at=now,
                        )

    @classmethod
    def bump(cls, component_name):
        cls.bump_many(component_name)
        return cls.objects.filter(component=component_name).values_list('version', flat=True).first() or 1

    def __str__(self):
        return f"{self.component}: v{self.version}"
