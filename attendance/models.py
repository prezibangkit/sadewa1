import datetime
import math
import re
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


class AttendanceGeofenceSetting(models.Model):
    """
    Pengaturan Titik Lokasi Pusat & Radius Area Presensi Petugas Jaga Asrama (Geofence).
    Dikelola oleh Admin langsung pada halaman Presensi Petugas Jaga Asrama.
    """
    is_active = models.BooleanField(
        default=False,
        verbose_name="Aktifkan Pembatasan Radius Area Presensi"
    )
    location_name = models.CharField(
        max_length=150,
        default="Asrama BP3 Curug",
        verbose_name="Nama Titik Lokasi"
    )
    latitude = models.FloatField(
        null=True,
        blank=True,
        verbose_name="Latitude Titik Pusat"
    )
    longitude = models.FloatField(
        null=True,
        blank=True,
        verbose_name="Longitude Titik Pusat"
    )
    radius_meters = models.PositiveIntegerField(
        default=100,
        verbose_name="Radius Area Presensi (Meter)"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_attendance_geofences',
        verbose_name="Diperbarui Oleh"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan Lokasi & Radius Presensi"
        verbose_name_plural = "Pengaturan Lokasi & Radius Presensi"

    def __str__(self):
        status = "Aktif" if self.is_enforced() else "Nonaktif"
        return f"{self.location_name} (Radius {self.radius_meters}m - {status})"

    @classmethod
    def get_solo(cls):
        obj = cls.objects.order_by('id').first()
        if obj is None:
            obj = cls.objects.create(
                is_active=False,
                location_name="Asrama BP3 Curug",
                radius_meters=100,
            )
        return obj

    def has_coordinates(self):
        return self.latitude is not None and self.longitude is not None

    def is_enforced(self):
        return bool(self.is_active and self.has_coordinates() and (self.radius_meters or 0) > 0)

    @staticmethod
    def parse_gps_coords(gps_str):
        """
        Mem-parsing koordinat GPS dari format 'lat,lon' atau URL Google Maps.
        Mengembalikan (lat, lon) sebagai float, atau (None, None) jika tidak valid.
        """
        if not gps_str:
            return None, None
        text = str(gps_str).strip()
        # Coba format umum: @lat,lon atau q=lat,lon atau lat,lon
        match = re.search(r'(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)', text)
        if not match:
            return None, None
        try:
            lat = float(match.group(1))
            lon = float(match.group(2))
        except (TypeError, ValueError):
            return None, None
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return None, None
        return lat, lon

    @staticmethod
    def haversine_meters(lat1, lon1, lat2, lon2):
        """Menghitung jarak permukaan bumi (meter) antara 2 titik koordinat (Haversine)."""
        earth_radius = 6371000.0
        phi1 = math.radians(lat1)
        phi2 = math.radians(lat2)
        d_phi = math.radians(lat2 - lat1)
        d_lam = math.radians(lon2 - lon1)
        a = (
            math.sin(d_phi / 2.0) ** 2
            + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
        )
        c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
        return earth_radius * c

    def calculate_distance_meters(self, lat, lon):
        if not self.has_coordinates() or lat is None or lon is None:
            return None
        return self.haversine_meters(self.latitude, self.longitude, lat, lon)

    def check_gps_within_radius(self, gps_str):
        """
        Memvalidasi apakah titik GPS petugas berada dalam radius area presensi.
        Mengembalikan tuple (allowed: bool, distance_m: float|None, error_message: str).
        """
        lat, lon = self.parse_gps_coords(gps_str)
        dist = self.calculate_distance_meters(lat, lon) if (lat is not None and lon is not None) else None

        if not self.is_enforced():
            return True, dist, ''

        if lat is None or lon is None:
            return (
                False,
                None,
                f"Presensi ditolak: Titik lokasi GPS belum terdeteksi. Aktifkan GPS perangkat dan klik Refresh GPS agar berada dalam radius {self.radius_meters} meter dari {self.location_name}."
            )

        if dist is not None and dist > float(self.radius_meters):
            dist_rounded = int(round(dist))
            return (
                False,
                dist,
                f"Presensi ditolak: Posisi Anda berjarak {dist_rounded} meter dari titik lokasi '{self.location_name}' "
                f"(di luar batas radius maksimal {self.radius_meters} meter). Silakan menuju area tugas dan klik Refresh GPS."
            )

        return True, dist, ''


SHIFT_TIME_WINDOWS = {
    AttendanceSession.SHIFT_PAGI: (datetime.time(7, 0), datetime.time(15, 0), False),
    AttendanceSession.SHIFT_SIANG: (datetime.time(15, 0), datetime.time(23, 0), False),
    AttendanceSession.SHIFT_MALAM: (datetime.time(23, 0), datetime.time(7, 0), True),
    AttendanceSession.SHIFT_FULL_1: (datetime.time(7, 0), datetime.time(23, 0), False),
    AttendanceSession.SHIFT_FULL_2: (datetime.time(15, 0), datetime.time(7, 0), True),
}

SHIFT_CODE_TO_ATTENDANCE_SHIFT = {
    'P': AttendanceSession.SHIFT_PAGI,
    'S': AttendanceSession.SHIFT_SIANG,
    'M': AttendanceSession.SHIFT_MALAM,
    'F1': AttendanceSession.SHIFT_FULL_1,
    'F2': AttendanceSession.SHIFT_FULL_2,
}


def get_shift_window(work_date, shift_name):
    """
    Mengembalikan tuple (shift_start_dt, shift_end_dt) timezone-aware dalam zona waktu lokal
    berdasarkan tanggal tugas dan nama shift.
    """
    start_t, end_t, next_day_end = SHIFT_TIME_WINDOWS.get(
        shift_name,
        (datetime.time(7, 0), datetime.time(15, 0), False),
    )
    tz = timezone.get_current_timezone()
    start_dt = timezone.make_aware(datetime.datetime.combine(work_date, start_t), tz)
    end_date = work_date + datetime.timedelta(days=1) if next_day_end else work_date
    end_dt = timezone.make_aware(datetime.datetime.combine(end_date, end_t), tz)
    return start_dt, end_dt


def format_late_duration(total_seconds):
    """Memformat durasi keterlambatan ke teks 'X Jam Y Menit' / 'Y Menit'."""
    total_minutes = max(1, int(total_seconds // 60))
    hours, minutes = divmod(total_minutes, 60)
    if hours > 0 and minutes > 0:
        return f"{hours} Jam {minutes} Menit"
    if hours > 0:
        return f"{hours} Jam"
    return f"{minutes} Menit"


def evaluate_attendance_status(work_date, shift_name, departure_at, return_at, tolerance_minutes=15, now=None):
    """
    Mengevaluasi status keterlambatan dan ketidakhadiran presensi untuk satu sesi shift:
    - Jika presensi masuk melebihi (jam mulai shift + toleransi), dianggap Terlambat (X Jam Y Menit).
    - Jika presensi masuk atau pulang kosong dan masa shift sudah berakhir, status: 'Tidak Melakukan Presensi'.
    """
    tolerance_minutes = max(0, int(tolerance_minutes or 0))
    now_local = timezone.localtime(now) if now is not None else timezone.localtime()

    shift_start, shift_end = get_shift_window(work_date, shift_name)
    shift_ended = now_local >= shift_end

    is_late = False
    late_minutes = 0
    late_duration_label = ''
    departure_missing = False
    return_missing = False

    if departure_at is not None:
        dep_local = timezone.localtime(departure_at)
        deadline = shift_start + datetime.timedelta(minutes=tolerance_minutes)
        if dep_local > deadline:
            is_late = True
            diff_secs = max(60, int((dep_local - shift_start).total_seconds()))
            late_minutes = diff_secs // 60
            late_duration_label = format_late_duration(diff_secs)
            departure_status = f"Terlambat {late_duration_label}"
        else:
            departure_status = "Tepat Waktu"
    else:
        if shift_ended:
            departure_missing = True
            departure_status = "Tidak Melakukan Presensi"
        else:
            departure_status = "Belum Presensi"

    if return_at is not None:
        return_status = "Selesai"
    else:
        if shift_ended:
            return_missing = True
            return_status = "Tidak Melakukan Presensi"
        elif departure_at is not None:
            return_status = "Sedang Bertugas"
        else:
            return_status = "Belum Presensi"

    if departure_missing and return_missing:
        summary_status = "Tidak Melakukan Presensi"
        summary_kind = "absent"
    elif departure_missing:
        summary_status = "Tidak Melakukan Presensi (Berangkat)"
        summary_kind = "absent"
    elif return_missing and is_late:
        summary_status = f"Terlambat {late_duration_label} • Tidak Melakukan Presensi (Pulang)"
        summary_kind = "absent"
    elif return_missing:
        summary_status = "Tidak Melakukan Presensi (Pulang)"
        summary_kind = "absent"
    elif is_late:
        summary_status = f"Terlambat {late_duration_label}"
        summary_kind = "late"
    elif departure_at is not None and return_at is not None:
        summary_status = "Tepat Waktu"
        summary_kind = "ontime"
    elif departure_at is not None:
        summary_status = "Sedang Bertugas"
        summary_kind = "active"
    else:
        summary_status = "Belum Presensi"
        summary_kind = "pending"

    return {
        'shift_start': shift_start,
        'shift_end': shift_end,
        'shift_ended': shift_ended,
        'tolerance_minutes': tolerance_minutes,
        'is_late': is_late,
        'late_minutes': late_minutes,
        'late_duration_label': late_duration_label,
        'departure_missing': departure_missing,
        'return_missing': return_missing,
        'departure_status': departure_status,
        'return_status': return_status,
        'summary_status': summary_status,
        'summary_kind': summary_kind,
    }


class AttendanceRecapSetting(models.Model):
    """
    Pengaturan Rekap Kehadiran oleh Admin, termasuk batas toleransi keterlambatan (dalam menit).
    """
    late_tolerance_minutes = models.PositiveIntegerField(
        default=15,
        verbose_name="Toleransi Keterlambatan (Menit)"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_attendance_recap_settings',
        verbose_name="Diperbarui Oleh"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan Rekap Kehadiran"
        verbose_name_plural = "Pengaturan Rekap Kehadiran"

    def __str__(self):
        return f"Toleransi Keterlambatan: {self.late_tolerance_minutes} Menit"

    @classmethod
    def get_solo(cls):
        obj = cls.objects.order_by('id').first()
        if obj is None:
            obj = cls.objects.create(late_tolerance_minutes=15)
        return obj



