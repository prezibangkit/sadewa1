from django.db import models
from django.contrib.auth.models import AbstractUser
from django.conf import settings
from django.utils import timezone
from .utils import format_time_ago, format_duration


class User(AbstractUser):
    ADMIN = 'Admin'
    PETUGAS = 'Petugas'
    KEUANGAN = 'Keuangan'
    MONITORING = 'Monitoring'
    QC_MAKANAN = 'QC Permakanan'
    UPU = 'UPU'
    CS = 'CS'
    TEKNISI = 'Teknisi'
    USER = 'User'
    VIEWER = 'Viewer'
    KITCHEN = 'Kitchen'
    PENJUAL = 'Penjual'
    TO = 'TO'
    PJ_KELAS = 'PJ Kelas'

    ROLE_CHOICES = [
        (ADMIN, 'Super Admin'),
        (PETUGAS, 'Petugas'),
        (KEUANGAN, 'Keuangan'),
        (MONITORING, 'Monitoring'),
        (QC_MAKANAN, 'QC Permakanan'),
        (UPU, 'Unit Pengembangan Usaha (UPU)'),
        (CS, 'CS'),
        (TEKNISI, 'Teknisi'),
        (USER, 'User (Internal)'),
        (VIEWER, 'Viewer'),
        (KITCHEN, 'Kitchen'),
        (PENJUAL, 'Penjual'),
        (TO, 'Training Officer (TO)'),
        (PJ_KELAS, 'PJ Kelas'),
    ]

    STATUS_PENDING = 'pending'
    STATUS_ACTIVE = 'active'
    STATUS_INACTIVE = 'inactive'

    STATUS_CHOICES = [
        (STATUS_PENDING, 'Menunggu Persetujuan'),
        (STATUS_ACTIVE, 'Aktif'),
        (STATUS_INACTIVE, 'Nonaktif'),
    ]

    full_name = models.CharField(max_length=150, verbose_name="Nama Lengkap")
    role = models.CharField(max_length=50, choices=ROLE_CHOICES, default=VIEWER, verbose_name="Peran")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING, verbose_name="Status Akun")
    nik = models.CharField(max_length=30, blank=True, null=True, unique=True, verbose_name="NIK")
    phone_wa = models.CharField(max_length=25, blank=True, verbose_name="Nomor WhatsApp")
    profile_photo = models.ImageField(upload_to='profiles/', blank=True, null=True, verbose_name="Foto Profil")
    reservation_code = models.CharField(max_length=50, blank=True, default='', verbose_name="Kode Reservasi Terkait")
    check_out_date = models.DateField(null=True, blank=True, verbose_name="Batas Akhir Masa Sewa")
    approved_by = models.ForeignKey(
        'self', on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_users', verbose_name="Disetujui Oleh"
    )
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Persetujuan")
    must_change_password = models.BooleanField(default=False, verbose_name="Wajib Ubah Kata Sandi")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengguna"
        verbose_name_plural = "Daftar Pengguna"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.username} ({self.full_name or self.get_role_display()})"

    @property
    def is_admin(self):
        return self.role == self.ADMIN or self.is_superuser

    @property
    def is_approved(self):
        return self.status == self.STATUS_ACTIVE

    @property
    def profile_photo_url(self):
        if self.profile_photo and hasattr(self.profile_photo, 'url'):
            return self.profile_photo.url
        return ''

    @classmethod
    def get_role_choices(cls):
        """
        Mengembalikan daftar pilihan peran dinamis dari basis data RoleDefinition,
        dengan fallback ke konstanta ROLE_CHOICES bawaan.
        """
        try:
            cls.ensure_roles_seeded()
            roles = RoleDefinition.get_cached_list()
            if roles:
                return [(r.code, r.name) for r in sorted(roles, key=lambda x: (not x.is_system, x.name))]
        except Exception:
            pass
        return cls.ROLE_CHOICES

    @classmethod
    def ensure_roles_seeded(cls):
        """Memastikan data peran bawaan telah tersimpan di RoleDefinition."""
        try:
            if not RoleDefinition.get_cached_list() or not RoleDefinition.get_by_code('Admin'):
                RoleDefinition.ensure_default_roles()
        except Exception:
            pass

    @property
    def role_badge_class(self):
        try:
            rd = RoleDefinition.get_by_code(self.role)
            if rd:
                return rd.badge_css
        except Exception:
            pass
        known = {
            'Admin': 'bg-purple-100 text-purple-700 border-purple-200',
            'Keuangan': 'bg-emerald-100 text-emerald-800 border-emerald-200',
            'Monitoring': 'bg-cyan-100 text-cyan-800 border-cyan-200',
            'QC Permakanan': 'bg-teal-100 text-teal-800 border-teal-200',
            'Petugas': 'bg-blue-100 text-blue-700 border-blue-200',
            'CS': 'bg-teal-100 text-teal-700 border-teal-200',
            'Teknisi': 'bg-amber-100 text-amber-700 border-amber-200',
            'Kitchen': 'bg-orange-100 text-orange-700 border-orange-200',
            'Penjual': 'bg-amber-100 text-amber-700 border-amber-200',
            'TO': 'bg-indigo-100 text-indigo-700 border-indigo-200',
            'Viewer': 'bg-slate-100 text-slate-600 border-slate-200',
        }
        return known.get(self.role, 'bg-indigo-100 text-indigo-700 border-indigo-200')

    @property
    def role_display_name(self):
        try:
            rd = RoleDefinition.get_by_code(self.role)
            if rd:
                return rd.name
        except Exception:
            pass
        return self.get_role_display()


