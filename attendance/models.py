from django.db import models
from django.conf import settings
from django.utils import timezone


class AttendanceSession(models.Model):
    """
    Sesi kehadiran petugas jaga (PRD F-PR-1, F-PR-2, Bab 17.4).
    Menggabungkan pasangan baris Berangkat dan Pulang menjadi satu entri sesi kerja.
    """
    SHIFT_PAGI = 'Pagi'
    SHIFT_SIANG = 'Siang'
    SHIFT_MALAM = 'Malam'
    SHIFT_FULL_1 = 'Full time 1'
    SHIFT_FULL_2 = 'Full time 2'
    SHIFT_CHOICES = [
        (SHIFT_PAGI, 'Pagi (07:00 - 15:00)'),
        (SHIFT_SIANG, 'Siang (15:00 - 23:00)'),
        (SHIFT_MALAM, 'Malam (23:00 - 07:00)'),
        (SHIFT_FULL_1, 'Full time 1 (07:00 - 23:00)'),
        (SHIFT_FULL_2, 'Full time 2 (15:00 - 07:00)'),
    ]

    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='attendances', verbose_name="Petugas")
    shift = models.CharField(max_length=20, choices=SHIFT_CHOICES, verbose_name="Shift Jaga")
    work_date = models.DateField(default=timezone.now, verbose_name="Tanggal Tugas")
    departure_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Masuk (Berangkat)")
    return_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Keluar (Pulang)")
    departure_gps = models.CharField(max_length=100, blank=True, verbose_name="Titik GPS Masuk")
    return_gps = models.CharField(max_length=100, blank=True, verbose_name="Titik GPS Keluar")
    departure_location = models.CharField(max_length=255, blank=True, default='', verbose_name="Area Lokasi Masuk")
    return_location = models.CharField(max_length=255, blank=True, default='', verbose_name="Area Lokasi Keluar")
    departure_photo = models.ImageField(upload_to='attendance/departure/', null=True, blank=True, verbose_name="Foto Masuk")
    return_photo = models.ImageField(upload_to='attendance/return/', null=True, blank=True, verbose_name="Foto Keluar")
    notes = models.TextField(blank=True, verbose_name="Catatan")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Presensi Petugas"
        verbose_name_plural = "Daftar Presensi Petugas"
        ordering = ['-work_date', '-departure_at']
        unique_together = ('officer', 'work_date', 'shift')

    def __str__(self):
        return f"{self.officer.full_name or self.officer.username} - {self.work_date} (Shift {self.shift})"
