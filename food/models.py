from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid


class FoodMenu(models.Model):
    name = models.CharField(max_length=150, verbose_name="Nama Menu")
    description = models.TextField(blank=True, verbose_name="Keterangan")
    photo = models.ImageField(upload_to='food/menus/', null=True, blank=True, verbose_name="Foto Menu")
    is_active = models.BooleanField(default=True, verbose_name="Aktif")

    class Meta:
        verbose_name = "Menu Makanan"
        verbose_name_plural = "Daftar Menu Makanan"

    def __str__(self):
        return self.name


class TodayMenu(models.Model):
    MEAL_CHOICES = [
        ('Pagi', 'Sarapan Pagi'),
        ('Siang', 'Makan Siang'),
        ('Malam', 'Makan Malam'),
    ]

    date = models.DateField(default=timezone.now, verbose_name="Tanggal Sajian")
    meal_time = models.CharField(max_length=20, choices=MEAL_CHOICES, verbose_name="Waktu Makan")
    menus = models.ManyToManyField(FoodMenu, related_name='today_menus', verbose_name="Menu Disajikan")
    set_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    photo_size = models.CharField(max_length=20, default='medium', choices=[('small', 'Kecil'), ('medium', 'Sedang'), ('large', 'Besar')])

    class Meta:
        verbose_name = "Menu Hari Ini"
        verbose_name_plural = "Daftar Menu Hari Ini"
        unique_together = ('date', 'meal_time')
        ordering = ['-date', 'meal_time']

    def __str__(self):
        return f"Menu {self.meal_time} - {self.date.strftime('%d/%m/%Y')}"


class MenuPoll(models.Model):
    date = models.DateField(default=timezone.now, verbose_name="Tanggal Polling")
    menu = models.ForeignKey(FoodMenu, on_delete=models.CASCADE, related_name='poll_votes')
    voter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='poll_votes')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Polling Menu Makanan"
        verbose_name_plural = "Daftar Polling Menu Makanan"
        unique_together = ('date', 'voter')

    def __str__(self):
        return f"{self.voter.username} memilih {self.menu.name} ({self.date})"


class FoodAllergy(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='food_allergies')
    full_name = models.CharField(max_length=150, verbose_name="Nama Lengkap")
    training_name = models.CharField(max_length=150, blank=True, verbose_name="Nama Kegiatan/Diklat")
    start_date = models.DateField(verbose_name="Mulai Tanggal")
    end_date = models.DateField(verbose_name="Sampai Tanggal")
    allergy_note = models.TextField(verbose_name="Pantangan / Alergi Makanan")
    food_recommendation = models.TextField(blank=True, verbose_name="Rekomendasi Menu Pengganti")

    class Meta:
        verbose_name = "Data Alergi Makanan"
        verbose_name_plural = "Data Alergi Makanan"
        ordering = ['-start_date']

    def __str__(self):
        return f"Alergi: {self.full_name} ({self.allergy_note[:30]}...)"


class PaidFoodItem(models.Model):
    CATEGORY_CHOICES = [
        ('Makanan', 'Makanan'),
        ('Minuman', 'Minuman'),
        ('Snack', 'Snack'),
        ('Oleh-Oleh', 'Oleh-Oleh'),
    ]

    name = models.CharField(max_length=150, verbose_name="Nama Produk")
    description = models.TextField(blank=True, verbose_name="Deskripsi")
    price = models.DecimalField(max_digits=14, decimal_places=0, verbose_name="Harga (Rp)")
    photo = models.ImageField(upload_to='food/paid_items/', null=True, blank=True, verbose_name="Foto Produk")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, verbose_name="Kategori")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Penjual")
    is_available = models.BooleanField(default=True, verbose_name="Tersedia")

    class Meta:
        verbose_name = "Produk Makanan Berbayar"
        verbose_name_plural = "Daftar Produk Makanan Berbayar"
        ordering = ['category', 'name']

    def __str__(self):
        return f"[{self.category}] {self.name} - Rp {self.price:,}"


