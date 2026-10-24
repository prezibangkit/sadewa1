from django.test import TestCase
from django.core.exceptions import ValidationError
from .models import DisplayConfig, DashboardColumnConfig


class DisplayAndColumnRulesTest(TestCase):
    def test_b14_dashboard_columns_at_least_one_active(self):
        """
        B14: Minimal satu kolom tabel Dashboard harus tetap tampil.
        """
        config = DashboardColumnConfig(columns={
            'gedung': False,
            'jenis': False,
            'kamar': False,
            'terisi': False,
            'tersedia': False,
            'hold': False,
            'bed': False,
            'okupansi': False,
            'visibilitas': False,
        })
        with self.assertRaises(ValidationError):
            config.clean()

    def test_b16_display_slide_duration_rule(self):
        """
        B16: Durasi slide Display 3 - 300 detik.
        """
        # Durasi terlalu cepat (< 3 detik)
        bad_config_1 = DisplayConfig(slides=[
            {'id': 'slide1', 'label': 'Test', 'enabled': True, 'duration': 1}
        ])
        with self.assertRaises(ValidationError):
            bad_config_1.clean()

        # Durasi terlalu lama (> 300 detik)
        bad_config_2 = DisplayConfig(slides=[
            {'id': 'slide2', 'label': 'Test 2', 'enabled': True, 'duration': 350}
        ])
        with self.assertRaises(ValidationError):
            bad_config_2.clean()

        # Durasi valid (15 detik)
        good_config = DisplayConfig(slides=[
            {'id': 'valid_slide', 'label': 'Valid', 'enabled': True, 'duration': 15}
        ])
        good_config.clean()
