from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from .models import (
    FoodMenu, TodayMenu, PaidFoodItem, PaidFoodOrder,
    PaidFoodOrderLine, FoodAllergy, MenuPoll, FoodQCInspection
)

User = get_user_model()

# 1x1 GIF dummy image
TINY_GIF = (
    b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff'
    b'\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00'
    b'\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b'
)


class FoodMenuManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_kitchen',
            password='password123',
            role='Admin',
            status='active',
            full_name='Kepala Dapur'
        )
        self.viewer = User.objects.create_user(
            username='tamu_diklat',
            password='password123',
            role='Viewer',
            status='active',
            full_name='Peserta Diklat'
        )
        self.client = Client()

    def test_food_menu_view_get(self):
        """Halaman menu makanan dapat diakses dengan status 200 OK."""
        self.client.login(username='admin_kitchen', password='password123')
        # Buat satu menu
        FoodMenu.objects.create(name='Nasi Uduk Betawi', description='Lengkap dengan semur jengkol dan tempe orek')

        url = reverse('food_menu')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Nasi Uduk Betawi')
        self.assertContains(response, 'Katalog Menu Makanan Asrama')

    def test_add_food_menu_success(self):
        """Admin dapat menambahkan menu makanan baru lengkap dengan nama, foto, dan keterangan."""
        self.client.login(username='admin_kitchen', password='password123')
        url = reverse('food_menu')

        photo_file = SimpleUploadedFile(
            'ayam_bakar.jpg',
            TINY_GIF,
            content_type='image/jpeg'
        )

        data = {
            'action': 'add_menu',
            'name': 'Ayam Bakar Taliwang',
            'description': 'Ayam kampung bakar khas Lombok bumbu pedas manis gurih.',
            'is_active': '1',
            'photo': photo_file,
            'serve_today': ['Siang'],
        }

        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        # Verifikasi menu tersimpan di database
        menu = FoodMenu.objects.filter(name='Ayam Bakar Taliwang').first()
        self.assertIsNotNone(menu)
        self.assertEqual(menu.description, 'Ayam kampung bakar khas Lombok bumbu pedas manis gurih.')
        self.assertTrue(menu.is_active)
        self.assertTrue(bool(menu.photo))

        # Verifikasi langsung dijadwalkan ke TodayMenu (Makan Siang)
        today = timezone.localdate()
        today_menu = TodayMenu.objects.filter(date=today, meal_time='Siang').first()
        self.assertIsNotNone(today_menu)
        self.assertIn(menu, today_menu.menus.all())

    def test_add_food_menu_empty_name_fails(self):
        """Menambahkan menu makanan dengan nama kosong ditolak."""
        self.client.login(username='admin_kitchen', password='password123')
        url = reverse('food_menu')

        data = {
            'action': 'add_menu',
            'name': '   ',  # Empty after strip
            'description': 'Deskripsi tanpa nama',
        }

        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FoodMenu.objects.filter(description='Deskripsi tanpa nama').exists())

    def test_edit_food_menu(self):
        """Admin dapat memperbarui nama, foto, dan keterangan menu makanan."""
        self.client.login(username='admin_kitchen', password='password123')
        menu = FoodMenu.objects.create(
            name='Sop Buntut',
            description='Sop buntut sapi kuah bening segar.',
            is_active=True
        )

        url = reverse('food_menu')
        new_photo = SimpleUploadedFile(
            'sop_buntut_baru.png',
            TINY_GIF,
            content_type='image/png'
        )

        data = {
            'action': 'edit_menu',
            'menu_id': menu.id,
            'name': 'Sop Buntut Spesial Rempah',
            'description': 'Sop buntut sapi rempah kuah kaldu kaya rasa.',
            'is_active': '1',
            'photo': new_photo,
        }

        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        menu.refresh_from_db()
        self.assertEqual(menu.name, 'Sop Buntut Spesial Rempah')
        self.assertEqual(menu.description, 'Sop buntut sapi rempah kuah kaldu kaya rasa.')
        self.assertTrue(bool(menu.photo))

    def test_delete_food_menu(self):
        """Admin dapat menghapus menu makanan dari katalog."""
        self.client.login(username='admin_kitchen', password='password123')
        menu = FoodMenu.objects.create(
            name='Menu Dihapus',
            description='Akan dihapus segera'
        )
        menu_id = menu.id

        url = reverse('food_menu')
        response = self.client.post(url, {
            'action': 'delete_menu',
            'menu_id': menu_id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(FoodMenu.objects.filter(id=menu_id).exists())

    def test_set_today_menu(self):
        """Admin dapat mengatur hidangan yang disajikan untuk sesi makan hari ini."""
        self.client.login(username='admin_kitchen', password='password123')
        m1 = FoodMenu.objects.create(name='Pecel Madiun')
        m2 = FoodMenu.objects.create(name='Empal Daging')

        url = reverse('food_menu')
        response = self.client.post(url, {
            'action': 'set_today_menu',
            'meal_time': 'Pagi',
            'menu_ids': [m1.id, m2.id],
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        today = timezone.localdate()
        today_menu = TodayMenu.objects.filter(date=today, meal_time='Pagi').first()
        self.assertIsNotNone(today_menu)
        served_ids = set(today_menu.menus.values_list('id', flat=True))
        self.assertEqual(served_ids, {m1.id, m2.id})

    def test_viewer_cannot_add_food_menu(self):
        """Pengguna dengan peran Viewer tidak diizinkan menambahkan menu makanan."""
        self.client.login(username='tamu_diklat', password='password123')
        url = reverse('food_menu')

        data = {
            'action': 'add_menu',
            'name': 'Menu Ilegal Viewer',
            'description': 'Tidak boleh tersimpan',
        }

        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(FoodMenu.objects.filter(name='Menu Ilegal Viewer').exists())


class PaidFoodStoreAndSubmenuSearchTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_kantin',
            password='password123',
            role='Admin',
            status='active',
            full_name='Pengelola Kantin'
        )
        self.viewer = User.objects.create_user(
            username='tamu_hotel',
            password='password123',
            role='Tamu',
            status='active',
            full_name='Tamu Hotel Sadewa'
        )
        self.client = Client()

    def test_paid_food_view_get(self):
        """Halaman makanan berbayar menampilkan daftar item, harga pada foto, kolom pencarian, dan modal."""
        self.client.login(username='admin_kantin', password='password123')
        item = PaidFoodItem.objects.create(
            name='Nasi Goreng Spesial',
            category='Makanan',
            price=25000,
            description='Nasi goreng dengan telur mata sapi dan ayam suwir',
            is_available=True
        )

        url = reverse('paid_food')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        # Cek teks nama dan harga
        self.assertContains(response, 'Nasi Goreng Spesial')
        self.assertContains(response, '25000')

        # Cek kolom pencarian real-time
        self.assertContains(response, 'id="paidFoodSearchInput"')

        # Cek badge harga yang tertera langsung pada foto
        self.assertContains(response, 'Rp')

        # Cek modal tambah, edit, delete, dan order
        self.assertContains(response, 'id="modalAddPaidFood"')
        self.assertContains(response, 'id="modalEditPaidFood"')
        self.assertContains(response, 'id="modalDeletePaidFood"')
        self.assertContains(response, 'id="orderModal"')

    def test_add_paid_food_item(self):
        """Admin dapat menambahkan produk makanan / minuman berbayar baru dengan foto dan harga."""
        self.client.login(username='admin_kantin', password='password123')
        url = reverse('paid_food')

        photo_file = SimpleUploadedFile(
            'jus_alpukat.jpg',
            TINY_GIF,
            content_type='image/jpeg'
        )

        data = {
            'action': 'add',
            'name': 'Jus Alpukat Kocok',
            'category': 'Minuman',
            'price': 18000,
            'description': 'Jus alpukat murni dengan susu cokelat kental manis.',
            'is_available': '1',
            'photo': photo_file,
        }

        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        item = PaidFoodItem.objects.filter(name='Jus Alpukat Kocok').first()
        self.assertIsNotNone(item)
        self.assertEqual(item.category, 'Minuman')
        self.assertEqual(int(item.price), 18000)
        self.assertEqual(item.description, 'Jus alpukat murni dengan susu cokelat kental manis.')
        self.assertTrue(item.is_available)
        self.assertTrue(bool(item.photo))

    def test_edit_paid_food_item(self):
        """Admin dapat mengubah nama, kategori, harga, dan foto produk makanan berbayar."""
        self.client.login(username='admin_kantin', password='password123')
        item = PaidFoodItem.objects.create(
            name='Kopi Hitam',
            category='Minuman',
            price=10000,
            description='Kopi hitam tubruk robusta',
            is_available=True
        )

        url = reverse('paid_food')
        new_photo = SimpleUploadedFile(
            'kopi_susu.png',
            TINY_GIF,
            content_type='image/png'
        )

        data = {
            'action': 'edit',
            'item_id': item.id,
            'name': 'Kopi Susu Gula Aren',
            'category': 'Minuman',
            'price': 15000,
            'description': 'Espresso blend dengan susu segar dan gula aren asli.',
            'is_available': '1',
            'photo': new_photo,
        }

        response = self.client.post(url, data, follow=True)
        self.assertEqual(response.status_code, 200)

        item.refresh_from_db()
        self.assertEqual(item.name, 'Kopi Susu Gula Aren')
        self.assertEqual(int(item.price), 15000)
        self.assertEqual(item.description, 'Espresso blend dengan susu segar dan gula aren asli.')
        self.assertTrue(bool(item.photo))

    def test_delete_paid_food_item(self):
        """Admin dapat menghapus produk makanan berbayar dari katalog."""
        self.client.login(username='admin_kantin', password='password123')
        item = PaidFoodItem.objects.create(
            name='Keripik Singkong Renyah',
            category='Snack',
            price=12000
        )
        item_id = item.id

        url = reverse('paid_food')
        response = self.client.post(url, {
            'action': 'delete',
            'item_id': item_id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PaidFoodItem.objects.filter(id=item_id).exists())

    def test_order_paid_food_item(self):
        """Tamu dapat memesan makanan berbayar dan otomatis membuat PaidFoodOrder."""
        self.client.login(username='tamu_hotel', password='password123')
        item = PaidFoodItem.objects.create(
            name='Mie Goreng Jawa',
            category='Makanan',
            price=20000,
            is_available=True
        )

        url = reverse('paid_food')
        response = self.client.post(url, {
            'action': 'order',
            'item_id': item.id,
            'quantity': 2,
            'room_info': 'Kamar Sadewa 305',
        }, follow=True)

        self.assertEqual(response.status_code, 200)

        order = PaidFoodOrder.objects.filter(buyer=self.viewer).first()
        self.assertIsNotNone(order)
        self.assertEqual(int(order.total_price), 40000)
        self.assertEqual(order.room_info, 'Kamar Sadewa 305')
        self.assertEqual(order.items.count(), 1)
        line = order.items.first()
        self.assertEqual(line.item, item)
        self.assertEqual(line.quantity, 2)
        self.assertEqual(int(line.subtotal), 40000)

    def test_paid_orders_view_has_search_bar(self):
        """Submenu Pesanan Masuk / Pesanan Saya memiliki kolom pencarian."""
        self.client.login(username='admin_kantin', password='password123')
        url = reverse('paid_food_orders')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="orderSearchInput"')

    def test_food_poll_view_has_search_bar(self):
        """Submenu Polling Makanan memiliki kolom pencarian."""
        self.client.login(username='admin_kantin', password='password123')
        url = reverse('food_poll')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="pollSearchInput"')

    def test_food_allergy_view_has_search_bar(self):
        """Submenu Data Alergi Makanan memiliki kolom pencarian."""
        self.client.login(username='admin_kantin', password='password123')
        url = reverse('food_allergies')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="allergySearchInput"')

    def test_food_qc_view_has_search_bar(self):
        """Submenu QC Permakanan memiliki kolom pencarian pada riwayat berkas QC."""
        self.client.login(username='admin_kantin', password='password123')
        url = reverse('food_qc')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="qcSearchInput"')

