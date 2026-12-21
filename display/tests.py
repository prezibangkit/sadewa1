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


class DisplayAutoLiveSyncTest(TestCase):
    def setUp(self):
        self.client = Client()
        self.officer = User.objects.create_user(
            username='petugas_live_sync',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Budi Petugas',
            phone_wa='081234567890',
        )

    def _get_version(self, component):
        from .models import ChangeStamp
        stamp = ChangeStamp.objects.filter(component=component).first()
        return stamp.version if stamp else 0

    def test_signals_auto_bump_changestamp_on_data_changes(self):
        """Setiap perubahan data pada model operasional otomatis menaikkan ChangeStamp."""
        from django.utils import timezone
        from rooms.models import Building, Room, Bed
        from food.models import FoodMenu, TodayMenu, FoodAllergy
        from info.models import Facility
        from attendance.models import AttendanceSession

        # 1. Room & Bed
        v_sync_0 = self._get_version('sync')
        b = Building.objects.create(name='Arjuna', room_type=Building.TYPE_STANDARD, visible=True)
        r = Room.objects.create(building=b, number='101', key='Arjuna-101')
        bed = Bed.objects.create(room=r, code='A', is_occupied=False)
        self.assertGreater(self._get_version('sync'), v_sync_0)

        # 2. TodayMenu & M2M menus
        v_food_0 = self._get_version('food')
        menu = FoodMenu.objects.create(name='Nasi Goreng Spesial', description='Hangat')
        self.assertGreater(self._get_version('food'), v_food_0)

        v_food_1 = self._get_version('food')
        tm = TodayMenu.objects.create(date=timezone.localdate(), meal_time='Pagi')
        tm.menus.add(menu)
        self.assertGreater(self._get_version('food'), v_food_1)

        # 3. FoodAllergy
        v_allergy_0 = self._get_version('allergies')
        today = timezone.localdate()
        FoodAllergy.objects.create(
            user=self.officer,
            full_name='Peserta Uji',
            start_date=today,
            end_date=today,
            allergy_note='Kacang',
        )
        self.assertGreater(self._get_version('allergies'), v_allergy_0)

        # 4. Facility
        v_fac_0 = self._get_version('facility')
        fac = Facility.objects.create(name='Ruang Fitness Baru', description='Buka 24 Jam')
        self.assertGreater(self._get_version('facility'), v_fac_0)

        v_fac_1 = self._get_version('facility')
        fac.delete()
        self.assertGreater(self._get_version('facility'), v_fac_1)

        # 5. AttendanceSession
        v_att_0 = self._get_version('today_officers')
        AttendanceSession.objects.create(
            officer=self.officer,
            shift=AttendanceSession.SHIFT_PAGI,
            work_date=timezone.localdate(),
            departure_at=timezone.now(),
        )
        self.assertGreater(self._get_version('today_officers'), v_att_0)

        # 6. User profile update bumps today_officers, login-only last_login does not
        v_user_0 = self._get_version('today_officers')
        self.officer.last_login = timezone.now()
        self.officer.save(update_fields=['last_login'])
        self.assertEqual(self._get_version('today_officers'), v_user_0)

        self.officer.full_name = 'Budi Santoso Updated'
        self.officer.save()
        self.assertGreater(self._get_version('today_officers'), v_user_0)

    def test_live_version_api_etag_and_304_and_change_detection(self):
        """Endpoint /api/display/live/ mendukung ETag/304 dan langsung berubah saat data diupdate."""
        from info.models import Facility

        url = reverse('api_display_live')
        res1 = self.client.get(url)
        self.assertEqual(res1.status_code, 200)
        etag1 = res1['ETag']
        data1 = res1.json()
        self.assertIn('versions', data1)
        self.assertIn('server_date', data1)

        # Request ulang dengan ETag sama -> 304 Not Modified
        res2 = self.client.get(url, HTTP_IF_NONE_MATCH=etag1)
        self.assertEqual(res2.status_code, 304)

        # Ubah data -> ETag berubah dan mengembalikan 200 dengan versi baru
        Facility.objects.create(name='Perpustakaan Mini', description='Lantai 1')
        res3 = self.client.get(url, HTTP_IF_NONE_MATCH=etag1)
        self.assertEqual(res3.status_code, 200)
        self.assertNotEqual(res3['ETag'], etag1)
        self.assertGreater(
            res3.json()['versions'].get('facility', 0),
            data1['versions'].get('facility', 0),
        )

    def test_slides_content_api_returns_fresh_rendered_html(self):
        """Endpoint /api/display/slides-content/ mengembalikan HTML terbaru setiap kali data berubah."""
        from django.utils import timezone
        from food.models import FoodMenu, TodayMenu
        from info.models import Facility
        from attendance.models import AttendanceSession

        url = reverse('api_display_slides_content')

        # Awalnya data belum ada
        res_before = self.client.get(f"{url}?slides=today_menu,facilities,today_officers")
        self.assertEqual(res_before.status_code, 200)
        slides_before = res_before.json()['slides']
        self.assertNotIn('Ayam Bakar Madu', slides_before['today_menu'])
        self.assertNotIn('Kolam Renang VIP', slides_before['facilities'])
        self.assertNotIn('Budi Petugas', slides_before['today_officers'])

        # Tambah data baru
        menu = FoodMenu.objects.create(name='Ayam Bakar Madu', description='Spesial')
        tm = TodayMenu.objects.create(date=timezone.localdate(), meal_time='Siang')
        tm.menus.add(menu)
        Facility.objects.create(name='Kolam Renang VIP', description='Air Hangat')
        AttendanceSession.objects.create(
            officer=self.officer,
            shift=AttendanceSession.SHIFT_SIANG,
            work_date=timezone.localdate(),
            departure_at=timezone.now(),
        )

        # Ambil ulang -> HTML langsung berisi data terbaru
        res_after = self.client.get(f"{url}?slides=today_menu,facilities,today_officers")
        self.assertEqual(res_after.status_code, 200)
        slides_after = res_after.json()['slides']
        self.assertIn('Ayam Bakar Madu', slides_after['today_menu'])
        self.assertIn('Kolam Renang VIP', slides_after['facilities'])
        self.assertIn('Budi Petugas', slides_after['today_officers'])

    def test_fullscreen_embeds_live_sync_bootstrap_and_partial_refresher(self):
        """Halaman display fullscreen memuat bootstrap versi awal dan mekanisme refresh parsial otomatis."""
        url = reverse('display_fullscreen')
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        content = res.content.decode('utf-8')
        self.assertIn('/api/display/slides-content/', content)
        self.assertIn('refreshPartialSlides', content)
        self.assertIn('COMPONENT_SLIDE_MAP', content)
        self.assertIn('let isAutoScrollGlobal =', content)


