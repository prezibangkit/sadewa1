from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from display.models import ChangeStamp


class AnalyticsSetting(models.Model):
    """
    Pengaturan Dashboard Analytics (Diagram Keseluruhan) sesuai PRD Bab 5 & 21.2.
    Aturan B15: Target okupansi 1-100%, rentang 3/6/12 bulan, hanya Admin yang boleh menyimpan.
    """
    RANGE_CHOICES = [
        (3, '3 Bulan'),
        (6, '6 Bulan'),
        (12, '12 Bulan'),
    ]

    target_occupancy = models.IntegerField(default=80, verbose_name="Target Okupansi (%)")
    target_revenue = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Target Pendapatan Bulan Ini (Rp)")
    trend_range = models.IntegerField(choices=RANGE_CHOICES, default=6, verbose_name="Rentang Tren (Bulan)")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan Analytics Diagram"
        verbose_name_plural = "Pengaturan Analytics Diagram"

    def clean(self):
        if not (1 <= self.target_occupancy <= 100):
            raise ValidationError({'target_occupancy': "Target okupansi harus antara 1% hingga 100%."})
        if self.target_revenue < 0:
            raise ValidationError({'target_revenue': "Target pendapatan tidak boleh bernilai negatif."})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)
        # Menaikkan versi komponen analytics untuk live Display (Bab 21.2)
        ChangeStamp.bump('analytics')

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(id=1)
        return obj

    def __str__(self):
        return f"Target Okupansi: {self.target_occupancy}%, Rentang: {self.trend_range} bln"
