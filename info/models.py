import os
import io
from PIL import Image as PILImage, ImageOps
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.files.base import ContentFile


def optimize_uploaded_image(photo_file, max_px=1600, quality=82):
    """
    Mengompresi dan mengecilkan ukuran file gambar secara otomatis:
    - Koreksi rotasi otomatis berdasarkan metadata EXIF kamera HP/ponsel
    - Konversi color space ke format RGB (dengan background putih jika transparan)
    - Resize proporsional jika dimensi piksel melebihi max_px (default 1600px)
    - Kompresi format JPEG berkualitas tinggi (quality=82, progressive=True, optimize=True)
    sehingga ukuran file yang diunggah turun drastis (~90-97%) dan database/penyimpanan tetap ringan.
    """
    if not photo_file:
        return photo_file

    try:
        if hasattr(photo_file, 'open'):
            photo_file.open('rb')
        content = photo_file.read()
        if hasattr(photo_file, 'seek'):
            photo_file.seek(0)
    except Exception:
        return photo_file

    if not content:
        return photo_file

    try:
        with PILImage.open(io.BytesIO(content)) as img:
            # 1. Koreksi orientasi EXIF (dari foto HP / kamera digital)
            try:
                img = ImageOps.exif_transpose(img)
            except Exception:
                pass

            # 2. Penanganan mode warna ke RGB
            if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
                bg = PILImage.new('RGB', img.size, (255, 255, 255))
                rgba = img.convert('RGBA')
                bg.paste(rgba, mask=rgba.split()[3])
                img = bg
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            # 3. Resize proporsional jika dimensi melebihi batas resolusi
            orig_w, orig_h = img.size
            if orig_w > max_px or orig_h > max_px:
                ratio = min(max_px / float(orig_w), max_px / float(orig_h))
                new_size = (max(1, int(orig_w * ratio)), max(1, int(orig_h * ratio)))
                resample_filter = getattr(PILImage, 'Resampling', PILImage).LANCZOS
                img = img.resize(new_size, resample_filter)

            # 4. Kompresi JPEG teroptimasi
            out_buf = io.BytesIO()
            img.save(out_buf, format='JPEG', quality=quality, optimize=True, progressive=True)
            compressed_bytes = out_buf.getvalue()

            orig_name = getattr(photo_file, 'name', '') or 'photo.jpg'
            base_name = os.path.splitext(os.path.basename(orig_name))[0]
            new_filename = f"{base_name}.jpg"

            return ContentFile(compressed_bytes, name=new_filename)
    except Exception:
        return photo_file


optimize_documentation_photo = optimize_uploaded_image


class Facility(models.Model):
    name = models.CharField(max_length=150, verbose_name="Nama Fasilitas")
    description = models.TextField(blank=True, verbose_name="Keterangan Fasilitas")
    photo = models.ImageField(upload_to='facilities/', null=True, blank=True, verbose_name="Foto Fasilitas")
    photo_width = models.PositiveIntegerField(default=0, verbose_name="Lebar Foto (px)")
    photo_height = models.PositiveIntegerField(default=220, verbose_name="Tinggi Foto (px)")
    photo_fit = models.CharField(max_length=20, default='cover', choices=[('cover', 'Cover (Proporsional)'), ('contain', 'Contain (Tampil Utuh)')], verbose_name="Kerapihan Foto")
    order = models.IntegerField(default=0, verbose_name="Urutan")

    class Meta:
        verbose_name = "Fasilitas Asrama"
        verbose_name_plural = "Daftar Fasilitas Asrama"
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if self.pk:
            try:
                old_instance = Facility.objects.filter(pk=self.pk).only('photo').first()
                if old_instance and old_instance.photo and (not self.photo or old_instance.photo.name != getattr(self.photo, 'name', '')):
                    old_instance.photo.delete(save=False)
            except Exception:
                pass

        if self.photo and not getattr(self.photo, '_committed', True):
            optimized = optimize_uploaded_image(self.photo)
            if optimized and hasattr(optimized, 'read'):
                new_filename = getattr(optimized, 'name', 'fasilitas.jpg')
                self.photo.save(new_filename, optimized, save=False)

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.photo:
            try:
                self.photo.delete(save=False)
            except Exception:
                pass
        super().delete(*args, **kwargs)


class Documentation(models.Model):
    title = models.CharField(max_length=150, verbose_name="Judul Dokumentasi")
    description = models.TextField(blank=True, verbose_name="Keterangan Kegiatan")
    photo = models.ImageField(upload_to='documentation/', null=True, blank=True, verbose_name="Foto Dokumentasi")
    photo_width = models.PositiveIntegerField(default=0, verbose_name="Lebar Foto (px)")
    photo_height = models.PositiveIntegerField(default=240, verbose_name="Tinggi Foto (px)")
    photo_fit = models.CharField(max_length=20, default='cover', choices=[('cover', 'Cover (Proporsional)'), ('contain', 'Contain (Tampil Utuh)')], verbose_name="Kerapihan Foto")
    order = models.IntegerField(default=0, verbose_name="Urutan")

    class Meta:
        verbose_name = "Dokumentasi Kegiatan"
        verbose_name_plural = "Daftar Dokumentasi Kegiatan"
        ordering = ['order', '-id']

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        # 1. Bersihkan foto lama jika ada penggantian foto
        if self.pk:
            try:
                old_instance = Documentation.objects.filter(pk=self.pk).only('photo').first()
                if old_instance and old_instance.photo and (not self.photo or old_instance.photo.name != getattr(self.photo, 'name', '')):
                    old_instance.photo.delete(save=False)
            except Exception:
                pass

        # 2. Otomatis perkecil ukuran file & kompresi foto baru yang diunggah
        if self.photo and not getattr(self.photo, '_committed', True):
            optimized = optimize_documentation_photo(self.photo)
            if optimized and hasattr(optimized, 'read'):
                new_filename = getattr(optimized, 'name', 'dokumentasi.jpg')
                self.photo.save(new_filename, optimized, save=False)

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.photo:
            try:
                self.photo.delete(save=False)
            except Exception:
                pass
        super().delete(*args, **kwargs)


