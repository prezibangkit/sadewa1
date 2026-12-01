from django.db import models
from django.conf import settings
from django.utils import timezone


class WorkTemplate(models.Model):
    role_target = models.CharField(max_length=20, default='Petugas', verbose_name="Target Peran")
    title = models.CharField(max_length=150, verbose_name="Judul Templat Lembar Kerja")
    checklist_items = models.JSONField(default=list, verbose_name="Daftar Checklist (JSON)")
    is_active = models.BooleanField(default=True, verbose_name="Aktif")

    class Meta:
        verbose_name = "Templat Lembar Kerja"
        verbose_name_plural = "Templat Lembar Kerja"

    def __str__(self):
        return f"{self.title} ({self.role_target})"


class WorkEntry(models.Model):
    template = models.ForeignKey(WorkTemplate, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Templat")
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='work_entries', verbose_name="Petugas")
    work_date = models.DateField(default=timezone.now, verbose_name="Tanggal Kerja")
    shift = models.CharField(max_length=20, verbose_name="Shift")
    building = models.ForeignKey('rooms.Building', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Gedung")
    room = models.ForeignKey('rooms.Room', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Kamar")
    status = models.CharField(max_length=30, default='Selesai', verbose_name="Status")
    checklist_results = models.JSONField(default=dict, verbose_name="Hasil Checklist")
    notes = models.TextField(blank=True, verbose_name="Catatan")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Isian Lembar Kerja"
        verbose_name_plural = "Daftar Isian Lembar Kerja"
        ordering = ['-work_date', '-created_at']

    def __str__(self):
        return f"Lembar Kerja {self.officer.username} - {self.work_date} ({self.shift})"


class WorkPdf(models.Model):
    work_date = models.DateField(unique=True, verbose_name="Tanggal Dokumen")
    file = models.FileField(upload_to='workorders/pdf/', verbose_name="File PDF Lembar Kerja")
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Arsip PDF Lembar Kerja"
        verbose_name_plural = "Arsip PDF Lembar Kerja"
        ordering = ['-work_date']


class LaporPAReport(models.Model):
    """
    Laporan Petugas Asrama (LAPOR PA) harian:
    - Ceklist operasional & kebersihan (Kamar, air mineral, handuk, sprei, kunci, laundry, lingkungan)
    - Laporan kerusakan, perbaikan, dan catatan temuan
    - Evaluasi kondisi fasilitas (Area Asrama & Kamar, Ruang Makan, Ruang Kelas)
    - File PDF tersimpan harian per petugas, menimpa file di hari berjalan bila ada perubahan
    - Hanya dapat dilihat oleh masing-masing pemilik akun
    """
    EVAL_BAIK = 'Baik'
    EVAL_PERBAIKAN = 'Perlu Perbaikan'
    EVAL_CHOICES = [
        (EVAL_BAIK, 'Baik'),
        (EVAL_PERBAIKAN, 'Perlu Perbaikan'),
    ]

    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='lapor_pa_reports',
        verbose_name="Petugas Asrama"
    )
    report_date = models.DateField(default=timezone.now, verbose_name="Tanggal Laporan")

    # 1) Melakukan kegiatan kebersihan kamar asrama (otomatis terceklist)
    item1_kebersihan_kamar = models.BooleanField(default=True, verbose_name="1. Kegiatan Kebersihan Kamar Asrama")

    # 2) Menyiapkan air mineral di kamar asrama (Ceklist nama Gedung, nomor kamar)
    item2_air_mineral = models.JSONField(default=list, blank=True, verbose_name="2. Air Mineral Kamar")

    # 3) Mengganti handuk kotor penghuni asrama dengan handuk bersih (Ceklist nama Gedung, nomor kamar)
    item3_handuk_bersih = models.JSONField(default=list, blank=True, verbose_name="3. Ganti Handuk Bersih")

    # 4) Mengganti sprei kotor penghuni asrama dengan sprei bersih (Ceklist nama Gedung, nomor kamar)
    item4_sprei_bersih = models.JSONField(default=list, blank=True, verbose_name="4. Ganti Sprei Bersih")

    # 5) Mengatur dan Menyiapkan kunci-kunci ruangan dan kamar asrama (Ceklist nama Gedung, nomor kamar)
    item5_kunci_kamar = models.JSONField(default=list, blank=True, verbose_name="5. Menyiapkan Kunci Ruangan & Kamar")

    # 6) Mengambil pakaian kotor penghuni asrama untuk diserahkan ke Loundry (Ceklist nama Gedung, nomor kamar)
    item6_laundry_kotor = models.JSONField(default=list, blank=True, verbose_name="6. Ambil Pakaian Kotor ke Laundry")

    # 7) Menyerahkan pakaian bersih dari Loundry kepada penghuni asrama (Ceklist nama Gedung, nomor kamar)
    item7_laundry_bersih = models.JSONField(default=list, blank=True, verbose_name="7. Serahkan Pakaian Bersih dari Laundry")

    # 8) Melakukan Kebersihan di Lingkungan Asrama (isi manual)
    item8_kebersihan_lingkungan = models.TextField(blank=True, verbose_name="8. Kebersihan Lingkungan Asrama")

    # 9) Membuat Laporan Kerusakan (otomatis terisi jika melaporkan kerusakan)
    item9_laporan_kerusakan = models.TextField(blank=True, verbose_name="9. Laporan Kerusakan")

    # 10) Membuat Laporan Perbaikan (otomatis terisi jika melaporkan kerusakan)
    item10_laporan_perbaikan = models.TextField(blank=True, verbose_name="10. Laporan Perbaikan")

    # 11) Catatan Temuan (Otomatis terisi jika ada yang melaporkan Kerusakan)
    item11_catatan_temuan = models.TextField(blank=True, verbose_name="11. Catatan Temuan")

    # Catatan Masa Lampau (Kerusakan yang belum terselesaikan dari masa lampau)
    catatan_masa_lampau = models.TextField(blank=True, verbose_name="Catatan Masa Lampau (Kerusakan Belum Terselesaikan)")

    # 12) Melakukan evaluasi (Area Asrama & Kamar, Ruang Makan, Ruang Kelas)
    # a. Area Ruang Asrama & Kamar
    eval_asrama_kebersihan = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi Asrama - Kebersihan")
    eval_asrama_ketertiban = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi Asrama - Ketertiban")
    eval_asrama_listrik_air = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi Asrama - Listrik & Air")
    eval_asrama_toilet = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi Asrama - Toilet")

    # b. Area Ruang Makan
    eval_makan_kebersihan = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Makan - Kebersihan")
    eval_makan_keamanan = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Makan - Keamanan")
    eval_makan_ketertiban = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Makan - Ketertiban")
    eval_makan_listrik_air = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Makan - Listrik & Air")
    eval_makan_toilet = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Makan - Toilet")

    # c. Area Ruang Kelas
    eval_kelas_kebersihan = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Kelas - Kebersihan")
    eval_kelas_keamanan = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Kelas - Keamanan")
    eval_kelas_ketertiban = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Kelas - Ketertiban")
    eval_kelas_listrik_air = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Kelas - Listrik & Air")
    eval_kelas_toilet = models.CharField(max_length=30, choices=EVAL_CHOICES, default=EVAL_BAIK, verbose_name="Evaluasi R.Kelas - Toilet")

    # Pengesahan & Tanda Tangan
    officer_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Digital Petugas (Base64)")
    show_kanit_signature = models.BooleanField(default=True, verbose_name="Tampilkan Tanda Tangan Kanit Asrama")

    # Data Kegiatan & Operasional Harian Asrama (Dinamis, keyed by LaporPAOperationalItem.id)
    operational_responses = models.JSONField(default=dict, blank=True, verbose_name="Isian Kegiatan Operasional Harian (JSON)")

    # File PDF
    pdf_file = models.FileField(upload_to='lapor_pa/pdf/', blank=True, null=True, verbose_name="File PDF Lapor PA")
    pdf_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Update PDF")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Laporan Petugas Asrama (LAPOR PA)"
        verbose_name_plural = "Daftar LAPOR PA"
        unique_together = ('officer', 'report_date')
        ordering = ['-report_date', '-created_at']

    def __str__(self):
        return f"LAPOR PA - {self.officer.full_name or self.officer.username} ({self.report_date})"


class LaporPAOperationalItem(models.Model):
    """
    Master daftar kegiatan & operasional harian asrama pada bagian I LAPOR PA.
    Admin dapat menambahkan, mengubah, menghapus, dan mengatur urutan kegiatan.
    """
    INPUT_AUTO_CHECK = 'auto_check'
    INPUT_CHECKBOX = 'checkbox'
    INPUT_ROOM_CHECKLIST = 'room_checklist'
    INPUT_MANUAL_TEXT = 'manual_text'

    INPUT_TYPE_CHOICES = [
        (INPUT_AUTO_CHECK, 'Otomatis Terceklist (Rutin)'),
        (INPUT_CHECKBOX, 'Ceklist Sederhana (Ya / Tidak)'),
        (INPUT_ROOM_CHECKLIST, 'Ceklist Gedung & Nomor Kamar'),
        (INPUT_MANUAL_TEXT, 'Isian Teks Manual'),
    ]

    legacy_key = models.CharField(max_length=64, blank=True, default='', db_index=True, verbose_name="Kunci Legacy")
    title = models.CharField(max_length=255, verbose_name="Uraian Kegiatan / Tugas")
    description = models.CharField(max_length=255, blank=True, default='', verbose_name="Keterangan Singkat")
    input_type = models.CharField(
        max_length=30,
        choices=INPUT_TYPE_CHOICES,
        default=INPUT_ROOM_CHECKLIST,
        verbose_name="Jenis Input"
    )
    default_text = models.TextField(blank=True, default='', verbose_name="Teks Bawaan (Untuk Isian Manual)")
    is_required = models.BooleanField(default=False, verbose_name="Wajib Diisi")
    order = models.PositiveIntegerField(default=1, verbose_name="Urutan Tampil")
    is_active = models.BooleanField(default=True, verbose_name="Aktif Ditampilkan")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Item Kegiatan Operasional Lapor PA"
        verbose_name_plural = "Daftar Kegiatan Operasional Lapor PA"
        ordering = ['order', 'id']

    @property
    def dom_prefix(self):
        return f"op_{self.id}"

    @property
    def field_name(self):
        return f"op_item_{self.id}"

    def __str__(self):
        return f"{self.order}. {self.title} ({self.get_input_type_display()})"


class LaporPASetting(models.Model):
    """
    Pengaturan Global Lapor PA (dikontrol oleh Admin):
    - Kontrol visibilitas tanda tangan Kanit Asrama (ADE SUGANDI)
    - Penanda inisialisasi item kegiatan operasional bawaan
    """
    show_kanit_signature = models.BooleanField(default=True, verbose_name="Tampilkan TTD Kanit Asrama Secara Bawaan")
    operational_items_initialized = models.BooleanField(default=False, verbose_name="Item Kegiatan Operasional Sudah Diinisialisasi")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Diperbarui Oleh")

    class Meta:
        verbose_name = "Pengaturan Lapor PA"
        verbose_name_plural = "Pengaturan Lapor PA"

    def __str__(self):
        status = "Aktif (Ditampilkan)" if self.show_kanit_signature else "Nonaktif (Disembunyikan)"
        return f"Pengaturan TTD Kanit: {status}"

    @classmethod
    def get_setting(cls):
        obj, _ = cls.objects.get_or_create(id=1, defaults={'show_kanit_signature': True})
        return obj
