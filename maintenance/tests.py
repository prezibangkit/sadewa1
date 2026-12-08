import io
from PIL import Image
from django.test import TestCase, Client
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from accounts.models import User
from rooms.models import Building, Room
from maintenance.models import DamageReport


def create_test_image(filename="test_repair.png"):
    file = io.BytesIO()
    image = Image.new('RGB', (100, 100), color='green')
    image.save(file, 'PNG')
    file.seek(0)
    return SimpleUploadedFile(filename, file.read(), content_type='image/png')


class RepairReportTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.admin = User.objects.create_user(
            username='admin_test',
            password='password123',
            role=User.ADMIN,
            full_name='Admin Test Maintenance',
            status=User.STATUS_ACTIVE
        )
        self.teknisi = User.objects.create_user(
            username='teknisi_budi',
            password='password123',
            role=User.TEKNISI,
            full_name='Budi Teknisi Asrama',
            status=User.STATUS_ACTIVE
        )
        self.pelapor = User.objects.create_user(
            username='penghuni_andi',
            password='password123',
            role=User.USER,
            full_name='Andi Penghuni',
            status=User.STATUS_ACTIVE
        )

        self.building = Building.objects.create(name='Gatotkaca', visible=True)
        self.room = Room.objects.create(
            building=self.building,
            number='101',
            key='Gatotkaca-101',
            status=Room.STATUS_RUSAK,
            bed_count=2
        )

        # Buat laporan kerusakan masuk (menunggu)
        self.damage_report = DamageReport.objects.create(
            room=self.room,
            reporter=self.pelapor,
            reporter_name=self.pelapor.full_name,
            description='AC kamar bocor dan remote tidak berfungsi',
            progress=DamageReport.PROGRESS_MENUNGGU,
        )

    def test_repair_status_page_loads_for_authenticated_user(self):
        self.client.login(username='teknisi_budi', password='password123')
        response = self.client.get(reverse('repair_status'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Laporan & Status Perbaikan')
        self.assertContains(response, self.damage_report.code)
        self.assertContains(response, 'AC kamar bocor')
        self.assertIn('pending_damages', response.context)
        self.assertEqual(response.context['stats']['menunggu'], 1)
        # Pengaturan halaman harus ada
        self.assertContains(response, 'pageSizeSelect')
        self.assertContains(response, 'paginationNav')
        # Non-admin tidak boleh melihat tombol hapus masal
        self.assertNotContains(response, 'id="btnBulkDelete"')
        self.assertNotContains(response, 'id="checkAllDamages"')

    def test_repair_status_page_admin_features(self):
        self.client.login(username='admin_test', password='password123')
        response = self.client.get(reverse('repair_status'))
        self.assertEqual(response.status_code, 200)
        # Admin harus melihat tombol hapus masal dan checkbox
        self.assertContains(response, 'id="btnBulkDelete"')
        self.assertContains(response, 'id="checkAllDamages"')
        self.assertContains(response, 'pageSizeSelect')
        self.assertContains(response, 'paginationNav')

    def test_complete_damage_report_api_validation(self):
        self.client.login(username='teknisi_budi', password='password123')
        
        # Test missing action_taken
        res = self.client.post(
            reverse('api_complete_damage', kwargs={'pk': self.damage_report.pk}),
            data={'action_taken': ''}
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('error', res.json())

    def test_complete_damage_report_api_with_photo_and_officer(self):
        self.client.login(username='teknisi_budi', password='password123')
        
        test_photo = create_test_image('repair_proof.png')
        res = self.client.post(
            reverse('api_complete_damage', kwargs={'pk': self.damage_report.pk}),
            data={
                'action_taken': 'Telah dilakukan perbaikan pipa AC dan penggantian baterai remote.',
                'repair_photo': test_photo
            }
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('repair_officer'), 'Budi Teknisi Asrama')
        self.assertEqual(data.get('repair_officer_username'), 'teknisi_budi')

        # Verifikasi record database
        self.damage_report.refresh_from_db()
        self.assertEqual(self.damage_report.progress, DamageReport.PROGRESS_SELESAI)
        self.assertEqual(self.damage_report.repair_officer, self.teknisi)
        self.assertEqual(self.damage_report.repair_officer_name, 'Budi Teknisi Asrama')
        self.assertIn('Telah dilakukan perbaikan', self.damage_report.action_taken)
        self.assertTrue(bool(self.damage_report.repair_photo))
        self.assertIsNotNone(self.damage_report.completed_at)

        # Status kamar otomatis pulih kembali menjadi TERSEDIA karena tidak ada kerusakan lain
        self.room.refresh_from_db()
        self.assertEqual(self.room.status, Room.STATUS_TERSEDIA)

    def test_room_status_remains_rusak_if_another_damage_is_pending(self):
        # Buat laporan kerusakan kedua di kamar yang sama
        DamageReport.objects.create(
            room=self.room,
            reporter=self.pelapor,
            reporter_name=self.pelapor.full_name,
            description='Kran wastafel patah',
            progress=DamageReport.PROGRESS_MENUNGGU,
        )

        self.client.login(username='admin_test', password='password123')
        res = self.client.post(
            reverse('api_complete_damage', kwargs={'pk': self.damage_report.pk}),
            data={'action_taken': 'AC diperbaiki'}
        )
        self.assertEqual(res.status_code, 200)

        # Kamar masih harus STATUS_RUSAK karena kran wastafel belum diperbaiki
        self.room.refresh_from_db()
        self.assertEqual(self.room.status, Room.STATUS_RUSAK)

    def test_complete_damage_report_general_endpoint(self):
        self.client.login(username='admin_test', password='password123')
        test_photo = create_test_image('repair_general.png')
        res = self.client.post(
            reverse('api_complete_damage_general'),
            data={
                'report_id': self.damage_report.pk,
                'action_taken': 'Selesai ditangani oleh Admin',
                'repair_photo': test_photo
            }
        )
        self.assertEqual(res.status_code, 200)
        self.damage_report.refresh_from_db()
        self.assertEqual(self.damage_report.progress, DamageReport.PROGRESS_SELESAI)
        self.assertEqual(self.damage_report.repair_officer, self.admin)

    def test_repair_status_post_fallback(self):
        self.client.login(username='teknisi_budi', password='password123')
        test_photo = create_test_image('fallback.png')
        res = self.client.post(
            reverse('repair_status'),
            data={
                'report_id': self.damage_report.pk,
                'action_taken': 'Tindakan manual fallback sukses',
                'repair_photo': test_photo
            },
            follow=True
        )
        self.assertEqual(res.status_code, 200)
        self.damage_report.refresh_from_db()
        self.assertEqual(self.damage_report.progress, DamageReport.PROGRESS_SELESAI)
        self.assertEqual(self.damage_report.repair_officer, self.teknisi)

    def test_admin_bulk_delete_damage_reports(self):
        # Buat laporan kedua
        damage2 = DamageReport.objects.create(
            room=self.room,
            reporter=self.pelapor,
            reporter_name=self.pelapor.full_name,
            description='Lampu kamar redup',
            progress=DamageReport.PROGRESS_MENUNGGU,
        )

        self.client.login(username='admin_test', password='password123')
        res = self.client.post(
            reverse('api_delete_damages'),
            data={'ids': [self.damage_report.pk, damage2.pk]},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('deleted_count'), 2)

        # Pastikan data terhapus dari database
        self.assertFalse(DamageReport.objects.filter(pk=self.damage_report.pk).exists())
        self.assertFalse(DamageReport.objects.filter(pk=damage2.pk).exists())

        # Kamar otomatis kembali ke TERSEDIA
        self.room.refresh_from_db()
        self.assertEqual(self.room.status, Room.STATUS_TERSEDIA)

    def test_non_admin_cannot_delete_damage_reports(self):
        self.client.login(username='teknisi_budi', password='password123')
        res = self.client.post(
            reverse('api_delete_damages'),
            data={'ids': [self.damage_report.pk]},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 403)
        self.assertTrue(DamageReport.objects.filter(pk=self.damage_report.pk).exists())

    def test_admin_single_delete_damage_report(self):
        self.client.login(username='admin_test', password='password123')
        res = self.client.delete(
            reverse('api_delete_damage', kwargs={'pk': self.damage_report.pk})
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(DamageReport.objects.filter(pk=self.damage_report.pk).exists())
        self.room.refresh_from_db()
        self.assertEqual(self.room.status, Room.STATUS_TERSEDIA)

    def test_repair_status_view_delete_action_fallback(self):
        self.client.login(username='admin_test', password='password123')
        res = self.client.post(
            reverse('repair_status'),
            data={
                'action': 'delete',
                'selected_ids': [self.damage_report.pk]
            },
            follow=True
        )
        self.assertEqual(res.status_code, 200)
        self.assertFalse(DamageReport.objects.filter(pk=self.damage_report.pk).exists())

    def test_repair_status_export_excel_and_pdf(self):
        """
        Menguji fitur export data status perbaikan ke Excel dan PDF.
        """
        self.client.login(username='admin_test', password='password123')

        # 1. Export Excel
        res_excel = self.client.get(reverse('repair_status_export'), {'format': 'excel'})
        self.assertEqual(res_excel.status_code, 200)
        self.assertIn('spreadsheetml', res_excel.get('Content-Type'))
        self.assertTrue(len(res_excel.content) > 1000)

        # 2. Export PDF
        res_pdf = self.client.get(reverse('repair_status_export'), {'format': 'pdf'})
        self.assertEqual(res_pdf.status_code, 200)
        self.assertIn('application/pdf', res_pdf.get('Content-Type'))
        self.assertTrue(len(res_pdf.content) > 1000)

        # 3. Export dengan filter checklist selected_ids
        res_sel = self.client.get(reverse('repair_status_export'), {
            'format': 'excel',
            'selected_ids': str(self.damage_report.pk)
        })
        self.assertEqual(res_sel.status_code, 200)
        self.assertTrue(len(res_sel.content) > 1000)

    def test_repair_status_page_has_export_and_bulk_delete_controls(self):
        """
        Memastikan halaman status perbaikan memiliki kontrol tombol export,
        checkbox checklist, dan navigasi paginasi.
        """
        self.client.login(username='admin_test', password='password123')
        res = self.client.get(reverse('repair_status'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Export Excel')
        self.assertContains(res, 'Export PDF')
        self.assertContains(res, 'id="btnBulkDelete"')
        self.assertContains(res, 'id="checkAllDamages"')
        self.assertContains(res, 'id="pageSizeSelect"')
        self.assertContains(res, 'id="paginationNav"')

    def test_update_damage_status_api(self):
        """
        Menguji perubahan status laporan kerusakan menjadi 'Sedang Dikerjakan'
        dan kembali ke 'Menunggu Penanganan'.
        """
        self.client.login(username='teknisi_budi', password='password123')

        # 1. Update ke 'on_process' (Sedang Dikerjakan)
        res = self.client.post(
            reverse('api_update_damage_status', kwargs={'pk': self.damage_report.pk}),
            data={'status': 'on_process'},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('progress'), 'on_process')
        self.assertEqual(data.get('progress_display'), 'Sedang Dikerjakan (On Process)')

        self.damage_report.refresh_from_db()
        self.assertEqual(self.damage_report.progress, DamageReport.PROGRESS_ON_PROCESS)
        self.assertEqual(self.damage_report.repair_officer, self.teknisi)

        # 2. Update kembali ke 'menunggu' (Menunggu Penanganan)
        res2 = self.client.post(
            reverse('api_update_damage_status', kwargs={'pk': self.damage_report.pk}),
            data={'status': 'menunggu'},
            content_type='application/json'
        )
        self.assertEqual(res2.status_code, 200)
        self.damage_report.refresh_from_db()
        self.assertEqual(self.damage_report.progress, DamageReport.PROGRESS_MENUNGGU)

    def test_damage_report_auto_completes_when_action_taken_present(self):
        """
        Menguji bahwa jika sudah ada laporan perbaikan (action_taken),
        status otomatis menjadi 'selesai' (Selesai Diperbaiki)
        dan tidak dapat diubah kembali ke status menunggu/on_process.
        """
        self.client.login(username='teknisi_budi', password='password123')

        # Submit laporan perbaikan
        self.damage_report.action_taken = 'Perbaikan pipa AC telah tuntas dilakukan.'
        self.damage_report.save()

        self.damage_report.refresh_from_db()
        self.assertEqual(self.damage_report.progress, DamageReport.PROGRESS_SELESAI)
        self.assertIsNotNone(self.damage_report.completed_at)

        # Coba ubah status laporan yang sudah selesai
        res = self.client.post(
            reverse('api_update_damage_status', kwargs={'pk': self.damage_report.pk}),
            data={'status': 'on_process'},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('error', res.json())

    def test_repair_status_date_period_filter_and_export(self):
        """
        Menguji filter periode tanggal pada halaman dan export Excel / PDF.
        """
        self.client.login(username='admin_test', password='password123')

        today_str = timezone.localdate().strftime('%Y-%m-%d')
        res = self.client.get(reverse('repair_status'), {'start_date': today_str, 'end_date': today_str})
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'filterStartDate')
        self.assertContains(res, 'filterEndDate')

        # Export Excel dengan periode tanggal
        res_excel = self.client.get(reverse('repair_status_export'), {
            'format': 'excel',
            'start_date': today_str,
            'end_date': today_str,
        })
        self.assertEqual(res_excel.status_code, 200)
        self.assertTrue(len(res_excel.content) > 1000)

        # Export PDF dengan periode tanggal
        res_pdf = self.client.get(reverse('repair_status_export'), {
            'format': 'pdf',
            'start_date': today_str,
            'end_date': today_str,
        })
        self.assertEqual(res_pdf.status_code, 200)
        self.assertTrue(len(res_pdf.content) > 1000)

    def test_signatures_in_page_and_exports(self):
        """
        Menguji bahwa kolom tanda tangan Kepala Unit Asrama (ADE SUGANDI)
        dan Pembuat Laporan hanya tersemat saat export Excel dan PDF (tidak di halaman web),
        serta catatan cetak otomatis diletakkan pada bagian footer.
        """
        self.client.login(username='admin_test', password='password123')

        # 1. Halaman web repair_status TIDAK menampilkan blok tanda tangan
        res_page = self.client.get(reverse('repair_status'))
        self.assertEqual(res_page.status_code, 200)
        self.assertNotContains(res_page, 'ttd_kepala_asrama.png')
        self.assertNotContains(res_page, 'ADE SUGANDI')

        # 2. Export Excel memuat tanda tangan Ade Sugandi & Pembuat Laporan serta catatan footer
        import openpyxl
        res_excel = self.client.get(reverse('repair_status_export'), {'format': 'excel'})
        self.assertEqual(res_excel.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(res_excel.content))
        ws = wb.active
        # Ambil seluruh nilai teks di sheet
        sheet_text = " ".join([str(cell.value) for row in ws.iter_rows() for cell in row if cell.value is not None])
        self.assertIn('Kepala Unit Asrama', sheet_text)
        self.assertIn('ADE SUGANDI', sheet_text)
        self.assertIn('Pembuat Laporan', sheet_text)
        self.assertIn('Admin Test Maintenance', sheet_text)
        self.assertIn('Dicetak otomatis dari Sistem Administrasi dan Sewa Asrama (SADEWA) BP3 Curug', sheet_text)

        # 3. Export PDF memuat file PDF valid
        res_pdf = self.client.get(reverse('repair_status_export'), {'format': 'pdf'})
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF'))
        self.assertTrue(len(res_pdf.content) > 1000)

    def test_damage_report_form_has_camera_and_gallery_controls(self):
        self.client.login(username='admin_test', password='password123')
        res = self.client.get(reverse('damage_report'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Ambil Foto Langsung')
        self.assertContains(res, 'Pilih dari Galeri')
        self.assertContains(res, 'id="damage_gallery_input"')
        self.assertContains(res, 'id="damage_camera_input"')
        self.assertContains(res, 'capture="environment"')
        self.assertContains(res, 'id="damage_photo_data"')
        self.assertContains(res, 'id="damageCameraModal"')

    def test_damage_report_accepts_gallery_native_camera_and_base64_photo(self):
        import base64
        self.client.login(username='admin_test', password='password123')

        # 1. Unggah foto dari galeri (damage_photo)
        res_gallery = self.client.post(reverse('damage_report'), data={
            'other_area': 'Koridor Lt 2',
            'description': 'Lampu koridor redup (foto galeri)',
            'damage_photo': create_test_image('gallery_damage.png'),
        })
        self.assertEqual(res_gallery.status_code, 302)
        rep_gallery = DamageReport.objects.filter(description__contains='foto galeri').first()
        self.assertIsNotNone(rep_gallery)
        self.assertTrue(bool(rep_gallery.damage_photo))
        rep_gallery.damage_photo.delete(save=False)

        # 2. Unggah foto dari kamera native perangkat (damage_photo_camera)
        res_native = self.client.post(reverse('damage_report'), data={
            'other_area': 'Lobby Gedung',
            'description': 'Keramik retak (kamera native)',
            'damage_photo_camera': create_test_image('native_cam_damage.png'),
        })
        self.assertEqual(res_native.status_code, 302)
        rep_native = DamageReport.objects.filter(description__contains='kamera native').first()
        self.assertIsNotNone(rep_native)
        self.assertTrue(bool(rep_native.damage_photo))
        rep_native.damage_photo.delete(save=False)

        # 3. Unggah foto hasil kamera langsung WebRTC (base64 data URL)
        img_buf = io.BytesIO()
        Image.new('RGB', (80, 80), color='red').save(img_buf, format='JPEG')
        b64_payload = 'data:image/jpeg;base64,' + base64.b64encode(img_buf.getvalue()).decode('ascii')
        res_cam = self.client.post(reverse('damage_report'), data={
            'other_area': 'Musholla',
            'description': 'Kran wudhu bocor (kamera langsung)',
            'damage_photo_data': b64_payload,
        })
        self.assertEqual(res_cam.status_code, 302)
        rep_cam = DamageReport.objects.filter(description__contains='kamera langsung').first()
        self.assertIsNotNone(rep_cam)
        self.assertTrue(bool(rep_cam.damage_photo))
        self.assertTrue(rep_cam.damage_photo.name.endswith('.jpg'))
        rep_cam.damage_photo.delete(save=False)

    def test_repair_status_has_camera_and_gallery_controls_and_accepts_camera_uploads(self):
        import base64
        self.client.login(username='teknisi_budi', password='password123')

        # 1. Halaman status perbaikan memuat tombol Kamera Langsung & Galeri untuk bukti hasil perbaikan
        res = self.client.get(reverse('repair_status'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Ambil Foto Langsung')
        self.assertContains(res, 'Pilih dari Galeri')
        self.assertContains(res, 'id="repairPhotoInput"')
        self.assertContains(res, 'id="repairCameraInput"')
        self.assertContains(res, 'capture="environment"')
        self.assertContains(res, 'id="repairPhotoData"')
        self.assertContains(res, 'id="repairCameraModal"')

        # 2. API penyelesaian perbaikan menerima foto base64 dari kamera langsung (repair_photo_data)
        img_buf = io.BytesIO()
        Image.new('RGB', (80, 80), color='blue').save(img_buf, format='JPEG')
        b64_payload = 'data:image/jpeg;base64,' + base64.b64encode(img_buf.getvalue()).decode('ascii')

        res_api = self.client.post(
            reverse('api_complete_damage', kwargs={'pk': self.damage_report.pk}),
            data={
                'action_taken': 'Perbaikan selesai dengan foto kamera langsung.',
                'repair_photo_data': b64_payload,
            }
        )
        self.assertEqual(res_api.status_code, 200)
        self.damage_report.refresh_from_db()
        self.assertTrue(bool(self.damage_report.repair_photo))
        self.assertTrue(self.damage_report.repair_photo.name.endswith('.jpg'))
        self.damage_report.repair_photo.delete(save=False)

        # 3. POST fallback repair_status menerima foto kamera native (repair_photo_camera)
        rep2 = DamageReport.objects.create(
            other_area='Koridor Lt 1',
            reporter=self.pelapor,
            reporter_name=self.pelapor.full_name,
            description='Saklar lampu rusak',
            progress=DamageReport.PROGRESS_MENUNGGU,
        )
        res_post = self.client.post(
            reverse('repair_status'),
            data={
                'report_id': rep2.pk,
                'action_taken': 'Saklar sudah diganti baru (kamera native).',
                'repair_photo_camera': create_test_image('repair_native_cam.png'),
            }
        )
        self.assertEqual(res_post.status_code, 302)
        rep2.refresh_from_db()
        self.assertEqual(rep2.progress, DamageReport.PROGRESS_SELESAI)
        self.assertTrue(bool(rep2.repair_photo))
        rep2.repair_photo.delete(save=False)