class DisplayCurrentTrainingsSlideTest(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from rooms.models import Building, Room, Bed

        self.client = Client()
        self.today = timezone.localdate()
        self.yesterday = self.today - timedelta(days=1)
        self.tomorrow = self.today + timedelta(days=1)

        self.to_user = User.objects.create_user(
            username='to_display_test',
            password='password123',
            role='TO',
            status='active',
            full_name='TO Display Test',
            phone_wa='081200001111',
        )
        self.admin = User.objects.create_user(
            username='admin_display_test',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin Display Test',
            is_superuser=True,
            is_staff=True,
        )
        self.building = Building.objects.create(
            name='Bima',
            room_type=Building.TYPE_STANDARD,
            visible=True,
            is_asrama=True,
        )
        self.room1 = Room.objects.create(building=self.building, number='201', key='Bima-201')
        self.bed1a = Bed.objects.create(room=self.room1, code='A')
        self.bed1b = Bed.objects.create(room=self.room1, code='B')
        self.room2 = Room.objects.create(building=self.building, number='202', key='Bima-202')
        self.bed2a = Bed.objects.create(room=self.room2, code='A')
        self.bed2b = Bed.objects.create(room=self.room2, code='B')

    def test_display_trainings_only_shows_running_today_with_explicit_training_name(self):
        """
        Slide Display 'Diklat Saat Ini (Sedang Berjalan)' hanya menampilkan diklat
        yang berjalan sesuai tanggal berjalan (check_in <= today <= check_out)
        dan mencantumkan nama diklat secara eksplisit.
        """
        from datetime import timedelta
        from bookings.models import TOAssignment, BookingRequest, Reservation

        # 1. TOAssignment berjalan hari ini DENGAN nama diklat -> HARUS TAMPIL
        to_valid = TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Diklat Keselamatan Penerbangan Aktif',
            rooms_requested=1,
            check_in=self.yesterday,
            check_out=self.tomorrow,
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        to_valid.rooms.add(self.room1)

        # 2. TOAssignment berjalan hari ini TANPA nama diklat / placeholder '-' -> JANGAN TAMPIL
        to_blank = TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='   ',
            rooms_requested=1,
            check_in=self.today,
            check_out=self.tomorrow,
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        to_dash = TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='-',
            rooms_requested=1,
            check_in=self.today,
            check_out=self.tomorrow,
            status=TOAssignment.STATUS_KONFIRMASI,
        )

        # 3. TOAssignment di luar tanggal berjalan (masa lalu & akan datang) -> JANGAN TAMPIL
        TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Diklat Sudah Lewat Kemarin',
            rooms_requested=1,
            check_in=self.today - timedelta(days=5),
            check_out=self.yesterday,
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Diklat Jadwal Besok',
            rooms_requested=1,
            check_in=self.tomorrow,
            check_out=self.today + timedelta(days=4),
            status=TOAssignment.STATUS_KONFIRMASI,
        )

        # 4. BookingRequest CheckIn_Massal hari ini TANPA nama diklat -> JANGAN TAMPIL
        bk_massal_no_name = BookingRequest.objects.create(
            requester_name='Pemohon Tanpa Nama Diklat',
            requester_wa='081211112222',
            institution_address='Instansi Tanpa Nama Diklat',
            rooms_requested=1,
            room_type_preference='Standard',
            check_in=self.today,
            check_out=self.tomorrow,
            note='Check In Massal | PIC: Pemohon Tanpa Nama Diklat',
            status=BookingRequest.STATUS_KONFIRMASI,
            source='CheckIn_Massal',
            created_by=self.admin,
        )

        # 5. BookingRequest CheckIn_Massal hari ini DENGAN nama diklat eksplisit -> HARUS TAMPIL
        BookingRequest.objects.create(
            requester_name='PIC Diklat Massal Aktif',
            requester_wa='081233334444',
            institution_address='BPSDM Perhubungan',
            rooms_requested=1,
            room_type_preference='Standard',
            check_in=self.today,
            check_out=self.tomorrow,
            note='Check In Massal | Diklat: Diklat Massal Aktif Hari Ini | PIC: Ibu Sari',
            status=BookingRequest.STATUS_KONFIRMASI,
            source='CheckIn_Massal',
            created_by=self.admin,
        )

        # 6. BookingRequest CheckIn_Massal DENGAN nama diklat tapi di luar tanggal hari ini -> JANGAN TAMPIL
        BookingRequest.objects.create(
            requester_name='PIC Diklat Massal Masa Depan',
            requester_wa='081255556666',
            institution_address='BPSDM Perhubungan',
            rooms_requested=1,
            room_type_preference='Standard',
            check_in=self.tomorrow,
            check_out=self.today + timedelta(days=3),
            note='Check In Massal | Diklat: Diklat Massal Bulan Depan | PIC: Pak Andi',
            status=BookingRequest.STATUS_KONFIRMASI,
            source='CheckIn_Massal',
            created_by=self.admin,
        )

        # 7. Reservasi mandiri hari ini DENGAN nama diklat -> HARUS TAMPIL
        Reservation.objects.create(
            guest_name='Peserta Mandiri Valid',
            room=self.room2,
            bed=self.bed2a,
            check_in=self.today,
            check_out=self.tomorrow,
            training_name='Diklat Reservasi Mandiri Aktif',
            status=BookingRequest.STATUS_KONFIRMASI,
        )

        # 8. Reservasi mandiri hari ini dengan nama diklat kosong / '-' & di luar tanggal -> JANGAN TAMPIL
        Reservation.objects.create(
            guest_name='Tamu Reguler Tanpa Diklat',
            room=self.room2,
            bed=self.bed2b,
            check_in=self.today,
            check_out=self.tomorrow,
            training_name='-',
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        Reservation.objects.create(
            guest_name='Peserta Mandiri Masa Lalu',
            room=self.room2,
            bed=self.bed2b,
            check_in=self.today - timedelta(days=4),
            check_out=self.yesterday,
            training_name='Diklat Mandiri Sudah Selesai',
            status=BookingRequest.STATUS_KONFIRMASI,
        )

        # Uji API partial slide trainings
        api_url = reverse('api_display_slides_content')
        api_res = self.client.get(f"{api_url}?slides=trainings")
        self.assertEqual(api_res.status_code, 200)
        slide_html = api_res.json()['slides']['trainings']

        # Uji halaman fullscreen display
        full_res = self.client.get(reverse('display_fullscreen'))
        self.assertEqual(full_res.status_code, 200)
        full_html = full_res.content.decode('utf-8')

        for html in (slide_html, full_html):
            # Yang valid (sedang berjalan hari ini & memiliki nama diklat) HARUS tampil
            self.assertIn('Diklat Keselamatan Penerbangan Aktif', html)
            self.assertIn('Diklat Massal Aktif Hari Ini', html)
            self.assertIn('Diklat Reservasi Mandiri Aktif', html)

            # Yang tidak punya nama diklat JANGAN tampil (termasuk fallback code / instansi)
            self.assertNotIn(f"Diklat {to_blank.code}", html)
            self.assertNotIn(to_blank.code, html)
            self.assertNotIn(f"Diklat {to_dash.code}", html)
            self.assertNotIn(to_dash.code, html)
            self.assertNotIn('Instansi Tanpa Nama Diklat', html)
            self.assertNotIn('Pemohon Tanpa Nama Diklat', html)
            self.assertNotIn(bk_massal_no_name.code, html)

            # Yang di luar tanggal berjalan JANGAN tampil
            self.assertNotIn('Diklat Sudah Lewat Kemarin', html)
            self.assertNotIn('Diklat Jadwal Besok', html)
            self.assertNotIn('Diklat Massal Bulan Depan', html)
            self.assertNotIn('Diklat Mandiri Sudah Selesai', html)

    def test_display_trainings_empty_state_does_not_fallback_to_unfiltered_bookings(self):
        """
        Jika tidak ada diklat aktif hari ini yang memiliki nama diklat, slide Display
        menampilkan state kosong dan TIDAK fallback ke BookingRequest tanpa nama diklat / di luar tanggal.
        """
        from datetime import timedelta
        from bookings.models import BookingRequest

        # Booking reguler masa lalu & masa depan tanpa nama diklat
        BookingRequest.objects.create(
            requester_name='Tamu Reguler Kemarin',
            requester_wa='081200009999',
            institution_address='Instansi Masa Lalu',
            rooms_requested=2,
            room_type_preference='Standard',
            check_in=self.today - timedelta(days=5),
            check_out=self.yesterday,
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        BookingRequest.objects.create(
            requester_name='Tamu Reguler Besok',
            requester_wa='081200008888',
            institution_address='Instansi Masa Depan',
            rooms_requested=1,
            room_type_preference='Standard',
            check_in=self.tomorrow,
            check_out=self.today + timedelta(days=3),
            status=BookingRequest.STATUS_MENUNGGU,
        )

        api_url = reverse('api_display_slides_content')
        api_res = self.client.get(f"{api_url}?slides=trainings")
        self.assertEqual(api_res.status_code, 200)
        slide_html = api_res.json()['slides']['trainings']

        self.assertIn('Belum ada kegiatan diklat aktif saat ini.', slide_html)
        self.assertNotIn('Instansi Masa Lalu', slide_html)
        self.assertNotIn('Instansi Masa Depan', slide_html)
        self.assertNotIn('Tamu Reguler Kemarin', slide_html)
        self.assertNotIn('Tamu Reguler Besok', slide_html)

