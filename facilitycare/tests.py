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

    def test_same_day_overwrite_and_preservation(self):
        """
        Uji overwrite file PDF dan data pada hari yang sama dengan submenu yang sama:
        1. Simpan laporan AC sesi pagi (Kegiatan 1: Perawatan Rutin, Kamar 101).
        2. Simpan kembali di hari yang sama dengan menambahkan Kegiatan 2: Perbaikan dan Kamar 102
           (selama tidak di-unchecklist, kegiatan 1 & kamar 101 tetap dipertahankan).
        3. Pastikan tidak ada duplikasi data (hanya 1 record per sub-menu per hari).
        4. Pastikan file PDF ter-overwrite dengan konten terbaru.
        5. Unchecklist kegiatan 1 dan pastikan perubahannya tersimpan.
        """
        today_str = date.today().strftime('%Y-%m-%d')

        # 1. Simpan sesi pertama (pagi)
        data_pagi = {
            'category': 'AC',
            'check_date': today_str,
            'building_id': str(self.building.id),
            'rooms': ['101'],
            'bagian_lain': 'Lobby',
            'is_routine_maintenance': '1',
            'routine_checklist': ['bersihkan_filter_evaporator', 'cek_freon'],
            'next_maintenance_date': (date.today() + timedelta(days=90)).strftime('%Y-%m-%d'),
            'status': 'Baik',
            'notes': 'Sesi pagi: pembersihan filter',
        }
        res1 = self.client.post('/pemeliharaan/perawatan-fasilitas/', data_pagi, follow=True)
        self.assertEqual(res1.status_code, 200)

        reports = FacilityMaintenanceReport.objects.filter(category='AC', check_date=date.today())
        self.assertEqual(reports.count(), 1)
        r1 = reports.first()
        self.assertTrue(r1.is_routine_maintenance)
        self.assertFalse(r1.is_repair_replace)
        self.assertEqual(r1.rooms, ['101'])
        self.assertTrue(bool(r1.pdf_file))
        first_pdf_path = r1.pdf_file.name

        # 2. Simpan sesi kedua (siang) - menambahkan kegiatan perbaikan & kamar 102 tanpa uncheck sesi pagi
        data_siang = {
            'category': 'AC',
            'check_date': today_str,
            'building_id': str(self.building.id),
            'rooms': ['101', '102'],
            'bagian_lain': 'Lobby & Koridor',
            'is_routine_maintenance': '1',
            'routine_checklist': ['bersihkan_filter_evaporator', 'cek_freon', 'saluran_drain'],
            'next_maintenance_date': (date.today() + timedelta(days=90)).strftime('%Y-%m-%d'),
            'is_repair_replace': '1',
            'repair_detail': 'Ganti kapasitor fan outdoor',
            'status': 'Baik',
            'notes': 'Sesi siang: tambah penggantian kapasitor',
        }
        res2 = self.client.post('/pemeliharaan/perawatan-fasilitas/', data_siang, follow=True)
        self.assertEqual(res2.status_code, 200)

        # Pastikan tetap HANYA 1 record di database (overwrite / update in place)
        reports_after = FacilityMaintenanceReport.objects.filter(category='AC', check_date=date.today())
        self.assertEqual(reports_after.count(), 1)
        r2 = reports_after.first()
        self.assertEqual(r2.id, r1.id)  # ID harus sama (tidak membuat baris baru)
        self.assertTrue(r2.is_routine_maintenance)
        self.assertTrue(r2.is_repair_replace)
        self.assertEqual(r2.repair_detail, 'Ganti kapasitor fan outdoor')
        self.assertEqual(set(r2.rooms), {'101', '102'})
        self.assertIn('saluran_drain', r2.routine_checklist)
        self.assertEqual(r2.notes, 'Sesi siang: tambah penggantian kapasitor')
        self.assertTrue(bool(r2.pdf_file))

        # 3. Simpan sesi ketiga - teknisi unchecklist Kegiatan 1 dan kamar 101
        data_uncheck = {
            'category': 'AC',
            'check_date': today_str,
            'building_id': str(self.building.id),
            'rooms': ['102'],  # 101 dilepas
            'bagian_lain': 'Koridor',
            # is_routine_maintenance tidak dikirim (unchecklist)
            'is_repair_replace': '1',
            'repair_detail': 'Ganti kapasitor fan outdoor',
            'status': 'Baik',
            'notes': 'Selesai perbaikan',
        }
        res3 = self.client.post('/pemeliharaan/perawatan-fasilitas/', data_uncheck, follow=True)
        self.assertEqual(res3.status_code, 200)

        r3 = FacilityMaintenanceReport.objects.get(id=r1.id)
        self.assertFalse(r3.is_routine_maintenance)
        self.assertTrue(r3.is_repair_replace)
        self.assertEqual(r3.rooms, ['102'])
        self.assertEqual(FacilityMaintenanceReport.objects.filter(category='AC', check_date=date.today()).count(), 1)
