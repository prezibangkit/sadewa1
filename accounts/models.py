from django.db import models
from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    ADMIN = 'Admin'
    PETUGAS = 'Petugas'
    UPU = 'UPU'
    TEKNISI = 'Teknisi'
    USER = 'User'
    VIEWER = 'Viewer'
    KITCHEN = 'Kitchen'
    PENJUAL = 'Penjual'
    TO = 'TO'

    ROLE_CHOICES = [
        (ADMIN, 'Admin'),
        (PETUGAS, 'Petugas'),
        (UPU, 'Unit Pengembangan Usaha (UPU)'),
        (TEKNISI, 'Teknisi'),
        (USER, 'User (Internal)'),
        (VIEWER, 'Viewer'),
        (KITCHEN, 'Kitchen'),
        (PENJUAL, 'Penjual'),
        (TO, 'Tour Operator (TO)'),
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
