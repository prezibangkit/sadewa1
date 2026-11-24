from django.db import models
from django.core.exceptions import ValidationError


# =============================================================================
# KATALOG MENU & SUBMENU SADEWA UNTUK SLIDE DISPLAY MONITOR
# =============================================================================
SADEWA_MENU_GROUPS = [
    {
        'menu_key': 'menubar_kamar',
        'menu_name': 'Kamar & Hunian',
        'icon': 'fa-solid fa-bed text-blue-400',
        'submenus': [
            {
                'id': 'dashboard',
                'label': 'Status Okupansi Kamar Asrama',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Dashboard Okupansi',
                'description': 'Menampilkan persentase okupansi keseluruhan, jumlah kamar tersedia, terisi, hold, rusak, dan tabel rincian gedung.',
                'default_duration': 15,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'analytics',
                'label': 'Diagram Capaian & Kinerja Operasional',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Diagram Keseluruhan',
                'description': 'Grafik proporsi status kamar (doughnut) dan okupansi per gedung vs target okupansi 80% (bar/line chart).',
                'default_duration': 15,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'mapping_room',
                'label': 'Denah & Mapping Kamar Asrama',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Mapping Room',
                'description': 'Visualisasi denah penataan kamar dan ranjang tidur penghuni asrama.',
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
        'menu_key': 'menubar_konsumsi',
        'menu_name': 'Konsumsi & Dapur',
        'icon': 'fa-solid fa-utensils text-amber-400',
        'submenus': [
            {
                'id': 'today_menu',
                'label': 'Sajian Menu Makanan Hari Ini',
                'menu_name': 'Konsumsi & Dapur',
                'submenu_name': 'Menu Makanan',
                'description': 'Informasi hidangan sarapan pagi, makan siang, dan makan malam yang disajikan dapur asrama BP3 Curug hari ini.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': True,
            },
            {
                'id': 'paid_food',
                'label': 'Kantin & Makanan Berbayar Asrama',
                'menu_name': 'Konsumsi & Dapur',
                'submenu_name': 'Makanan Berbayar',
                'description': 'Katalog produk makanan/minuman berbayar beserta foto, harga tertera, dan panduan scan QRIS resmi.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'food_poll',
                'label': 'Hasil Polling Makanan Harian',
                'menu_name': 'Konsumsi & Dapur',
                'submenu_name': 'Polling Makanan',
                'description': 'Perolehan suara dan preferensi menu makanan harian peserta diklat / penghuni asrama.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'food_qc',
                'label': 'Quality Control (QC) Permakanan',
                'menu_name': 'Konsumsi & Dapur',
                'submenu_name': 'QC Permakanan',
                'description': 'Lembar inspeksi mutu dan higienitas sajian makanan per sesi makan oleh petugas QC.',
                'default_duration': 12,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'allergies',
                'label': 'Informasi Alergi Makanan Tamu',
                'menu_name': 'Konsumsi & Dapur',
                'submenu_name': 'Data Alergi',
                'description': 'Catatan pantangan dan alergi makanan peserta diklat untuk perhatian petugas dapur.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'paid_food_orders',
                'label': 'Daftar Transaksi Pesanan Masuk',
                'menu_name': 'Konsumsi & Dapur',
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
        'menu_name': 'Informasi & Fasilitas',
        'icon': 'fa-solid fa-circle-info text-teal-400',
        'submenus': [
            {
                'id': 'facilities',
                'label': 'Fasilitas Asrama BP3 Curug',
                'menu_name': 'Informasi & Fasilitas',
                'submenu_name': 'Fasilitas Asrama',
                'description': 'Galeri fasilitas asrama lengkap dengan foto, nama, kapasitas, dan jam operasional.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
            {
                'id': 'documentation',
                'label': 'Galeri Dokumentasi Kegiatan Asrama',
                'menu_name': 'Informasi & Fasilitas',
                'submenu_name': 'Dokumentasi Kegiatan',
                'description': 'Sorotan foto-foto dokumentasi aktivitas diklat dan kegiatan penghuni asrama.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': True,
            },
            {
                'id': 'documents',
                'label': 'Dokumen Asrama & Standar SOP',
                'menu_name': 'Informasi & Fasilitas',
                'submenu_name': 'Dokumen & SOP',
                'description': 'Informasi tata tertib, SOP asrama, dan berkas panduan penghuni.',
                'default_duration': 10,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
            {
                'id': 'inventory_rooms',
                'label': 'Inventaris Kamar & Ruangan',
                'menu_name': 'Informasi & Fasilitas',
                'submenu_name': 'Inventaris Ruangan',
                'description': 'Rekapitulasi inventaris perlengkapan kamar dan aset asrama.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_pemesanan',
        'menu_name': 'Pemesanan & Tamu',
        'icon': 'fa-solid fa-calendar-check text-cyan-400',
        'submenus': [
            {
                'id': 'trainings',
                'label': 'Jadwal Diklat & Kegiatan Aktif',
                'menu_name': 'Pemesanan & Tamu',
                'submenu_name': 'Booking / Diklat',
                'description': 'Daftar nama kegiatan diklat yang sedang berlangsung di BP3 Curug, tanggal pelaksanaan, dan estimasi peserta.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': False,
            },
        ]
    },
    {
        'menu_key': 'menubar_presensi',
        'menu_name': 'Presensi & Petugas',
        'icon': 'fa-solid fa-id-badge text-emerald-400',
        'submenus': [
            {
                'id': 'today_officers',
                'label': 'Petugas Jaga Asrama Hari Ini',
                'menu_name': 'Presensi & Petugas',
                'submenu_name': 'Petugas Hari Ini',
                'description': 'Menampilkan daftar petugas jaga hari ini dari data presensi: Nama Petugas, Shift, No WA/Telpon, dan Foto.',
                'default_duration': 12,
                'default_transition': 'horizontal',
                'default_enabled': True,
            },
        ]
    },
    {
        'menu_key': 'menubar_pemeliharaan',
        'menu_name': 'Pemeliharaan & Kerusakan',
        'icon': 'fa-solid fa-screwdriver-wrench text-rose-400',
        'submenus': [
            {
                'id': 'workorders',
                'label': 'Lembar Kerja & Lapor Kerusakan',
                'menu_name': 'Pemeliharaan & Kerusakan',
                'submenu_name': 'Lapor Kerusakan',
                'description': 'Pemantauan tiket kerusakan fasilitas dan status penanganan oleh teknisi.',
                'default_duration': 10,
                'default_transition': 'vertical',
                'default_enabled': False,
            },
            {
                'id': 'facility_care',
                'label': 'Perawatan Fasilitas Asrama',
                'menu_name': 'Pemeliharaan & Kerusakan',
                'submenu_name': 'Status Perbaikan',
                'description': 'Jadwal pembersihan dan pemeliharaan rutin sarana dan prasarana.',
                'default_duration': 10,
                'default_transition': 'horizontal',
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

    scope = models.CharField(max_length=30, default='global', unique=True, verbose_name="Cakupan (global / role)")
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
