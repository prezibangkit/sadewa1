from django.db import models
from django.conf import settings
from django.utils import timezone
import uuid


class DamageReport(models.Model):
    """
    Laporan kerusakan dan perbaikan fasilitas/kamar (PRD F-KR-1, F-KR-2, Bab 17.4).
    """
    PROGRESS_MENUNGGU = 'menunggu'
    PROGRESS_ON_PROCESS = 'on_process'
    PROGRESS_SELESAI = 'selesai'

    PROGRESS_CHOICES = [
        (PROGRESS_MENUNGGU, 'Menunggu Penanganan'),
        (PROGRESS_ON_PROCESS, 'Sedang Dikerjakan (On Process)'),
        (PROGRESS_SELESAI, 'Selesai Diperbaiki'),
    ]

    code = models.CharField(max_length=50, unique=True, verbose_name="Kode Kerusakan")
    room = models.ForeignKey(
        'rooms.Room', on_delete=models.SET_NULL, null=True, blank=True, related_name='damage_reports', verbose_name="Kamar"
    )
    other_area = models.CharField(max_length=150, blank=True, verbose_name="Area Lain (Bila bukan kamar)")
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='reported_damages'
    )
    reporter_name = models.CharField(max_length=150, verbose_name="Nama Pelapor")
    description = models.TextField(verbose_name="Uraian Kerusakan")
    progress = models.CharField(max_length=20, choices=PROGRESS_CHOICES, default=PROGRESS_MENUNGGU, verbose_name="Status Perbaikan")
    reported_at = models.DateTimeField(default=timezone.now, verbose_name="Waktu Lapor")
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Selesai Perbaikan")
    action_taken = models.TextField(blank=True, verbose_name="Tindakan Perbaikan")
    damage_photo = models.ImageField(upload_to='damages/reports/', null=True, blank=True, verbose_name="Foto Kerusakan")
    repair_photo = models.ImageField(upload_to='damages/repairs/', null=True, blank=True, verbose_name="Foto Hasil Perbaikan")
    repair_officer = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='repaired_damages', verbose_name="Teknisi / Petugas Perbaikan"
    )

    class Meta:
        verbose_name = "Laporan Kerusakan"
        verbose_name_plural = "Daftar Laporan Kerusakan"
        ordering = ['-reported_at']

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = f"DMG-{uuid.uuid4().hex[:8].upper()}"
        # Jika sudah ada tindakan/laporan perbaikan, status otomatis menjadi selesai diperbaiki
        if self.action_taken and self.action_taken.strip():
            self.progress = self.PROGRESS_SELESAI
            if not self.completed_at:
                self.completed_at = timezone.now()
        elif self.progress == self.PROGRESS_SELESAI and not self.completed_at:
            self.completed_at = timezone.now()
        super().save(*args, **kwargs)

    @property
    def location_name(self):
        if self.room:
            return self.room.key
        return self.other_area or "Area Umum"

    @property
    def repair_officer_name(self):
        if self.repair_officer:
            return self.repair_officer.full_name or self.repair_officer.username
        return ""

    def __str__(self):
        return f"{self.code} - {self.location_name} ({self.get_progress_display()})"
