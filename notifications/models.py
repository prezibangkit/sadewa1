from django.db import models
from django.conf import settings


class NotificationLog(models.Model):
    target_wa = models.CharField(max_length=150, verbose_name="Target WhatsApp (Nomor / Grup)")
    message = models.TextField(verbose_name="Isi Pesan")
    status = models.CharField(max_length=50, default='Pending', verbose_name="Status Pengiriman")
    response_payload = models.TextField(blank=True, verbose_name="Respons Provider")
    booking_code = models.CharField(max_length=50, blank=True, verbose_name="Kode Terkait")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Log Notifikasi WhatsApp"
        verbose_name_plural = "Log Notifikasi WhatsApp"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.target_wa} - {self.status} ({self.created_at.strftime('%d/%m/%Y %H:%M')})"


class InAppNotification(models.Model):
    """
    Model notifikasi lonceng (In-App Bell Notification) untuk sistem SADEWA.
    Mencakup 3 kategori utama:
    - booking: Pemesanan Kamar Masuk
    - food: Pesanan Makanan Masuk
    - damage: Laporan Kerusakan Masuk
    """
    CATEGORY_BOOKING = 'booking'
    CATEGORY_FOOD = 'food'
    CATEGORY_DAMAGE = 'damage'
    CATEGORY_GENERAL = 'general'

    CATEGORY_CHOICES = [
        (CATEGORY_BOOKING, 'Pemesanan Kamar'),
        (CATEGORY_FOOD, 'Pesanan Makanan'),
        (CATEGORY_DAMAGE, 'Laporan Kerusakan'),
        (CATEGORY_GENERAL, 'Umum'),
    ]

    title = models.CharField(max_length=200, verbose_name="Judul Notifikasi")
    message = models.TextField(verbose_name="Isi Notifikasi")
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default=CATEGORY_GENERAL, verbose_name="Kategori")
    link_url = models.CharField(max_length=255, blank=True, verbose_name="Tautan Halaman")

    # Penerima khusus (opsional, jika kosong berarti broadcast sesuai target_role atau seluruh staf)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='inapp_notifications',
        verbose_name="Penerima Khusus (Opsional)"
    )
    target_role = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Target Role",
        help_text="Role yang dapat melihat notifikasi ini, misal: 'Admin,Petugas,Kitchen,Teknisi'"
    )

    is_read = models.BooleanField(default=False, verbose_name="Sudah Dibaca")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Waktu Masuk")

    class Meta:
        verbose_name = "Notifikasi Lonceng"
        verbose_name_plural = "Notifikasi Lonceng"
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.get_category_display()}] {self.title} ({'Dibaca' if self.is_read else 'Baru'})"

    def get_target_url(self):
        """
        Mengembalikan URL target halaman terkait yang valid dan aman.
        Mencegah error 404 pada tautan lama atau rute yang tidak valid.
        """
        from django.urls import reverse
        raw = (self.link_url or '').strip()

        # Pemetaan URL legacy/salah ke rute yang valid
        legacy_map = {
            '/bookings/to-shared/': reverse('booking_list'),
            '/food/paid-orders/': reverse('paid_food_orders'),
            '/maintenance/repairs/': reverse('repair_status'),
        }
        if raw in legacy_map:
            return legacy_map[raw]

        if raw and raw not in ['#', '/']:
            return raw

        # Fallback berdasarkan kategori notifikasi
        if self.category == self.CATEGORY_BOOKING:
            return reverse('booking_list')
        elif self.category == self.CATEGORY_FOOD:
            return reverse('paid_food_orders')
        elif self.category == self.CATEGORY_DAMAGE:
            return reverse('repair_status')

        return reverse('notification_history')


class NotificationSetting(models.Model):
    """
    Pengaturan target nomor WhatsApp dan suara notifikasi lonceng SADEWA.
    """
    # Token API Fonnte (Opsional, jika kosong fallback ke settings.FONNTE_TOKEN / .env)
    fonnte_token = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Token API Fonnte",
        help_text="Token API dari Fonnte. Jika dikosongkan, sistem menggunakan token dari file .env."
    )

    # Target nomor WhatsApp tujuan notifikasi staf
    wa_target_booking = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Target Nomor WA Pemesanan Kamar (Admin/Petugas)",
        help_text="Nomor WhatsApp admin/petugas penerima notifikasi pemesanan kamar baru (pisahkan koma jika lebih dari 1)."
    )
    wa_target_food = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Target Nomor WA Pesanan Makanan (Petugas Dapur/Kantin)",
        help_text="Nomor WhatsApp petugas dapur/kantin penerima notifikasi pesanan makanan baru."
    )
    wa_target_damage = models.CharField(
        max_length=150,
        blank=True,
        verbose_name="Target Nomor WA Laporan Kerusakan (Teknisi/Pemeliharaan)",
        help_text="Nomor WhatsApp petugas teknisi penerima notifikasi laporan kerusakan fasilitas baru."
    )

    # Target WhatsApp Grup (Group ID Fonnte: e.g. 1203630xxxxxxxx@g.us)
    wa_group_booking = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Target WA Grup Pemesanan Kamar (Group ID)",
        help_text="ID Grup WhatsApp tujuan notifikasi pemesanan kamar baru (contoh: 1203630xxxxxxxx@g.us)."
    )
    wa_group_food = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Target WA Grup Pesanan Makanan (Group ID)",
        help_text="ID Grup WhatsApp tujuan notifikasi pesanan makanan baru (contoh: 1203630xxxxxxxx@g.us)."
    )
    wa_group_damage = models.CharField(
        max_length=200,
        blank=True,
        verbose_name="Target WA Grup Laporan Kerusakan (Group ID)",
        help_text="ID Grup WhatsApp tujuan notifikasi laporan kerusakan fasilitas baru (contoh: 1203630xxxxxxxx@g.us)."
    )

    # Saklar Aktif / Nonaktif Pengiriman WA Personal Staf
    send_wa_booking = models.BooleanField(default=True, verbose_name="Kirim Notifikasi WA Pemesanan Kamar ke Staf")
    send_wa_food = models.BooleanField(default=True, verbose_name="Kirim Notifikasi WA Pesanan Makanan ke Staf")
    send_wa_damage = models.BooleanField(default=True, verbose_name="Kirim Notifikasi WA Laporan Kerusakan ke Staf")

    # Saklar Aktif / Nonaktif Pengiriman WA Grup
    send_wa_group_booking = models.BooleanField(default=True, verbose_name="Kirim Notifikasi ke WA Grup Pemesanan Kamar")
    send_wa_group_food = models.BooleanField(default=True, verbose_name="Kirim Notifikasi ke WA Grup Pesanan Makanan")
    send_wa_group_damage = models.BooleanField(default=True, verbose_name="Kirim Notifikasi ke WA Grup Laporan Kerusakan")

    # Pengaturan Suara Lonceng
    sound_enabled = models.BooleanField(default=True, verbose_name="Bunyikan Lonceng saat Ada Notifikasi Baru")

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan Notifikasi"
        verbose_name_plural = "Pengaturan Notifikasi"

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    def __str__(self):
        return "Pengaturan Notifikasi Lonceng & WhatsApp SADEWA"
