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


def default_shift_definitions():
    """
    Definisi kode shift default sesuai skema Jadwal Shift Kerja Asrama BP3 Curug.
    """
    return {
        'P': {
            'name': 'Shift Pagi',
            'time': '07.00 – 15.00 WIB',
            'hours': 8,
            'attendance_shift': AttendanceSession.SHIFT_PAGI,
        },
        'S': {
            'name': 'Shift Siang',
            'time': '15.00 – 23.00 WIB',
            'hours': 8,
            'attendance_shift': AttendanceSession.SHIFT_SIANG,
        },
        'M': {
            'name': 'Shift Malam',
            'time': '23.00 – 07.00 WIB',
            'hours': 8,
            'attendance_shift': AttendanceSession.SHIFT_MALAM,
        },
        'F1': {
            'name': 'Full time 1',
            'time': '07.00 – 23.00 WIB',
            'hours': 16,
            'attendance_shift': AttendanceSession.SHIFT_FULL_1,
        },
        'F2': {
            'name': 'Full time 2',
            'time': '15.00 – 07.00 WIB',
            'hours': 16,
            'attendance_shift': AttendanceSession.SHIFT_FULL_2,
        },
        'L': {
            'name': 'Libur / Off Duty',
            'time': '-',
            'hours': 0,
            'attendance_shift': '',
        },
    }


SCHEME_PRESETS = {
    '3_shift_6_2': {
        'label': '3 Shift (P, S, M) — Pola Rotasi 6 Hari Kerja – 2 Hari Libur',
        'pattern': 'P,P,S,S,M,M,L,L',
        'description_template': 'Skema 3 Shift (Pagi, Siang, Malam) | {count} Personil | Pola Rotasi 6 Hari Kerja – 2 Hari Libur',
    },
    '3_shift_3_1': {
        'label': '3 Shift (P, S, M) — Pola Rotasi 3 Hari Kerja – 1 Hari Libur',
        'pattern': 'P,S,M,L',
        'description_template': 'Skema 3 Shift (Pagi, Siang, Malam) | {count} Personil | Pola Rotasi 3 Hari Kerja – 1 Hari Libur',
    },
    '2_shift_ps_4_2': {
        'label': '2 Shift (Pagi, Siang) — Pola Rotasi 4 Hari Kerja – 2 Hari Libur',
        'pattern': 'P,P,S,S,L,L',
        'description_template': 'Skema 2 Shift (Pagi, Siang) | {count} Personil | Pola Rotasi 4 Hari Kerja – 2 Hari Libur',
    },
    '2_shift_pm_4_2': {
        'label': '2 Shift (Pagi, Malam) — Pola Rotasi 4 Hari Kerja – 2 Hari Libur',
        'pattern': 'P,P,M,M,L,L',
        'description_template': 'Skema 2 Shift (Pagi, Malam) | {count} Personil | Pola Rotasi 4 Hari Kerja – 2 Hari Libur',
    },
    'fulltime_2_2': {
        'label': '2 Shift Full Time (F1, F2) — Pola Rotasi 2 Kerja – 2 Libur',
        'pattern': 'F1,F2,L,L',
        'description_template': 'Skema 2 Shift Full Time (F1, F2) | {count} Personil | Pola Rotasi 2 Hari Kerja – 2 Hari Libur',
    },
    'custom': {
        'label': 'Skema Kustom (Atur Pola Sendiri)',
        'pattern': 'P,P,S,S,M,M,L,L',
        'description_template': 'Skema Jadwal Piket Kustom | {count} Personil',
    },
}