class PaidFoodOrder(models.Model):
    STATUS_MENUNGGU = 'Menunggu'
    STATUS_DIKONFIRMASI = 'Dikonfirmasi'
    STATUS_REKOMENDASI = 'Rekomendasi Menu'
    STATUS_DIPROSES = 'Diproses'
    STATUS_SIAP = 'Siap Diambil/Diantar'
    STATUS_SELESAI = 'Selesai'
    STATUS_BATAL = 'Batal'

    STATUS_CHOICES = [
        (STATUS_MENUNGGU, 'Menunggu Konfirmasi Penjual'),
        (STATUS_DIKONFIRMASI, 'Pesanan Dikonfirmasi (Siap Bayar)'),
        (STATUS_REKOMENDASI, 'Rekomendasi Menu (Makanan Habis)'),
        (STATUS_DIPROSES, 'Sedang Diproses Dapur'),
        (STATUS_SIAP, 'Siap Diambil / Diantar'),
        (STATUS_SELESAI, 'Pesanan Selesai'),
        (STATUS_BATAL, 'Pesanan Dibatalkan'),
    ]

    order_code = models.CharField(max_length=50, unique=True, verbose_name="Kode Pesanan")
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='paid_food_orders')
    buyer_name = models.CharField(max_length=150, verbose_name="Nama Pembeli")
    buyer_phone = models.CharField(max_length=30, blank=True, verbose_name="No HP / WhatsApp")
    room_info = models.CharField(max_length=100, blank=True, verbose_name="Kamar / Lokasi Pengantaran")
    recommendation_note = models.TextField(blank=True, verbose_name="Catatan Rekomendasi Menu")
    total_price = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Total Bayar")
    status = models.CharField(max_length=35, choices=STATUS_CHOICES, default=STATUS_MENUNGGU, verbose_name="Status Pesanan")
    payment_proof = models.ImageField(upload_to='food/payments/', null=True, blank=True, verbose_name="Bukti Transfer / QRIS")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pesanan Makanan Berbayar"
        verbose_name_plural = "Daftar Pesanan Makanan Berbayar"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.order_code:
            self.order_code = f"FD-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.order_code} - {self.buyer_name} ({self.status})"


class PaidFoodOrderLine(models.Model):
    order = models.ForeignKey(PaidFoodOrder, on_delete=models.CASCADE, related_name='items')
    item = models.ForeignKey(PaidFoodItem, on_delete=models.PROTECT)
    unit_price = models.DecimalField(max_digits=14, decimal_places=0)
    quantity = models.IntegerField(default=1)
    subtotal = models.DecimalField(max_digits=14, decimal_places=0)

    class Meta:
        verbose_name = "Item Pesanan Makanan"
        verbose_name_plural = "Item Pesanan Makanan"

    def save(self, *args, **kwargs):
        self.subtotal = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class PaidFoodChat(models.Model):
    order = models.ForeignKey(PaidFoodOrder, on_delete=models.CASCADE, related_name='chats')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    sender_name = models.CharField(max_length=150, blank=True, verbose_name="Nama Pengirim")
    message = models.TextField(verbose_name="Isi Pesan")
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Chat Pesanan Makanan"
        verbose_name_plural = "Chat Pesanan Makanan"
        ordering = ['sent_at']


class PaymentSetting(models.Model):
    qris_image = models.ImageField(upload_to='settings/qris/', null=True, blank=True, verbose_name="Gambar QRIS Pembayaran")
    notification_sound = models.FileField(upload_to='settings/sounds/', null=True, blank=True, verbose_name="Suara Notifikasi Pesanan Masuk")
    is_qris_visible = models.BooleanField(default=True, verbose_name="Tampilkan QRIS ke Pembeli")

    class Meta:
        verbose_name = "Pengaturan Pembayaran & Notifikasi"
        verbose_name_plural = "Pengaturan Pembayaran & Notifikasi"


