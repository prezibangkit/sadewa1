import uuid
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from .layout_presets import generate_preset_layout, count_layout_seats


class Classroom(models.Model):
    LAYOUT_ROWS = 'rows_columns'
    LAYOUT_U_SHAPE = 'u_shape'
    LAYOUT_DOUBLE_U = 'double_u_shape'
    LAYOUT_GROUPS = 'groups'
    LAYOUT_THEATER = 'theater'
    LAYOUT_BOARDROOM = 'boardroom'
    LAYOUT_CUSTOM = 'custom'

    LAYOUT_CHOICES = [
        (LAYOUT_ROWS, 'Rows / Columns (Klasikal)'),
        (LAYOUT_U_SHAPE, 'U-Shape (Bentuk U)'),
        (LAYOUT_DOUBLE_U, 'Double U-Shape (U Ganda)'),
        (LAYOUT_GROUPS, 'Groups (Kelompok / Cluster)'),
        (LAYOUT_THEATER, 'Theater / Auditorium'),
        (LAYOUT_BOARDROOM, 'Boardroom / Konferensi'),
        (LAYOUT_CUSTOM, 'Custom (Kustom)'),
    ]

    name = models.CharField(max_length=120, unique=True, verbose_name="Nama Kelas")
    code = models.CharField(max_length=30, blank=True, default='', verbose_name="Kode Kelas")
    location = models.CharField(max_length=150, blank=True, default='', verbose_name="Lokasi / Gedung / Lantai")
    capacity = models.PositiveIntegerField(default=30, verbose_name="Kapasitas Kelas (Kursi)")
    description = models.TextField(blank=True, default='', verbose_name="Keterangan & Fasilitas")
    layout_type = models.CharField(
        max_length=30,
        choices=LAYOUT_CHOICES,
        default=LAYOUT_ROWS,
        verbose_name="Tipe Tata Letak Meja & Kursi",
    )
    layout_config = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Konfigurasi Denah Meja & Kursi (JSON)",
    )
    is_active = models.BooleanField(default=True, verbose_name="Aktif")
    order = models.IntegerField(default=0, verbose_name="Urutan Tampil")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_classrooms',
        verbose_name="Dibuat Oleh",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_classrooms',
        verbose_name="Diperbarui Oleh",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Ruang Kelas"
        verbose_name_plural = "Daftar Ruang Kelas"
        ordering = ['order', 'name']

    def save(self, *args, **kwargs):
        if self.name:
            self.name = self.name.strip()
        if not self.code:
            self.code = f"CLS-{uuid.uuid4().hex[:5].upper()}"
        if not self.capacity or self.capacity < 1:
            self.capacity = 1
        if not isinstance(self.layout_config, dict) or not self.layout_config.get('items'):
            preset_type = self.layout_type if self.layout_type != self.LAYOUT_CUSTOM else self.LAYOUT_ROWS
            self.layout_config = generate_preset_layout(preset_type, self.capacity)
        super().save(*args, **kwargs)

    @property
    def layout_seats_count(self):
        return count_layout_seats(self.layout_config)

    @property
    def layout_desks_count(self):
        if not isinstance(self.layout_config, dict):
            return 0
        return sum(
            1
            for item in (self.layout_config.get('items') or [])
            if isinstance(item, dict) and str(item.get('kind', '')).lower() in ('desk', 'group_table')
        )

    @property
    def custom_layout_name(self):
        if self.layout_type != self.LAYOUT_CUSTOM:
            return ''
        if isinstance(self.layout_config, dict):
            return str(self.layout_config.get('custom_layout_name') or '').strip()[:80]
        return ''

    @property
    def layout_display_name(self):
        if self.layout_type == self.LAYOUT_CUSTOM and self.custom_layout_name:
            return self.custom_layout_name
        return self.get_layout_type_display()

    def __str__(self):
        return f"{self.name} (Kapasitas {self.capacity})"


