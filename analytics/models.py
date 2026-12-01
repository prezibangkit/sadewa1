from django.db import models
from django.conf import settings
from django.core.exceptions import ValidationError
from display.models import ChangeStamp


DISPLAY_CARD_CATALOG = [
    {
        'key': 'okupansi_bed',
        'label': 'Okupansi Bed',
        'description': 'Persentase okupansi bed vs target okupansi',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-bed',
        'color': 'blue',
        'default': True,
    },
    {
        'key': 'kamar_tersedia',
        'label': 'Kamar Tersedia',
        'description': 'Persentase dan jumlah kamar siap huni',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-door-open',
        'color': 'emerald',
        'default': True,
    },
    {
        'key': 'kamar_terisi',
        'label': 'Kamar Terisi',
        'description': 'Persentase dan jumlah kamar sedang ditempati',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-user-check',
        'color': 'sky',
        'default': True,
    },
    {
        'key': 'kamar_hold',
        'label': 'Kamar Hold',
        'description': 'Persentase dan jumlah kamar status hold / dibersihkan',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-broom',
        'color': 'amber',
        'default': True,
    },
    {
        'key': 'kamar_rusak',
        'label': 'Kamar Rusak',
        'description': 'Persentase dan jumlah kamar dalam perbaikan',
        'group': 'maintenance',
        'group_label': 'Pemeliharaan',
        'icon': 'fa-solid fa-triangle-exclamation',
        'color': 'rose',
        'default': True,
    },
    {
        'key': 'perbaikan_tuntas',
        'label': 'Perbaikan Tuntas',
        'description': 'Persentase penyelesaian laporan kerusakan',
        'group': 'maintenance',
        'group_label': 'Pemeliharaan',
        'icon': 'fa-solid fa-screwdriver-wrench',
        'color': 'teal',
        'default': True,
    },
    {
        'key': 'invoice_lunas',
        'label': 'Invoice Lunas',
        'description': 'Persentase kolektibilitas tagihan sewa (khusus akses keuangan)',
        'group': 'revenue',
        'group_label': 'Keuangan',
        'icon': 'fa-solid fa-file-invoice-dollar',
        'color': 'indigo',
        'default': True,
    },
]

DISPLAY_CHART_CATALOG = [
    {
        'key': 'okupansi_gedung',
        'label': 'Capaian Okupansi per Gedung vs Target',
        'description': 'Grafik batang capaian okupansi tiap gedung dibanding garis target',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-chart-column',
        'color': 'blue',
        'default': True,
    },
    {
        'key': 'status_kamar',
        'label': 'Proporsi Status Kamar Asrama',
        'description': 'Diagram doughnut distribusi kamar tersedia, terisi, hold, dan rusak',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-chart-pie',
        'color': 'emerald',
        'default': True,
    },
    {
        'key': 'tren_okupansi_harian',
        'label': 'Tren Okupansi Harian (14 Hari) vs Target',
        'description': 'Grafik garis tren persentase okupansi bed 14 hari terakhir',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-chart-area',
        'color': 'indigo',
        'default': True,
    },
    {
        'key': 'tipe_kamar',
        'label': 'Proporsi Tipe Kamar (Exec vs Std)',
        'description': 'Diagram pie perbandingan kamar tipe Executive dan Standard',
        'group': 'occupancy',
        'group_label': 'Okupansi & Hunian',
        'icon': 'fa-solid fa-layer-group',
        'color': 'purple',
        'default': True,
    },
    {
        'key': 'kerusakan_gedung',
        'label': 'Laporan Kerusakan per Gedung',
        'description': 'Grafik batang horizontal jumlah laporan kerusakan tiap gedung',
        'group': 'maintenance',
        'group_label': 'Pemeliharaan',
        'icon': 'fa-solid fa-triangle-exclamation',
        'color': 'amber',
        'default': True,
    },
    {
        'key': 'tren_kerusakan',
        'label': 'Tren Laporan vs Perbaikan Selesai',
        'description': 'Grafik garis bulanan laporan masuk dibanding perbaikan selesai',
        'group': 'maintenance',
        'group_label': 'Pemeliharaan',
        'icon': 'fa-solid fa-arrow-trend-up',
        'color': 'rose',
        'default': True,
    },
    {
        'key': 'tren_pendapatan',
        'label': 'Tren Pendapatan Sewa (Lunas vs Belum)',
        'description': 'Grafik bulanan pendapatan terbayar vs belum lunas (khusus akses keuangan)',
        'group': 'revenue',
        'group_label': 'Keuangan',
        'icon': 'fa-solid fa-money-bill-trend-up',
        'color': 'emerald',
        'default': True,
    },
    {
        'key': 'presensi_14_hari',
        'label': 'Presensi Petugas (14 Hari Terakhir)',
        'description': 'Grafik batang jumlah kehadiran petugas jaga 14 hari terakhir',
        'group': 'attendance',
        'group_label': 'Presensi',
        'icon': 'fa-solid fa-user-clock',
        'color': 'cyan',
        'default': True,
    },
]