class Document(models.Model):
    CATEGORY_CHOICES = [
        ('SOP & Regulasi', 'SOP & Regulasi'),
        ('Surat Keputusan (SK)', 'Surat Keputusan (SK)'),
        ('Panduan & Tata Tertib', 'Panduan & Tata Tertib'),
        ('Formulir & Template', 'Formulir & Template'),
        ('Umum', 'Dokumen Umum / Lain-lain'),
    ]

    title = models.CharField(max_length=150, verbose_name="Judul Dokumen / SOP")
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='SOP & Regulasi', verbose_name="Kategori Dokumen")
    description = models.TextField(blank=True, default='', verbose_name="Keterangan Dokumen")
    file = models.FileField(upload_to='documents/', null=True, blank=True, verbose_name="Berkas Dokumen")
    link_url = models.URLField(max_length=500, blank=True, default='', verbose_name="Tautan / Link Dokumen")
    file_size = models.CharField(max_length=30, blank=True, default='', verbose_name="Ukuran Berkas")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Dokumen Asrama"
        verbose_name_plural = "Daftar Dokumen Asrama"
        ordering = ['-uploaded_at']

    def __str__(self):
        return f"{self.title} ({self.category})"


class RoomItemType(models.Model):
    """
    Master Jenis Barang Inventaris Fasilitas & Perlengkapan Kamar Asrama.
    Dikelola oleh Admin untuk pilihan dropdown pada input inventaris kamar.
    """
    name = models.CharField(max_length=150, unique=True, verbose_name="Nama / Jenis Barang")
    default_condition = models.CharField(max_length=30, default='Baik', verbose_name="Kondisi Default")
    is_active = models.BooleanField(default=True, verbose_name="Aktif")
    order = models.IntegerField(default=0, verbose_name="Urutan")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Jenis Barang Inventaris Kamar"
        verbose_name_plural = "Daftar Jenis Barang Inventaris Kamar"
        ordering = ['order', 'name']

    def __str__(self):
        return self.name

    @classmethod
    def get_active_types(cls):
        """Mengambil semua jenis barang aktif, auto-seed default jika masih kosong."""
        types = cls.objects.filter(is_active=True).order_by('order', 'name')
        if not types.exists() and not cls.objects.exists():
            default_items = [
                'Kasur Single Bed',
                'Bantal & Sarung',
                'Guling & Sarung',
                'Sprei Kasur',
                'Selimut',
                'Lemari Pakaian 2 Pintu',
                'Meja Belajar',
                'Kursi Belajar',
                'AC (Air Conditioner)',
                'Remote AC',
                'Gantungan Baju (Hanger)',
                'Tempat Sampah Kamar',
                'Kaca / Cermin Dinding',
                'Kunci Pintu Kamar',
                'Lampu Penerangan Kamar',
                'Stop Kontak / Colokan Listrik',
                'Keset Kaki Kamar',
                'Tirai / Gorden Jendela',
            ]
            for idx, item_name in enumerate(default_items, start=1):
                cls.objects.create(name=item_name, order=idx)
            types = cls.objects.filter(is_active=True).order_by('order', 'name')
        return types


class InventoryItem(models.Model):
    item_name = models.CharField(max_length=150, verbose_name="Nama Barang / Inventaris")
    room = models.ForeignKey('rooms.Room', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="Lokasi Kamar")
    quantity = models.IntegerField(default=1, verbose_name="Jumlah")
    condition_percentage = models.IntegerField(default=100, verbose_name="Persentase Kondisi (%)")
    condition = models.CharField(max_length=30, default='Baik', verbose_name="Kondisi")
    notes = models.TextField(blank=True, verbose_name="Keterangan")
    created_at = models.DateTimeField(auto_now_add=True, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True, null=True, blank=True)

    class Meta:
        verbose_name = "Inventaris Asrama"
        verbose_name_plural = "Daftar Inventaris Asrama"
        ordering = ['item_name']

    @staticmethod
    def condition_from_percentage(pct):
        """
        Menentukan kategori kondisi barang berdasarkan persentase (0 - 100%):
        - 0 - 70 %  : Rusak
        - 71 - 80 % : Rusak Ringan
        - 81 - 100 %: Baik
        """
        try:
            p = int(float(pct))
        except (ValueError, TypeError):
            p = 100
        p = max(0, min(100, p))
        if p <= 70:
            return 'Rusak'
        elif p <= 80:
            return 'Rusak Ringan'
        return 'Baik'

    @staticmethod
    def indicator_from_percentage(pct):
        """
        Menentukan indikator persentase kondisi barang (0 - 100%):
        - 91 – 100% : Kondisi Prima / Sangat Baik
        - 81 – 90%  : Kondisi Baik / Layak Pakai
        - 71 – 80%  : Rusak Ringan / Perlu Perawatan
        - 0 – 70%   : Rusak / Prioritas Perbaikan & Ganti
        """
        try:
            p = int(float(pct))
        except (ValueError, TypeError):
            p = 100
        p = max(0, min(100, p))
        if p <= 70:
            return 'Rusak / Prioritas Perbaikan & Ganti'
        elif p <= 80:
            return 'Rusak Ringan / Perlu Perawatan'
        elif p <= 90:
            return 'Kondisi Baik / Layak Pakai'
        return 'Kondisi Prima / Sangat Baik'

    @property
    def condition_indicator(self):
        return self.indicator_from_percentage(self.condition_percentage)

    @staticmethod
    def default_percentage_from_condition(cond):
        """
        Menentukan nilai persentase bawaan berdasarkan teks kondisi jika persentase belum diisi.
        """
        c = (cond or '').strip()
        if c in ('Kondisi Baik / Layak Pakai', 'Layak Pakai'):
            return 85
        elif c in ('Rusak Ringan', 'Rusak Ringan / Perlu Perawatan'):
            return 75
        elif c in ('Rusak', 'Rusak Berat', 'Rusak / Prioritas Perbaikan & Ganti'):
            return 50
        return 100

    def save(self, *args, **kwargs):
        if self.condition_percentage is None:
            self.condition_percentage = self.default_percentage_from_condition(self.condition)
        else:
            try:
                self.condition_percentage = max(0, min(100, int(float(self.condition_percentage))))
            except (ValueError, TypeError):
                self.condition_percentage = 100
            if self.pk is None and self.condition_percentage == 100 and self.condition in ('Rusak Ringan', 'Rusak', 'Rusak Berat'):
                self.condition_percentage = self.default_percentage_from_condition(self.condition)

        self.condition = self.condition_from_percentage(self.condition_percentage)
        super().save(*args, **kwargs)

    def __str__(self):
        lokasi = self.room.key if self.room else "Gudang Umum"
        return f"{self.item_name} ({self.quantity} unit @ {lokasi} - {self.condition_percentage}% {self.condition})"