class FoodQCInspection(models.Model):
    """
    Quality Control (QC) Permakanan Peserta Diklat - BP3 Curug:
    - Dilakukan 3 kali sehari (Pagi, Siang, Sore)
    - Pengecekan 11 poin (Sensory & Organoleptik, Fisik & Higiene, Pengemasan)
    - Default status adalah L (Lolos)
    - Dilengkapi dokumentasi foto 1 & 2 dan tanda tangan digital petugas
    - Berkas PDF otomatis digenerate dan disimpan ke arsip
    """
    MEAL_PAGI = 'Pagi'
    MEAL_SIANG = 'Siang'
    MEAL_SORE = 'Sore'
    MEAL_CHOICES = [
        (MEAL_PAGI, 'Pagi'),
        (MEAL_SIANG, 'Siang'),
        (MEAL_SORE, 'Sore'),
    ]

    STATUS_LOLOS = 'L'
    STATUS_GAGAL = 'G'
    STATUS_CHOICES = [
        (STATUS_LOLOS, 'Lolos (L)'),
        (STATUS_GAGAL, 'Gagal (G)'),
    ]

    date = models.DateField(default=timezone.now, verbose_name="Tanggal Pemeriksaan")
    meal_time = models.CharField(max_length=20, choices=MEAL_CHOICES, default=MEAL_PAGI, verbose_name="Waktu Makan / Sesi")
    inspection_time = models.TimeField(default=timezone.now, verbose_name="Jam Pemeriksaan")

    # Informasi Produk & Petugas
    menu_name = models.TextField(verbose_name="Nama Produk (Menu)")
    sample_count = models.PositiveIntegerField(default=1, verbose_name="Jumlah Sampel")
    inspector = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='food_qc_inspections',
        verbose_name="Petugas QC"
    )
    inspector_name = models.CharField(max_length=150, verbose_name="Nama Petugas QC")

    # =========================================================================
    # I. SENSORY & ORGANOLEPTIK (Default: L)
    # =========================================================================
    item_1_1_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="1.1 Warna")
    item_1_1_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 1.1")

    item_1_2_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="1.2 Tata Saji / Presentasi")
    item_1_2_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 1.2")

    item_1_3_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="1.3 Aroma (Bau)")
    item_1_3_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 1.3")

    item_1_4_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="1.4 Cita Rasa (Rasa)")
    item_1_4_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 1.4")

    item_1_5_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="1.5 Tekstur (Konsistensi)")
    item_1_5_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 1.5")

    # =========================================================================
    # II. FISIK & HIGIENE (Default: L)
    # =========================================================================
    item_2_1_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="2.1 Kebersihan Produk")
    item_2_1_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 2.1")

    item_2_2_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="2.2 Suhu Produk")
    item_2_2_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 2.2")

    item_2_3_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="2.3 Porsi / Berat")
    item_2_3_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 2.3")

    # =========================================================================
    # III. PENGEMASAN (Default: L)
    # =========================================================================
    item_3_1_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="3.1 Wadah (Kemasan Primer)")
    item_3_1_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 3.1")

    item_3_2_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="3.2 Penutupan (Segel / Tutup)")
    item_3_2_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 3.2")

    item_3_3_status = models.CharField(max_length=5, choices=STATUS_CHOICES, default=STATUS_LOLOS, verbose_name="3.3 Pelabelan Informasi")
    item_3_3_notes = models.CharField(max_length=255, blank=True, default='', verbose_name="Catatan 3.3")

    # Foto Dokumentasi
    photo_1 = models.ImageField(upload_to='food/qc_photos/', null=True, blank=True, verbose_name="Foto Dokumentasi 1")
    photo_2 = models.ImageField(upload_to='food/qc_photos/', null=True, blank=True, verbose_name="Foto Dokumentasi 2")

    # Tanda Tangan Petugas QC
    signature_data = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Petugas QC (Base64 PNG)")

    # Berkas PDF Otomatis
    pdf_file = models.FileField(upload_to='food/qc_pdf/', blank=True, null=True, verbose_name="Berkas PDF QC")
    pdf_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Berkas PDF Diperbarui")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "QC Permakanan"
        verbose_name_plural = "Daftar QC Permakanan"
        unique_together = ('date', 'meal_time')
        ordering = ['-date', 'meal_time']

    def __str__(self):
        return f"QC Permakanan {self.meal_time} - {self.date.strftime('%d/%m/%Y')} ({self.inspector_name})"

    qc_items_data = models.JSONField(
        default=dict,
        blank=True,
        help_text="Status dan catatan checklist dinamis terindeks oleh ID FoodQCItem."
    )

    @property
    def is_all_passed(self):
        statuses = [
            item['status']
            for cat in self.get_structured_items()
            for item in cat.get('items', [])
        ]
        return all(s == self.STATUS_LOLOS for s in statuses)

    def get_structured_items(self):
        from .services import build_structured_qc_items
        return build_structured_qc_items(self)


