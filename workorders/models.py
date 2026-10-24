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