class HouseholdItem(models.Model):
    """
    Master Barang Rumah Tangga (Perlengkapan & Bahan Habis Pakai Asrama):
    - Dilacak stok masuk, keluar, stok aktual, stok menipis, dan stok habis.
    """
    CATEGORY_CHOICES = [
        ('Kebersihan', 'Peralatan & Sabun Kebersihan'),
        ('Linen', 'Linen, Sprei, Selimut & Handuk'),
        ('Amenities', 'Amenities & Perlengkapan Kamar'),
        ('Dapur', 'Perlengkapan Makan & Minum'),
        ('ATK', 'Alat Tulis Kantor & Kebutuhan Staf'),
        ('Lainnya', 'Lain-lain / Perlengkapan Umum'),
    ]

    UNIT_CHOICES = [
        ('pcs', 'pcs'),
        ('dus', 'dus'),
        ('pack', 'pack'),
    ]

    name = models.CharField(max_length=150, unique=True, verbose_name="Nama Barang")
    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default='Kebersihan', verbose_name="Kategori")
    unit = models.CharField(max_length=30, choices=UNIT_CHOICES, default='pcs', verbose_name="Satuan (pcs, dus, pack)")
    min_stock = models.PositiveIntegerField(default=5, verbose_name="Batas Minimal Stok (Ambang Menipis)")
    description = models.TextField(blank=True, default='', verbose_name="Keterangan / Spesifikasi")
    photo = models.ImageField(upload_to='household/', null=True, blank=True, verbose_name="Foto Barang")
    stock_adjustment = models.IntegerField(default=0, verbose_name="Penyesuaian Stok Permanen")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Barang Rumah Tangga"
        verbose_name_plural = "Daftar Barang Rumah Tangga"
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.unit})"

    def save(self, *args, **kwargs):
        # Bersihkan foto lama jika ada penggantian atau penghapusan foto
        if self.pk:
            try:
                old_instance = HouseholdItem.objects.filter(pk=self.pk).only('photo').first()
                if old_instance and old_instance.photo and (not self.photo or old_instance.photo.name != getattr(self.photo, 'name', '')):
                    old_instance.photo.delete(save=False)
            except Exception:
                pass

        # Kompresi otomatis gambar produk baru agar katalog marketplace ringan & cepat
        if self.photo and not getattr(self.photo, '_committed', True):
            optimized = optimize_uploaded_image(self.photo, max_px=900, quality=82)
            if optimized and hasattr(optimized, 'read'):
                new_filename = getattr(optimized, 'name', 'household_item.jpg')
                self.photo.save(new_filename, optimized, save=False)

        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.photo:
            try:
                self.photo.delete(save=False)
            except Exception:
                pass
        super().delete(*args, **kwargs)

    @property
    def total_in(self):
        val = self.incoming_records.aggregate(total=models.Sum('quantity'))['total']
        return val or 0

    @property
    def total_out(self):
        val = self.outgoing_records.aggregate(total=models.Sum('quantity'))['total']
        return val or 0

    @property
    def current_stock(self):
        return self.total_in - self.total_out + (self.stock_adjustment or 0)

    @property
    def stock_status(self):
        stock = self.current_stock
        if stock <= 0:
            return 'Habis'
        elif stock <= self.min_stock:
            return 'Menipis'
        else:
            return 'Aman'


class HouseholdStockIn(models.Model):
    """
    Catatan Barang Rumah Tangga Masuk (Restock Barang)
    """
    item = models.ForeignKey(
        HouseholdItem,
        on_delete=models.CASCADE,
        related_name='incoming_records',
        verbose_name="Nama Barang"
    )
    quantity = models.PositiveIntegerField(verbose_name="Jumlah Masuk")
    date = models.DateField(default=timezone.now, verbose_name="Tanggal Masuk")
    source_origin = models.CharField(max_length=150, blank=True, default='', verbose_name="Sumber / Vendor / Asal Pengadaan")
    notes = models.TextField(blank=True, default='', verbose_name="Keterangan")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Petugas Pencatat"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Barang Rumah Tangga Masuk"
        verbose_name_plural = "Daftar Barang Masuk"
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"Masuk: {self.item.name} (+{self.quantity} {self.item.unit}) - {self.date}"


class HouseholdStockOut(models.Model):
    """
    Form & Catatan Pengambilan Barang Keluar (Barang Rumah Tangga)
    - Barang keluar HARUS sesuai nama barang masuk (dropdown dari HouseholdItem)
    - Menyertakan nama pengambil barang, jumlah barang, dan alokasi
    """
    item = models.ForeignKey(
        HouseholdItem,
        on_delete=models.PROTECT,
        related_name='outgoing_records',
        verbose_name="Nama Barang"
    )
    quantity = models.PositiveIntegerField(verbose_name="Jumlah Barang Keluar")
    date = models.DateField(default=timezone.now, verbose_name="Tanggal Pengambilan")
    allocation = models.CharField(max_length=150, verbose_name="Alokasi / Penempatan")
    recipient_name = models.CharField(max_length=150, verbose_name="Nama Pengambil Barang")
    notes = models.TextField(blank=True, default='', verbose_name="Keterangan / Keperluan")
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name="Petugas Pencatat"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Pengambilan Barang Rumah Tangga"
        verbose_name_plural = "Daftar Pengambilan Barang"
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"Keluar: {self.item.name} (-{self.quantity} {self.item.unit}) untuk {self.allocation} oleh {self.recipient_name}"


