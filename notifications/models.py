from django.db import models


class NotificationLog(models.Model):
    target_wa = models.CharField(max_length=30, verbose_name="Nomor WhatsApp")
    message = models.TextField(verbose_name="Isi Pesan")
    status = models.CharField(max_length=30, default='Pending', verbose_name="Status Pengiriman")
    response_payload = models.TextField(blank=True, verbose_name="Respons Provider")
    booking_code = models.CharField(max_length=50, blank=True, verbose_name="Kode Terkait")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Log Notifikasi WhatsApp"
        verbose_name_plural = "Log Notifikasi WhatsApp"
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.target_wa} - {self.status} ({self.created_at.strftime('%d/%m/%Y %H:%M')})"
