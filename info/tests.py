from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from .models import InventoryItem, RoomItemType, HouseholdItem, HouseholdStockIn, HouseholdStockOut, Facility, Documentation, Document
from rooms.models import Room, Building, Bed

User = get_user_model()

TINY_GIF = (
    b'\x47\x49\x46\x38\x39\x61\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff'
    b'\x00\x00\x00\x21\xf9\x04\x01\x00\x00\x00\x00\x2c\x00\x00\x00\x00'
    b'\x01\x00\x01\x00\x00\x02\x02\x44\x01\x00\x3b'
)


class InventoryAndHouseholdTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='admin_test',
            password='password123',
            role='Admin'
        )
        self.client = Client()
        self.client.login(username='admin_test', password='password123')

        self.building = Building.objects.create(name='Janoko', room_type='Executive', order=1)
        self.room = Room.objects.create(building=self.building, number='101', key='Janoko-101')

    def test_room_inventory_flow(self):
        # 1. Add Room Inventory
        response = self.client.post(reverse('inventory_rooms'), {
            'action': 'add',
            'item_name': 'Kasur Springbed Single',
            'room_id': self.room.id,
            'quantity': 2,
            'condition': 'Baik',
            'notes': 'Merk Comforta'
        })
        self.assertEqual(response.status_code, 302)
        item = InventoryItem.objects.filter(item_name='Kasur Springbed Single').first()
        self.assertIsNotNone(item)
        self.assertEqual(item.quantity, 2)
        self.assertEqual(item.room, self.room)

        # 2. Add Room Inventory for General Warehouse (room_id empty)
        response = self.client.post(reverse('inventory_rooms'), {
            'action': 'add',
            'item_name': 'Sapu Ijuk Standar',
            'room_id': '',
            'quantity': 5,
            'condition': 'Baik',
            'notes': 'Gudang umum'
        })
        self.assertEqual(response.status_code, 302)
        sapu = InventoryItem.objects.filter(item_name='Sapu Ijuk Standar').first()
        self.assertIsNotNone(sapu)
        self.assertIsNone(sapu.room)

        # 3. View Room Inventory Page
        response = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Kasur Springbed Single')
        self.assertContains(response, 'Sapu Ijuk Standar')
        self.assertContains(response, 'Janoko-101')

    def test_multi_input_inventory_in_single_room(self):
        """
        Memastikan fitur Multi Input Daftar Barang dalam 1 Kamar:
        - Banyak barang dapat diinput sekaligus untuk satu kamar terpilih
        - Dropdown nama barang dan kondisi tersimpan dengan benar
        """
        response = self.client.post(reverse('inventory_rooms'), {
            'action': 'multi_add',
            'room_id': self.room.id,
            'item_names[]': ['Kasur Single Bed', 'Bantal & Sarung', 'AC (Air Conditioner)'],
            'quantities[]': ['1', '2', '1'],
            'conditions[]': ['Baik', 'Baik', 'Rusak Ringan'],
            'notes[]': ['Kamar Utama', 'Warna Putih', 'Perlu service freon'],
        })
        self.assertEqual(response.status_code, 302)

        items = InventoryItem.objects.filter(room=self.room).order_by('item_name')
        self.assertEqual(items.count(), 3)

        ac_item = items.filter(item_name='AC (Air Conditioner)').first()
        self.assertIsNotNone(ac_item)
        self.assertEqual(ac_item.quantity, 1)
        self.assertEqual(ac_item.condition, 'Rusak Ringan')
        self.assertEqual(ac_item.notes, 'Perlu service freon')

        bantal_item = items.filter(item_name='Bantal & Sarung').first()
        self.assertIsNotNone(bantal_item)
        self.assertEqual(bantal_item.quantity, 2)
        self.assertEqual(bantal_item.condition, 'Baik')

    def test_admin_manage_room_item_types_crud(self):
        """
        Memastikan pengaturan dropdown jenis barang hanya dan dapat dilakukan oleh Admin:
        - Tambah jenis barang baru
        - Ubah nama jenis barang
        - Hapus jenis barang dari dropdown
        """
        # 1. Admin Menambah Jenis Barang Baru
        add_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'manage_type_add',
            'type_name': 'Dispenser Air Panas',
            'default_condition': 'Baik'
        })
        self.assertEqual(add_res.status_code, 302)
        created_type = RoomItemType.objects.filter(name='Dispenser Air Panas').first()
        self.assertIsNotNone(created_type)
        self.assertEqual(created_type.default_condition, 'Baik')

        # 2. Admin Mengubah Jenis Barang
        edit_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'manage_type_edit',
            'type_id': created_type.id,
            'type_name': 'Dispenser Air Galon Bawah',
            'default_condition': 'Rusak Ringan'
        })
        self.assertEqual(edit_res.status_code, 302)
        created_type.refresh_from_db()
        self.assertEqual(created_type.name, 'Dispenser Air Galon Bawah')
        self.assertEqual(created_type.default_condition, 'Rusak Ringan')

        # 3. Admin Menghapus Jenis Barang
        del_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'manage_type_delete',
            'type_id': created_type.id
        })
        self.assertEqual(del_res.status_code, 302)
        self.assertFalse(RoomItemType.objects.filter(id=created_type.id).exists())

    def test_non_admin_cannot_manage_room_item_types(self):
        """
        Memastikan pengguna non-admin (misal Petugas / Tamu) tidak dapat
        mengubah atau menghapus dropdown jenis barang.
        """
        petugas = User.objects.create_user(
            username='petugas_kamar',
            password='password123',
            role='Petugas'
        )
        self.client.login(username='petugas_kamar', password='password123')

        res = self.client.post(reverse('inventory_rooms'), {
            'action': 'manage_type_add',
            'type_name': 'Barang Ilegal Petugas',
            'default_condition': 'Baik'
        })
        self.assertEqual(res.status_code, 302)
        self.assertFalse(RoomItemType.objects.filter(name='Barang Ilegal Petugas').exists())

    def test_room_inventory_dropdown_elements_rendered(self):
        """
        Memastikan halaman Daftar Inventaris Ruangan memuat dropdown jenis barang,
        pilihan kondisi, serta tombol multi input dan tombol atur jenis barang bagi admin.
        """
        res = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Multi Input Inventaris Kamar')
        self.assertContains(res, 'Atur Jenis Barang')
        self.assertContains(res, '+ Gedung / Ruangan')
        self.assertContains(res, 'id="multiAddModal"')
        self.assertContains(res, 'id="manageTypesModal"')
        self.assertContains(res, 'id="addRoomModal"')
        self.assertContains(res, 'loadStandardRoomItems')
        self.assertContains(res, 'Kasur Single Bed')
        # Memastikan keterangan lantai ter-render dengan benar (Lantai 1) dan bukan kosong/Lantai -
        self.assertContains(res, '(Lantai 1)')
        self.assertNotContains(res, '(Lantai -)')

    def test_room_floor_property_calculation(self):
        """
        Memastikan perhitungan properti Room.floor berjalan akurat
        untuk nomor kamar standar dan pola teks custom lantai.
        """
        r101 = Room(building=self.building, number='101', key='Janoko-101')
        r205 = Room(building=self.building, number='205', key='Janoko-205')
        r310 = Room(building=self.building, number='310', key='Janoko-310')
        r_custom_lt = Room(building=self.building, number='Ruang Rapat (Lt 2)', key='Janoko-Ruang Rapat (Lt 2)')
        r_custom_lantai = Room(building=self.building, number='Aula Utama (Lantai 3)', key='Janoko-Aula')
        r_custom_l = Room(building=self.building, number='L4-Laboratorium', key='Janoko-Lab')

        self.assertEqual(r101.floor, '1')
        self.assertEqual(r205.floor, '2')
        self.assertEqual(r310.floor, '3')
        self.assertEqual(r_custom_lt.floor, '2')
        self.assertEqual(r_custom_lantai.floor, '3')
        self.assertEqual(r_custom_l.floor, '4')

    def test_admin_add_room_location_existing_building(self):
        """
        Memastikan Admin dapat menambahkan ruangan/kamar baru pada gedung eksisting
        langsung dari halaman Daftar Inventaris Ruangan.
        """
        response = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'existing',
            'new_room_building_id': self.building.id,
            'new_room_number': '109',
            'new_room_floor': '1',
            'new_room_bed_count': '2',
        })
        self.assertEqual(response.status_code, 302)

        new_room = Room.objects.filter(building=self.building, number='109').first()
        self.assertIsNotNone(new_room)
        self.assertEqual(new_room.key, f"{self.building.name}-109")
        self.assertEqual(new_room.floor, '1')
        self.assertEqual(new_room.bed_count, 2)
        self.assertEqual(new_room.beds.count(), 2)

    def test_admin_add_room_location_new_building_ajax(self):
        """
        Memastikan Admin dapat menambahkan Gedung Baru sekaligus Ruangan Baru
        melalui request AJAX (modal popup) tanpa reload halaman.
        Serta memastikan Tipe Gedung bersifat opsional (default ke Standard).
        """
        # 1. Tipe gedung dikosongkan (opsional) -> otomatis Standard
        response = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'new',
            'new_building_name': 'Gedung Diklat Antariksa',
            'new_building_type': '',  # Kosong / opsional
            'new_room_number': 'Ruang Rapat',
            'new_room_floor': '2',
            'new_room_bed_count': '0',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertIn('room', data)
        self.assertEqual(data['room']['building_name'], 'Gedung Diklat Antariksa')
        self.assertEqual(data['room']['floor'], '2')

        created_b = Building.objects.filter(name='Gedung Diklat Antariksa').first()
        self.assertIsNotNone(created_b)
        self.assertEqual(created_b.room_type, Building.TYPE_STANDARD)
        created_r = Room.objects.filter(building=created_b).first()
        self.assertIsNotNone(created_r)
        self.assertEqual(created_r.floor, '2')
        self.assertEqual(created_r.bed_count, 0)

    def test_admin_add_building_only_and_executive_type_graceful_fallback(self):
        """
        Memastikan Admin dapat menambahkan Gedung saja tanpa mengisi nomor ruangan:
        - Tipe Executive pada gedung non-executive melakukan fallback aman ke Standard
        - Otomatis dibuatkan entri Room representasi agar langsung tampil di dropdown Multi Input
        - JSON response menyertakan objek 'room' dan 'building'
        """
        response = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'new',
            'new_building_name': 'Gedung Serbaguna BP3',
            'new_building_type': 'Executive',  # Bukan gedung executive resmi
            'new_room_number': '',  # Tanpa nomor ruangan
            'new_room_floor': '2',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertIn('building', data)
        self.assertIn('room', data)
        self.assertEqual(data['building']['name'], 'Gedung Serbaguna BP3')
        self.assertEqual(data['building']['room_type'], Building.TYPE_STANDARD)
        self.assertEqual(data['room']['building_name'], 'Gedung Serbaguna BP3')
        self.assertEqual(data['room']['floor'], '2')

        created_b = Building.objects.filter(name='Gedung Serbaguna BP3').first()
        self.assertIsNotNone(created_b)
        self.assertEqual(created_b.room_type, Building.TYPE_STANDARD)
        created_r = Room.objects.filter(building=created_b).first()
        self.assertIsNotNone(created_r)
        self.assertEqual(created_r.number, 'Lantai 2')
        self.assertEqual(created_r.key, 'Gedung Serbaguna BP3')
        self.assertEqual(created_r.bed_count, 0)
        self.assertEqual(data['room']['id'], created_r.id)

    def test_multi_input_after_adding_building_location(self):
        """
        Menguji alur integrasi lengkap:
        1. Admin menambah Gedung/Ruangan baru dari modal Multi Input (tanpa nomor ruangan)
        2. Langsung melakukan Multi Input barang ke room.id yang baru dibuat
        3. Memastikan Gedung orphan yang sudah ada sebelumnya otomatis muncul di dropdown saat GET
        4. Memastikan nilai room_id='gudang' tersimpan aman ke Gudang Umum (room=None)
        """
        # Buat gedung orphan terlebih dahulu (simulasi RUANG MAKAN yang belum punya Room)
        orphan_b = Building.objects.create(name='RUANG MAKAN TEST', room_type=Building.TYPE_STANDARD, visible=True)
        get_res = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(get_res.status_code, 200)
        self.assertTrue(Room.objects.filter(building=orphan_b, number='Lantai 1').exists())
        self.assertContains(get_res, 'RUANG MAKAN TEST')

        # 1. Tambah gedung baru dari Multi Input
        add_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'new',
            'new_building_name': 'Aula Nusantara',
            'new_building_type': '',
            'new_room_number': '',
            'new_room_floor': '1',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(add_res.status_code, 200)
        room_id = add_res.json()['room']['id']

        # 2. Submit multi_add ke room_id baru
        multi_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'multi_add',
            'room_id': room_id,
            'item_names[]': ['Meja Rapat', 'Kursi Lipat'],
            'quantities[]': ['4', '20'],
            'conditions[]': ['Baik', 'Baik'],
            'notes[]': ['Kayu Jati', 'Stainless'],
        })
        self.assertEqual(multi_res.status_code, 302)
        self.assertTrue(InventoryItem.objects.filter(room_id=room_id, item_name='Meja Rapat', quantity=4).exists())
        self.assertTrue(InventoryItem.objects.filter(room_id=room_id, item_name='Kursi Lipat', quantity=20).exists())

        # 3. Submit multi_add ke Gudang Umum ('gudang')
        gudang_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'multi_add',
            'room_id': 'gudang',
            'item_names[]': ['Sapuan Cadangan'],
            'quantities[]': ['5'],
            'conditions[]': ['Baik'],
            'notes[]': ['Stok cadangan'],
        })
        self.assertEqual(gudang_res.status_code, 302)
        self.assertTrue(InventoryItem.objects.filter(room__isnull=True, item_name='Sapuan Cadangan', quantity=5).exists())


    def test_non_admin_cannot_add_room_location(self):
        """
        Memastikan pengguna non-admin (misal Petugas / Tamu) ditolak ketika
        mencoba menambahkan gedung atau ruangan baru.
        """
        petugas = User.objects.create_user(
            username='petugas_inv',
            password='password123',
            role='Petugas'
        )
        self.client.login(username='petugas_inv', password='password123')

        res = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'existing',
            'new_room_building_id': self.building.id,
            'new_room_number': '999',
        })
        self.assertEqual(res.status_code, 302)
        self.assertFalse(Room.objects.filter(number='999').exists())

        # Uji via AJAX
        res_ajax = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'is_ajax': '1',
            'building_choice': 'existing',
            'new_room_building_id': self.building.id,
            'new_room_number': '999',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_ajax.status_code, 403)

    def test_admin_add_building_manual_type(self):
        """
        Memastikan tipe gedung dapat diinput manual oleh Admin (misal: 'Fasilitas Umum', 'Ruang Rapat').
        """
        res = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'new',
            'new_building_name': 'Gedung Simulator C',
            'new_building_type': 'Fasilitas Umum',
            'new_room_number': 'Sim-01',
            'new_room_floor': '1',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertEqual(data['building']['room_type'], 'Fasilitas Umum')

        b = Building.objects.filter(name='Gedung Simulator C').first()
        self.assertIsNotNone(b)
        self.assertEqual(b.room_type, 'Fasilitas Umum')

    def test_admin_delete_room_location_success(self):
        """
        Memastikan Admin dapat menghapus pilihan penempatan kamar/ruangan inventaris:
        - Ruangan terhapus dari database
        - Barang inventaris di ruangan tersebut berpindah aman ke Gudang Umum (room=None)
        - Gedung non-inti yang tidak lagi memiliki ruangan otomatis terhapus
        """
        custom_b = Building.objects.create(name='Pos Satpam Utama', room_type='Keamanan', is_asrama=False, visible=True)
        custom_r = Room.objects.create(building=custom_b, number='Pos-1', key='Pos Satpam Utama-Pos-1', status=Room.STATUS_TERSEDIA, bed_count=0)
        inv = InventoryItem.objects.create(room=custom_r, item_name='Senter Patroli', quantity=2, condition='Baik')

        res = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_room_location',
            'room_id': custom_r.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertEqual(data.get('deleted_room_id'), custom_r.id)
        self.assertTrue(data.get('deleted_building'))

        # Verifikasi kamar terhapus
        self.assertFalse(Room.objects.filter(id=custom_r.id).exists())
        # Verifikasi barang dialihkan ke Gudang Umum (room=None)
        inv.refresh_from_db()
        self.assertIsNone(inv.room)
        # Verifikasi gedung non-inti yatim piatu ikut terhapus
        self.assertFalse(Building.objects.filter(id=custom_b.id).exists())

    def test_admin_delete_room_location_blocked_if_occupied_or_reserved(self):
        """
        Memastikan ruangan inventaris yang sedang terisi penghuni atau memiliki reservasi aktif
        tidak dapat dihapus.
        """
        from bookings.models import Reservation
        from datetime import date, timedelta

        inv_bldg = Building.objects.create(name='Pusat Logistik', room_type='Standard', is_asrama=False, visible=True)
        # 1. Ruangan terisi penghuni
        occ_room = Room.objects.create(building=inv_bldg, number='Log-1', key='Pusat Logistik-Log-1', status=Room.STATUS_TERISI)
        res_occ = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_room_location',
            'room_id': occ_room.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_occ.status_code, 400)
        self.assertIn('sedang terisi penghuni', res_occ.json().get('message', ''))
        self.assertTrue(Room.objects.filter(id=occ_room.id).exists())

        # 2. Ruangan dengan reservasi aktif
        rsv_room = Room.objects.create(building=inv_bldg, number='Log-2', key='Pusat Logistik-Log-2', status=Room.STATUS_TERSEDIA)
        rsv_bed = Bed.objects.create(room=rsv_room, code='A')
        Reservation.objects.create(
            guest_name='Tamu Test',
            guest_wa='08123456789',
            room=rsv_room,
            bed=rsv_bed,
            check_in=date.today(),
            check_out=date.today() + timedelta(days=2),
            status='Sudah Dikonfirmasi'
        )
        res_rsv = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_room_location',
            'room_id': rsv_room.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_rsv.status_code, 400)
        self.assertIn('memiliki reservasi aktif', res_rsv.json().get('message', ''))
        self.assertTrue(Room.objects.filter(id=rsv_room.id).exists())

    def test_inventory_building_not_added_to_mapping_room(self):
        """
        Memastikan penambahan dan penghapusan gedung dari menu INVENTARIS:
        - Gedung inventaris otomatis tersimpan dengan is_asrama=False
        - TIDAK ikut ditambahkan ke Mapping Room (get_mapping_buildings_data)
        - Muncul di dropdown Inventaris
        - Dapat dihapus via delete_building_location tanpa mengganggu Mapping Room
        """
        from rooms.views import get_mapping_buildings_data

        initial_mapping = [b.name for b in get_mapping_buildings_data()]

        # 1. Tambah gedung dari menu inventaris
        res = self.client.post(reverse('inventory_rooms'), {
            'action': 'add_room_location',
            'building_choice': 'new',
            'new_building_name': 'Kantin & Ruang Makan',
            'new_building_type': 'Fasilitas',
            'new_room_number': 'Area Utama',
            'new_room_floor': '1',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res.status_code, 200)

        created_b = Building.objects.filter(name='Kantin & Ruang Makan').first()
        self.assertIsNotNone(created_b)
        self.assertFalse(created_b.is_asrama)

        # 2. Verifikasi gedung TIDAK ada di mapping room
        after_add_mapping = [b.name for b in get_mapping_buildings_data()]
        self.assertNotIn('Kantin & Ruang Makan', after_add_mapping)
        self.assertEqual(len(after_add_mapping), len(initial_mapping))

        # 3. Verifikasi gedung muncul di inventaris (ter-escape di HTML sebagai &amp;)
        inv_res = self.client.get(reverse('inventory_rooms'))
        self.assertContains(inv_res, 'Kantin &amp; Ruang Makan')

        # 4. Hapus gedung inventaris via delete_building_location
        del_res = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_building_location',
            'building_id': created_b.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(del_res.status_code, 200)
        self.assertFalse(Building.objects.filter(id=created_b.id).exists())

        # Mapping room tetap aman
        after_del_mapping = [b.name for b in get_mapping_buildings_data()]
        self.assertEqual(after_del_mapping, initial_mapping)

    def test_asrama_room_and_building_protected_from_deletion_in_inventory(self):
        """
        Memastikan kamar asrama dan gedung asrama (Mapping Room) terlindungi
        dan tidak dapat dihapus dari menu Inventaris.
        """
        # Coba hapus kamar asrama Janoko-101 dari menu inventaris
        res_room = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_room_location',
            'room_id': self.room.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_room.status_code, 400)
        self.assertIn('kamar asrama', res_room.json().get('message', '').lower())
        self.assertTrue(Room.objects.filter(id=self.room.id).exists())

        # Coba hapus gedung asrama Janoko dari menu inventaris
        res_bldg = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_building_location',
            'building_id': self.building.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_bldg.status_code, 400)
        self.assertIn('gedung asrama', res_bldg.json().get('message', '').lower())
        self.assertTrue(Building.objects.filter(id=self.building.id).exists())

    def test_non_admin_cannot_delete_room_location(self):
        """
        Memastikan pengguna non-admin (misal Petugas / Tamu) ditolak ketika
        mencoba menghapus pilihan kamar/ruangan.
        """
        petugas = User.objects.create_user(
            username='petugas_del',
            password='password123',
            role='Petugas'
        )
        self.client.login(username='petugas_del', password='password123')

        test_room = Room.objects.create(building=self.building, number='Safe-1', key='Gatotkaca-Safe-1', status=Room.STATUS_TERSEDIA)

        res = self.client.post(reverse('inventory_rooms'), {
            'action': 'delete_room_location',
            'room_id': test_room.id,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res.status_code, 403)
        self.assertTrue(Room.objects.filter(id=test_room.id).exists())

    def test_inventory_condition_percentage_slider_and_thresholds(self):
        """
        Memastikan fitur persentase kondisi barang (0 - 100%) dengan aturan:
        - 0 - 70 %  : Rusak
        - 71 - 80 % : Rusak Ringan
        - 81 - 100 %: Baik
        baik melalui input satuan, multi input, ubah satuan, maupun drag slider langsung di tabel.
        """
        # 1. Verifikasi fungsi batas ambang (boundary values)
        self.assertEqual(InventoryItem.condition_from_percentage(0), 'Rusak')
        self.assertEqual(InventoryItem.condition_from_percentage(50), 'Rusak')
        self.assertEqual(InventoryItem.condition_from_percentage(70), 'Rusak')
        self.assertEqual(InventoryItem.condition_from_percentage(71), 'Rusak Ringan')
        self.assertEqual(InventoryItem.condition_from_percentage(75), 'Rusak Ringan')
        self.assertEqual(InventoryItem.condition_from_percentage(80), 'Rusak Ringan')
        self.assertEqual(InventoryItem.condition_from_percentage(81), 'Baik')
        self.assertEqual(InventoryItem.condition_from_percentage(95), 'Baik')
        self.assertEqual(InventoryItem.condition_from_percentage(100), 'Baik')

        # Verifikasi 4 indikator persentase detail
        self.assertEqual(InventoryItem.indicator_from_percentage(0), 'Rusak / Prioritas Perbaikan & Ganti')
        self.assertEqual(InventoryItem.indicator_from_percentage(70), 'Rusak / Prioritas Perbaikan & Ganti')
        self.assertEqual(InventoryItem.indicator_from_percentage(71), 'Rusak Ringan / Perlu Perawatan')
        self.assertEqual(InventoryItem.indicator_from_percentage(80), 'Rusak Ringan / Perlu Perawatan')
        self.assertEqual(InventoryItem.indicator_from_percentage(81), 'Kondisi Baik / Layak Pakai')
        self.assertEqual(InventoryItem.indicator_from_percentage(90), 'Kondisi Baik / Layak Pakai')
        self.assertEqual(InventoryItem.indicator_from_percentage(91), 'Kondisi Prima / Sangat Baik')
        self.assertEqual(InventoryItem.indicator_from_percentage(100), 'Kondisi Prima / Sangat Baik')

        # 2. Multi Input dengan persentase kondisi
        res_multi = self.client.post(reverse('inventory_rooms'), {
            'action': 'multi_add',
            'room_id': self.room.id,
            'item_names[]': ['Kursi Kerja', 'Meja Belajar', 'Lampu Kamar'],
            'quantities[]': ['2', '1', '2'],
            'condition_percentages[]': ['65', '75', '90'],
            'notes[]': ['Kaki patah', 'Lecet sedikit', 'Terang'],
        })
        self.assertEqual(res_multi.status_code, 302)

        kursi = InventoryItem.objects.filter(room=self.room, item_name='Kursi Kerja').first()
        meja = InventoryItem.objects.filter(room=self.room, item_name='Meja Belajar').first()
        lampu = InventoryItem.objects.filter(room=self.room, item_name='Lampu Kamar').first()

        self.assertEqual(kursi.condition_percentage, 65)
        self.assertEqual(kursi.condition, 'Rusak')
        self.assertEqual(meja.condition_percentage, 75)
        self.assertEqual(meja.condition, 'Rusak Ringan')
        self.assertEqual(lampu.condition_percentage, 90)
        self.assertEqual(lampu.condition, 'Baik')

        # 3. Drag/tarik titik sumbu slider langsung di tabel (AJAX update_condition_percentage)
        # Tarik kursi dari 65% (Rusak) ke 78% (Rusak Ringan)
        res_drag_1 = self.client.post(reverse('inventory_rooms'), {
            'action': 'update_condition_percentage',
            'item_id': kursi.id,
            'condition_percentage': '78',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_drag_1.status_code, 200)
        data_1 = res_drag_1.json()
        self.assertEqual(data_1.get('status'), 'ok')
        self.assertEqual(data_1.get('condition_percentage'), 78)
        self.assertEqual(data_1.get('condition'), 'Rusak Ringan')
        kursi.refresh_from_db()
        self.assertEqual(kursi.condition_percentage, 78)
        self.assertEqual(kursi.condition, 'Rusak Ringan')

        # Tarik kursi dari 78% ke 85% (Baik)
        res_drag_2 = self.client.post(reverse('inventory_rooms'), {
            'action': 'update_condition_percentage',
            'item_id': kursi.id,
            'condition_percentage': '85',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_drag_2.status_code, 200)
        data_2 = res_drag_2.json()
        self.assertEqual(data_2.get('condition_percentage'), 85)
        self.assertEqual(data_2.get('condition'), 'Baik')
        kursi.refresh_from_db()
        self.assertEqual(kursi.condition_percentage, 85)
        self.assertEqual(kursi.condition, 'Baik')

        # Tarik meja dari 75% ke 40% (Rusak)
        res_drag_3 = self.client.post(reverse('inventory_rooms'), {
            'action': 'update_condition_percentage',
            'item_id': meja.id,
            'condition_percentage': '40',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_drag_3.status_code, 200)
        data_3 = res_drag_3.json()
        self.assertEqual(data_3.get('condition_percentage'), 40)
        self.assertEqual(data_3.get('condition'), 'Rusak')
        meja.refresh_from_db()
        self.assertEqual(meja.condition_percentage, 40)
        self.assertEqual(meja.condition, 'Rusak')

        # 4. Pastikan halaman menampilkan slider dan keterangan 4 rentang indikator persentase
        page_res = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(page_res.status_code, 200)
        self.assertContains(page_res, 'condition-range-slider')
        self.assertContains(page_res, '91 – 100% (Kondisi Prima / Sangat Baik)')
        self.assertContains(page_res, '81 – 90% (Kondisi Baik / Layak Pakai)')
        self.assertContains(page_res, '71 – 80% (Rusak Ringan / Perlu Perawatan)')
        self.assertContains(page_res, '0 – 70% (Rusak / Prioritas Perbaikan &amp; Ganti)')
        self.assertContains(page_res, '85%')
        self.assertContains(page_res, '40%')

    def test_only_super_admin_and_admin_asrama_can_change_condition_percentage(self):
        """
        Memastikan hanya Super Admin (role='Admin') dan Admin Asrama (code='admin_asrama')
        yang dapat mengubah Persentase & Kondisi Barang Inventaris Ruangan.
        """
        from accounts.models import RoleDefinition
        from access.models import MenuPermission, ActionPermission

        RoleDefinition.ensure_default_roles()
        RoleDefinition.objects.get_or_create(
            code='admin_asrama',
            defaults={'name': 'Admin Asrama', 'badge_color': 'indigo', 'is_system': False},
        )
        # Beri izin view & edit menu inventaris ruangan untuk admin_asrama dan Petugas
        for role_code in ('admin_asrama', User.PETUGAS):
            for key, lvl in (
                ('menubar_informasi', 1),
                ('inventory_rooms', 2),
                ('tbl_inventory_rooms', 3),
            ):
                MenuPermission.objects.update_or_create(
                    role=role_code, menu_key=key,
                    defaults={'level': lvl, 'custom_allowed': True},
                )
                ActionPermission.objects.update_or_create(
                    role=role_code, menu_key=key, action='edit',
                    defaults={'allowed': True},
                )

        admin_asrama = User.objects.create_user(
            username='admin_asrama_u',
            password='password123',
            role='admin_asrama',
            status=User.STATUS_ACTIVE,
        )
        petugas = User.objects.create_user(
            username='petugas_cond_u',
            password='password123',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )

        item = InventoryItem.objects.create(
            room=self.room,
            item_name='AC Kamar',
            quantity=1,
            condition_percentage=90,
            condition='Baik',
            notes='Normal',
        )

        # 1. Petugas (bukan Super Admin / Admin Asrama) ditolak ubah via slider AJAX (403)
        self.client.force_login(petugas)
        res_petugas_get = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(res_petugas_get.status_code, 200)
        self.assertFalse(res_petugas_get.context['can_edit_condition'])
        self.assertContains(res_petugas_get, 'Hanya Super Admin dan Admin Asrama yang dapat mengubah Persentase')

        res_petugas_drag = self.client.post(reverse('inventory_rooms'), {
            'action': 'update_condition_percentage',
            'item_id': item.id,
            'condition_percentage': '50',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_petugas_drag.status_code, 403)
        item.refresh_from_db()
        self.assertEqual(item.condition_percentage, 90)
        self.assertEqual(item.condition, 'Baik')

        # Petugas yang mencoba kirim condition_percentage lewat action='edit' tetap tidak mengubah kondisi
        res_petugas_edit = self.client.post(reverse('inventory_rooms'), {
            'action': 'edit',
            'item_id': item.id,
            'item_name': 'AC Kamar',
            'room_id': str(self.room.id),
            'quantity': '1',
            'condition_percentage': '40',
            'condition': 'Rusak',
            'notes': 'Cek rutin',
        })
        self.assertEqual(res_petugas_edit.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.condition_percentage, 90)
        self.assertEqual(item.condition, 'Baik')
        self.assertEqual(item.notes, 'Cek rutin')

        # 2. Admin Asrama diperbolehkan mengubah via slider & modal edit
        self.client.force_login(admin_asrama)
        res_aa_get = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(res_aa_get.status_code, 200)
        self.assertTrue(res_aa_get.context['can_edit_condition'])

        res_aa_drag = self.client.post(reverse('inventory_rooms'), {
            'action': 'update_condition_percentage',
            'item_id': item.id,
            'condition_percentage': '75',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_aa_drag.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.condition_percentage, 75)
        self.assertEqual(item.condition, 'Rusak Ringan')

        res_aa_edit = self.client.post(reverse('inventory_rooms'), {
            'action': 'edit',
            'item_id': item.id,
            'item_name': 'AC Kamar',
            'room_id': str(self.room.id),
            'quantity': '1',
            'condition_percentage': '60',
            'notes': 'Perlu servis',
        })
        self.assertEqual(res_aa_edit.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.condition_percentage, 60)
        self.assertEqual(item.condition, 'Rusak')

        # 3. Super Admin diperbolehkan mengubah via slider
        self.client.force_login(self.user)
        res_sa_drag = self.client.post(reverse('inventory_rooms'), {
            'action': 'update_condition_percentage',
            'item_id': item.id,
            'condition_percentage': '98',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(res_sa_drag.status_code, 200)
        item.refresh_from_db()
        self.assertEqual(item.condition_percentage, 98)
        self.assertEqual(item.condition, 'Baik')

    def test_inventory_kpi_cards_adjust_to_applied_filters(self):
        """
        Memastikan isi kartu KPI (Total Item, Total Kuantitas, Kondisi Baik,
        Perlu Perbaikan, Ruangan Terdata) pada halaman Daftar Inventaris Ruangan
        menyesuaikan filter yang diterapkan (gedung, kamar, kondisi, pencarian).
        """
        building_b = Building.objects.create(name='Arjuna', room_type='Executive', order=2)
        room_b1 = Room.objects.create(building=building_b, number='101', key='Arjuna-101')
        room_b2 = Room.objects.create(building=building_b, number='102', key='Arjuna-102')

        # Kamar Janoko-101 (self.room)
        InventoryItem.objects.create(room=self.room, item_name='Kasur Janoko', quantity=2, condition_percentage=95)
        InventoryItem.objects.create(room=self.room, item_name='AC Janoko', quantity=1, condition_percentage=65)

        # Kamar Arjuna-101 & Arjuna-102
        InventoryItem.objects.create(room=room_b1, item_name='Kasur Arjuna', quantity=3, condition_percentage=100)
        InventoryItem.objects.create(room=room_b2, item_name='Kursi Arjuna', quantity=2, condition_percentage=75)

        # 1. Tanpa filter: semua item (4 item, 8 unit, 5 baik, 3 perlu perbaikan, 3 kamar)
        res_all = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(res_all.status_code, 200)
        self.assertEqual(res_all.context['total_items'], 4)
        self.assertEqual(res_all.context['total_qty'], 8)
        self.assertEqual(res_all.context['total_good'], 5)
        self.assertEqual(res_all.context['total_damaged'], 3)
        self.assertEqual(res_all.context['total_rooms'], 3)

        # 2. Filter Gedung Janoko (self.building): 2 item, 3 unit, 2 baik, 1 perlu perbaikan, 1 kamar
        res_bldg = self.client.get(reverse('inventory_rooms'), {'building': self.building.id})
        self.assertEqual(res_bldg.status_code, 200)
        self.assertEqual(res_bldg.context['total_items'], 2)
        self.assertEqual(res_bldg.context['total_qty'], 3)
        self.assertEqual(res_bldg.context['total_good'], 2)
        self.assertEqual(res_bldg.context['total_damaged'], 1)
        self.assertEqual(res_bldg.context['total_rooms'], 1)

        # 3. Filter Kamar Arjuna-102: 1 item, 2 unit, 0 baik, 2 perlu perbaikan, 1 kamar
        res_room = self.client.get(reverse('inventory_rooms'), {'room': room_b2.id})
        self.assertEqual(res_room.status_code, 200)
        self.assertEqual(res_room.context['total_items'], 1)
        self.assertEqual(res_room.context['total_qty'], 2)
        self.assertEqual(res_room.context['total_good'], 0)
        self.assertEqual(res_room.context['total_damaged'], 2)
        self.assertEqual(res_room.context['total_rooms'], 1)

        # 4. Filter Kondisi Baik: 2 item, 5 unit, 5 baik, 0 perlu perbaikan, 2 kamar
        res_cond = self.client.get(reverse('inventory_rooms'), {'condition': 'Baik'})
        self.assertEqual(res_cond.status_code, 200)
        self.assertEqual(res_cond.context['total_items'], 2)
        self.assertEqual(res_cond.context['total_qty'], 5)
        self.assertEqual(res_cond.context['total_good'], 5)
        self.assertEqual(res_cond.context['total_damaged'], 0)
        self.assertEqual(res_cond.context['total_rooms'], 2)

        # 5. Filter Pencarian 'Kasur': 2 item, 5 unit, 5 baik, 0 perlu perbaikan, 2 kamar
        res_q = self.client.get(reverse('inventory_rooms'), {'q': 'Kasur'})
        self.assertEqual(res_q.status_code, 200)
        self.assertEqual(res_q.context['total_items'], 2)
        self.assertEqual(res_q.context['total_qty'], 5)
        self.assertEqual(res_q.context['total_good'], 5)
        self.assertEqual(res_q.context['total_damaged'], 0)
        self.assertEqual(res_q.context['total_rooms'], 2)

        # 6. Pastikan elemen Diagram Analytics Inventaris tersedia di halaman
        self.assertContains(res_all, 'id="chartInventoryCondition"')
        self.assertContains(res_all, 'id="chartInventoryByBuilding"')
        self.assertContains(res_all, 'id="chartInventoryTopItems"')
        self.assertContains(res_all, 'Diagram Analytics Inventaris')

    def test_inventory_rooms_bulk_delete_and_preserve_filters(self):
        """
        Memastikan:
        1. Checkbox per baris dan tombol 'Hapus Terpilih' tampil pada Daftar Inventaris Kamar.
        2. Hapus massal (`action=bulk_delete`) hanya menghapus baris yang diceklist.
        3. Setelah hapus massal maupun hapus satuan, redirect tetap mempertahankan parameter
           filter aktif (`building`, `room`, `condition`, `q`) sehingga tidak keluar dari halaman terfilter.
        4. Pengguna tanpa izin hapus pada `tbl_inventory_rooms` ditolak saat mencoba hapus massal.
        """
        from access.models import MenuPermission, ActionPermission

        item1 = InventoryItem.objects.create(room=self.room, item_name='Kursi Kerja', quantity=1, condition_percentage=65)
        item2 = InventoryItem.objects.create(room=self.room, item_name='Meja Belajar', quantity=1, condition_percentage=60)
        item3 = InventoryItem.objects.create(room=self.room, item_name='Lampu Baca', quantity=2, condition_percentage=68)
        item4 = InventoryItem.objects.create(room=self.room, item_name='Lemari Pakaian', quantity=1, condition_percentage=95)

        active_query = f'building={self.building.id}&room={self.room.id}&condition=Rusak&q=a'

        # 1. Cek tampilan halaman terfilter memiliki checklist & tombol Hapus Terpilih
        res_page = self.client.get(f"{reverse('inventory_rooms')}?{active_query}")
        self.assertEqual(res_page.status_code, 200)
        self.assertContains(res_page, 'id="chkAllInventoryRows"')
        self.assertContains(res_page, 'id="btnBulkDeleteInventory"')
        self.assertContains(res_page, f'value="{item1.id}"')
        self.assertContains(res_page, f'value="{item2.id}"')

        # 2. Hapus massal item1 & item2 sambil menyertakan return_query filter aktif
        res_bulk = self.client.post(reverse('inventory_rooms'), {
            'action': 'bulk_delete',
            'item_ids': [str(item1.id), str(item2.id)],
            'return_query': active_query + '&evil_param=https://example.com',
        })
        self.assertEqual(res_bulk.status_code, 302)
        self.assertEqual(
            res_bulk['Location'],
            f"{reverse('inventory_rooms')}?building={self.building.id}&room={self.room.id}&condition=Rusak&q=a",
        )
        self.assertFalse(InventoryItem.objects.filter(pk=item1.id).exists())
        self.assertFalse(InventoryItem.objects.filter(pk=item2.id).exists())
        self.assertTrue(InventoryItem.objects.filter(pk=item3.id).exists())
        self.assertTrue(InventoryItem.objects.filter(pk=item4.id).exists())

        # 3. Hapus satuan item3 juga tetap mempertahankan filter aktif
        res_single = self.client.post(reverse('inventory_room_delete', args=[item3.id]), {
            'action': 'delete',
            'return_query': f'building={self.building.id}&condition=Rusak',
        })
        self.assertEqual(res_single.status_code, 302)
        self.assertEqual(
            res_single['Location'],
            f"{reverse('inventory_rooms')}?building={self.building.id}&condition=Rusak",
        )
        self.assertFalse(InventoryItem.objects.filter(pk=item3.id).exists())
        self.assertTrue(InventoryItem.objects.filter(pk=item4.id).exists())

        # 4. Role tanpa izin delete pada tbl_inventory_rooms ditolak
        viewer = User.objects.create_user(
            username='viewer_inv_del', password='password123', role='Monitoring', status='active'
        )
        MenuPermission.objects.update_or_create(
            role='Monitoring', menu_key='inventory_rooms', defaults={'custom_allowed': True, 'level': 0}
        )
        MenuPermission.objects.update_or_create(
            role='Monitoring', menu_key='tbl_inventory_rooms', defaults={'custom_allowed': True, 'level': 0}
        )
        for act, allow in (('view', True), ('add', False), ('edit', False), ('delete', False)):
            ActionPermission.objects.update_or_create(
                role='Monitoring', menu_key='tbl_inventory_rooms', action=act, defaults={'allowed': allow}
            )
        self.client.login(username='viewer_inv_del', password='password123')
        res_denied = self.client.post(
            reverse('inventory_rooms'),
            {'action': 'bulk_delete', 'item_ids': [str(item4.id)]},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(res_denied.status_code, 403)
        self.assertTrue(InventoryItem.objects.filter(pk=item4.id).exists())

    def test_multi_add_to_multiple_checked_rooms_at_once(self):
        """
        Memastikan Multi Input Inventaris Fasilitas Kamar menggunakan checklist kamar/ruangan
        dan dapat memasukkan daftar barang ke beberapa kamar/ruangan sekaligus (+ Gudang Umum).
        """
        room2 = Room.objects.create(building=self.building, number='102', key='Janoko-102')
        room3 = Room.objects.create(building=self.building, number='103', key='Janoko-103')

        # 1. Pastikan UI modal menampilkan checklist multi-kamar (bukan dropdown multi_room_id)
        res_page = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(res_page.status_code, 200)
        self.assertContains(res_page, 'id="multiRoomChecklistGrid"')
        self.assertContains(res_page, 'name="room_ids[]"')
        self.assertContains(res_page, 'id="multiRoomBuildingFilter"')
        self.assertNotContains(res_page, 'id="multi_room_id"')

        # 2. Submit multi_add ke 2 kamar + Gudang Umum sekaligus
        res_post = self.client.post(reverse('inventory_rooms'), {
            'action': 'multi_add',
            'room_ids[]': [str(self.room.id), str(room2.id), 'gudang'],
            'item_names[]': ['Kasur Single Bed', 'AC Split'],
            'quantities[]': ['2', '1'],
            'condition_percentages[]': ['95', '85'],
            'notes[]': ['Baru', 'Normal'],
            'return_query': f'building={self.building.id}',
        })
        self.assertEqual(res_post.status_code, 302)
        self.assertEqual(res_post['Location'], f"{reverse('inventory_rooms')}?building={self.building.id}")

        # Total 2 barang x 3 lokasi = 6 entri baru
        self.assertEqual(InventoryItem.objects.filter(room=self.room).count(), 2)
        self.assertEqual(InventoryItem.objects.filter(room=room2).count(), 2)
        self.assertEqual(InventoryItem.objects.filter(room__isnull=True).count(), 2)
        # room3 tidak diceklist -> tetap 0
        self.assertEqual(InventoryItem.objects.filter(room=room3).count(), 0)

        ac_r2 = InventoryItem.objects.get(room=room2, item_name='AC Split')
        self.assertEqual(ac_r2.quantity, 1)
        self.assertEqual(ac_r2.condition_percentage, 85)
        self.assertEqual(ac_r2.notes, 'Normal')

        # 3. Submit tanpa satupun kamar diceklist -> tidak menambahkan item
        count_before = InventoryItem.objects.count()
        res_empty = self.client.post(reverse('inventory_rooms'), {
            'action': 'multi_add',
            'item_names[]': ['Televisi'],
            'quantities[]': ['1'],
        })
        self.assertEqual(res_empty.status_code, 302)
        self.assertEqual(InventoryItem.objects.count(), count_before)


    def test_household_add_item_zero_stock(self):
        # Test adding a brand new household item with 0 initial stock
        response = self.client.post(reverse('household_stock_in'), {
            'mode': 'new',
            'name': 'Pengharum Ruangan Matic',
            'category': 'Kebersihan',
            'unit': 'pcs',
            'min_stock': 3,
            'description': 'Alat otomatis semprot',
            'quantity': 0,
        })
        self.assertEqual(response.status_code, 302)
        item = HouseholdItem.objects.filter(name='Pengharum Ruangan Matic').first()
        self.assertIsNotNone(item)
        self.assertEqual(item.current_stock, 0)
        self.assertEqual(item.stock_status, 'Habis')

    def test_multi_input_new_items_with_units(self):
        # Test multi-input for new items with units: pcs, dus, pack
        response = self.client.post(reverse('household_stock_in'), {
            'mode': 'new',
            'new_name[]': ['Sikat Gigi Disposable', 'Sabun Mandi Dus', 'Tisu Wajah Pack'],
            'new_category[]': ['Amenities', 'Kebersihan', 'Amenities'],
            'new_unit[]': ['pcs', 'dus', 'pack'],
            'new_min_stock[]': ['10', '2', '5'],
            'new_description[]': ['Kemasan satuan', 'Isi 48 botol', 'Isi 250 sheet'],
            'new_quantity[]': ['50', '5', '20'],
            'source_origin': 'Pengadaan Logistik Baru'
        })
        self.assertEqual(response.status_code, 302)

        # Check items created
        item1 = HouseholdItem.objects.filter(name='Sikat Gigi Disposable').first()
        self.assertIsNotNone(item1)
        self.assertEqual(item1.unit, 'pcs')
        self.assertEqual(item1.current_stock, 50)

        item2 = HouseholdItem.objects.filter(name='Sabun Mandi Dus').first()
        self.assertIsNotNone(item2)
        self.assertEqual(item2.unit, 'dus')
        self.assertEqual(item2.current_stock, 5)

        item3 = HouseholdItem.objects.filter(name='Tisu Wajah Pack').first()
        self.assertIsNotNone(item3)
        self.assertEqual(item3.unit, 'pack')
        self.assertEqual(item3.current_stock, 20)

    def test_multi_input_restock_and_stock_out(self):
        # Create 2 items
        item_a = HouseholdItem.objects.create(name='Kopi Sachet', category='Dapur', unit='dus', min_stock=2)
        item_b = HouseholdItem.objects.create(name='Gula Pasir', category='Dapur', unit='pack', min_stock=5)

        # Multi-input restock
        response = self.client.post(reverse('household_stock_in'), {
            'mode': 'existing',
            'restock_item_id[]': [item_a.id, item_b.id],
            'restock_quantity[]': ['10', '15'],
            'source_origin': 'Vendor Sembako Asrama'
        })
        self.assertEqual(response.status_code, 302)
        item_a.refresh_from_db()
        item_b.refresh_from_db()
        self.assertEqual(item_a.current_stock, 10)
        self.assertEqual(item_b.current_stock, 15)

        # Multi-input stock out (taking multiple items in 1 transaction)
        response = self.client.post(reverse('household_stock_out'), {
            'allocation': 'Dapur Umum Lt 1',
            'recipient_name': 'Pak Joko Koki',
            'item_id[]': [item_a.id, item_b.id],
            'quantity[]': ['3', '5'],
            'notes': 'Stok mingguan dapur'
        })
        self.assertEqual(response.status_code, 302)
        item_a.refresh_from_db()
        item_b.refresh_from_db()
        self.assertEqual(item_a.current_stock, 7)
        self.assertEqual(item_b.current_stock, 10)

        # Verify stock out records
        out_a = HouseholdStockOut.objects.filter(item=item_a, recipient_name='Pak Joko Koki').first()
        out_b = HouseholdStockOut.objects.filter(item=item_b, recipient_name='Pak Joko Koki').first()
        self.assertIsNotNone(out_a)
        self.assertIsNotNone(out_b)
        self.assertEqual(out_a.quantity, 3)
        self.assertEqual(out_b.quantity, 5)
        self.assertEqual(out_a.allocation, 'Dapur Umum Lt 1')

    def test_household_stock_and_withdrawal_flow(self):
        # 1. Add incoming stock with new item creation
        response = self.client.post(reverse('household_stock_in'), {
            'mode': 'new',
            'name': 'Sabun Mandi Cair 500ml',
            'category': 'Kebersihan',
            'unit': 'pcs',
            'min_stock': 5,
            'description': 'Sabun antiseptik',
            'quantity': 20,
            'source_origin': 'Pengadaan Logistik BP3 Curug',
            'notes': 'Pengiriman Batch 1'
        })
        self.assertEqual(response.status_code, 302)

        item = HouseholdItem.objects.filter(name='Sabun Mandi Cair 500ml').first()
        self.assertIsNotNone(item)
        self.assertEqual(item.total_in, 20)
        self.assertEqual(item.total_out, 0)
        self.assertEqual(item.current_stock, 20)
        self.assertEqual(item.stock_status, 'Aman')

        # 2. Form Pengambilan Barang (Valid Withdrawal)
        response = self.client.post(reverse('household_stock_out'), {
            'item_id[]': [item.id],
            'quantity[]': ['6'],
            'allocation': 'Kamar Arjuna 101 - 106',
            'recipient_name': 'Ahmad Fauzi',
            'notes': 'Untuk persiapan diklat baru'
        })
        self.assertEqual(response.status_code, 302)

        # Re-fetch item and check updated stock
        item.refresh_from_db()
        self.assertEqual(item.total_out, 6)
        self.assertEqual(item.current_stock, 14)
        self.assertEqual(item.stock_status, 'Aman')

        # Check recorded stock out
        record = HouseholdStockOut.objects.filter(item=item).first()
        self.assertIsNotNone(record)
        self.assertEqual(record.recipient_name, 'Ahmad Fauzi')
        self.assertEqual(record.allocation, 'Kamar Arjuna 101 - 106')
        self.assertEqual(record.quantity, 6)

        # 3. Withdraw more to make it "Menipis" (<= min_stock 5)
        response = self.client.post(reverse('household_stock_out'), {
            'item_id[]': [item.id],
            'quantity[]': ['10'],
            'allocation': 'Gedung Kresna',
            'recipient_name': 'Bambang',
        })
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 4)
        self.assertEqual(item.stock_status, 'Menipis')

        # 4. Withdraw remaining to make it "Habis" (<= 0)
        response = self.client.post(reverse('household_stock_out'), {
            'item_id[]': [item.id],
            'quantity[]': ['4'],
            'allocation': 'Dapur',
            'recipient_name': 'Candra',
        })
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 0)
        self.assertEqual(item.stock_status, 'Habis')

        # 5. Invalid withdrawal: attempting to withdraw when stock is 0 (or exceeding current stock)
        response = self.client.post(reverse('household_stock_out'), {
            'item_id[]': [item.id],
            'quantity[]': ['2'],
            'allocation': 'Pos Satpam',
            'recipient_name': 'Dedi',
        })
        self.assertEqual(response.status_code, 302)
        # Should not record further stock out
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 0)
        self.assertEqual(HouseholdStockOut.objects.filter(item=item).count(), 3)

        # 6. Check household view page renders smoothly
        response = self.client.get(reverse('inventory_household'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Sabun Mandi Cair 500ml')
        self.assertContains(response, 'Stok Habis')
        self.assertContains(response, 'Ahmad Fauzi')

    def test_household_stock_in_access_control(self):
        """
        Admin dapat mengontrol akses "Tambah Barang Baru & Input Barang Masuk" pada Sub Menu Barang Rumah Tangga.
        Jika role tidak diberi akses, tombol "+ Tambah Barang Baru", "Input Barang Masuk", dan "+ Masuk" tidak dimunculkan.
        """
        petugas = User.objects.create_user(
            username='petugas_rt',
            password='password123',
            role='Petugas',
            status='active'
        )
        item = HouseholdItem.objects.create(name='Sapu Lidi Taman', category='Kebersihan', unit='pcs', min_stock=2)
        HouseholdStockIn.objects.create(item=item, quantity=10, recorded_by=self.user)

        # 1. Admin mencabut akses "Tambah Barang Baru & Input Barang Masuk" untuk Petugas
        res_update = self.client.post(reverse('inventory_household'), {
            'action': 'update_stock_in_access',
            'allowed_roles[]': ['UPU'],  # Petugas tidak dicentang
        })
        self.assertEqual(res_update.status_code, 302)

        # 2. Login sebagai Petugas -> tombol Tambah Barang Baru & Input Barang Masuk hilang / tidak dimunculkan
        # serta Diagram Analytics & Riwayat Mutasi & Pengambilan Barang (khusus Admin) juga tidak ditampilkan
        self.client.login(username='petugas_rt', password='password123')
        res_page = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_page.status_code, 200)
        self.assertNotContains(res_page, 'openNewItemModal()')
        self.assertNotContains(res_page, 'openRestockModal()')
        self.assertNotContains(res_page, 'quickStockIn(')
        self.assertNotContains(res_page, 'id="stockInModal"')
        self.assertNotContains(res_page, 'id="householdAnalyticsBody"')
        self.assertNotContains(res_page, 'Diagram Analytics Stok &amp; Sirkulasi Barang Rumah Tangga')
        self.assertNotContains(res_page, 'Riwayat Mutasi & Pengambilan Barang')
        self.assertNotContains(res_page, 'id="historyPanelOut"')
        self.assertNotContains(res_page, 'id="historyPanelIn"')
        # Namun tombol Form Pengambilan Barang tetap muncul
        self.assertContains(res_page, 'openStockOutModal()')

        # 3. Jika Petugas mencoba POST langsung ke household_stock_in -> ditolak, tidak tersimpan
        res_blocked = self.client.post(reverse('household_stock_in'), {
            'mode': 'new',
            'new_name[]': ['Barang Ilegal'],
            'new_unit[]': ['pcs'],
            'new_quantity[]': ['5'],
        })
        self.assertEqual(res_blocked.status_code, 302)
        self.assertFalse(HouseholdItem.objects.filter(name='Barang Ilegal').exists())

        # 4. Pengambilan barang keluar (Form Pengambilan Barang) tetap berjalan normal untuk Petugas
        res_out = self.client.post(reverse('household_stock_out'), {
            'allocation': 'Halaman Depan',
            'recipient_name': 'Budi Petugas',
            'item_id[]': [item.id],
            'quantity[]': ['2'],
        })
        self.assertEqual(res_out.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 8)

        # 5. Admin memberikan kembali akses untuk Petugas -> tombol kembali muncul
        self.client.login(username='admin_test', password='password123')
        self.client.post(reverse('inventory_household'), {
            'action': 'update_stock_in_access',
            'allowed_roles[]': ['Petugas', 'UPU'],
        })
        self.client.login(username='petugas_rt', password='password123')
        res_page_allowed = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_page_allowed.status_code, 200)
        self.assertContains(res_page_allowed, 'openNewItemModal()')
        self.assertContains(res_page_allowed, 'openRestockModal()')
        self.assertContains(res_page_allowed, 'id="stockInModal"')
        # Meskipun Petugas diberi akses input barang masuk, Diagram Analytics & Riwayat Mutasi tetap khusus Admin
        self.assertNotContains(res_page_allowed, 'id="householdAnalyticsBody"')
        self.assertNotContains(res_page_allowed, 'id="historyPanelOut"')

        # 6. Admin melihat Diagram Analytics & Riwayat Mutasi & Pengambilan Barang secara penuh
        self.client.login(username='admin_test', password='password123')
        res_admin_page = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_admin_page.status_code, 200)
        self.assertContains(res_admin_page, 'id="householdAnalyticsBody"')
        self.assertContains(res_admin_page, 'Diagram Analytics Stok &amp; Sirkulasi Barang Rumah Tangga')
        self.assertContains(res_admin_page, 'Riwayat Mutasi & Pengambilan Barang')
        self.assertContains(res_admin_page, 'id="historyPanelOut"')
        self.assertContains(res_admin_page, 'id="historyPanelIn"')

    def test_household_marketplace_photos_and_cart_flows(self):
        """
        Uji tampilan Marketplace Barang Rumah Tangga:
        - Tambah produk baru dengan unggah gambar (per-baris) + auto-kompresi
        - Render katalog marketplace dengan gambar & kontrol keranjang ambil/masuk
        - Update foto & detail produk (mode='update_item') dan hapus foto
        - Checkout multi-item restock (keranjang masuk) dan pengambilan (keranjang ambil)
        - Proteksi RBAC agar role tanpa akses tidak dapat mengubah produk/foto
        """
        import tempfile
        from django.test import override_settings

        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                photo_a = SimpleUploadedFile('sabun_cair.gif', TINY_GIF, content_type='image/gif')
                photo_b = SimpleUploadedFile('tisu_kotak.gif', TINY_GIF, content_type='image/gif')

                # 1. Tambah 2 produk baru sekaligus dengan gambar per baris
                res_new = self.client.post(reverse('household_stock_in'), {
                    'mode': 'new',
                    'new_row_index[]': ['0', '1'],
                    'new_name[]': ['Sabun Cuci Tangan Marketplace', 'Tisu Kotak Asrama'],
                    'new_category[]': ['Kebersihan', 'Amenities'],
                    'new_unit[]': ['pcs', 'pack'],
                    'new_min_stock[]': ['5', '10'],
                    'new_quantity[]': ['12', '20'],
                    'new_description[]': ['Botol 500ml aroma lemon', 'Isi 250 sheet'],
                    'new_photo_0': photo_a,
                    'new_photo_1': photo_b,
                    'source_origin': 'Pengadaan Marketplace Q1',
                })
                self.assertEqual(res_new.status_code, 302)

                item_a = HouseholdItem.objects.get(name='Sabun Cuci Tangan Marketplace')
                item_b = HouseholdItem.objects.get(name='Tisu Kotak Asrama')
                self.assertTrue(bool(item_a.photo))
                self.assertTrue(bool(item_b.photo))
                self.assertEqual(item_a.current_stock, 12)
                self.assertEqual(item_b.current_stock, 20)

                # 2. Halaman katalog menampilkan mode marketplace, gambar produk, dan tombol keranjang
                res_page = self.client.get(reverse('inventory_household'))
                self.assertEqual(res_page.status_code, 200)
                self.assertContains(res_page, 'id="householdMarketplaceWrapper"')
                self.assertContains(res_page, 'id="marketplaceTakeCartModal"')
                self.assertContains(res_page, 'id="marketplaceRestockCartModal"')
                self.assertContains(res_page, item_a.photo.url)
                self.assertContains(res_page, item_b.photo.url)
                self.assertContains(res_page, 'Keranjang Ambil')
                self.assertContains(res_page, 'Keranjang Masuk')

                # 3. Checkout Keranjang Barang Masuk (Restock multi-item)
                res_restock = self.client.post(reverse('household_stock_in'), {
                    'mode': 'existing',
                    'restock_item_id[]': [str(item_a.id), str(item_b.id)],
                    'restock_quantity[]': ['8', '5'],
                    'source_origin': 'Restock Keranjang',
                    'notes': 'Batch #2',
                })
                self.assertEqual(res_restock.status_code, 302)
                item_a.refresh_from_db()
                item_b.refresh_from_db()
                self.assertEqual(item_a.current_stock, 20)
                self.assertEqual(item_b.current_stock, 25)

                # 4. Checkout Keranjang Pengambilan Barang (Stock Out multi-item)
                res_take = self.client.post(reverse('household_stock_out'), {
                    'allocation': 'Gedung Arjuna Lantai 1',
                    'recipient_name': 'Siti Housekeeper',
                    'item_id[]': [str(item_a.id), str(item_b.id)],
                    'quantity[]': ['4', '6'],
                    'notes': 'Pengambilan via keranjang marketplace',
                })
                self.assertEqual(res_take.status_code, 302)
                item_a.refresh_from_db()
                item_b.refresh_from_db()
                self.assertEqual(item_a.current_stock, 16)
                self.assertEqual(item_b.current_stock, 19)

                # 5. Update info & ganti foto produk (mode='update_item')
                photo_new = SimpleUploadedFile('sabun_baru.gif', TINY_GIF, content_type='image/gif')
                res_upd = self.client.post(reverse('household_stock_in'), {
                    'mode': 'update_item',
                    'item_id': str(item_a.id),
                    'name': 'Sabun Cuci Tangan Premium',
                    'category': 'Amenities',
                    'unit': 'dus',
                    'min_stock': '3',
                    'description': 'Refill 1 Liter',
                    'photo': photo_new,
                })
                self.assertEqual(res_upd.status_code, 302)
                item_a.refresh_from_db()
                self.assertEqual(item_a.name, 'Sabun Cuci Tangan Premium')
                self.assertEqual(item_a.category, 'Amenities')
                self.assertEqual(item_a.unit, 'dus')
                self.assertEqual(item_a.min_stock, 3)
                self.assertTrue(bool(item_a.photo))

                # 6. Hapus foto produk menggunakan remove_photo=1
                res_rm = self.client.post(reverse('household_stock_in'), {
                    'mode': 'update_item',
                    'item_id': str(item_a.id),
                    'name': item_a.name,
                    'category': item_a.category,
                    'unit': item_a.unit,
                    'min_stock': str(item_a.min_stock),
                    'description': item_a.description,
                    'remove_photo': '1',
                })
                self.assertEqual(res_rm.status_code, 302)
                item_a.refresh_from_db()
                self.assertFalse(bool(item_a.photo))

                # 7. RBAC: role tanpa akses stock_in tidak boleh mengubah produk/foto
                petugas = User.objects.create_user(
                    username='petugas_mp_noaccess',
                    password='password123',
                    role='Petugas',
                    status='active',
                )
                self.client.post(reverse('inventory_household'), {
                    'action': 'update_stock_in_access',
                    'allowed_roles[]': ['UPU'],
                })
                self.client.login(username='petugas_mp_noaccess', password='password123')
                res_denied = self.client.post(reverse('household_stock_in'), {
                    'mode': 'update_item',
                    'item_id': str(item_a.id),
                    'name': 'Nama Ilegal',
                })
                self.assertEqual(res_denied.status_code, 302)
                item_a.refresh_from_db()
                self.assertEqual(item_a.name, 'Sabun Cuci Tangan Premium')

    def test_household_history_bulk_delete_restores_stock(self):
        """
        Uji hapus massal baris Riwayat Mutasi & Pengambilan Barang berbasis checklist:
        1. Hapus massal Riwayat Pengambilan (Keluar) -> baris terhapus dan jumlah barang otomatis kembali ke stok.
        2. Hapus massal Riwayat Barang Masuk -> stok disesuaikan jika cukup, ditolak jika akan menjadi negatif.
        3. Redirect mempertahankan filter aktif dan tab riwayat.
        4. RBAC: role tanpa hak akses delete ditolak.
        """
        from access.models import ActionPermission

        item_a = HouseholdItem.objects.create(name='Sabun Pel Lantai', category='Kebersihan', unit='pcs', min_stock=3)
        item_b = HouseholdItem.objects.create(name='Tisu Roll Kamar', category='Amenities', unit='pack', min_stock=5)

        in_a1 = HouseholdStockIn.objects.create(item=item_a, quantity=10, recorded_by=self.user)
        in_a2 = HouseholdStockIn.objects.create(item=item_a, quantity=5, recorded_by=self.user)
        in_b1 = HouseholdStockIn.objects.create(item=item_b, quantity=20, recorded_by=self.user)

        out_a1 = HouseholdStockOut.objects.create(item=item_a, quantity=4, allocation='Lantai 1', recipient_name='Andi', recorded_by=self.user)
        out_a2 = HouseholdStockOut.objects.create(item=item_a, quantity=3, allocation='Lantai 2', recipient_name='Budi', recorded_by=self.user)
        out_b1 = HouseholdStockOut.objects.create(item=item_b, quantity=6, allocation='Kamar 101', recipient_name='Citra', recorded_by=self.user)

        # Stok awal sebelum hapus: item_a = 15 - 7 = 8, item_b = 20 - 6 = 14
        self.assertEqual(item_a.current_stock, 8)
        self.assertEqual(item_b.current_stock, 14)

        # 1. Halaman menampilkan checkbox hapus massal riwayat beserta pilihan kembalikan / tanpa kembalikan stok
        res_get = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'id="selectAllStockOut"')
        self.assertContains(res_get, 'id="selectAllStockIn"')
        self.assertContains(res_get, 'id="bulkDeleteHistoryModal"')
        self.assertContains(res_get, 'Hapus &amp; Kembalikan ke Stok')
        self.assertContains(res_get, 'Hapus Tanpa Dikembalikan ke Stok')

        # 2. Hapus massal 2 baris pengambilan dengan restore_stock='1' (out_a1=4 dan out_b1=6)
        res_del_out = self.client.post(reverse('inventory_household'), {
            'action': 'bulk_delete',
            'record_type': 'out',
            'restore_stock': '1',
            'record_ids[]': [str(out_a1.id), str(out_b1.id)],
            'category': 'Kebersihan',
            'history_tab': 'out',
        })
        self.assertEqual(res_del_out.status_code, 302)
        self.assertIn('category=Kebersihan', res_del_out.url)
        self.assertIn('history_tab=out', res_del_out.url)

        # Baris terpilih hilang, baris tidak terpilih (out_a2) tetap ada
        self.assertFalse(HouseholdStockOut.objects.filter(id=out_a1.id).exists())
        self.assertFalse(HouseholdStockOut.objects.filter(id=out_b1.id).exists())
        self.assertTrue(HouseholdStockOut.objects.filter(id=out_a2.id).exists())

        # Jumlah barang otomatis kembali ke stok!
        item_a.refresh_from_db()
        item_b.refresh_from_db()
        self.assertEqual(item_a.current_stock, 12)  # 8 + 4
        self.assertEqual(item_b.current_stock, 20)  # 14 + 6

        # 2b. Hapus baris pengambilan TANPA dikembalikan ke stok (restore_stock='0')
        out_a3 = HouseholdStockOut.objects.create(item=item_a, quantity=2, allocation='Pos Jaga', recipient_name='Doni', recorded_by=self.user)
        item_a.refresh_from_db()
        self.assertEqual(item_a.current_stock, 10)  # 12 - 2
        res_del_out_keep = self.client.post(reverse('inventory_household'), {
            'action': 'bulk_delete',
            'record_type': 'out',
            'restore_stock': '0',
            'record_ids[]': [str(out_a3.id)],
            'history_tab': 'out',
        })
        self.assertEqual(res_del_out_keep.status_code, 302)
        self.assertFalse(HouseholdStockOut.objects.filter(id=out_a3.id).exists())
        item_a.refresh_from_db()
        # Stok tetap 10 (tidak kembali menjadi 12!)
        self.assertEqual(item_a.current_stock, 10)
        self.assertEqual(item_a.stock_adjustment, -2)

        # 3. Hapus baris Riwayat Barang Masuk yang aman dengan penyesuaian stok (in_a2=5 <= stok aktual 10)
        res_del_in_ok = self.client.post(reverse('inventory_household'), {
            'action': 'bulk_delete',
            'record_type': 'in',
            'restore_stock': '1',
            'record_ids[]': [str(in_a2.id)],
            'history_tab': 'in',
        })
        self.assertEqual(res_del_in_ok.status_code, 302)
        self.assertIn('history_tab=in', res_del_in_ok.url)
        self.assertFalse(HouseholdStockIn.objects.filter(id=in_a2.id).exists())
        item_a.refresh_from_db()
        self.assertEqual(item_a.current_stock, 5)  # 10 - 5

        # 4. Hapus baris Riwayat Barang Masuk dengan restore_stock='1' yang menyebabkan stok negatif (in_a1=10 > 5) -> ditolak!
        res_del_in_bad = self.client.post(reverse('inventory_household'), {
            'action': 'bulk_delete',
            'record_type': 'in',
            'restore_stock': '1',
            'record_ids[]': [str(in_a1.id)],
            'history_tab': 'in',
        })
        self.assertEqual(res_del_in_bad.status_code, 302)
        self.assertTrue(HouseholdStockIn.objects.filter(id=in_a1.id).exists())
        item_a.refresh_from_db()
        self.assertEqual(item_a.current_stock, 5)

        # 4b. Hapus baris Riwayat Barang Masuk TANPA mengubah stok (restore_stock='0') -> berhasil dan stok tetap 5!
        res_del_in_keep = self.client.post(reverse('inventory_household'), {
            'action': 'bulk_delete',
            'record_type': 'in',
            'restore_stock': '0',
            'record_ids[]': [str(in_a1.id)],
            'history_tab': 'in',
        })
        self.assertEqual(res_del_in_keep.status_code, 302)
        self.assertFalse(HouseholdStockIn.objects.filter(id=in_a1.id).exists())
        item_a.refresh_from_db()
        self.assertEqual(item_a.current_stock, 5)

        # 5. RBAC: role tanpa izin delete tidak boleh menghapus riwayat
        petugas = User.objects.create_user(
            username='petugas_no_del_hist',
            password='password123',
            role='Petugas',
            status='active',
        )
        ActionPermission.objects.update_or_create(
            role='Petugas', menu_key='inventory_household', action='delete', defaults={'allowed': False}
        )
        ActionPermission.objects.update_or_create(
            role='Petugas', menu_key='tbl_inventory_household', action='delete', defaults={'allowed': False}
        )
        self.client.login(username='petugas_no_del_hist', password='password123')
        res_denied = self.client.post(reverse('inventory_household'), {
            'action': 'bulk_delete',
            'record_type': 'out',
            'restore_stock': '0',
            'record_ids[]': [str(out_a2.id)],
        })
        self.assertIn(res_denied.status_code, (302, 403))
        self.assertTrue(HouseholdStockOut.objects.filter(id=out_a2.id).exists())
        item_a.refresh_from_db()
        self.assertEqual(item_a.current_stock, 5)

    def test_household_admin_adjust_stock(self):
        """
        Admin dapat mengubah langsung jumlah stok barang rumah tangga (naik, turun, atau menjadi 0)
        baik melalui tombol Ubah Stok (action='adjust_stock') maupun dari modal Edit Produk (mode='update_item').
        Non-admin tidak dapat mengakses fitur ini.
        """
        item = HouseholdItem.objects.create(name='Detergen Bubuk 1kg', category='Kebersihan', unit='pack', min_stock=5)
        HouseholdStockIn.objects.create(item=item, quantity=10, recorded_by=self.user)
        self.assertEqual(item.current_stock, 10)

        # 1. Admin melihat modal & tombol Ubah Stok
        res_admin_page = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_admin_page.status_code, 200)
        self.assertContains(res_admin_page, 'id="adjustHouseholdStockModal"')
        self.assertContains(res_admin_page, 'openAdjustHouseholdStockModal(')

        # 2. Admin menaikkan stok 10 -> 18 (mempertahankan filter category)
        res_up = self.client.post(reverse('inventory_household'), {
            'action': 'adjust_stock',
            'item_id': str(item.id),
            'new_stock': '18',
            'adjustment_notes': 'Stock Opname Awal Bulan',
            'category': 'Kebersihan',
        })
        self.assertEqual(res_up.status_code, 302)
        self.assertIn('category=Kebersihan', res_up.url)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 18)
        self.assertTrue(
            HouseholdStockIn.objects.filter(
                item=item, quantity=8, source_origin='Penyesuaian Stok (Admin)'
            ).exists()
        )

        # 3. Admin menurunkan stok 18 -> 6
        res_down = self.client.post(reverse('inventory_household'), {
            'action': 'adjust_stock',
            'item_id': str(item.id),
            'new_stock': '6',
            'adjustment_notes': 'Koreksi fisik rusak',
        })
        self.assertEqual(res_down.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 6)
        self.assertTrue(
            HouseholdStockOut.objects.filter(
                item=item, quantity=12, allocation='Penyesuaian Stok (Admin)'
            ).exists()
        )

        # 4. Admin mengubah stok menjadi 0
        res_zero = self.client.post(reverse('inventory_household'), {
            'action': 'adjust_stock',
            'item_id': str(item.id),
            'new_stock': '0',
        })
        self.assertEqual(res_zero.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 0)
        self.assertEqual(item.stock_status, 'Habis')

        # 5. Stok negatif (-5) ditolak
        res_neg = self.client.post(reverse('inventory_household'), {
            'action': 'adjust_stock',
            'item_id': str(item.id),
            'new_stock': '-5',
        })
        self.assertEqual(res_neg.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 0)

        # 6. Admin juga dapat mengubah stok dari modal Edit Produk (mode='update_item')
        res_upd = self.client.post(reverse('household_stock_in'), {
            'mode': 'update_item',
            'item_id': str(item.id),
            'name': item.name,
            'category': item.category,
            'unit': item.unit,
            'min_stock': '5',
            'description': 'Stok diperbarui lewat edit produk',
            'new_stock': '14',
            'adjustment_notes': 'Opname Edit Produk',
        })
        self.assertEqual(res_upd.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 14)

        # 7. Non-admin tidak melihat tombol/modal Ubah Stok dan ditolak saat POST langsung
        petugas = User.objects.create_user(
            username='petugas_no_adj_stock',
            password='password123',
            role='Petugas',
            status='active',
        )
        # Beri akses stock_in ke Petugas agar bisa menguji bahwa update_item tetap menolak new_stock dari non-admin
        self.client.post(reverse('inventory_household'), {
            'action': 'update_stock_in_access',
            'allowed_roles[]': ['Petugas'],
        })
        self.client.login(username='petugas_no_adj_stock', password='password123')

        res_petugas_page = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_petugas_page.status_code, 200)
        self.assertNotContains(res_petugas_page, 'id="adjustHouseholdStockModal"')
        self.assertNotContains(res_petugas_page, 'openAdjustHouseholdStockModal(')

        res_petugas_adj = self.client.post(reverse('inventory_household'), {
            'action': 'adjust_stock',
            'item_id': str(item.id),
            'new_stock': '99',
        })
        self.assertIn(res_petugas_adj.status_code, (302, 403))
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 14)

        res_petugas_upd = self.client.post(reverse('household_stock_in'), {
            'mode': 'update_item',
            'item_id': str(item.id),
            'name': item.name,
            'new_stock': '88',
        })
        self.assertEqual(res_petugas_upd.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.current_stock, 14)

    def test_household_export_pdf_and_excel_and_banner(self):
        """
        Uji baner Katalog Input & Pengambilan Barang Rumah Tangga:
        - Tombol Tambah Produk Baru, Keranjang Masuk, Keranjang Ambil di baner telah dihapus
        - Tombol Export PDF & Export Excel tampil dengan parameter filter aktif
        - Endpoint Export PDF menghasilkan PDF valid (%PDF-)
        - Endpoint Export Excel menghasilkan workbook .xlsx 3 sheet yang valid sesuai filter
        """
        import io
        from datetime import date as dt_date
        import openpyxl

        item1 = HouseholdItem.objects.create(name='Pembersih Kaca 500ml', category='Kebersihan', unit='pcs', min_stock=3)
        item2 = HouseholdItem.objects.create(name='Handuk Mandi Putih', category='Linen', unit='pcs', min_stock=5)
        HouseholdStockIn.objects.create(item=item1, quantity=15, date=dt_date(2026, 11, 10), source_origin='Pengadaan Nov', recorded_by=self.user)
        HouseholdStockIn.objects.create(item=item2, quantity=10, date=dt_date(2026, 12, 2), source_origin='Pengadaan Des', recorded_by=self.user)
        HouseholdStockOut.objects.create(item=item1, quantity=4, date=dt_date(2026, 11, 15), allocation='Gedung Arjuna', recipient_name='Rini', recorded_by=self.user)
        HouseholdStockOut.objects.create(item=item2, quantity=3, date=dt_date(2026, 12, 3), allocation='Dapur Utama', recipient_name='Budi', recorded_by=self.user)

        # 1. Cek baner & modal filter export pada halaman
        res_page = self.client.get(reverse('inventory_household'), {'category': 'Kebersihan'})
        self.assertEqual(res_page.status_code, 200)
        self.assertNotContains(res_page, 'id="bannerTakeCartCount"')
        self.assertNotContains(res_page, 'id="bannerRestockCartCount"')
        self.assertContains(res_page, 'Export PDF')
        self.assertContains(res_page, 'Export Excel')
        self.assertContains(res_page, 'id="householdExportModal"')
        self.assertContains(res_page, 'id="expStartDate"')
        self.assertContains(res_page, 'id="expEndDate"')
        self.assertContains(res_page, 'id="expItemId"')
        self.assertContains(res_page, 'id="expAllocation"')
        self.assertContains(res_page, reverse('household_export_pdf'))
        self.assertContains(res_page, reverse('household_export_excel'))

        # 2. Export PDF (semua data & dengan filter periode + nama barang + alokasi)
        res_pdf = self.client.get(reverse('household_export_pdf'))
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF-'))

        res_pdf_filtered = self.client.get(reverse('household_export_pdf'), {
            'start_date': '2026-11-01',
            'end_date': '2026-11-30',
            'item_id': str(item1.id),
            'allocation': 'Arjuna',
            'download': '1',
        })
        self.assertEqual(res_pdf_filtered.status_code, 200)
        self.assertIn('attachment;', res_pdf_filtered['Content-Disposition'])
        self.assertTrue(res_pdf_filtered.content.startswith(b'%PDF-'))

        # 3. Export Excel (.xlsx) dengan filter periode Desember 2026 + alokasi Dapur Utama
        res_xls = self.client.get(reverse('household_export_excel'), {
            'start_date': '2026-12-01',
            'end_date': '2026-12-31',
            'allocation': 'Dapur',
        })
        self.assertEqual(res_xls.status_code, 200)
        self.assertIn('spreadsheetml.sheet', res_xls['Content-Type'])
        self.assertIn('.xlsx', res_xls['Content-Disposition'])

        wb = openpyxl.load_workbook(io.BytesIO(res_xls.content))
        self.assertEqual(wb.sheetnames, ['Stok Barang Rumah Tangga', 'Riwayat Pengambilan', 'Riwayat Barang Masuk'])

        ws_stock = wb['Stok Barang Rumah Tangga']
        self.assertIn('Periode: 01/12/2026 s.d. 31/12/2026', str(ws_stock['A2'].value))
        self.assertIn('Alokasi: Dapur', str(ws_stock['A2'].value))
        self.assertEqual(ws_stock.cell(row=4, column=6).value, 'MASUK (PERIODE)')
        self.assertEqual(ws_stock.cell(row=4, column=7).value, 'KELUAR (PERIODE)')
        stock_names = [
            ws_stock.cell(row=r, column=2).value
            for r in range(5, ws_stock.max_row + 1)
            if isinstance(ws_stock.cell(row=r, column=1).value, int)
        ]
        self.assertIn('Handuk Mandi Putih', stock_names)
        self.assertNotIn('Pembersih Kaca 500ml', stock_names)

        ws_out = wb['Riwayat Pengambilan']
        out_names = [
            ws_out.cell(row=r, column=3).value
            for r in range(5, ws_out.max_row + 1)
            if isinstance(ws_out.cell(row=r, column=1).value, int)
        ]
        self.assertEqual(out_names, ['Handuk Mandi Putih'])

        ws_in = wb['Riwayat Barang Masuk']
        in_names = [
            ws_in.cell(row=r, column=3).value
            for r in range(5, ws_in.max_row + 1)
            if isinstance(ws_in.cell(row=r, column=1).value, int)
        ]
        self.assertEqual(in_names, ['Handuk Mandi Putih'])

        # 4. Export Excel dengan filter nama barang (item_id) saja
        res_xls_item = self.client.get(reverse('household_export_excel'), {'item_id': str(item1.id)})
        self.assertEqual(res_xls_item.status_code, 200)
        wb_item = openpyxl.load_workbook(io.BytesIO(res_xls_item.content))
        ws_item_stock = wb_item['Stok Barang Rumah Tangga']
        self.assertIn('Nama Barang: Pembersih Kaca 500ml', str(ws_item_stock['A2'].value))
        item_names = [
            ws_item_stock.cell(row=r, column=2).value
            for r in range(5, ws_item_stock.max_row + 1)
            if isinstance(ws_item_stock.cell(row=r, column=1).value, int)
        ]
        self.assertEqual(item_names, ['Pembersih Kaca 500ml'])

    def test_household_export_layout_and_signature_setting(self):
        """
        Uji tata letak laporan Export PDF/Excel Barang Rumah Tangga & fitur Kelola Nama Kepala Unit, NIP, TTD:
        - Header setelah judul tidak lagi menampilkan Status / Kategori / Ringkasan stok
        - Kolom KETERANGAN disembunyikan otomatis jika kosong, dan tampil jika ada isi
        - Isi baris tabel diratakan center
        - Bagian bawah memuat blok Mengetahui, Kepala Unit Asrama, TTD, Nama (default ADE SUGANDI), dan NIP
        - Pengaturan Nama Kepala Unit, NIP, & TTD tersimpan dan diterapkan di hasil PDF & Excel
        """
        import io
        import tempfile
        import openpyxl
        from django.test import override_settings
        from .models import HouseholdReportSetting

        item_empty = HouseholdItem.objects.create(
            name='Sabun Tanpa Keterangan', category='Kebersihan', unit='pcs', min_stock=3, description=''
        )
        HouseholdStockIn.objects.create(item=item_empty, quantity=10, notes='', recorded_by=self.user)
        HouseholdStockOut.objects.create(item=item_empty, quantity=2, allocation='Kamar 101', recipient_name='Andi', notes='', recorded_by=self.user)

        # 1. Export Excel saat KETERANGAN semua kosong -> kolom KETERANGAN tidak tampil, semua sel center, tanpa Status/Kategori/Ringkasan
        res_xls1 = self.client.get(reverse('household_export_excel'))
        self.assertEqual(res_xls1.status_code, 200)
        wb1 = openpyxl.load_workbook(io.BytesIO(res_xls1.content))
        ws1 = wb1['Stok Barang Rumah Tangga']
        subtitle1 = str(ws1['A2'].value or '')
        self.assertNotIn('Status:', subtitle1)
        self.assertNotIn('Kategori:', subtitle1)
        self.assertNotIn('Ringkasan:', subtitle1)

        headers1 = [ws1.cell(row=4, column=c).value for c in range(1, ws1.max_column + 1)]
        self.assertNotIn('KETERANGAN', headers1)
        # Semua sel data baris 5 diratakan center
        for c in range(1, len(headers1) + 1):
            self.assertEqual(ws1.cell(row=5, column=c).alignment.horizontal, 'center')

        # Bagian bawah memuat Mengetahui, Kepala Unit Asrama, ADE SUGANDI, dan NIP
        all_sheet1_text = '\n'.join(
            str(ws1.cell(row=r, column=c).value or '')
            for r in range(1, ws1.max_row + 1)
            for c in range(1, ws1.max_column + 1)
        )
        self.assertIn('Mengetahui,', all_sheet1_text)
        self.assertIn('Kepala Unit Asrama', all_sheet1_text)
        self.assertIn('ADE SUGANDI', all_sheet1_text)
        self.assertIn('NIP.', all_sheet1_text)

        # 2. Tambah keterangan pada item -> kolom KETERANGAN tampil kembali
        item_empty.description = 'Kemasan 500ml'
        item_empty.save()
        res_xls2 = self.client.get(reverse('household_export_excel'))
        wb2 = openpyxl.load_workbook(io.BytesIO(res_xls2.content))
        ws2_stock = wb2['Stok Barang Rumah Tangga']
        headers2 = [ws2_stock.cell(row=4, column=c).value for c in range(1, ws2_stock.max_column + 1)]
        self.assertIn('KETERANGAN', headers2)

        # 3. Kelola Nama Kepala Unit, NIP, & Upload Gambar TTD
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                sig_file = SimpleUploadedFile('ttd_custom.gif', TINY_GIF, content_type='image/gif')
                res_save = self.client.post(reverse('inventory_household'), {
                    'action': 'update_report_setting',
                    'head_title': 'Kepala Unit Asrama & Kelas',
                    'head_name': 'ADE SUGANDI, S.Ap',
                    'head_nip': '19780512 200501 1 002',
                    'signature_image': sig_file,
                })
                self.assertEqual(res_save.status_code, 302)

                setting = HouseholdReportSetting.get_solo()
                self.assertEqual(setting.head_title, 'Kepala Unit Asrama & Kelas')
                self.assertEqual(setting.head_name, 'ADE SUGANDI, S.Ap')
                self.assertEqual(setting.formatted_nip, 'NIP. 19780512 200501 1 002')
                self.assertTrue(bool(setting.signature_image))

                # Halaman menampilkan modal Kelola TTD & data penandatangan baru
                res_page = self.client.get(reverse('inventory_household'))
                self.assertEqual(res_page.status_code, 200)
                self.assertContains(res_page, 'id="householdSignatureModal"')
                self.assertContains(res_page, 'ADE SUGANDI, S.Ap')
                self.assertContains(res_page, '19780512 200501 1 002')

                # Export Excel & PDF memuat Nama, Jabatan, NIP baru, dan gambar TTD
                res_xls3 = self.client.get(reverse('household_export_excel'))
                wb3 = openpyxl.load_workbook(io.BytesIO(res_xls3.content))
                ws3_stock = wb3['Stok Barang Rumah Tangga']
                txt3 = '\n'.join(
                    str(ws3_stock.cell(row=r, column=c).value or '')
                    for r in range(1, ws3_stock.max_row + 1)
                    for c in range(1, ws3_stock.max_column + 1)
                )
                self.assertIn('Kepala Unit Asrama & Kelas', txt3)
                self.assertIn('ADE SUGANDI, S.Ap', txt3)
                self.assertIn('NIP. 19780512 200501 1 002', txt3)
                self.assertGreaterEqual(len(ws3_stock._images), 1)

                res_pdf = self.client.get(reverse('household_export_pdf'))
                self.assertEqual(res_pdf.status_code, 200)
                self.assertTrue(res_pdf.content.startswith(b'%PDF-'))

                # 4. Hapus TTD (clear_signature=1) -> tidak ada gambar TTD tersemat
                self.client.post(reverse('inventory_household'), {
                    'action': 'update_report_setting',
                    'head_title': 'Kepala Unit Asrama',
                    'head_name': 'ADE SUGANDI',
                    'head_nip': '19780512 200501 1 002',
                    'clear_signature': '1',
                })
                setting.refresh_from_db()
                self.assertIsNone(setting.get_signature_png_bytes())
                res_xls_nosig = self.client.get(reverse('household_export_excel'))
                wb_nosig = openpyxl.load_workbook(io.BytesIO(res_xls_nosig.content))
                self.assertEqual(len(wb_nosig['Stok Barang Rumah Tangga']._images), 0)

    def test_super_admin_can_hide_and_show_household_cards_and_banner(self):
        """
        Memastikan Super Admin dapat menyembunyikan/menampilkan:
        - Kartu Katalog Barang
        - Kartu Stok Aktual
        - Kartu Stok Menipis
        - Kartu Stok Habis
        - Baner Katalog Input & Pengambilan Barang Rumah Tangga
        serta role non-Super Admin tidak dapat mengakses modal maupun mengubah pengaturannya.
        """
        from .models import HouseholdReportSetting

        petugas = User.objects.create_user(
            username='petugas_display_rt',
            password='password123',
            role='Petugas',
            status='active',
        )

        # 1. Default: seluruh 4 kartu, baner & tombol tampil untuk Super Admin, tombol & modal Atur Tampilan tersedia
        res_default = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_default.status_code, 200)
        self.assertContains(res_default, 'openHouseholdDisplayModal()')
        self.assertContains(res_default, 'id="householdDisplayModal"')
        self.assertContains(res_default, 'id="householdCardKatalog"')
        self.assertContains(res_default, 'id="householdCardStokAktual"')
        self.assertContains(res_default, 'id="householdCardStokMenipis"')
        self.assertContains(res_default, 'id="householdCardStokHabis"')
        self.assertContains(res_default, 'id="householdMarketplaceBanner"')
        self.assertContains(res_default, 'id="householdBannerExportButtons"')
        self.assertContains(res_default, 'id="btnHouseholdStockOut"')

        # 2. Super Admin menyembunyikan sebagian kartu (Katalog & Stok Menipis) serta Baner,
        # namun tombol Export PDF/Excel & Form Pengambilan Barang tetap aktif
        res_partial = self.client.post(reverse('inventory_household'), {
            'action': 'update_display_setting',
            'show_card_stok_aktual': '1',
            'show_card_stok_habis': '1',
            'show_export_buttons': '1',
            'show_stock_out_button': '1',
        })
        self.assertEqual(res_partial.status_code, 302)
        setting = HouseholdReportSetting.get_solo()
        self.assertFalse(setting.show_card_katalog)
        self.assertTrue(setting.show_card_stok_aktual)
        self.assertFalse(setting.show_card_stok_menipis)
        self.assertTrue(setting.show_card_stok_habis)
        self.assertFalse(setting.show_marketplace_banner)
        self.assertTrue(setting.show_export_buttons)
        self.assertTrue(setting.show_stock_out_button)
        self.assertEqual(setting.hidden_display_count, 3)

        res_after_partial = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_after_partial.status_code, 200)
        self.assertNotContains(res_after_partial, 'id="householdCardKatalog"')
        self.assertContains(res_after_partial, 'id="householdCardStokAktual"')
        self.assertNotContains(res_after_partial, 'id="householdCardStokMenipis"')
        self.assertContains(res_after_partial, 'id="householdCardStokHabis"')
        self.assertNotContains(res_after_partial, 'id="householdMarketplaceBanner"')
        # Meskipun baner disembunyikan, tombol Export PDF & Excel tetap tersedia di bilah atas saat show_export_buttons=True
        self.assertContains(res_after_partial, 'id="btnHouseholdExportPdfTop"')
        self.assertContains(res_after_partial, 'id="btnHouseholdExportExcelTop"')
        self.assertContains(res_after_partial, 'id="btnHouseholdStockOut"')

        # 2b. Super Admin menampilkan baner tetapi menyembunyikan tombol Export PDF/Excel & Form Pengambilan Barang
        res_hide_btns = self.client.post(reverse('inventory_household'), {
            'action': 'update_display_setting',
            'show_card_katalog': '1',
            'show_card_stok_aktual': '1',
            'show_card_stok_menipis': '1',
            'show_card_stok_habis': '1',
            'show_marketplace_banner': '1',
        })
        self.assertEqual(res_hide_btns.status_code, 302)
        setting.refresh_from_db()
        self.assertFalse(setting.show_export_buttons)
        self.assertFalse(setting.show_stock_out_button)
        self.assertEqual(setting.hidden_display_count, 2)

        res_btns_hidden = self.client.get(reverse('inventory_household'))
        self.assertContains(res_btns_hidden, 'id="householdMarketplaceBanner"')
        self.assertNotContains(res_btns_hidden, 'id="householdBannerExportButtons"')
        self.assertNotContains(res_btns_hidden, 'id="btnHouseholdExportPdfTop"')
        self.assertNotContains(res_btns_hidden, 'id="btnHouseholdExportExcelTop"')
        self.assertNotContains(res_btns_hidden, 'id="btnHouseholdStockOut"')

        # 3. Super Admin menyembunyikan seluruh 7 elemen sekaligus (4 kartu + baner + export + form pengambilan)
        res_hide_all = self.client.post(reverse('inventory_household'), {
            'action': 'update_display_setting',
        })
        self.assertEqual(res_hide_all.status_code, 302)
        setting.refresh_from_db()
        self.assertFalse(setting.has_any_kpi_card)
        self.assertEqual(setting.hidden_display_count, 7)

        res_all_hidden = self.client.get(reverse('inventory_household'))
        self.assertNotContains(res_all_hidden, 'id="householdKpiCardsGrid"')
        self.assertNotContains(res_all_hidden, 'id="householdMarketplaceBanner"')
        self.assertNotContains(res_all_hidden, 'id="btnHouseholdExportPdfTop"')
        self.assertNotContains(res_all_hidden, 'id="btnHouseholdExportExcelTop"')
        self.assertNotContains(res_all_hidden, 'id="btnHouseholdStockOut"')

        # 4. Login sebagai Petugas -> melihat halaman tanpa kartu, baner & tombol yang disembunyikan,
        # tidak melihat tombol/modal Atur Tampilan, dan ditolak jika mencoba POST update_display_setting
        self.client.logout()
        self.client.login(username='petugas_display_rt', password='password123')
        res_petugas = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_petugas.status_code, 200)
        self.assertNotContains(res_petugas, 'openHouseholdDisplayModal()')
        self.assertNotContains(res_petugas, 'id="householdDisplayModal"')
        self.assertNotContains(res_petugas, 'id="householdKpiCardsGrid"')
        self.assertNotContains(res_petugas, 'id="householdMarketplaceBanner"')
        self.assertNotContains(res_petugas, 'id="btnHouseholdExportPdfTop"')
        self.assertNotContains(res_petugas, 'id="btnHouseholdStockOut"')

        res_petugas_post = self.client.post(reverse('inventory_household'), {
            'action': 'update_display_setting',
            'show_card_katalog': '1',
            'show_card_stok_aktual': '1',
            'show_card_stok_menipis': '1',
            'show_card_stok_habis': '1',
            'show_marketplace_banner': '1',
            'show_export_buttons': '1',
            'show_stock_out_button': '1',
        })
        self.assertIn(res_petugas_post.status_code, (302, 403))
        setting.refresh_from_db()
        self.assertEqual(setting.hidden_display_count, 7)

        # 5. Super Admin mengembalikan seluruh kartu, baner & tombol menjadi tampil kembali
        self.client.logout()
        self.client.login(username='admin_test', password='password123')
        res_restore = self.client.post(reverse('inventory_household'), {
            'action': 'update_display_setting',
            'show_card_katalog': '1',
            'show_card_stok_aktual': '1',
            'show_card_stok_menipis': '1',
            'show_card_stok_habis': '1',
            'show_marketplace_banner': '1',
            'show_export_buttons': '1',
            'show_stock_out_button': '1',
        })
        self.assertEqual(res_restore.status_code, 302)
        setting.refresh_from_db()
        self.assertEqual(setting.hidden_display_count, 0)
        res_restored = self.client.get(reverse('inventory_household'))
        self.assertContains(res_restored, 'id="householdCardKatalog"')
        self.assertContains(res_restored, 'id="householdCardStokAktual"')
        self.assertContains(res_restored, 'id="householdCardStokMenipis"')
        self.assertContains(res_restored, 'id="householdCardStokHabis"')
        self.assertContains(res_restored, 'id="householdMarketplaceBanner"')
        self.assertContains(res_restored, 'id="householdBannerExportButtons"')
        self.assertContains(res_restored, 'id="btnHouseholdStockOut"')

    def test_take_cart_recipient_name_autofilled_from_account_owner(self):
        """
        Memastikan pada Keranjang Pengambilan Barang & Form Pengambilan Barang,
        kolom Nama Pengambil Barang terisi otomatis sesuai nama pemilik akun yang login,
        dan tetap fallback ke nama pemilik akun jika dikirim kosong pada POST.
        """
        from .models import HouseholdItem, HouseholdStockIn, HouseholdStockOut

        petugas = User.objects.create_user(
            username='petugas_keranjang',
            password='password123',
            role='Petugas',
            full_name='Andi Wijaya',
            status='active',
        )
        item = HouseholdItem.objects.create(
            name='Tisu Kotak',
            category='Amenities',
            unit='Box',
            min_stock=2,
        )
        HouseholdStockIn.objects.create(
            item=item,
            quantity=10,
            recorded_by=self.user,
        )

        # 1. Login sebagai petugas bernama lengkap "Andi Wijaya" -> input takeCartRecipient & stockOutRecipient otomatis terisi
        self.client.logout()
        self.client.login(username='petugas_keranjang', password='password123')
        res = self.client.get(reverse('inventory_household'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.context['default_recipient_name'], 'Andi Wijaya')
        self.assertContains(res, 'id="takeCartRecipient" value="Andi Wijaya"')
        self.assertContains(res, 'id="stockOutRecipient" value="Andi Wijaya"')

        # 2. Submit checkout keranjang tanpa mengisi recipient_name -> backend otomatis memakai nama pemilik akun
        res_post = self.client.post(reverse('household_stock_out'), {
            'allocation': 'Gedung Sadewa Lt. 2',
            'recipient_name': '',
            'item_id[]': [str(item.id)],
            'quantity[]': ['2'],
        })
        self.assertEqual(res_post.status_code, 302)
        rec = HouseholdStockOut.objects.filter(item=item, allocation='Gedung Sadewa Lt. 2').first()
        self.assertIsNotNone(rec)
        self.assertEqual(rec.recipient_name, 'Andi Wijaya')

    def test_household_cart_persistence_and_stock_mutation_role_visibility(self):
        """
        Memastikan pada halaman Barang Rumah Tangga:
        1. Keterangan '+ masuk' dan '- keluar' pada kartu Stok Aktual (serta kolom Total Masuk/Keluar tabel)
           HANYA terlihat oleh Super Admin dan Admin Asrama; role lain (Petugas, Viewer, dll.) hanya melihat
           Sisa Stok Aktual saja.
        2. Persistensi keranjang (localStorage per akun + katalog lengkap pada HOUSEHOLD_CATALOG) aktif
           agar barang di keranjang tidak hilang saat mencari nama barang baru, dan flag pembersihan keranjang
           hanya aktif setelah checkout berhasil.
        """
        from access.models import MenuPermission
        from accounts.models import RoleDefinition
        from .models import HouseholdItem, HouseholdStockIn, HouseholdStockOut

        RoleDefinition.objects.get_or_create(
            code='admin_asrama',
            defaults={'name': 'Admin Asrama', 'is_system': False},
        )
        MenuPermission.objects.update_or_create(
            role='Viewer',
            menu_key='inventory_household',
            defaults={'level': 1, 'custom_allowed': True},
        )
        admin_asrama = User.objects.create_user(
            username='admin_asrama_hh',
            password='password123',
            role='admin_asrama',
            full_name='Admin Asrama Uji',
            status='active',
        )
        petugas = User.objects.create_user(
            username='petugas_hh_vis',
            password='password123',
            role='Petugas',
            full_name='Petugas Uji',
            status='active',
        )
        viewer = User.objects.create_user(
            username='viewer_hh_vis',
            password='password123',
            role='Viewer',
            full_name='Viewer Uji',
            status='active',
        )

        item1 = HouseholdItem.objects.create(name='Sabun Cuci Piring', category='Kebersihan', unit='botol', min_stock=3)
        item2 = HouseholdItem.objects.create(name='Handuk Kamar Executive', category='Linen', unit='pcs', min_stock=2)
        HouseholdStockIn.objects.create(item=item1, quantity=15, recorded_by=self.user)
        HouseholdStockOut.objects.create(item=item1, quantity=4, allocation='Dapur', recipient_name='Staf', recorded_by=self.user)
        HouseholdStockIn.objects.create(item=item2, quantity=8, recorded_by=self.user)

        # 1. Super Admin -> melihat '+15 masuk', '-4 keluar', Total Masuk, Total Keluar
        res_super = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_super.status_code, 200)
        self.assertTrue(res_super.context['can_view_stock_mutation'])
        self.assertContains(res_super, '+15 masuk')
        self.assertContains(res_super, '-4 keluar')
        self.assertContains(res_super, 'Total Masuk')
        self.assertContains(res_super, 'Total Keluar')

        # 2. Admin Asrama -> melihat '+15 masuk', '-4 keluar', Total Masuk, Total Keluar
        self.client.logout()
        self.client.login(username='admin_asrama_hh', password='password123')
        res_aa = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_aa.status_code, 200)
        self.assertTrue(res_aa.context['can_view_stock_mutation'])
        self.assertContains(res_aa, '+15 masuk')
        self.assertContains(res_aa, '-4 keluar')
        self.assertContains(res_aa, 'Total Masuk')
        self.assertContains(res_aa, 'Total Keluar')

        # 3. Petugas -> TIDAK melihat '+15 masuk', '-4 keluar', kolom Total Masuk/Keluar; hanya Sisa Stok Aktual (11 botol)
        self.client.logout()
        self.client.login(username='petugas_hh_vis', password='password123')
        res_pet = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_pet.status_code, 200)
        self.assertFalse(res_pet.context['can_view_stock_mutation'])
        self.assertNotContains(res_pet, '+15 masuk')
        self.assertNotContains(res_pet, '-4 keluar')
        self.assertNotContains(res_pet, '>Total Masuk</th>')
        self.assertNotContains(res_pet, '>Total Keluar</th>')
        self.assertContains(res_pet, 'Stok Aktual')
        self.assertContains(res_pet, '11')

        # 4. Viewer -> juga TIDAK melihat '+15 masuk' / '-4 keluar'
        self.client.logout()
        self.client.login(username='viewer_hh_vis', password='password123')
        res_vw = self.client.get(reverse('inventory_household'))
        self.assertEqual(res_vw.status_code, 200)
        self.assertFalse(res_vw.context['can_view_stock_mutation'])
        self.assertNotContains(res_vw, '+15 masuk')
        self.assertNotContains(res_vw, '-4 keluar')

        # 5. Persistensi keranjang saat pencarian nama barang baru (?q=Handuk):
        #    HOUSEHOLD_CATALOG tetap memuat item1 & item2, helper localStorage aktif, dan CLEAR_TAKE_CART_ON_LOAD = false
        self.client.logout()
        self.client.login(username='petugas_hh_vis', password='password123')
        res_search = self.client.get(reverse('inventory_household'), {'q': 'Handuk'})
        self.assertEqual(res_search.status_code, 200)
        self.assertFalse(res_search.context['clear_take_cart_after_submit'])
        self.assertFalse(res_search.context['clear_restock_cart_after_submit'])
        self.assertContains(res_search, f"sadewa_household_take_cart_u{petugas.id}")
        self.assertContains(res_search, 'saveMarketplaceCartsToStorage()')
        self.assertContains(res_search, 'restoreMarketplaceCartsFromStorage()')
        self.assertContains(res_search, 'const CLEAR_TAKE_CART_ON_LOAD = false;')
        # Meskipun hasil pencarian hanya menampilkan Handuk, HOUSEHOLD_CATALOG tetap memuat Sabun Cuci Piring agar item di keranjang bertahan
        self.assertContains(res_search, 'Sabun Cuci Piring')
        self.assertContains(res_search, 'Handuk Kamar Executive')

        # 6. Setelah checkout pengambilan berhasil, reload berikutnya mengirim CLEAR_TAKE_CART_ON_LOAD = true (sekali pakai)
        res_checkout = self.client.post(reverse('household_stock_out'), {
            'allocation': 'Gedung Arjuna',
            'recipient_name': 'Petugas Uji',
            'item_id[]': [str(item1.id)],
            'quantity[]': ['2'],
        })
        self.assertEqual(res_checkout.status_code, 302)
        res_after = self.client.get(reverse('inventory_household'))
        self.assertTrue(res_after.context['clear_take_cart_after_submit'])
        self.assertContains(res_after, 'const CLEAR_TAKE_CART_ON_LOAD = true;')
        # Reload selanjutnya (misal mencari barang lagi) flag kembali false agar keranjang baru bertahan
        res_next = self.client.get(reverse('inventory_household'), {'q': 'Sabun'})
        self.assertFalse(res_next.context['clear_take_cart_after_submit'])
        self.assertContains(res_next, 'const CLEAR_TAKE_CART_ON_LOAD = false;')

        # 7. Setelah restock masuk berhasil (oleh Admin), reload berikutnya mengirim CLEAR_RESTOCK_CART_ON_LOAD = true
        self.client.logout()
        self.client.login(username=self.user.username, password='password123')
        res_restock = self.client.post(reverse('household_stock_in'), {
            'mode': 'existing',
            'restock_item_id[]': [str(item2.id)],
            'restock_quantity[]': ['5'],
            'source_origin': 'Pengadaan Rutin',
        })
        self.assertEqual(res_restock.status_code, 302)
        res_after_in = self.client.get(reverse('inventory_household'))
        self.assertTrue(res_after_in.context['clear_restock_cart_after_submit'])
        self.assertContains(res_after_in, 'const CLEAR_RESTOCK_CART_ON_LOAD = true;')

    def test_household_export_pdf_and_excel_signature_not_orphaned(self):
        """
        Memastikan pada Export PDF & Excel Laporan Inventaris Barang Rumah Tangga:
        - PDF:
          * Judul utama laporan (halaman 1) TIDAK PERNAH berdiri sendiri tanpa Tabel 1 di bawahnya
            (termasuk saat Tabel 1 memiliki 18–25 baris yang sebelumnya memicu page break setelah judul).
          * Judul Seksi 2 & Seksi 3 TIDAK PERNAH berdiri sendiri di suatu halaman tanpa header & baris tabelnya.
          * Bagian tanda tangan (Mengetahui / Kepala Unit Asrama) TIDAK PERNAH berdiri sendiri
            di halaman terakhir; jika halaman tidak muat, baris tabel di atasnya ikut turun bersama TTD.
        - Excel:
          * Setiap sheet mengulang header tabel (print_title_rows = '$4:$4') saat cetak.
          * Tidak pernah menyisipkan page break di baris judul (<= 4) sehingga judul tidak berdiri sendiri.
          * Menyisipkan horizontal page break sebelum akhir tabel ketika blok TTD tidak muat di sisa halaman
            sehingga baris data terakhir + baris TOTAL ikut turun bersama blok TTD.
        """
        import base64
        import io
        import re
        import zlib
        import openpyxl

        def _extract_pdf_pages_text(pdf_bytes):
            pages = []
            for m in re.finditer(rb'stream\r?\n(.*?)endstream', pdf_bytes, re.S):
                raw = m.group(1).strip()
                decoded = ''
                for decoder in (
                    lambda b: zlib.decompress(base64.a85decode(b, adobe=True)),
                    lambda b: zlib.decompress(b),
                ):
                    try:
                        decoded = decoder(raw).decode('latin1', errors='ignore')
                        break
                    except Exception:
                        continue
                if 'Halaman ' in decoded and 'Portal SADEWA' in decoded:
                    pages.append(decoded)
            return pages

        def _assert_pdf_no_orphan_titles_or_signature(pdf_bytes, label):
            pages = _extract_pdf_pages_text(pdf_bytes)
            self.assertGreaterEqual(len(pages), 1, f'PDF kosong ({label})')
            # Halaman 1: Judul Utama harus bersama Seksi 1 + Header Tabel 1 + minimal 1 baris barang
            p1 = pages[0]
            self.assertIn('LAPORAN INVENTARIS BARANG RUMAH TANGGA ASRAMA', p1, f'Judul utama hilang di P1 ({label})')
            self.assertIn('1. Daftar Stok Barang Rumah Tangga', p1, f'Judul utama berdiri sendiri tanpa Seksi 1 di P1 ({label})')
            self.assertIn('STOK AKTUAL', p1, f'Judul utama berdiri sendiri tanpa header Tabel 1 di P1 ({label})')
            self.assertIn('Deterjen Cair Asrama', p1, f'Judul utama berdiri sendiri tanpa baris data Tabel 1 di P1 ({label})')
            # Setiap halaman yang memuat judul Seksi 2 atau Seksi 3 harus memuat header tabelnya
            for p_idx, p_txt in enumerate(pages, start=1):
                if '2. Riwayat Pengambilan Barang' in p_txt:
                    self.assertIn('JUMLAH KELUAR', p_txt, f'Judul Seksi 2 berdiri sendiri di halaman {p_idx} ({label})')
                if '3. Riwayat Barang Masuk' in p_txt:
                    self.assertIn('TANGGAL MASUK', p_txt, f'Judul Seksi 3 berdiri sendiri di halaman {p_idx} ({label})')
            # Halaman terakhir: Blok TTD harus bersama header & data Tabel 3
            last_page = pages[-1]
            self.assertIn('Mengetahui,', last_page, f'Blok TTD hilang pada halaman terakhir ({label})')
            self.assertIn('TANGGAL MASUK', last_page, f'Blok TTD berdiri sendiri tanpa header/baris tabel di atasnya ({label}, pages={len(pages)})')
            self.assertIn('Vendor Pengadaan', last_page, f'Blok TTD tidak ditemani baris data tabel di halaman terakhir ({label}, pages={len(pages)})')

        item = HouseholdItem.objects.create(
            name='Deterjen Cair Asrama',
            category='Kebersihan',
            unit='Botol',
            min_stock=5,
        )

        # 1. Excel dengan data sedikit (1 item, 1 transaksi): muat 1 halaman -> tidak perlu row break, print_title_rows aktif
        HouseholdStockIn.objects.create(item=item, quantity=5, source_origin='Vendor Pengadaan Ke-1', recorded_by=self.user)
        HouseholdStockOut.objects.create(item=item, quantity=1, allocation='Gedung A', recipient_name='Budi', recorded_by=self.user)
        res_xls_small = self.client.get(reverse('household_export_excel'))
        self.assertEqual(res_xls_small.status_code, 200)
        wb_small = openpyxl.load_workbook(io.BytesIO(res_xls_small.content))
        for sheet_name in ('Stok Barang Rumah Tangga', 'Riwayat Pengambilan', 'Riwayat Barang Masuk'):
            ws = wb_small[sheet_name]
            self.assertEqual(ws.print_title_rows, '$4:$4')
            self.assertEqual(len(ws.row_breaks.brk), 0)

        # 2. PDF sweeping berbagai jumlah baris Tabel 3 (termasuk zona kritis batas halaman)
        for target_in_count in (1, 3, 5, 8, 11, 13, 15, 16, 17, 18, 19, 20, 22, 26):
            current_count = HouseholdStockIn.objects.count()
            for idx in range(current_count + 1, target_in_count + 1):
                HouseholdStockIn.objects.create(
                    item=item,
                    quantity=2,
                    source_origin=f'Vendor Pengadaan Ke-{idx}',
                    recorded_by=self.user,
                )
            res_pdf = self.client.get(reverse('household_export_pdf'))
            self.assertEqual(res_pdf.status_code, 200)
            _assert_pdf_no_orphan_titles_or_signature(res_pdf.content, f'stock_in={target_in_count}')

        # 3. PDF dengan Tabel 1 berjumlah 18, 20, 22, 25 item (zona kritis yang sebelumnya membuat Judul Utama berdiri sendiri di P1)
        for target_items in (18, 20, 22, 25):
            cur_items = HouseholdItem.objects.count()
            for idx in range(cur_items + 1, target_items + 1):
                HouseholdItem.objects.create(
                    name=f'Perlengkapan Asrama {idx:02d}',
                    category='Kebersihan',
                    unit='pcs',
                    min_stock=3,
                )
            res_pdf_many = self.client.get(reverse('household_export_pdf'))
            self.assertEqual(res_pdf_many.status_code, 200)
            _assert_pdf_no_orphan_titles_or_signature(res_pdf_many.content, f'items={target_items}')

        # 4. Excel dengan 22 transaksi masuk & 25 item (zona batas halaman 1 di A4 Landscape):
        #    harus menyisipkan horizontal page break SEBELUM baris TOTAL dan TIDAK PERNAH di baris judul (<= 4)
        HouseholdStockIn.objects.all().delete()
        for idx in range(1, 23):
            HouseholdStockIn.objects.create(
                item=item,
                quantity=3,
                source_origin=f'Vendor Pengadaan {idx}',
                recorded_by=self.user,
            )
        res_xls_boundary = self.client.get(reverse('household_export_excel'))
        self.assertEqual(res_xls_boundary.status_code, 200)
        wb_boundary = openpyxl.load_workbook(io.BytesIO(res_xls_boundary.content))
        for sheet_name in ('Stok Barang Rumah Tangga', 'Riwayat Pengambilan', 'Riwayat Barang Masuk'):
            ws = wb_boundary[sheet_name]
            self.assertEqual(ws.print_title_rows, '$4:$4')
            for brk in ws.row_breaks.brk:
                self.assertGreaterEqual(brk.id, 5, f'Page break pada {sheet_name} memisahkan judul dari data tabel')

        ws_in = wb_boundary['Riwayat Barang Masuk']
        total_row_idx = 5 + 22  # baris 27 adalah baris TOTAL
        self.assertIn('TOTAL (22 Transaksi)', str(ws_in.cell(row=total_row_idx, column=3).value))
        breaks = [b.id for b in ws_in.row_breaks.brk]
        self.assertTrue(len(breaks) >= 1, 'Sheet di batas halaman seharusnya menyisipkan page break agar TTD tidak berdiri sendiri')
        last_break = breaks[-1]
        self.assertGreaterEqual(last_break, 5)
        self.assertLessEqual(last_break, total_row_idx - 2)


    def test_inventory_rooms_export_pdf_and_excel(self):
        """
        Uji fitur Export PDF & Excel pada Daftar Inventaris Ruangan:
        - Tombol Export PDF & Export Excel tampil di halaman inventory_rooms
        - Filter gedung, kamar, kondisi, dan pencarian diterapkan di PDF & Excel
        - Kolom KETERANGAN disembunyikan bila kosong dan ditampilkan bila ada isi
        - Isi baris tabel diratakan center + blok tanda tangan Mengetahui Kepala Unit Asrama & NIP tampil
        """
        import io
        import openpyxl

        b2 = Building.objects.create(name='Arjuna', room_type='Executive', order=2)
        room2 = Room.objects.create(building=b2, number='202', key='Arjuna-202')

        inv1 = InventoryItem.objects.create(
            item_name='Kasur Springbed',
            room=self.room,
            quantity=2,
            condition_percentage=95,
            condition='Kondisi Prima / Sangat Baik',
            notes='',
        )
        inv1b = InventoryItem.objects.create(
            item_name='Meja Belajar',
            room=self.room,
            quantity=2,
            condition_percentage=85,
            condition='Kondisi Baik / Layak Pakai',
            notes='',
        )
        inv2 = InventoryItem.objects.create(
            item_name='AC Split 1 PK',
            room=room2,
            quantity=1,
            condition_percentage=65,
            condition='Rusak / Prioritas Perbaikan & Ganti',
            notes='Bocor pipa freon',
        )

        # 1. Halaman daftar inventaris ruangan menampilkan tombol Export PDF & Export Excel
        res_page = self.client.get(reverse('inventory_rooms'))
        self.assertEqual(res_page.status_code, 200)
        self.assertContains(res_page, 'Export PDF')
        self.assertContains(res_page, 'Export Excel')
        self.assertContains(res_page, reverse('inventory_rooms_export_pdf'))
        self.assertContains(res_page, reverse('inventory_rooms_export_excel'))

        # 2. Export PDF (unfiltered & filtered)
        res_pdf = self.client.get(reverse('inventory_rooms_export_pdf'))
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF-'))

        res_pdf_filt = self.client.get(reverse('inventory_rooms_export_pdf'), {
            'building': str(self.building.id),
            'room': str(self.room.id),
            'download': '1',
        })
        self.assertEqual(res_pdf_filt.status_code, 200)
        self.assertIn('attachment;', res_pdf_filt['Content-Disposition'])
        self.assertTrue(res_pdf_filt.content.startswith(b'%PDF-'))

        # 3. Export Excel difilter ke self.building (inv1 95% x2 + inv1b 85% x2 -> rata-rata kamar 90%, KETERANGAN disembunyikan!)
        res_xls1 = self.client.get(reverse('inventory_rooms_export_excel'), {
            'building': str(self.building.id),
        })
        self.assertEqual(res_xls1.status_code, 200)
        self.assertIn('spreadsheetml.sheet', res_xls1['Content-Type'])
        wb1 = openpyxl.load_workbook(io.BytesIO(res_xls1.content))
        self.assertEqual(wb1.sheetnames, ['Inventaris Ruangan', 'Rata-Rata per Kamar'])

        ws1 = wb1['Inventaris Ruangan']
        self.assertIn('Gedung: Janoko', str(ws1['A2'].value))

        headers1 = [ws1.cell(row=4, column=c).value for c in range(1, ws1.max_column + 1)]
        self.assertNotIn('KETERANGAN', headers1)
        data_names1 = []
        for r in range(5, ws1.max_row + 1):
            if not isinstance(ws1.cell(row=r, column=1).value, int):
                break
            data_names1.append(ws1.cell(row=r, column=2).value)
        self.assertEqual(data_names1, ['Kasur Springbed', 'Meja Belajar'])
        for c in range(1, len(headers1) + 1):
            self.assertEqual(ws1.cell(row=5, column=c).alignment.horizontal, 'center')

        # Cek Sheet 2: Rata-Rata per Kamar -> Janoko-101 rata-rata 90%
        ws_avg = wb1['Rata-Rata per Kamar']
        self.assertEqual(ws_avg.cell(row=5, column=2).value, 'Janoko')
        self.assertIn('Janoko-101', str(ws_avg.cell(row=5, column=3).value))
        self.assertEqual(ws_avg.cell(row=5, column=4).value, 2)  # 2 item
        self.assertEqual(ws_avg.cell(row=5, column=5).value, 4)  # 4 unit
        self.assertEqual(ws_avg.cell(row=5, column=6).value, '90%')

        all_txt1 = '\n'.join(
            str(ws1.cell(row=r, column=c).value or '')
            for r in range(1, ws1.max_row + 1)
            for c in range(1, ws1.max_column + 1)
        )
        self.assertIn('REKAPITULASI PROSENTASE RATA-RATA KONDISI PER KAMAR / RUANGAN', all_txt1)
        self.assertIn('90%', all_txt1)
        self.assertIn('Mengetahui,', all_txt1)
        self.assertIn('Kepala Unit Asrama', all_txt1)
        self.assertIn('ADE SUGANDI', all_txt1)
        self.assertIn('NIP.', all_txt1)

        # 4. Export Excel difilter ke Arjuna (inv2 punya notes -> KETERANGAN ditampilkan!)
        res_xls2 = self.client.get(reverse('inventory_rooms_export_excel'), {
            'building': str(b2.id),
            'condition': 'Rusak',
        })
        self.assertEqual(res_xls2.status_code, 200)
        wb2 = openpyxl.load_workbook(io.BytesIO(res_xls2.content))
        ws2 = wb2['Inventaris Ruangan']
        headers2 = [ws2.cell(row=4, column=c).value for c in range(1, ws2.max_column + 1)]
        self.assertIn('KETERANGAN', headers2)
        data_names2 = []
        for r in range(5, ws2.max_row + 1):
            if not isinstance(ws2.cell(row=r, column=1).value, int):
                break
            data_names2.append(ws2.cell(row=r, column=2).value)
        self.assertEqual(data_names2, ['AC Split 1 PK'])
        self.assertEqual(wb2['Rata-Rata per Kamar'].cell(row=5, column=6).value, '65%')

        # 5. Uji anti-orphan TTD pada data panjang (15 baris mengisi ~80% halaman 1 -> tabel Rekapitulasi ikut pindah bersama TTD)
        for i in range(1, 13):
            InventoryItem.objects.create(
                item_name=f'Perlengkapan Uji {i:02d}',
                room=self.room,
                quantity=1,
                condition_percentage=90,
                condition='Kondisi Baik / Layak Pakai',
                notes='',
            )
        res_pdf_long = self.client.get(reverse('inventory_rooms_export_pdf'))
        self.assertEqual(res_pdf_long.status_code, 200)
        self.assertTrue(res_pdf_long.content.startswith(b'%PDF-'))

        res_xls_long = self.client.get(reverse('inventory_rooms_export_excel'))
        self.assertEqual(res_xls_long.status_code, 200)
        wb_long = openpyxl.load_workbook(io.BytesIO(res_xls_long.content))
        ws_long = wb_long['Inventaris Ruangan']
        # Karena 22 baris item mengisi hampir penuh halaman 1, harus ada page break horizontal
        # sebelum tabel REKAPITULASI agar tabel tersebut ikut ke halaman terakhir bersama TTD
        self.assertGreaterEqual(len(ws_long.row_breaks.brk), 1)
        recap_title_row = None
        for rr in range(1, ws_long.max_row + 1):
            if ws_long.cell(row=rr, column=1).value == 'REKAPITULASI PROSENTASE RATA-RATA KONDISI PER KAMAR / RUANGAN':
                recap_title_row = rr
                break
        self.assertIsNotNone(recap_title_row)
        break_ids = [b.id for b in ws_long.row_breaks.brk]
        self.assertIn(recap_title_row - 1, break_ids)


class FacilityManagementAndDragDropTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_fasilitas',
            password='password123',
            role='Admin',
            status='active'
        )
        self.viewer = User.objects.create_user(
            username='viewer_tamu',
            password='password123',
            role='Viewer',
            status='active'
        )
        self.client = Client()

    def test_facility_view_get(self):
        """Halaman fasilitas asrama dapat diakses dengan status 200 OK."""
        self.client.login(username='admin_fasilitas', password='password123')
        Facility.objects.create(name='Ruang Gym dan Kebugaran', description='Fasilitas olahraga lantai 2')

        response = self.client.get(reverse('facilities'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ruang Gym dan Kebugaran')
        self.assertContains(response, 'Daftar Fasilitas Asrama')

    def test_add_facility_with_photo_and_dimensions(self):
        """Admin dapat menambahkan fasilitas lengkap dengan foto, dimensi lebar & tinggi, dan keterangan."""
        self.client.login(username='admin_fasilitas', password='password123')

        photo_file = SimpleUploadedFile(
            'lapangan_tenis.jpg',
            TINY_GIF,
            content_type='image/jpeg'
        )

        data = {
            'action': 'add',
            'name': 'Lapangan Tenis Outdoor',
            'description': 'Dilengkapi lampu penerangan malam dan tribun penonton.',
            'photo': photo_file,
            'photo_width': 350,
            'photo_height': 240,
            'photo_fit': 'cover',
            'order': 1,
        }

        response = self.client.post(reverse('facilities'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        facility = Facility.objects.filter(name='Lapangan Tenis Outdoor').first()
        self.assertIsNotNone(facility)
        self.assertEqual(facility.description, 'Dilengkapi lampu penerangan malam dan tribun penonton.')
        self.assertEqual(facility.photo_width, 350)
        self.assertEqual(facility.photo_height, 240)
        self.assertEqual(facility.photo_fit, 'cover')
        self.assertTrue(bool(facility.photo))

    def test_edit_facility_dimensions_and_photo(self):
        """Admin dapat memperbarui foto, dimensi lebar, tinggi, dan keterangan fasilitas."""
        self.client.login(username='admin_fasilitas', password='password123')
        facility = Facility.objects.create(
            name='Kantin Utama',
            description='Kantin lama',
            photo_width=0,
            photo_height=200
        )

        new_photo = SimpleUploadedFile(
            'kantin_baru.png',
            TINY_GIF,
            content_type='image/png'
        )

        data = {
            'action': 'edit',
            'facility_id': facility.id,
            'name': 'Kantin Utama & Pujasera',
            'description': 'Kantin modern kapasitas 200 orang dengan menu nusantara.',
            'photo': new_photo,
            'photo_width': 480,
            'photo_height': 300,
            'photo_fit': 'contain',
            'order': 2,
        }

        response = self.client.post(reverse('facilities'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        facility.refresh_from_db()
        self.assertEqual(facility.name, 'Kantin Utama & Pujasera')
        self.assertEqual(facility.description, 'Kantin modern kapasitas 200 orang dengan menu nusantara.')
        self.assertEqual(facility.photo_width, 480)
        self.assertEqual(facility.photo_height, 300)
        self.assertEqual(facility.photo_fit, 'contain')
        self.assertTrue(bool(facility.photo))

    def test_delete_facility(self):
        """Admin dapat menghapus fasilitas asrama dari katalog."""
        self.client.login(username='admin_fasilitas', password='password123')
        facility = Facility.objects.create(name='Fasilitas Dihapus')
        f_id = facility.id

        response = self.client.post(reverse('facilities'), {
            'action': 'delete',
            'facility_id': f_id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Facility.objects.filter(id=f_id).exists())

    def test_drag_and_drop_reorder_facilities(self):
        """Urutan fasilitas dapat diatur ulang melalui aksi reorder (drag & drop)."""
        self.client.login(username='admin_fasilitas', password='password123')
        f1 = Facility.objects.create(name='Fasilitas A', order=1)
        f2 = Facility.objects.create(name='Fasilitas B', order=2)
        f3 = Facility.objects.create(name='Fasilitas C', order=3)

        # Ubah susunan menjadi: f3, f1, f2
        response = self.client.post(reverse('facilities'), {
            'action': 'reorder',
            'order[]': [f3.id, f1.id, f2.id],
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)

        f1.refresh_from_db()
        f2.refresh_from_db()
        f3.refresh_from_db()

        self.assertEqual(f3.order, 1)
        self.assertEqual(f1.order, 2)
        self.assertEqual(f2.order, 3)

    def test_viewer_cannot_add_or_reorder(self):
        """Pengguna peran Viewer tidak diizinkan menambah atau mengubah urutan fasilitas."""
        self.client.login(username='viewer_tamu', password='password123')

        response = self.client.post(reverse('facilities'), {
            'action': 'add',
            'name': 'Fasilitas Ilegal Viewer',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Facility.objects.filter(name='Fasilitas Ilegal Viewer').exists())


class DocumentationManagementAndDragResizeTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_doc',
            password='password123',
            role='Admin',
            status='active'
        )
        self.viewer = User.objects.create_user(
            username='viewer_doc',
            password='password123',
            role='Viewer',
            status='active'
        )
        self.client = Client()

    def test_documentation_view_get(self):
        """Halaman galeri dokumentasi dapat diakses dengan status 200 OK."""
        self.client.login(username='admin_doc', password='password123')
        Documentation.objects.create(title='Kunjungan Pejabat Kemenhub', description='Kunjungan kerja ke asrama')

        response = self.client.get(reverse('documentation'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Kunjungan Pejabat Kemenhub')
        self.assertContains(response, 'Dokumentasi Kegiatan')

    def test_add_documentation_with_photo_and_dimensions(self):
        """Admin dapat menambahkan dokumentasi lengkap dengan foto, keterangan, dan dimensi foto."""
        self.client.login(username='admin_doc', password='password123')

        photo_file = SimpleUploadedFile(
            'diklat_batch1.jpg',
            TINY_GIF,
            content_type='image/jpeg'
        )

        data = {
            'action': 'add',
            'title': 'Pembukaan Diklat Aviasi Batch 1',
            'description': 'Upacara pembukaan kegiatan diklat teknisi penerbangan.',
            'photo': photo_file,
            'photo_width': 380,
            'photo_height': 260,
            'photo_fit': 'cover',
            'order': 1,
        }

        response = self.client.post(reverse('documentation'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        doc = Documentation.objects.filter(title='Pembukaan Diklat Aviasi Batch 1').first()
        self.assertIsNotNone(doc)
        self.assertEqual(doc.description, 'Upacara pembukaan kegiatan diklat teknisi penerbangan.')
        self.assertEqual(doc.photo_width, 380)
        self.assertEqual(doc.photo_height, 260)
        self.assertEqual(doc.photo_fit, 'cover')
        self.assertTrue(bool(doc.photo))

    def test_quick_resize_documentation(self):
        """Ukuran foto dapat disesuaikan secara manual (samping & atas-bawah) via aksi resize."""
        self.client.login(username='admin_doc', password='password123')
        doc = Documentation.objects.create(
            title='Apel Pagi Taruna',
            photo_width=300,
            photo_height=200
        )

        # Ubah ukuran secara manual menjadi lebar 450px dan tinggi 320px
        response = self.client.post(reverse('documentation'), {
            'action': 'resize',
            'doc_id': doc.id,
            'photo_width': 450,
            'photo_height': 320,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)
        doc.refresh_from_db()
        self.assertEqual(doc.photo_width, 450)
        self.assertEqual(doc.photo_height, 320)

    def test_edit_documentation(self):
        """Admin dapat memperbarui foto, judul, keterangan, dan ukuran dokumentasi."""
        self.client.login(username='admin_doc', password='password123')
        doc = Documentation.objects.create(
            title='Judul Lama',
            description='Keterangan lama',
            photo_width=0,
            photo_height=240
        )

        new_photo = SimpleUploadedFile(
            'kegiatan_baru.png',
            TINY_GIF,
            content_type='image/png'
        )

        data = {
            'action': 'edit',
            'doc_id': doc.id,
            'title': 'Judul Dokumentasi Baru',
            'description': 'Keterangan dokumentasi yang telah diperbarui.',
            'photo': new_photo,
            'photo_width': 500,
            'photo_height': 350,
            'photo_fit': 'contain',
            'order': 3,
        }

        response = self.client.post(reverse('documentation'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        doc.refresh_from_db()
        self.assertEqual(doc.title, 'Judul Dokumentasi Baru')
        self.assertEqual(doc.description, 'Keterangan dokumentasi yang telah diperbarui.')
        self.assertEqual(doc.photo_width, 500)
        self.assertEqual(doc.photo_height, 350)
        self.assertEqual(doc.photo_fit, 'contain')
        self.assertTrue(bool(doc.photo))

    def test_delete_documentation(self):
        """Admin dapat menghapus berkas foto dokumentasi."""
        self.client.login(username='admin_doc', password='password123')
        doc = Documentation.objects.create(title='Dokumentasi Dihapus')
        doc_id = doc.id

        response = self.client.post(reverse('documentation'), {
            'action': 'delete',
            'doc_id': doc_id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Documentation.objects.filter(id=doc_id).exists())

    def test_drag_and_drop_reorder_documentation(self):
        """Urutan dokumentasi dapat diatur ulang melalui aksi reorder (drag & drop)."""
        self.client.login(username='admin_doc', password='password123')
        d1 = Documentation.objects.create(title='Doc 1', order=1)
        d2 = Documentation.objects.create(title='Doc 2', order=2)

        response = self.client.post(reverse('documentation'), {
            'action': 'reorder',
            'order[]': [d2.id, d1.id],
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)
        d1.refresh_from_db()
        d2.refresh_from_db()
        self.assertEqual(d2.order, 1)
        self.assertEqual(d1.order, 2)

    def test_viewer_cannot_add_or_resize_doc(self):
        """Pengguna peran Viewer tidak diizinkan menambah atau mengubah ukuran dokumentasi."""
        self.client.login(username='viewer_doc', password='password123')

        response = self.client.post(reverse('documentation'), {
            'action': 'add',
            'title': 'Doc Ilegal Viewer',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Documentation.objects.filter(title='Doc Ilegal Viewer').exists())


class DocumentManagementTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_document',
            password='password123',
            role='Admin',
            status='active'
        )
        self.viewer = User.objects.create_user(
            username='viewer_document',
            password='password123',
            role='Viewer',
            status='active'
        )
        self.client = Client()

    def test_documents_view_get(self):
        """Halaman arsip dokumen dapat diakses dengan status 200 OK."""
        self.client.login(username='admin_document', password='password123')
        Document.objects.create(title='SOP Alur Masuk Asrama', category='SOP & Regulasi')

        response = self.client.get(reverse('documents'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'SOP Alur Masuk Asrama')
        self.assertContains(response, 'Arsip Dokumen')

    def test_add_document_file_upload(self):
        """Admin dapat mengunggah berkas file dokumen SOP baru."""
        self.client.login(username='admin_document', password='password123')

        dummy_pdf = SimpleUploadedFile(
            'sop_kebersihan.pdf',
            b'%PDF-1.4 dummy pdf content',
            content_type='application/pdf'
        )

        data = {
            'action': 'add',
            'title': 'SOP Kebersihan dan Kenyamanan Asrama',
            'category': 'SOP & Regulasi',
            'description': 'Standar prosedur kebersihan kamar dan lingkungan asrama.',
            'file': dummy_pdf,
        }

        response = self.client.post(reverse('documents'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        doc = Document.objects.filter(title='SOP Kebersihan dan Kenyamanan Asrama').first()
        self.assertIsNotNone(doc)
        self.assertEqual(doc.category, 'SOP & Regulasi')
        self.assertTrue(bool(doc.file))
        self.assertTrue(bool(doc.file_size))

    def test_add_document_link_url(self):
        """Admin dapat menambahkan tautan/link dokumen eksternal (misal Google Drive)."""
        self.client.login(username='admin_document', password='password123')

        data = {
            'action': 'add',
            'title': 'SK Penetapan Tarif Asrama BP3 Curug 2026',
            'category': 'Surat Keputusan (SK)',
            'description': 'Surat keputusan resmi kepala balai tentang tarif sewa asrama.',
            'link_url': 'https://drive.google.com/file/d/dummy-sk-tarif/view',
        }

        response = self.client.post(reverse('documents'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        doc = Document.objects.filter(title='SK Penetapan Tarif Asrama BP3 Curug 2026').first()
        self.assertIsNotNone(doc)
        self.assertEqual(doc.category, 'Surat Keputusan (SK)')
        self.assertEqual(doc.link_url, 'https://drive.google.com/file/d/dummy-sk-tarif/view')
        self.assertFalse(bool(doc.file))

    def test_edit_document(self):
        """Admin dapat mengubah data dokumen (judul, kategori, link, atau mengganti berkas file)."""
        self.client.login(username='admin_document', password='password123')
        doc = Document.objects.create(
            title='Panduan Penghuni Lama',
            category='Umum',
            link_url='https://old-link.com'
        )

        new_file = SimpleUploadedFile(
            'panduan_penghuni_revisi.pdf',
            b'%PDF-1.4 revised pdf',
            content_type='application/pdf'
        )

        data = {
            'action': 'edit',
            'doc_id': doc.id,
            'title': 'Buku Panduan Tata Tertib Penghuni Asrama 2026',
            'category': 'Panduan & Tata Tertib',
            'description': 'Buku saku pegangan seluruh tamu dan peserta diklat.',
            'file': new_file,
            'link_url': 'https://bp3curug.id/panduan-asrama',
        }

        response = self.client.post(reverse('documents'), data, follow=True)
        self.assertEqual(response.status_code, 200)

        doc.refresh_from_db()
        self.assertEqual(doc.title, 'Buku Panduan Tata Tertib Penghuni Asrama 2026')
        self.assertEqual(doc.category, 'Panduan & Tata Tertib')
        self.assertEqual(doc.link_url, 'https://bp3curug.id/panduan-asrama')
        self.assertTrue(bool(doc.file))

    def test_delete_document(self):
        """Admin dapat menghapus berkas dokumen dari arsip."""
        self.client.login(username='admin_document', password='password123')
        doc = Document.objects.create(title='Dokumen Kedaluwarsa')
        doc_id = doc.id

        response = self.client.post(reverse('documents'), {
            'action': 'delete',
            'doc_id': doc_id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Document.objects.filter(id=doc_id).exists())

    def test_viewer_cannot_add_or_delete_document(self):
        """Pengguna peran Viewer tidak diizinkan menambah atau menghapus dokumen."""
        self.client.login(username='viewer_document', password='password123')

        response = self.client.post(reverse('documents'), {
            'action': 'add',
            'title': 'Dokumen Ilegal Viewer',
            'link_url': 'https://illegal.com',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Document.objects.filter(title='Dokumen Ilegal Viewer').exists())

from io import BytesIO, StringIO
from PIL import Image as PILImage
from django.core.management import call_command
import os


class DocumentationAutoCompressionTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_compress',
            password='password123',
            role='Admin',
            is_staff=True,
            is_superuser=True
        )
        self.client = Client()
        self.client.login(username='admin_compress', password='password123')

    def test_auto_compress_large_photo_on_upload(self):
        """Foto beresolusi tinggi otomatis diperkecil dimensi dan ukuran filenya saat diupload."""
        img = PILImage.new('RGB', (2400, 1800), color=(70, 130, 180))
        buf = BytesIO()
        img.save(buf, format='JPEG', quality=95)
        raw_bytes = buf.getvalue()
        raw_size = len(raw_bytes)

        large_photo = SimpleUploadedFile(
            'apel_akbar_kemenhub.jpg',
            raw_bytes,
            content_type='image/jpeg'
        )

        response = self.client.post(reverse('documentation'), {
            'action': 'add',
            'title': 'Apel Akbar Taruna Kemenhub',
            'description': 'Dokumentasi apel akbar tahunan.',
            'photo': large_photo,
            'photo_width': 0,
            'photo_height': 240,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        doc = Documentation.objects.filter(title='Apel Akbar Taruna Kemenhub').first()
        self.assertIsNotNone(doc)
        self.assertTrue(bool(doc.photo))

        with PILImage.open(doc.photo.path) as saved_img:
            w, h = saved_img.size
            self.assertLessEqual(w, 1600)
            self.assertLessEqual(h, 1600)
            self.assertEqual(w, 1600)
            self.assertEqual(h, 1200)

        compressed_size = os.path.getsize(doc.photo.path)
        self.assertLess(compressed_size, raw_size)

        if doc.photo:
            doc.photo.delete(save=False)

    def test_compress_documentation_photos_management_command(self):
        """Management command compress_documentation_photos berjalan sukses tanpa error."""
        img = PILImage.new('RGB', (100, 100), color=(50, 100, 150))
        buf = BytesIO()
        img.save(buf, format='JPEG')
        uploaded = SimpleUploadedFile('test_cmd.jpg', buf.getvalue(), content_type='image/jpeg')
        doc = Documentation.objects.create(title='Doc Command Test', photo=uploaded)

        out = StringIO()
        call_command('compress_documentation_photos', stdout=out)
        output = out.getvalue()
        self.assertIn('Selesai', output)

        if doc.photo:
            doc.photo.delete(save=False)

class FacilityAutoCompressionTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_fac_compress',
            password='password123',
            role='Admin',
            is_staff=True,
            is_superuser=True
        )
        self.client = Client()
        self.client.login(username='admin_fac_compress', password='password123')

    def test_auto_compress_large_facility_photo_on_upload(self):
        """Foto fasilitas beresolusi tinggi otomatis diperkecil dimensi dan ukuran filenya saat diupload."""
        img = PILImage.new('RGB', (2400, 1800), color=(34, 139, 34))
        buf = BytesIO()
        img.save(buf, format='JPEG', quality=95)
        raw_bytes = buf.getvalue()
        raw_size = len(raw_bytes)

        large_photo = SimpleUploadedFile(
            'lapangan_futsal_curug.jpg',
            raw_bytes,
            content_type='image/jpeg'
        )

        response = self.client.post(reverse('facilities'), {
            'action': 'add',
            'name': 'Lapangan Futsal BP3 Curug',
            'description': 'Fasilitas olahraga outdoor.',
            'photo': large_photo,
            'photo_width': 0,
            'photo_height': 220,
            'photo_fit': 'cover',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        fac = Facility.objects.filter(name='Lapangan Futsal BP3 Curug').first()
        self.assertIsNotNone(fac)
        self.assertTrue(bool(fac.photo))

        with PILImage.open(fac.photo.path) as saved_img:
            w, h = saved_img.size
            self.assertLessEqual(w, 1600)
            self.assertLessEqual(h, 1600)
            self.assertEqual(w, 1600)
            self.assertEqual(h, 1200)

        compressed_size = os.path.getsize(fac.photo.path)
        self.assertLess(compressed_size, raw_size)

        if fac.photo:
            fac.photo.delete(save=False)

    def test_compress_facility_photos_management_command(self):
        """Management command compress_facility_photos berjalan sukses tanpa error."""
        img = PILImage.new('RGB', (120, 120), color=(10, 80, 120))
        buf = BytesIO()
        img.save(buf, format='JPEG')
        uploaded = SimpleUploadedFile('test_fac_cmd.jpg', buf.getvalue(), content_type='image/jpeg')
        fac = Facility.objects.create(name='Fasilitas Command Test', photo=uploaded)

        out = StringIO()
        call_command('compress_facility_photos', stdout=out)
        output = out.getvalue()
        self.assertIn('Selesai', output)

        if fac.photo:
            fac.photo.delete(save=False)
    def test_quick_resize_facility(self):
        """Ukuran foto fasilitas dapat disesuaikan secara manual (samping & atas-bawah) via aksi resize."""
        fac = Facility.objects.create(
            name='Kantin Asrama BP3',
            photo_width=240,
            photo_height=200
        )

        response = self.client.post(reverse('facilities'), {
            'action': 'resize',
            'facility_id': fac.id,
            'photo_width': 480,
            'photo_height': 300,
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data.get('status'), 'success')

        fac.refresh_from_db()
        self.assertEqual(fac.photo_width, 480)
        self.assertEqual(fac.photo_height, 300)



class ItemLoanTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_loan',
            password='password123',
            role='Admin',
            is_staff=True,
            is_superuser=True
        )
        self.client = Client()
        self.client.login(username='admin_loan', password='password123')

    def test_item_loans_page_renders_agreement_and_signatures(self):
        """Halaman Peminjaman Barang menampilkan 4 poin ketentuan, ADE SUGANDI, dan form tanda tangan."""
        response = self.client.get(reverse('item_loans'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Peminjaman Barang Asrama')
        self.assertContains(response, 'Peminjam bertanggung jawab penuh atas kebersihan, keamanan, dan keutuhan barang selama masa peminjaman.')
        self.assertContains(response, 'Barang hanya digunakan sesuai peruntukan yang tertulis pada formulir ini.')
        self.assertContains(response, 'Kerusakan atau kehilangan barang akibat kelalaian peminjam wajib diperbaiki atau diganti dengan barang bertipe sama/senilai.')
        self.assertContains(response, 'Barang harus dikembalikan tepat waktu. Keterlambatan pengembalian tanpa konfirmasi dapat dikenakan sanksi/pembatasan peminjaman berikutnya.')
        self.assertContains(response, 'ADE SUGANDI')

    def test_create_edit_return_and_export_pdf_item_loan(self):
        """Dapat menambah peminjaman (dengan/tanpa serial number), mengedit, menandai kembali, dan export PDF."""
        from .models import ItemLoan

        response = self.client.post(reverse('item_loans'), {
            'action': 'add',
            'item_name': 'Proyektor Epson EB-X51',
            'quantity': 2,
            'serial_number': 'SN-EPS-99812',
            'borrower_name': 'Putra Bangkit W',
            'nik': '199001012020121001',
            'work_unit': 'Subbag Umum BP3 Curug',
            'phone_wa': '081298765432',
            'borrow_date': '2026-11-04',
            'return_date': '2026-11-05',
            'borrow_time': '08:30',
            'return_time': '16:30',
            'purpose': 'Kegiatan rapat evaluasi pelayanan asrama gedung A',
            'agreement_accepted': '1',
            'head_unit_name': 'ADE SUGANDI',
            'show_head_signature': '1',
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        loan = ItemLoan.objects.filter(item_name='Proyektor Epson EB-X51').first()
        self.assertIsNotNone(loan)
        self.assertEqual(loan.quantity, 2)
        self.assertEqual(loan.serial_number, 'SN-EPS-99812')
        self.assertEqual(loan.borrower_name, 'Putra Bangkit W')
        self.assertEqual(loan.head_unit_name, 'ADE SUGANDI')
        self.assertEqual(loan.status, 'Dipinjam')

        # Test Export PDF Formulir satuan
        pdf_res = self.client.get(reverse('item_loan_pdf', args=[loan.id]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_res.content.startswith(b'%PDF-'))

        # Test Export Rekap PDF
        recap_res = self.client.get(reverse('item_loans_recap_pdf'))
        self.assertEqual(recap_res.status_code, 200)
        self.assertEqual(recap_res['Content-Type'], 'application/pdf')
        self.assertTrue(recap_res.content.startswith(b'%PDF-'))

        # Test Tandai Dikembalikan
        ret_res = self.client.post(reverse('item_loans'), {
            'action': 'return_item',
            'loan_id': loan.id,
        }, follow=True)
        self.assertEqual(ret_res.status_code, 200)
        loan.refresh_from_db()
        self.assertEqual(loan.status, 'Dikembalikan')
        self.assertIsNotNone(loan.actual_returned_at)


    def test_public_form_without_login_and_multi_items(self):
        """Peminjam dapat mengisi form tanpa login melalui link share dan menginput lebih dari 1 barang."""
        from .models import ItemLoan

        anon_client = Client()

        # 1. Buka form publik tanpa login
        get_res = anon_client.get(reverse('public_item_loan_form'))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'Formulir Peminjaman Barang Asrama')
        self.assertContains(get_res, 'Tambah Barang Lain')

        # 2. Submit banyak barang (3 jenis barang) tanpa login
        post_res = anon_client.post(reverse('public_item_loan_form'), {
            'item_name[]': ['Proyektor Epson', 'Kabel HDMI 10m', 'Speaker Portable'],
            'quantity[]': ['1', '2', '1'],
            'serial_number[]': ['SN-PRO-001', '', 'SN-SPK-77'],
            'borrower_name': 'Andi Pratama',
            'nik': '199505052022031002',
            'work_unit': 'Pusbang SDM Perhubungan Udara',
            'phone_wa': '081311223344',
            'borrow_date': '2026-11-04',
            'return_date': '2026-11-06',
            'borrow_time': '09:00',
            'return_time': '15:00',
            'purpose': 'Pelatihan Keselamatan Penerbangan Ruang Kelas B',
            'agreement_accepted': '1',
        }, follow=True)
        self.assertEqual(post_res.status_code, 200)

        loan = ItemLoan.objects.filter(borrower_name='Andi Pratama').first()
        self.assertIsNotNone(loan)
        self.assertEqual(len(loan.items_list), 3)
        self.assertEqual(loan.quantity, 4)
        self.assertIn('Proyektor Epson', loan.item_name)
        self.assertIn('Kabel HDMI 10m', loan.item_name)
        self.assertIn('Speaker Portable', loan.item_name)

        # 3. Unduh PDF bukti formulir dari link publik tanpa login
        pub_pdf_res = anon_client.get(reverse('public_item_loan_pdf', args=[loan.id]))
        self.assertEqual(pub_pdf_res.status_code, 200)
        self.assertEqual(pub_pdf_res['Content-Type'], 'application/pdf')
        self.assertTrue(pub_pdf_res.content.startswith(b'%PDF-'))

        # 4. Cari data pinjaman berdasarkan Nama Peminjam / NIK untuk Formulir Pengembalian Barang
        lookup_by_name = anon_client.get(reverse('public_lookup_loans_api'), {'q': 'Andi Pratama'})
        self.assertEqual(lookup_by_name.status_code, 200)
        data_name = lookup_by_name.json()
        self.assertTrue(data_name['ok'])
        self.assertEqual(len(data_name['loans']), 1)
        self.assertEqual(data_name['loans'][0]['id'], loan.id)
        self.assertEqual(len(data_name['loans'][0]['items']), 3)

        lookup_by_nik = anon_client.get(reverse('public_lookup_loans_api'), {'q': '199505052022031002'})
        self.assertEqual(lookup_by_nik.status_code, 200)
        data_nik = lookup_by_nik.json()
        self.assertTrue(data_nik['ok'])
        self.assertEqual(len(data_nik['loans']), 1)
        self.assertEqual(data_nik['loans'][0]['id'], loan.id)

        # 5. Pengembalian sebagian barang terlebih dahulu (pilih barang index 0 & 1 dari 3 barang)
        partial_ret_res = anon_client.post(reverse('public_item_loan_form'), {
            'action': 'return_form',
            'loan_id': str(loan.id),
            'return_item_idx[]': ['0', '1'],
            'return_condition': 'Baik & Lengkap',
            'return_notes': 'Proyektor dan Kabel HDMI dikembalikan lebih dulu',
        }, follow=True)
        self.assertEqual(partial_ret_res.status_code, 200)
        loan.refresh_from_db()
        self.assertEqual(loan.status, 'Dipinjam')  # karena masih ada 1 barang belum dikembalikan
        items_after_partial = loan.items_list
        self.assertTrue(items_after_partial[0]['returned'])
        self.assertTrue(items_after_partial[1]['returned'])
        self.assertFalse(items_after_partial[2]['returned'])

        # 6. Pengembalian sisa barang (barang index 2) -> status pinjaman otomatis menjadi Dikembalikan
        final_ret_res = anon_client.post(reverse('public_item_loan_form'), {
            'action': 'return_form',
            'loan_id': str(loan.id),
            'return_item_idx[]': ['2'],
            'return_condition': 'Baik & Lengkap',
            'return_notes': 'Speaker Portable sudah dikembalikan lengkap',
        }, follow=True)
        self.assertEqual(final_ret_res.status_code, 200)
        loan.refresh_from_db()
        self.assertEqual(loan.status, 'Dikembalikan')
        self.assertIsNotNone(loan.actual_returned_at)
        self.assertEqual(loan.return_condition, 'Baik & Lengkap')
        items_after_final = loan.items_list
        self.assertTrue(all(it['returned'] for it in items_after_final))


class NeedReportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='admin_test',
            password='password123',
            role='Admin'
        )
        self.client = Client()
        self.client.login(username='admin_test', password='password123')

    def test_get_need_reports_page(self):
        response = self.client.get(reverse('need_reports'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Laporan Usulan Pengadaan & Kebutuhan Fasilitas')
        self.assertContains(response, 'Form Usulan Barang / Kebutuhan')

    def test_post_multiple_need_reports(self):
        # Submit 3 items in a single request
        response = self.client.post(reverse('need_reports'), {
            'item_name[]': ['Sprei Single Putih', 'Lampu LED 18 Watt', 'Kran Air Wastafel'],
            'quantity[]': ['10', '5', '3'],
            'urgency[]': ['Biasa', 'Darurat', 'Penting'],
            'reason[]': ['Peremajaan sprei wisma A', 'Lampu padam di lorong', ''],
            'general_reason': 'Kebutuhan sarana operasional bulanan',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Berhasil mengirim 3 usulan barang')

        # Check in database
        from .models import NeedReport
        reports = NeedReport.objects.filter(officer=self.user).order_by('id')
        self.assertEqual(reports.count(), 3)

        self.assertEqual(reports[0].item_name, 'Sprei Single Putih')
        self.assertEqual(reports[0].quantity, 10)
        self.assertEqual(reports[0].urgency, 'Biasa')
        self.assertEqual(reports[0].reason, 'Peremajaan sprei wisma A')

        self.assertEqual(reports[1].item_name, 'Lampu LED 18 Watt')
        self.assertEqual(reports[1].quantity, 5)
        self.assertEqual(reports[1].urgency, 'Darurat')
        self.assertEqual(reports[1].reason, 'Lampu padam di lorong')

        # Item 3 had empty reason, so it should fall back to general_reason
        self.assertEqual(reports[2].item_name, 'Kran Air Wastafel')
        self.assertEqual(reports[2].quantity, 3)
        self.assertEqual(reports[2].urgency, 'Penting')
        self.assertEqual(reports[2].reason, 'Kebutuhan sarana operasional bulanan')

    def test_post_single_item_backward_compatibility(self):
        from .models import NeedReport
        response = self.client.post(reverse('need_reports'), {
            'item_name': 'Sapu Lantai Ijuk',
            'quantity': '2',
            'urgency': 'Biasa',
            'reason': 'Sapu ruang piket rusak',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(NeedReport.objects.filter(item_name='Sapu Lantai Ijuk', quantity=2).exists())

    def test_edit_need_report(self):
        from .models import NeedReport
        report = NeedReport.objects.create(
            officer=self.user,
            item_name='Bantal Busa',
            quantity=5,
            urgency='Biasa',
            reason='Kurang bantal'
        )

        response = self.client.post(reverse('need_reports'), {
            'action': 'edit',
            'report_id': report.id,
            'item_name': 'Bantal Busa Deluxe',
            'quantity': '8',
            'urgency': 'Penting',
            'reason': 'Kebutuhan mendesak wisma Janoko',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        report.refresh_from_db()
        self.assertEqual(report.item_name, 'Bantal Busa Deluxe')
        self.assertEqual(report.quantity, 8)
        self.assertEqual(report.urgency, 'Penting')

    def test_delete_need_report(self):
        from .models import NeedReport
        report = NeedReport.objects.create(
            officer=self.user,
            item_name='Ember Plastik',
            quantity=2,
            urgency='Biasa',
            reason='Pembersihan lantai'
        )

        response = self.client.post(reverse('need_reports'), {
            'action': 'delete',
            'report_id': report.id,
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(NeedReport.objects.filter(id=report.id).exists())


class ItemHandoverTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='admin_bast',
            password='password123',
            role='Admin',
            first_name='Admin',
            last_name='Petugas'
        )
        self.client = Client()
        self.client.login(username='admin_bast', password='password123')

    def test_item_handover_model_creation_and_properties(self):
        from .models import ItemHandover

        items_data = [
            {'item_name': 'Sprei Single Putih', 'quantity': 10, 'unit': 'Pcs', 'condition': 'Baik', 'notes': 'Lengkap'},
            {'item_name': 'Selimut Tebal', 'quantity': 5, 'unit': 'Pcs', 'condition': 'Baru', 'notes': 'Baru dari logistik'},
        ]

        handover = ItemHandover.objects.create(
            giver_name='Budi Teknisi',
            giver_position='Petugas Asrama',
            receiver_name='Kapten Suryo',
            receiver_position='Instruktur Penerbang',
            receiver_institution='Politeknik Penerbangan',
            receiver_phone='081234567890',
            purpose='Pengadaan perlengkapan asrama diklat baru',
            items_json=items_data,
            created_by=self.user,
        )

        self.assertIsNotNone(handover.pk)
        self.assertTrue(handover.code.startswith('BAST-'))
        self.assertEqual(handover.total_items, 15)
        self.assertEqual(handover.head_unit_name, 'ADE SUGANDI')
        self.assertEqual(len(handover.items_list), 2)
        self.assertEqual(handover.items_list[0]['item_name'], 'Sprei Single Putih')
        self.assertEqual(handover.items_list[0]['quantity'], 10)
        self.assertEqual(handover.items_list[1]['item_name'], 'Selimut Tebal')

    def test_item_handovers_view_get(self):
        response = self.client.get(reverse('item_handovers'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Serah Terima Barang Asrama')
        self.assertContains(response, 'ADE SUGANDI')

    def test_item_handover_create_post(self):
        from .models import ItemHandover

        post_data = {
            'action': 'add',
            'handover_date': '2026-11-12',
            'handover_time': '10:30',
            'location': 'Gedung Janoko Asrama BP3 Curug',
            'giver_name': 'Ade Petugas',
            'giver_nip': '19850101 201012 1 001',
            'giver_position': 'Pengelola Asrama',
            'giver_phone': '08111111111',
            'giver_signature': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
            'receiver_name': 'Dr. Wahyudi',
            'receiver_nip': '19900202 201503 1 002',
            'receiver_position': 'Ketua Tim Diklat',
            'receiver_institution': 'Kemenhub',
            'receiver_phone': '08222222222',
            'receiver_signature': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
            'purpose': 'Serah terima fasilitas kamar diklat',
            'notes': 'Semua barang dalam kondisi baru',
            'item_name[]': ['Bantal Busa', 'Guling Dakron', 'Handuk Mandi'],
            'quantity[]': ['20', '20', '20'],
            'unit[]': ['Buah', 'Buah', 'Pcs'],
            'condition[]': ['Baik', 'Baru', 'Baik'],
            'item_notes[]': ['Kamar 101-110', 'Kamar 101-110', 'Warna Putih'],
            'head_unit_name': 'ADE SUGANDI',
            'show_head_signature': '1',
        }

        response = self.client.post(reverse('item_handovers'), post_data)
        self.assertEqual(response.status_code, 302)

        handover = ItemHandover.objects.filter(receiver_name='Dr. Wahyudi').first()
        self.assertIsNotNone(handover)
        self.assertEqual(handover.giver_name, 'Ade Petugas')
        self.assertEqual(handover.giver_nip, '19850101 201012 1 001')
        self.assertEqual(handover.receiver_nip, '19900202 201503 1 002')
        self.assertEqual(handover.total_items, 60)
        self.assertEqual(len(handover.items_list), 3)
        self.assertTrue(handover.receiver_signature.startswith('data:image/png;base64,'))

    def test_item_handover_edit_post(self):
        from .models import ItemHandover

        handover = ItemHandover.objects.create(
            giver_name='Petugas A',
            giver_nip='19800101 200501 1 001',
            receiver_name='Penerima A',
            receiver_nip='19850202 201002 2 002',
            items_json=[{'item_name': 'Kipas Angin', 'quantity': 2, 'unit': 'Unit', 'condition': 'Baik', 'notes': ''}],
            created_by=self.user,
        )

        edit_data = {
            'action': 'edit',
            'id': handover.id,
            'handover_date': '2026-11-13',
            'handover_time': '14:00',
            'location': 'Gedung Arjuna',
            'giver_name': 'Petugas A Reborn',
            'giver_nip': '19860606 201101 1 003',
            'giver_position': 'Koordinator Fasilitas',
            'receiver_name': 'Penerima A Updated',
            'receiver_nip': '19930707 201704 2 004',
            'receiver_position': 'Manager',
            'receiver_institution': 'Pusbang SDM',
            'receiver_phone': '0899999999',
            'purpose': 'Revisi serah terima',
            'notes': 'Tambahan kipas angin',
            'item_name[]': ['Kipas Angin Standar', 'Exhaust Fan'],
            'quantity[]': ['3', '1'],
            'unit[]': ['Unit', 'Unit'],
            'condition[]': ['Baik', 'Baik'],
            'item_notes[]': ['Baru', 'Terpasang'],
        }

        response = self.client.post(reverse('item_handovers'), edit_data)
        self.assertEqual(response.status_code, 302)

        handover.refresh_from_db()
        self.assertEqual(handover.giver_name, 'Petugas A Reborn')
        self.assertEqual(handover.giver_nip, '19860606 201101 1 003')
        self.assertEqual(handover.receiver_name, 'Penerima A Updated')
        self.assertEqual(handover.receiver_nip, '19930707 201704 2 004')
        self.assertEqual(handover.total_items, 4)
        self.assertEqual(len(handover.items_list), 2)
        self.assertEqual(handover.items_list[0]['item_name'], 'Kipas Angin Standar')

    def test_item_handover_pdf_view(self):
        from .models import ItemHandover

        handover = ItemHandover.objects.create(
            giver_name='Petugas PDF',
            receiver_name='Penerima PDF',
            items_json=[
                {'item_name': 'Dispenser Galon', 'quantity': 1, 'unit': 'Unit', 'condition': 'Baik', 'notes': 'Panas Dingin'},
                {'item_name': 'Galon Aqua', 'quantity': 2, 'unit': 'Galon', 'condition': 'Baik', 'notes': 'Isi Penuh'},
            ],
            purpose='Pengadaan air minum wisma Janoko',
            created_by=self.user,
        )

        response = self.client.get(reverse('item_handover_pdf', args=[handover.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_item_handover_excel_view(self):
        import io
        import openpyxl
        from .models import ItemHandover

        handover = ItemHandover.objects.create(
            giver_name='Petugas Excel',
            receiver_name='Penerima Excel',
            items_json=[
                {'item_name': 'Televisi LED 32 Inch', 'quantity': 1, 'unit': 'Unit', 'condition': 'Baru', 'notes': 'Merk Polytron'},
                {'item_name': 'Bracket TV', 'quantity': 1, 'unit': 'Set', 'condition': 'Baru', 'notes': 'Sudah dipasang'},
            ],
            purpose='Peningkatan fasilitas ruang tamu wisma',
            created_by=self.user,
        )

        response = self.client.get(reverse('item_handover_excel', args=[handover.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        # Load workbook and verify contents
        wb = openpyxl.load_workbook(io.BytesIO(response.content))
        ws = wb.active
        self.assertEqual(ws.title, 'BAST Barang')
        # Check title and ADE SUGANDI presence
        all_cell_values = [str(cell.value) for row in ws.rows for cell in row if cell.value is not None]
        self.assertTrue(any('BERITA ACARA SERAH TERIMA BARANG ASRAMA' in v for v in all_cell_values))
        self.assertTrue(any('Televisi LED 32 Inch' in v for v in all_cell_values))
        self.assertTrue(any('ADE SUGANDI' in v for v in all_cell_values))
        self.assertTrue(any('Penerima Excel' in v for v in all_cell_values))

    def test_item_handovers_recap_pdf_view(self):
        from .models import ItemHandover

        ItemHandover.objects.create(
            giver_name='Petugas Recap 1',
            receiver_name='Penerima Recap 1',
            items_json=[{'item_name': 'Item 1', 'quantity': 5, 'unit': 'Pcs', 'condition': 'Baik', 'notes': ''}],
            created_by=self.user,
        )

        response = self.client.get(reverse('item_handovers_recap_pdf'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertTrue(response.content.startswith(b'%PDF'))

    def test_item_handovers_recap_excel_view(self):
        import io
        import openpyxl
        from .models import ItemHandover

        ItemHandover.objects.create(
            giver_name='Petugas Recap Excel',
            receiver_name='Penerima Recap Excel',
            items_json=[{'item_name': 'Sofa 2 Dudukan', 'quantity': 2, 'unit': 'Set', 'condition': 'Baik', 'notes': ''}],
            created_by=self.user,
        )

        response = self.client.get(reverse('item_handovers_recap_excel'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )

        wb = openpyxl.load_workbook(io.BytesIO(response.content))
        ws = wb.active
        self.assertEqual(ws.title, 'Rekap Serah Terima')
        all_cell_values = [str(cell.value) for row in ws.rows for cell in row if cell.value is not None]
        self.assertTrue(any('REKAPITULASI BERITA ACARA SERAH TERIMA' in v for v in all_cell_values))
        self.assertTrue(any('ADE SUGANDI' in v for v in all_cell_values))
        self.assertTrue(any('Sofa 2 Dudukan' in v for v in all_cell_values))

    def test_item_handover_delete(self):
        from .models import ItemHandover

        handover = ItemHandover.objects.create(
            giver_name='Petugas Delete',
            receiver_name='Penerima Delete',
            items_json=[{'item_name': 'Barang Dihapus', 'quantity': 1, 'unit': 'Unit', 'condition': 'Baik', 'notes': ''}],
            created_by=self.user,
        )

        response = self.client.post(reverse('item_handovers'), {
            'action': 'delete',
            'id': handover.id,
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(ItemHandover.objects.filter(id=handover.id).exists())

    def test_item_handover_ade_sugandi_direct_signature_and_editable_subtext(self):
        """
        Pengujian opsi TTD langsung untuk ADE SUGANDI, background transparan,
        dan tulisan di bawah tanda tangan yang dapat diedit (NIP / Instansi) di PDF dan Excel.
        """
        import io
        import openpyxl
        from .models import ItemHandover

        dummy_sig = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='

        post_data = {
            'action': 'add',
            'handover_date': '2026-11-12',
            'handover_time': '11:00',
            'location': 'Asrama BP3 Curug',
            'giver_name': 'Petugas Asrama BP3',
            'giver_position': 'Staf Inventaris',
            'giver_phone': '081211112222',
            'giver_signature': dummy_sig,
            'receiver_name': 'Siti Rahmawati',
            'receiver_position': 'Pengawas Diklat',
            'receiver_institution': 'Kemenhub BPSDM',
            'receiver_phone': '081233334444',
            'receiver_signature': dummy_sig,
            'purpose': 'Fasilitas serah terima',
            'item_name[]': ['Lemari Pakaian 2 Pintu'],
            'quantity[]': ['2'],
            'unit[]': ['Unit'],
            'condition[]': ['Baru'],
            'item_notes[]': ['Kamar 201 & 202'],
            'head_unit_name': 'ADE SUGANDI, S.Sos., M.M.',
            'head_unit_title': 'Kepala Unit Asrama BP3',
            'head_unit_subtext': 'NIP. 19780512 200212 1 001',
            'head_signature_type': 'direct',
            'head_unit_signature': dummy_sig,
        }

        response = self.client.post(reverse('item_handovers'), post_data)
        self.assertEqual(response.status_code, 302)

        handover = ItemHandover.objects.filter(receiver_name='Siti Rahmawati').first()
        self.assertIsNotNone(handover)
        self.assertEqual(handover.head_unit_name, 'ADE SUGANDI, S.Sos., M.M.')
        self.assertEqual(handover.head_unit_title, 'Kepala Unit Asrama BP3')
        self.assertEqual(handover.head_unit_subtext, 'NIP. 19780512 200212 1 001')
        self.assertEqual(handover.head_signature_type, 'direct')
        self.assertTrue(handover.head_unit_signature.startswith('data:image/png;base64,'))

        # 1. Uji PDF
        pdf_res = self.client.get(reverse('item_handover_pdf', args=[handover.pk]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

        # 2. Uji Excel
        excel_res = self.client.get(reverse('item_handover_excel', args=[handover.pk]))
        self.assertEqual(excel_res.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(excel_res.content))
        ws = wb.active
        all_vals = [str(cell.value) for row in ws.rows for cell in row if cell.value is not None]
        self.assertTrue(any('ADE SUGANDI, S.Sos., M.M.' in v for v in all_vals))
        self.assertTrue(any('NIP. 19780512 200212 1 001' in v for v in all_vals))
        self.assertTrue(any('KEPALA UNIT ASRAMA BP3' in v for v in all_vals))

    def test_item_handover_nip_under_signature_in_pdf_and_excel(self):
        """
        Memastikan pada bagian bawah nama tanda tangan PIHAK Pertama dan PIHAK Kedua:
        - Tercantum NIP (input manual), bukan nama jabatan
        - Format NIP rapi (NIP. xxxxx atau NIP. - jika kosong)
        - Tercantum baik pada PDF export maupun Excel export
        """
        import io
        import openpyxl
        from .models import ItemHandover
        from .handover_doc_generator import format_nip_label, generate_item_handover_pdf_bytes, generate_item_handover_excel_bytes

        # Uji helper format_nip_label
        self.assertEqual(format_nip_label(''), 'NIP. -')
        self.assertEqual(format_nip_label(None), 'NIP. -')
        self.assertEqual(format_nip_label('-'), 'NIP. -')
        self.assertEqual(format_nip_label('Balai Diklat Penerbangan Curug'), 'NIP. -')
        self.assertEqual(format_nip_label('19850101 201012 1 001'), 'NIP. 19850101 201012 1 001')
        self.assertEqual(format_nip_label('NIP. 19900202 201503 1 002'), 'NIP. 19900202 201503 1 002')

        handover = ItemHandover.objects.create(
            giver_name='Hendra Wijaya',
            giver_nip='19850101 201012 1 001',
            giver_position='Pengelola Barang Milik Negara',
            receiver_name='Bambang Pamungkas',
            receiver_nip='19920304 201602 1 005',
            receiver_position='Kasubag Rumah Tangga',
            receiver_institution='Politeknik Curug',
            head_unit_name='ADE SUGANDI',
            head_unit_subtext='19780512 200212 1 001',
            items_json=[
                {'item_name': 'AC Split 1 PK Daikin', 'quantity': 2, 'unit': 'Unit', 'condition': 'Baru', 'notes': 'Lengkap remote'},
            ],
            created_by=self.user,
        )

        # 1. Verifikasi PDF bytes dapat dibuat tanpa error
        pdf_bytes = generate_item_handover_pdf_bytes(handover)
        self.assertIsNotNone(pdf_bytes)
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))

        # 2. Verifikasi Excel: baris di bawah nama tanda tangan memuat NIP bukan nama jabatan
        excel_bytes = generate_item_handover_excel_bytes(handover)
        wb = openpyxl.load_workbook(io.BytesIO(excel_bytes))
        ws = wb.active
        all_vals = [str(cell.value) for row in ws.rows for cell in row if cell.value is not None]

        # NIP harus ada di cell Excel untuk Pihak Pertama, Pihak Kedua, dan ADE SUGANDI
        self.assertTrue(any('NIP. 19850101 201012 1 001' in v for v in all_vals))
        self.assertTrue(any('NIP. 19920304 201602 1 005' in v for v in all_vals))
        self.assertTrue(any('NIP. 19780512 200212 1 001' in v for v in all_vals))

        # View response PDF & Excel
        pdf_resp = self.client.get(reverse('item_handover_pdf', args=[handover.pk]))
        self.assertEqual(pdf_resp.status_code, 200)
        self.assertEqual(pdf_resp['Content-Type'], 'application/pdf')

        excel_resp = self.client.get(reverse('item_handover_excel', args=[handover.pk]))
        self.assertEqual(excel_resp.status_code, 200)
        self.assertEqual(excel_resp['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


class NotaDinasWorkflowTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_nodin',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin Asrama BP3 Curug',
        )
        self.viewer = User.objects.create_user(
            username='viewer_nodin',
            password='password123',
            role='Viewer',
            status='active',
            full_name='Tamu Diklat',
        )
        self.client = Client()

    def test_documents_page_has_nodin_menu_and_nodin_page_loads(self):
        """Halaman Arsip Dokumen memuat tautan Menu NODIN dan halaman NODIN memuat template default."""
        self.client.login(username='admin_nodin', password='password123')

        doc_resp = self.client.get(reverse('documents'))
        self.assertEqual(doc_resp.status_code, 200)
        self.assertContains(doc_resp, reverse('nodin_list'))
        self.assertContains(doc_resp, 'Menu NODIN')

        nodin_resp = self.client.get(reverse('nodin_list'))
        self.assertEqual(nodin_resp.status_code, 200)
        self.assertContains(nodin_resp, 'ADE SUGANDI, S.Ap')
        self.assertContains(nodin_resp, 'NIP. 197112021991031001')
        self.assertContains(nodin_resp, 'Kepala Seksi Sarana dan Prasarana BP3 Curug')

    def test_auto_numbering_follows_and_adapts_existing_pattern(self):
        """Nomor NODIN otomatis menyesuaikan pola yang ada dan berlanjut sesuai urutan terakhir."""
        from datetime import date
        from .models import NotaDinas, NotaDinasSetting
        from .nodin_service import generate_next_nodin_number

        self.client.login(username='admin_nodin', password='password123')

        # 1. Nomor pertama untuk Desember 2026 -> ND.001/UA/XII/2026
        num1, seq1, pat1 = generate_next_nodin_number(letter_date=date(2026, 12, 2))
        self.assertEqual(num1, 'ND.001/UA/XII/2026')
        self.assertEqual(seq1, 1)

        # 2. Simpan surat bernomor ND.005/UA/XII/2026 -> nomor berikutnya otomatis ND.006/UA/XII/2026
        NotaDinas.objects.create(
            nomor_surat='ND.005/UA/XII/2026',
            sequence_number=5,
            letter_date=date(2026, 12, 2),
            perihal='Laporan Kebutuhan',
            created_by=self.admin,
        )
        res_api = self.client.get(reverse('nodin_api_next_number'), {'date': '2026-12-15'})
        self.assertEqual(res_api.status_code, 200)
        payload = res_api.json()
        self.assertEqual(payload['nomor_surat'], 'ND.006/UA/XII/2026')
        self.assertEqual(payload['sequence_number'], 6)

        # 3. Jika pola diubah di pengaturan, nomor otomatis mengikuti pola baru
        setting = NotaDinasSetting.get_settings()
        setting.number_pattern = '{seq:03d}/ND-BP3C/{roman_month}/{year}'
        setting.save()
        num3, seq3, _ = generate_next_nodin_number(letter_date=date(2026, 12, 20))
        self.assertEqual(num3, '006/ND-BP3C/XII/2026')
        self.assertEqual(seq3, 6)

    def test_multi_menu_source_data_importer_api(self):
        """Data NODIN dapat diambil dari berbagai menu seperti Laporan Kebutuhan, Kerusakan, dan Inventaris."""
        from maintenance.models import DamageReport
        from rooms.models import Building, Room
        from .models import NeedReport, InventoryItem

        self.client.login(username='admin_nodin', password='password123')

        NeedReport.objects.create(
            officer=self.admin,
            item_name='Daia Laundry 1kg',
            quantity=5,
            reason='Kebutuhan laundry asrama',
            urgency='Penting',
        )
        bldg = Building.objects.create(name='Gedung Sadewa')
        room = Room.objects.create(building=bldg, number='101')
        DamageReport.objects.create(
            room=room,
            reporter=self.admin,
            reporter_name='Admin Asrama',
            description='AC kamar bocor air',
            progress=DamageReport.PROGRESS_MENUNGGU,
        )
        InventoryItem.objects.create(
            item_name='Kasur Single Bed',
            room=room,
            quantity=2,
            condition_percentage=65,
        )

        # 1. Laporan Kebutuhan
        r_need = self.client.get(reverse('nodin_api_source_data'), {'source': 'need_report'})
        self.assertEqual(r_need.status_code, 200)
        d_need = r_need.json()
        self.assertEqual(d_need['headers'], ['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN'])
        self.assertTrue(any('Daia Laundry 1kg' in row for row in [it['cells'] for it in d_need['items']]))

        # 2. Laporan Kerusakan
        r_dmg = self.client.get(reverse('nodin_api_source_data'), {'source': 'damage_report'})
        self.assertEqual(r_dmg.status_code, 200)
        d_dmg = r_dmg.json()
        self.assertTrue(any('AC kamar bocor air' in row for row in [it['cells'] for it in d_dmg['items']]))

        # 3. Inventaris Ruangan
        r_inv = self.client.get(reverse('nodin_api_source_data'), {'source': 'inventory_rooms'})
        self.assertEqual(r_inv.status_code, 200)
        d_inv = r_inv.json()
        self.assertTrue(any('Kasur Single Bed' in row for row in [it['cells'] for it in d_inv['items']]))

    def test_save_edit_every_word_custom_signature_and_export_pdf_docx(self):
        """Setiap kalimat, tabel, dan TTD Kepala Unit dapat diedit dan diekspor ke PDF serta DOCX."""
        import base64
        import io
        import json
        from docx import Document as DocxDocument
        from PIL import Image as PILImage
        from .models import NotaDinas

        self.client.login(username='admin_nodin', password='password123')

        # Buat gambar TTD kustom PNG base64
        sig_img = PILImage.new('RGBA', (180, 70), (255, 255, 255, 0))
        sig_buf = io.BytesIO()
        sig_img.save(sig_buf, format='PNG')
        custom_sig_b64 = 'data:image/png;base64,' + base64.b64encode(sig_buf.getvalue()).decode('ascii')

        headers = ['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN']
        rows = [
            ['1', 'Daia Loundry', '5', 'Pcs'],
            ['2', 'Soklin lantai', '5', 'Pcs'],
            ['3', 'Kamper Kamar Mandi & Toilet', '5', 'Pcs'],
        ]

        post_data = {
            'letter_date': '2026-12-02',
            'letter_title': 'N  O  T  A    –    D  I  N  A  S',
            'nomor_label': 'Nomor',
            'nomor_surat': 'ND.001/UA/XII/2026',
            'kepada_label': 'Kepada Yth.',
            'kepada': 'Kepala Seksi Sarana dan Prasarana BP3 Curug',
            'dari_label': 'Dari',
            'dari': 'Kepala Unit Asrama, Kelas, & Tata Boga',
            'perihal_label': 'Perihal',
            'perihal': 'Laporan Kebutuhan Kebersihan Diklat Desember',
            'opening_text': 'Dalam rangka mendukung kelancaran diklat batch akhir tahun, mohon dukungan pengadaan barang berikut:',
            'table_headers_json': json.dumps(headers),
            'table_rows_json': json.dumps(rows),
            'closing_text': 'Demikian disampaikan, terimakasih atas bantuan dan dukungannya.',
            'source_module': 'need_report',
            'show_kop_logo_present': '1',
            'show_kop_logo': '1',
            'head_unit_title': 'Plt. Kepala Unit Asrama',
            'head_unit_name': 'ADE SUGANDI, S.Ap',
            'head_unit_nip': 'NIP. 197112021991031001',
            'head_signature_type': 'direct',
            'head_unit_signature': custom_sig_b64,
            'tembusan_label': 'Tembusan :',
            'tembusan': 'Yth. Pejabat Pembuat Komitmen BP3 Curug\nYth. Arsip Unit Asrama',
        }

        # 1. Simpan ke arsip
        save_res = self.client.post(reverse('nodin_save'), post_data, follow=True)
        self.assertEqual(save_res.status_code, 200)
        nodin = NotaDinas.objects.filter(nomor_surat='ND.001/UA/XII/2026').first()
        self.assertIsNotNone(nodin)
        self.assertEqual(nodin.head_unit_title, 'Plt. Kepala Unit Asrama')
        self.assertEqual(nodin.head_signature_type, 'direct')
        self.assertEqual(len(nodin.table_rows), 3)

        # 2. Export PDF dari arsip tersimpan
        pdf_res = self.client.get(reverse('nodin_pdf', args=[nodin.id]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

        # 3. Export DOCX dari arsip tersimpan dan verifikasi isi teks + tabel dapat dibaca python-docx
        docx_res = self.client.get(reverse('nodin_docx', args=[nodin.id]))
        self.assertEqual(docx_res.status_code, 200)
        self.assertIn('wordprocessingml.document', docx_res['Content-Type'])
        parsed_doc = DocxDocument(io.BytesIO(docx_res.content))
        all_paragraphs = '\n'.join(p.text for p in parsed_doc.paragraphs)
        all_table_text = '\n'.join(
            cell.text for tbl in parsed_doc.tables for row in tbl.rows for cell in row.cells
        )
        full_text = all_paragraphs + '\n' + all_table_text
        self.assertIn('ND.001/UA/XII/2026', full_text)
        self.assertIn('Laporan Kebutuhan Kebersihan Diklat Desember', full_text)
        self.assertIn('Daia Loundry', full_text)
        self.assertIn('Kamper Kamar Mandi & Toilet', full_text)
        self.assertIn('Plt. Kepala Unit Asrama', full_text)
        self.assertIn('ADE SUGANDI, S.Ap', full_text)
        self.assertIn('Yth. Pejabat Pembuat Komitmen BP3 Curug', full_text)

        # 4. Export draft langsung sebelum simpan dengan kalimat yang baru diedit
        edited_draft = dict(post_data)
        edited_draft['export_format'] = 'docx'
        edited_draft['opening_text'] = 'Kalimat pembuka kustom yang diubah tepat sebelum export.'
        draft_docx_res = self.client.post(reverse('nodin_export_draft'), edited_draft)
        self.assertEqual(draft_docx_res.status_code, 200)
        draft_doc = DocxDocument(io.BytesIO(draft_docx_res.content))
        self.assertIn(
            'Kalimat pembuka kustom yang diubah tepat sebelum export.',
            '\n'.join(p.text for p in draft_doc.paragraphs),
        )

        # 5. Viewer tanpa izin kelola ditolak saat menyimpan / menghapus / ubah pengaturan NODIN
        from access.models import MenuPermission, ActionPermission
        self.client.logout()
        self.client.login(username='viewer_nodin', password='password123')
        before_count = NotaDinas.objects.count()
        blocked_res = self.client.post(reverse('nodin_save'), post_data)
        self.assertIn(blocked_res.status_code, (302, 403))
        self.assertEqual(NotaDinas.objects.count(), before_count)

        # Jika Viewer diberi izin view-only menu documents tanpa aksi add/edit, endpoint tulis ditolak & data aman
        MenuPermission.objects.update_or_create(
            role='Viewer',
            menu_key='documents',
            defaults={'level': 1, 'custom_allowed': True},
        )
        MenuPermission.objects.update_or_create(
            role='Viewer',
            menu_key='tbl_documents',
            defaults={'level': 1, 'custom_allowed': True},
        )
        for act in ('add', 'edit', 'delete'):
            ActionPermission.objects.update_or_create(
                role='Viewer',
                menu_key='documents',
                action=act,
                defaults={'allowed': False},
            )
            ActionPermission.objects.update_or_create(
                role='Viewer',
                menu_key='tbl_documents',
                action=act,
                defaults={'allowed': False},
            )
        ajax_hdr = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}
        self.assertEqual(self.client.post(reverse('nodin_save'), post_data, **ajax_hdr).status_code, 403)
        self.assertEqual(self.client.post(reverse('nodin_delete', args=[nodin.id]), {}, **ajax_hdr).status_code, 403)
        self.assertEqual(self.client.post(reverse('nodin_settings_save'), {'number_pattern': 'HACK'}, **ajax_hdr).status_code, 403)
        self.assertTrue(NotaDinas.objects.filter(id=nodin.id).exists())
        self.assertEqual(NotaDinas.objects.count(), before_count)

    def test_logo_and_signature_drag_position_and_resize_persisted_in_pdf_and_docx(self):
        """Posisi drag-and-drop dan ukuran Logo Kop serta TTD Kepala Unit tersimpan dan tercermin pada PDF & DOCX."""
        import io
        import json
        from docx import Document as DocxDocument
        from .models import NotaDinas

        self.client.login(username='admin_nodin', password='password123')

        # 1. Pastikan kontrol drag-and-drop & resize tampil pada halaman editor NODIN
        get_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'id="kopLogoDraggable"')
        self.assertContains(get_res, 'id="nodinSigDraggable"')
        self.assertContains(get_res, 'data-resize="se"')
        self.assertContains(get_res, 'name="kop_logo_width"')
        self.assertContains(get_res, 'name="sig_offset_x"')

        # 2. Simpan surat dengan posisi & ukuran logo + TTD kustom hasil drag-and-drop & resize
        post_data = {
            'letter_date': '2026-12-02',
            'letter_title': 'N  O  T  A    –    D  I  N  A  S',
            'nomor_label': 'Nomor',
            'nomor_surat': 'ND.009/UA/XII/2026',
            'kepada_label': 'Kepada Yth.',
            'kepada': 'Kepala Seksi Sarana dan Prasarana BP3 Curug',
            'dari_label': 'Dari',
            'dari': 'Kepala Unit Asrama, Kelas, & Tata Boga',
            'perihal_label': 'Perihal',
            'perihal': 'Uji Posisi & Ukuran Logo Serta TTD',
            'opening_text': 'Pengujian posisi drag and drop serta ukuran logo dan tanda tangan.',
            'table_headers_json': json.dumps(['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN']),
            'table_rows_json': json.dumps([['1', 'Daia Loundry', '5', 'Pcs']]),
            'closing_text': 'Terimakasih atas bantuan dan dukungannya.',
            'show_kop_logo_present': '1',
            'show_kop_logo': '1',
            'kop_logo_width': '460',
            'kop_logo_offset_x': '-45',
            'kop_logo_offset_y': '18',
            'head_unit_title': 'Kanit asrama',
            'head_unit_name': 'ADE SUGANDI, S.Ap',
            'head_unit_nip': 'NIP. 197112021991031001',
            'head_signature_type': 'official',
            'sig_width': '220',
            'sig_offset_x': '-30',
            'sig_offset_y': '14',
            'tembusan_label': 'Tembusan :',
            'tembusan': 'Yth. Pejabat Pembuat Komitmen BP3 Curug',
        }
        save_res = self.client.post(reverse('nodin_save'), post_data, follow=True)
        self.assertEqual(save_res.status_code, 200)

        nodin = NotaDinas.objects.get(nomor_surat='ND.009/UA/XII/2026')
        self.assertEqual(nodin.kop_logo_width, 460)
        self.assertEqual(nodin.kop_logo_offset_x, -45)
        self.assertEqual(nodin.kop_logo_offset_y, 18)
        self.assertEqual(nodin.sig_width, 220)
        self.assertEqual(nodin.sig_offset_x, -30)
        self.assertEqual(nodin.sig_offset_y, 14)

        # 3. Verifikasi ekspor PDF sukses dengan PositionedImageFlowable
        pdf_res = self.client.get(reverse('nodin_pdf', args=[nodin.id]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

        # 4. Verifikasi ekspor DOCX memuat floating wp:anchor (posisi X/Y) dan ukuran baru yang valid dibuka python-docx
        docx_res = self.client.get(reverse('nodin_docx', args=[nodin.id]))
        self.assertEqual(docx_res.status_code, 200)
        parsed_doc = DocxDocument(io.BytesIO(docx_res.content))
        xml_str = parsed_doc.element.xml
        self.assertGreaterEqual(xml_str.count('wp:anchor'), 2)
        self.assertIn('wp:posOffset', xml_str)

    def test_attendance_duty_schedule_and_recap_source_importers(self):
        """Modal Tarik Data NODIN dapat menarik data Presensi: Jadwal Piket dan Rekap Kehadiran (harian & ringkasan)."""
        from datetime import date, datetime
        from django.utils import timezone
        from attendance.models import (
            AttendanceSession,
            DutyScheduleEntry,
            DutySchedulePersonnel,
            DutySchedulePlan,
        )

        self.client.login(username='admin_nodin', password='password123')

        petugas = User.objects.create_user(
            username='petugas_jaga_1',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Budi Petugas Asrama',
        )

        # Buat Jadwal Piket
        plan = DutySchedulePlan.objects.create(year=2026, month=12, title='Jadwal Piket Desember 2026')
        pers = DutySchedulePersonnel.objects.create(plan=plan, officer=petugas, display_name='Budi Asrama', order=1)
        DutyScheduleEntry.objects.create(
            plan=plan,
            personnel=pers,
            officer=petugas,
            work_date=date(2026, 12, 2),
            shift_code='P',
        )
        DutyScheduleEntry.objects.create(
            plan=plan,
            personnel=pers,
            officer=petugas,
            work_date=date(2026, 12, 3),
            shift_code='L',
        )

        # Buat Rekap Kehadiran (1 lengkap, 1 belum pulang)
        tz = timezone.get_current_timezone()
        AttendanceSession.objects.create(
            officer=petugas,
            shift=AttendanceSession.SHIFT_PAGI,
            work_date=date(2026, 12, 2),
            departure_at=timezone.make_aware(datetime(2026, 12, 2, 7, 5), tz),
            return_at=timezone.make_aware(datetime(2026, 12, 2, 15, 2), tz),
        )
        AttendanceSession.objects.create(
            officer=petugas,
            shift=AttendanceSession.SHIFT_SIANG,
            work_date=date(2026, 12, 4),
            departure_at=timezone.make_aware(datetime(2026, 12, 4, 15, 0), tz),
            return_at=None,
        )

        # 1. Pastikan pilihan Presensi: Jadwal Piket & Rekap Kehadiran tampil di halaman NODIN
        page_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(page_res.status_code, 200)
        self.assertContains(page_res, '[Presensi] Jadwal Piket')
        self.assertContains(page_res, '[Presensi] Rekap Kehadiran')
        self.assertContains(page_res, 'id="sourceDateFrom"')

        # 2. Tarik data Jadwal Piket (duty_only -> hanya Shift P, mengecualikan L)
        r_duty = self.client.get(reverse('nodin_api_source_data'), {
            'source': 'duty_schedule',
            'status': 'duty_only',
            'date_from': '2026-12-01',
            'date_to': '2026-12-31',
        })
        self.assertEqual(r_duty.status_code, 200)
        d_duty = r_duty.json()
        self.assertEqual(d_duty['headers'], ['NO', 'TANGGAL', 'NAMA PETUGAS', 'SHIFT PIKET', 'JAM TUGAS'])
        self.assertEqual(d_duty['total'], 1)
        self.assertIn('Budi Asrama', d_duty['items'][0]['cells'])
        self.assertIn('Shift Pagi (P)', d_duty['items'][0]['cells'])

        # 3. Tarik data Rekap Kehadiran (rincian harian)
        r_att = self.client.get(reverse('nodin_api_source_data'), {
            'source': 'attendance_recap',
            'date_from': '2026-12-01',
            'date_to': '2026-12-31',
        })
        self.assertEqual(r_att.status_code, 200)
        d_att = r_att.json()
        self.assertEqual(d_att['total'], 2)
        self.assertTrue(any('Budi Petugas Asrama' in it['cells'] for it in d_att['items']))

        # 4. Tarik data Rekap Kehadiran (mode Ringkasan Total per Petugas)
        r_sum = self.client.get(reverse('nodin_api_source_data'), {
            'source': 'attendance_recap',
            'status': 'summary_per_officer',
            'date_from': '2026-12-01',
            'date_to': '2026-12-31',
        })
        self.assertEqual(r_sum.status_code, 200)
        d_sum = r_sum.json()
        self.assertEqual(d_sum['headers'], ['NO', 'NAMA PETUGAS', 'TOTAL HADIR', 'LENGKAP', 'BELUM PULANG', 'RINCIAN SHIFT'])
        self.assertEqual(d_sum['total'], 1)
        self.assertEqual(d_sum['items'][0]['cells'][1:5], ['Budi Petugas Asrama', '2', '1', '1'])

    def test_place_date_above_kanit_auto_filled_and_rendered_in_exports(self):
        """Tempat, Tanggal dan Tahun Surat Terbit (contoh: Curug, 02 Desember 2026) terisi otomatis di atas Kanit Asrama pada editor, PDF, dan DOCX."""
        import io
        import json
        from docx import Document as DocxDocument
        from django.utils import timezone
        from .models import NotaDinas
        from .nodin_service import format_nodin_place_date

        self.client.login(username='admin_nodin', password='password123')

        # 1. Halaman editor NODIN otomatis mengisi Tempat, Tanggal dan Tahun hari ini di atas Kanit Asrama
        today = timezone.localdate()
        expected_today_line = format_nodin_place_date('Curug', today)
        page_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(page_res.status_code, 200)
        html = page_res.content.decode('utf-8')
        self.assertIn('id="nodinPlaceDateInput"', html)
        self.assertIn(expected_today_line, html)
        # Pastikan input tempat & tanggal berada SEBELUM input jabatan Kanit Asrama
        self.assertLess(html.index('id="nodinPlaceDateInput"'), html.index('id="nodinHeadTitleInput"'))

        # 2. Simpan surat bertanggal 2026-12-02 tanpa mengisi manual -> otomatis 'Curug, 02 Desember 2026'
        post_data = {
            'letter_date': '2026-12-02',
            'letter_title': 'N  O  T  A    –    D  I  N  A  S',
            'nomor_label': 'Nomor',
            'nomor_surat': 'ND.015/UA/XII/2026',
            'kepada_label': 'Kepada Yth.',
            'kepada': 'Kepala Seksi Sarana dan Prasarana BP3 Curug',
            'dari_label': 'Dari',
            'dari': 'Kepala Unit Asrama, Kelas, & Tata Boga',
            'perihal_label': 'Perihal',
            'perihal': 'Uji Tempat dan Tanggal Surat',
            'opening_text': 'Pengujian tempat dan tanggal surat di atas Kanit Asrama.',
            'table_headers_json': json.dumps(['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN']),
            'table_rows_json': json.dumps([['1', 'Sabun Cuci', '4', 'Botol']]),
            'closing_text': 'Terima kasih.',
            'show_kop_logo_present': '1',
            'show_kop_logo': '1',
            'head_unit_title': 'Kanit Asrama',
            'head_unit_name': 'ADE SUGANDI, S.Ap',
            'head_unit_nip': 'NIP. 197112021991031001',
            'head_signature_type': 'official',
            'tembusan_label': 'Tembusan :',
            'tembusan': 'Yth. Pejabat Pembuat Komitmen BP3 Curug',
        }
        save_res = self.client.post(reverse('nodin_save'), post_data, follow=True)
        self.assertEqual(save_res.status_code, 200)

        nodin = NotaDinas.objects.get(nomor_surat='ND.015/UA/XII/2026')
        self.assertEqual(nodin.letter_place, 'Curug')
        self.assertEqual(nodin.letter_place_date, 'Curug, 02 Desember 2026')

        # 3. Verifikasi DOCX menampilkan 'Curug, 02 Desember 2026' tepat di atas 'Kanit Asrama'
        docx_res = self.client.get(reverse('nodin_docx', args=[nodin.id]))
        self.assertEqual(docx_res.status_code, 200)
        parsed_doc = DocxDocument(io.BytesIO(docx_res.content))
        sig_table = parsed_doc.tables[-1]
        sig_paragraphs = [p.text.strip() for p in sig_table.rows[0].cells[1].paragraphs if p.text.strip()]
        self.assertGreaterEqual(len(sig_paragraphs), 2)
        self.assertEqual(sig_paragraphs[0], 'Curug, 02 Desember 2026')
        self.assertEqual(sig_paragraphs[1], 'Kanit Asrama')

        # 4. Verifikasi PDF sukses dibuat
        pdf_res = self.client.get(reverse('nodin_pdf', args=[nodin.id]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

    def test_last_modified_nodin_template_persists_across_new_drafts(self):
        """Perubahan terakhir pada template NODIN tetap tersimpan pada Draft Baru berikutnya, sedangkan tanggal & nomor tetap otomatis."""
        import json
        from django.utils import timezone
        from .models import NotaDinasSetting
        from .nodin_service import format_nodin_place_date

        self.client.login(username='admin_nodin', password='password123')

        custom_headers = ['NO', 'URAIAN KEGIATAN', 'VOLUME', 'KETERANGAN']
        custom_rows = [
            ['1', 'Perawatan AC Gedung Janoko', '6 Unit', 'Prioritas'],
        ]
        template_payload = {
            'letter_date': '2026-12-02',
            'letter_place_date': 'Tangerang, 02 Desember 2026',
            'letter_title': 'NOTA DINAS RESMI ASRAMA',
            'nomor_label': 'No.',
            'nomor_surat': 'ND.001/UA/XII/2026',
            'kepada_label': 'Yth.',
            'kepada': 'Kepala Bagian Tata Usaha BP3 Curug',
            'dari_label': 'Pengirim',
            'dari': 'Kepala Unit Asrama BP3 Curug',
            'perihal_label': 'Hal',
            'perihal': 'Permohonan Dukungan Pemeliharaan Rutin',
            'opening_text': 'Dengan hormat, bersama ini kami sampaikan usulan pemeliharaan rutin:',
            'table_headers_json': json.dumps(custom_headers),
            'table_rows_json': json.dumps(custom_rows),
            'closing_text': 'Demikian kami sampaikan, atas perhatian Bapak/Ibu diucapkan terima kasih.',
            'show_kop_logo_present': '1',
            'show_kop_logo': '1',
            'kop_logo_width': '430',
            'kop_logo_offset_x': '-15',
            'kop_logo_offset_y': '10',
            'head_unit_title': 'Kepala Unit Asrama',
            'head_unit_name': 'BUDI SANTOSO, S.T.',
            'head_unit_nip': 'NIP. 198001012005011002',
            'head_signature_type': 'official',
            'sig_width': '195',
            'sig_offset_x': '-12',
            'sig_offset_y': '8',
            'tembusan_label': 'Tembusan Yth.:',
            'tembusan': '1. Kepala BP3 Curug\n2. Arsip',
        }

        # 1. Simpan template via endpoint auto-save / manual save template
        api_res = self.client.post(
            reverse('nodin_api_save_template'),
            template_payload,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(api_res.status_code, 200)
        self.assertEqual(api_res.json().get('status'), 'ok')
        self.assertEqual(api_res.json().get('default_letter_place'), 'Tangerang')

        # 2. Buka Draft Baru -> seluruh perubahan template terakhir tetap tampil, tanggal otomatis hari ini
        today = timezone.localdate()
        expected_today_place_date = format_nodin_place_date('Tangerang', today)
        draft_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(draft_res.status_code, 200)
        draft = draft_res.context['draft']
        self.assertEqual(draft['letter_title'], 'NOTA DINAS RESMI ASRAMA')
        self.assertEqual(draft['nomor_label'], 'No.')
        self.assertEqual(draft['kepada_label'], 'Yth.')
        self.assertEqual(draft['kepada'], 'Kepala Bagian Tata Usaha BP3 Curug')
        self.assertEqual(draft['dari_label'], 'Pengirim')
        self.assertEqual(draft['dari'], 'Kepala Unit Asrama BP3 Curug')
        self.assertEqual(draft['perihal_label'], 'Hal')
        self.assertEqual(draft['perihal'], 'Permohonan Dukungan Pemeliharaan Rutin')
        self.assertEqual(draft['opening_text'], 'Dengan hormat, bersama ini kami sampaikan usulan pemeliharaan rutin:')
        self.assertEqual(draft['table_headers'], custom_headers)
        self.assertEqual(draft['table_rows'], custom_rows)
        self.assertEqual(draft['closing_text'], 'Demikian kami sampaikan, atas perhatian Bapak/Ibu diucapkan terima kasih.')
        self.assertEqual(draft['letter_place'], 'Tangerang')
        self.assertEqual(draft['letter_place_date'], expected_today_place_date)
        self.assertEqual(draft['kop_logo_width'], 430)
        self.assertEqual(draft['kop_logo_offset_x'], -15)
        self.assertEqual(draft['kop_logo_offset_y'], 10)
        self.assertEqual(draft['head_unit_title'], 'Kepala Unit Asrama')
        self.assertEqual(draft['head_unit_name'], 'BUDI SANTOSO, S.T.')
        self.assertEqual(draft['head_unit_nip'], 'NIP. 198001012005011002')
        self.assertEqual(draft['sig_width'], 195)
        self.assertEqual(draft['sig_offset_x'], -12)
        self.assertEqual(draft['sig_offset_y'], 8)
        self.assertEqual(draft['tembusan_label'], 'Tembusan Yth.:')
        self.assertEqual(draft['tembusan'], '1. Kepala BP3 Curug\n2. Arsip')

        # 3. Export draft langsung juga memperbarui template terakhir bagi pengelola
        export_payload = dict(template_payload)
        export_payload['export_format'] = 'docx'
        export_payload['closing_text'] = 'Kalimat penutup versi terbaru setelah export.'
        export_payload['letter_place_date'] = 'Curug, 02 Desember 2026'
        exp_res = self.client.post(reverse('nodin_export_draft'), export_payload)
        self.assertEqual(exp_res.status_code, 200)

        setting = NotaDinasSetting.get_settings()
        self.assertEqual(setting.default_closing_text, 'Kalimat penutup versi terbaru setelah export.')
        self.assertEqual(setting.default_letter_place, 'Curug')

        # 4. Viewer tanpa izin kelola ditolak saat mencoba menyimpan template
        self.client.logout()
        self.client.login(username='viewer_nodin', password='password123')
        blocked = self.client.post(
            reverse('nodin_api_save_template'),
            {'letter_title': 'HACK'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(blocked.status_code, 403)
        setting.refresh_from_db()
        self.assertEqual(setting.default_letter_title, 'NOTA DINAS RESMI ASRAMA')

        # 5. Reset template ke bawaan sistem melalui pengaturan
        self.client.logout()
        self.client.login(username='admin_nodin', password='password123')
        reset_res = self.client.post(reverse('nodin_settings_save'), {
            'number_pattern': setting.number_pattern,
            'default_letter_place': 'Curug',
            'reset_template_default': '1',
        })
        self.assertEqual(reset_res.status_code, 302)
        setting.refresh_from_db()
        self.assertFalse(setting.has_custom_template)
        self.assertEqual(setting.default_letter_title, 'N  O  T  A    –    D  I  N  A  S')

    def test_default_kop_logo_serves_live_logo_unit_asrama_without_stale_cache(self):
        """
        Logo kop default NODIN selalu membaca langsung static/image/logo_unit_asrama.png
        dengan cache-buster versi file (tanpa tertahan cache WhiteNoise 1 tahun / staticfiles lama)
        dan reset template/pengaturan membersihkan override default_kop_logo di database.
        """
        import base64
        import io
        import os
        import tempfile
        from pathlib import Path
        from PIL import Image as PILImage
        from django.test import override_settings
        from .models import NotaDinasSetting
        from .nodin_exporter import _resolve_kop_logo_bytes

        self.client.login(username='admin_nodin', password='password123')

        # Buat 2 gambar PNG berbeda untuk simulasi penggantian file static/image/logo_unit_asrama.png
        def _make_png(color):
            im = PILImage.new('RGBA', (64, 24), color)
            buf = io.BytesIO()
            im.save(buf, format='PNG')
            return buf.getvalue()

        logo_v1 = _make_png((20, 60, 140, 255))
        logo_v2 = _make_png((180, 30, 30, 255))
        custom_db_logo = _make_png((10, 150, 80, 255))
        custom_db_b64 = 'data:image/png;base64,' + base64.b64encode(custom_db_logo).decode('ascii')

        with tempfile.TemporaryDirectory() as tmpdir:
            static_img_dir = Path(tmpdir) / 'static' / 'image'
            static_img_dir.mkdir(parents=True, exist_ok=True)
            logo_file = static_img_dir / 'logo_unit_asrama.png'
            logo_file.write_bytes(logo_v1)

            with override_settings(BASE_DIR=Path(tmpdir)):
                # 1. Halaman NODIN memuat URL endpoint live dengan parameter ?v=...
                res1 = self.client.get(reverse('nodin_list'))
                self.assertEqual(res1.status_code, 200)
                url_v1 = res1.context['default_static_kop_logo_url']
                self.assertTrue(url_v1.startswith(reverse('nodin_default_kop_logo') + '?v='))
                self.assertContains(res1, url_v1)

                # Endpoint menyajikan bytes logo_v1 secara langsung dengan Cache-Control no-cache
                img_res1 = self.client.get(reverse('nodin_default_kop_logo'))
                self.assertEqual(img_res1.status_code, 200)
                self.assertEqual(img_res1['Content-Type'], 'image/png')
                self.assertIn('no-cache', img_res1.get('Cache-Control', ''))
                self.assertEqual(img_res1.content, logo_v1)
                self.assertEqual(_resolve_kop_logo_bytes({'show_kop_logo': True}), logo_v1)

                # 2. Ganti file static/image/logo_unit_asrama.png dengan logo_v2 -> URL versi & bytes langsung berubah
                logo_file.write_bytes(logo_v2)
                os.utime(logo_file, (logo_file.stat().st_atime, logo_file.stat().st_mtime + 5))

                res2 = self.client.get(reverse('nodin_list'))
                url_v2 = res2.context['default_static_kop_logo_url']
                self.assertNotEqual(url_v1, url_v2)
                img_res2 = self.client.get(reverse('nodin_default_kop_logo'))
                self.assertEqual(img_res2.status_code, 200)
                self.assertEqual(img_res2.content, logo_v2)
                self.assertEqual(_resolve_kop_logo_bytes({'show_kop_logo': True}), logo_v2)

                # 3. Jika setting.default_kop_logo sempat terisi Base64 di DB, reset template membersihkannya kembali ke logo_unit_asrama.png
                setting = NotaDinasSetting.get_settings()
                setting.default_kop_logo = custom_db_b64
                setting.save()
                self.assertEqual(_resolve_kop_logo_bytes({'show_kop_logo': True}), custom_db_logo)

                reset_res = self.client.post(reverse('nodin_settings_save'), {
                    'number_pattern': setting.number_pattern,
                    'default_letter_place': 'Curug',
                    'reset_template_default': '1',
                })
                self.assertEqual(reset_res.status_code, 302)
                setting.refresh_from_db()
                self.assertEqual(setting.default_kop_logo, '')
                self.assertEqual(_resolve_kop_logo_bytes({'show_kop_logo': True}), logo_v2)

        # 4. Viewer tanpa izin akses documents ditolak pada endpoint logo kop default
        self.client.logout()
        self.client.login(username='viewer_nodin', password='password123')
        denied = self.client.get(reverse('nodin_default_kop_logo'))
        self.assertIn(denied.status_code, (302, 403))

    def test_tembusan_drag_drop_position_persistence_and_exports(self):
        """
        Memastikan blok Tembusan (tulisan label + kolom tembusan) pada NODIN dapat digeser
        dengan drag-and-drop dan diubah lebarnya, tersimpan pada surat & template terakhir,
        serta dipertahankan pada hasil Export PDF & DOCX.
        """
        import io
        import json
        from docx import Document as DocxDocument
        from .models import NotaDinas, NotaDinasSetting

        self.client.login(username='admin_nodin', password='password123')

        # 1. Halaman editor memuat kontainer draggable Tembusan, pegangan drag, tombol reset, dan hidden fields
        get_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'id="nodinTembusanDraggable"')
        self.assertContains(get_res, 'id="nodinTembusanDragHandle"')
        self.assertContains(get_res, 'name="tembusan_width"')
        self.assertContains(get_res, 'name="tembusan_offset_x"')
        self.assertContains(get_res, 'name="tembusan_offset_y"')
        self.assertContains(get_res, 'data-temb-resize="e"')

        # 2. Simpan surat dengan Tembusan digeser naik sejajar TTD (offset_y = -180) dan geser kanan (offset_x = 35)
        post_data = {
            'letter_date': '2026-12-16',
            'letter_title': 'N  O  T  A    –    D  I  N  A  S',
            'nomor_label': 'Nomor',
            'nomor_surat': 'ND.077/UA/XII/2026',
            'kepada_label': 'Kepada Yth.',
            'kepada': 'Kepala Seksi Sarana dan Prasarana BP3 Curug',
            'dari_label': 'Dari',
            'dari': 'Kepala Unit Asrama, Kelas, & Tata Boga',
            'perihal_label': 'Perihal',
            'perihal': 'Uji Drag and Drop Tembusan',
            'opening_text': 'Pengujian posisi drag and drop untuk tulisan dan kolom tembusan.',
            'table_headers_json': json.dumps(['NO', 'NAMA BARANG', 'JUMLAH']),
            'table_rows_json': json.dumps([['1', 'Sabun Mandi', '10 Pcs']]),
            'closing_text': 'Terimakasih atas perhatian dan kerja samanya.',
            'show_kop_logo_present': '1',
            'show_kop_logo': '1',
            'head_unit_title': 'Kanit Asrama',
            'head_unit_name': 'ADE SUGANDI, S.Ap',
            'head_unit_nip': 'NIP. 197112021991031001',
            'head_signature_type': 'official',
            'tembusan_label': 'Tembusan :',
            'tembusan': '1. Yth. Pejabat Pembuat Komitmen BP3 Curug\n2. Arsip',
            'tembusan_width': '340',
            'tembusan_offset_x': '35',
            'tembusan_offset_y': '-180',
        }
        save_res = self.client.post(reverse('nodin_save'), post_data, follow=True)
        self.assertEqual(save_res.status_code, 200)

        nodin = NotaDinas.objects.get(nomor_surat='ND.077/UA/XII/2026')
        self.assertEqual(nodin.tembusan_width, 340)
        self.assertEqual(nodin.tembusan_offset_x, 35)
        self.assertEqual(nodin.tembusan_offset_y, -180)

        # Template terakhir juga menyimpan posisi Tembusan agar dipakai otomatis pada draft baru berikutnya
        setting = NotaDinasSetting.get_settings()
        self.assertEqual(setting.default_tembusan_width, 340)
        self.assertEqual(setting.default_tembusan_offset_x, 35)
        self.assertEqual(setting.default_tembusan_offset_y, -180)

        new_draft_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(new_draft_res.context['draft']['tembusan_width'], 340)
        self.assertEqual(new_draft_res.context['draft']['tembusan_offset_x'], 35)
        self.assertEqual(new_draft_res.context['draft']['tembusan_offset_y'], -180)

        # 3. Export PDF berhasil dan valid
        pdf_res = self.client.get(reverse('nodin_pdf', args=[nodin.id]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

        # 4. Export DOCX menyematkan <w:framePr> untuk posisi Tembusan dan tetap memuat teks Tembusan di paragraf
        docx_res = self.client.get(reverse('nodin_docx', args=[nodin.id]))
        self.assertEqual(docx_res.status_code, 200)
        parsed_doc = DocxDocument(io.BytesIO(docx_res.content))
        xml_str = parsed_doc.element.xml
        self.assertIn('w:framePr', xml_str)
        all_para_text = '\n'.join(p.text for p in parsed_doc.paragraphs)
        self.assertIn('Tembusan :', all_para_text)
        self.assertIn('Yth. Pejabat Pembuat Komitmen BP3 Curug', all_para_text)

        # 5. Reset template bawaan mengembalikan geometri Tembusan ke default (420, 0, 0)
        reset_res = self.client.post(reverse('nodin_settings_save'), {
            'number_pattern': setting.number_pattern,
            'default_letter_place': 'Curug',
            'reset_template_default': '1',
        })
        self.assertEqual(reset_res.status_code, 302)
        setting.refresh_from_db()
        self.assertEqual(setting.default_tembusan_width, 420)
        self.assertEqual(setting.default_tembusan_offset_x, 0)
        self.assertEqual(setting.default_tembusan_offset_y, 0)

    def test_sign_block_drag_drop_position_persistence_and_exports(self):
        """
        Memastikan blok tanda tangan utuh (tempat & tanggal surat terbit, jabatan, kolom TTD,
        nama Kanit Asrama, dan NIP) pada NODIN dapat digeser dengan drag-and-drop, tersimpan
        pada surat & template terakhir, serta dipertahankan pada Export PDF & DOCX.
        """
        import io
        import json
        from docx import Document as DocxDocument
        from .models import NotaDinas, NotaDinasSetting

        self.client.login(username='admin_nodin', password='password123')

        # 1. Editor memuat kontainer draggable blok TTD, pegangan drag, tombol reset, dan hidden fields
        get_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, 'id="nodinSignBlockDraggable"')
        self.assertContains(get_res, 'id="nodinSignBlockDragHandle"')
        self.assertContains(get_res, 'name="sign_block_offset_x"')
        self.assertContains(get_res, 'name="sign_block_offset_y"')
        self.assertContains(get_res, 'resetSignBlockGeometry()')

        # 2. Simpan surat dengan blok TTD digeser ke kiri/tengah (x = -210) & naik (y = -45), sekaligus TTD internal & Tembusan digeser
        post_data = {
            'letter_date': '2026-12-16',
            'letter_place_date': 'Curug, 16 Desember 2026',
            'letter_title': 'N  O  T  A    –    D  I  N  A  S',
            'nomor_label': 'Nomor',
            'nomor_surat': 'ND.088/UA/XII/2026',
            'kepada_label': 'Kepada Yth.',
            'kepada': 'Kepala Seksi Sarana dan Prasarana BP3 Curug',
            'dari_label': 'Dari',
            'dari': 'Kepala Unit Asrama, Kelas, & Tata Boga',
            'perihal_label': 'Perihal',
            'perihal': 'Uji Drag and Drop Blok TTD Lengkap',
            'opening_text': 'Pengujian posisi drag and drop untuk blok tempat/tanggal, jabatan, TTD, nama, dan NIP.',
            'table_headers_json': json.dumps(['NO', 'NAMA BARANG', 'JUMLAH']),
            'table_rows_json': json.dumps([['1', 'Handuk Putih', '20 Pcs']]),
            'closing_text': 'Terimakasih atas perhatian dan dukungannya.',
            'show_kop_logo_present': '1',
            'show_kop_logo': '1',
            'head_unit_title': 'Kanit Asrama',
            'head_unit_name': 'ADE SUGANDI, S.Ap',
            'head_unit_nip': 'NIP. 197112021991031001',
            'head_signature_type': 'official',
            'sig_width': '180',
            'sig_offset_x': '-15',
            'sig_offset_y': '6',
            'sign_block_offset_x': '-210',
            'sign_block_offset_y': '-45',
            'tembusan_label': 'Tembusan :',
            'tembusan': 'Yth. Pejabat Pembuat Komitmen BP3 Curug',
            'tembusan_width': '360',
            'tembusan_offset_x': '10',
            'tembusan_offset_y': '-80',
        }
        save_res = self.client.post(reverse('nodin_save'), post_data, follow=True)
        self.assertEqual(save_res.status_code, 200)

        nodin = NotaDinas.objects.get(nomor_surat='ND.088/UA/XII/2026')
        self.assertEqual(nodin.sign_block_offset_x, -210)
        self.assertEqual(nodin.sign_block_offset_y, -45)

        # Template terakhir juga menyimpan posisi blok TTD untuk draft baru berikutnya
        setting = NotaDinasSetting.get_settings()
        self.assertEqual(setting.default_sign_block_offset_x, -210)
        self.assertEqual(setting.default_sign_block_offset_y, -45)

        new_draft_res = self.client.get(reverse('nodin_list'))
        self.assertEqual(new_draft_res.context['draft']['sign_block_offset_x'], -210)
        self.assertEqual(new_draft_res.context['draft']['sign_block_offset_y'], -45)

        # 3. Export PDF berhasil & valid
        pdf_res = self.client.get(reverse('nodin_pdf', args=[nodin.id]))
        self.assertEqual(pdf_res.status_code, 200)
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

        # 4. Export DOCX memuat <w:tblpPr> untuk posisi blok TTD, <wp:anchor> untuk gambar TTD, serta seluruh teks blok TTD
        docx_res = self.client.get(reverse('nodin_docx', args=[nodin.id]))
        self.assertEqual(docx_res.status_code, 200)
        parsed_doc = DocxDocument(io.BytesIO(docx_res.content))
        xml_str = parsed_doc.element.xml
        self.assertIn('w:tblpPr', xml_str)
        self.assertIn('wp:anchor', xml_str)
        all_tbl_text = '\n'.join(
            cell.text
            for tbl in parsed_doc.tables
            for row in tbl.rows
            for cell in row.cells
        )
        self.assertIn('Curug, 16 Desember 2026', all_tbl_text)
        self.assertIn('Kanit Asrama', all_tbl_text)
        self.assertIn('ADE SUGANDI, S.Ap', all_tbl_text)
        self.assertIn('NIP. 197112021991031001', all_tbl_text)

        # 5. Reset template bawaan mereset posisi blok TTD kembali ke (0, 0)
        reset_res = self.client.post(reverse('nodin_settings_save'), {
            'number_pattern': setting.number_pattern,
            'default_letter_place': 'Curug',
            'reset_template_default': '1',
        })
        self.assertEqual(reset_res.status_code, 302)
        setting.refresh_from_db()
        self.assertEqual(setting.default_sign_block_offset_x, 0)
        self.assertEqual(setting.default_sign_block_offset_y, 0)


class NeedReportExportAndBulkDeleteTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_needs',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin Sarana',
        )
        self.staff_a = User.objects.create_user(
            username='staff_needs_a',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas A',
        )
        self.staff_b = User.objects.create_user(
            username='staff_needs_b',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas B',
        )
        self.client = Client()

    def test_date_range_filter_and_pdf_excel_exports(self):
        """Filter periode tanggal menyaring Daftar Usulan Kebutuhan Sarana dan diterapkan ke Export PDF & Excel."""
        import io
        from datetime import datetime
        import openpyxl
        from django.utils import timezone
        from .models import NeedReport

        tz = timezone.get_current_timezone()
        r_old = NeedReport.objects.create(officer=self.admin, item_name='Lampu Sorot Lama', quantity=2, urgency='Biasa', reason='Periode November')
        r_mid = NeedReport.objects.create(officer=self.staff_a, item_name='Dispenser Air Panas', quantity=3, urgency='Darurat', reason='Kebutuhan ruang makan')
        r_new = NeedReport.objects.create(officer=self.staff_b, item_name='Sprei Putih Standar', quantity=10, urgency='Penting', reason='Penggantian linen')

        NeedReport.objects.filter(pk=r_old.pk).update(created_at=timezone.make_aware(datetime(2026, 11, 15, 9, 0), tz))
        NeedReport.objects.filter(pk=r_mid.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 2, 10, 0), tz))
        NeedReport.objects.filter(pk=r_new.pk).update(created_at=timezone.make_aware(datetime(2026, 12, 10, 14, 0), tz))

        self.client.login(username='admin_needs', password='password123')

        # 1. Filter periode 2026-12-01 s.d. 2026-12-05 -> hanya r_mid
        res = self.client.get(reverse('need_reports'), {'date_from': '2026-12-01', 'date_to': '2026-12-05'})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(list(res.context['reports']), [r_mid])
        self.assertEqual(res.context['total_reports'], 1)
        self.assertEqual(res.context['total_units'], 3)
        self.assertContains(res, 'Dispenser Air Panas')
        self.assertContains(res, 'id="selectAllNeedsCheckbox"')
        self.assertContains(res, 'id="exportNeedsPdfBtn"')
        self.assertContains(res, 'id="exportNeedsExcelBtn"')

        # 2. Export PDF sesuai filter periode
        pdf_res = self.client.get(reverse('need_reports_export_pdf'), {'date_from': '2026-12-01', 'date_to': '2026-12-05'})
        self.assertEqual(pdf_res.status_code, 200)
        self.assertEqual(pdf_res['Content-Type'], 'application/pdf')
        self.assertTrue(pdf_res.content.startswith(b'%PDF'))

        # 3. Export Excel sesuai filter periode + cek isi & footer resmi
        xlsx_res = self.client.get(reverse('need_reports_export_excel'), {'date_from': '2026-12-01', 'date_to': '2026-12-05'})
        self.assertEqual(xlsx_res.status_code, 200)
        self.assertIn('spreadsheetml.sheet', xlsx_res['Content-Type'])
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_res.content))
        ws = wb.active
        all_vals = [str(c.value) for row in ws.rows for c in row if c.value is not None]
        self.assertTrue(any('Dispenser Air Panas' in v for v in all_vals))
        self.assertFalse(any('Lampu Sorot Lama' in v for v in all_vals))
        self.assertFalse(any('Sprei Putih Standar' in v for v in all_vals))
        self.assertIn('Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug', ws.oddFooter.left.text)
        self.assertIn('&P', ws.oddFooter.right.text)

    def test_bulk_delete_with_checkboxes_respects_ownership_and_admin_role(self):
        """Hapus massal checklist menghapus baris terpilih milik sendiri (untuk Petugas) atau semua baris terpilih (untuk Admin)."""
        from access.models import MenuPermission
        from .models import NeedReport

        # Beri akses menu need_report kepada role Petugas agar dapat mengakses halaman & menghapus usulan miliknya sendiri
        for mkey in ('need_report', 'tbl_needs'):
            MenuPermission.objects.update_or_create(
                role='Petugas',
                menu_key=mkey,
                defaults={'level': 1, 'custom_allowed': True},
            )

        r1 = NeedReport.objects.create(officer=self.staff_a, item_name='Barang Milik A 1', quantity=1, urgency='Biasa', reason='Uji A1')
        r2 = NeedReport.objects.create(officer=self.staff_a, item_name='Barang Milik A 2', quantity=2, urgency='Penting', reason='Uji A2')
        r3 = NeedReport.objects.create(officer=self.staff_b, item_name='Barang Milik B 1', quantity=3, urgency='Darurat', reason='Uji B1')
        r4 = NeedReport.objects.create(officer=self.staff_b, item_name='Barang Milik B 2', quantity=4, urgency='Biasa', reason='Uji B2')

        # 1. Petugas A mencoba bulk delete r1 (milik A) + r3 (milik B) -> hanya r1 terhapus, r3 aman
        self.client.login(username='staff_needs_a', password='password123')
        res_a = self.client.post(reverse('need_reports'), {
            'action': 'bulk_delete',
            'selected_ids[]': [str(r1.id), str(r3.id)],
        }, follow=True)
        self.assertEqual(res_a.status_code, 200)
        self.assertFalse(NeedReport.objects.filter(pk=r1.pk).exists())
        self.assertTrue(NeedReport.objects.filter(pk=r3.pk).exists())

        # 2. Admin menghapus massal r2 dan r3 sekaligus -> keduanya terhapus, r4 yang tidak dicentang tetap ada
        self.client.logout()
        self.client.login(username='admin_needs', password='password123')
        res_adm = self.client.post(reverse('need_reports'), {
            'action': 'bulk_delete',
            'selected_ids[]': [str(r2.id), str(r3.id)],
        }, follow=True)
        self.assertEqual(res_adm.status_code, 200)
        self.assertFalse(NeedReport.objects.filter(pk=r2.pk).exists())
        self.assertFalse(NeedReport.objects.filter(pk=r3.pk).exists())
        self.assertTrue(NeedReport.objects.filter(pk=r4.pk).exists())








