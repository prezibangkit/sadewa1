from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone

EXECUTIVE_BUILDINGS = {'Arjuna', 'Kresna', 'Janoko', 'Abimanyu'}
SINGLE_BED_ROOMS = {'Arjuna-102'}


class Building(models.Model):
    TYPE_EXECUTIVE = 'Executive'
    TYPE_STANDARD = 'Standard'
    TYPE_CHOICES = [
        (TYPE_EXECUTIVE, 'Executive'),
        (TYPE_STANDARD, 'Standard'),
    ]

    name = models.CharField(max_length=50, unique=True, verbose_name="Nama Gedung")
    room_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_STANDARD, verbose_name="Tipe Kamar")
    is_asrama = models.BooleanField(default=True, verbose_name="Gedung Asrama (Mapping Room / Okupansi)")
    visible = models.BooleanField(default=True, verbose_name="Tampilkan di Dashboard/Display")
    order = models.IntegerField(default=0, verbose_name="Urutan")

    class Meta:
        verbose_name = "Gedung"
        verbose_name_plural = "Daftar Gedung"
        ordering = ['order', 'name']

    def clean(self):
        # Aturan B1: Kamar tipe Executive hanya boleh di Arjuna, Kresna, Janoko, Abimanyu
        if self.room_type == self.TYPE_EXECUTIVE and self.name not in EXECUTIVE_BUILDINGS:
            raise ValidationError(
                {'room_type': "INVALID_BUILDING: Gedung tipe Executive hanya boleh Arjuna, Kresna, Janoko, atau Abimanyu."}
            )

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.room_type})"


class Room(models.Model):
    STATUS_TERSEDIA = 'tersedia'
    STATUS_TERISI = 'terisi'
    STATUS_RUSAK = 'rusak'
    STATUS_HOLD = 'hold'

    STATUS_CHOICES = [
        (STATUS_TERSEDIA, 'Tersedia'),
        (STATUS_TERISI, 'Terisi'),
        (STATUS_RUSAK, 'Rusak'),
        (STATUS_HOLD, 'Hold / Dibersihkan'),
    ]

    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name='rooms', verbose_name="Gedung")
    number = models.CharField(max_length=20, verbose_name="Nomor Kamar")
    key = models.CharField(max_length=50, unique=True, verbose_name="Kode Kamar (e.g. Arjuna-102)")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_TERSEDIA, verbose_name="Status")
    bed_count = models.IntegerField(default=2, verbose_name="Jumlah Bed")
    single_bed_only = models.BooleanField(default=False, verbose_name="Hanya Single Bed")
    occupant_summary = models.CharField(max_length=255, blank=True, verbose_name="Ringkasan Penghuni")

    class Meta:
        verbose_name = "Kamar"
        verbose_name_plural = "Daftar Kamar"
        ordering = ['building', 'number']

    def clean(self):
        # Aturan B2: Arjuna-102 hanya memiliki Single Bed
        if self.key in SINGLE_BED_ROOMS:
            self.single_bed_only = True
            self.bed_count = 1

    def save(self, *args, **kwargs):
        if not self.key:
            self.key = f"{self.building.name}-{self.number}"
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.key} - {self.get_status_display()}"

    @property
    def floor(self):
        """
        Mengembalikan keterangan nomor lantai kamar/ruangan (contoh: '1', '2', '3').
        Mendeteksi penanda eksplisit seperti 'Lt 2', 'Lantai 2', 'L2' pada nomor atau kode,
        atau mendeteksi nomor kamar (misal 101-122 -> '1', 201-224 -> '2').
        """
        import re
        text = f"{self.number} {self.key}"
        # Cek penanda eksplisit seperti 'Lantai 2', 'Lt 2', 'Lt.2'
        m_explicit = re.search(r'(?:lantai|lt\.?)\s*(\d+)', text, re.IGNORECASE)
        if m_explicit:
            return m_explicit.group(1)
        # Cek penanda seperti 'L1', 'L2'
        m_l = re.search(r'\bL(\d+)\b', text, re.IGNORECASE)
        if m_l:
            return m_l.group(1)

        # Cek angka numerik pada nomor kamar
        m_num = re.search(r'\d+', str(self.number))
        if m_num:
            digits = m_num.group()
            # Standar hotel/asrama: 3+ digit (101->'1', 204->'2', 1102->'11')
            if len(digits) >= 3:
                f = digits[:-2].lstrip('0')
                return f if f else '1'
            elif len(digits) == 2:
                if digits.startswith('0'):
                    return '1'
                return digits[0]
            elif len(digits) == 1:
                return '1'

        return '1'



class Bed(models.Model):
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='beds', verbose_name="Kamar")
    code = models.CharField(max_length=10, verbose_name="Kode Bed (A/B)")
    is_occupied = models.BooleanField(default=False, verbose_name="Terisi")
    current_occupant = models.CharField(max_length=150, blank=True, verbose_name="Nama Penghuni")

    class Meta:
        verbose_name = "Bed"
        verbose_name_plural = "Daftar Bed"
        unique_together = ('room', 'code')
        ordering = ['room', 'code']

    def clean(self):
        # Aturan B2: Bed B ditolak di kamar Single Bed Only (seperti Arjuna-102)
        if self.room.single_bed_only and self.code.upper() == 'B':
            raise ValidationError("Kamar ini hanya mendukung Single Bed (Bed A). Bed B tidak diizinkan.")

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.room.key} Bed {self.code}"


class RoomHold(models.Model):
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='holds', verbose_name="Kamar")
    status = models.CharField(max_length=50, default='Hold', verbose_name="Status")
    start = models.DateTimeField(default=timezone.now, verbose_name="Waktu Mulai")
    end = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Selesai")
    duration_mode = models.CharField(max_length=20, default='range', choices=[('range', 'Rentang Tanggal'), ('duration', 'Durasi Jam')])
    duration_hours = models.IntegerField(default=0, verbose_name="Durasi (Jam)")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    note = models.TextField(blank=True, verbose_name="Catatan")
    is_active = models.BooleanField(default=True, verbose_name="Masih Aktif")

    class Meta:
        verbose_name = "Kamar Hold"
        verbose_name_plural = "Kamar Hold"
        ordering = ['-start']

    def is_currently_active(self):
        if not self.is_active:
            return False
        now = timezone.now()
        if self.end and now > self.end:
            return False
        return True

    def __str__(self):
        return f"Hold: {self.room.key} ({self.start} - {self.end})"


class RoomHistory(models.Model):
    room = models.ForeignKey(Room, on_delete=models.CASCADE, related_name='histories', verbose_name="Kamar")
    bed = models.ForeignKey(Bed, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Bed")
    occupant_name = models.CharField(max_length=150, verbose_name="Nama Penghuni")
    check_in = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Check-In")
    check_out = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Check-Out")
    action = models.CharField(max_length=100, verbose_name="Aksi (Check-In/Check-Out/Hold/dll)")
    by_user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Riwayat Kamar"
        verbose_name_plural = "Riwayat Kamar"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.room.key} - {self.occupant_name} ({self.action})"
