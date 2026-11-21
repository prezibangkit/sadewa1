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



    def test_admin_can_delete_building(self):

        """

        Admin dapat menghapus gedung beserta kamar/bed kosong di dalamnya.

        """

        self.client.login(username='admin_rooms', password='password123')

        building = Building.objects.create(name='Abimanyu', room_type=Building.TYPE_EXECUTIVE)

        room = Room.objects.create(building=building, number='101', key='Abimanyu-101')

        Bed.objects.create(room=room, code='A')



        response = self.client.post(f'/api/buildings/{building.id}/delete/')

        self.assertEqual(response.status_code, 200)

        self.assertFalse(Building.objects.filter(id=building.id).exists())

        self.assertFalse(Room.objects.filter(id=room.id).exists())



    def test_cannot_delete_occupied_building(self):

        """

        Gedung yang memiliki kamar atau bed terisi tidak dapat dihapus.

        """

        self.client.login(username='admin_rooms', password='password123')
        building = Building.objects.create(name='Arjuna', room_type=Building.TYPE_EXECUTIVE)

        room = Room.objects.create(building=building, number='201', key='Arjuna-201', status=Room.STATUS_TERISI)

        Bed.objects.create(room=room, code='A', is_occupied=True, current_occupant='Dewi')



        response = self.client.post(f'/api/buildings/{building.id}/delete/')

        self.assertEqual(response.status_code, 400)

        self.assertTrue(Building.objects.filter(id=building.id).exists())



    def test_cannot_delete_building_with_active_reservation(self):

        """

        Gedung yang memiliki kamar dengan reservasi aktif tidak dapat dihapus.

        """

        from bookings.models import Reservation

        from datetime import date

        self.client.login(username='admin_rooms', password='password123')

        building = Building.objects.create(name='Kresna', room_type=Building.TYPE_EXECUTIVE)

        room = Room.objects.create(building=building, number='301', key='Kresna-301')

        bed = Bed.objects.create(room=room, code='A')



        Reservation.objects.create(

            guest_name='Peserta Aktif',

            room=room,

            bed=bed,

            room_type=building.room_type,

            check_in=date.today(),

            check_out=date.today(),

            status='Sudah Dikonfirmasi'

        )



        response = self.client.post(f'/api/buildings/{building.id}/delete/')

        self.assertEqual(response.status_code, 400)

        self.assertTrue(Building.objects.filter(id=building.id).exists())



    def test_non_admin_cannot_delete_building(self):

        """

        Pengguna non-admin dilarang menghapus gedung.

        """

        self.client.login(username='regular_user', password='password123')

        building = Building.objects.create(name='Abimanyu', room_type=Building.TYPE_EXECUTIVE)



        response = self.client.post(f'/api/buildings/{building.id}/delete/')

        self.assertEqual(response.status_code, 403)

        self.assertTrue(Building.objects.filter(id=building.id).exists())



    def test_admin_can_delete_bed(self):

        """

        Admin dapat menghapus bed kosong dari kamar dan bed_count kamar berkurang.

        """

        self.client.login(username='admin_rooms', password='password123')

        room = Room.objects.create(building=self.building, number='405', key='Janoko-405', bed_count=2)

        bed_a = Bed.objects.create(room=room, code='A')

        bed_b = Bed.objects.create(room=room, code='B')



        response = self.client.post(f'/api/rooms/beds/{bed_b.id}/delete/')

        self.assertEqual(response.status_code, 200)

        self.assertFalse(Bed.objects.filter(id=bed_b.id).exists())

        self.assertTrue(Bed.objects.filter(id=bed_a.id).exists())

        room.refresh_from_db()

        self.assertEqual(room.bed_count, 1)



    def test_cannot_delete_occupied_bed(self):

        """

        Bed yang sedang terisi tidak dapat dihapus.

        """

        self.client.login(username='admin_rooms', password='password123')

        room = Room.objects.create(building=self.building, number='406', key='Janoko-406', status=Room.STATUS_TERISI)

        bed = Bed.objects.create(room=room, code='A', is_occupied=True, current_occupant='Siti')



        response = self.client.post(f'/api/rooms/beds/{bed.id}/delete/')

        self.assertEqual(response.status_code, 400)

        self.assertTrue(Bed.objects.filter(id=bed.id).exists())



    def test_cannot_delete_bed_with_active_reservation(self):

        """

        Bed yang memiliki reservasi aktif tidak dapat dihapus.

        """

        from bookings.models import Reservation

        from datetime import date

        self.client.login(username='admin_rooms', password='password123')

        room = Room.objects.create(building=self.building, number='407', key='Janoko-407')

        bed = Bed.objects.create(room=room, code='A')



        Reservation.objects.create(

            guest_name='Peserta Reservasi',

            room=room,

            bed=bed,

            room_type=self.building.room_type,

            check_in=date.today(),

            check_out=date.today(),

            status='Menunggu'

        )



        response = self.client.post(f'/api/rooms/beds/{bed.id}/delete/')

        self.assertEqual(response.status_code, 400)

        self.assertTrue(Bed.objects.filter(id=bed.id).exists())



    def test_non_admin_cannot_delete_bed(self):

        """

        Pengguna non-admin dilarang menghapus bed.

        """

        self.client.login(username='regular_user', password='password123')

        room = Room.objects.create(building=self.building, number='408', key='Janoko-408')

        bed = Bed.objects.create(room=room, code='A')



        response = self.client.post(f'/api/rooms/beds/{bed.id}/delete/')

        self.assertEqual(response.status_code, 403)

        self.assertTrue(Bed.objects.filter(id=bed.id).exists())



    def test_admin_can_move_occupant_to_empty_bed(self):

        """

        Admin memindahkan penghuni dari satu bed ke bed kosong lain (Drag & Drop Move).

        """

        self.client.login(username='admin_rooms', password='password123')

        room_a = Room.objects.create(building=self.building, number='501', key='Janoko-501', status=Room.STATUS_TERISI)

        bed_a = Bed.objects.create(room=room_a, code='A', is_occupied=True, current_occupant='Ahmad Dahlan')



        room_b = Room.objects.create(building=self.building, number='502', key='Janoko-502', status=Room.STATUS_TERSEDIA)

        bed_b = Bed.objects.create(room=room_b, code='A', is_occupied=False, current_occupant='')



        response = self.client.post('/api/rooms/occupants/transfer/', {

            'source_bed_id': bed_a.id,

            'target_bed_id': bed_b.id,

        }, content_type='application/json')



        self.assertEqual(response.status_code, 200)

        self.assertEqual(response.data['action'], 'move')



        bed_a.refresh_from_db()

        bed_b.refresh_from_db()

        room_a.refresh_from_db()

        room_b.refresh_from_db()



        self.assertFalse(bed_a.is_occupied)

        self.assertEqual(bed_a.current_occupant, '')

        self.assertEqual(room_a.status, Room.STATUS_TERSEDIA)



        self.assertTrue(bed_b.is_occupied)

        self.assertEqual(bed_b.current_occupant, 'Ahmad Dahlan')

        self.assertEqual(room_b.status, Room.STATUS_TERISI)



    def test_admin_can_swap_occupants_between_two_beds(self):

        """

        Admin menukar kamar/bed antara dua penghuni (Drag & Drop Swap).

        """

        self.client.login(username='admin_rooms', password='password123')

        room_1 = Room.objects.create(building=self.building, number='601', key='Janoko-601', status=Room.STATUS_TERISI)

        bed_1 = Bed.objects.create(room=room_1, code='A', is_occupied=True, current_occupant='Penghuni 1')



        room_2 = Room.objects.create(building=self.building, number='602', key='Janoko-602', status=Room.STATUS_TERISI)

        bed_2 = Bed.objects.create(room=room_2, code='A', is_occupied=True, current_occupant='Penghuni 2')



        response = self.client.post('/api/rooms/occupants/transfer/', {

            'source_bed_id': bed_1.id,

            'target_bed_id': bed_2.id,

        }, content_type='application/json')



        self.assertEqual(response.status_code, 200)

        self.assertEqual(response.data['action'], 'swap')



        bed_1.refresh_from_db()

        bed_2.refresh_from_db()



        self.assertEqual(bed_1.current_occupant, 'Penghuni 2')

        self.assertEqual(bed_2.current_occupant, 'Penghuni 1')



    def test_cannot_transfer_to_damaged_room(self):

        """

        Memindahkan penghuni ke kamar berstatus Rusak harus ditolak.

        """

        self.client.login(username='admin_rooms', password='password123')

        room_src = Room.objects.create(building=self.building, number='701', key='Janoko-701', status=Room.STATUS_TERISI)

        bed_src = Bed.objects.create(room=room_src, code='A', is_occupied=True, current_occupant='Budi Santoso')



        room_dmg = Room.objects.create(building=self.building, number='702', key='Janoko-702', status=Room.STATUS_RUSAK)

        bed_dmg = Bed.objects.create(room=room_dmg, code='A', is_occupied=False)



        response = self.client.post('/api/rooms/occupants/transfer/', {

            'source_bed_id': bed_src.id,

            'target_bed_id': bed_dmg.id,

        }, content_type='application/json')



        self.assertEqual(response.status_code, 400)

        self.assertIn('Rusak', response.data['error'])



    def test_non_admin_cannot_transfer_occupant(self):

        """

        Pengguna non-admin dilarang memindahkan atau menukar penghuni.

        """

        self.client.login(username='regular_user', password='password123')

        room_1 = Room.objects.create(building=self.building, number='801', key='Janoko-801', status=Room.STATUS_TERISI)

        bed_1 = Bed.objects.create(room=room_1, code='A', is_occupied=True, current_occupant='User Biasa')

        room_2 = Room.objects.create(building=self.building, number='802', key='Janoko-802', status=Room.STATUS_TERSEDIA)

        bed_2 = Bed.objects.create(room=room_2, code='A', is_occupied=False)



        response = self.client.post('/api/rooms/occupants/transfer/', {

            'source_bed_id': bed_1.id,

            'target_bed_id': bed_2.id,

        }, content_type='application/json')



        self.assertEqual(response.status_code, 403)



    def test_bed_occupant_update_api(self):

        """

        Admin dan Petugas dapat menetapkan, mengoreksi nama jika salah, dan mengosongkan bed langsung via BedOccupantUpdateAPIView.

        """

        from accounts.models import User

        from .models import RoomHistory

        petugas_user = User.objects.create_user(

            username='petugas_kamar',

            password='password123',

            role=User.PETUGAS,

            status=User.STATUS_ACTIVE

        )



        self.client.login(username='admin_rooms', password='password123')

        room = Room.objects.create(building=self.building, number='901', key='Janoko-901', status=Room.STATUS_TERSEDIA)

        bed = Bed.objects.create(room=room, code='A', is_occupied=False)



        # 1. Admin isi tamu

        res = self.client.post(f'/api/rooms/beds/{bed.id}/occupant/', {

            'action': 'set',

            'occupant_name': 'Dr. Sutomo'

        }, content_type='application/json')

        self.assertEqual(res.status_code, 200)

        bed.refresh_from_db()

        room.refresh_from_db()

        self.assertTrue(bed.is_occupied)

        self.assertEqual(bed.current_occupant, 'Dr. Sutomo')

        self.assertEqual(room.status, Room.STATUS_TERISI)

        self.assertEqual(room.occupant_summary, 'Dr. Sutomo')



        # 2. Koreksi nama penghuni jika terjadi kesalahan ketik (Admin)

        res_rename = self.client.post(f'/api/rooms/beds/{bed.id}/occupant/', {

            'action': 'set',

            'occupant_name': 'Dr. Soetomo'

        }, content_type='application/json')

        self.assertEqual(res_rename.status_code, 200)

        self.assertTrue(res_rename.data['is_rename'])

        bed.refresh_from_db()

        room.refresh_from_db()

        self.assertEqual(bed.current_occupant, 'Dr. Soetomo')

        self.assertEqual(room.occupant_summary, 'Dr. Soetomo')



        # Verifikasi RoomHistory mencatat koreksi nama

        history_rename = RoomHistory.objects.filter(room=room, bed=bed).latest('created_at')

        self.assertIn("Koreksi Nama Penghuni", history_rename.action)

        self.assertIn("Dr. Sutomo", history_rename.action)

        self.assertIn("Dr. Soetomo", history_rename.action)



        # 3. Petugas dapat mengganti nama penghuni jika terjadi kesalahan

        self.client.login(username='petugas_kamar', password='password123')

        res_petugas = self.client.post(f'/api/rooms/beds/{bed.id}/occupant/', {

            'action': 'set',

            'occupant_name': 'Prof. Dr. Soetomo'

        }, content_type='application/json')

        self.assertEqual(res_petugas.status_code, 200)

        self.assertTrue(res_petugas.data['is_rename'])

        bed.refresh_from_db()

        self.assertEqual(bed.current_occupant, 'Prof. Dr. Soetomo')



        # 4. Petugas juga memiliki wewenang pengelolaan di Mapping Room

        res_mapping_petugas = self.client.get('/kamar/mapping/')

        self.assertEqual(res_mapping_petugas.status_code, 200)

        self.assertTrue(res_mapping_petugas.context['is_admin'])



        # 5. Kosongkan bed

        res_clear = self.client.post(f'/api/rooms/beds/{bed.id}/occupant/', {

            'action': 'clear',

        }, content_type='application/json')

        self.assertEqual(res_clear.status_code, 200)

        bed.refresh_from_db()

        room.refresh_from_db()

        self.assertFalse(bed.is_occupied)

        self.assertEqual(bed.current_occupant, '')

        self.assertEqual(room.status, Room.STATUS_TERSEDIA)



    def test_building_visibility_admin_can_toggle_and_non_admin_forbidden(self):

        """

        Hanya Admin yang dapat mengubah status visibilitas gedung (F-DK-2).

        Non-admin ditolak dengan 403 Forbidden.

        """

        bldg = Building.objects.create(name='Puntodewo', room_type='Standard', visible=True)



        # 1. Non-admin coba ubah visibilitas -> 403

        self.client.login(username='regular_user', password='password123')

        res_user = self.client.post(f'/api/buildings/{bldg.id}/visibility/', {'visible': False}, content_type='application/json')

        self.assertEqual(res_user.status_code, 403)

        bldg.refresh_from_db()

        self.assertTrue(bldg.visible)



        # 2. Admin ubah visibilitas -> 200 & visible=False

        self.client.login(username='admin_rooms', password='password123')

        res_admin = self.client.post(f'/api/buildings/{bldg.id}/visibility/', {'visible': False}, content_type='application/json')

        self.assertEqual(res_admin.status_code, 200)

        bldg.refresh_from_db()

        self.assertFalse(bldg.visible)



    def test_dashboard_summary_and_mapping_exclude_hidden_building(self):

        """

        Gedung yang di-hide:

        1. Kapasitas kamar/bed tidak mendistorsi total kartu ringkasan aktif.

        2. Non-admin tidak melihat gedung tersembunyi.

        3. Tidak muncul di Mapping Room.

        """

        # Gedung Aktif

        bldg_active = Building.objects.create(name='Kresna', room_type=Building.TYPE_EXECUTIVE, visible=True)

        r_active = Room.objects.create(building=bldg_active, number='101', key='Kresna-101', status=Room.STATUS_TERSEDIA, bed_count=2)

        Bed.objects.create(room=r_active, code='A')

        Bed.objects.create(room=r_active, code='B')



        # Gedung Tersembunyi

        bldg_hidden = Building.objects.create(name='Bima', room_type='Standard', visible=False)

        r_hidden = Room.objects.create(building=bldg_hidden, number='201', key='Bima-201', status=Room.STATUS_TERSEDIA, bed_count=2)

        Bed.objects.create(room=r_hidden, code='A')

        Bed.objects.create(room=r_hidden, code='B')



        # Test API Summary untuk Non-Admin

        self.client.login(username='regular_user', password='password123')

        res_summary = self.client.get('/api/rooms/summary/')

        self.assertEqual(res_summary.status_code, 200)

        data = res_summary.json()

        bldg_names = [b['gedung'] for b in data['buildings']]

        self.assertIn('Kresna', bldg_names)

        self.assertNotIn('Bima', bldg_names)



        # Totals hanya menghitung gedung aktif (Kresna saja, bukan Bima yang tersembunyi)
        # Bima (1 kamar, 2 bed) tidak boleh terhitung
        self.assertEqual(data['totals']['tersedia'], 1)  # 1 kamar r_active (Kresna-101)
        self.assertEqual(data['totals']['total_bed'], 2)  # 2 bed r_active (A & B)

        # Test API Summary untuk Admin: secara bawaan (tanpa include_hidden atau include_hidden=false)
        # gedung tersembunyi TIDAK disertakan otomatis
        self.client.login(username='admin_rooms', password='password123')
        res_admin_default = self.client.get('/api/rooms/summary/')
        self.assertEqual(res_admin_default.status_code, 200)
        admin_data_default = res_admin_default.json()
        bldg_names_admin_default = [b['gedung'] for b in admin_data_default['buildings']]
        self.assertIn('Kresna', bldg_names_admin_default)
        self.assertNotIn('Bima', bldg_names_admin_default)

        # Ketika Admin secara eksplisit mencentang sertakan gedung tersembunyi (?include_hidden=true)
        res_admin_hidden = self.client.get('/api/rooms/summary/?include_hidden=true')
        self.assertEqual(res_admin_hidden.status_code, 200)
        admin_data_hidden = res_admin_hidden.json()
        bldg_names_admin_hidden = [b['gedung'] for b in admin_data_hidden['buildings']]
        self.assertIn('Kresna', bldg_names_admin_hidden)
        self.assertIn('Bima', bldg_names_admin_hidden)

        # Verifikasi halaman Dashboard tidak memiliki atribut 'checked' pada checkbox toggleHiddenBuildings
        res_dashboard = self.client.get('/')
        self.assertEqual(res_dashboard.status_code, 200)
        html_content = res_dashboard.content.decode('utf-8')
        self.assertIn('id="toggleHiddenBuildings"', html_content)
        self.assertNotIn('id="toggleHiddenBuildings" class="rounded border-slate-300 text-blue-600 focus:ring-blue-500" checked', html_content)

        # Test Mapping Room
        res_mapping = self.client.get('/kamar/mapping/')

        self.assertEqual(res_mapping.status_code, 200)

        mapping_buildings = [b.name for b in res_mapping.context['buildings']]

        self.assertIn('Kresna', mapping_buildings)

        self.assertNotIn('Bima', mapping_buildings)

        all_buildings = [b.name for b in res_mapping.context['all_buildings']]

        self.assertNotIn('Bima', all_buildings)





