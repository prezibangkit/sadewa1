from django.db import models
from django.conf import settings
from django.utils import timezone


class Facility(models.Model):
    name = models.CharField(max_length=150, verbose_name="Nama Fasilitas")
    description = models.TextField(blank=True, verbose_name="Keterangan Fasilitas")
    photo = models.ImageField(upload_to='facilities/', null=True, blank=True, verbose_name="Foto Fasilitas")
    order = models.IntegerField(default=0, verbose_name="Urutan")

    class Meta:
        verbose_name = "Fasilitas Asrama"
        verbose_name_plural = "Daftar Fasilitas Asrama"
        ordering = ['order', 'name']

    def __str__(self):
        return self.name


class Documentation(models.Model):
    title = models.CharField(max_length=150, verbose_name="Judul Dokumentasi")
    description = models.TextField(blank=True, verbose_name="Keterangan Kegiatan")
    photo = models.ImageField(upload_to='documentation/', null=True, blank=True, verbose_name="Foto Dokumentasi")
    order = models.IntegerField(default=0, verbose_name="Urutan")

    class Meta:
        verbose_name = "Dokumentasi Kegiatan"
        verbose_name_plural = "Daftar Dokumentasi Kegiatan"
        ordering = ['order', '-id']

    def __str__(self):
        return self.title


class Document(models.Model):
    title = models.CharField(max_length=150, verbose_name="Judul Dokumen / SOP")
    category = models.CharField(max_length=50, default='Umum', verbose_name="Kategori Dokumen")
    file = models.FileField(upload_to='documents/', verbose_name="Berkas Dokumen")
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Dokumen Asrama"
        verbose_name_plural = "Daftar Dokumen Asrama"
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.title} ({self.category})"


class InventoryItem(models.Model):
    item_name = models.CharField(max_length=150, verbose_name="Nama Barang / Inventaris")
    room = models.ForeignKey('rooms.Room', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Lokasi Kamar")
    quantity = models.IntegerField(default=1, verbose_name="Jumlah")
    condition = models.CharField(max_length=30, default='Baik', verbose_name="Kondisi")
    notes = models.TextField(blank=True, verbose_name="Keterangan")

    class Meta:
        verbose_name = "Inventaris Asrama"
        verbose_name_plural = "Daftar Inventaris Asrama"
        ordering = ['item_name']

    def __str__(self):
        lokasi = self.room.key if self.room else "Gudang Umum"
        return f"{self.item_name} ({self.quantity} unit @ {lokasi})"


class OvertimeReport(models.Model):
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Petugas")
    date = models.DateField(default=timezone.now, verbose_name="Tanggal Lembur")
    hours = models.DecimalField(max_digits=4, decimal_places=1, verbose_name="Durasi (Jam)")
    reason = models.TextField(verbose_name="Alasan / Pekerjaan Lembur")
    status = models.CharField(max_length=20, default='Menunggu', choices=[('Menunggu', 'Menunggu'), ('Disetujui', 'Disetujui'), ('Ditolak', 'Ditolak')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Laporan Lembur"
        verbose_name_plural = "Daftar Laporan Lembur"
        ordering = ['-date']


class NeedReport(models.Model):
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Petugas Pengusul")
    item_name = models.CharField(max_length=150, verbose_name="Nama Barang / Kebutuhan")
    quantity = models.IntegerField(default=1, verbose_name="Jumlah")
    reason = models.TextField(verbose_name="Alasan Kebutuhan")
    urgency = models.CharField(max_length=20, default='Biasa', choices=[('Biasa', 'Biasa'), ('Penting', 'Penting'), ('Darurat', 'Darurat')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Laporan Kebutuhan"
        verbose_name_plural = "Daftar Laporan Kebutuhan"
        ordering = ['-created_at']
