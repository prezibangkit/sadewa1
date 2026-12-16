from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import timedelta, date

from rooms.models import Building, Room
from facilitycare.models import FacilityMaintenanceReport, FacilityCareActivityItem
from facilitycare.services import ensure_default_facility_activities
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

    def test_account_isolation_and_pdf_view_permission(self):
        """
        Uji isolasi akun dan izin melihat berkas PDF:
        1. Teknisi 1 (user1) dan Teknisi 2 (user2) masing-masing menyimpan laporan AC hari ini.
        2. Keduanya memiliki berkas PDF mandiri dengan nama akun masing-masing.
        3. Teknisi 1 HANYA dapat melihat file PDF miliknya sendiri (mencoba buka PDF Teknisi 2 -> 403 Forbidden).
        4. Teknisi 2 HANYA dapat melihat file PDF miliknya sendiri (mencoba buka PDF Teknisi 1 -> 403 Forbidden).
        5. Pada tab Riwayat, Teknisi 1 hanya melihat laporannya sendiri, Teknisi 2 hanya melihat laporannya sendiri.
        6. Admin dapat melihat kedua dokumen untuk keperluan pengawasan.
        """
        user1 = User.objects.create_user(
            username='teknisi_budi',
            password='password123',
            full_name='Budi Teknisi',
            role='Teknisi',
            status='active'
        )
        user2 = User.objects.create_user(
            username='teknisi_joko',
            password='password123',
            full_name='Joko Teknisi',
            role='Teknisi',
            status='active'
        )
        admin_user = User.objects.create_user(
            username='kanit_ade',
            password='password123',
            full_name='Ade Sugandi',
            role='Admin',
            status='active'
        )

        from access.models import MenuPermission
        from access.permissions import get_role_view_permission, can_view
        MenuPermission.objects.update_or_create(
            role='Teknisi',
            menu_key='facility_care',
            defaults={'custom_allowed': True}
        )
        MenuPermission.objects.update_or_create(
            role='Teknisi',
            menu_key='tbl_facility_care',
            defaults={'custom_allowed': True}
        )

        today_str = date.today().strftime('%Y-%m-%d')

        # 1. Teknisi 1 menyimpan laporan AC
        client1 = Client()
        client1.force_login(user1)
        data_budi = {
            'category': 'AC',
            'check_date': today_str,
            'building_id': str(self.building.id),
            'rooms': ['101'],
            'bagian_lain': 'Lobby Lt 1',
            'is_routine_maintenance': '1',
            'routine_checklist': ['bersihkan_filter_evaporator'],
            'next_maintenance_date': (date.today() + timedelta(days=90)).strftime('%Y-%m-%d'),
            'status': 'Baik',
            'notes': 'Laporan oleh Budi',
        }
        res_budi = client1.post('/pemeliharaan/perawatan-fasilitas/', data_budi, follow=True)
        self.assertEqual(res_budi.status_code, 200)

        rep_budi = FacilityMaintenanceReport.objects.filter(officer=user1, category='AC', check_date=date.today()).first()
        self.assertIsNotNone(rep_budi)
        self.assertIn('TEKNISI_BUDI', rep_budi.pdf_file.name)

        # 2. Teknisi 2 menyimpan laporan AC pada hari yang sama
        client2 = Client()
        client2.force_login(user2)
        data_joko = {
            'category': 'AC',
            'check_date': today_str,
            'building_id': str(self.building.id),
            'rooms': ['102'],
            'bagian_lain': 'Ruang Rapat',
            'is_repair_replace': '1',
            'repair_detail': 'Ganti kapasitor fan',
            'status': 'Baik',
            'notes': 'Laporan oleh Joko',
        }
        res_joko = client2.post('/pemeliharaan/perawatan-fasilitas/', data_joko, follow=True)
        self.assertEqual(res_joko.status_code, 200)

        rep_joko = FacilityMaintenanceReport.objects.filter(officer=user2, category='AC', check_date=date.today()).first()
        self.assertIsNotNone(rep_joko)
        self.assertIn('TEKNISI_JOKO', rep_joko.pdf_file.name)

        # Pastikan ada 2 file PDF dan 2 record terpisah
        self.assertNotEqual(rep_budi.id, rep_joko.id)
        self.assertNotEqual(rep_budi.pdf_file.name, rep_joko.pdf_file.name)

        # 3. Validasi Hak Akses PDF: Budi melihat PDF miliknya sendiri -> 200 OK
        res_pdf_budi_own = client1.get(f'/pemeliharaan/perawatan-fasilitas/{rep_budi.id}/pdf/')
        self.assertEqual(res_pdf_budi_own.status_code, 200)
        self.assertEqual(res_pdf_budi_own['Content-Type'], 'application/pdf')

        # Budi mencoba melihat PDF milik Joko -> 403 Forbidden!
        res_pdf_budi_other = client1.get(f'/pemeliharaan/perawatan-fasilitas/{rep_joko.id}/pdf/')
        self.assertEqual(res_pdf_budi_other.status_code, 403)

        # 4. Validasi Hak Akses PDF: Joko melihat PDF miliknya sendiri -> 200 OK
        res_pdf_joko_own = client2.get(f'/pemeliharaan/perawatan-fasilitas/{rep_joko.id}/pdf/')
        self.assertEqual(res_pdf_joko_own.status_code, 200)
        self.assertEqual(res_pdf_joko_own['Content-Type'], 'application/pdf')

        # Joko mencoba melihat PDF milik Budi -> 403 Forbidden!
        res_pdf_joko_other = client2.get(f'/pemeliharaan/perawatan-fasilitas/{rep_budi.id}/pdf/')
        self.assertEqual(res_pdf_joko_other.status_code, 403)

        # 5. Validasi Tab Riwayat: Teknisi hanya melihat data milik akun masing-masing
        res_history_budi = client1.get('/pemeliharaan/perawatan-fasilitas/?tab=riwayat')
        self.assertEqual(res_history_budi.status_code, 200)
        reports_in_budi = list(res_history_budi.context['reports'])
        self.assertIn(rep_budi, reports_in_budi)
        self.assertNotIn(rep_joko, reports_in_budi)

        res_history_joko = client2.get('/pemeliharaan/perawatan-fasilitas/?tab=riwayat')
        self.assertEqual(res_history_joko.status_code, 200)
        reports_in_joko = list(res_history_joko.context['reports'])
        self.assertIn(rep_joko, reports_in_joko)
        self.assertNotIn(rep_budi, reports_in_joko)

        # 6. Admin dapat melihat kedua berkas PDF dan semua laporan
        client_admin = Client()
        client_admin.force_login(admin_user)

        res_admin_budi = client_admin.get(f'/pemeliharaan/perawatan-fasilitas/{rep_budi.id}/pdf/')
        self.assertEqual(res_admin_budi.status_code, 200)

        res_admin_joko = client_admin.get(f'/pemeliharaan/perawatan-fasilitas/{rep_joko.id}/pdf/')
        self.assertEqual(res_admin_joko.status_code, 200)

        res_history_admin = client_admin.get('/pemeliharaan/perawatan-fasilitas/?tab=riwayat')
        reports_in_admin = list(res_history_admin.context['reports'])
        self.assertIn(rep_budi, reports_in_admin)
        self.assertIn(rep_joko, reports_in_admin)

    def test_room_next_maintenance_date_and_early_warning(self):
        """
        Uji tampilan tanggal perawatan berikutnya di bawah nomor kamar dan deteksi perawatan lebih awal:
        1. Buat laporan AC untuk kamar 101 dengan tanggal perawatan berikutnya 90 hari ke depan.
        2. Buka halaman perawatan fasilitas.
        3. Pastikan objek kamar 101 memiliki ac_next_date dan is_ac_early bernilai True.
        4. Pastikan kamar 102 yang belum dilakukan perawatan memiliki ac_next_date = None dan is_ac_early = False.
        5. Pastikan konten HTML memuat data-is-early="1", data-next-formatted, dan teks tanggal perawatan di bawah nomor kamar.
        """
        future_date = date.today() + timedelta(days=90)
        report = FacilityMaintenanceReport.objects.create(
            officer=self.user,
            category='AC',
            check_date=date.today(),
            building=self.building,
            rooms=['101'],
            is_routine_maintenance=True,
            next_maintenance_date=future_date,
            status='Baik'
        )

        res = self.client.get('/pemeliharaan/perawatan-fasilitas/?tab=ac')
        self.assertEqual(res.status_code, 200)

        # Temukan kamar 101 dan 102 pada konteks buildings
        buildings = res.context['buildings']
        bldg = next(b for b in buildings if b.id == self.building.id)
        room101 = next(r for r in bldg.rooms.all() if r.number == '101')
        room102 = next(r for r in bldg.rooms.all() if r.number == '102')

        self.assertIsNotNone(room101.ac_next_date)
        self.assertEqual(room101.ac_next_date, future_date.strftime('%Y-%m-%d'))
        self.assertTrue(room101.is_ac_early)
        self.assertIsNotNone(room101.ac_next_formatted)

        self.assertIsNone(room102.ac_next_date)
        self.assertFalse(room102.is_ac_early)

        # Periksa isi HTML
        content = res.content.decode('utf-8')
        self.assertIn('data-is-early="1"', content)
        self.assertIn(room101.ac_next_formatted, content)
        self.assertIn("handleRoomCheckboxClick(this, 'ac')", content)


