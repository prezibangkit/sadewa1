from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
import uuid
import datetime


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
    to_assignment = models.ForeignKey(
        'TOAssignment', on_delete=models.SET_NULL, null=True, blank=True, related_name='reservations'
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
        if self.guest_name:
            from .export_utils import clean_text_for_export
            self.guest_name = clean_text_for_export(self.guest_name).strip()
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
    STATUS_MENUNGGU = 'Menunggu'
    STATUS_KONFIRMASI = 'Sudah Dikonfirmasi'
    STATUS_SELESAI = 'Selesai'
    STATUS_BATAL = 'Batal'

    STATUS_CHOICES = [
        (STATUS_MENUNGGU, 'Menunggu'),
        (STATUS_KONFIRMASI, 'Sudah Dikonfirmasi'),
        (STATUS_SELESAI, 'Selesai'),
        (STATUS_BATAL, 'Batal'),
    ]

    ROOM_TYPE_CHOICES = [
        ('Executive', 'Executive'),
        ('Standard', 'Standar'),
        ('Semua Type', 'Semua Type'),
    ]

    CAPACITY_CHOICES = [
        ('Sharing Room', 'Sharing Room'),
        ('Single Room', 'Single Room'),
    ]

    GENDER_RULE_CHOICES = [
        ('Sesama Jenis', 'Sesama Jenis'),
        ('Beda Jenis Kelamin', 'Beda Jenis Kelamin'),
    ]

    code = models.CharField(max_length=50, unique=True, null=True, blank=True, verbose_name="Kode Request TO")
    to_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='to_assignments', verbose_name="Training Officer")
    rooms_requested = models.IntegerField(default=1, verbose_name="Jumlah Kuota Kamar")
    room_type_preference = models.CharField(
        max_length=30, choices=ROOM_TYPE_CHOICES, default='Semua Type', verbose_name="Type Kamar"
    )
    rooms = models.ManyToManyField('rooms.Room', related_name='to_assignments', blank=True)
    check_in = models.DateField(verbose_name="Tanggal Check-In")
    check_out = models.DateField(verbose_name="Tanggal Check-Out")
    training_name = models.CharField(max_length=150, verbose_name="Nama Diklat / Rombongan")
    fill_mode = models.CharField(
        max_length=50, choices=CAPACITY_CHOICES, default='Sharing Room', verbose_name="Kapasitas per Kamar"
    )
    gender_split = models.CharField(
        max_length=50, choices=GENDER_RULE_CHOICES, default='Sesama Jenis', blank=True, verbose_name="Penghuni dalam 1 Kamar"
    )
    note = models.TextField(blank=True)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_MENUNGGU)
    share_token = models.CharField(max_length=64, unique=True, blank=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='confirmed_to_assignments'
    )
    confirmed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Request Kuota Kamar TO"
        verbose_name_plural = "Daftar Request Kuota Kamar TO"
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = f"TO-{uuid.uuid4().hex[:8].upper()}"
        if not self.share_token:
            self.share_token = uuid.uuid4().hex
        super().save(*args, **kwargs)

    @property
    def is_expired(self):
        from django.utils import timezone
        today = timezone.localdate()
        return (today > self.check_out) or (self.status in (self.STATUS_BATAL, self.STATUS_SELESAI))

    @property
    def allocated_rooms_count(self):
        return self.rooms.count()

    @property
    def pending_additional_rooms(self):
        if self.status in (self.STATUS_BATAL, self.STATUS_SELESAI):
            return 0
        allocated = self.rooms.count()
        return max(0, (self.rooms_requested or 0) - allocated)

    def __str__(self):
        return f"{self.code} - TO: {self.to_user.username} - {self.training_name}"


class BookingSetting(models.Model):
    """
    Pengaturan Operasional Jam Check-In & Check-Out Asrama SADEWA.
    Mengatur jam dimulainya check-in otomatis dan batas waktu check-out otomatis.
    """
    check_in_time = models.TimeField(default=datetime.time(14, 0), verbose_name="Jam Mulai Check In")
    check_out_time = models.TimeField(default=datetime.time(12, 0), verbose_name="Jam Batas Check Out")
    auto_checkin_enabled = models.BooleanField(default=True, verbose_name="Auto Check-In Aktif")
    auto_checkout_enabled = models.BooleanField(default=True, verbose_name="Auto Check-Out Aktif")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        verbose_name = "Pengaturan Jam Check-In & Check-Out"
        verbose_name_plural = "Pengaturan Jam Check-In & Check-Out"

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(
            id=1,
            defaults={
                'check_in_time': datetime.time(14, 0),
                'check_out_time': datetime.time(12, 0),
                'auto_checkin_enabled': True,
                'auto_checkout_enabled': True,
            }
        )
        return obj

    def __str__(self):
        in_t = self.check_in_time.strftime('%H:%M') if self.check_in_time else '14:00'
        out_t = self.check_out_time.strftime('%H:%M') if self.check_out_time else '12:00'
        return f"Jam Operasional (Check-In: {in_t} WIB, Check-Out: {out_t} WIB)"

class BookingFormPhoto(models.Model):
    """
    Foto Galeri dan Showcase Fasilitas Kamar Asrama BP3 Curug
    yang ditampilkan di samping Kiri dan Kanan Form Pemesanan Publik (/pesan-kamar/).
    Dikelola langsung oleh Admin atau Petugas melalui halaman Kelola Pemesanan.
    """
    POSITION_LEFT = 'left'
    POSITION_RIGHT = 'right'
    POSITION_CHOICES = [
        (POSITION_LEFT, 'Sisi Kiri'),
        (POSITION_RIGHT, 'Sisi Kanan'),
    ]

    title = models.CharField(max_length=200, verbose_name="Judul Foto")
    description = models.TextField(blank=True, default='', verbose_name="Keterangan")
    photo = models.ImageField(upload_to='booking_photos/%Y/%m/', verbose_name="Foto")
    position = models.CharField(
        max_length=20,
        choices=POSITION_CHOICES,
        default=POSITION_LEFT,
        verbose_name="Posisi Tampil"
    )
    badge_text = models.CharField(max_length=100, blank=True, default='', verbose_name="Label Badge")
    link_url = models.CharField(max_length=500, blank=True, default='', verbose_name="Tautan Link")
    order = models.IntegerField(default=0, verbose_name="Urutan")
    is_active = models.BooleanField(default=True, verbose_name="Aktif Ditampilkan")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Dibuat Oleh"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Foto Form Pemesanan"
        verbose_name_plural = "Foto Form Pemesanan"
        ordering = ['position', 'order', 'id']

    def __str__(self):
        pos_label = 'Kiri' if self.position == self.POSITION_LEFT else 'Kanan'
        return f"[{pos_label}] {self.title}"