class FoodQCSetting(models.Model):
    """Singleton pengaturan master QC Permakanan (poin bawaan & pengesahan kolom TTD/Nama)."""
    qc_items_initialized = models.BooleanField(default=False)

    # Pengaturan Kolom Kiri (Mengetahui / Kepala Unit Asrama)
    show_kanit_block = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Kolom TTD Kiri (Mengetahui)"
    )
    kanit_prefix = models.CharField(
        max_length=100,
        blank=True,
        default='Mengetahui,',
        verbose_name="Teks Atas Kolom Kiri"
    )
    kanit_title = models.CharField(
        max_length=150,
        blank=True,
        default='Kepala Unit Asrama',
        verbose_name="Jabatan Kolom Kiri"
    )
    kanit_name = models.CharField(
        max_length=150,
        blank=True,
        default='ADE SUGANDI',
        verbose_name="Nama di Bawah TTD Kiri"
    )
    kanit_nip = models.CharField(
        max_length=80,
        blank=True,
        default='',
        verbose_name="NIP Kolom Kiri (Opsional)"
    )
    kanit_signature_image = models.ImageField(
        upload_to='food/qc/signatures/',
        null=True,
        blank=True,
        verbose_name="Berkas Gambar TTD Kiri"
    )
    kanit_signature_data = models.TextField(
        blank=True,
        default='',
        verbose_name="Tanda Tangan Digital Kiri (Base64)"
    )
    use_default_kanit_signature = models.BooleanField(
        default=True,
        verbose_name="Gunakan TTD Bawaan Sistem"
    )

    # Pengaturan Kolom Kanan (Petugas Quality Control)
    show_inspector_block = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Kolom TTD Kanan (Petugas QC)"
    )
    inspector_title = models.CharField(
        max_length=150,
        blank=True,
        default='Petugas Quality Control',
        verbose_name="Jabatan Kolom Kanan"
    )
    inspector_default_name = models.CharField(
        max_length=150,
        blank=True,
        default='',
        verbose_name="Nama Default di Bawah TTD Kanan (Opsional)"
    )

    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Pengaturan QC Permakanan ({self.kanit_title} - {self.kanit_name})"

    def save(self, *args, **kwargs):
        if self.pk:
            try:
                old = FoodQCSetting.objects.filter(pk=self.pk).only('kanit_signature_image').first()
                if old and old.kanit_signature_image and (
                    not self.kanit_signature_image
                    or old.kanit_signature_image.name != getattr(self.kanit_signature_image, 'name', '')
                ):
                    old.kanit_signature_image.delete(save=False)
            except Exception:
                pass
        super().save(*args, **kwargs)

    @property
    def formatted_kanit_nip(self):
        nip = (self.kanit_nip or '').strip()
        if not nip or nip == '-':
            return ''
        if nip.upper().startswith('NIP'):
            return nip
        return f"NIP. {nip}"

    @staticmethod
    def get_default_kanit_signature_path():
        import os
        base_dir = str(settings.BASE_DIR)
        candidates = [
            os.path.join(base_dir, 'static', 'image', 'ttd_kepala_asrama_transparent.png'),
            os.path.join(base_dir, 'staticfiles', 'image', 'ttd_kepala_asrama_transparent.png'),
            os.path.join(base_dir, 'static', 'image', 'ttd_kepala_asrama.png'),
            os.path.join(base_dir, 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
        ]
        static_root = getattr(settings, 'STATIC_ROOT', None)
        if static_root:
            candidates.append(os.path.join(str(static_root), 'image', 'ttd_kepala_asrama_transparent.png'))
            candidates.append(os.path.join(str(static_root), 'image', 'ttd_kepala_asrama.png'))
        for c in candidates:
            if c and os.path.exists(c):
                return c
        return None

    @property
    def kanit_signature_preview_url(self):
        import os
        if self.kanit_signature_image:
            try:
                return self.kanit_signature_image.url
            except Exception:
                pass
        if self.kanit_signature_data and self.kanit_signature_data.startswith('data:image'):
            return self.kanit_signature_data
        if self.use_default_kanit_signature:
            default_path = self.get_default_kanit_signature_path()
            if default_path:
                return f"/static/image/{os.path.basename(default_path)}"
        return ''

    def get_kanit_signature_source(self):
        """Mengembalikan sumber gambar (FieldFile / bytes / path) untuk dirender pada PDF QC."""
        import base64
        if self.kanit_signature_image:
            return self.kanit_signature_image
        if self.kanit_signature_data:
            try:
                raw = self.kanit_signature_data.strip()
                if 'base64,' in raw:
                    raw = raw.split('base64,', 1)[1]
                decoded = base64.b64decode(raw)
                if decoded:
                    return decoded
            except Exception:
                pass
        if self.use_default_kanit_signature:
            return self.get_default_kanit_signature_path()
        return None

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class FoodQCCategory(models.Model):
    """Master Kategori Inspeksi QC Permakanan yang dapat dikelola Admin."""
    name = models.CharField(max_length=150)
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.name


class FoodQCItem(models.Model):
    """Master Poin Inspeksi & Standar Kualitas (Target) QC Permakanan yang dapat dikelola Admin."""
    category = models.ForeignKey(FoodQCCategory, on_delete=models.CASCADE, related_name='items')
    name = models.CharField(max_length=150)
    target = models.TextField(help_text="Standar Kualitas (Target)")
    order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    legacy_field = models.CharField(max_length=32, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.category.name} - {self.name}"