class RoomMappingFloorsAndWingsTest(TestCase):

    def setUp(self):

        from accounts.models import User

        self.admin = User.objects.create_superuser(

            username='admin_mapping_test',

            password='password123',

            role=User.ADMIN,

            status=User.STATUS_ACTIVE

        )

        self.gatotkaca = Building.objects.create(name='Gatotkaca', room_type=Building.TYPE_STANDARD, visible=True)

        # Create rooms for Gatotkaca:

        # L1 Kiri: 101-111

        for num in range(101, 112):

            r = Room.objects.create(building=self.gatotkaca, number=str(num), key=f'Gatotkaca-{num}')

            Bed.objects.create(room=r, code='A')

            Bed.objects.create(room=r, code='B')

        # L1 Kanan: 112-122

        for num in range(112, 123):

            r = Room.objects.create(building=self.gatotkaca, number=str(num), key=f'Gatotkaca-{num}')

            Bed.objects.create(room=r, code='A')

            Bed.objects.create(room=r, code='B')

        # L2 Kiri: 201-212

        for num in range(201, 213):

            r = Room.objects.create(building=self.gatotkaca, number=str(num), key=f'Gatotkaca-{num}')

            Bed.objects.create(room=r, code='A')

            Bed.objects.create(room=r, code='B')

        # L2 Kanan: 213-224

        for num in range(213, 225):

            r = Room.objects.create(building=self.gatotkaca, number=str(num), key=f'Gatotkaca-{num}')

            Bed.objects.create(room=r, code='A')

            Bed.objects.create(room=r, code='B')



        # Gedung Tetuko

        self.tetuko = Building.objects.create(name='Tetuko', room_type=Building.TYPE_STANDARD, visible=True)

        for num in [101, 112, 201, 213]:

            r = Room.objects.create(building=self.tetuko, number=str(num), key=f'Tetuko-{num}')

            Bed.objects.create(room=r, code='A')



    def test_gatotkaca_and_tetuko_divided_into_floors_and_wings(self):

        self.client.login(username='admin_mapping_test', password='password123')

        res = self.client.get('/kamar/mapping/')

        self.assertEqual(res.status_code, 200)



        buildings_dict = {b.name: b for b in res.context['buildings']}

        self.assertIn('Gatotkaca', buildings_dict)

        self.assertIn('Tetuko', buildings_dict)



        b_gatot = buildings_dict['Gatotkaca']

        self.assertTrue(b_gatot.is_divided)

        self.assertEqual(len(b_gatot.floors), 2)



        # Lantai 1: Sayap Kiri (112-122) & Sayap Kanan (101-111)

        f1 = b_gatot.floors[0]

        self.assertEqual(f1['name'], 'Lantai 1')

        self.assertEqual(f1['total_rooms'], 22)

        self.assertEqual(f1['wings'][0]['name'], 'Sayap Kiri')

        self.assertEqual(f1['wings'][0]['range_label'], '112 - 122')

        self.assertEqual(len(f1['wings'][0]['rooms']), 11)

        self.assertEqual(f1['wings'][0]['rooms'][0].number, '112')

        self.assertEqual(f1['wings'][1]['name'], 'Sayap Kanan')

        self.assertEqual(f1['wings'][1]['range_label'], '101 - 111')

        self.assertEqual(len(f1['wings'][1]['rooms']), 11)

        self.assertEqual(f1['wings'][1]['rooms'][0].number, '101')



        # Lantai 2: Sayap Kiri (213-224) & Sayap Kanan (201-212)

        f2 = b_gatot.floors[1]

        self.assertEqual(f2['name'], 'Lantai 2')

        self.assertEqual(f2['total_rooms'], 24)

        self.assertEqual(f2['wings'][0]['name'], 'Sayap Kiri')

        self.assertEqual(f2['wings'][0]['range_label'], '213 - 224')

        self.assertEqual(len(f2['wings'][0]['rooms']), 12)

        self.assertEqual(f2['wings'][0]['rooms'][0].number, '213')

        self.assertEqual(f2['wings'][1]['name'], 'Sayap Kanan')

        self.assertEqual(f2['wings'][1]['range_label'], '201 - 212')

        self.assertEqual(len(f2['wings'][1]['rooms']), 12)

        self.assertEqual(f2['wings'][1]['rooms'][0].number, '201')



        # Tetuko juga terbagi

        b_tetuko = buildings_dict['Tetuko']

        self.assertTrue(b_tetuko.is_divided)

        self.assertEqual(len(b_tetuko.floors), 2)



        # Cek kehadiran icon bed di halaman

        content = res.content.decode('utf-8')

        self.assertIn('fa-solid fa-bed', content)


