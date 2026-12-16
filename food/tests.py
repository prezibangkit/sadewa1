from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from .models import (
    FoodMenu, TodayMenu, PaidFoodItem, PaidFoodOrder,
    PaidFoodOrderLine, FoodAllergy, MenuPoll, FoodQCInspection, PaymentSetting,
    FoodQCCategory, FoodQCItem, FoodQCSetting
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

    def test_reconfigure_and_reset_today_menu(self):
        """Admin dapat mengubah/mengatur ulang dan mengosongkan sajian menu hari ini."""
        self.client.login(username='admin_kitchen', password='password123')
        m1 = FoodMenu.objects.create(name='Nasi Uduk')
        m2 = FoodMenu.objects.create(name='Ayam Goreng')
        m3 = FoodMenu.objects.create(name='Tahu Tempe')
        today = timezone.localdate()

        url = reverse('food_menu')

        # 1. Set awal
        self.client.post(url, {
            'action': 'set_today_menu',
            'meal_time': 'Siang',
            'menu_ids': [m1.id, m2.id],
        }, follow=True)
        tm = TodayMenu.objects.get(date=today, meal_time='Siang')
        self.assertEqual(set(tm.menus.values_list('id', flat=True)), {m1.id, m2.id})

        # 2. Atur ulang / ubah sajian (ganti m1 dengan m3)
        self.client.post(url, {
            'action': 'set_today_menu',
            'meal_time': 'Siang',
            'menu_ids': [m2.id, m3.id],
        }, follow=True)
        tm.refresh_from_db()
        self.assertEqual(set(tm.menus.values_list('id', flat=True)), {m2.id, m3.id})

        # 3. Reset / kosongkan sesi menu
        self.client.post(url, {
            'action': 'reset_today_menu',
            'meal_time': 'Siang',
        }, follow=True)
        self.assertFalse(TodayMenu.objects.filter(date=today, meal_time='Siang').exists())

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

    def test_food_qc_camera_and_local_photo_compression_in_pdf(self):
        """QC Permakanan mendukung pengambilan foto kamera langsung (base64 lokal) & kompresi lokal pada export PDF."""
        import base64
        import io
        from PIL import Image as PILImage

        self.client.login(username='admin_kantin', password='password123')
        url = reverse('food_qc')

        # Verifikasi tombol kamera langsung dan modal kamera ada di halaman
        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'openQCCameraModal(1)')
        self.assertContains(get_res, 'openQCCameraModal(2)')
        self.assertContains(get_res, 'id="qcCameraModal"')

        # Buat gambar kamera resolusi besar (2000x1500) untuk menguji kompresi lokal & PDF
        big_img = PILImage.new('RGB', (2000, 1500), color=(40, 120, 200))
        buf1 = io.BytesIO()
        big_img.save(buf1, format='JPEG', quality=95)
        b64_photo_1 = 'data:image/jpeg;base64,' + base64.b64encode(buf1.getvalue()).decode('ascii')

        buf2 = io.BytesIO()
        big_img.save(buf2, format='PNG')
        photo_2_file = SimpleUploadedFile('kamera_2.png', buf2.getvalue(), content_type='image/png')

        today_str = timezone.localdate().strftime('%Y-%m-%d')
        post_res = self.client.post(url, {
            'date': today_str,
            'meal_time': 'Siang',
            'inspection_time': '12:00',
            'menu_name': 'Nasi Putih, Ayam Goreng Lengkuas, Sayur Asem, Buah Jeruk',
            'sample_count': 2,
            'photo_1_data': b64_photo_1,
            'photo_2': photo_2_file,
        }, follow=True)
        self.assertEqual(post_res.status_code, 200)

        qc = FoodQCInspection.objects.filter(date=timezone.localdate(), meal_time='Siang').first()
        self.assertIsNotNone(qc)
        self.assertTrue(bool(qc.photo_1))
        self.assertTrue(bool(qc.photo_2))
        self.assertTrue(bool(qc.pdf_file))

        # Pastikan PDF berhasil digenerate, memuat gambar (/Subtype /Image), dan ukurannya ringan (< 150 KB)
        pdf_res = self.client.get(reverse('food_qc_pdf', args=[qc.id]))
        self.assertEqual(pdf_res.status_code, 200)
        pdf_bytes = b''.join(pdf_res.streaming_content) if hasattr(pdf_res, 'streaming_content') else pdf_res.content
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))
        self.assertIn(b'/Subtype /Image', pdf_bytes)
        self.assertLess(len(pdf_bytes), 150 * 1024)

    def test_food_qc_form_and_pdf_include_kanit_asrama_signature_bottom_left(self):
        """Halaman & PDF QC Permakanan memuat blok Mengetahui, Kepala Unit Asrama, ( ADE SUGANDI ) beserta TTD di kiri bawah."""
        import zlib
        import re

        self.client.login(username='admin_kantin', password='password123')
        url = reverse('food_qc')

        # 1. Verifikasi halaman form QC menampilkan blok Kanit Asrama di sisi kiri sebelum blok Petugas QC
        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, 200)
        html = get_res.content.decode('utf-8')
        self.assertIn('id="qcKanitSignatureBlock"', html)
        self.assertIn('Mengetahui,', html)
        self.assertIn('Kepala Unit Asrama', html)
        self.assertIn('( ADE SUGANDI )', html)
        self.assertIn('ttd_kepala_asrama_transparent.png', html)
        self.assertLess(html.index('id="qcKanitSignatureBlock"'), html.index('id="sig_display_box"'))

        # 2. Simpan inspeksi QC tanpa foto -> PDF tetap memuat gambar TTD Kanit Asrama & teks pengesahan
        today_str = timezone.localdate().strftime('%Y-%m-%d')
        post_res = self.client.post(url, {
            'date': today_str,
            'meal_time': 'Pagi',
            'inspection_time': '07:00',
            'menu_name': 'Nasi Uduk, Telur Balado, Tempe Orek',
            'sample_count': 1,
        }, follow=True)
        self.assertEqual(post_res.status_code, 200)

        qc = FoodQCInspection.objects.filter(date=timezone.localdate(), meal_time='Pagi').first()
        self.assertIsNotNone(qc)

        pdf_res = self.client.get(reverse('food_qc_pdf', args=[qc.id]))
        self.assertEqual(pdf_res.status_code, 200)
        pdf_bytes = b''.join(pdf_res.streaming_content) if hasattr(pdf_res, 'streaming_content') else pdf_res.content
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))
        # Gambar TTD Kanit tersemat pada PDF
        self.assertIn(b'/Subtype /Image', pdf_bytes)
        self.assertLess(len(pdf_bytes), 150 * 1024)

        # Ekstrak seluruh stream teks PDF (ReportLab memakai ASCII85Decode + FlateDecode)
        import base64
        decoded_chunks = []
        for match in re.finditer(rb'stream[\r\n]+(.*?)[\r\n]*endstream', pdf_bytes, re.DOTALL):
            raw_stream = match.group(1).strip()
            candidates = [raw_stream]
            try:
                candidates.append(base64.a85decode(raw_stream, adobe=True))
            except Exception:
                pass
            for cand in candidates:
                try:
                    decoded_chunks.append(zlib.decompress(cand).decode('latin-1', errors='ignore'))
                except Exception:
                    decoded_chunks.append(cand.decode('latin-1', errors='ignore'))
        pdf_text = '\n'.join(decoded_chunks)
        self.assertIn('Mengetahui,', pdf_text)
        self.assertIn('Kepala Unit Asrama', pdf_text)
        self.assertIn('ADE SUGANDI', pdf_text)

    def test_super_admin_can_manage_qc_signature_and_names_and_non_admin_forbidden(self):
        """
        Super Admin dapat mengelola kolom TTD dan Nama di bawah TTD (kiri & kanan) pada QC Permakanan,
        perubahan tercermin pada form & PDF, dan pengguna non-Super Admin ditolak (403).
        """
        import base64
        import io
        import re
        import tempfile
        import zlib
        from PIL import Image as PILImage
        from django.test import override_settings

        def _extract_pdf_text(pdf_bytes):
            chunks = []
            for m in re.finditer(rb'stream[\r\n]+(.*?)[\r\n]*endstream', pdf_bytes, re.DOTALL):
                raw = m.group(1).strip()
                cands = [raw]
                try:
                    cands.append(base64.a85decode(raw, adobe=True))
                except Exception:
                    pass
                for cand in cands:
                    try:
                        chunks.append(zlib.decompress(cand).decode('latin-1', errors='ignore'))
                    except Exception:
                        chunks.append(cand.decode('latin-1', errors='ignore'))
            return '\n'.join(chunks)

        # Buat gambar TTD kustom PNG
        sig_im = PILImage.new('RGBA', (160, 60), (255, 255, 255, 0))
        sig_buf = io.BytesIO()
        sig_im.save(sig_buf, format='PNG')
        sig_png_bytes = sig_buf.getvalue()
        sig_b64 = 'data:image/png;base64,' + base64.b64encode(sig_png_bytes).decode('ascii')

        self.client.login(username='admin_kantin', password='password123')
        qc_url = reverse('food_qc')
        sig_setting_url = reverse('food_qc_signature_setting_update')

        # 1. Super Admin melihat tombol Kelola TTD & Nama, modal pengaturan, dan input nama Petugas QC
        get_admin = self.client.get(qc_url)
        self.assertEqual(get_admin.status_code, 200)
        self.assertContains(get_admin, 'id="btnOpenQCSigSettingModal"')
        self.assertContains(get_admin, 'id="qcSignatureSettingModal"')
        self.assertContains(get_admin, 'id="qcInspectorNameInput"')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                # 2. Super Admin mengubah Teks Atas, Jabatan, Nama di bawah TTD, NIP, Upload TTD, serta label & nama default kolom kanan
                sig_file = SimpleUploadedFile('ttd_kanit_baru.png', sig_png_bytes, content_type='image/png')
                res_upd = self.client.post(sig_setting_url, {
                    'show_kanit_block': '1',
                    'kanit_prefix': 'Disetujui oleh,',
                    'kanit_title': 'Plt. Kepala Unit Asrama',
                    'kanit_name': 'Budi Santoso, S.T.',
                    'kanit_nip': '19800101 200501 1 001',
                    'kanit_signature_image': sig_file,
                    'show_inspector_block': '1',
                    'inspector_title': 'Koordinator QC Permakanan',
                    'inspector_default_name': 'Siti Aminah',
                })
                self.assertEqual(res_upd.status_code, 302)

                setting = FoodQCSetting.get_settings()
                self.assertEqual(setting.kanit_prefix, 'Disetujui oleh,')
                self.assertEqual(setting.kanit_title, 'Plt. Kepala Unit Asrama')
                self.assertEqual(setting.kanit_name, 'Budi Santoso, S.T.')
                self.assertEqual(setting.formatted_kanit_nip, 'NIP. 19800101 200501 1 001')
                self.assertTrue(bool(setting.kanit_signature_image))
                self.assertFalse(setting.use_default_kanit_signature)
                self.assertEqual(setting.inspector_title, 'Koordinator QC Permakanan')
                self.assertEqual(setting.inspector_default_name, 'Siti Aminah')

                # Verifikasi tampil di form
                page_after = self.client.get(qc_url)
                self.assertContains(page_after, 'Disetujui oleh,')
                self.assertContains(page_after, 'Plt. Kepala Unit Asrama')
                self.assertContains(page_after, 'Budi Santoso, S.T.')
                self.assertContains(page_after, 'NIP. 19800101 200501 1 001')
                self.assertContains(page_after, 'Koordinator QC Permakanan')
                self.assertContains(page_after, 'Siti Aminah')

                # Simpan inspeksi QC dengan override nama di bawah TTD kanan oleh Super Admin
                today_str = timezone.localdate().strftime('%Y-%m-%d')
                self.client.post(qc_url, {
                    'date': today_str,
                    'meal_time': 'Sore',
                    'inspection_time': '17:30',
                    'menu_name': 'Nasi Putih, Ikan Bakar, Tumis Kangkung',
                    'sample_count': 1,
                    'inspector_name': 'Rahmat Hidayat',
                })
                qc = FoodQCInspection.objects.get(date=timezone.localdate(), meal_time='Sore')
                self.assertEqual(qc.inspector_name, 'Rahmat Hidayat')

                pdf_res = self.client.get(reverse('food_qc_pdf', args=[qc.id]))
                self.assertEqual(pdf_res.status_code, 200)
                pdf_bytes = b''.join(pdf_res.streaming_content) if hasattr(pdf_res, 'streaming_content') else pdf_res.content
                pdf_text = _extract_pdf_text(pdf_bytes)
                self.assertIn('Disetujui oleh,', pdf_text)
                self.assertIn('Plt. Kepala Unit Asrama', pdf_text)
                self.assertIn('BUDI SANTOSO, S.T.', pdf_text)
                self.assertIn('NIP. 19800101 200501 1 001', pdf_text)
                self.assertIn('Koordinator QC Permakanan', pdf_text)
                self.assertIn('RAHMAT HIDAYAT', pdf_text)

                # 3. Super Admin menggambar TTD langsung (Base64) & menyembunyikan kolom kiri lalu mengembalikan
                self.client.post(sig_setting_url, {
                    'show_kanit_block': '1',
                    'kanit_prefix': 'Mengetahui,',
                    'kanit_title': 'Kepala Unit Asrama',
                    'kanit_name': 'ADE SUGANDI',
                    'kanit_signature_data': sig_b64,
                    'show_inspector_block': '1',
                    'inspector_title': 'Petugas Quality Control',
                })
                setting.refresh_from_db()
                self.assertTrue(setting.kanit_signature_data.startswith('data:image/png;base64,'))

                # Sembunyikan kolom kiri
                self.client.post(sig_setting_url, {
                    'kanit_prefix': 'Mengetahui,',
                    'kanit_title': 'Kepala Unit Asrama',
                    'kanit_name': 'ADE SUGANDI',
                    'show_inspector_block': '1',
                    'inspector_title': 'Petugas Quality Control',
                })
                setting.refresh_from_db()
                self.assertFalse(setting.show_kanit_block)
                page_hidden = self.client.get(qc_url)
                self.assertNotContains(page_hidden, 'id="qcKanitSignatureBlock"')
                self.assertContains(page_hidden, 'id="qcInspectorSignatureBlock"')

                # 4. Non-Super-Admin (Viewer) tidak melihat modal/tombol & ditolak 403 saat POST pengaturan TTD
                self.client.logout()
                self.client.login(username='tamu_kantin', password='password123')
                denied = self.client.post(sig_setting_url, {
                    'show_kanit_block': '1',
                    'kanit_name': 'HACKER',
                })
                self.assertIn(denied.status_code, (302, 403))
                setting.refresh_from_db()
                self.assertNotEqual(setting.kanit_name, 'HACKER')


class FoodQCDynamicMasterTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_qc',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin QC Sadewa'
        )
        self.kitchen = User.objects.create_user(
            username='petugas_qc',
            password='password123',
            role='Kitchen',
            status='active',
            full_name='Petugas QC Dapur'
        )
        self.client = Client()

    def test_default_qc_categories_and_items_seeded_once(self):
        """Halaman QC otomatis melakukan seeder awal 3 kategori & 11 poin standar serta menampilkan kontrol Admin hanya untuk Admin."""
        self.client.login(username='admin_qc', password='password123')
        res = self.client.get(reverse('food_qc'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(FoodQCCategory.objects.count(), 3)
        self.assertEqual(FoodQCItem.objects.count(), 11)
        self.assertContains(res, 'openQCCategoryModal()')
        self.assertContains(res, 'openQCItemModal()')

        # Pengguna non-admin dapat melihat poin inspeksi tetapi tidak melihat tombol kelola Admin
        self.client.logout()
        self.client.login(username='petugas_qc', password='password123')
        res_non_admin = self.client.get(reverse('food_qc'))
        self.assertEqual(res_non_admin.status_code, 200)
        self.assertNotContains(res_non_admin, 'openQCCategoryModal()')
        self.assertNotContains(res_non_admin, 'id="qcCategoryModal"')

    def test_admin_can_crud_and_reorder_qc_category_and_item_with_target(self):
        """Admin dapat menambah, mengubah, mengurutkan, dan menghapus Kategori, Poin Inspeksi, serta Standar Kualitas (Target)."""
        self.client.login(username='admin_qc', password='password123')
        self.client.get(reverse('food_qc'))

        # 1. Tambah kategori baru
        res_add_cat = self.client.post(reverse('food_qc_category_create'), {
            'name': 'KEAMANAN PANGAN & SANITASI',
            'order': 40,
        })
        self.assertEqual(res_add_cat.status_code, 302)
        new_cat = FoodQCCategory.objects.filter(name='KEAMANAN PANGAN & SANITASI').first()
        self.assertIsNotNone(new_cat)

        # 2. Ubah nama kategori
        res_upd_cat = self.client.post(reverse('food_qc_category_update', args=[new_cat.id]), {
            'name': 'KEAMANAN PANGAN & SANITASI DAPUR',
        })
        self.assertEqual(res_upd_cat.status_code, 302)
        new_cat.refresh_from_db()
        self.assertEqual(new_cat.name, 'KEAMANAN PANGAN & SANITASI DAPUR')

        # 3. Reorder kategori naik
        res_reord_cat = self.client.post(reverse('food_qc_category_reorder', args=[new_cat.id]), {
            'direction': 'up',
        })
        self.assertEqual(res_reord_cat.status_code, 302)
        ordered_cats = list(FoodQCCategory.objects.order_by('order', 'id').values_list('id', flat=True))
        self.assertEqual(ordered_cats[-2], new_cat.id)

        # 4. Tambah poin inspeksi + standar kualitas (target) ke kategori baru
        res_add_item = self.client.post(reverse('food_qc_item_create'), {
            'category_id': new_cat.id,
            'name': 'Uji Cepat Formalin & Boraks',
            'target': 'Hasil test kit negatif (-) 100% bebas bahan berbahaya.',
            'order': 10,
        })
        self.assertEqual(res_add_item.status_code, 302)
        new_item = FoodQCItem.objects.filter(category=new_cat, name='Uji Cepat Formalin & Boraks').first()
        self.assertIsNotNone(new_item)

        # 5. Ubah poin inspeksi & standar kualitas (target)
        res_upd_item = self.client.post(reverse('food_qc_item_update', args=[new_item.id]), {
            'category_id': new_cat.id,
            'name': 'Uji Cepat Keamanan Bahan',
            'target': 'Bebas formalin, boraks & pewarna tekstil.',
        })
        self.assertEqual(res_upd_item.status_code, 302)
        new_item.refresh_from_db()
        self.assertEqual(new_item.name, 'Uji Cepat Keamanan Bahan')
        self.assertEqual(new_item.target, 'Bebas formalin, boraks & pewarna tekstil.')

        # 6. Simpan inspeksi QC menggunakan poin dinamis & verifikasi evaluasi status + PDF
        today_str = timezone.localdate().strftime('%Y-%m-%d')
        res_submit = self.client.post(reverse('food_qc'), {
            'date': today_str,
            'meal_time': 'Pagi',
            'inspection_time': '07:15',
            'menu_name': 'Nasi Uduk & Ayam Bakar',
            'sample_count': 2,
            'qc_items_submitted': '1',
            f'qc_item_{new_item.id}_status': 'G',
            f'qc_item_{new_item.id}_notes': 'Perlu verifikasi ulang batch tahu',
        }, follow=True)
        self.assertEqual(res_submit.status_code, 200)
        qc = FoodQCInspection.objects.get(date=timezone.localdate(), meal_time='Pagi')
        self.assertFalse(qc.is_all_passed)
        structured = qc.get_structured_items()
        matched_items = [it for c in structured for it in c['items'] if it['id'] == new_item.id]
        self.assertEqual(len(matched_items), 1)
        self.assertEqual(matched_items[0]['status'], 'G')
        self.assertEqual(matched_items[0]['notes'], 'Perlu verifikasi ulang batch tahu')

        # Pastikan halaman PDF tetap tergenerate valid meski memuat karakter khusus (&) pada kategori & target
        pdf_res = self.client.get(reverse('food_qc_pdf', args=[qc.id]))
        self.assertEqual(pdf_res.status_code, 200)
        pdf_bytes = b''.join(pdf_res.streaming_content) if hasattr(pdf_res, 'streaming_content') else pdf_res.content
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))

        # 7. Hapus poin inspeksi & kategori, pastikan tidak otomatis dibuat ulang (initialized flag tetap True)
        res_del_item = self.client.post(reverse('food_qc_item_delete', args=[new_item.id]))
        self.assertEqual(res_del_item.status_code, 302)
        self.assertFalse(FoodQCItem.objects.filter(id=new_item.id).exists())

        res_del_cat = self.client.post(reverse('food_qc_category_delete', args=[new_cat.id]))
        self.assertEqual(res_del_cat.status_code, 302)
        self.assertFalse(FoodQCCategory.objects.filter(id=new_cat.id).exists())

        # Hapus seluruh kategori pun tidak memicu seeder ulang
        for cat in list(FoodQCCategory.objects.all()):
            self.client.post(reverse('food_qc_category_delete', args=[cat.id]))
        self.assertEqual(FoodQCCategory.objects.count(), 0)
        res_empty = self.client.get(reverse('food_qc'))
        self.assertEqual(res_empty.status_code, 200)
        self.assertEqual(FoodQCCategory.objects.count(), 0)
        self.assertTrue(FoodQCSetting.get_settings().qc_items_initialized)

    def test_non_admin_forbidden_from_qc_master_endpoints(self):
        """Pengguna non-admin mendapat 403 Forbidden saat mengakses endpoint kelola kategori/poin QC."""
        self.client.login(username='admin_qc', password='password123')
        self.client.get(reverse('food_qc'))
        cat = FoodQCCategory.objects.first()
        item = FoodQCItem.objects.first()
        self.client.logout()

        self.client.login(username='petugas_qc', password='password123')
        endpoints = [
            (reverse('food_qc_category_create'), {'name': 'Hack Kategori'}),
            (reverse('food_qc_category_update', args=[cat.id]), {'name': 'Hack Edit'}),
            (reverse('food_qc_category_delete', args=[cat.id]), {}),
            (reverse('food_qc_category_reorder', args=[cat.id]), {'direction': 'down'}),
            (reverse('food_qc_item_create'), {'category_id': cat.id, 'name': 'Hack Poin', 'target': 'Hack'}),
            (reverse('food_qc_item_update', args=[item.id]), {'name': 'Hack', 'target': 'Hack'}),
            (reverse('food_qc_item_delete', args=[item.id]), {}),
            (reverse('food_qc_item_reorder', args=[item.id]), {'direction': 'down'}),
        ]
        for url, payload in endpoints:
            res = self.client.post(url, payload)
            self.assertEqual(res.status_code, 403, f"Expected 403 for {url}, got {res.status_code}")


