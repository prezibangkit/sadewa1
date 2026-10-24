from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
import uuid


class BookingRequest(models.Model):
    STATUS_MENUNGGU = 'Menunggu'
    STATUS_KONFIRMASI = 'Sudah Dikonfirmasi'
    STATUS_CHECKOUT_CEPAT = 'Check Out Dipercepat'
    STATUS_BATAL = 'Batal'

    STATUS_CHOICES = [
        (STATUS_MENUNGGU, 'Menunggu'),
        (STATUS_KONFIRMASI, 'Sudah Dikonfirmasi'),
        (STATUS_CHECKOUT_CEPAT, 'Check Out Dipercepat'),
        (STATUS_BATAL, 'Batal'),
    ]

    code = models.CharField(max_length=50, unique=True, verbose_name="Kode Pemesanan")
    requester_name = models.CharField(max_length=150, verbose_name="Nama Pemohon")
    requester_wa = models.CharField(max_length=30, verbose_name="Nomor WhatsApp Pemohon")
    requester_nik = models.CharField(max_length=30, blank=True, verbose_name="NIK")
    institution_address = models.TextField(blank=True, verbose_name="Instansi / Alamat")
    rooms_requested = models.IntegerField(default=1, verbose_name="Jumlah Kamar Dipesan")
    room_type_preference = models.CharField(
        max_length=20,
        choices=[('Executive', 'Executive'), ('Standard', 'Standard')],
        default='Standard',
        verbose_name="Pilihan Tipe Kamar"
    )
    check_in = models.DateField(verbose_name="Tanggal Check-In")
    check_out = models.DateField(verbose_name="Tanggal Check-Out")
    note = models.TextField(blank=True, verbose_name="Catatan")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_MENUNGGU, verbose_name="Status")
    source = models.CharField(max_length=30, default='Publik', verbose_name="Sumber Pemesanan")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    operator_wa = models.CharField(max_length=30, blank=True, verbose_name="WA Operator Notifikasi")
    wa_notification_status = models.CharField(max_length=50, default='Pending', verbose_name="Status Notifikasi WA")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pemesanan Kamar (Request)"
        verbose_name_plural = "Daftar Pemesanan Kamar (Request)"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = f"BK-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} - {self.requester_name} ({self.status})"


class Reservation(models.Model):
    STATUS_CHOICES = BookingRequest.STATUS_CHOICES + [('Selesai', 'Selesai')]

    code = models.CharField(max_length=50, unique=True, verbose_name="ID Reservasi")
    booking_request = models.ForeignKey(
        BookingRequest, on_delete=models.SET_NULL, null=True, blank=True, related_name='reservations'
    )
    guest_name = models.CharField(max_length=150, verbose_name="Nama Tamu")
    guest_wa = models.CharField(max_length=30, blank=True, verbose_name="WhatsApp Tamu")
    room = models.ForeignKey('rooms.Room', on_delete=models.PROTECT, related_name='reservations')
    room_type = models.CharField(max_length=20, default='Standard')
    bed = models.ForeignKey('rooms.Bed', on_delete=models.PROTECT, related_name='reservations')
    check_in = models.DateField(verbose_name="Tanggal Check-In")
    check_out = models.DateField(verbose_name="Tanggal Check-Out")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=BookingRequest.STATUS_KONFIRMASI)
    source = models.CharField(max_length=30, default='Internal')
    gender = models.CharField(max_length=15, blank=True, choices=[('Laki-laki', 'Laki-laki'), ('Perempuan', 'Perempuan')])
    institution = models.CharField(max_length=150, blank=True)
    training_name = models.CharField(max_length=150, blank=True, verbose_name="Nama Diklat / Kegiatan")
    extra_bed = models.BooleanField(default=False, verbose_name="Gunakan Extra Bed")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Reservasi Kamar"
        verbose_name_plural = "Daftar Reservasi Kamar"
        ordering = ['-check_in']

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = f"RSV-{uuid.uuid4().hex[:8].upper()}"
        if self.room and hasattr(self.room, 'building'):
            self.room_type = self.room.building.room_type
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} - {self.guest_name} ({self.room.key} Bed {self.bed.code})"


