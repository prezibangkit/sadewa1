from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import timedelta, date

from rooms.models import Building, Room
from facilitycare.models import FacilityMaintenanceReport
from facilitycare.pdf_generator import save_facility_care_pdf_file, generate_facility_care_pdf_bytes

User = get_user_model()


class FacilityMaintenanceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='teknisi1',
            password='password123',
            full_name='Budi Teknisi',
            role='Admin'
        )
        self.building = Building.objects.create(name='Gatotkaca', room_type='Standard', order=1)
        self.room1 = Room.objects.create(building=self.building, number='101', key='Gatotkaca-101')
        self.room2 = Room.objects.create(building=self.building, number='102', key='Gatotkaca-102')

        self.client = Client()
        self.client.force_login(self.user)

    def test_create_ac_report_and_auto_schedule(self):
        """Uji pembuatan laporan AC dan otomatis penjadwalan tanggal berikutnya."""
        report = FacilityMaintenanceReport.objects.create(
            officer=self.user,
            category='AC',
            check_date=date.today(),
            building=self.building,
            rooms=['101', '102'],
            bagian_lain='Lobby Lt 1',
            is_routine_maintenance=True,
            routine_checklist=['bersihkan_filter_evaporator', 'cek_freon', 'saluran_drain'],
            next_maintenance_date=date.today() + timedelta(days=90),
            is_repair_replace=True,
            repair_detail='Isi freon R32',
            status='Baik',
            notes='Kondisi dingin normal'
        )
        self.assertEqual(report.category, 'AC')
        self.assertEqual(len(report.rooms), 2)
        self.assertIn('Gatotkaca', report.location_summary)
        self.assertIn('Lobby Lt 1', report.location_summary)
        self.assertIsNotNone(report.next_maintenance_date)

        # Uji generate PDF
        save_facility_care_pdf_file(report)
        self.assertTrue(bool(report.pdf_file))
        self.assertGreater(report.pdf_file.size, 1000)

    def test_create_pompa_air_report(self):
        """Uji pembuatan laporan Pompa Air dengan lokasi manual."""
        report = FacilityMaintenanceReport.objects.create(
            officer=self.user,
            category='Pompa Air',
            check_date=date.today(),
            building=None,
            rooms=[],
            location_manual='Ruang Pompa Groundtank Barat',
            bagian_lain='Pipa distribusi & valve toren',
            is_routine_maintenance=True,
            routine_checklist=['strainer_filter', 'tekanan_air'],
            next_maintenance_date=date.today() + timedelta(days=30),
            status='Baik'
        )
        self.assertEqual(report.location_manual, 'Ruang Pompa Groundtank Barat')
        self.assertIn('Ruang Pompa Groundtank Barat', report.location_summary)

        pdf_bytes = generate_facility_care_pdf_bytes(report)
        self.assertGreater(len(pdf_bytes), 1000)

    def test_views_access_and_post(self):
        """Uji endpoint tampilan GET dan POST."""
        res_get = self.client.get('/pemeliharaan/perawatan-fasilitas/?tab=ac')
        self.assertEqual(res_get.status_code, 200)

        # POST Laporan Listrik
        post_data = {
            'category': 'Listrik',
            'building_id': str(self.building.id),
            'rooms': ['101'],
            'bagian_lain': 'Panel Distribusi SDP Lt. 1',
            'is_routine_maintenance': '1',
            'routine_checklist': ['panel_mcb', 'tegangan_beban'],
            'next_maintenance_date': (date.today() + timedelta(days=90)).strftime('%Y-%m-%d'),
            'status': 'Baik',
            'notes': 'Tegangan stabil',
        }
        res_post = self.client.post('/pemeliharaan/perawatan-fasilitas/', post_data, follow=True)
        self.assertEqual(res_post.status_code, 200)

        created = FacilityMaintenanceReport.objects.filter(category='Listrik').first()
        self.assertIsNotNone(created)
        self.assertEqual(created.building, self.building)
        self.assertTrue(bool(created.pdf_file))

        # Test view PDF
        res_pdf = self.client.get(f'/pemeliharaan/perawatan-fasilitas/{created.id}/pdf/')
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