class RoleDefinition(models.Model):
    """
    Definisi Peran (Role) yang dapat ditambah, diubah, dan dikelola secara dinamis
    langsung oleh Super Admin melalui aplikasi SADEWA.
    """
    _cache_by_code = None
    _cache_by_lower = None
    _cache_list = None

    code = models.CharField(max_length=50, unique=True, verbose_name="Kode Peran")
    name = models.CharField(max_length=100, verbose_name="Nama Peran")
    description = models.TextField(blank=True, default='', verbose_name="Deskripsi / Tugas Pokok")
    badge_color = models.CharField(max_length=30, default='sky', verbose_name="Warna Badge")
    is_system = models.BooleanField(default=False, verbose_name="Peran Bawaan Sistem")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Definisi Peran"
        verbose_name_plural = "Daftar Definisi Peran"
        ordering = ['-is_system', 'name']

    def __str__(self):
        return f"{self.name} ({self.code})"

    @classmethod
    def clear_cache(cls):
        cls._cache_by_code = None
        cls._cache_by_lower = None
        cls._cache_list = None

    @classmethod
    def _ensure_cache(cls):
        if cls._cache_list is None:
            items = list(cls.objects.all())
            if items:
                cls._cache_list = items
                cls._cache_by_code = {r.code: r for r in items}
                cls._cache_by_lower = {r.code.lower(): r for r in items}
            else:
                return False
        return True

    @classmethod
    def get_cached_list(cls):
        if cls._ensure_cache():
            return cls._cache_list
        return []

    @classmethod
    def get_by_code(cls, code, case_insensitive=False):
        if not code:
            return None
        if not cls._ensure_cache():
            return None
        if case_insensitive:
            return cls._cache_by_lower.get(str(code).lower())
        return cls._cache_by_code.get(code) or cls._cache_by_lower.get(str(code).lower())

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.__class__.clear_cache()

    def delete(self, *args, **kwargs):
        super().delete(*args, **kwargs)
        self.__class__.clear_cache()

    @property
    def badge_css(self):
        mapping = {
            'purple': 'bg-purple-100 text-purple-700 border-purple-200',
            'blue': 'bg-blue-100 text-blue-700 border-blue-200',
            'emerald': 'bg-emerald-100 text-emerald-800 border-emerald-200',
            'teal': 'bg-teal-100 text-teal-800 border-teal-200',
            'cyan': 'bg-cyan-100 text-cyan-800 border-cyan-200',
            'amber': 'bg-amber-100 text-amber-700 border-amber-200',
            'orange': 'bg-orange-100 text-orange-700 border-orange-200',
            'rose': 'bg-rose-100 text-rose-700 border-rose-200',
            'indigo': 'bg-indigo-100 text-indigo-700 border-indigo-200',
            'slate': 'bg-slate-100 text-slate-700 border-slate-200',
            'sky': 'bg-sky-100 text-sky-700 border-sky-200',
        }
        return mapping.get((self.badge_color or 'sky').lower(), 'bg-sky-100 text-sky-700 border-sky-200')

    @classmethod
    def ensure_default_roles(cls):
        defaults = [
            ('Admin', 'Super Admin', 'Super Admin dengan kendali penuh atas sistem dan seluruh modul SADEWA.', 'purple'),
            ('Petugas', 'Petugas', 'Petugas operasional asrama dan pelayanan hunian kamar.', 'blue'),
            ('Keuangan', 'Keuangan', 'Pengelolaan tagihan, invoice, pengaturan tarif, dan rekapitulasi sewa.', 'emerald'),
            ('Monitoring', 'Monitoring', 'Pemantau operasional, okupansi, presensi, dan pemantau akun live.', 'cyan'),
            ('QC Permakanan', 'QC Permakanan', 'Pemeriksa kualitas, higienitas, dan inspeksi makanan diklat.', 'teal'),
            ('UPU', 'Unit Pengembangan Usaha (UPU)', 'Unit pengembangan usaha BP3 Curug.', 'indigo'),
            ('CS', 'CS', 'Customer service dan layanan informasi penghuni asrama.', 'teal'),
            ('Teknisi', 'Teknisi', 'Teknisi pemeliharaan dan perbaikan fasilitas asrama.', 'amber'),
            ('User', 'User (Internal)', 'Pengguna internal dan penghuni asrama.', 'sky'),
            ('Viewer', 'Viewer', 'Akses pemantauan dasar sistem.', 'slate'),
            ('Kitchen', 'Kitchen', 'Petugas dapur dan pengelola menu makanan.', 'orange'),
            ('Penjual', 'Penjual', 'Mitra penjual kantin dan pesanan makanan.', 'amber'),
            ('TO', 'Training Officer (TO)', 'Petugas pelatihan kuota kamar diklat.', 'indigo'),
            ('PJ Kelas', 'PJ Kelas', 'Penanggung jawab operasional dan pengisian jadwal penggunaan ruang kelas.', 'sky'),
        ]
        for code, name, desc, color in defaults:
            if code == 'PJ Kelas' and cls.objects.filter(name__iexact='PJ Kelas').exists():
                continue
            cls.objects.get_or_create(
                code=code,
                defaults={
                    'name': name,
                    'description': desc,
                    'badge_color': color,
                    'is_system': True,
                }
            )
        cls.clear_cache()