class PaidFoodMultiOrderWorkflowTests(TestCase):
    def setUp(self):
        self.staff_kitchen = User.objects.create_user(
            username='chef_sadewa',
            password='password123',
            role='Kitchen',
            status='active',
            full_name='Chef Sadewa',
            phone_wa='08111222333'
        )
        self.buyer = User.objects.create_user(
            username='peserta_curug',
            password='password123',
            role='Viewer',
            status='active',
            full_name='Budi Santoso',
            phone_wa='081298765432'
        )
        self.item1 = PaidFoodItem.objects.create(
            name='Nasi Goreng Spesial',
            category='Makanan',
            price=25000,
            is_available=True
        )
        self.item2 = PaidFoodItem.objects.create(
            name='Es Jeruk Segar',
            category='Minuman',
            price=8000,
            is_available=True
        )
        self.item3 = PaidFoodItem.objects.create(
            name='Keripik Pisang Cokelat',
            category='Snack',
            price=15000,
            is_available=True
        )
        self.client = Client()

    def test_multi_order_submission_success(self):
        """Pemesan dapat memesan beberapa hidangan sekaligus (multi pesanan) dengan nomor HP/WA."""
        self.client.login(username='peserta_curug', password='password123')
        url = reverse('paid_food')

        import json
        items_payload = json.dumps([
            {'id': self.item1.id, 'qty': 2},
            {'id': self.item2.id, 'qty': 3},
        ])

        response = self.client.post(url, {
            'action': 'order',
            'items_json': items_payload,
            'buyer_phone': '081298765432',
            'room_info': 'Gedung Sadewa - Kamar 204',
        }, follow=True)

        self.assertEqual(response.status_code, 200)

        order = PaidFoodOrder.objects.filter(buyer=self.buyer).first()
        self.assertIsNotNone(order)
        # 2x25000 + 3x8000 = 50000 + 24000 = 74000
        self.assertEqual(int(order.total_price), 74000)
        self.assertEqual(order.buyer_phone, '081298765432')
        self.assertEqual(order.room_info, 'Gedung Sadewa - Kamar 204')
        self.assertEqual(order.status, PaidFoodOrder.STATUS_MENUNGGU)
        self.assertEqual(order.items.count(), 2)

    def test_confirm_order_by_kitchen_staff(self):
        """Penjual/Kitchen dapat mengonfirmasi pesanan sehingga berstatus Dikonfirmasi (siap bayar QRIS)."""
        order = PaidFoodOrder.objects.create(
            buyer=self.buyer,
            buyer_name='Budi Santoso',
            buyer_phone='081298765432',
            room_info='Kamar 204',
            total_price=25000,
            status=PaidFoodOrder.STATUS_MENUNGGU
        )
        PaidFoodOrderLine.objects.create(
            order=order,
            item=self.item1,
            unit_price=25000,
            quantity=1,
            subtotal=25000
        )

        self.client.login(username='chef_sadewa', password='password123')
        url = reverse('paid_food_orders')
        response = self.client.post(url, {
            'action': 'confirm_order',
            'order_id': order.id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, PaidFoodOrder.STATUS_DIKONFIRMASI)
        # Pesan chat konfirmasi otomatis terbuat
        self.assertTrue(order.chats.filter(message__contains='dikonfirmasi').exists())

    def test_kitchen_send_recommendation_when_menu_out_of_stock(self):
        """Jika stok habis, Kitchen dapat mengirimkan pesan rekomendasi makanan yang tersedia."""
        order = PaidFoodOrder.objects.create(
            buyer=self.buyer,
            buyer_name='Budi Santoso',
            buyer_phone='081298765432',
            room_info='Kamar 204',
            total_price=25000,
            status=PaidFoodOrder.STATUS_MENUNGGU
        )

        self.client.login(username='chef_sadewa', password='password123')
        url = reverse('paid_food_orders')
        response = self.client.post(url, {
            'action': 'send_recommendation',
            'order_id': order.id,
            'recommendation_note': 'Nasi Goreng habis. Rekomendasi: Mie Goreng Spesial atau Nasi Bakar Ayam.',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, PaidFoodOrder.STATUS_REKOMENDASI)
        self.assertIn('Nasi Goreng habis', order.recommendation_note)
        self.assertTrue(order.chats.filter(message__contains='[PEMBERITAHUAN KITCHEN]').exists())

    def test_buyer_confirm_and_proceed_order(self):
        """Pemesan dapat mengonfirmasi pesanan setelah menerima rekomendasi menu dari kitchen."""
        order = PaidFoodOrder.objects.create(
            buyer=self.buyer,
            buyer_name='Budi Santoso',
            buyer_phone='081298765432',
            room_info='Kamar 204',
            total_price=25000,
            status=PaidFoodOrder.STATUS_REKOMENDASI,
            recommendation_note='Tersedia Mie Goreng'
        )

        self.client.login(username='peserta_curug', password='password123')
        url = reverse('paid_food_orders')
        response = self.client.post(url, {
            'action': 'buyer_confirm',
            'order_id': order.id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, PaidFoodOrder.STATUS_DIKONFIRMASI)

    def test_buyer_cancel_order(self):
        """Pemesan dapat membatalkan pesanan jika menu habis atau tidak sesuai."""
        order = PaidFoodOrder.objects.create(
            buyer=self.buyer,
            buyer_name='Budi Santoso',
            buyer_phone='081298765432',
            room_info='Kamar 204',
            total_price=25000,
            status=PaidFoodOrder.STATUS_REKOMENDASI
        )

        self.client.login(username='peserta_curug', password='password123')
        url = reverse('paid_food_orders')
        response = self.client.post(url, {
            'action': 'cancel_order',
            'order_id': order.id,
            'cancel_reason': 'Menu yang diinginkan tidak tersedia',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        order.refresh_from_db()
        self.assertEqual(order.status, PaidFoodOrder.STATUS_BATAL)

    def test_paid_orders_view_invoice_barcode_modal_and_actions(self):
        """Halaman pesanan menampilkan tombol Tagihan & Scan QRIS saat dikonfirmasi, serta modal terkait."""
        order = PaidFoodOrder.objects.create(
            buyer=self.buyer,
            buyer_name='Budi Santoso',
            buyer_phone='081298765432',
            room_info='Kamar 204',
            total_price=25000,
            status=PaidFoodOrder.STATUS_DIKONFIRMASI
        )

        self.client.login(username='peserta_curug', password='password123')
        url = reverse('paid_food_orders')
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)

        self.assertContains(response, 'Tagihan &amp; Scan QRIS')
        self.assertContains(response, 'id="modalInvoiceBarcode"')
        self.assertContains(response, 'id="modalSendRecommendation"')
        self.assertContains(response, 'id="chatModal"')

    def test_paid_food_chat_api(self):
        """API chat dua arah (/api/food/orders/<pk>/chat/) dapat membaca riwayat dan mengirim pesan."""
        order = PaidFoodOrder.objects.create(
            buyer=self.buyer,
            buyer_name='Budi Santoso',
            buyer_phone='081298765432',
            room_info='Kamar 204',
            total_price=25000,
            status=PaidFoodOrder.STATUS_MENUNGGU
        )

        self.client.login(username='chef_sadewa', password='password123')
        url = reverse('api_food_chat', args=[order.id])

        # POST pesan dari kitchen
        post_res = self.client.post(url, {'message': 'Halo Mas Budi, pesanan segera kami siapkan.'}, content_type='application/json')
        self.assertEqual(post_res.status_code, 200)

        # GET riwayat pesan oleh pemesan
        self.client.login(username='peserta_curug', password='password123')
        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, 200)
        data = get_res.json()
        self.assertEqual(data['order_code'], order.order_code)
        self.assertEqual(len(data['messages']), 1)
        self.assertIn('segera kami siapkan', data['messages'][0]['message'])

    def test_admin_can_upload_and_replace_qris_image(self):
        """Admin dapat mengunggah dan mengganti QR Code pembayaran baru kapan saja."""
        self.client.login(username='chef_sadewa', password='password123') # Kitchen / Staff
        # Login sebagai admin
        admin_user = User.objects.create_user(
            username='admin_keuangan',
            password='password123',
            role='Admin',
            status='active',
            full_name='Bendahara Asrama'
        )
        self.client.login(username='admin_keuangan', password='password123')

        # 1. Upload QR Code pertama via /makanan/berbayar/
        url_store = reverse('paid_food')
        qr_file_1 = SimpleUploadedFile('qris_bank_dki.png', TINY_GIF, content_type='image/png')
        res1 = self.client.post(url_store, {
            'action': 'update_qris',
            'qris_image': qr_file_1,
            'is_qris_visible': '1',
        }, follow=True)
        self.assertEqual(res1.status_code, 200)

        ps = PaymentSetting.objects.first()
        self.assertIsNotNone(ps)
        self.assertTrue(bool(ps.qris_image))
        self.assertTrue(ps.is_qris_visible)
        old_filename = ps.qris_image.name

        # 2. Upload ulang / ganti QR Code kedua via /makanan/pesanan/
        url_orders = reverse('paid_food_orders')
        qr_file_2 = SimpleUploadedFile('qris_bca_baru.jpg', TINY_GIF, content_type='image/jpeg')
        res2 = self.client.post(url_orders, {
            'action': 'update_qris',
            'qris_image': qr_file_2,
            'is_qris_visible': '1',
        }, follow=True)
        self.assertEqual(res2.status_code, 200)

        ps.refresh_from_db()
        self.assertIn('qris_bca_baru', ps.qris_image.name)
        self.assertNotEqual(old_filename, ps.qris_image.name)

        # 3. Verifikasi tombol dan modal QR Code muncul di antarmuka admin
        res_get_store = self.client.get(url_store)
        self.assertContains(res_get_store, 'QR Code Pembayaran')
        self.assertContains(res_get_store, 'id="modalUploadQRIS"')

        res_get_orders = self.client.get(url_orders)
        self.assertContains(res_get_orders, 'QR Code Pembayaran')
        self.assertContains(res_get_orders, 'id="modalUploadQRIS"')

    def test_non_staff_cannot_upload_qris(self):
        """Pengguna biasa (Viewer / Pembeli) ditolak saat mencoba mengunggah QR Code."""
        self.client.login(username='peserta_curug', password='password123')
        url = reverse('paid_food')
        fake_file = SimpleUploadedFile('fake_qr.png', TINY_GIF, content_type='image/png')
        res = self.client.post(url, {
            'action': 'update_qris',
            'qris_image': fake_file,
        }, follow=True)
        self.assertEqual(res.status_code, 200)

        # Pastikan tidak ada PaymentSetting yang terbuat dari aksi user biasa
        ps = PaymentSetting.objects.first()
        if ps:
            self.assertFalse('fake_qr' in str(ps.qris_image))

    def test_public_food_qr_code_image_endpoint(self):
        """Endpoint /makanan/public-qr.png menghasilkan gambar PNG QR Code untuk pemesanan publik."""
        url = reverse('public_paid_food_qr_image')
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'image/png')
        self.assertTrue(res.content.startswith(b'\x89PNG\r\n\x1a\n'))

        # Download attachment
        res_dl = self.client.get(url + '?download=1')
        self.assertEqual(res_dl.status_code, 200)
        self.assertIn('attachment', res_dl['Content-Disposition'])

    def test_public_user_can_view_and_order_food_without_login(self):
        """Pengguna publik tanpa login dapat membuka katalog dan memesan makanan berbayar."""
        self.client.logout()
        url = reverse('public_paid_food')

        # 1. Buka katalog publik tanpa login
        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'Katalog Makanan &amp; Minuman Kantin')
        self.assertContains(get_res, 'Nasi Goreng Spesial')

        # 2. Pesan makanan tanpa login
        import json
        items_payload = json.dumps([
            {'id': self.item1.id, 'qty': 2},
        ])
        post_res = self.client.post(url, {
            'action': 'order',
            'items_json': items_payload,
            'buyer_name': 'Tamu Umum Asrama',
            'buyer_phone': '089988776655',
            'room_info': 'Kamar Melati 102',
        }, follow=True)

        self.assertEqual(post_res.status_code, 200)
        order = PaidFoodOrder.objects.filter(buyer_phone='089988776655').first()
        self.assertIsNotNone(order)
        self.assertIsNone(order.buyer) # Tidak login
        self.assertEqual(order.buyer_name, 'Tamu Umum Asrama')
        self.assertEqual(order.status, PaidFoodOrder.STATUS_MENUNGGU)
        self.assertEqual(int(order.total_price), 50000)

        # 3. Lacak status pesanan publik
        detail_url = reverse('public_paid_food_order_detail', args=[order.order_code])
        detail_res = self.client.get(detail_url)
        self.assertEqual(detail_res.status_code, 200)
        self.assertContains(detail_res, order.order_code)
        self.assertContains(detail_res, 'Menunggu Konfirmasi Penjual')

    def test_public_order_chat_api(self):
        """API chat publik (/api/food/public/orders/<order_code>/chat/) dapat diakses tanpa login."""
        self.client.logout()
        order = PaidFoodOrder.objects.create(
            buyer_name='Tamu Luar',
            buyer_phone='085566778899',
            room_info='Meja Kantin 04',
            total_price=25000,
            status=PaidFoodOrder.STATUS_MENUNGGU
        )
        url = reverse('api_public_food_chat', args=[order.order_code])

        # POST chat oleh tamu tanpa login
        post_res = self.client.post(url, {'message': 'Tolong cabenya dipisah ya mas.'}, content_type='application/json')
        self.assertEqual(post_res.status_code, 200)

        # GET riwayat chat
        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, 200)
        data = get_res.json()
        self.assertEqual(len(data['messages']), 1)
        self.assertIn('cabenya dipisah', data['messages'][0]['message'])

    def test_admin_has_share_food_link_and_qr_modal(self):
        """Admin memiliki tombol Share Link & QR Code dan modal bagikan tautan publik."""
        admin_user = User.objects.create_user(
            username='admin_share_tester',
            password='password123',
            role='Admin',
            status='active'
        )
        self.client.login(username='admin_share_tester', password='password123')

        res_store = self.client.get(reverse('paid_food'))
        self.assertEqual(res_store.status_code, 200)
        self.assertContains(res_store, 'Share Link &amp; QR Code')
        self.assertContains(res_store, 'id="modalShareFood"')
        self.assertContains(res_store, 'openShareFoodModal()')

        res_orders = self.client.get(reverse('paid_food_orders'))
        self.assertEqual(res_orders.status_code, 200)
        self.assertContains(res_orders, 'Share Link &amp; QR Code')
        self.assertContains(res_orders, 'id="modalShareFood"')