class DutySchedulePlan(models.Model):
    """
    Rencana & Skema Jadwal Piket Asrama per Bulan.
    Admin dapat mengubah skema shift, pola rotasi, daftar personel, dan penegakan presensi.
    """
    PRESET_CHOICES = [(k, v['label']) for k, v in SCHEME_PRESETS.items()]

    year = models.PositiveIntegerField(verbose_name="Tahun")
    month = models.PositiveSmallIntegerField(verbose_name="Bulan (1-12)")
    title = models.CharField(max_length=200, blank=True, verbose_name="Judul Jadwal")
    scheme_preset = models.CharField(
        max_length=30,
        choices=PRESET_CHOICES,
        default='3_shift_6_2',
        verbose_name="Preset Skema Jadwal"
    )
    scheme_description = models.CharField(max_length=255, blank=True, verbose_name="Deskripsi Skema")
    rotation_pattern = models.CharField(
        max_length=200,
        default='P,P,S,S,M,M,L,L',
        verbose_name="Pola Rotasi Shift (pisahkan koma)"
    )
    shift_definitions = models.JSONField(default=default_shift_definitions, verbose_name="Definisi Kode & Jam Shift")
    enforce_attendance = models.BooleanField(
        default=True,
        verbose_name="Wajibkan Presensi Mengikuti Jadwal Terdistribusi"
    )
    avoid_morning_on_weekdays = models.BooleanField(
        default=False,
        verbose_name="Hindari Shift Pagi Selain Sabtu, Minggu & Tanggal Merah"
    )
    shift_quotas = models.JSONField(
        default=dict,
        blank=True,
        verbose_name="Target Jumlah Personel per Shift (per Hari)"
    )
    notes = models.TextField(blank=True, verbose_name="Catatan Jadwal")
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_duty_plans',
        verbose_name="Diperbarui Oleh"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Skema Jadwal Piket Bulanan"
        verbose_name_plural = "Daftar Skema Jadwal Piket Bulanan"
        unique_together = ('year', 'month')
        ordering = ['-year', '-month']

    def __str__(self):
        return f"Jadwal Piket {self.month:02d}/{self.year}"

    def get_pattern_list(self):
        valid_codes = set(self.get_shift_definitions().keys())
        raw = [c.strip().upper() for c in (self.rotation_pattern or '').split(',') if c.strip()]
        cleaned = [c for c in raw if c in valid_codes]
        return cleaned if cleaned else ['P', 'P', 'S', 'S', 'M', 'M', 'L', 'L']

    def get_shift_definitions(self):
        base = default_shift_definitions()
        if isinstance(self.shift_definitions, dict):
            for code, info in self.shift_definitions.items():
                if isinstance(info, dict):
                    merged = dict(base.get(code, {}))
                    merged.update(info)
                    base[code] = merged
        return base

    def get_shift_quotas(self):
        """
        Mengembalikan dict target jumlah personel per hari untuk tiap kode shift kerja
        yang diatur secara eksplisit, misal {'P': 2, 'S': 2, 'M': 1}.
        Dict kosong berarti distribusi mengikuti pola rotasi otomatis.
        """
        result = {}
        if isinstance(self.shift_quotas, dict):
            for code in WORK_SHIFT_CODES:
                val = self.shift_quotas.get(code)
                if val is None or val == '':
                    continue
                try:
                    n = int(val)
                    if n >= 0:
                        result[code] = n
                except (TypeError, ValueError):
                    continue
        return result

    def has_shift_quotas(self):
        return bool(self.get_shift_quotas())

    def get_shift_quotas_display(self):
        quotas = self.get_shift_quotas()
        if not quotas:
            return ''
        return ' • '.join(f'{code}: {cnt}' for code, cnt in quotas.items())


WORK_SHIFT_CODES = ('P', 'S', 'M', 'F1', 'F2')


def normalize_allowed_shifts(codes):
    """
    Menormalisasi daftar atau string kode shift kerja yang diizinkan personel
    menjadi string dipisahkan koma dalam urutan baku (P, S, M, F1, F2).
    """
    if isinstance(codes, str):
        raw = [c.strip().upper() for c in codes.replace(' ', ',').split(',') if c.strip()]
    elif isinstance(codes, (list, tuple, set)):
        raw = [str(c).strip().upper() for c in codes if str(c).strip()]
    else:
        raw = []
    valid = [c for c in WORK_SHIFT_CODES if c in raw]
    return ','.join(valid)


