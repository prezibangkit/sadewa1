from django.db import models
from django.core.exceptions import ValidationError


def default_display_slides():
    return [
        {'id': 'dashboard', 'label': 'Dashboard Okupansi', 'enabled': True, 'duration': 15},
        {'id': 'analytics', 'label': 'Diagram Keseluruhan', 'enabled': True, 'duration': 15},
        {'id': 'today_menu', 'label': 'Menu Hari Ini', 'enabled': True, 'duration': 10},
        {'id': 'facilities', 'label': 'Fasilitas Asrama', 'enabled': True, 'duration': 10},
        {'id': 'documentation', 'label': 'Dokumentasi Asrama', 'enabled': True, 'duration': 10},
    ]


def default_dashboard_columns():
    return {
        'gedung': True,
        'jenis': True,
        'kamar': True,
        'terisi': True,
        'tersedia': True,
        'hold': True,
        'bed': True,
        'okupansi': True,
        'visibilitas': True,
    }


class DisplayConfig(models.Model):
    """
    Konfigurasi tayangan layar Display (PRD Bab 6, 17.6, B16, 21.1).
    Durasi slide harus 3 - 300 detik.
    """
    scope = models.CharField(max_length=30, default='global', unique=True, verbose_name="Cakupan (global / role)")
    slides = models.JSONField(default=default_display_slides, verbose_name="Daftar Slide (JSON)")
    version = models.IntegerField(default=1, verbose_name="Versi Konfigurasi")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Konfigurasi Display"
        verbose_name_plural = "Konfigurasi Display"

    def clean(self):
        # Validasi Aturan B16: Durasi 3-300 detik, label maks 100 char, ID unik
        seen_ids = set()
        for slide in self.slides:
            slide_id = slide.get('id')
            label = slide.get('label', '')
            duration = slide.get('duration', 10)

            if not slide_id or slide_id in seen_ids:
                raise ValidationError(f"ID Slide '{slide_id}' harus unik dan tidak boleh kosong.")
            seen_ids.add(slide_id)

            if len(label) > 100:
                raise ValidationError("Label slide maksimal 100 karakter.")

            if not (3 <= duration <= 300):
                raise ValidationError(f"Durasi slide '{label}' harus antara 3 hingga 300 detik.")

    def save(self, *args, **kwargs):
        self.clean()
        self.version += 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Display Config ({self.scope}) - v{self.version}"


class DashboardColumnConfig(models.Model):
    """
    Konfigurasi kolom tabel Ringkasan Okupansi Gedung di Dashboard (F-DK-2, B14).
    Aturan B14: Minimal satu kolom harus tetap tampil.
    """
    columns = models.JSONField(default=default_dashboard_columns, verbose_name="Visibilitas Kolom")
    version = models.IntegerField(default=1, verbose_name="Versi")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Konfigurasi Kolom Dashboard"
        verbose_name_plural = "Konfigurasi Kolom Dashboard"

    def clean(self):
        # Aturan B14: Minimal satu kolom harus aktif
        has_active = any(bool(v) for v in self.columns.values())
        if not has_active:
            raise ValidationError("Minimal satu kolom tabel Dashboard harus tetap tampil.")

    def save(self, *args, **kwargs):
        self.clean()
        self.version += 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Dashboard Columns - v{self.version}"


class ChangeStamp(models.Model):
    """
    Stempel versi komponen untuk pembaruan real time Display (F-DP-4, Bab 17.6, 21.1).
    Komponen: sync, config, columns, analytics, menu, today, poll, paid, dok, fas.
    """
    component = models.CharField(max_length=50, unique=True, verbose_name="Nama Komponen")
    version = models.BigIntegerField(default=1, verbose_name="Versi Data")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Change Stamp"
        verbose_name_plural = "Change Stamps"

    @classmethod
    def bump(cls, component_name):
        obj, _ = cls.objects.get_or_create(component=component_name)
        obj.version += 1
        obj.save()
        return obj.version

    def __str__(self):
        return f"{self.component}: v{self.version}"
