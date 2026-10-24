from django.db import models
from django.conf import settings


class AuditLog(models.Model):
    """
    Log audit perubahan sistem (PRD Bab 17.6, 18).
    Mencatat siapa, kapan, aksi apa, dan rincian perubahan.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Pengguna")
    action = models.CharField(max_length=100, verbose_name="Aksi")
    target_model = models.CharField(max_length=100, verbose_name="Entitas / Model")
    target_id = models.CharField(max_length=100, blank=True, verbose_name="ID Sasaran")
    details = models.JSONField(default=dict, verbose_name="Rincian Nilai Lama dan Baru")
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name="Alamat IP")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Log Audit"
        verbose_name_plural = "Log Audit"
        ordering = ['-created_at']

    def __str__(self):
        user_name = self.user.username if self.user else "System/Guest"
        return f"[{self.created_at.strftime('%d/%m/%Y %H:%M')}] {user_name} - {self.action} on {self.target_model}"
