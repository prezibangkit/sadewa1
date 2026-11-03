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
