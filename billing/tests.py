import io
import json
from datetime import date, timedelta
from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from decimal import Decimal
from django.utils import timezone

from django.core.files.uploadedfile import SimpleUploadedFile
from .models import RoomTariff, InvoiceMeta, InvoiceSetting
from .export_utils import (
    format_room_bed_from_rsv,
    format_currency,
    clean_filename,
    generate_rent_recap_excel,
    generate_rent_recap_pdf,
    get_column_definitions
)
from bookings.models import Reservation, BookingRequest
from rooms.models import Building, Room, Bed

User = get_user_model()


class RentRecapTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser(
            username='admin_test',
            email='admin@sadewa.test',
            password='password123',
            role='Super Admin',
            full_name='Admin Sadewa'
        )
        self.client = Client()
        self.client.force_login(self.user)

        self.building = Building.objects.create(name='Arjuna', room_type='Standard')
        self.room = Room.objects.create(building=self.building, number='101', key='Arjuna-101')
        self.bed = Bed.objects.create(room=self.room, code='A')

        self.tariff = RoomTariff.objects.create(
            executive=Decimal('350000'),
            standard=Decimal('250000'),
            extra_bed=Decimal('100000'),
            is_active=True
        )

        self.booking_req = BookingRequest.objects.create(
            requester_name='Budi Pemohon',
            requester_wa='08123456789',
            institution_address='PPI Curug Tangerang',
            room_type_preference='Standard',
            rooms_requested=1,
            check_in=date(2026, 10, 20),
            check_out=date(2026, 10, 23),
            status='Sudah Dikonfirmasi'
        )

        self.reservation = Reservation.objects.create(
            booking_request=self.booking_req,
            guest_name='Ahmad Santoso',
            guest_wa='08123456780',
            room=self.room,
            room_type='Standard',
            bed=self.bed,
            check_in=date(2026, 10, 20),
            check_out=date(2026, 10, 23),
            status='Sudah Dikonfirmasi',
            institution='BPSDM Perhubungan',
            training_name='Diklat Penerbangan 2026'
        )

        self.invoice = InvoiceMeta.objects.create(
            reservation=self.reservation,
            night_count=3,
            room_rate=Decimal('250000'),
            subtotal=Decimal('750000'),
            total_due=Decimal('750000'),
            paid_status=InvoiceMeta.PAID_LUNAS
        )

    def test_format_helpers(self):
        self.assertEqual(clean_filename('Test/Nama:File?'), 'Test_Nama_File')
        self.assertEqual(format_currency(250000), 'Rp 250.000')
        room_label = format_room_bed_from_rsv(self.reservation)
        self.assertEqual(room_label, 'Arjuna-101 Bed A')

    def test_rent_recap_view_status_code_and_content(self):
        response = self.client.get(reverse('rent_recap'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ahmad Santoso')
        self.assertContains(response, 'Diklat Penerbangan 2026')
        self.assertContains(response, 'BPSDM Perhubungan')
        self.assertContains(response, 'Arjuna-101 Bed A')
        self.assertContains(response, '20/10/2026')
        self.assertContains(response, '23/10/2026')
        # Verifikasi kontrol pagination / pengaturan halaman
        self.assertContains(response, 'id="recapPageSizeSelect"')
        self.assertContains(response, 'id="recapPaginationContainer"')
        self.assertContains(response, 'id="recapPaginationNav"')
        self.assertContains(response, 'id="recapPaginationInfo"')
        self.assertContains(response, 'initRecapPagination')
        self.assertContains(response, 'changeRecapPageSize')

    def test_rent_recap_view_filtering(self):
        # Filter nama yang cocok
        res = self.client.get(reverse('rent_recap'), {'q_name': 'Ahmad'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.context['items']), 1)

        # Filter nama yang tidak cocok
        res_none = self.client.get(reverse('rent_recap'), {'q_name': 'ZzzNotFound'})
        self.assertEqual(res_none.status_code, 200)
        self.assertEqual(len(res_none.context['items']), 0)

        # Filter diklat / alamat yang cocok
        res_diklat = self.client.get(reverse('rent_recap'), {'q_diklat_alamat': 'Penerbangan'})
        self.assertEqual(res_diklat.status_code, 200)
        self.assertEqual(len(res_diklat.context['items']), 1)

        # Filter periode tanggal
        res_period = self.client.get(reverse('rent_recap'), {
            'start_date': '2026-10-15',
            'end_date': '2026-10-25'
        })
        self.assertEqual(res_period.status_code, 200)
        self.assertEqual(len(res_period.context['items']), 1)

    def test_rent_recap_export_excel(self):
        url = reverse('rent_recap_export')
        response = self.client.get(url, {
            'format': 'excel',
            'columns': 'no,invoice_number,guest_name,training_name,institution,check_in,check_out,room,total_due',
            'selected_ids': str(self.invoice.id),
            'include_ttd': '1'
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        self.assertTrue(len(response.content) > 1000)

    def test_rent_recap_export_pdf(self):
        url = reverse('rent_recap_export')
        response = self.client.get(url, {
            'format': 'pdf',
            'columns': 'no,invoice_number,guest_name,training_name,institution,check_in,check_out,room,total_due',
            'selected_ids': str(self.invoice.id),
            'include_ttd': '1'
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(len(response.content) > 1000)

    def test_rent_recap_active_occupant_count_not_based_on_creation_date(self):
        """
        Memastikan Pengguna Aktif pada kartu kamar di Rekapitulasi Sewa Kamar
        dihitung berdasarkan periode tanggal check-in/check-out, BUKAN tanggal pemesanan (created_at).
        """
        import datetime as dt
        today = timezone.localdate()

        # 1. Tamu Masa Depan (Pesanan baru dibuat hari ini, check-in 10 hari lagi) -> BUKAN Pengguna Aktif
        rsv_future = Reservation.objects.create(
            guest_name='Tamu Masa Depan',
            training_name='Diklat Mendatang',
            room=self.room,
            bed=self.bed,
            check_in=today + dt.timedelta(days=10),
            check_out=today + dt.timedelta(days=15),
            status='Sudah Dikonfirmasi'
        )

        # 2. Tamu Aktif Hari Ini (check-in kemarin, check-out lusa) -> PENGGUNA AKTIF
        rsv_current = Reservation.objects.create(
            guest_name='Tamu Aktif Saat Ini',
            training_name='Diklat Berjalan',
            room=self.room,
            bed=self.bed,
            check_in=today - dt.timedelta(days=1),
            check_out=today + dt.timedelta(days=2),
            status='Sudah Dikonfirmasi'
        )

        # 3. Tamu Masa Lalu (check-out 5 hari lalu, status konfirmasi belum selesai) -> BUKAN Pengguna Aktif
        rsv_past = Reservation.objects.create(
            guest_name='Tamu Masa Lalu',
            training_name='Diklat Lampau',
            room=self.room,
            bed=self.bed,
            check_in=today - dt.timedelta(days=8),
            check_out=today - dt.timedelta(days=5),
            status='Sudah Dikonfirmasi'
        )

        # 4. Tamu Batal (check-in hari ini tapi dibatalkan) -> BUKAN Pengguna Aktif
        rsv_batal = Reservation.objects.create(
            guest_name='Tamu Batal',
            training_name='Diklat Dibatalkan',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=today + dt.timedelta(days=3),
            status='Batal'
        )

        # Panggil halaman Rekapitulasi Sewa Kamar tanpa filter tanggal (kondisi realtime)
        response = self.client.get(reverse('rent_recap'))
        self.assertEqual(response.status_code, 200)

        # Hanya 1 orang yang aktif (yaitu rsv_current yang check_in <= today <= check_out)
        self.assertEqual(response.context['active_count'], 1)
        self.assertContains(response, 'id="statActiveCount">1</span>')
        self.assertContains(response, 'Pengguna Aktif Kamar')

        items_by_name = {item['guest_name']: item for item in response.context['items']}
        self.assertTrue(items_by_name['Tamu Aktif Saat Ini']['is_active'])
        self.assertEqual(items_by_name['Tamu Aktif Saat Ini']['guest_status'], 'Aktif')

        self.assertFalse(items_by_name['Tamu Masa Depan']['is_active'])
        self.assertEqual(items_by_name['Tamu Masa Depan']['guest_status'], 'Mendatang')

        self.assertFalse(items_by_name['Tamu Masa Lalu']['is_active'])
        self.assertEqual(items_by_name['Tamu Masa Lalu']['guest_status'], 'Selesai')

    def test_rent_recap_active_occupant_count_with_period_filter(self):
        """
        Memastikan jika ada filter periode tanggal check-in/out, pengguna aktif dihitung
        sesuai jumlah penghuni pada periode tanggal check-in/check-out yang dipilih.
        """
        import datetime as dt
        today = timezone.localdate()

        rsv1 = Reservation.objects.create(
            guest_name='Peserta Periode Target',
            training_name='Diklat Spesifik',
            room=self.room,
            bed=self.bed,
            check_in=dt.date(2027, 5, 10),
            check_out=dt.date(2027, 5, 15),
            status='Sudah Dikonfirmasi'
        )

        # Filter periode 2027-05-01 s.d 2027-05-31 (masa depan -> belum masuk periode check-in hari ini)
        res = self.client.get(reverse('rent_recap'), {
            'start_date': '2027-05-01',
            'end_date': '2027-05-31'
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['active_count'], 0)
        self.assertEqual(len(res.context['items']), 1)
        self.assertFalse(res.context['items'][0]['is_active'])
        self.assertEqual(res.context['items'][0]['guest_status'], 'Mendatang')

    def test_invoice_meta_update_deposit_extrabed_admin_fee_by_petugas(self):
        petugas = User.objects.create_user(
            username='petugas_test',
            email='petugas@sadewa.test',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas Sadewa'
        )
        self.client.force_login(petugas)

        # Halaman Daftar Tagihan & Invoice Kamar harus menampilkan tombol Atur Biaya
        list_res = self.client.get(reverse('invoices'))
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, 'Atur Biaya')
        self.assertContains(list_res, 'editInvoiceModal')

        # PATCH deposit, extra bed, dan biaya admin
        api_url = reverse('api_invoice_meta', args=[self.invoice.id])
        patch_res = self.client.patch(
            api_url,
            data=json.dumps({
                'extra_bed_count': 1,
                'extra_bed_price': 100000,
                'admin_fee': 25000,
                'deposit': 200000,
                'paid_status': 'Belum Lunas',
                'notes': 'Deposit via transfer'
            }),
            content_type='application/json'
        )
        self.assertEqual(patch_res.status_code, 200)

        self.invoice.refresh_from_db()
        self.reservation.refresh_from_db()

        # Sewa kamar: 3 malam * 250.000 = 750.000
        # Extra bed: 1 bed * 3 malam * 100.000 = 300.000
        # Subtotal = 1.050.000
        # Biaya Admin = +25.000
        # Deposit = -200.000
        # Total Due = 1.050.000 + 25.000 - 200.000 = 875.000
        self.assertEqual(self.invoice.room_total, Decimal('750000'))
        self.assertEqual(self.invoice.extra_bed_count, 1)
        self.assertEqual(self.invoice.extra_bed_total, Decimal('300000'))
        self.assertEqual(self.invoice.subtotal, Decimal('1050000'))
        self.assertEqual(self.invoice.admin_fee, Decimal('25000'))
        self.assertEqual(self.invoice.deposit, Decimal('200000'))
        self.assertEqual(self.invoice.total_due, Decimal('875000'))
        self.assertTrue(self.reservation.extra_bed)

        # Cek tampilan cetak invoice (format ribuan menggunakan tanda titik)
        print_res = self.client.get(reverse('invoice_print', args=[self.invoice.id]))
        self.assertEqual(print_res.status_code, 200)
        self.assertContains(print_res, 'Biaya Admin:')
        self.assertContains(print_res, 'Rp 25.000')
        self.assertContains(print_res, 'Rp 200.000')
        self.assertContains(print_res, 'Rp 875.000')

    def test_invoice_setting_api_get_and_update(self):
        # 1. GET initial setting
        url = reverse('api_invoice_settings')
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn('bank_name', data)
        self.assertIn('sign_title', data)
        self.assertIn('sign_name', data)

        # 2. POST update bank account, QR code, TTD, and title texts
        dummy_png = b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82'
        qr_file = SimpleUploadedFile('sample_qr.png', dummy_png, content_type='image/png')
        sig_file = SimpleUploadedFile('sample_ttd.png', dummy_png, content_type='image/png')

        post_data = {
            'bank_name': 'Bank BNI 46',
            'bank_account_number': '987-654-3210',
            'bank_account_name': 'RPL 019 BLU BALAI DIKLAT PENERBANGAN CURUG',
            'payment_instructions': 'Harap transfer sesuai nominal tepat dan konfirmasi via WA.',
            'sign_title': 'Bendahara Penerima Asrama,',
            'sign_name': 'BUDI SANTOSO, S.E.',
            'sign_nip': '19850101 201012 1 001',
            'sign_city': 'Curug Tangerang',
            'qr_code_image': qr_file,
            'signature_image': sig_file,
        }

        update_res = self.client.post(url, post_data, format='multipart')
        self.assertEqual(update_res.status_code, 200)
        updated_data = update_res.json()
        self.assertEqual(updated_data['bank_name'], 'Bank BNI 46')
        self.assertEqual(updated_data['bank_account_number'], '987-654-3210')
        self.assertEqual(updated_data['sign_title'], 'Bendahara Penerima Asrama,')
        self.assertEqual(updated_data['sign_name'], 'BUDI SANTOSO, S.E.')
        self.assertEqual(updated_data['sign_nip'], '19850101 201012 1 001')
        self.assertIsNotNone(updated_data['qr_code_url'])
        self.assertIsNotNone(updated_data['signature_url'])

        # Verify on database
        setting = InvoiceSetting.get_setting()
        self.assertEqual(setting.bank_account_number, '987-654-3210')
        self.assertEqual(setting.sign_title, 'Bendahara Penerima Asrama,')
        self.assertEqual(setting.sign_name, 'BUDI SANTOSO, S.E.')
        self.assertEqual(setting.sign_nip, '19850101 201012 1 001')

        # 3. Test update TTD via base64 data and clear QR code
        base64_sig = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
        post_data2 = {
            'signature_data': base64_sig,
            'clear_qr_code': '1',
        }
        update_res2 = self.client.post(url, post_data2)
        self.assertEqual(update_res2.status_code, 200)
        setting.refresh_from_db()
        self.assertFalse(bool(setting.qr_code_image))
        self.assertEqual(setting.signature_data, base64_sig)

    def test_invoice_setting_reflected_on_print_and_list(self):
        setting = InvoiceSetting.get_setting()
        setting.bank_name = 'Bank Mandiri Syariah'
        setting.bank_account_number = '1234-5678-9999'
        setting.bank_account_name = 'KAS BLU BP3 CURUG'
        setting.sign_title = 'Kepala Urusan Asrama,'
        setting.sign_name = 'KAPUSDIKLAT BP3 CURUG'
        setting.sign_nip = '19790505 200212 1 003'
        setting.signature_data = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='
        setting.save()

        # Check invoice_detail_print_view
        print_res = self.client.get(reverse('invoice_print', args=[self.invoice.id]))
        self.assertEqual(print_res.status_code, 200)
        self.assertContains(print_res, 'Bank Mandiri Syariah: 1234-5678-9999')
        self.assertContains(print_res, 'KAS BLU BP3 CURUG')
        self.assertContains(print_res, 'Kepala Urusan Asrama,')
        self.assertContains(print_res, 'KAPUSDIKLAT BP3 CURUG')
        self.assertContains(print_res, 'NIP. 19790505 200212 1 003')
        self.assertContains(print_res, 'data:image/png;base64')

        # Check invoice_list_view
        list_res = self.client.get(reverse('invoices'))
        self.assertEqual(list_res.status_code, 200)
        self.assertContains(list_res, 'Atur Rekening, QR &amp; TTD')

    def test_invoice_setting_unauthorized(self):
        viewer = User.objects.create_user(
            username='viewer_only',
            email='viewer@sadewa.test',
            password='password123',
            role='Viewer',
        )
        self.client.force_login(viewer)
        url = reverse('api_invoice_settings')
        res = self.client.post(url, {'bank_name': 'Hacker Bank'})
        self.assertEqual(res.status_code, 403)

    def test_toggle_invoice_setting_button_by_admin(self):
        url = reverse('api_invoice_settings_toggle_button')

        # 1. Admin menyembunyikan tombol (Hide)
        res = self.client.post(url, json.dumps({'visible': False}), content_type='application/json')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['success'])
        self.assertFalse(data['show_setting_button'])

        setting = InvoiceSetting.get_setting()
        self.assertFalse(setting.show_setting_button)

        # 2. Admin memunculkan kembali tombol (Unhide)
        res2 = self.client.post(url, json.dumps({'visible': True}), content_type='application/json')
        self.assertEqual(res2.status_code, 200)
        data2 = res2.json()
        self.assertTrue(data2['success'])
        self.assertTrue(data2['show_setting_button'])

        setting.refresh_from_db()
        self.assertTrue(setting.show_setting_button)

    def test_toggle_invoice_setting_button_unauthorized_for_non_admin(self):
        petugas = User.objects.create_user(
            username='petugas_test',
            email='petugas@sadewa.test',
            password='password123',
            role='Petugas',
            status='active'
        )
        self.client.force_login(petugas)
        url = reverse('api_invoice_settings_toggle_button')
        res = self.client.post(url, json.dumps({'visible': False}), content_type='application/json')
        self.assertEqual(res.status_code, 403)

    def test_invoice_setting_button_visibility_in_list_view(self):
        setting = InvoiceSetting.get_setting()

        # Buat user Petugas
        petugas = User.objects.create_user(
            username='petugas_view',
            email='petugas_view@sadewa.test',
            password='password123',
            role='Petugas',
            status='active'
        )

        # Kasus A: Tombol disembunyikan (Hide)
        setting.show_setting_button = False
        setting.save()

        # Admin melihat halaman saat di-hide:
        # Tombol Atur Rekening disembunyikan (class="hidden"), muncul opsi Unhide
        self.client.force_login(self.user)
        res_admin = self.client.get(reverse('invoices'))
        self.assertEqual(res_admin.status_code, 200)
        self.assertContains(res_admin, 'Unhide Tombol Rekening')
        self.assertContains(res_admin, 'id="btnAturRekeningInvoice"')

        # Petugas (Non-Admin) melihat halaman saat di-hide:
        # Tombol sama sekali tidak ditampilkan / tidak dimunculkan (tidak terlihat)
        self.client.force_login(petugas)
        res_petugas = self.client.get(reverse('invoices'))
        self.assertEqual(res_petugas.status_code, 200)
        self.assertNotContains(res_petugas, 'Atur Rekening, QR &amp; TTD')
        self.assertNotContains(res_petugas, 'Unhide Tombol Rekening')
        self.assertNotContains(res_petugas, 'id="btnHideRekeningInvoice"')
        self.assertNotContains(res_petugas, 'id="btnUnhideRekeningInvoice"')
        self.assertNotContains(res_petugas, 'id="btnAturRekeningInvoice"')

        # Pada saat klik cetak invoice, tombol atur rekening tidak dimunculkan jika di-hide oleh admin
        res_print_hide = self.client.get(reverse('invoice_print', args=[self.invoice.id]))
        self.assertEqual(res_print_hide.status_code, 200)
        self.assertNotContains(res_print_hide, 'Atur Rekening, QR &amp; TTD')
        self.assertNotContains(res_print_hide, 'Ubah Rekening, QR &amp; TTD')

        # Kasus B: Tombol dimunculkan kembali (Unhide)
        setting.show_setting_button = True
        setting.save()

        # Pada saat klik cetak invoice setelah di-unhide, tombol atur rekening muncul kembali
        res_print_unhide = self.client.get(reverse('invoice_print', args=[self.invoice.id]))
        self.assertEqual(res_print_unhide.status_code, 200)
        self.assertContains(res_print_unhide, 'Atur Rekening, QR &amp; TTD')

        # Petugas sekarang dapat melihat tombol Atur Rekening, tetapi tanpa tombol Hide admin
        res_petugas2 = self.client.get(reverse('invoices'))
        self.assertEqual(res_petugas2.status_code, 200)
        self.assertContains(res_petugas2, 'Atur Rekening, QR &amp; TTD')
        self.assertNotContains(res_petugas2, 'id="btnHideRekeningInvoice"')
        self.assertNotContains(res_petugas2, 'id="btnUnhideRekeningInvoice"')

        # Admin melihat tombol Atur Rekening beserta tombol Hide
        self.client.force_login(self.user)
        res_admin2 = self.client.get(reverse('invoices'))
        self.assertEqual(res_admin2.status_code, 200)
        self.assertContains(res_admin2, 'Atur Rekening, QR &amp; TTD')
        self.assertContains(res_admin2, 'id="btnHideRekeningInvoice"')
        self.assertContains(res_admin2, 'Hide Tombol')

    def test_rupiah_thousand_dot_formatting_across_billing_pages(self):
        """
        Memastikan seluruh nominal biaya pada bagian keuangan (Invoice, Cetak Invoice, dan Rekap Sewa)
        ditampilkan menggunakan pemisah tanda titik setiap 3 digit (contoh: Rp 1.000.000).
        """
        from billing.templatetags.billing_filters import format_rupiah_number, format_rp

        self.assertEqual(format_rupiah_number(1000000), '1.000.000')
        self.assertEqual(format_rupiah_number(Decimal('1250000.00')), '1.250.000')
        self.assertEqual(format_rupiah_number(0), '0')
        self.assertEqual(format_rp(1000000), 'Rp 1.000.000')

        # Set invoice dengan nilai tepat Rp 1.000.000 (room_rate 500.000 x 2 malam = 1.000.000)
        self.invoice.room_rate = Decimal('500000')
        self.invoice.night_count = 2
        self.invoice.extra_bed_count = 0
        self.invoice.admin_fee = Decimal('0')
        self.invoice.deposit = Decimal('0')
        self.invoice.paid_status = 'Lunas'
        self.invoice.save()

        self.client.force_login(self.user)

        # 1. Halaman Daftar Invoice & Kwitansi
        res_inv = self.client.get(reverse('invoices'))
        self.assertEqual(res_inv.status_code, 200)
        self.assertContains(res_inv, 'Rp 500.000')
        self.assertContains(res_inv, 'Rp 1.000.000')

        # 2. Halaman Cetak Invoice
        res_print = self.client.get(reverse('invoice_print', args=[self.invoice.id]))
        self.assertEqual(res_print.status_code, 200)
        self.assertContains(res_print, 'Rp 500.000')
        self.assertContains(res_print, 'Rp 1.000.000')

        # 3. Halaman Rekap Sewa
        res_recap = self.client.get(reverse('rent_recap'))
        self.assertEqual(res_recap.status_code, 200)
        self.assertContains(res_recap, 'Rp 1.000.000')

    def test_rent_recap_export_hides_totals_when_subtotal_or_paid_status_unchecked(self):
        """
        Memastikan pada Export Rekap Sewa Kamar (Excel & PDF):
        - Jika kolom subtotal DAN status bayar (paid_status) dicentang, tampilkan
          'Total Terbayar (Lunas):' dan baris 'TOTAL KESELURUHAN'.
        - Jika subtotal ATAU status bayar di-uncheck (salah satu atau keduanya),
          hasil export tidak menampilkan 'Total Terbayar (Lunas):' maupun baris 'TOTAL KESELURUHAN'.
        """
        import base64
        import openpyxl
        import re
        import zlib

        def extract_pdf_text(pdf_bytes):
            chunks = [pdf_bytes]
            for raw_stream in re.findall(rb'stream\r?\n(.*?)\r?\n?endstream', pdf_bytes, re.S):
                data = raw_stream.strip()
                try:
                    data = base64.a85decode(data, adobe=True)
                except Exception:
                    pass
                try:
                    data = zlib.decompress(data)
                except Exception:
                    pass
                chunks.append(data)
            text = b'\n'.join(chunks).decode('latin1', errors='ignore')
            return text.replace('\\(', '(').replace('\\)', ')')

        url = reverse('rent_recap_export')

        # 1. Kedua kolom (subtotal & paid_status) dicentang -> tampilkan keduanya
        cols_both = 'no,guest_name,subtotal,total_due,paid_status'
        res_xls_both = self.client.get(url, {
            'format': 'excel',
            'columns': cols_both,
            'selected_ids': str(self.invoice.id),
        })
        self.assertEqual(res_xls_both.status_code, 200)
        wb_both = openpyxl.load_workbook(io.BytesIO(res_xls_both.content))
        ws_both = wb_both.active
        self.assertIn('Total Terbayar (Lunas):', str(ws_both.cell(row=3, column=1).value))
        all_vals_both = [
            str(ws_both.cell(row=r, column=c).value or '')
            for r in range(1, ws_both.max_row + 1)
            for c in range(1, ws_both.max_column + 1)
        ]
        self.assertTrue(any('TOTAL KESELURUHAN' in v for v in all_vals_both))
        self.assertEqual(ws_both.max_row, 6)  # 4 header/info + 1 data + 1 summary

        res_pdf_both = self.client.get(url, {
            'format': 'pdf',
            'columns': cols_both,
            'selected_ids': str(self.invoice.id),
        })
        self.assertEqual(res_pdf_both.status_code, 200)
        pdf_txt_both = extract_pdf_text(res_pdf_both.content)
        self.assertIn('Total Terbayar (Lunas):', pdf_txt_both)
        self.assertIn('TOTAL KESELURUHAN', pdf_txt_both)

        # 2. Uji 3 kasus uncheck: tanpa subtotal, tanpa paid_status, dan tanpa keduanya
        unchecked_cases = [
            ('no_subtotal', 'no,guest_name,total_due,paid_status'),
            ('no_paid_status', 'no,guest_name,subtotal,total_due'),
            ('neither', 'no,guest_name,room,night_count'),
        ]
        for label, cols_str in unchecked_cases:
            with self.subTest(case=label):
                # Excel
                res_xls = self.client.get(url, {
                    'format': 'excel',
                    'columns': cols_str,
                    'selected_ids': str(self.invoice.id),
                })
                self.assertEqual(res_xls.status_code, 200)
                wb = openpyxl.load_workbook(io.BytesIO(res_xls.content))
                ws = wb.active
                row3_val = str(ws.cell(row=3, column=1).value or '')
                self.assertIn('Total Transaksi: 1 Data', row3_val)
                self.assertNotIn('Total Terbayar (Lunas)', row3_val)
                all_vals = [
                    str(ws.cell(row=r, column=c).value or '')
                    for r in range(1, ws.max_row + 1)
                    for c in range(1, ws.max_column + 1)
                ]
                self.assertFalse(any('TOTAL KESELURUHAN' in v for v in all_vals))
                self.assertEqual(ws.max_row, 5)  # 4 header/info + 1 data, tanpa baris summary

                # PDF
                res_pdf = self.client.get(url, {
                    'format': 'pdf',
                    'columns': cols_str,
                    'selected_ids': str(self.invoice.id),
                })
                self.assertEqual(res_pdf.status_code, 200)
                pdf_txt = extract_pdf_text(res_pdf.content)
                self.assertIn('Total Transaksi:', pdf_txt)
                self.assertNotIn('Total Terbayar (Lunas)', pdf_txt)
                self.assertNotIn('TOTAL KESELURUHAN', pdf_txt)