class ClassroomUsage(models.Model):
    MODE_DIKLAT = 'diklat'
    MODE_CUSTOM = 'custom'

    MODE_CHOICES = [
        (MODE_DIKLAT, 'Sesuai Periode Diklat'),
        (MODE_CUSTOM, 'Custom Tanggal & Nama Diklat'),
    ]

    LAYOUT_OVERRIDE_CHOICES = [('', 'Ikuti Denah Default Kelas')] + list(Classroom.LAYOUT_CHOICES)

    classroom = models.ForeignKey(
        Classroom,
        on_delete=models.CASCADE,
        related_name='usages',
        verbose_name="Ruang Kelas",
    )
    usage_mode = models.CharField(
        max_length=20,
        choices=MODE_CHOICES,
        default=MODE_DIKLAT,
        verbose_name="Mode Penjadwalan",
    )
    training_name = models.CharField(max_length=200, verbose_name="Nama Diklat / Kegiatan")
    source_type = models.CharField(
        max_length=30,
        blank=True,
        default='',
        verbose_name="Sumber Data Diklat",
    )
    source_ref = models.CharField(
        max_length=100,
        blank=True,
        default='',
        verbose_name="Kode Referensi Diklat",
    )
    start_date = models.DateField(verbose_name="Tanggal Mulai")
    end_date = models.DateField(verbose_name="Tanggal Selesai")
    start_time = models.TimeField(null=True, blank=True, verbose_name="Jam Mulai")
    end_time = models.TimeField(null=True, blank=True, verbose_name="Jam Selesai")
    pic_name = models.CharField(max_length=150, blank=True, default='', verbose_name="PIC / Pengajar")
    participants_count = models.PositiveIntegerField(default=0, verbose_name="Jumlah Peserta")
    layout_type = models.CharField(
        max_length=30,
        choices=LAYOUT_OVERRIDE_CHOICES,
        blank=True,
        default='',
        verbose_name="Tata Letak Meja",
    )
    notes = models.TextField(blank=True, default='', verbose_name="Catatan")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_classroom_usages',
        verbose_name="Dibuat Oleh",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_classroom_usages',
        verbose_name="Diperbarui Oleh",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Penggunaan Ruang Kelas"
        verbose_name_plural = "Daftar Penggunaan Ruang Kelas"
        ordering = ['start_date', 'start_time', 'classroom__name']
        indexes = [
            models.Index(fields=['classroom', 'start_date', 'end_date']),
            models.Index(fields=['start_date', 'end_date']),
        ]

    def clean(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValidationError({'end_date': 'Tanggal selesai tidak boleh lebih awal dari tanggal mulai.'})
        if self.start_time and self.end_time and self.end_time <= self.start_time:
            raise ValidationError({'end_time': 'Jam selesai harus lebih akhir dari jam mulai.'})

    @property
    def duration_days(self):
        if self.start_date and self.end_date:
            return max(1, (self.end_date - self.start_date).days + 1)
        return 1

    def get_running_state(self, ref_date=None):
        today = ref_date or timezone.localdate()
        if self.start_date <= today <= self.end_date:
            return 'running'
        if self.start_date > today:
            return 'upcoming'
        return 'completed'

    @property
    def running_state(self):
        return self.get_running_state()

    @property
    def effective_layout_label(self):
        if self.layout_type:
            return self.get_layout_type_display()
        return self.classroom.layout_display_name if self.classroom_id else '-'

    @classmethod
    def find_conflicts(cls, classroom_id, start_date, end_date, start_time=None, end_time=None, exclude_pk=None):
        """
        Mencari jadwal penggunaan lain pada ruang kelas yang sama yang beririsan
        pada rentang tanggal (dan jam jika kedua jadwal menentukan jam).
        """
        qs = cls.objects.filter(
            classroom_id=classroom_id,
            start_date__lte=end_date,
            end_date__gte=start_date,
        )
        if exclude_pk:
            qs = qs.exclude(pk=exclude_pk)

        conflicts = []
        for item in qs:
            # Jika salah satu jadwal tidak menentukan jam (seharian penuh), anggap bentrok
            if not (start_time and end_time and item.start_time and item.end_time):
                conflicts.append(item)
            else:
                if start_time < item.end_time and end_time > item.start_time:
                    conflicts.append(item)
        return conflicts

    def __str__(self):
        return f"{self.classroom.name} - {self.training_name} ({self.start_date} s.d. {self.end_date})"


class ClassroomSetting(models.Model):
    """Pengaturan tampilan & perilaku modul Manajemen Ruang Kelas."""
    show_add_classroom_button = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Tombol Tambah Kelas untuk Role Lain",
        help_text="Jika disembunyikan (hide), tombol 'Tambah Kelas' pada baner Daftar Ruang Kelas hanya terlihat oleh Super Admin.",
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_classroom_settings',
        verbose_name="Diperbarui Oleh",
    )

    class Meta:
        verbose_name = "Pengaturan Ruang Kelas"
        verbose_name_plural = "Pengaturan Ruang Kelas"

    def __str__(self):
        status = "Tampil untuk Role Berizin" if self.show_add_classroom_button else "Disembunyikan (Khusus Super Admin)"
        return f"Pengaturan Ruang Kelas — Tombol Tambah Kelas: {status}"

    @classmethod
    def get_setting(cls):
        obj = cls.objects.first()
        if not obj:
            obj = cls.objects.create(show_add_classroom_button=True)
        return obj