def default_display_cards():
    return {item['key']: bool(item.get('default', True)) for item in DISPLAY_CARD_CATALOG}


def default_display_charts():
    return {item['key']: bool(item.get('default', True)) for item in DISPLAY_CHART_CATALOG}


class AnalyticsSetting(models.Model):
    """
    Pengaturan Dashboard Analytics (Diagram Keseluruhan) sesuai PRD Bab 5 & 21.2.
    Aturan B15: Target okupansi 1-100%, rentang 3/6/12 bulan, hanya Admin yang boleh menyimpan.
    Mendukung pengaturan visibilitas masing-masing kartu KPI dan diagram pada layar Display.
    """
    RANGE_CHOICES = [
        (3, '3 Bulan'),
        (6, '6 Bulan'),
        (12, '12 Bulan'),
    ]

    target_occupancy = models.IntegerField(default=80, verbose_name="Target Okupansi (%)")
    target_revenue = models.DecimalField(max_digits=14, decimal_places=0, default=0, verbose_name="Target Pendapatan Bulan Ini (Rp)")
    trend_range = models.IntegerField(choices=RANGE_CHOICES, default=6, verbose_name="Rentang Tren (Bulan)")
    display_cards = models.JSONField(default=default_display_cards, blank=True, verbose_name="Kartu KPI Tampil di Display")
    display_charts = models.JSONField(default=default_display_charts, blank=True, verbose_name="Diagram Tampil di Display")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Pengaturan Analytics Diagram"
        verbose_name_plural = "Pengaturan Analytics Diagram"

    def get_display_cards_map(self):
        defaults = default_display_cards()
        raw = self.display_cards if isinstance(self.display_cards, dict) else {}
        return {k: bool(raw.get(k, default_val)) for k, default_val in defaults.items()}

    def get_display_charts_map(self):
        defaults = default_display_charts()
        raw = self.display_charts if isinstance(self.display_charts, dict) else {}
        return {k: bool(raw.get(k, default_val)) for k, default_val in defaults.items()}

    def clean(self):
        if not (1 <= self.target_occupancy <= 100):
            raise ValidationError({'target_occupancy': "Target okupansi harus antara 1% hingga 100%."})
        if self.target_revenue < 0:
            raise ValidationError({'target_revenue': "Target pendapatan tidak boleh bernilai negatif."})

        if self.display_cards is None:
            self.display_cards = default_display_cards()
        elif not isinstance(self.display_cards, dict):
            raise ValidationError({'display_cards': "Format pengaturan kartu Display harus berupa objek JSON."})
        else:
            self.display_cards = self.get_display_cards_map()

        if self.display_charts is None:
            self.display_charts = default_display_charts()
        elif not isinstance(self.display_charts, dict):
            raise ValidationError({'display_charts': "Format pengaturan diagram Display harus berupa objek JSON."})
        else:
            self.display_charts = self.get_display_charts_map()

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
