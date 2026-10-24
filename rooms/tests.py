from django.test import TestCase
from django.core.exceptions import ValidationError
from .models import Building, Room, Bed


class RoomBusinessRulesTest(TestCase):
    def test_b1_executive_building_rule(self):
        """
        B1: Kamar tipe Executive hanya boleh berada di gedung Arjuna, Kresna, Janoko, atau Abimanyu.
        Gedung Gatotkaca dengan tipe Executive harus ditolak.
        """
        building = Building(name='Gatotkaca', room_type=Building.TYPE_EXECUTIVE)
        with self.assertRaises(ValidationError):
            building.clean()

        # Gedung Arjuna boleh Executive
        arjuna = Building(name='Arjuna', room_type=Building.TYPE_EXECUTIVE)
        arjuna.clean()  # Tidak boleh error

    def test_b2_arjuna_102_single_bed_only(self):
        """
        B2: Arjuna-102 hanya memiliki Single Bed; alokasi ke bed B ditolak.
        """
        arjuna, _ = Building.objects.get_or_create(name='Arjuna', defaults={'room_type': Building.TYPE_EXECUTIVE})
        room, _ = Room.objects.get_or_create(building=arjuna, number='102', key='Arjuna-102')

        self.assertTrue(room.single_bed_only)
        self.assertEqual(room.bed_count, 1)

        # Bed A diizinkan
        bed_a = Bed(room=room, code='A')
        bed_a.clean()

        # Bed B harus ditolak
        bed_b = Bed(room=room, code='B')
        with self.assertRaises(ValidationError):
            bed_b.clean()


class RoomAndBedCreationAPITest(TestCase):
    def setUp(self):
        from accounts.models import User
        self.admin = User.objects.create_superuser(
            username='admin_rooms',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )
        self.user = User.objects.create_user(
            username='regular_user',
            password='password123',
            role=User.USER,
            status=User.STATUS_ACTIVE
        )
        self.building = Building.objects.create(name='Janoko', room_type=Building.TYPE_EXECUTIVE)

    def test_admin_can_add_room_from_mapping(self):
        self.client.login(username='admin_rooms', password='password123')
        response = self.client.post('/api/rooms/create/', {
            'building_id': self.building.id,
            'number': '109',
            'bed_count': 2,
            'single_bed_only': False
        }, content_type='application/json')

        self.assertEqual(response.status_code, 200)
        room = Room.objects.get(key='Janoko-109')
        self.assertEqual(room.beds.count(), 2)
        self.assertEqual(set(room.beds.values_list('code', flat=True)), {'A', 'B'})

    def test_non_admin_cannot_add_room(self):
        self.client.login(username='regular_user', password='password123')
        response = self.client.post('/api/rooms/create/', {
            'building_id': self.building.id,
            'number': '110',
        }, content_type='application/json')
        self.assertEqual(response.status_code, 403)

    def test_admin_can_add_bed_to_room(self):
        self.client.login(username='admin_rooms', password='password123')
        room = Room.objects.create(building=self.building, number='205', key='Janoko-205', bed_count=2)
        Bed.objects.create(room=room, code='A')
        Bed.objects.create(room=room, code='B')

        # Add Bed C
        response = self.client.post(f'/api/rooms/{room.id}/beds/create/', {}, content_type='application/json')
        self.assertEqual(response.status_code, 200)

        room.refresh_from_db()
        self.assertEqual(room.bed_count, 3)
        self.assertTrue(room.beds.filter(code='C').exists())

    def test_cannot_add_bed_to_single_bed_room(self):
        self.client.login(username='admin_rooms', password='password123')
        room = Room.objects.create(building=self.building, number='102', key='Arjuna-102', single_bed_only=True, bed_count=1)
        Bed.objects.create(room=room, code='A')

        response = self.client.post(f'/api/rooms/{room.id}/beds/create/', {}, content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_admin_can_add_multiple_rooms_comma_separated(self):
        """
        Input '301, 302, 303' menghasilkan 3 kamar sekaligus dengan bed masing-masing.
        """
        self.client.login(username='admin_rooms', password='password123')
        response = self.client.post('/api/rooms/create/', {
            'building_id': self.building.id,
            'number': '301, 302, 303',
            'bed_count': 2,
        }, content_type='application/json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['created_count'], 3)
        self.assertTrue(Room.objects.filter(key='Janoko-301').exists())
        self.assertTrue(Room.objects.filter(key='Janoko-302').exists())
        self.assertTrue(Room.objects.filter(key='Janoko-303').exists())
        self.assertEqual(Room.objects.get(key='Janoko-301').beds.count(), 2)

    def test_admin_can_delete_room(self):
        """
        Admin dapat menghapus kamar yang kosong dan tidak memiliki reservasi aktif.
        """
        self.client.login(username='admin_rooms', password='password123')
        room = Room.objects.create(building=self.building, number='401', key='Janoko-401')
        Bed.objects.create(room=room, code='A')

        response = self.client.post(f'/api/rooms/{room.id}/delete/')
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Room.objects.filter(id=room.id).exists())

    def test_cannot_delete_occupied_room(self):
        """
        Kamar yang sedang terisi tidak dapat dihapus (harus checkout dulu).
        """
        self.client.login(username='admin_rooms', password='password123')
        room = Room.objects.create(building=self.building, number='402', key='Janoko-402', status=Room.STATUS_TERISI)
        Bed.objects.create(room=room, code='A', is_occupied=True, current_occupant='Budi')

        response = self.client.post(f'/api/rooms/{room.id}/delete/')
        self.assertEqual(response.status_code, 400)
        self.assertTrue(Room.objects.filter(id=room.id).exists())

    def test_non_admin_cannot_delete_room(self):
        """
        Pengguna non-admin dilarang menghapus kamar.
        """
        self.client.login(username='regular_user', password='password123')
        room = Room.objects.create(building=self.building, number='403', key='Janoko-403')

        response = self.client.post(f'/api/rooms/{room.id}/delete/')
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Room.objects.filter(id=room.id).exists())


