from django.test import TestCase
from django.core.exceptions import ValidationError
from datetime import date, timedelta
from rooms.models import Building, Room, Bed
from .models import BookingRequest, Reservation, BedNight
from .services import create_reservation_atomic


class BookingCollisionAndStatusTest(TestCase):
    def setUp(self):
        self.building = Building.objects.create(name='Tetuko', room_type='Standard')
        self.room = Room.objects.create(building=self.building, number='101', key='Tetuko-101')
        self.bed = Bed.objects.create(room=self.room, code='A')

    def test_b3_booking_status_options(self):
        """
        B3: Status pemesanan: Menunggu, Sudah Dikonfirmasi, Check Out Dipercepat, Batal.
        """
        valid_statuses = ['Menunggu', 'Sudah Dikonfirmasi', 'Check Out Dipercepat', 'Batal']
        for s in valid_statuses:
            b = BookingRequest.objects.create(
                requester_name='John Doe',
                requester_wa='08123456789',
                check_in=date(2026, 11, 1),
                check_out=date(2026, 11, 3),
                status=s
            )
            self.assertEqual(b.status, s)

    def test_zero_collision_same_bed_same_date(self):
        """
        Dua pengguna memesan bed yang sama pada tanggal yang sama: hanya satu berhasil (Bab 17.2, Bab 25).
        """
        check_in = date(2026, 11, 10)
        check_out = date(2026, 11, 15)

        # Pemesanan pertama
        rsv1 = create_reservation_atomic(
            guest_name='Tamu 1',
            room=self.room,
            bed=self.bed,
            check_in=check_in,
            check_out=check_out
        )
        self.assertIsNotNone(rsv1.id)

        # Pemesanan kedua pada rentang tanggal yang bersinggungan harus gagal
        with self.assertRaises(ValidationError):
            create_reservation_atomic(
                guest_name='Tamu 2 (Konflik)',
                room=self.room,
                bed=self.bed,
                check_in=date(2026, 11, 12),
                check_out=date(2026, 11, 17)
            )