class FacilityCareActivityManagementTests(TestCase):
    def setUp(self):
        from access.models import MenuPermission

        self.admin = User.objects.create_user(
            username='admin_fc_act',
            password='password123',
            full_name='Admin Fasilitas',
            role='Admin',
            is_superuser=True,
        )
        self.teknisi = User.objects.create_user(
            username='teknisi_fc_act',
            password='password123',
            full_name='Teknisi Fasilitas',
            role='Teknisi',
            status='active',
        )
        MenuPermission.objects.update_or_create(
            role='Teknisi', menu_key='facility_care', defaults={'custom_allowed': True}
        )
        MenuPermission.objects.update_or_create(
            role='Teknisi', menu_key='tbl_facility_care', defaults={'custom_allowed': True}
        )
        self.building = Building.objects.create(name='Arjuna', room_type='Executive', order=1)
        self.room1 = Room.objects.create(building=self.building, number='101', key='Arjuna-101')

    def test_admin_can_add_edit_reorder_and_delete_activities(self):
        import json
        from django.urls import reverse

        self.client.force_login(self.admin)

        # Buka halaman awal -> 12 kegiatan bawaan (4 per kategori) otomatis terinisialisasi
        page = self.client.get(reverse('facility_care'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="btnAddFcActivity_ac"')
        self.assertContains(page, 'id="fcActivityModal"')
        self.assertEqual(FacilityCareActivityItem.objects.filter(category='AC').count(), 4)
        self.assertEqual(FacilityCareActivityItem.objects.filter(category='Pompa Air').count(), 4)
        self.assertEqual(FacilityCareActivityItem.objects.filter(category='Listrik').count(), 4)

        # 1. Tambah kegiatan baru pada kategori AC
        res_add = self.client.post(
            reverse('facility_care_activity_create'),
            data=json.dumps({
                'category': 'AC',
                'title': 'Pembersihan Pipa Kondensasi',
                'activity_type': FacilityCareActivityItem.TYPE_CHECKBOX_ONLY,
                'order': 5,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_add.status_code, 200)
        add_data = res_add.json()
        self.assertEqual(add_data['status'], 'success')
        new_id = add_data['item']['id']
        self.assertEqual(FacilityCareActivityItem.objects.filter(category='AC').count(), 5)

        # 2. Ubah kegiatan menjadi detail_textarea
        res_edit = self.client.post(
            reverse('facility_care_activity_update', kwargs={'pk': new_id}),
            data=json.dumps({
                'title': 'Pembersihan & Vakum Pipa Drainase AC',
                'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
                'placeholder': 'Tuliskan kondisi pipa drainase...',
                'order': 5,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_edit.status_code, 200)
        edited = FacilityCareActivityItem.objects.get(pk=new_id)
        self.assertEqual(edited.title, 'Pembersihan & Vakum Pipa Drainase AC')
        self.assertEqual(edited.activity_type, FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA)

        # 3. Ubah urutan naik
        res_reorder = self.client.post(
            reverse('facility_care_activity_reorder', kwargs={'pk': new_id}),
            data=json.dumps({'direction': 'up'}),
            content_type='application/json',
        )
        self.assertEqual(res_reorder.status_code, 200)
        edited.refresh_from_db()
        self.assertEqual(edited.order, 4)

        # 4. Submit form laporan AC dinamis dengan kegiatan baru dicentang
        routine_ac = FacilityCareActivityItem.objects.filter(category='AC', legacy_key='routine').first()
        res_submit = self.client.post(
            reverse('facility_care'),
            data={
                'category': 'AC',
                'building_id': str(self.building.id),
                'rooms': ['Arjuna-101'],
                'check_date': date.today().strftime('%Y-%m-%d'),
                'fc_activities_submitted': '1',
                f'act_checked_{routine_ac.id}': '1',
                f'act_sub_{routine_ac.id}': ['bersihkan_filter_evaporator'],
                f'act_next_date_{routine_ac.id}': (date.today() + timedelta(days=90)).strftime('%Y-%m-%d'),
                f'act_checked_{new_id}': '1',
                f'act_detail_{new_id}': 'Pipa drainase telah divakum lancar',
                'status': 'Baik',
            },
            follow=True,
        )
        self.assertEqual(res_submit.status_code, 200)

        rep = FacilityMaintenanceReport.objects.filter(officer=self.admin, category='AC', check_date=date.today()).first()
        self.assertIsNotNone(rep)
        self.assertTrue(rep.is_routine_maintenance)
        self.assertTrue(rep.activities_data.get(str(new_id), {}).get('checked'))
        self.assertEqual(rep.activities_data.get(str(new_id), {}).get('detail'), 'Pipa drainase telah divakum lancar')
        pdf_bytes = generate_facility_care_pdf_bytes(rep)
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))

        # 5. Hapus kegiatan baru dan salah satu kegiatan bawaan -> tidak dibuat ulang otomatis
        res_del = self.client.post(
            reverse('facility_care_activity_delete', kwargs={'pk': new_id}),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del.status_code, 200)
        self.assertFalse(FacilityCareActivityItem.objects.filter(pk=new_id).exists())

        uninstall_ac = FacilityCareActivityItem.objects.filter(category='AC', legacy_key='uninstall').first()
        res_del2 = self.client.post(
            reverse('facility_care_activity_delete', kwargs={'pk': uninstall_ac.id}),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del2.status_code, 200)
        ensure_default_facility_activities('AC')
        self.assertFalse(FacilityCareActivityItem.objects.filter(category='AC', legacy_key='uninstall').exists())
        self.assertEqual(FacilityCareActivityItem.objects.filter(category='AC').count(), 3)

    def test_non_admin_cannot_manage_facility_activities(self):
        import json
        from django.urls import reverse

        ensure_default_facility_activities('AC')
        target = FacilityCareActivityItem.objects.filter(category='AC').first()

        self.client.force_login(self.teknisi)

        page = self.client.get(reverse('facility_care'))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'id="btnAddFcActivity_ac"')
        self.assertNotContains(page, 'id="fcActivityModal"')

        res_add = self.client.post(
            reverse('facility_care_activity_create'),
            data=json.dumps({'category': 'AC', 'title': 'Tes ilegal', 'activity_type': 'checkbox_only'}),
            content_type='application/json',
        )
        self.assertEqual(res_add.status_code, 403)

        res_edit = self.client.post(
            reverse('facility_care_activity_update', kwargs={'pk': target.id}),
            data=json.dumps({'title': 'Ubah ilegal', 'activity_type': target.activity_type}),
            content_type='application/json',
        )
        self.assertEqual(res_edit.status_code, 403)

        res_del = self.client.post(
            reverse('facility_care_activity_delete', kwargs={'pk': target.id}),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del.status_code, 403)

        res_reorder = self.client.post(
            reverse('facility_care_activity_reorder', kwargs={'pk': target.id}),
            data=json.dumps({'direction': 'down'}),
            content_type='application/json',
        )
        self.assertEqual(res_reorder.status_code, 403)


class FacilityCarePhotoCompressionTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='teknisi_compress',
            password='password123',
            full_name='Teknisi Kompresi',
            role='Admin',
        )
        self.building = Building.objects.create(name='Nakula', room_type='Standard', order=1)
        self.room = Room.objects.create(building=self.building, number='201', key='Nakula-201')
        self.client = Client()
        self.client.force_login(self.user)

    def _make_large_png_bytes(self, width=2400, height=1600):
        import io
        from PIL import Image as PILImage

        # Buat gambar beresolusi tinggi dengan tekstur noise halus (menyerupai foto kamera HP)
        base = PILImage.effect_noise((width // 2, height // 2), 35).convert('RGB')
        img = base.resize((width, height), getattr(PILImage, 'Resampling', PILImage).BILINEAR)
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return buf.getvalue()

    def test_auto_compress_facilitycare_photo_on_upload_and_no_duplicate_file(self):
        """
        Upload foto dokumentasi hasil kerja pada Laporan Perawatan Fasilitas:
        - Otomatis dikompresi ke JPEG (<= 1280px) dengan ukuran jauh lebih kecil dari file asli
        - Sinkronisasi CareReport memakai path foto yang sama tanpa menggandakan file di disk
        - Penghapusan laporan membersihkan berkas foto bila sudah tidak direferensikan
        """
        import os
        import tempfile
        from PIL import Image as PILImage
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import override_settings
        from facilitycare.models import CareReport, FACILITYCARE_PHOTO_MAX_PX

        raw_bytes = self._make_large_png_bytes(2400, 1600)
        raw_size = len(raw_bytes)
        uploaded = SimpleUploadedFile('hasil_kerja_ac.png', raw_bytes, content_type='image/png')

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                res = self.client.post(
                    '/pemeliharaan/perawatan-fasilitas/',
                    {
                        'category': 'AC',
                        'building_id': str(self.building.id),
                        'rooms': ['201'],
                        'check_date': date.today().strftime('%Y-%m-%d'),
                        'is_routine_maintenance': '1',
                        'routine_checklist': ['bersihkan_filter_evaporator'],
                        'status': 'Baik',
                        'notes': 'Filter AC dibersihkan & dingin normal',
                        'photo': uploaded,
                    },
                    follow=True,
                )
                self.assertEqual(res.status_code, 200)

                report = FacilityMaintenanceReport.objects.filter(officer=self.user, category='AC').first()
                self.assertIsNotNone(report)
                self.assertTrue(bool(report.photo))
                self.assertTrue(report.photo.name.lower().endswith('.jpg'))
                self.assertTrue(os.path.exists(report.photo.path))

                compressed_size = os.path.getsize(report.photo.path)
                self.assertLess(compressed_size, raw_size)
                with PILImage.open(report.photo.path) as saved_img:
                    w, h = saved_img.size
                    self.assertLessEqual(w, FACILITYCARE_PHOTO_MAX_PX)
                    self.assertLessEqual(h, FACILITYCARE_PHOTO_MAX_PX)
                    self.assertEqual(saved_img.format, 'JPEG')

                # Pastikan CareReport berbagi path foto terkompresi yang sama (hanya 1 file foto di disk)
                care_report = CareReport.objects.filter(officer=self.user).first()
                self.assertIsNotNone(care_report)
                self.assertEqual(care_report.photo.name, report.photo.name)

                photos_dir = os.path.join(tmp_media, 'facilitycare', 'photos')
                saved_files = os.listdir(photos_dir)
                self.assertEqual(len(saved_files), 1)

                # PDF tetap berhasil dibuat bersama foto terkompresi
                self.assertTrue(bool(report.pdf_file))
                self.assertGreater(report.pdf_file.size, 1000)

                # Hapus FacilityMaintenanceReport -> file masih dipakai CareReport sehingga belum terhapus
                photo_disk_path = report.photo.path
                report.delete()
                self.assertTrue(os.path.exists(photo_disk_path))

                # Hapus CareReport -> tidak ada referensi tersisa sehingga file foto ikut dibersihkan dari disk
                care_report.delete()
                self.assertFalse(os.path.exists(photo_disk_path))

    def test_compress_facilitycare_photos_management_command(self):
        """Management command compress_facilitycare_photos mengompresi foto lama & membersihkan foto yatim."""
        import io
        import os
        import tempfile
        from PIL import Image as PILImage
        from django.core.management import call_command
        from django.test import override_settings

        raw_png = self._make_large_png_bytes(2200, 1500)

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                photos_dir = os.path.join(tmp_media, 'facilitycare', 'photos')
                os.makedirs(photos_dir, exist_ok=True)

                # Simulasi foto lama yang belum terkompresi (PNG besar) & 1 file yatim
                legacy_rel = 'facilitycare/photos/legacy_besar.png'
                legacy_path = os.path.join(tmp_media, legacy_rel)
                with open(legacy_path, 'wb') as f:
                    f.write(raw_png)

                orphan_path = os.path.join(photos_dir, 'orphan_lama.jpg')
                with open(orphan_path, 'wb') as f:
                    f.write(b'orphan-dummy-bytes')

                report = FacilityMaintenanceReport.objects.create(
                    officer=self.user,
                    category='Pompa Air',
                    check_date=date.today(),
                    location_manual='Ruang Pompa',
                    status='Baik',
                )
                # Simpan langsung path legacy via update() agar melewati save() (simulasi data lama sebelum fitur aktif)
                FacilityMaintenanceReport.objects.filter(pk=report.pk).update(photo=legacy_rel)

                out = io.StringIO()
                call_command('compress_facilitycare_photos', '--force', '--clean-orphans', stdout=out)

                report.refresh_from_db()
                self.assertTrue(report.photo.name.endswith('.jpg'))
                self.assertTrue(os.path.exists(report.photo.path))
                self.assertFalse(os.path.exists(legacy_path))
                self.assertFalse(os.path.exists(orphan_path))
                self.assertLess(os.path.getsize(report.photo.path), len(raw_png))
                with PILImage.open(report.photo.path) as im:
                    self.assertLessEqual(max(im.size), 1280)
                    self.assertEqual(im.format, 'JPEG')