class RoomMappingActiveAndUpcomingOccupantTest(TestCase):
    def setUp(self):
        from accounts.models import User
        self.admin = User.objects.create_superuser(
            username='admin_map_occ',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )
        self.building = Building.objects.create(name='Kresna', room_type=Building.TYPE_STANDARD, visible=True, is_asrama=True)
        self.room = Room.objects.create(building=self.building, number='101', key='Kresna-101')
        self.bed_a = Bed.objects.create(room=self.room, code='A')
        self.bed_b = Bed.objects.create(room=self.room, code='B')

    def test_room_card_shows_only_active_occupant_based_on_period(self):
        from bookings.models import Reservation, BookingRequest
        from django.utils import timezone
        from datetime import timedelta

        today = timezone.localdate()
        tomorrow = today + timedelta(days=1)
        day_after = today + timedelta(days=2)
        yesterday = today - timedelta(days=1)

        # 1. Pemesanan mendatang (check_in besok) untuk Bed A
        rsv_future = Reservation.objects.create(
            guest_name='Peserta Mendatang',
            room=self.room,
            bed=self.bed_a,
            check_in=tomorrow,
            check_out=day_after,
            status=BookingRequest.STATUS_KONFIRMASI
        )

        # Login admin dan akses mapping kamar
        self.client.force_login(self.admin)
        res = self.client.get('/kamar/mapping/')
        self.assertEqual(res.status_code, 200)

        # Verifikasi data gedung mapping
        buildings = res.context['buildings']
        kresna = next(b for b in buildings if b.name == 'Kresna')
        rm = next(r for r in kresna.sorted_rooms if r.key == 'Kresna-101')
        beds = {b.code: b for b in rm.beds.all()}

        # Bed A: tidak boleh dianggap terisi hari ini, occupant name tidak boleh aktif
        self.assertFalse(beds['A'].is_occupied)
        self.assertEqual(beds['A'].current_occupant, '')

        # Kamar Kresna-101: status harus tersedia
        self.assertEqual(rm.status, Room.STATUS_TERSEDIA)

        # Konten HTML pada kartu kamar: hanya menampilkan '+ Kosong' dan TIDAK menampilkan nama penghuni yang belum aktif
        content = res.content.decode('utf-8')
        self.assertIn('+ Kosong', content)
        self.assertNotIn('Peserta Mendatang', content)

        # 2. Sekarang buat reservasi yang AKTIF hari ini (check_in kemarin s.d besok) untuk Bed B
        rsv_active = Reservation.objects.create(
            guest_name='Peserta Aktif Hari Ini',
            room=self.room,
            bed=self.bed_b,
            check_in=yesterday,
            check_out=tomorrow,
            status=BookingRequest.STATUS_KONFIRMASI
        )

        res2 = self.client.get('/kamar/mapping/')
        self.assertEqual(res2.status_code, 200)

        buildings2 = res2.context['buildings']
        kresna2 = next(b for b in buildings2 if b.name == 'Kresna')
        rm2 = next(r for r in kresna2.sorted_rooms if r.key == 'Kresna-101')
        beds2 = {b.code: b for b in rm2.beds.all()}

        # Bed B: harus aktif terisi oleh Peserta Aktif Hari Ini
        self.assertTrue(beds2['B'].is_occupied)
        self.assertEqual(beds2['B'].current_occupant, 'Peserta Aktif Hari Ini')

        # Bed A: tetap kosong saat ini dengan reservasi mendatang
        self.assertFalse(beds2['A'].is_occupied)
        self.assertEqual(beds2['A'].current_occupant, '')

        # Kamar Kresna-101 sekarang berstatus 'terisi' karena ada Bed B yang aktif
        self.assertEqual(rm2.status, Room.STATUS_TERISI)

        content2 = res2.content.decode('utf-8')
        self.assertIn('Peserta Aktif Hari Ini', content2)