class BedNight(models.Model):
    """
    Pencegahan bentrok pemesanan di level database (Bab 17.2, 17.7, B2).
    Unik per bed per malam (date).
    """
    bed = models.ForeignKey('rooms.Bed', on_delete=models.CASCADE, related_name='bed_nights')
    date = models.DateField()
    reservation = models.ForeignKey(Reservation, on_delete=models.CASCADE, related_name='bed_nights')

    class Meta:
        verbose_name = "Bed Night"
        verbose_name_plural = "Bed Nights"
        unique_together = ('bed', 'date')
        indexes = [
            models.Index(fields=['bed', 'date']),
        ]

    def __str__(self):
        return f"{self.bed} on {self.date} ({self.reservation.code})"


class ActualCheckout(models.Model):
    """
    Checkout aktual adalah sumber utama status keluar (Aturan B6).
    """
    reservation = models.ForeignKey(Reservation, on_delete=models.SET_NULL, null=True, blank=True)
    room = models.ForeignKey('rooms.Room', on_delete=models.PROTECT)
    bed = models.ForeignKey('rooms.Bed', on_delete=models.PROTECT)
    guest_name = models.CharField(max_length=150)
    check_in = models.DateField()
    scheduled_checkout = models.DateField()
    actual_checkout_at = models.DateTimeField(auto_now_add=True)
    source = models.CharField(max_length=50, default='Checkout')
    checked_out_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    note = models.TextField(blank=True)

    class Meta:
        verbose_name = "Checkout Aktual"
        verbose_name_plural = "Daftar Checkout Aktual"
        ordering = ['-actual_checkout_at']

    def __str__(self):
        return f"Checkout: {self.guest_name} from {self.room.key} at {self.actual_checkout_at}"


class InternalOrder(models.Model):
    code = models.CharField(max_length=50, unique=True)
    guest_name = models.CharField(max_length=150)
    wa = models.CharField(max_length=30, blank=True)
    room = models.ForeignKey('rooms.Room', on_delete=models.SET_NULL, null=True, blank=True)
    bed = models.ForeignKey('rooms.Bed', on_delete=models.SET_NULL, null=True, blank=True)
    check_in = models.DateField()
    check_out = models.DateField()
    note = models.TextField(blank=True)
    status = models.CharField(max_length=30, default='Menunggu')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    reservation = models.ForeignKey(Reservation, on_delete=models.SET_NULL, null=True, blank=True)
    system_message = models.TextField(blank=True)
    source = models.CharField(max_length=50, default='Pesanan_Intern')
    institution = models.CharField(max_length=150, blank=True)
    gender = models.CharField(max_length=15, blank=True)
    training_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Pesanan Internal"
        verbose_name_plural = "Daftar Pesanan Internal"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = f"INT-{uuid.uuid4().hex[:8].upper()}"
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} - {self.guest_name}"


class TOAssignment(models.Model):
    to_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='to_assignments')
    rooms = models.ManyToManyField('rooms.Room', related_name='to_assignments')
    check_in = models.DateField()
    check_out = models.DateField()
    training_name = models.CharField(max_length=150, verbose_name="Nama Diklat / Rombongan")
    fill_mode = models.CharField(max_length=50, default='Auto')
    gender_split = models.CharField(max_length=50, blank=True)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=30, default='Aktif')
    share_token = models.CharField(max_length=64, unique=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Penugasan TO"
        verbose_name_plural = "Penugasan TO"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.share_token:
            self.share_token = uuid.uuid4().hex
        super().save(*args, **kwargs)

    def __str__(self):
        return f"TO: {self.to_user.username} - {self.training_name}"
