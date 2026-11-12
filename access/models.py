from django.db import models
from django.conf import settings


class MenuPermission(models.Model):
    """
    Tingkat akses bawaan menu:
    0 = semua role
    1 = hanya Admin
    2 = Admin dan Petugas
    """
    role = models.CharField(max_length=50, verbose_name="Role")
    menu_key = models.CharField(max_length=50, verbose_name="Menu Key")
    level = models.IntegerField(default=0, verbose_name="Level Bawaan")
    custom_allowed = models.BooleanField(null=True, blank=True, verbose_name="Kustomisasi Izin (True=Buka, False=Tutup)")

    class Meta:
        verbose_name = "Hak Akses Menu"
        verbose_name_plural = "Hak Akses Menu"
        unique_together = ('role', 'menu_key')

    def __str__(self):
        return f"{self.role} - {self.menu_key} ({'Custom: ' + str(self.custom_allowed) if self.custom_allowed is not None else 'Default Level: ' + str(self.level)})"


class ActionPermission(models.Model):
    """
    Aksi tambah, ubah, hapus per menu per role.
    Aturan B17: Bawaan diizinkan dan HANYA bisa membatasi. Admin selalu penuh.
    """
    role = models.CharField(max_length=50, verbose_name="Role")
    menu_key = models.CharField(max_length=50, verbose_name="Menu Key")
    action = models.CharField(max_length=20, choices=[('add', 'Tambah'), ('edit', 'Ubah'), ('delete', 'Hapus')])
    allowed = models.BooleanField(default=True, verbose_name="Diizinkan")

    class Meta:
        verbose_name = "Hak Akses Aksi"
        verbose_name_plural = "Hak Akses Aksi"
        unique_together = ('role', 'menu_key', 'action')

    def __str__(self):
        return f"{self.role} - {self.menu_key} - {self.action}: {self.allowed}"


class DisplayAccess(models.Model):
    """
    Pengaturan akses tombol Display per role (F-DP-3).
    """
    role = models.CharField(max_length=20, unique=True, verbose_name="Role")
    can_open = models.BooleanField(default=False, verbose_name="Boleh Membuka Display")
    controls_own = models.BooleanField(default=False, verbose_name="Mengatur Display Sendiri")

    class Meta:
        verbose_name = "Akses Display"
        verbose_name_plural = "Akses Display"

    def __str__(self):
        return f"{self.role} (Buka: {self.can_open}, Mandiri: {self.controls_own})"


class FoodAccess(models.Model):
    """
    Matriks hak akses Menu Makanan (F-MK-1, Penjual & role lain).
    """
    role = models.CharField(max_length=20, verbose_name="Role")
    toolbar_key = models.CharField(max_length=50, verbose_name="Toolbar Key")
    allowed = models.BooleanField(default=True, verbose_name="Diizinkan")

    class Meta:
        verbose_name = "Akses Menu Makanan"
        verbose_name_plural = "Akses Menu Makanan"
        unique_together = ('role', 'toolbar_key')

    def __str__(self):
        return f"{self.role} - {self.toolbar_key}: {self.allowed}"