class UserLiveSession(models.Model):
    """
    Model pemantauan sesi akun live yang sedang mengakses aplikasi SADEWA secara real-time.
    Mencatat sesi aktif, IP, user-agent/perangkat, path halaman terakhir, serta waktu aktivitas.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='live_sessions',
        verbose_name="Pengguna"
    )
    session_key = models.CharField(max_length=100, db_index=True, verbose_name="Kunci Sesi")
    ip_address = models.CharField(max_length=50, blank=True, null=True, verbose_name="Alamat IP")
    user_agent = models.CharField(max_length=500, blank=True, verbose_name="User Agent")
    device_type = models.CharField(max_length=50, default='Desktop', verbose_name="Tipe Perangkat")
    browser = models.CharField(max_length=100, blank=True, verbose_name="Browser")
    os_name = models.CharField(max_length=100, blank=True, verbose_name="Sistem Operasi")
    last_path = models.CharField(max_length=255, default='/', verbose_name="Path Halaman Terakhir")
    last_page_name = models.CharField(max_length=150, blank=True, verbose_name="Nama Menu Terakhir")
    login_time = models.DateTimeField(auto_now_add=True, verbose_name="Waktu Masuk")
    last_activity = models.DateTimeField(auto_now=True, db_index=True, verbose_name="Aktivitas Terakhir")
    is_active = models.BooleanField(default=True, db_index=True, verbose_name="Status Sesi Aktif")

    class Meta:
        verbose_name = "Sesi Akun Live"
        verbose_name_plural = "Daftar Sesi Akun Live"
        ordering = ['-last_activity']
        indexes = [
            models.Index(fields=['user', 'is_active', 'last_activity']),
            models.Index(fields=['session_key', 'is_active']),
        ]

    def __str__(self):
        return f"{self.user.username} ({self.ip_address}) - {self.last_activity.strftime('%H:%M:%S')}"

    @property
    def idle_seconds(self):
        """Selisih detik sejak aktivitas terakhir."""
        if not self.last_activity:
            return 999999
        return max(0, int((timezone.now() - self.last_activity).total_seconds()))

    @property
    def is_live(self):
        """Status Live jika sesi aktif dan ada interaksi dalam 120 detik (2 menit) terakhir."""
        return self.is_active and self.idle_seconds <= 120

    @property
    def is_idle(self):
        """Status Idle jika sesi aktif dan interaksi antara 2 hingga 5 menit terakhir."""
        return self.is_active and 120 < self.idle_seconds <= 300

    @property
    def status_state(self):
        if not self.is_active or self.idle_seconds > 300:
            return 'offline'
        if self.idle_seconds <= 120:
            return 'live'
        return 'idle'

    @property
    def status_label(self):
        state = self.status_state
        if state == 'live':
            return 'Live Sekarang'
        elif state == 'idle':
            return 'Idle / Baru Saja'
        return 'Offline'

    @property
    def time_ago_str(self):
        return format_time_ago(self.idle_seconds)

    @property
    def duration_str(self):
        if not self.login_time:
            return '-'
        sec = (timezone.now() - self.login_time).total_seconds()
        return format_duration(sec)


from django.contrib.auth.signals import user_logged_out
from django.dispatch import receiver

@receiver(user_logged_out)
def on_user_logged_out(sender, request=None, user=None, **kwargs):
    """
    Menandai status sesi live menjadi tidak aktif ketika pengguna logout dari sistem.
    """
    try:
        if request and getattr(request, 'session', None) and request.session.session_key:
            UserLiveSession.objects.filter(session_key=request.session.session_key).update(is_active=False)
        elif user:
            UserLiveSession.objects.filter(user=user).update(is_active=False)
    except Exception:
        pass


