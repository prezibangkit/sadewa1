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
    admin_fee = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Biaya Admin")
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

    @property
    def room_total(self):
        room_rate = Decimal(str(self.room_rate or 0))
        nights = int(self.night_count or 1)
        return room_rate * nights

    @property
    def extra_bed_total(self):
        extra_price = Decimal(str(self.extra_bed_price or 0))
        extra_count = int(self.extra_bed_count or 0)
        nights = int(self.night_count or 1)
        return extra_price * extra_count * nights

    def calculate_totals(self):
        """
        Hitung otomatis subtotal dan total due.
        """
        room_rate = Decimal(str(self.room_rate or 0))
        extra_count = max(0, int(self.extra_bed_count or 0))
        self.extra_bed_count = extra_count

        extra_price = Decimal(str(self.extra_bed_price or 0))
        if extra_count > 0 and extra_price <= 0:
            active_tariff = RoomTariff.objects.filter(is_active=True).first()
            extra_price = Decimal(str(active_tariff.extra_bed if active_tariff else 100000))
            self.extra_bed_price = extra_price

        deposit = max(Decimal('0'), Decimal(str(self.deposit or 0)))
        admin_fee = max(Decimal('0'), Decimal(str(self.admin_fee or 0)))
        self.deposit = deposit
        self.admin_fee = admin_fee

        nights = max(1, int(self.night_count or 1))
        room_total = room_rate * nights
        extra_total = extra_price * extra_count * nights
        self.subtotal = room_total + extra_total
        self.total_due = max(Decimal('0'), self.subtotal + admin_fee - deposit)

    def save(self, *args, **kwargs):
        if not self.invoice_number:
            self.invoice_number = f"INV-{uuid.uuid4().hex[:8].upper()}"
        self.calculate_totals()
        if self.paid_status == self.PAID_LUNAS and not self.paid_at:
            self.paid_at = timezone.now()
        elif self.paid_status == self.PAID_BELUM:
            self.paid_at = None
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


class InvoiceSetting(models.Model):
    """
    Pengaturan format resmi, rekening pembayaran, QR Code, dan tanda tangan invoice.
    Dikelola oleh Admin / Staf Keuangan SADEWA.
    """
    bank_name = models.CharField(max_length=100, blank=True, default="Bank Mandiri", verbose_name="Nama Bank")
    bank_account_number = models.CharField(max_length=100, blank=True, default="", verbose_name="Nomor Rekening")
    bank_account_name = models.CharField(max_length=150, blank=True, default="BP3 CURUG", verbose_name="Atas Nama Rekening")
    payment_instructions = models.TextField(
        blank=True,
        default="Pembayaran dapat ditransfer ke rekening resmi BP3 Curug atau melalui scan QRIS resmi. Tunjukkan bukti transfer saat Check-In.",
        verbose_name="Petunjuk / Catatan Pembayaran"
    )
    qr_code_image = models.ImageField(upload_to='invoices/settings/', null=True, blank=True, verbose_name="Gambar QR Code / QRIS")
    signature_image = models.ImageField(upload_to='invoices/settings/', null=True, blank=True, verbose_name="Berkas Gambar TTD")
    signature_data = models.TextField(blank=True, default="", verbose_name="Tanda Tangan Digital (Base64)")
    sign_title = models.CharField(max_length=150, default="Petugas Administrasi Asrama,", verbose_name="Tulisan Jabatan di Atas TTD")
    sign_name = models.CharField(max_length=150, default="BP3 CURUG", verbose_name="Tulisan di Atas Garis TTD (Nama)")
    sign_nip = models.CharField(max_length=50, blank=True, default="", verbose_name="NIP Penanda Tangan (di Bawah Garis)")
    sign_city = models.CharField(max_length=100, default="Tangerang", verbose_name="Kota / Lokasi Dokumen")
    show_signature = models.BooleanField(default=True, verbose_name="Tampilkan TTD")
    show_setting_button = models.BooleanField(default=True, verbose_name="Tampilkan Tombol Atur Rekening")
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Diperbarui Oleh")

    class Meta:
        verbose_name = "Pengaturan Format Invoice"
        verbose_name_plural = "Pengaturan Format Invoice"

    def __str__(self):
        return f"Pengaturan Invoice ({self.bank_name} - {self.bank_account_number})"

    @property
    def signature_url(self):
        """Kembalikan URL berkas gambar TTD jika ada, atau data base64."""
        if self.signature_image and hasattr(self.signature_image, 'url'):
            return self.signature_image.url
        if self.signature_data and self.signature_data.startswith('data:image'):
            return self.signature_data
        return None

    @classmethod
    def get_setting(cls):
        obj = cls.objects.first()
        if not obj:
            obj = cls.objects.create(
                bank_name="Bank Mandiri",
                bank_account_number="",
                bank_account_name="BP3 CURUG",
                payment_instructions="Pembayaran dapat ditransfer ke rekening resmi BP3 Curug atau melalui scan QRIS resmi. Tunjukkan bukti transfer saat Check-In.",
                sign_title="Petugas Administrasi Asrama,",
                sign_name="BP3 CURUG",
                sign_nip="",
                sign_city="Tangerang",
                show_signature=True,
                show_setting_button=True,
            )
        return obj
