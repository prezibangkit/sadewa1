from django.db import models
from django.conf import settings
from django.utils import timezone


class CareTemplate(models.Model):
    category = models.CharField(max_length=100, verbose_name="Kategori (AC, Sanitasi, Kelistrikan, dll)")
    title = models.CharField(max_length=150, verbose_name="Judul Item Perawatan")
    description = models.TextField(blank=True, verbose_name="Uraian Standar")

    class Meta:
        verbose_name = "Templat Perawatan"
        verbose_name_plural = "Templat Perawatan"

    def __str__(self):
        return f"[{self.category}] {self.title}"


class CareState(models.Model):
    template = models.ForeignKey(CareTemplate, on_delete=models.CASCADE, related_name='states')
    building = models.ForeignKey('rooms.Building', on_delete=models.CASCADE, related_name='care_states')
    room = models.ForeignKey('rooms.Room', on_delete=models.SET_NULL, null=True, blank=True, related_name='care_states')
    action_default = models.CharField(max_length=150, blank=True, verbose_name="Tindakan Bawaan")

    class Meta:
        verbose_name = "Titik Perawatan Fasilitas"
        verbose_name_plural = "Titik Perawatan Fasilitas"

    def __str__(self):
        lokasi = self.room.key if self.room else self.building.name
        return f"{self.template.title} @ {lokasi}"


class CareReport(models.Model):
    care_state = models.ForeignKey(CareState, on_delete=models.CASCADE, related_name='reports')
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    check_date = models.DateField(default=timezone.now, verbose_name="Tanggal Pemeriksaan")
    status = models.CharField(
        max_length=30,
        choices=[('Baik', 'Kondisi Baik'), ('Perlu Perbaikan', 'Perlu Perbaikan'), ('Rusak', 'Rusak')],
        default='Baik'
    )
    notes = models.TextField(blank=True, verbose_name="Catatan")
    photo = models.ImageField(upload_to='facilitycare/photos/', null=True, blank=True, verbose_name="Foto Dokumentasi")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Laporan Perawatan Fasilitas"
        verbose_name_plural = "Laporan Perawatan Fasilitas"
        ordering = ['-check_date', '-created_at']

    def __str__(self):
        return f"{self.care_state} - {self.status} ({self.check_date})"


class CarePdf(models.Model):
    month = models.IntegerField(verbose_name="Bulan")
    year = models.IntegerField(verbose_name="Tahun")
    file = models.FileField(upload_to='facilitycare/pdf/', verbose_name="File PDF Perawatan")
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Arsip PDF Perawatan"
        verbose_name_plural = "Arsip PDF Perawatan"
        unique_together = ('month', 'year')


