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

    ROLE_CHOICES = [
        (ADMIN, 'Admin'),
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
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=VIEWER, verbose_name="Peran")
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


