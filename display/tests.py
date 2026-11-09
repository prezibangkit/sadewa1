from django.test import TestCase, Client
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from django.urls import reverse
import json

from .models import DisplayConfig, DashboardColumnConfig, AVAILABLE_SLIDE_TEMPLATES
from access.models import DisplayAccess

User = get_user_model()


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

    def test_slide_transition_direction_setting(self):
        """
        Arah transisi / scroll slide per slide dapat berupa horizontal, vertical, atau fade.
        """
        config = DisplayConfig(slides=[
            {'id': 'slide_horiz', 'label': 'Slide Samping', 'enabled': True, 'duration': 10, 'transition': 'horizontal', 'auto_scroll': True},
            {'id': 'slide_vert', 'label': 'Slide Atas', 'enabled': True, 'duration': 12, 'transition': 'vertical', 'auto_scroll': True},
        ])
        config.clean()
        self.assertEqual(config.slides[0]['transition'], 'horizontal')
        self.assertEqual(config.slides[1]['transition'], 'vertical')


class DisplaySettingsAndControlsTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_display',
            password='password123',
            role='Admin',
            status='active',
            full_name='Super Administrator'
        )
        self.kitchen = User.objects.create_user(
            username='chef_display',
            password='password123',
            role='Kitchen',
            status='active',
            full_name='Kepala Dapur'
        )
        self.viewer = User.objects.create_user(
            username='tamu_biasa',
            password='password123',
            role='Viewer',
            status='active',
            full_name='Tamu Asrama'
        )
        self.client = Client()

    def test_display_settings_view_get_admin(self):
        """Admin dapat membuka halaman pengaturan display lengkap dengan kontrol dan daftar slide."""
        self.client.login(username='admin_display', password='password123')
        url = reverse('display_settings')
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Pusat Kontrol &amp; Pengaturan Layar Display')
        self.assertContains(response, 'Wewenang Kontrol Display (Admin vs Masing-Masing Role)')
        self.assertContains(response, 'Pengaturan Slideshow &amp; Menu yang Ditampilkan')
        self.assertContains(response, 'Auto Scroll')
        self.assertContains(response, 'id="slideSearchInput"')

    def test_display_settings_update_control_mode(self):
        """Admin dapat mengubah mode kontrol display antara Terpusat (Admin) dan Masing-Masing Role."""
        self.client.login(username='admin_display', password='password123')
        url = reverse('display_settings')

        # Ubah ke mode Masing-Masing Role
        response = self.client.post(url, {
            'action': 'update_control_mode',
            'control_mode': 'role',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        cfg = DisplayConfig.objects.filter(scope='global').first()
        self.assertEqual(cfg.control_mode, 'role')

    def test_display_settings_update_role_access(self):
        """Admin dapat mengatur wewenang buka display dan kontrol mandiri per role."""
        self.client.login(username='admin_display', password='password123')
        url = reverse('display_settings')

        response = self.client.post(url, {
            'action': 'update_role_access',
            'can_open_Kitchen': '1',
            'controls_own_Kitchen': '1',
            'can_open_Petugas': '1',
        }, follow=True)

        self.assertEqual(response.status_code, 200)

        da_kitchen = DisplayAccess.objects.filter(role='Kitchen').first()
        self.assertIsNotNone(da_kitchen)
        self.assertTrue(da_kitchen.can_open)
        self.assertTrue(da_kitchen.controls_own)

    def test_display_settings_update_slides_config(self):
        """Admin dapat mengatur daftar menu/submenu yang tampil, durasi, auto scroll, dan arah transisi."""
        self.client.login(username='admin_display', password='password123')
        url = reverse('display_settings')

        slides_data = [
            {
                'id': 'dashboard',
                'label': 'Status Okupansi Kamar',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Dashboard',
                'enabled': True,
                'duration': 20,
                'transition': 'horizontal',  # ke samping
                'auto_scroll': True,
                'order': 1,
            },
            {
                'id': 'today_menu',
                'label': 'Hidangan Dapur Hari Ini',
                'menu_name': 'Konsumsi',
                'submenu_name': 'Menu Makanan',
                'enabled': True,
                'duration': 12,
                'transition': 'vertical',  # ke atas
                'auto_scroll': True,
                'order': 2,
            },
            {
                'id': 'facilities',
                'label': 'Fasilitas Asrama BP3 Curug',
                'menu_name': 'Informasi',
                'submenu_name': 'Fasilitas Asrama',
                'enabled': False,
                'duration': 10,
                'transition': 'horizontal',
                'auto_scroll': False,
                'order': 3,
            }
        ]

        response = self.client.post(url, {
            'action': 'update_slides_config',
            'auto_scroll': '1',
            'default_duration': '20',
            'default_transition': 'vertical',
            'slides_json': json.dumps(slides_data),
        }, follow=True)

        self.assertEqual(response.status_code, 200)

        cfg = DisplayConfig.objects.filter(scope='global').first()
        self.assertTrue(cfg.auto_scroll)
        self.assertEqual(cfg.default_duration, 20)
        self.assertEqual(cfg.default_transition, 'vertical')
        self.assertEqual(len(cfg.slides), 3)

        # Verifikasi pengaturan per slide tersimpan
        slide_1 = next(s for s in cfg.slides if s['id'] == 'dashboard')
        self.assertEqual(slide_1['duration'], 20)
        self.assertEqual(slide_1['transition'], 'horizontal')

        slide_2 = next(s for s in cfg.slides if s['id'] == 'today_menu')
        self.assertEqual(slide_2['duration'], 12)
        self.assertEqual(slide_2['transition'], 'vertical')

        slide_3 = next(s for s in cfg.slides if s['id'] == 'facilities')
        self.assertFalse(slide_3['enabled'])

    def test_display_fullscreen_view(self):
        """Halaman display fullscreen dapat diakses publik/tamu dan memuat elemen slide."""
        url = reverse('display_fullscreen')
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SADEWA DISPLAY')
        self.assertContains(response, 'slide-dashboard')
        self.assertContains(response, 'slide-today_menu')
        self.assertContains(response, 'slideProgress')

    def test_display_fullscreen_renders_today_menu_photo(self):
        """Halaman display fullscreen menampilkan foto menu makanan yang disajikan hari ini."""
        from django.core.files.uploadedfile import SimpleUploadedFile
        from food.models import FoodMenu, TodayMenu
        from django.utils import timezone

        img_content = (
            b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00'
            b'\xff\xff\xff\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00'
            b'\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b'
        )
        photo = SimpleUploadedFile("soto_ayam.gif", img_content, content_type="image/gif")
        m = FoodMenu.objects.create(name='Soto Ayam Lamongan', description='Soto gurih hangat', photo=photo)
        today = timezone.localdate()
        tm = TodayMenu.objects.create(date=today, meal_time='Pagi')
        tm.menus.add(m)

        url = reverse('display_fullscreen')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Soto Ayam Lamongan')
        self.assertContains(response, m.photo.url)

    def test_role_with_controls_own_can_manage_display(self):
        """Role Kitchen yang diberi izin controls_own dapat membuka pengaturan display scope miliknya."""
        DisplayAccess.objects.update_or_create(
            role='Kitchen',
            defaults={'can_open': True, 'controls_own': True}
        )

        self.client.login(username='chef_display', password='password123')
        url = reverse('display_settings')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

    def test_unauthorized_user_cannot_access_display_settings(self):
        """Pengguna biasa (Viewer) tanpa izin dilarang membuka pengaturan display."""
        self.client.login(username='tamu_biasa', password='password123')
        url = reverse('display_settings')
        response = self.client.get(url, follow=True)
        # Diarahkan ke dashboard
        self.assertRedirects(response, reverse('dashboard'))

    def test_menu_and_submenu_selection_and_saving(self):
        """
        User dapat menentukan dan memilih Menu & Submenu dari berbagai menubar SADEWA
        (Kamar & Hunian, Konsumsi, Informasi, Pemesanan, Pemeliharaan) sebagai slide.
        """
        self.client.login(username='admin_display', password='password123')
        url = reverse('display_settings')

        multi_menu_slides = [
            {
                'id': 'dashboard',
                'label': 'Okupansi Kamar Asrama',
                'menu_name': 'Kamar & Hunian',
                'submenu_name': 'Dashboard Okupansi',
                'enabled': True,
                'duration': 15,
                'transition': 'horizontal',
                'auto_scroll': True,
                'order': 1,
            },
            {
                'id': 'paid_food',
                'label': 'Makanan Berbayar & Kantin',
                'menu_name': 'Konsumsi & Dapur',
                'submenu_name': 'Makanan Berbayar',
                'enabled': True,
                'duration': 10,
                'transition': 'vertical',
                'auto_scroll': True,
                'order': 2,
            },
            {
                'id': 'documents',
                'label': 'Standar SOP & Panduan Asrama',
                'menu_name': 'Informasi & Fasilitas',
                'submenu_name': 'Dokumen SOP',
                'enabled': True,
                'duration': 12,
                'transition': 'horizontal',
                'auto_scroll': False,
                'order': 3,
            },
            {
                'id': 'trainings',
                'label': 'Jadwal Diklat Aktif',
                'menu_name': 'Pemesanan & Tamu',
                'submenu_name': 'Booking / Diklat',
                'enabled': True,
                'duration': 15,
                'transition': 'horizontal',
                'auto_scroll': True,
                'order': 4,
            },
            {
                'id': 'workorders',
                'label': 'Monitoring Kerusakan Fasilitas',
                'menu_name': 'Pemeliharaan & Kerusakan',
                'submenu_name': 'Lapor Kerusakan',
                'enabled': True,
                'duration': 10,
                'transition': 'vertical',
                'auto_scroll': True,
                'order': 5,
            },
        ]

        response = self.client.post(url, {
            'action': 'update_slides_config',
            'auto_scroll': '1',
            'default_duration': '15',
            'default_transition': 'horizontal',
            'slides_json': json.dumps(multi_menu_slides),
        }, follow=True)

        self.assertEqual(response.status_code, 200)

        cfg = DisplayConfig.objects.filter(scope='global').first()
        self.assertEqual(len(cfg.slides), 5)

        # Verifikasi menu dan submenu tiap slide tersimpan dengan tepat
        menus_saved = [s['menu_name'] for s in cfg.slides]
        submenus_saved = [s['submenu_name'] for s in cfg.slides]

        self.assertIn('Kamar & Hunian', menus_saved)
        self.assertIn('Konsumsi & Dapur', menus_saved)
        self.assertIn('Informasi & Fasilitas', menus_saved)
        self.assertIn('Pemesanan & Tamu', menus_saved)
        self.assertIn('Pemeliharaan & Kerusakan', menus_saved)

        self.assertIn('Dashboard Okupansi', submenus_saved)
        self.assertIn('Makanan Berbayar', submenus_saved)
        self.assertIn('Dokumen SOP', submenus_saved)
        self.assertIn('Booking / Diklat', submenus_saved)
        self.assertIn('Lapor Kerusakan', submenus_saved)

    def test_display_fullscreen_contains_all_submenu_frames(self):
        """Display fullscreen memuat kontainer frame untuk seluruh submenu operasional SADEWA."""
        url = reverse('display_fullscreen')
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'slide-dashboard')
        self.assertContains(response, 'slide-analytics')
        self.assertContains(response, 'slide-mapping_room')
        self.assertContains(response, 'slide-room_history')
        self.assertContains(response, 'slide-today_menu')
        self.assertContains(response, 'slide-paid_food')
        self.assertContains(response, 'slide-food_poll')
        self.assertContains(response, 'slide-food_qc')
        self.assertContains(response, 'slide-allergies')
        self.assertContains(response, 'slide-paid_food_orders')
        self.assertContains(response, 'slide-facilities')
        self.assertContains(response, 'slide-documentation')
        self.assertContains(response, 'slide-documents')
        self.assertContains(response, 'slide-inventory_rooms')
        self.assertContains(response, 'slide-trainings')
        self.assertContains(response, 'slide-workorders')
        self.assertContains(response, 'slide-facility_care')
        self.assertContains(response, 'slide-generic')

    def test_display_fullscreen_dashboard_banner_and_full_mapping_room(self):
        """
        Dashboard pada display menampilkan banner 'Selamat Datang di Portal Sadewa' lengkap dengan logo.
        Slide mapping room menampilkan struktur kartu kamar dan bed lengkap sesuai tampilan menu (tidak diperkecil).
        """
        from rooms.models import Building, Room, Bed
        b_gatot = Building.objects.create(name='Gatotkaca', room_type=Building.TYPE_STANDARD, visible=True)
        r_101 = Room.objects.create(building=b_gatot, number='101', key='Gatotkaca-101')
        Bed.objects.create(room=r_101, code='A', is_occupied=True, current_occupant='Putra Bangkit W')
        Bed.objects.create(room=r_101, code='B', is_occupied=False)

        url = reverse('display_fullscreen')
        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        content = response.content.decode('utf-8')

        # Banner Sambutan di slide dashboard
        self.assertIn('Selamat Datang di Portal Sadewa', content)
        self.assertIn('logo1.png', content)
        self.assertIn('logo2.png', content)

        # Mapping Room tidak diperkecil, menampilkan gedung, lantai, sayap, kamar dan bed
        self.assertIn('slide-mapping_room', content)
        self.assertIn('Gedung Gatotkaca', content)
        self.assertIn('Lantai 1', content)
        self.assertIn('Sayap Kanan', content)
        self.assertIn('Gatotkaca-101', content)
        self.assertIn('Putra Bangkit W', content)
        self.assertIn('Bed A', content)
        self.assertIn('Bed B', content)
        self.assertIn('fa-solid fa-bed', content)

        # Dukungan Auto-Scrolling halaman panjang
        self.assertIn('updateEffectiveDuration', content)
        self.assertIn('slideScrollIndicator', content)
        self.assertIn('maxScroll', content)