class FacilityMaintenanceReport(models.Model):
    """
    Laporan Pemeriksaan & Perawatan Fasilitas Asrama:
    - Sub Menu: AC, Pompa Air (lokasi manual), Listrik (pilih gedung & kamar, bagian lain manual)
    - Pilihan kegiatan:
      1. Perawatan Rutin (dengan checklist tindakan & langsung menjadwalkan tanggal perawatan berikutnya)
      2. Perbaikan / Penggantian Sparepart / Pengisian Freon
      3. Melepas Unit Lama
      4. Pemasangan Unit Baru
    - Kolom 'Bagian Lain' untuk fasilitas tambahan
    - Tanda tangan teknisi dan pengesahan Kepala Unit Asrama
    - File PDF resmi output format Lapor PA
    """
    CATEGORY_AC = 'AC'
    CATEGORY_POMPA = 'Pompa Air'
    CATEGORY_LISTRIK = 'Listrik'
    CATEGORY_CHOICES = [
        (CATEGORY_AC, 'AC (Air Conditioner)'),
        (CATEGORY_POMPA, 'Pompa Air'),
        (CATEGORY_LISTRIK, 'Listrik'),
    ]

    STATUS_BAIK = 'Baik'
    STATUS_PERBAIKAN = 'Perlu Perbaikan'
    STATUS_RUSAK = 'Rusak'
    STATUS_CHOICES = [
        (STATUS_BAIK, 'Normal / Berfungsi Baik'),
        (STATUS_PERBAIKAN, 'Perlu Pemantauan / Perbaikan Lanjutan'),
        (STATUS_RUSAK, 'Rusak / Menunggu Unit Baru'),
    ]

    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='facility_maintenance_reports',
        verbose_name="Teknisi / Petugas"
    )
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, verbose_name="Sub Menu / Kategori")
    check_date = models.DateField(default=timezone.now, verbose_name="Tanggal Pemeriksaan")

    # Lokasi Pemeriksaan
    building = models.ForeignKey(
        'rooms.Building',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='facility_maintenance_reports',
        verbose_name="Gedung Asrama"
    )
    rooms = models.JSONField(default=list, blank=True, verbose_name="Daftar Nomor Kamar Terceklist")
    location_manual = models.CharField(max_length=255, blank=True, verbose_name="Lokasi Manual (Pompa Air / Area Khusus)")
    bagian_lain = models.CharField(max_length=255, blank=True, verbose_name="Bagian Lain (Fasilitas Lain)")

    # 1. Perawatan Rutin
    is_routine_maintenance = models.BooleanField(default=False, verbose_name="1. Perawatan Rutin")
    routine_checklist = models.JSONField(default=list, blank=True, verbose_name="Rincian Sub-Checklist Perawatan Rutin")
    next_maintenance_date = models.DateField(null=True, blank=True, verbose_name="Tanggal Perawatan Berikutnya")

    # 2. Perbaikan / Penggantian Sparepart / Pengisian Freon
    is_repair_replace = models.BooleanField(default=False, verbose_name="2. Perbaikan / Sparepart / Freon")
    repair_detail = models.TextField(blank=True, verbose_name="Rincian Perbaikan / Penggantian Sparepart / Freon")

    # 3. Melepas Unit Lama
    is_uninstall = models.BooleanField(default=False, verbose_name="3. Melepas Unit Lama")
    uninstall_detail = models.TextField(blank=True, verbose_name="Rincian Melepas Unit Lama")

    # 4. Pemasangan Unit Baru
    is_install = models.BooleanField(default=False, verbose_name="4. Pemasangan Unit Baru")
    install_detail = models.TextField(blank=True, verbose_name="Rincian Pemasangan Unit Baru")

    # Kondisi Hasil Akhir & Catatan
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_BAIK, verbose_name="Kondisi Hasil Pemeriksaan")
    notes = models.TextField(blank=True, verbose_name="Catatan Temuan / Rekomendasi")
    photo = models.ImageField(upload_to='facilitycare/photos/', null=True, blank=True, verbose_name="Foto Dokumentasi Bukti")

    # Pengesahan / Tanda Tangan
    officer_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Digital Teknisi (Base64)")
    show_kanit_signature = models.BooleanField(default=True, verbose_name="Tampilkan TTD Kanit Asrama")

    # Berkas PDF
    pdf_file = models.FileField(upload_to='facilitycare/pdf/', blank=True, null=True, verbose_name="File PDF Laporan")
    pdf_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Update PDF")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Laporan Pemeriksaan & Perawatan Fasilitas"
        verbose_name_plural = "Daftar Laporan Pemeriksaan & Perawatan Fasilitas"
        unique_together = ('officer', 'category', 'check_date')
        ordering = ['-check_date', '-created_at']

    def __str__(self):
        return f"[{self.category}] {self.location_summary} - {self.check_date}"

    @property
    def location_summary(self):
        parts = []
        if self.building:
            parts.append(f"Gedung {self.building.name}")
            if self.rooms:
                parts.append(f"{len(self.rooms)} Kamar ({', '.join(self.rooms[:3])}{'...' if len(self.rooms) > 3 else ''})")
        elif self.location_manual:
            parts.append(self.location_manual)

        if self.bagian_lain:
            parts.append(f"Bagian Lain: {self.bagian_lain}")

        return " - ".join(parts) if parts else "Area Asrama"

    @property
    def active_activities_count(self):
        count = 0
        if self.is_routine_maintenance:
            count += 1
        if self.is_repair_replace:
            count += 1
        if self.is_uninstall:
            count += 1
        if self.is_install:
            count += 1
        return count

