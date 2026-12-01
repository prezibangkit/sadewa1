import os
from datetime import timedelta
from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.utils import timezone
from django.urls import reverse
from .models import LaporPAReport, LaporPAOperationalItem
from .services import get_or_create_daily_lapor_pa, ensure_default_operational_items, get_report_operational_rows
from .pdf_generator import generate_lapor_pa_pdf_bytes, save_lapor_pa_pdf_file
from maintenance.models import DamageReport
from rooms.models import Building, Room

User = get_user_model()


class LaporPATestCase(TestCase):
    def setUp(self):
        self.user_officer = User.objects.create_user(
            username='petugas1',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Ahmad Petugas'
        )
        self.other_officer = User.objects.create_user(
            username='petugas2',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Budi Petugas'
        )
        self.admin_user = User.objects.create_superuser(
            username='admin1',
            password='password123',
            email='admin@example.com'
        )

        self.building = Building.objects.create(name='Arjuna', room_type=Building.TYPE_EXECUTIVE)
        self.room1 = Room.objects.create(building=self.building, number='101', key='Arjuna-101')
        self.room2 = Room.objects.create(building=self.building, number='102', key='Arjuna-102')

    def test_get_or_create_daily_lapor_pa(self):
        today = timezone.localdate()

        # 1. Laporan kerusakan hari ini
        DamageReport.objects.create(
            room=self.room1,
            reporter_name='Penghuni Test',
            description='Kran air bocor',
            progress=DamageReport.PROGRESS_ON_PROCESS,
            action_taken='Sedang diperbaiki teknisi'
        )

        # 2. Laporan kerusakan masa lampau yang belum terselesaikan
        past_time = timezone.now() - timedelta(days=2)
        past_dmg = DamageReport.objects.create(
            room=self.room2,
            reporter_name='Penghuni Lama',
            description='AC kamar bocor air',
            progress=DamageReport.PROGRESS_MENUNGGU,
        )
        # Update reported_at to past date
        DamageReport.objects.filter(pk=past_dmg.pk).update(reported_at=past_time)

        report = get_or_create_daily_lapor_pa(self.user_officer, report_date=today)
        self.assertIsNotNone(report)
        self.assertEqual(report.officer, self.user_officer)
        self.assertEqual(report.report_date, today)
        self.assertTrue(report.item1_kebersihan_kamar)

        # Kerusakan hari ini masuk ke laporan kerusakan
        self.assertIn('Kran air bocor', report.item9_laporan_kerusakan)
        self.assertIn('Sedang diperbaiki teknisi', report.item10_laporan_perbaikan)

        # Setiap laporan kerusakan otomatis menjadi catatan temuan
        self.assertIn('Kran air bocor', report.item11_catatan_temuan)

        # Kerusakan belum terselesaikan dari masa lampau masuk ke Catatan Masa Lampau
        self.assertIn('AC kamar bocor air', report.catatan_masa_lampau)

        self.assertEqual(report.eval_asrama_kebersihan, 'Baik')
        self.assertEqual(report.eval_makan_kebersihan, 'Baik')
        self.assertEqual(report.eval_kelas_kebersihan, 'Baik')

        # Calling again on same day should return same instance without creating duplicate
        report_again = get_or_create_daily_lapor_pa(self.user_officer, report_date=today)
        self.assertEqual(report.id, report_again.id)
        self.assertEqual(LaporPAReport.objects.filter(officer=self.user_officer, report_date=today).count(), 1)

    def test_damage_report_signal_updates_lapor_pa(self):
        today = timezone.localdate()
        report = get_or_create_daily_lapor_pa(self.user_officer, report_date=today)
        self.assertNotIn('Lampu gantung putus', report.item11_catatan_temuan)

        # Buat laporan kerusakan baru melalui signal
        DamageReport.objects.create(
            room=self.room1,
            reporter_name='Dedi',
            description='Lampu gantung putus',
            progress=DamageReport.PROGRESS_MENUNGGU
        )

        report.refresh_from_db()
        # Otomatis menjadi catatan temuan dan laporan kerusakan
        self.assertIn('Lampu gantung putus', report.item11_catatan_temuan)
        self.assertIn('Lampu gantung putus', report.item9_laporan_kerusakan)

    def test_pdf_generation_and_overwrite(self):
        report = get_or_create_daily_lapor_pa(self.user_officer)
        pdf_bytes = generate_lapor_pa_pdf_bytes(report)
        self.assertTrue(len(pdf_bytes) > 0)
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))

        save_lapor_pa_pdf_file(report)
        self.assertTrue(bool(report.pdf_file))

        # Mutate and re-save, ensure PDF gets overwritten/updated
        report.item8_kebersihan_lingkungan = 'Penyapuan taman depan gedung Arjuna'
        report.save()
        save_lapor_pa_pdf_file(report)

        report.refresh_from_db()
        self.assertTrue(os.path.exists(report.pdf_file.path))

    def test_workorders_post_view_and_pdf_update(self):
        client = Client()
        client.login(username='petugas1', password='password123')

        post_data = {
            'item1_kebersihan_kamar': 'on',
            'item2_air_mineral': ['Arjuna-101', 'Arjuna-102'],
            'item3_handuk_bersih': ['Arjuna-101'],
            'item4_sprei_bersih': ['Arjuna-101'],
            'item5_kunci_kamar': ['Arjuna-101', 'Arjuna-102'],
            'item6_laundry_kotor': ['Arjuna-101'],
            'item7_laundry_bersih': ['Arjuna-101'],
            'item8_kebersihan_lingkungan': 'Pembersihan selokan samping gedung Arjuna',
            'item9_laporan_kerusakan': 'Lampu selasar Arjuna redup',
            'item10_laporan_perbaikan': 'Penggantian bohlam LED baru',
            'item11_catatan_temuan': 'Temuan sampah kering di taman samping',
            'catatan_masa_lampau': 'Semua kendala kemarin telah ditindaklanjuti teknisi',
            'eval_asrama_kebersihan': 'Baik',
            'eval_asrama_ketertiban': 'Perlu Perbaikan',
            'eval_asrama_listrik_air': 'Baik',
            'eval_asrama_toilet': 'Baik',
            'eval_makan_kebersihan': 'Baik',
            'eval_makan_keamanan': 'Baik',
            'eval_makan_ketertiban': 'Baik',
            'eval_makan_listrik_air': 'Baik',
            'eval_makan_toilet': 'Baik',
            'eval_kelas_kebersihan': 'Baik',
            'eval_kelas_keamanan': 'Baik',
            'eval_kelas_ketertiban': 'Baik',
            'eval_kelas_listrik_air': 'Baik',
            'eval_kelas_toilet': 'Baik',
        }

        response = client.post(reverse('workorders'), data=post_data, follow=True)
        self.assertEqual(response.status_code, 200)

        report = LaporPAReport.objects.get(officer=self.user_officer, report_date=timezone.localdate())
        self.assertEqual(report.item2_air_mineral, ['Arjuna-101', 'Arjuna-102'])
        self.assertEqual(report.eval_asrama_ketertiban, 'Perlu Perbaikan')
        self.assertEqual(report.item8_kebersihan_lingkungan, 'Pembersihan selokan samping gedung Arjuna')
        self.assertEqual(report.catatan_masa_lampau, 'Semua kendala kemarin telah ditindaklanjuti teknisi')
        self.assertTrue(bool(report.pdf_file))

    def test_pdf_download_privacy(self):
        report = get_or_create_daily_lapor_pa(self.user_officer)
        save_lapor_pa_pdf_file(report)

        # 1. Owner officer can download
        client_owner = Client()
        client_owner.login(username='petugas1', password='password123')
        resp = client_owner.get(reverse('lapor_pa_pdf', kwargs={'pk': report.pk}))
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

        # 2. Other officer is forbidden (403)
        client_other = Client()
        client_other.login(username='petugas2', password='password123')
        resp_forbidden = client_other.get(reverse('lapor_pa_pdf', kwargs={'pk': report.pk}))
        self.assertEqual(resp_forbidden.status_code, 403)

        # 3. Superuser can view/download
        client_admin = Client()
        client_admin.login(username='admin1', password='password123')
        resp_admin = client_admin.get(reverse('lapor_pa_pdf', kwargs={'pk': report.pk}))
        self.assertEqual(resp_admin.status_code, 200)

    def test_user_logged_in_signal_creates_lapor_pa(self):
        # Create a new user and login
        test_officer = User.objects.create_user(
            username='petugas_signal',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Candra Petugas'
        )
        today = timezone.localdate()
        self.assertFalse(LaporPAReport.objects.filter(officer=test_officer, report_date=today).exists())

        client = Client()
        client.login(username='petugas_signal', password='password123')

        # Report should be automatically created upon login
        self.assertTrue(LaporPAReport.objects.filter(officer=test_officer, report_date=today).exists())

    def test_riwayat_berkas_date_filter(self):
        today = timezone.localdate()
        date_yesterday = today - timedelta(days=1)
        date_5days_ago = today - timedelta(days=5)
        date_20days_ago = today - timedelta(days=20)

        # Buat beberapa laporan untuk user_officer
        r_today = get_or_create_daily_lapor_pa(self.user_officer, report_date=today)
        r_yest = LaporPAReport.objects.create(officer=self.user_officer, report_date=date_yesterday)
        r_5days = LaporPAReport.objects.create(officer=self.user_officer, report_date=date_5days_ago)
        r_20days = LaporPAReport.objects.create(officer=self.user_officer, report_date=date_20days_ago)

        # Buat laporan untuk petugas lain (harus terisolasi, tidak boleh muncul)
        r_other = LaporPAReport.objects.create(officer=self.other_officer, report_date=today)

        client = Client()
        client.login(username='petugas1', password='password123')

        # 1. Tanpa filter: menampilkan semua 4 dokumen milik user_officer
        resp = client.get(reverse('workorders'))
        self.assertEqual(resp.status_code, 200)
        reports = list(resp.context['my_reports'])
        self.assertEqual(len(reports), 4)
        self.assertNotIn(r_other, reports)
        self.assertFalse(resp.context['is_filtered'])
        self.assertEqual(resp.context['total_my_reports'], 4)

        # 2. Filter periode 7 hari terakhir (5days_ago s.d. today)
        resp = client.get(reverse('workorders'), {
            'start_date': str(date_5days_ago),
            'end_date': str(today)
        })
        self.assertEqual(resp.status_code, 200)
        reports = list(resp.context['my_reports'])
        self.assertEqual(len(reports), 3)  # today, yest, 5days
        self.assertIn(r_today, reports)
        self.assertIn(r_yest, reports)
        self.assertIn(r_5days, reports)
        self.assertNotIn(r_20days, reports)
        self.assertTrue(resp.context['is_filtered'])
        self.assertEqual(resp.context['start_date'], str(date_5days_ago))
        self.assertEqual(resp.context['end_date'], str(today))

        # 3. Filter hanya start_date
        resp = client.get(reverse('workorders'), {
            'start_date': str(date_yesterday)
        })
        self.assertEqual(resp.status_code, 200)
        reports = list(resp.context['my_reports'])
        self.assertEqual(len(reports), 2)  # today, yest
        self.assertIn(r_today, reports)
        self.assertIn(r_yest, reports)
        self.assertNotIn(r_5days, reports)

        # 4. Filter hanya end_date
        resp = client.get(reverse('workorders'), {
            'end_date': str(date_5days_ago)
        })
        self.assertEqual(resp.status_code, 200)
        reports = list(resp.context['my_reports'])
        self.assertEqual(len(reports), 2)  # 5days, 20days
        self.assertIn(r_5days, reports)
        self.assertIn(r_20days, reports)
        self.assertNotIn(r_today, reports)

        # 5. Filter tanggal terbalik (otomatis dirapikan)
        resp = client.get(reverse('workorders'), {
            'start_date': str(today),
            'end_date': str(date_5days_ago)
        })
        self.assertEqual(resp.status_code, 200)
        reports = list(resp.context['my_reports'])
        self.assertEqual(len(reports), 3)  # today, yest, 5days


class LaporPAOperationalItemManagementTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_op_pa',
            password='password123',
            email='admin_op@example.com',
        )
        self.petugas = User.objects.create_user(
            username='petugas_op_pa',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas Uji',
        )
        self.building = Building.objects.create(name='Arjuna', room_type=Building.TYPE_EXECUTIVE)
        self.room1 = Room.objects.create(building=self.building, number='101', key='Arjuna-101')
        self.room2 = Room.objects.create(building=self.building, number='102', key='Arjuna-102')

    def test_admin_can_add_edit_reorder_and_delete_operational_items(self):
        import json
        self.client.login(username='admin_op_pa', password='password123')

        # Akses halaman workorders pertama kali -> 8 item bawaan terinisialisasi
        page = self.client.get(reverse('workorders'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="btnAddOperationalItem"')
        self.assertContains(page, 'id="operationalItemModal"')
        self.assertEqual(LaporPAOperationalItem.objects.count(), 8)

        # 1. Tambah kegiatan baru (Ceklist Sederhana & Ceklist Kamar)
        res_add = self.client.post(
            reverse('lapor_pa_item_create'),
            data=json.dumps({
                'title': 'Pengecekan dispenser air minum koridor',
                'description': 'Pastikan galon terisi penuh',
                'input_type': LaporPAOperationalItem.INPUT_CHECKBOX,
                'order': 9,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_add.status_code, 200)
        add_data = res_add.json()
        self.assertEqual(add_data['status'], 'success')
        new_id = add_data['item']['id']
        self.assertEqual(LaporPAOperationalItem.objects.count(), 9)

        # 2. Ubah kegiatan
        res_edit = self.client.post(
            reverse('lapor_pa_item_update', kwargs={'pk': new_id}),
            data=json.dumps({
                'title': 'Pengecekan dispenser & gelas koridor',
                'description': 'Ceklist nama Gedung & nomor kamar',
                'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
                'order': 9,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_edit.status_code, 200)
        edited_item = LaporPAOperationalItem.objects.get(pk=new_id)
        self.assertEqual(edited_item.title, 'Pengecekan dispenser & gelas koridor')
        self.assertEqual(edited_item.input_type, LaporPAOperationalItem.INPUT_ROOM_CHECKLIST)

        # 3. Ubah urutan (naik ke atas)
        res_reorder = self.client.post(
            reverse('lapor_pa_item_reorder', kwargs={'pk': new_id}),
            data=json.dumps({'direction': 'up'}),
            content_type='application/json',
        )
        self.assertEqual(res_reorder.status_code, 200)
        edited_item.refresh_from_db()
        self.assertEqual(edited_item.order, 8)

        # 4. Submit laporan dengan item dinamis baru dan pastikan tersimpan & tercetak di PDF
        today = timezone.localdate()
        report = get_or_create_daily_lapor_pa(self.admin, report_date=today)
        post_payload = {
            'op_items_submitted': '1',
            f'op_item_{new_id}': ['Arjuna-101', 'Arjuna-102'],
            'item9_laporan_kerusakan': '',
            'item10_laporan_perbaikan': '',
            'item11_catatan_temuan': '',
            'catatan_masa_lampau': '',
        }
        res_save = self.client.post(reverse('workorders'), data=post_payload, follow=True)
        self.assertEqual(res_save.status_code, 200)

        report.refresh_from_db()
        self.assertEqual(report.operational_responses.get(str(new_id)), ['Arjuna-101', 'Arjuna-102'])
        pdf_bytes = generate_lapor_pa_pdf_bytes(report)
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))

        # 5. Hapus item (dan pastikan item yang dihapus tidak muncul kembali saat halaman diakses ulang)
        res_del = self.client.post(
            reverse('lapor_pa_item_delete', kwargs={'pk': new_id}),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del.status_code, 200)
        self.assertFalse(LaporPAOperationalItem.objects.filter(pk=new_id).exists())

        # Hapus salah satu item bawaan (item ke-2) dan cek tidak muncul kembali
        item2 = LaporPAOperationalItem.objects.filter(legacy_key='item2_air_mineral').first()
        self.assertIsNotNone(item2)
        res_del2 = self.client.post(
            reverse('lapor_pa_item_delete', kwargs={'pk': item2.id}),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del2.status_code, 200)
        ensure_default_operational_items()
        self.assertFalse(LaporPAOperationalItem.objects.filter(legacy_key='item2_air_mineral').exists())
        self.assertEqual(LaporPAOperationalItem.objects.count(), 7)

    def test_non_admin_forbidden_from_managing_operational_items(self):
        import json
        ensure_default_operational_items()
        existing_item = LaporPAOperationalItem.objects.first()

        self.client.login(username='petugas_op_pa', password='password123')

        # Petugas tidak melihat tombol Tambah Kegiatan di halaman workorders
        page = self.client.get(reverse('workorders'))
        self.assertEqual(page.status_code, 200)
        self.assertNotContains(page, 'id="btnAddOperationalItem"')
        self.assertNotContains(page, 'id="operationalItemModal"')

        # Petugas ditolak (403) saat mencoba tambah/ubah/hapus/reorder via endpoint
        res_add = self.client.post(
            reverse('lapor_pa_item_create'),
            data=json.dumps({'title': 'Kegiatan ilegal', 'input_type': 'checkbox'}),
            content_type='application/json',
        )
        self.assertEqual(res_add.status_code, 403)

        res_edit = self.client.post(
            reverse('lapor_pa_item_update', kwargs={'pk': existing_item.id}),
            data=json.dumps({'title': 'Diubah petugas', 'input_type': existing_item.input_type}),
            content_type='application/json',
        )
        self.assertEqual(res_edit.status_code, 403)

        res_del = self.client.post(
            reverse('lapor_pa_item_delete', kwargs={'pk': existing_item.id}),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del.status_code, 403)

        res_reorder = self.client.post(
            reverse('lapor_pa_item_reorder', kwargs={'pk': existing_item.id}),
            data=json.dumps({'direction': 'down'}),
            content_type='application/json',
        )
        self.assertEqual(res_reorder.status_code, 403)

