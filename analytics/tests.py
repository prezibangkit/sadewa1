from django.test import TestCase
from django.urls import reverse
from accounts.models import User
from access.models import ActionPermission, MenuPermission
from display.models import ChangeStamp
from .models import AnalyticsSetting


class AnalyticsDiagramAndTargetTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_analytics',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=True,
        )
        self.petugas = User.objects.create_user(
            username='petugas_analytics',
            password='password123',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )
        self.viewer = User.objects.create_user(
            username='viewer_analytics',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_ACTIVE,
        )

    def test_analytics_page_renders_with_csrf_and_permissions(self):
        self.client.force_login(self.admin)
        res = self.client.get(reverse('analytics_diagram'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Pengaturan Diagram &amp; Target')
        self.assertContains(res, 'csrfmiddlewaretoken')
        self.assertTrue(res.context['can_edit'])

    def test_analytics_summary_api_contains_targets(self):
        self.client.force_login(self.admin)
        res = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn('cards', data)
        self.assertIn('target_occupancy', data['cards'])
        self.assertIn('target_revenue', data['cards'])
        self.assertIn('building_occupancy', data)
        self.assertIn('trends', data)

    def test_admin_can_update_targets_and_settings_via_put_and_post(self):
        self.client.force_login(self.admin)
        url = reverse('api_analytics_settings')

        # 1. Update via PUT
        payload = {
            'target_occupancy': 85,
            'target_revenue': 30000000,
            'trend_range': 12,
        }
        res_put = self.client.put(url, data=payload, content_type='application/json')
        self.assertEqual(res_put.status_code, 200)
        data_put = res_put.json()
        self.assertTrue(data_put.get('success'))
        self.assertEqual(data_put.get('target_occupancy'), 85)
        self.assertEqual(data_put.get('target_revenue'), 30000000.0)
        self.assertEqual(data_put.get('trend_range'), 12)

        # Verifikasi di database
        setting = AnalyticsSetting.get_settings()
        self.assertEqual(setting.target_occupancy, 85)
        self.assertEqual(float(setting.target_revenue), 30000000.0)
        self.assertEqual(setting.trend_range, 12)
        self.assertEqual(setting.updated_by, self.admin)

        # 2. Update via POST
        payload_post = {
            'target_occupancy': 90,
            'target_revenue': 35000000,
            'trend_range': 6,
        }
        res_post = self.client.post(url, data=payload_post, content_type='application/json')
        self.assertEqual(res_post.status_code, 200)
        setting.refresh_from_db()
        self.assertEqual(setting.target_occupancy, 90)

    def test_validation_error_on_invalid_target_occupancy_or_negative_revenue(self):
        self.client.force_login(self.admin)
        url = reverse('api_analytics_settings')

        # Target okupansi > 100
        res = self.client.put(url, data={'target_occupancy': 150}, content_type='application/json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('error', res.json())

        # Target pendapatan negatif
        res2 = self.client.put(url, data={'target_revenue': -5000}, content_type='application/json')
        self.assertEqual(res2.status_code, 400)
        self.assertIn('error', res2.json())

    def test_rbac_permission_enforcement(self):
        url = reverse('api_analytics_settings')

        # Viewer dilarang mengubah target
        self.client.force_login(self.viewer)
        res_viewer = self.client.put(url, data={'target_occupancy': 75}, content_type='application/json')
        self.assertEqual(res_viewer.status_code, 403)

        # Berikan hak edit tbl_analytics kepada role Petugas lewat ActionPermission
        ActionPermission.objects.create(
            role='Petugas',
            menu_key='tbl_analytics',
            action='edit',
            allowed=True,
        )
        self.client.force_login(self.petugas)
        res_petugas = self.client.put(url, data={'target_occupancy': 75, 'trend_range': 3}, content_type='application/json')
        self.assertEqual(res_petugas.status_code, 200)
        setting = AnalyticsSetting.get_settings()
        self.assertEqual(setting.target_occupancy, 75)

    def test_role_based_diagram_display_and_api_isolation(self):
        """
        Memastikan diagram keseluruhan hanya menampilkan data dan grafik
        sesuai yang diizinkan menurut role masing-masing pengguna.
        """
        # 1. Admin memiliki hak penuh untuk semua modul
        self.client.force_login(self.admin)
        res_admin = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res_admin.status_code, 200)
        perms_admin = res_admin.json().get('permissions', {})
        self.assertTrue(perms_admin.get('occupancy'))
        self.assertTrue(perms_admin.get('maintenance'))
        self.assertTrue(perms_admin.get('revenue'))
        self.assertTrue(perms_admin.get('attendance'))

        page_admin = self.client.get(reverse('analytics_diagram'))
        self.assertContains(page_admin, 'id="chartOkupansiGedung"')
        self.assertContains(page_admin, 'id="chartKerusakanGedung"')
        self.assertContains(page_admin, 'id="chartTrenPendapatan"')
        self.assertContains(page_admin, 'id="chartPresensi14"')

        # 2. Teknisi: hanya boleh okupansi & pemeliharaan, dilarang keuangan & presensi
        teknisi = User.objects.create_user(
            username='teknisi_diagram_test',
            password='password123',
            role=User.TEKNISI,
            status=User.STATUS_ACTIVE,
        )
        MenuPermission.objects.update_or_create(
            role='Teknisi', menu_key='analytics', defaults={'custom_allowed': True}
        )
        self.client.force_login(teknisi)
        res_tek = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res_tek.status_code, 200)
        perms_tek = res_tek.json().get('permissions', {})
        self.assertTrue(perms_tek.get('occupancy'))
        self.assertTrue(perms_tek.get('maintenance'))
        self.assertFalse(perms_tek.get('revenue'))
        self.assertFalse(perms_tek.get('attendance'))

        page_tek = self.client.get(reverse('analytics_diagram'))
        self.assertContains(page_tek, 'id="chartOkupansiGedung"')
        self.assertContains(page_tek, 'id="chartKerusakanGedung"')
        self.assertNotContains(page_tek, 'id="chartTrenPendapatan"')
        self.assertNotContains(page_tek, 'id="chartPresensi14"')

        # 3. Viewer: hanya boleh okupansi, dilarang pemeliharaan, keuangan & presensi
        MenuPermission.objects.update_or_create(
            role='Viewer', menu_key='analytics', defaults={'custom_allowed': True}
        )
        self.client.force_login(self.viewer)
        res_view = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res_view.status_code, 200)
        perms_view = res_view.json().get('permissions', {})
        self.assertTrue(perms_view.get('occupancy'))
        self.assertFalse(perms_view.get('maintenance'))
        self.assertFalse(perms_view.get('revenue'))
        self.assertFalse(perms_view.get('attendance'))

        page_view = self.client.get(reverse('analytics_diagram'))
        self.assertContains(page_view, 'id="chartOkupansiGedung"')
        self.assertNotContains(page_view, 'id="chartKerusakanGedung"')
        self.assertNotContains(page_view, 'id="chartTrenPendapatan"')
        self.assertNotContains(page_view, 'id="chartPresensi14"')