class DutySchedulePersonnel(models.Model):
    """
    Personel yang terdaftar pada jadwal piket bulan tertentu, terhubung langsung dengan akun SADEWA.
    """
    plan = models.ForeignKey(
        DutySchedulePlan,
        on_delete=models.CASCADE,
        related_name='personnel',
        verbose_name="Rencana Jadwal"
    )
    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='duty_schedule_memberships',
        verbose_name="Akun Personel"
    )
    display_name = models.CharField(max_length=100, blank=True, verbose_name="Nama Tampil (Opsional)")
    order = models.PositiveIntegerField(default=0, verbose_name="Urutan Kolom")
    rotation_offset = models.IntegerField(default=0, verbose_name="Offset Awal Rotasi (Tanggal 1)")
    allowed_shifts = models.CharField(
        max_length=50,
        blank=True,
        default='',
        verbose_name="Shift yang Dilaksanakan (pisahkan koma, kosong = semua shift)"
    )

    class Meta:
        verbose_name = "Personel Jadwal Piket"
        verbose_name_plural = "Daftar Personel Jadwal Piket"
        unique_together = ('plan', 'officer')
        ordering = ['order', 'id']

    def __str__(self):
        return f"{self.label_name} ({self.plan})"

    @property
    def label_name(self):
        return (self.display_name or '').strip() or (self.officer.full_name or '').strip() or self.officer.username

    def get_allowed_shifts_list(self):
        """
        Mengembalikan daftar kode shift kerja yang diizinkan untuk personel ini
        dalam urutan baku ['P', 'S', 'M', 'F1', 'F2'].
        Daftar kosong berarti mengikuti seluruh shift pada pola jadwal rencana.
        """
        normalized = normalize_allowed_shifts(self.allowed_shifts)
        return normalized.split(',') if normalized else []

    @property
    def allowed_shifts_display(self):
        codes = self.get_allowed_shifts_list()
        return ', '.join(codes) if codes else 'Semua'


class DutyScheduleEntry(models.Model):
    """
    Isian shift harian per personel yang terdistribusi otomatis ke akun petugas.
    """
    SHIFT_CODE_CHOICES = [
        ('P', 'Pagi (P)'),
        ('S', 'Siang (S)'),
        ('M', 'Malam (M)'),
        ('F1', 'Full time 1 (F1)'),
        ('F2', 'Full time 2 (F2)'),
        ('L', 'Libur (L)'),
    ]

    plan = models.ForeignKey(
        DutySchedulePlan,
        on_delete=models.CASCADE,
        related_name='entries',
        verbose_name="Rencana Jadwal"
    )
    personnel = models.ForeignKey(
        DutySchedulePersonnel,
        on_delete=models.CASCADE,
        related_name='entries',
        verbose_name="Personel Jadwal"
    )
    officer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='duty_schedule_entries',
        verbose_name="Akun Petugas"
    )
    work_date = models.DateField(db_index=True, verbose_name="Tanggal Piket")
    shift_code = models.CharField(max_length=10, choices=SHIFT_CODE_CHOICES, default='L', verbose_name="Kode Shift")
    is_manual_override = models.BooleanField(default=False, verbose_name="Diubah Manual oleh Admin")
    notes = models.CharField(max_length=200, blank=True, verbose_name="Catatan")

    class Meta:
        verbose_name = "Entri Jadwal Piket Harian"
        verbose_name_plural = "Daftar Entri Jadwal Piket Harian"
        unique_together = ('plan', 'officer', 'work_date')
        ordering = ['work_date', 'personnel__order']
        indexes = [
            models.Index(fields=['officer', 'work_date']),
            models.Index(fields=['plan', 'work_date']),
        ]

    def __str__(self):
        return f"{self.officer.username} - {self.work_date}: {self.shift_code}"


class DutyHoliday(models.Model):
    """
    Kustomisasi Tanggal Merah / Hari Libur Nasional / Cuti Bersama oleh Admin.
    Melengkapi kalender libur nasional Indonesia otomatis.
    """
    CATEGORY_NASIONAL = 'nasional'
    CATEGORY_CUTI = 'cuti_bersama'
    CATEGORY_LOKAL = 'lokal'
    CATEGORY_CHOICES = [
        (CATEGORY_NASIONAL, 'Libur Nasional'),
        (CATEGORY_CUTI, 'Cuti Bersama'),
        (CATEGORY_LOKAL, 'Libur / Agenda Asrama'),
    ]

    holiday_date = models.DateField(unique=True, verbose_name="Tanggal Merah / Libur")
    name = models.CharField(max_length=150, verbose_name="Nama Hari Libur")
    category = models.CharField(max_length=20, choices=CATEGORY_CHOICES, default=CATEGORY_NASIONAL, verbose_name="Kategori")
    is_active = models.BooleanField(default=True, verbose_name="Aktif Ditampilkan")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_duty_holidays',
        verbose_name="Dibuat Oleh"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Tanggal Merah / Hari Libur"
        verbose_name_plural = "Daftar Tanggal Merah / Hari Libur"
        ordering = ['holiday_date']

    def __str__(self):
        return f"{self.holiday_date} - {self.name}"