class HouseholdReportSetting(models.Model):
    """
    Pengaturan Pengesahan (Jabatan, Nama Kepala Unit, NIP, & TTD) untuk
    Export PDF / Excel Laporan Inventaris Barang Rumah Tangga.
    """
    head_title = models.CharField(
        max_length=150,
        default='Kepala Unit Asrama',
        verbose_name="Jabatan Penandatangan"
    )
    head_name = models.CharField(
        max_length=150,
        default='ADE SUGANDI',
        verbose_name="Nama Kepala Unit"
    )
    head_nip = models.CharField(
        max_length=80,
        blank=True,
        default='',
        verbose_name="NIP"
    )
    signature_image = models.ImageField(
        upload_to='household/signatures/',
        null=True,
        blank=True,
        verbose_name="Berkas Gambar TTD"
    )
    signature_data = models.TextField(
        blank=True,
        default='',
        verbose_name="Tanda Tangan Digital (Base64)"
    )
    use_default_signature = models.BooleanField(
        default=True,
        verbose_name="Gunakan TTD Resmi Default jika Belum Upload"
    )
    show_card_katalog = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Kartu Katalog Barang"
    )
    show_card_stok_aktual = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Kartu Stok Aktual"
    )
    show_card_stok_menipis = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Kartu Stok Menipis"
    )
    show_card_stok_habis = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Kartu Stok Habis"
    )
    show_marketplace_banner = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Baner Katalog Input & Pengambilan"
    )
    show_export_buttons = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Tombol Export PDF & Excel"
    )
    show_stock_out_button = models.BooleanField(
        default=True,
        verbose_name="Tampilkan Tombol Form Pengambilan Barang"
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan TTD & Tampilan Barang Rumah Tangga"
        verbose_name_plural = "Pengaturan TTD & Tampilan Barang Rumah Tangga"

    def __str__(self):
        return f"{self.head_title} - {self.head_name}"

    @property
    def visible_kpi_card_count(self):
        return sum([
            1 if self.show_card_katalog else 0,
            1 if self.show_card_stok_aktual else 0,
            1 if self.show_card_stok_menipis else 0,
            1 if self.show_card_stok_habis else 0,
        ])

    @property
    def has_any_kpi_card(self):
        return self.visible_kpi_card_count > 0

    @property
    def hidden_display_count(self):
        return sum([
            0 if self.show_card_katalog else 1,
            0 if self.show_card_stok_aktual else 1,
            0 if self.show_card_stok_menipis else 1,
            0 if self.show_card_stok_habis else 1,
            0 if self.show_marketplace_banner else 1,
            0 if self.show_export_buttons else 1,
            0 if self.show_stock_out_button else 1,
        ])

    @classmethod
    def get_solo(cls):
        obj = cls.objects.first()
        if obj is None:
            obj = cls.objects.create(
                head_title='Kepala Unit Asrama',
                head_name='ADE SUGANDI',
                head_nip='',
                use_default_signature=True,
            )
        return obj

    def save(self, *args, **kwargs):
        if self.pk:
            try:
                old = HouseholdReportSetting.objects.filter(pk=self.pk).only('signature_image').first()
                if old and old.signature_image and (
                    not self.signature_image or old.signature_image.name != getattr(self.signature_image, 'name', '')
                ):
                    old.signature_image.delete(save=False)
            except Exception:
                pass
        super().save(*args, **kwargs)

    @property
    def formatted_nip(self):
        nip = (self.head_nip or '').strip()
        if not nip or nip == '-':
            return 'NIP. -'
        if nip.upper().startswith('NIP'):
            return nip
        return f'NIP. {nip}'

    @staticmethod
    def get_default_signature_path():
        candidates = [
            os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama_transparent.png'),
            os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama_transparent.png'),
            os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama.png'),
            os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
        ]
        for path in candidates:
            if os.path.exists(path):
                return path
        return None

    @property
    def signature_preview_url(self):
        if self.signature_image:
            try:
                return self.signature_image.url
            except Exception:
                pass
        if self.signature_data and self.signature_data.startswith('data:image'):
            return self.signature_data
        if self.use_default_signature:
            default_path = self.get_default_signature_path()
            if default_path:
                basename = os.path.basename(default_path)
                return f'/static/image/{basename}'
        return ''

    def get_signature_png_bytes(self):
        """Kembalikan raw bytes PNG untuk disisipkan ke PDF (ReportLab) maupun Excel (OpenPyXL)."""
        import base64
        from PIL import Image as PILImage

        raw_bytes = None
        if self.signature_image:
            try:
                with self.signature_image.open('rb') as f:
                    raw_bytes = f.read()
            except Exception:
                raw_bytes = None

        if not raw_bytes and self.signature_data and self.signature_data.startswith('data:image'):
            try:
                _header, b64_part = self.signature_data.split(',', 1)
                raw_bytes = base64.b64decode(b64_part)
            except Exception:
                raw_bytes = None

        if not raw_bytes and self.use_default_signature:
            default_path = self.get_default_signature_path()
            if default_path and os.path.exists(default_path):
                try:
                    with open(default_path, 'rb') as f:
                        raw_bytes = f.read()
                except Exception:
                    raw_bytes = None

        if not raw_bytes:
            return None

        # Normalisasi ke PNG bersih (mendukung transparansi & aman untuk ReportLab + OpenPyXL)
        try:
            img = PILImage.open(io.BytesIO(raw_bytes))
            if img.mode not in ('RGBA', 'RGB'):
                img = img.convert('RGBA')
            out = io.BytesIO()
            img.save(out, format='PNG')
            return out.getvalue()
        except Exception:
            return raw_bytes


class OvertimeReport(models.Model):
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Petugas")
    date = models.DateField(default=timezone.now, verbose_name="Tanggal Lembur")
    hours = models.DecimalField(max_digits=4, decimal_places=1, verbose_name="Durasi (Jam)")
    reason = models.TextField(verbose_name="Alasan / Pekerjaan Lembur")
    status = models.CharField(max_length=20, default='Menunggu', choices=[('Menunggu', 'Menunggu'), ('Disetujui', 'Disetujui'), ('Ditolak', 'Ditolak')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Laporan Lembur"
        verbose_name_plural = "Daftar Laporan Lembur"
        ordering = ['-date']


class NeedReport(models.Model):
    officer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, verbose_name="Petugas Pengusul")
    item_name = models.CharField(max_length=150, verbose_name="Nama Barang / Kebutuhan")
    quantity = models.IntegerField(default=1, verbose_name="Jumlah")
    reason = models.TextField(verbose_name="Alasan Kebutuhan")
    urgency = models.CharField(max_length=20, default='Biasa', choices=[('Biasa', 'Biasa'), ('Penting', 'Penting'), ('Darurat', 'Darurat')])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Laporan Kebutuhan"
        verbose_name_plural = "Daftar Laporan Kebutuhan"
        ordering = ['-created_at']



class ItemLoan(models.Model):
    """
    Data Peminjaman Barang Asrama BP3 Curug:
    - Data Barang (Mendukung Banyak Barang / Multi-Item): Nama Barang, Jumlah Barang, Serial Number (opsional)
    - Data Peminjam: Nama Peminjam, NIK, Unit Kerja, No HP/WA
    - Rincian Peminjaman: Tanggal Pinjam, Tanggal Kembali, Waktu Pinjam, Waktu Kembali, Tujuan Peminjaman
    - Agreement, Ketentuan & Persyaratan Peminjaman (4 poin)
    - Tanda Tangan Mengetahui Kepala Unit Asrama (ADE SUGANDI) & Tanda Tangan Peminjam
    """
    STATUS_CHOICES = [
        ('Dipinjam', 'Dipinjam'),
        ('Dikembalikan', 'Dikembalikan'),
        ('Terlambat', 'Terlambat'),
    ]

    AGREEMENT_CLAUSES = [
        "Peminjam bertanggung jawab penuh atas kebersihan, keamanan, dan keutuhan barang selama masa peminjaman.",
        "Barang hanya digunakan sesuai peruntukan yang tertulis pada formulir ini.",
        "Kerusakan atau kehilangan barang akibat kelalaian peminjam wajib diperbaiki atau diganti dengan barang bertipe sama/senilai.",
        "Barang harus dikembalikan tepat waktu. Keterlambatan pengembalian tanpa konfirmasi dapat dikenakan sanksi/pembatasan peminjaman berikutnya.",
    ]

    # Data Barang (Ringkasan & Multi-Barang)
    item_name = models.CharField(max_length=500, verbose_name="Nama Barang")
    quantity = models.PositiveIntegerField(default=1, verbose_name="Total Jumlah Barang")
    serial_number = models.CharField(max_length=300, blank=True, default='', verbose_name="Serial Number (Opsional)")
    items_json = models.JSONField(default=list, blank=True, verbose_name="Rincian Daftar Barang (Multi-Item)")

    # Data Peminjam
    borrower_name = models.CharField(max_length=150, verbose_name="Nama Peminjam")
    nik = models.CharField(max_length=50, verbose_name="NIK")
    work_unit = models.CharField(max_length=150, verbose_name="Unit Kerja")
    phone_wa = models.CharField(max_length=50, verbose_name="No HP/WA")

    # Rincian Peminjaman
    borrow_date = models.DateField(default=timezone.now, verbose_name="Tanggal Pinjam")
    return_date = models.DateField(verbose_name="Tanggal Kembali")
    borrow_time = models.TimeField(verbose_name="Waktu Pinjam")
    return_time = models.TimeField(verbose_name="Waktu Kembali")
    purpose = models.TextField(verbose_name="Tujuan Peminjaman")

    # Agreement & Status
    agreement_accepted = models.BooleanField(default=True, verbose_name="Menyetujui Ketentuan & Persyaratan")
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='Dipinjam', verbose_name="Status Peminjaman")
    actual_returned_at = models.DateTimeField(null=True, blank=True, verbose_name="Waktu Dikembalikan Aktual")
    return_condition = models.CharField(max_length=100, blank=True, default='Baik & Lengkap', verbose_name="Kondisi Barang Saat Dikembalikan")
    return_notes = models.TextField(blank=True, default='', verbose_name="Catatan Pengembalian")
    return_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Pengembalian (Base64)")
    notes = models.TextField(blank=True, default='', verbose_name="Catatan Tambahan")

    # Tanda Tangan
    borrower_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Peminjam (Base64)")
    head_unit_name = models.CharField(max_length=150, default='ADE SUGANDI', verbose_name="Nama Kepala Unit Asrama")
    show_head_signature = models.BooleanField(default=True, verbose_name="Tampilkan TTD Kepala Unit Asrama")
    head_unit_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Kepala Unit Asrama (Base64)")

    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='recorded_item_loans',
        verbose_name="Petugas Pencatat"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Peminjaman Barang Asrama"
        verbose_name_plural = "Daftar Peminjaman Barang Asrama"
        ordering = ['-borrow_date', '-borrow_time', '-id']

    def __str__(self):
        return f"{self.item_name} ({self.quantity}) - {self.borrower_name} ({self.borrow_date})"

    def save(self, *args, **kwargs):
        if self.items_json and isinstance(self.items_json, list):
            cleaned = []
            for it in self.items_json:
                if not isinstance(it, dict):
                    continue
                nm = str(it.get('item_name', '')).strip()
                if not nm:
                    continue
                try:
                    qty = max(1, int(it.get('quantity', 1) or 1))
                except (ValueError, TypeError):
                    qty = 1
                sn = str(it.get('serial_number', '')).strip()
                ret = bool(it.get('returned', False))
                ret_at = str(it.get('returned_at', '')).strip()
                cleaned.append({'item_name': nm, 'quantity': qty, 'serial_number': sn, 'returned': ret, 'returned_at': ret_at})
            if cleaned:
                self.items_json = cleaned
                self.item_name = ", ".join(c['item_name'] for c in cleaned)[:500]
                self.quantity = sum(c['quantity'] for c in cleaned)
                sns = [c['serial_number'] for c in cleaned if c['serial_number']]
                self.serial_number = ", ".join(sns)[:300]
        elif self.item_name:
            self.items_json = [{
                'item_name': str(self.item_name).strip(),
                'quantity': max(1, int(self.quantity or 1)),
                'serial_number': str(self.serial_number or '').strip(),
            }]
        super().save(*args, **kwargs)

    @property
    def items_list(self):
        if self.items_json and isinstance(self.items_json, list):
            res = []
            for it in self.items_json:
                if isinstance(it, dict) and str(it.get('item_name', '')).strip():
                    try:
                        qty = max(1, int(it.get('quantity', 1) or 1))
                    except (ValueError, TypeError):
                        qty = 1
                    res.append({
                        'item_name': str(it.get('item_name', '')).strip(),
                        'quantity': qty,
                        'serial_number': str(it.get('serial_number', '')).strip(),
                        'returned': bool(it.get('returned', self.status == 'Dikembalikan')),
                        'returned_at': str(it.get('returned_at', '')).strip(),
                    })
            if res:
                return res
        return [{
            'item_name': self.item_name,
            'quantity': self.quantity,
            'serial_number': self.serial_number or '',
        }]

    @property
    def items_json_str(self):
        import json
        return json.dumps(self.items_list)

    @property
    def loan_code(self):
        date_part = self.borrow_date.strftime('%Y%m') if hasattr(self.borrow_date, 'strftime') else '000000'
        pk_part = f"{self.pk:04d}" if self.pk else "BARU"
        return f"BA-PJM/{date_part}/{pk_part}"

    @property
    def is_overdue(self):
        if self.status == 'Dikembalikan':
            return False
        today = timezone.localdate()
        if self.return_date and self.return_date < today:
            return True
        if self.return_date == today and self.return_time:
            now_time = timezone.localtime().time()
            if self.return_time < now_time:
                return True
        return False

    @property
    def effective_status(self):
        if self.status == 'Dikembalikan':
            return 'Dikembalikan'
        if self.status == 'Terlambat' or self.is_overdue:
            return 'Terlambat'
        return 'Dipinjam'


class ItemHandover(models.Model):
    """
    Berita Acara Serah Terima Barang Asrama (BAST):
    - Nomor Dokumen / BAST
    - Tanggal & Waktu Serah Terima
    - Pihak yang Menyerahkan (Petugas Asrama) beserta Tanda Tangan langsung
    - Pihak Penerima Barang (Nama Penerima, Instansi/Unit Kerja, No HP) beserta Tanda Tangan langsung
    - Daftar Rincian Barang yang Diserahterimakan (Multi-Item):
      Nama Barang, Jumlah Barang, Satuan, Kondisi, Keterangan
    - Pengesahan Mengetahui Kepala Unit Asrama (ADE SUGANDI)
    - Output dokumen: PDF & Excel
    """
    code = models.CharField(max_length=50, unique=True, blank=True, verbose_name="Nomor BAST")
    handover_date = models.DateField(default=timezone.now, verbose_name="Tanggal Serah Terima")
    handover_time = models.TimeField(default=timezone.now, verbose_name="Waktu Serah Terima")
    location = models.CharField(max_length=200, default='Asrama BP3 Curug', verbose_name="Lokasi / Tempat")

    # Pihak Yang Menyerahkan (Pihak Pertama)
    giver_name = models.CharField(max_length=150, verbose_name="Nama Yang Menyerahkan")
    giver_nip = models.CharField(max_length=50, blank=True, default='', verbose_name="NIP Yang Menyerahkan")
    giver_position = models.CharField(max_length=150, default='Petugas Asrama', blank=True, verbose_name="Jabatan / Unit Kerja Penyerah")
    giver_phone = models.CharField(max_length=50, blank=True, default='', verbose_name="No HP / WA Penyerah")
    giver_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Penyerah (Base64)")

    # Pihak Penerima Barang (Pihak Kedua)
    receiver_name = models.CharField(max_length=150, verbose_name="Nama Penerima Barang")
    receiver_nip = models.CharField(max_length=50, blank=True, default='', verbose_name="NIP Penerima Barang")
    receiver_position = models.CharField(max_length=150, blank=True, default='', verbose_name="Jabatan Penerima")
    receiver_institution = models.CharField(max_length=150, blank=True, default='', verbose_name="Instansi / Unit Kerja Penerima")
    receiver_phone = models.CharField(max_length=50, blank=True, default='', verbose_name="No HP / WA Penerima")
    receiver_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Penerima Barang (Base64)")

    # Rincian Daftar Barang (JSON Multi-Item)
    # Struktur per elemen: {'item_name': '...', 'quantity': 1, 'unit': 'Unit', 'condition': 'Baik', 'notes': '...'}
    items_json = models.JSONField(default=list, blank=True, verbose_name="Daftar Rincian Barang")

    # Kolom ringkasan untuk pencarian dan tampilan cepat
    item_summary = models.CharField(max_length=500, blank=True, default='', verbose_name="Ringkasan Nama Barang")
    total_items = models.PositiveIntegerField(default=1, verbose_name="Total Kuantitas Barang")

    # Catatan / Keperluan
    purpose = models.TextField(blank=True, default='', verbose_name="Tujuan / Keperluan Serah Terima")
    notes = models.TextField(blank=True, default='', verbose_name="Keterangan / Catatan Tambahan")

    # Mengetahui Kepala Unit Asrama (ADE SUGANDI)
    head_unit_name = models.CharField(max_length=150, default='ADE SUGANDI', verbose_name="Nama Kepala Unit Asrama")
    head_unit_title = models.CharField(max_length=150, default='Kepala Unit Asrama', verbose_name="Jabatan Kepala Unit")
    head_unit_subtext = models.CharField(max_length=150, default='', blank=True, verbose_name="NIP ADE SUGANDI (Manual)")
    head_signature_type = models.CharField(
        max_length=30,
        default='official',
        choices=[
            ('official', 'Tanda Tangan Resmi Scan'),
            ('direct', 'Tanda Tangan Langsung'),
            ('none', 'Tanpa Tanda Tangan'),
        ],
        verbose_name="Jenis Tanda Tangan Kepala Unit"
    )
    head_unit_signature = models.TextField(blank=True, default='', verbose_name="Tanda Tangan Kepala Unit Asrama (Base64)")
    show_head_signature = models.BooleanField(default=True, verbose_name="Tampilkan TTD Kepala Unit Asrama")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='recorded_item_handovers',
        verbose_name="Petugas Pembuat"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Serah Terima Barang Asrama"
        verbose_name_plural = "Daftar Serah Terima Barang Asrama"
        ordering = ['-handover_date', '-handover_time', '-id']

    def __str__(self):
        return f"{self.code or 'BAST'} - {self.item_summary or 'Barang'} -> {self.receiver_name} ({self.handover_date})"

    def save(self, *args, **kwargs):
        # Bersihkan & rangkum items_json
        if self.items_json and isinstance(self.items_json, list):
            cleaned = []
            names = []
            total_qty = 0
            for idx, it in enumerate(self.items_json):
                if not isinstance(it, dict):
                    continue
                nm = str(it.get('item_name', '')).strip()
                if not nm:
                    continue
                try:
                    qty = int(it.get('quantity', 1))
                except (ValueError, TypeError):
                    qty = 1
                unit = str(it.get('unit', 'Unit')).strip() or 'Unit'
                cond = str(it.get('condition', 'Baik')).strip() or 'Baik'
                ket = str(it.get('notes', '')).strip()
                cleaned.append({
                    'index': idx + 1,
                    'item_name': nm,
                    'quantity': qty,
                    'unit': unit,
                    'condition': cond,
                    'notes': ket,
                })
                names.append(f"{nm} ({qty} {unit})")
                total_qty += qty
            self.items_json = cleaned
            if names:
                self.item_summary = ", ".join(names[:3]) + ("..." if len(names) > 3 else "")
                self.total_items = total_qty

        super().save(*args, **kwargs)

        # Buat nomor BAST otomatis jika belum ada
        if not self.code:
            date_part = self.handover_date.strftime('%Y%m%d') if hasattr(self.handover_date, 'strftime') else timezone.now().strftime('%Y%m%d')
            self.code = f"BAST-{date_part}-{self.pk:04d}"
            ItemHandover.objects.filter(pk=self.pk).update(code=self.code)

    @property
    def items_list(self):
        if self.items_json and isinstance(self.items_json, list):
            res = []
            for it in self.items_json:
                if isinstance(it, dict) and it.get('item_name'):
                    res.append(it)
            if res:
                return res
        return [{
            'index': 1,
            'item_name': self.item_summary or 'Barang Asrama',
            'quantity': self.total_items or 1,
            'unit': 'Unit',
            'condition': 'Baik',
            'notes': '',
        }]


class NotaDinasSetting(models.Model):
    """
    Pengaturan bawaan & template terakhir Nota Dinas (NODIN) Unit Asrama:
    - Pola penomoran otomatis (mis. ND.{seq:03d}/UA/{roman_month}/{year})
    - Nilai default & template terakhir yang diubah (Judul, Label, Kepada, Dari, Perihal,
      Pembuka, Tabel, Penutup, Tempat Surat Terbit, Jabatan/Nama/NIP & TTD Kepala Unit,
      posisi/ukuran Logo Kop & TTD, serta Tembusan)
    - Logo Kop kustom opsional (fallback ke static/image/logo_unit_asrama.png)
    """
    number_pattern = models.CharField(
        max_length=150,
        default='ND.{seq:03d}/UA/{roman_month}/{year}',
        verbose_name="Pola Nomor NODIN"
    )
    default_kop_logo = models.TextField(blank=True, default='', verbose_name="Logo Kop Bawaan (Base64)")
    default_show_kop_logo = models.BooleanField(default=True, verbose_name="Tampilkan Logo Kop (Default)")
    default_kop_logo_width = models.PositiveIntegerField(default=380, verbose_name="Lebar Logo Kop Default (px)")
    default_kop_logo_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal Logo Kop Default (px)")
    default_kop_logo_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal Logo Kop Default (px)")

    default_letter_title = models.CharField(
        max_length=150,
        blank=True,
        default='N  O  T  A    –    D  I  N  A  S',
        verbose_name="Judul Surat (Default)"
    )
    default_nomor_label = models.CharField(
        max_length=50,
        blank=True,
        default='Nomor',
        verbose_name="Label Nomor (Default)"
    )
    default_kepada_label = models.CharField(
        max_length=80,
        blank=True,
        default='Kepada Yth.',
        verbose_name="Label Kepada (Default)"
    )
    default_kepada = models.CharField(
        max_length=255,
        default='Kepala Seksi Sarana dan Prasarana BP3 Curug',
        verbose_name="Kepada Yth. (Default)"
    )
    default_dari_label = models.CharField(
        max_length=80,
        blank=True,
        default='Dari',
        verbose_name="Label Dari (Default)"
    )
    default_dari = models.CharField(
        max_length=255,
        default='Kepala Unit Asrama, Kelas, & Tata Boga',
        verbose_name="Dari (Default)"
    )
    default_perihal_label = models.CharField(
        max_length=80,
        blank=True,
        default='Perihal',
        verbose_name="Label Perihal (Default)"
    )
    default_perihal = models.CharField(
        max_length=255,
        blank=True,
        default='Laporan Kebutuhan',
        verbose_name="Perihal (Default)"
    )
    default_opening_text = models.TextField(
        blank=True,
        default='Dalam rangka mendukung lancarnya pelaksanaan diklat, adapun kebutuhan Asrama yang harus segera dipenuhi sebagai berikut:',
        verbose_name="Kalimat Pembuka (Default)"
    )
    default_table_headers = models.JSONField(default=list, blank=True, verbose_name="Header Kolom Tabel (Default)")
    default_table_rows = models.JSONField(default=list, blank=True, verbose_name="Baris Data Tabel (Default)")
    default_closing_text = models.TextField(
        blank=True,
        default='Terimakasih atas bantuan dan dukungannya.',
        verbose_name="Kalimat Penutup (Default)"
    )
    default_letter_place = models.CharField(
        max_length=100,
        blank=True,
        default='Curug',
        verbose_name="Tempat Surat Terbit (Default)"
    )
    default_head_title = models.CharField(
        max_length=150,
        default='Kanit Asrama',
        verbose_name="Jabatan Kepala Unit (Default)"
    )
    default_head_name = models.CharField(
        max_length=150,
        default='ADE SUGANDI, S.Ap',
        verbose_name="Nama Kepala Unit (Default)"
    )
    default_head_nip = models.CharField(
        max_length=100,
        default='NIP. 197112021991031001',
        verbose_name="NIP Kepala Unit (Default)"
    )
    default_head_signature_type = models.CharField(
        max_length=20,
        default='official',
        choices=[
            ('official', 'TTD Resmi Tersimpan'),
            ('direct', 'Tanda Tangan Langsung'),
            ('upload', 'Unggah Gambar TTD'),
            ('none', 'Tanpa Tanda Tangan'),
        ],
        verbose_name="Jenis TTD Default"
    )
    default_head_signature = models.TextField(blank=True, default='', verbose_name="TTD Kepala Unit Default (Base64)")
    default_template_signature = models.TextField(blank=True, default='', verbose_name="TTD Template Terakhir (Base64)")
    default_sig_width = models.PositiveIntegerField(default=165, verbose_name="Lebar TTD Default (px)")
    default_sig_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal TTD Default (px)")
    default_sig_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal TTD Default (px)")
    default_sign_block_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal Blok TTD Default (px)")
    default_sign_block_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal Blok TTD Default (px)")
    default_tembusan_label = models.CharField(
        max_length=80,
        blank=True,
        default='Tembusan  :',
        verbose_name="Label Tembusan (Default)"
    )
    default_tembusan = models.TextField(
        blank=True,
        default='Yth. Pejabat Pembuat Komitmen BP3 Curug',
        verbose_name="Tembusan (Default)"
    )
    default_tembusan_width = models.PositiveIntegerField(default=420, verbose_name="Lebar Kolom Tembusan Default (px)")
    default_tembusan_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal Tembusan Default (px)")
    default_tembusan_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal Tembusan Default (px)")
    has_custom_template = models.BooleanField(default=False, verbose_name="Template Pernah Disimpan")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan Nota Dinas (NODIN)"
        verbose_name_plural = "Pengaturan Nota Dinas (NODIN)"

    def __str__(self):
        return f"Pengaturan NODIN ({self.number_pattern})"

    @classmethod
    def get_settings(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class NotaDinas(models.Model):
    """
    Surat Nota Dinas (NODIN) Unit Asrama BP3 Curug:
    - Nomor otomatis menyesuaikan pola (ND.001/UA/XII/2026, dst.) dan dapat diedit
    - Dapat mengambil data tabel secara otomatis dari berbagai menu operasional
    - Setiap kata, kalimat, header tabel, sel tabel, tembusan, dan TTD Kepala Unit dapat diedit
    - Mendukung output PDF & DOCX (Word)
    """
    SIGNATURE_TYPE_CHOICES = [
        ('official', 'TTD Resmi Tersimpan'),
        ('direct', 'Gambar TTD Langsung'),
        ('upload', 'Unggah Gambar TTD'),
        ('none', 'Tanpa Tanda Tangan'),
    ]

    nomor_surat = models.CharField(max_length=150, unique=True, verbose_name="Nomor Surat")
    sequence_number = models.PositiveIntegerField(default=1, verbose_name="Nomor Urut")
    letter_date = models.DateField(default=timezone.localdate, verbose_name="Tanggal Surat")
    letter_place = models.CharField(max_length=100, blank=True, default='Curug', verbose_name="Tempat Surat Terbit")
    letter_place_date = models.CharField(max_length=150, blank=True, default='', verbose_name="Tempat & Tanggal Surat Terbit")

    # Header & Metadata Surat (Semua dapat diedit)
    letter_title = models.CharField(max_length=150, default='N  O  T  A    –    D  I  N  A  S', verbose_name="Judul Surat")
    nomor_label = models.CharField(max_length=50, default='Nomor', verbose_name="Label Nomor")
    kepada_label = models.CharField(max_length=80, default='Kepada Yth.', verbose_name="Label Kepada")
    kepada = models.CharField(max_length=255, default='Kepala Seksi Sarana dan Prasarana BP3 Curug', verbose_name="Kepada Yth.")
    dari_label = models.CharField(max_length=80, default='Dari', verbose_name="Label Dari")
    dari = models.CharField(max_length=255, default='Kepala Unit Asrama, Kelas, & Tata Boga', verbose_name="Dari")
    perihal_label = models.CharField(max_length=80, default='Perihal', verbose_name="Label Perihal")
    perihal = models.CharField(max_length=255, default='Laporan Kebutuhan', verbose_name="Perihal")

    # Isi Surat (Semua dapat diedit)
    opening_text = models.TextField(
        blank=True,
        default='Dalam rangka mendukung lancarnya pelaksanaan diklat, adapun kebutuhan Asrama yang harus segera dipenuhi sebagai berikut:',
        verbose_name="Kalimat Pembuka"
    )
    table_headers = models.JSONField(default=list, blank=True, verbose_name="Header Kolom Tabel")
    table_rows = models.JSONField(default=list, blank=True, verbose_name="Baris Data Tabel")
    closing_text = models.TextField(
        blank=True,
        default='Terimakasih atas bantuan dan dukungannya.',
        verbose_name="Kalimat Penutup"
    )

    # Sumber Data & Kop
    source_module = models.CharField(max_length=60, blank=True, default='manual', verbose_name="Sumber Menu Data")
    show_kop_logo = models.BooleanField(default=True, verbose_name="Tampilkan Logo Kop Unit Asrama")
    custom_kop_logo = models.TextField(blank=True, default='', verbose_name="Logo Kop Kustom (Base64)")
    kop_logo_width = models.PositiveIntegerField(default=380, verbose_name="Lebar Logo Kop (px)")
    kop_logo_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal Logo Kop (px)")
    kop_logo_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal Logo Kop (px)")

    # TTD Kepala Unit (Dapat diubah lengkap)
    head_unit_title = models.CharField(max_length=150, default='Kanit asrama', verbose_name="Jabatan Penandatangan")
    head_unit_name = models.CharField(max_length=150, default='ADE SUGANDI, S.Ap', verbose_name="Nama Kepala Unit")
    head_unit_nip = models.CharField(max_length=100, default='NIP. 197112021991031001', verbose_name="NIP Kepala Unit")
    head_signature_type = models.CharField(
        max_length=20,
        default='official',
        choices=SIGNATURE_TYPE_CHOICES,
        verbose_name="Jenis TTD Kepala Unit"
    )
    head_unit_signature = models.TextField(blank=True, default='', verbose_name="Gambar TTD Kepala Unit (Base64)")
    sig_width = models.PositiveIntegerField(default=165, verbose_name="Lebar TTD Kepala Unit (px)")
    sig_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal TTD (px)")
    sig_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal TTD (px)")
    sign_block_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal Blok TTD (px)")
    sign_block_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal Blok TTD (px)")

    # Tembusan (Dapat diedit)
    tembusan_label = models.CharField(max_length=80, default='Tembusan  :', verbose_name="Label Tembusan")
    tembusan = models.TextField(
        blank=True,
        default='Yth. Pejabat Pembuat Komitmen BP3 Curug',
        verbose_name="Daftar Tembusan"
    )
    tembusan_width = models.PositiveIntegerField(default=420, verbose_name="Lebar Kolom Tembusan (px)")
    tembusan_offset_x = models.IntegerField(default=0, verbose_name="Geser Horizontal Tembusan (px)")
    tembusan_offset_y = models.IntegerField(default=0, verbose_name="Geser Vertikal Tembusan (px)")

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_nota_dinas',
        verbose_name="Dibuat Oleh"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Nota Dinas (NODIN)"
        verbose_name_plural = "Daftar Nota Dinas (NODIN)"
        ordering = ['-letter_date', '-sequence_number', '-id']

    def __str__(self):
        return f"{self.nomor_surat} - {self.perihal}"

