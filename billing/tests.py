import io
from datetime import date, timedelta
from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from decimal import Decimal

from .models import RoomTariff, InvoiceMeta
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
