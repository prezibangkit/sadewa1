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
    STATUS_DIPROSES = 'Diproses'
    STATUS_SIAP = 'Siap Diambil/Diantar'
    STATUS_SELESAI = 'Selesai'
    STATUS_BATAL = 'Batal'

    STATUS_CHOICES = [
        (STATUS_MENUNGGU, 'Menunggu Konfirmasi Penjual'),
        (STATUS_DIPROSES, 'Sedang Diproses'),
        (STATUS_SIAP, 'Siap Diambil / Diantar'),
        (STATUS_SELESAI, 'Pesanan Selesai'),
        (STATUS_BATAL, 'Pesanan Dibatalkan'),
    ]

    order_code = models.CharField(max_length=50, unique=True, verbose_name="Kode Pesanan")
    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='paid_food_orders')
    buyer_name = models.CharField(max_length=150, verbose_name="Nama Pembeli")
    room_info = models.CharField(max_length=100, blank=True, verbose_name="Kamar / Lokasi Pengantaran")
    total_price = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Total Bayar")
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default=STATUS_MENUNGGU, verbose_name="Status Pesanan")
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
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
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
