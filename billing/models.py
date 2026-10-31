from django.db import models
from django.conf import settings
from django.utils import timezone
from decimal import Decimal
import uuid


class RoomTariff(models.Model):
    """
    Tarif sewa kamar (Executive, Standard, Extra Bed) sesuai PRD Bab 17.3, B9.
    Mata uang Rupiah disimpan sebagai DECIMAL(14,0).
    """
    executive = models.DecimalField(max_digits=14, decimal_places=0, default=350000, verbose_name="Tarif Executive (Rp)")
    standard = models.DecimalField(max_digits=14, decimal_places=0, default=250000, verbose_name="Tarif Standard (Rp)")
    extra_bed = models.DecimalField(max_digits=14, decimal_places=0, default=100000, verbose_name="Tarif Extra Bed (Rp)")
    effective_from = models.DateField(default=timezone.now, verbose_name="Berlaku Mulai")
    is_active = models.BooleanField(default=True, verbose_name="Aktif")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Tarif Sewa Kamar"
        verbose_name_plural = "Daftar Tarif Sewa Kamar"
        ordering = ['-effective_from', '-created_at']

    def __str__(self):
        return f"Tarif {self.effective_from.strftime('%d/%m/%Y')} (Exec: {self.executive:,}, Std: {self.standard:,})"


class InvoiceMeta(models.Model):
    """
    Metadata invoice dihitung dari data reservasi (check-in, tarif, tambahan)
    dengan status Lunas atau Belum Lunas (PRD F-IV-1, F-IV-2, B9).
    Penghapusan lunak (deleted_at) untuk fitur pulihkan.
    """
    PAID_LUNAS = 'Lunas'
    PAID_BELUM = 'Belum Lunas'
    PAID_CHOICES = [
        (PAID_LUNAS, 'Lunas'),
        (PAID_BELUM, 'Belum Lunas'),
    ]

    reservation = models.OneToOneField(
        'bookings.Reservation', on_delete=models.CASCADE, related_name='invoice_meta', verbose_name="Reservasi"
    )
    invoice_number = models.CharField(max_length=50, unique=True, verbose_name="Nomor Invoice")
    night_count = models.IntegerField(default=1, verbose_name="Jumlah Malam")
    room_rate = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Tarif Kamar per Malam")
    extra_bed_count = models.IntegerField(default=0, verbose_name="Jumlah Extra Bed")
    extra_bed_price = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Tarif Extra Bed")
    subtotal = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Subtotal")
    deposit = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Uang Muka / Deposit")
    total_due = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Total Tagihan")
    paid_status = models.CharField(max_length=20, choices=PAID_CHOICES, default=PAID_BELUM, verbose_name="Status Pembayaran")
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Lunas")
    notes = models.TextField(blank=True, verbose_name="Catatan Invoice")
    deleted_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Dihapus (Soft Delete)")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Metadata Invoice"
        verbose_name_plural = "Daftar Metadata Invoice"
        ordering = ['-created_at']

    def calculate_totals(self):
        """
        Hitung otomatis subtotal dan total due.
        """
        room_rate = Decimal(str(self.room_rate or 0))
        extra_price = Decimal(str(self.extra_bed_price or 0))
        deposit = Decimal(str(self.deposit or 0))
        nights = int(self.night_count or 1)
        extra_count = int(self.extra_bed_count or 0)
        room_total = room_rate * nights
        extra_total = extra_price * extra_count * nights
        self.subtotal = room_total + extra_total
        self.total_due = max(Decimal('0'), self.subtotal - deposit)

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = f"INV-{uuid.uuid4().hex[:8].upper()}"
        self.calculate_totals()
        if self.paid_status == self.PAID_LUNAS and not self.paid_at:
            self.paid_at = timezone.now()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.invoice_number} - {self.reservation.guest_name} ({self.paid_status})"


class InvoiceDocument(models.Model):
    invoice_meta = models.ForeignKey(InvoiceMeta, on_delete=models.CASCADE, related_name='documents')
    file = models.FileField(upload_to='invoices/pdf/', verbose_name="File PDF Invoice")
    generated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Dokumen Invoice"
        verbose_name_plural = "Dokumen Invoice"
        ordering = ['-created_at']