class AnalyticsOccupancyFilterAndExportTest(TestCase):
    def setUp(self):
        import datetime
        from rooms.models import Building, Room, Bed
        from bookings.models import Reservation, BookingRequest

        self.admin = User.objects.create_user(
            username='admin_occ_filter',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=True,
        )
        self.no_occ_user = User.objects.create_user(
            username='no_occ_user',
            password='password123',
            role='CustomNoOcc',
            status=User.STATUS_ACTIVE,
        )
        MenuPermission.objects.update_or_create(
            role='CustomNoOcc', menu_key='menubar_kamar', defaults={'custom_allowed': False}
        )
        MenuPermission.objects.update_or_create(
            role='CustomNoOcc', menu_key='dashboard', defaults={'custom_allowed': False}
        )

        # Gedung Executive (Arjuna) - 1 kamar, 2 bed
        self.bldg_exec = Building.objects.create(
            name='Arjuna', room_type=Building.TYPE_EXECUTIVE, is_asrama=True, visible=True, order=1
        )
        self.room_exec = Room.objects.create(
            building=self.bldg_exec, number='101', key='Arjuna-101', bed_count=2
        )
        self.bed_exec_a = Bed.objects.create(room=self.room_exec, code='A')
        self.bed_exec_b = Bed.objects.create(room=self.room_exec, code='B')

        # Gedung Standard (Nakula) - 1 kamar, 2 bed
        self.bldg_std = Building.objects.create(
            name='Nakula', room_type=Building.TYPE_STANDARD, is_asrama=True, visible=True, order=2
        )
        self.room_std = Room.objects.create(
            building=self.bldg_std, number='201', key='Nakula-201', bed_count=2
        )
        self.bed_std_a = Bed.objects.create(room=self.room_std, code='A')
        self.bed_std_b = Bed.objects.create(room=self.room_std, code='B')

        # Gedung tersembunyi (tidak boleh terhitung)
        self.bldg_hidden = Building.objects.create(
            name='SadewaHidden', room_type=Building.TYPE_STANDARD, is_asrama=True, visible=False, order=3
        )
        self.room_hidden = Room.objects.create(
            building=self.bldg_hidden, number='301', key='SadewaHidden-301', bed_count=1
        )
        self.bed_hidden = Bed.objects.create(room=self.room_hidden, code='A')

        # Reservasi pada periode 2026-11-01 s.d. 2026-11-04 (4 hari: 1, 2, 3, 4 Nov)
        # 1. Arjuna-101 Bed A: 1 Nov - 5 Nov (4 malam penuh) -> Selesai
        Reservation.objects.create(
            guest_name='Budi Santoso',
            institution='BP3 Curug',
            training_name='Diklat ATC',
            room=self.room_exec,
            bed=self.bed_exec_a,
            check_in=datetime.date(2026, 11, 1),
            check_out=datetime.date(2026, 11, 5),
            status='Selesai',
        )
        # 2. Nakula-201 Bed A: 2 Nov - 4 Nov (2 malam: 2 & 3 Nov) -> Sudah Dikonfirmasi
        Reservation.objects.create(
            guest_name='Ani Wijaya',
            institution='AirNav Indonesia',
            training_name='Diklat Navigasi',
            room=self.room_std,
            bed=self.bed_std_a,
            check_in=datetime.date(2026, 11, 2),
            check_out=datetime.date(2026, 11, 4),
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        # 3. Reservasi Batal (harus diabaikan)
        Reservation.objects.create(
            guest_name='Tamu Batal',
            room=self.room_exec,
            bed=self.bed_exec_b,
            check_in=datetime.date(2026, 11, 1),
            check_out=datetime.date(2026, 11, 5),
            status=BookingRequest.STATUS_BATAL,
        )
        # 4. Reservasi di gedung hidden (harus diabaikan)
        Reservation.objects.create(
            guest_name='Tamu Hidden',
            room=self.room_hidden,
            bed=self.bed_hidden,
            check_in=datetime.date(2026, 11, 1),
            check_out=datetime.date(2026, 11, 5),
            status='Selesai',
        )

    def test_summary_api_period_occupancy_calculation_and_filters(self):
        self.client.force_login(self.admin)
        url = reverse('api_analytics_summary')

        # Periode 2026-11-01 s.d. 2026-11-04 (4 hari, total 4 bed -> kapasitas 16 bed-malam)
        # Terisi: Budi (4 bed-malam) + Ani (2 bed-malam) = 6 bed-malam -> 6/16 = 37.5%
        res = self.client.get(url, {'start_date': '2026-11-01', 'end_date': '2026-11-04'})
        self.assertEqual(res.status_code, 200)
        data = res.json()

        self.assertEqual(data['cards']['occupancy_pct'], 37.5)
        occ = data['occupancy_analytics']
        self.assertTrue(occ['is_filtered'])
        self.assertEqual(occ['mode'], 'period')
        self.assertEqual(occ['num_days'], 4)
        self.assertEqual(occ['summary']['capacity_bed_nights'], 16)
        self.assertEqual(occ['summary']['occupied_bed_nights'], 6)
        self.assertEqual(occ['summary']['total_stays'], 2)
        self.assertEqual(len(occ['daily_trend']), 4)

        # Hari 1 (1 Nov): 1/4 = 25.0%; Hari 2 (2 Nov): 2/4 = 50.0%
        self.assertEqual(occ['daily_trend'][0]['occupancy_pct'], 25.0)
        self.assertEqual(occ['daily_trend'][1]['occupancy_pct'], 50.0)
        self.assertEqual(occ['daily_trend'][2]['occupancy_pct'], 50.0)
        self.assertEqual(occ['daily_trend'][3]['occupancy_pct'], 25.0)

        # Cek per gedung: Arjuna 4/8 = 50.0%, Nakula 2/8 = 25.0%
        bldg_map = {b['building']: b for b in data['building_occupancy']}
        self.assertNotIn('SadewaHidden', bldg_map)
        self.assertEqual(bldg_map['Arjuna']['occupancy_pct'], 50.0)
        self.assertEqual(bldg_map['Nakula']['occupancy_pct'], 25.0)

        # Filter gedung khusus Arjuna
        res_b = self.client.get(url, {
            'start_date': '2026-11-01',
            'end_date': '2026-11-04',
            'building_id': self.bldg_exec.id,
        })
        self.assertEqual(res_b.status_code, 200)
        data_b = res_b.json()
        self.assertEqual(data_b['cards']['occupancy_pct'], 50.0)
        self.assertEqual(len(data_b['building_occupancy']), 1)
        self.assertEqual(data_b['building_occupancy'][0]['building'], 'Arjuna')

        # Validasi tanggal mulai > tanggal selesai -> 400
        res_bad = self.client.get(url, {'start_date': '2026-11-10', 'end_date': '2026-11-01'})
        self.assertEqual(res_bad.status_code, 400)
        self.assertIn('error', res_bad.json())

    def test_export_occupancy_excel_and_pdf_with_filters(self):
        import io
        import openpyxl

        self.client.force_login(self.admin)

        # 1. Export Excel dengan filter periode
        excel_url = reverse('analytics_export_occupancy_excel')
        res_xlsx = self.client.get(excel_url, {
            'start_date': '2026-11-01',
            'end_date': '2026-11-04',
        })
        self.assertEqual(res_xlsx.status_code, 200)
        self.assertIn('spreadsheetml.sheet', res_xlsx['Content-Type'])
        self.assertIn('2026-11-01_sd_2026-11-04.xlsx', res_xlsx['Content-Disposition'])

        wb = openpyxl.load_workbook(io.BytesIO(res_xlsx.content))
        self.assertEqual(wb.sheetnames, ['Ringkasan Okupansi', 'Okupansi Harian', 'Detail Penghuni'])

        # Verifikasi footer resmi dan penomoran halaman di seluruh sheet Excel
        expected_footer = 'Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug'
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            self.assertEqual(ws.oddFooter.left.text, expected_footer)
            self.assertEqual(ws.oddFooter.right.text, 'Halaman &P dari &N')

        # Verifikasi konten Detail Penghuni memuat Budi Santoso & Ani Wijaya, bukan Tamu Batal
        ws_det = wb['Detail Penghuni']
        det_values = [
            str(cell.value or '')
            for row in ws_det.iter_rows(values_only=False)
            for cell in row
        ]
        joined_det = ' | '.join(det_values)
        self.assertIn('Budi Santoso', joined_det)
        self.assertIn('Ani Wijaya', joined_det)
        self.assertNotIn('Tamu Batal', joined_det)
        self.assertNotIn('Tamu Hidden', joined_det)

        # 2. Export PDF dengan filter periode + gedung
        pdf_url = reverse('analytics_export_occupancy_pdf')
        res_pdf = self.client.get(pdf_url, {
            'start_date': '2026-11-01',
            'end_date': '2026-11-04',
            'building_id': self.bldg_exec.id,
        })
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertIn('2026-11-01_sd_2026-11-04_Arjuna.pdf', res_pdf['Content-Disposition'])
        self.assertTrue(res_pdf.content.startswith(b'%PDF'))
        self.assertGreater(len(res_pdf.content), 1500)

        # Verifikasi PDF menggunakan OccupancyNumberedCanvas untuk menggambar footer resmi & nomor halaman
        from unittest.mock import patch
        from .export_utils import OccupancyNumberedCanvas, generate_occupancy_pdf
        from .services import get_occupancy_report_data

        rep_data = get_occupancy_report_data(
            start_date='2026-11-01',
            end_date='2026-11-04',
            building_id=self.bldg_exec.id,
            include_details=True,
        )
        drawn_strings = []
        drawn_right_strings = []
        orig_draw_string = OccupancyNumberedCanvas.drawString
        orig_draw_right = OccupancyNumberedCanvas.drawRightString

        def spy_draw_string(c_self, x, y, text, *args, **kwargs):
            drawn_strings.append(text)
            return orig_draw_string(c_self, x, y, text, *args, **kwargs)

        def spy_draw_right(c_self, x, y, text, *args, **kwargs):
            drawn_right_strings.append(text)
            return orig_draw_right(c_self, x, y, text, *args, **kwargs)

        with patch.object(OccupancyNumberedCanvas, 'drawString', spy_draw_string), \
             patch.object(OccupancyNumberedCanvas, 'drawRightString', spy_draw_right):
            pdf_spied = generate_occupancy_pdf(rep_data)
            self.assertTrue(pdf_spied.startswith(b'%PDF'))

        self.assertIn(expected_footer, drawn_strings)
        self.assertTrue(any(t.startswith('Halaman 1 dari ') for t in drawn_right_strings))
        self.assertTrue(any(t.startswith('Halaman 2 dari ') for t in drawn_right_strings))

        # 3. Export PDF pada periode kosong (tanpa data hunian) tetap berhasil
        res_pdf_empty = self.client.get(pdf_url, {
            'start_date': '2025-01-01',
            'end_date': '2025-01-03',
        })
        self.assertEqual(res_pdf_empty.status_code, 200)
        self.assertTrue(res_pdf_empty.content.startswith(b'%PDF'))

    def test_export_endpoints_rbac_and_page_controls(self):
        # Pengguna tanpa login diarahkan ke halaman login
        res_anon = self.client.get(reverse('analytics_export_occupancy_excel'))
        self.assertEqual(res_anon.status_code, 302)

        # Pengguna tanpa izin okupansi ditolak (403)
        self.client.force_login(self.no_occ_user)
        res_forbid_xlsx = self.client.get(reverse('analytics_export_occupancy_excel'))
        self.assertEqual(res_forbid_xlsx.status_code, 403)
        res_forbid_pdf = self.client.get(reverse('analytics_export_occupancy_pdf'))
        self.assertEqual(res_forbid_pdf.status_code, 403)

        # Halaman diagram memuat filter periode dan tombol export Excel/PDF
        self.client.force_login(self.admin)
        page = self.client.get(reverse('analytics_diagram'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="occupancyFilterForm"')
        self.assertContains(page, 'id="filter_occ_start_date"')
        self.assertContains(page, 'id="filter_occ_end_date"')
        self.assertContains(page, 'id="btnExportOccExcel"')
        self.assertContains(page, 'id="btnExportOccPdf"')
        self.assertContains(page, 'id="chartTrenOkupansiHarian"')

    def test_deleted_occupants_excluded_from_analytics_and_exports(self):
        import datetime
        import io
        import openpyxl
        from django.utils import timezone
        from bookings.models import Reservation, ActualCheckout, BookingRequest
        from billing.models import InvoiceMeta
        from .services import get_occupancy_report_data

        self.client.force_login(self.admin)

        # 1. Buat reservasi + checkout aktual, lalu hapus reservasi (menyisakan ActualCheckout yatim reservation=None)
        rsv_deleted = Reservation.objects.create(
            guest_name='Penghuni Dihapus Checkout',
            institution='Instansi Lama',
            training_name='Diklat Lama',
            room=self.room_exec,
            bed=self.bed_exec_b,
            check_in=datetime.date(2026, 11, 1),
            check_out=datetime.date(2026, 11, 5),
            status='Selesai',
        )
        InvoiceMeta.objects.create(
            reservation=rsv_deleted,
            night_count=4,
            room_rate=350000,
        )
        aco_orphan = ActualCheckout.objects.create(
            reservation=rsv_deleted,
            room=self.room_exec,
            bed=self.bed_exec_b,
            guest_name=rsv_deleted.guest_name,
            check_in=rsv_deleted.check_in,
            scheduled_checkout=rsv_deleted.check_out,
            source='Auto_Checkout',
        )
        # Hapus reservasi -> InvoiceMeta ikut terhapus (hilang dari Rekap Sewa),
        # sedangkan ActualCheckout berubah menjadi reservation=None (SET_NULL)
        rsv_deleted.delete()
        aco_orphan.refresh_from_db()
        self.assertIsNone(aco_orphan.reservation)

        # 2. Reservasi yang InvoiceMeta-nya di-soft-delete (deleted_at terisi -> tidak ada di Rekap Sewa)
        rsv_soft_deleted = Reservation.objects.create(
            guest_name='Penghuni Soft Delete Invoice',
            institution='Instansi SoftDel',
            training_name='Diklat SoftDel',
            room=self.room_std,
            bed=self.bed_std_b,
            check_in=datetime.date(2026, 11, 1),
            check_out=datetime.date(2026, 11, 4),
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        InvoiceMeta.objects.create(
            reservation=rsv_soft_deleted,
            night_count=3,
            room_rate=250000,
            deleted_at=timezone.now(),
        )

        # Verifikasi API summary tetap hanya menghitung 2 penghuni valid (Budi & Ani -> 6/16 = 37.5%)
        res_sum = self.client.get(reverse('api_analytics_summary'), {
            'start_date': '2026-11-01',
            'end_date': '2026-11-04',
        })
        self.assertEqual(res_sum.status_code, 200)
        data_sum = res_sum.json()
        self.assertEqual(data_sum['cards']['occupancy_pct'], 37.5)
        self.assertEqual(data_sum['occupancy_analytics']['summary']['occupied_bed_nights'], 6)
        self.assertEqual(data_sum['occupancy_analytics']['summary']['total_stays'], 2)

        # Verifikasi get_occupancy_report_data tidak memuat penghuni yang sudah dihapus
        rep = get_occupancy_report_data(
            start_date='2026-11-01',
            end_date='2026-11-04',
            include_details=True,
        )
        detail_names = [d['guest_name'] for d in rep['details']]
        detail_codes = [d['code'] for d in rep['details']]
        self.assertIn('Budi Santoso', detail_names)
        self.assertIn('Ani Wijaya', detail_names)
        self.assertNotIn('Penghuni Dihapus Checkout', detail_names)
        self.assertNotIn('Penghuni Soft Delete Invoice', detail_names)
        self.assertNotIn(f"CO-{aco_orphan.id}", detail_codes)

        # Verifikasi ekspor Excel (Sheet Detail Penghuni) tidak memuat penghuni yang sudah dihapus
        res_xlsx = self.client.get(reverse('analytics_export_occupancy_excel'), {
            'start_date': '2026-11-01',
            'end_date': '2026-11-04',
        })
        self.assertEqual(res_xlsx.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(res_xlsx.content))
        ws_det = wb['Detail Penghuni']
        joined_det = ' | '.join(
            str(cell.value or '')
            for row in ws_det.iter_rows(values_only=False)
            for cell in row
        )
        self.assertIn('Budi Santoso', joined_det)
        self.assertIn('Ani Wijaya', joined_det)
        self.assertNotIn('Penghuni Dihapus Checkout', joined_det)
        self.assertNotIn('Penghuni Soft Delete Invoice', joined_det)
        self.assertNotIn(f"CO-{aco_orphan.id}", joined_det)

        # Verifikasi ekspor PDF tetap berhasil dan hanya menerima detail penghuni valid
        res_pdf = self.client.get(reverse('analytics_export_occupancy_pdf'), {
            'start_date': '2026-11-01',
            'end_date': '2026-11-04',
        })
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF'))

        # 3. Pastikan reservasi hari ini dengan InvoiceMeta soft-delete tidak bocor sebagai 'MANUAL'
        today = timezone.localdate()
        rsv_today_soft_del = Reservation.objects.create(
            guest_name='Penghuni Hari Ini SoftDel',
            room=self.room_std,
            bed=self.bed_std_b,
            check_in=today,
            check_out=today + datetime.timedelta(days=2),
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        InvoiceMeta.objects.create(
            reservation=rsv_today_soft_del,
            night_count=2,
            room_rate=250000,
            deleted_at=timezone.now(),
        )
        self.bed_std_b.is_occupied = True
        self.bed_std_b.current_occupant = 'Penghuni Hari Ini SoftDel'
        self.bed_std_b.save()

        rep_today = get_occupancy_report_data(
            start_date=today.isoformat(),
            end_date=today.isoformat(),
            include_details=True,
        )
        today_names = [d['guest_name'] for d in rep_today['details']]
        self.assertNotIn('Penghuni Hari Ini SoftDel', today_names)


class AnalyticsDisplayVisibilityConfigTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_disp_vis',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=True,
        )
        self.viewer = User.objects.create_user(
            username='viewer_disp_vis',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_ACTIVE,
        )

    def test_admin_can_configure_individual_display_cards_and_charts(self):
        self.client.force_login(self.admin)
        settings_url = reverse('api_analytics_settings')
        summary_url = reverse('api_analytics_summary')

        v_before = ChangeStamp.objects.filter(component='analytics').values_list('version', flat=True).first() or 0

        payload = {
            'display_cards': {
                'okupansi_bed': True,
                'kamar_tersedia': False,
                'kamar_terisi': True,
                'kamar_hold': False,
                'kamar_rusak': False,
                'perbaikan_tuntas': True,
                'invoice_lunas': False,
            },
            'display_charts': {
                'okupansi_gedung': True,
                'status_kamar': False,
                'tren_okupansi_harian': True,
                'tipe_kamar': False,
                'kerusakan_gedung': False,
                'tren_kerusakan': True,
                'tren_pendapatan': False,
                'presensi_14_hari': False,
            },
        }
        res = self.client.put(settings_url, data=payload, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        res_data = res.json()
        self.assertTrue(res_data['success'])
        self.assertFalse(res_data['display_cards']['kamar_tersedia'])
        self.assertTrue(res_data['display_cards']['okupansi_bed'])
        self.assertFalse(res_data['display_charts']['status_kamar'])
        self.assertTrue(res_data['display_charts']['tren_okupansi_harian'])

        # Pastikan ChangeStamp analytics naik untuk memicu sinkronisasi live Display
        v_after = ChangeStamp.objects.filter(component='analytics').values_list('version', flat=True).first() or 0
        self.assertGreater(v_after, v_before)

        # Pastikan /api/analytics/summary/ mengembalikan display_visibility yang sesuai
        res_sum = self.client.get(summary_url)
        self.assertEqual(res_sum.status_code, 200)
        vis = res_sum.json().get('display_visibility', {})
        self.assertFalse(vis['cards']['kamar_tersedia'])
        self.assertTrue(vis['cards']['okupansi_bed'])
        self.assertFalse(vis['charts']['status_kamar'])
        self.assertFalse(vis['charts']['presensi_14_hari'])
        self.assertTrue(vis['charts']['okupansi_gedung'])

        # Pastikan /display/ merender kelas hidden untuk kartu/diagram yang dimatikan
        res_disp = self.client.get(reverse('display_fullscreen'))
        self.assertEqual(res_disp.status_code, 200)
        html = res_disp.content.decode('utf-8')
        self.assertIn('data-disp-card="kamar_tersedia" class="hidden ', html)
        self.assertIn('data-disp-card="okupansi_bed" class="bg-slate-900', html)
        self.assertIn('data-disp-chart="status_kamar" class="hidden ', html)
        self.assertIn('data-disp-chart="okupansi_gedung" class="bg-slate-900', html)
        self.assertIn('data-disp-chart="presensi_14_hari" class="hidden ', html)

    def test_diagram_page_renders_display_visibility_toggles_and_rbac(self):
        # Admin melihat tombol simpan dan seluruh toggle kartu & diagram
        self.client.force_login(self.admin)
        page = self.client.get(reverse('analytics_diagram'))
        self.assertEqual(page.status_code, 200)
        self.assertContains(page, 'id="displayVisibilityPanel"')
        self.assertContains(page, 'id="btnSaveDisplayVisibility"')
        self.assertContains(page, 'data-display-card-key="okupansi_bed"')
        self.assertContains(page, 'data-display-chart-key="okupansi_gedung"')
        self.assertContains(page, 'data-display-chart-key="tren_okupansi_harian"')

        # Viewer tidak boleh menyimpan perubahan tampilan display (403)
        self.client.force_login(self.viewer)
        res_forbid = self.client.put(
            reverse('api_analytics_settings'),
            data={'display_cards': {'okupansi_bed': False}},
            content_type='application/json',
        )
        self.assertEqual(res_forbid.status_code, 403)


