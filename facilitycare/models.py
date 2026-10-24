from django.db import models
from django.conf import settings
from django.utils import timezone


class CareTemplate(models.Model):
    category = models.CharField(max_length=100, verbose_name="Kategori (AC, Sanitasi, Kelistrikan, dll)")
    title = models.CharField(max_length=150, verbose_name="Judul Item Perawatan")
    description = models.TextField(blank=True, verbose_name="Uraian Standar")

    class Meta:
        verbose_name = "Templat Perawatan"
        verbose_name_plural = "Templat Perawatan"

    def __str__(self):
        return f"[{self.category}] {self.title}"


class CareState(models.Model):
    template = models.ForeignKey(CareTemplate, on_delete=models.CASCADE, related_name='states')
    building = models.ForeignKey('rooms.Building', on_delete=models.CASCADE, related_name='care_states')
    room = models.ForeignKey('rooms.Room', on_delete=models.SET_NULL, null=True, blank=True, related_name='care_states')
    action_default = models.CharField(max_length=150, blank=True, verbose_name="Tindakan Bawaan")

    class Meta:
        verbose_name = "Titik Perawatan Fasilitas"
        verbose_name_plural = "Titik Perawatan Fasilitas"

    def __str__(self):
        lokasi = self.room.key if self.room else self.building.name
        return f"{self.template.title} @ {lokasi}"


class CareReport(models.Model):
    care_state = models.ForeignKey(CareState, on_delete=models.CASCADE, related_name='reports')
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    check_date = models.DateField(default=timezone.now, verbose_name="Tanggal Pemeriksaan")
    status = models.CharField(
        max_length=30,
        choices=[('Baik', 'Kondisi Baik'), ('Perlu Perbaikan', 'Perlu Perbaikan'), ('Rusak', 'Rusak')],
        default='Baik'
    )
    notes = models.TextField(blank=True, verbose_name="Catatan")
    photo = models.ImageField(upload_to='facilitycare/photos/', null=True, blank=True, verbose_name="Foto Dokumentasi")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Laporan Perawatan Fasilitas"
        verbose_name_plural = "Laporan Perawatan Fasilitas"
        ordering = ['-check_date', '-created_at']

    def __str__(self):
        return f"{self.care_state} - {self.status} ({self.check_date})"


class CarePdf(models.Model):
    month = models.IntegerField(verbose_name="Bulan")
    year = models.IntegerField(verbose_name="Tahun")
    file = models.FileField(upload_to='facilitycare/pdf/', verbose_name="File PDF Perawatan")
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Arsip PDF Perawatan"
        verbose_name_plural = "Arsip PDF Perawatan"
        unique_together = ('month', 'year')
