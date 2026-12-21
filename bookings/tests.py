from django.test import TestCase



from django.core.exceptions import ValidationError



from django.contrib.auth import get_user_model



from rest_framework.test import APIClient



from datetime import date, timedelta



from rooms.models import Building, Room, Bed, RoomHistory



from .models import BookingRequest, Reservation, BedNight, TOAssignment, ActualCheckout, BookingSetting



from .services import create_reservation_atomic, process_auto_checkin_checkout







User = get_user_model()











class BookingCollisionAndStatusTest(TestCase):



    def setUp(self):



        self.building = Building.objects.create(name='Tetuko', room_type='Standard', visible=True)



        self.room = Room.objects.create(building=self.building, number='101', key='Tetuko-101')



        self.room2 = Room.objects.create(building=self.building, number='102', key='Tetuko-102')



        self.bed = Bed.objects.create(room=self.room, code='A')



        self.bed_b = Bed.objects.create(room=self.room, code='B')



        self.bed_r2 = Bed.objects.create(room=self.room2, code='A')



        self.admin = User.objects.create_superuser(username='admin_booking', password='password123', role='admin')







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



            check_out=check_out,



            occupy_now=True



        )



        self.assertIsNotNone(rsv1.id)







        # Kartu kamar & bed langsung terisi



        self.bed.refresh_from_db()



        self.room.refresh_from_db()



        self.assertTrue(self.bed.is_occupied)



        self.assertEqual(self.bed.current_occupant, 'Tamu 1')



        self.assertEqual(self.room.status, Room.STATUS_TERISI)



        self.assertIn('Tamu 1', self.room.occupant_summary)







        # Pemesanan kedua pada rentang tanggal yang bersinggungan harus gagal



        with self.assertRaises(ValidationError):



            create_reservation_atomic(



                guest_name='Tamu 2 (Konflik)',



                room=self.room,



                bed=self.bed,



                check_in=date(2026, 11, 12),



                check_out=date(2026, 11, 17)



            )







    def test_public_booking_always_starts_with_status_menunggu(self):



        """



        Pemesanan dari tautan publik (/api/bookings/public/) TIDAK otomatis dikonfirmasi,



        melainkan selalu berstatus 'Menunggu' sampai dikonfirmasi Admin/Petugas.



        """



        client = APIClient(enforce_csrf_checks=True)



        client.login(username='admin_booking', password='password123')







        today = date.today()



        res = client.post(



            '/api/bookings/public/',



            {



                'requester_name': 'Putra Bangkit W',



                'requester_wa': '081299998888',



                'requester_nik': '3603123456780001',



                'institution_address': 'Kemenhub',



                'check_in': (today - timedelta(days=1)).isoformat(),



                'check_out': (today + timedelta(days=1)).isoformat(),



                'room_type_preference': 'Standard',



                'rooms_requested': 2,



            },



            format='json'



        )



        self.assertEqual(res.status_code, 200)



        self.assertEqual(res.data['status'], BookingRequest.STATUS_MENUNGGU)







        # Sebelum dikonfirmasi admin, kartu kamar masih kosong



        self.bed.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)







        # Admin melakukan konfirmasi dan ceklist 2 nomor kamar sesuai jumlah pesanan (2 kamar)



        booking = BookingRequest.objects.get(code=res.data['booking_code'])



        client_auth = APIClient()



        client_auth.force_authenticate(user=self.admin)



        res_confirm = client_auth.post(



            f'/api/bookings/{booking.id}/confirm/',



            {



                'bed_ids': [self.bed.id, self.bed_r2.id],



                'room_ids': [self.room.id, self.room2.id],



                'extra_bed': False,



            },



            format='json'



        )



        self.assertEqual(res_confirm.status_code, 200)







        booking.refresh_from_db()



        self.assertEqual(booking.status, BookingRequest.STATUS_KONFIRMASI)







        self.bed.refresh_from_db()



        self.bed_r2.refresh_from_db()



        self.room.refresh_from_db()



        self.room2.refresh_from_db()



        self.assertTrue(self.bed.is_occupied)



        self.assertTrue(self.bed_r2.is_occupied)



        self.assertEqual(self.room.status, Room.STATUS_TERISI)



        self.assertEqual(self.room2.status, Room.STATUS_TERISI)



        self.assertEqual(self.room.occupant_summary, 'Putra Bangkit W')



        self.assertEqual(self.room2.occupant_summary, 'Putra Bangkit W')







        # Cek status pemesanan via NIK (16 digit) maupun Kode Reservasi



        res_status_nik = client.get('/api/bookings/public/status/?q=3603123456780001')



        self.assertEqual(res_status_nik.status_code, 200)



        item = res_status_nik.data['results'][0]



        self.assertTrue(item['is_confirmed'])



        self.assertEqual(item['total_tagihan'], 2 * 2 * 250000)  # 2 kamar x 2 malam x Rp 250.000







        rsv_code = item['reservation_codes'][0]



        res_status_rsv = client.get(f'/api/bookings/public/status/?q={rsv_code}')



        self.assertEqual(res_status_rsv.status_code, 200)



        self.assertEqual(res_status_rsv.data['results'][0]['booking_code'], booking.code)







        # Unduh / lihat halaman Invoice publik



        res_inv = self.client.get(item['invoice_download_url'])



        self.assertEqual(res_inv.status_code, 200)
        inv_html = res_inv.content.decode('utf-8')
        self.assertIn('INVOICE SEWA KAMAR', inv_html)
        self.assertIn('Informasi Pembayaran &amp; Check-In:', inv_html)
        self.assertIn('Petugas Administrasi Asrama,', inv_html)
        self.assertIn('ASRAMA BP3 CURUG', inv_html)







    def test_public_booking_nik_must_be_16_digits(self):



        """



        NIK pada form publik wajib tepat 16 digit angka.



        """



        client = APIClient()



        res_invalid = client.post(



            '/api/bookings/public/',



            {



                'requester_name': 'Andi',



                'requester_wa': '08123456789',



                'requester_nik': '12345',



                'check_in': '2026-12-01',



                'check_out': '2026-12-03',



                'room_type_preference': 'Standard',



            },



            format='json'



        )



        self.assertEqual(res_invalid.status_code, 400)



        self.assertIn('16 digit', res_invalid.data['error'])







    def test_booking_pages_render_without_error_and_availability_grouped_by_building(self):



        """



        Pastikan halaman /pesan-kamar/, /pemesanan/daftar/, dan /pemesanan/checkout-aktual/



        merender dengan status 200 OK, serta /api/availability/ mengembalikan struktur gedung & nomor kamar.



        """



        self.client.force_login(self.admin)



        res_public = self.client.get('/pesan-kamar/')



        self.assertEqual(res_public.status_code, 200)



        html = res_public.content.decode('utf-8')



        self.assertNotIn('Lihat Mapping Kamar', html)



        self.assertNotIn('Daftar Pemesanan', html)



        self.assertNotIn('req_bed_id', html)



        self.assertIn('maxlength="16"', html)







        res_avail = self.client.get('/api/availability/?from=2026-12-10&to=2026-12-12&room_type=Standard')



        self.assertEqual(res_avail.status_code, 200)



        avail_data = res_avail.json()



        self.assertEqual(avail_data['available_rooms_count'], 2)



        self.assertEqual(len(avail_data['buildings']), 1)



        self.assertEqual(avail_data['buildings'][0]['building_name'], 'Tetuko')



        self.assertEqual(len(avail_data['buildings'][0]['rooms']), 2)







        res_list = self.client.get('/pemesanan/daftar/')



        self.assertEqual(res_list.status_code, 200)







        res_checkout = self.client.get('/pemesanan/checkout-aktual/')



        self.assertEqual(res_checkout.status_code, 200)







    def test_training_officer_quota_request_confirm_shared_link_and_manage_participants(self):



        """



        Uji alur lengkap Training Officer (TO):



        1. Label role TO adalah 'Training Officer (TO)'.



        2. TO mengajukan request kuota kamar dengan periode, nama diklat, type kamar,



           kapasitas (Sharing Room / Single Room), dan aturan penghuni (Sesama Jenis / Beda Jenis Kelamin).



        3. Admin mengonfirmasi dengan memilih Lokasi Gedung & Nomor Kamar yang tersedia.



        4. TO mendapatkan Link khusus (/diklat/<share_token>/) berisi Form Daftar Nama Penghuni Asrama / Peserta Diklat.



        5. Calon penghuni mengisi form (Nama Lengkap, Jenis Kelamin, Unit Kerja/Alamat, No HP/WA) dan memilih nomor kamar.



        6. Validasi Sesama Jenis pada Sharing Room berjalan sesuai aturan.



        7. TO dapat memindahkan dan menghapus calon nama penghuni pada link tersebut.



        """



        to_user = User.objects.create_user(



            username='to_officer',



            password='password123',



            full_name='Bapak TO Diklat',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )



        self.assertEqual(to_user.get_role_display(), 'Training Officer (TO)')







        to_client = APIClient()



        to_client.force_authenticate(user=to_user)







        # 1. TO mengajukan request kuota 2 kamar Sharing Room & Sesama Jenis



        res_create = to_client.post(



            '/api/bookings/to-requests/',



            {



                'training_name': 'Diklat ATC Angkatan X',



                'check_in': (date.today() - timedelta(days=1)).isoformat(),



                'check_out': (date.today() + timedelta(days=5)).isoformat(),



                'room_type_preference': 'Standard',



                'rooms_requested': 2,



                'fill_mode': 'Sharing Room',



                'gender_split': 'Sesama Jenis',



                'note': 'Mohon gedung Tetuko',



            },



            format='json',



        )



        self.assertEqual(res_create.status_code, 201)



        to_id = res_create.data['id']







        # 2. Admin mengonfirmasi dengan memilih 2 kamar (room & room2)



        admin_client = APIClient()



        admin_client.force_authenticate(user=self.admin)



        res_confirm = admin_client.post(



            f'/api/bookings/to-requests/{to_id}/confirm/',



            {



                'room_ids': [self.room.id, self.room2.id],



            },



            format='json',



        )



        self.assertEqual(res_confirm.status_code, 200)



        share_token = res_confirm.data['share_token']



        share_path = res_confirm.data['share_path']



        self.assertTrue(share_token)







        # Pastikan halaman Role TO (/pemesanan/diklat-to/) menampilkan Toggle Form & Tabel Kelola Peserta



        self.client.force_login(to_user)



        res_to_page = self.client.get('/pemesanan/diklat-to/')



        self.assertEqual(res_to_page.status_code, 200)



        html_to_page = res_to_page.content.decode('utf-8')



        self.assertIn('btnSubFormToggle-', html_to_page)



        self.assertIn('Tabel Daftar Peserta Diklat yang Masuk', html_to_page)







        # Pastikan link share peserta (/diklat/<share_token>/) HANYA berisi Form & Lihat Daftar Penghuni



        # dan SAMA SEKALI TIDAK menampilkan tombol Pindah Kamar maupun Hapus (meskipun dibuka di browser TO)



        res_shared_to = self.client.get(share_path)



        self.assertEqual(res_shared_to.status_code, 200)



        html_shared = res_shared_to.content.decode('utf-8')



        self.assertIn('Diklat ATC Angkatan X', html_shared)



        self.assertIn('Form Daftar Nama Penghuni Asrama / Peserta Diklat', html_shared)



        self.assertIn('Lihat Daftar Penghuni', html_shared)



        self.assertNotIn('Aksi TO', html_shared)



        self.assertNotIn('deleteParticipant', html_shared)



        self.assertNotIn('openMoveModal', html_shared)







        public_client = APIClient()



        res_shared_public = public_client.get(share_path)



        self.assertEqual(res_shared_public.status_code, 200)



        html_pub = res_shared_public.content.decode('utf-8')



        self.assertIn('Form Daftar Nama Penghuni Asrama / Peserta Diklat', html_pub)



        self.assertIn('Lihat Daftar Penghuni', html_pub)



        self.assertNotIn('Aksi TO', html_pub)



        self.assertNotIn('deleteParticipant', html_pub)



        self.assertNotIn('openMoveModal', html_pub)







        # Pastikan endpoint QR Code PNG berfungsi tanpa CDN eksternal



        res_qr = public_client.get(f'/diklat/{share_token}/qr.png')



        self.assertEqual(res_qr.status_code, 200)



        self.assertEqual(res_qr['Content-Type'], 'image/png')



        self.assertTrue(res_qr.content.startswith(b'\x89PNG'))







        # 3. Peserta 1 (Laki-laki) mengisi form di Room 1 Bed A



        res_p1 = public_client.post(



            f'/api/diklat/{share_token}/participants/',



            {



                'guest_name': 'Rizky Pratama',



                'gender': 'Laki-laki',



                'institution': 'AirNav Cabang Surabaya',



                'guest_wa': '08111222333',



                'bed_id': self.bed.id,



            },



            format='json',



        )



        self.assertEqual(res_p1.status_code, 201)



        rsv1_id = res_p1.data['rsv_id']







        self.bed.refresh_from_db()



        self.assertTrue(self.bed.is_occupied)



        self.assertEqual(self.bed.current_occupant, 'Rizky Pratama')







        # 4. Peserta 2 (Perempuan) mencoba masuk ke Room 1 Bed B -> Ditolak karena ketentuan Sesama Jenis



        res_p2_invalid = public_client.post(



            f'/api/diklat/{share_token}/participants/',



            {



                'guest_name': 'Siti Aisyah',



                'gender': 'Perempuan',



                'institution': 'UPBU Kelas I',



                'guest_wa': '08222333444',



                'bed_id': self.bed_b.id,



            },



            format='json',



        )



        self.assertEqual(res_p2_invalid.status_code, 400)



        self.assertIn('Sesama Jenis', res_p2_invalid.data['error'])







        # 5. Peserta 2 (Perempuan) memilih Room 2 Bed A -> Berhasil



        res_p2_valid = public_client.post(



            f'/api/diklat/{share_token}/participants/',



            {



                'guest_name': 'Siti Aisyah',



                'gender': 'Perempuan',



                'institution': 'UPBU Kelas I',



                'guest_wa': '08222333444',



                'bed_id': self.bed_r2.id,



            },



            format='json',



        )



        self.assertEqual(res_p2_valid.status_code, 201)



        rsv2_id = res_p2_valid.data['rsv_id']







        # 6. Peserta (tanpa login TO) TIDAK DAPAT mendaftar ulang / pindah kamar sendiri



        res_p1_duplicate = public_client.post(



            f'/api/diklat/{share_token}/participants/',



            {



                'guest_name': 'Rizky Pratama',



                'gender': 'Laki-laki',



                'institution': 'AirNav Cabang Surabaya',



                'guest_wa': '08111222333',



                'bed_id': self.bed_b.id,



            },



            format='json',



        )



        self.assertEqual(res_p1_duplicate.status_code, 400)



        self.assertIn('pindah kamar sendiri', res_p1_duplicate.data['error'])







        res_move_unauthorized = public_client.post(



            f'/api/diklat/{share_token}/participants/{rsv1_id}/manage/',



            {



                'action': 'move',



                'target_bed_id': self.bed_b.id,



            },



            format='json',



        )



        self.assertEqual(res_move_unauthorized.status_code, 403)







        # 7. Hanya TO yang dapat memindahkan Peserta 1 dari Room 1 Bed A ke Room 1 Bed B



        res_move = to_client.post(



            f'/api/diklat/{share_token}/participants/{rsv1_id}/manage/',



            {



                'action': 'move',



                'target_bed_id': self.bed_b.id,



            },



            format='json',



        )



        self.assertEqual(res_move.status_code, 200)



        self.bed.refresh_from_db()



        self.bed_b.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)



        self.assertTrue(self.bed_b.is_occupied)



        self.assertEqual(self.bed_b.current_occupant, 'Rizky Pratama')







        # 8. Hanya TO yang dapat menghapus Peserta 2 dari Room 2 Bed A



        res_delete = to_client.post(



            f'/api/diklat/{share_token}/participants/{rsv2_id}/manage/',



            {



                'action': 'delete',



            },



            format='json',



        )



        self.assertEqual(res_delete.status_code, 200)



        self.bed_r2.refresh_from_db()



        self.assertFalse(self.bed_r2.is_occupied)



        self.assertEqual(self.bed_r2.current_occupant, '')







    def test_to_participants_export_pdf_and_excel(self):



        """



        Uji fitur export data peserta diklat ke PDF dan Excel:



        - Pemilihan baris dan kolom yang akan diexport



        - Penambahan kolom TTD pada akhir kolom



        - Nama Diklat sebagai judul tabel dan file export



        - Nama TO tepat di atas kolom terakhir



        - Format font 14, spasi 1.8, header center kapital



        """



        import datetime



        to_user = User.objects.create_user(



            username='to_export_user',



            password='password123',



            full_name='Bambang Training Officer',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )



        to_req = TOAssignment.objects.create(



            to_user=to_user,



            code='TO-TEST-001',



            training_name='Diklat Navigasi Udara Angkatan V',



            check_in=date(2026, 11, 1),



            check_out=date(2026, 11, 5),



            rooms_requested=1,



            status=TOAssignment.STATUS_KONFIRMASI,



        )



        to_req.rooms.add(self.room)







        # Buat peserta



        rsv = Reservation.objects.create(



            code='RSV-EXP-001',



            room=self.room,



            bed=self.bed,



            guest_name='Peserta Uji Export',



            gender='Laki-laki',



            institution='Balai Diklat Penerbangan',



            guest_wa='081234567899',



            check_in=to_req.check_in,



            check_out=to_req.check_out,



            status=BookingRequest.STATUS_KONFIRMASI,



        )







        # 1. Export Excel (.xlsx) dengan kolom kustom dan kolom TTD



        res_excel = self.client.get(



            '/diklat/export/',



            {



                'token': to_req.share_token,



                'format': 'excel',



                'columns': 'no,name,gender,institution,room',



                'include_ttd': '1',



            }



        )



        self.assertEqual(res_excel.status_code, 200)



        self.assertEqual(res_excel['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')



        self.assertIn('Diklat_Navigasi_Udara_Angkatan_V', res_excel['Content-Disposition'])



        self.assertTrue(len(res_excel.content) > 1000)







        import openpyxl, io



        wb = openpyxl.load_workbook(io.BytesIO(res_excel.content))



        ws = wb.active



        self.assertEqual(str(ws.page_setup.paperSize), str(ws.PAPERSIZE_A4))



        self.assertEqual(ws.page_setup.orientation, ws.ORIENTATION_LANDSCAPE)



        self.assertEqual(ws.print_title_rows.replace('$', ''), '1:4')



        self.assertEqual(round(ws.page_margins.bottom, 2), 0.59) # Margin bawah 1.5 cm (0.59 inci)



        self.assertEqual(ws.row_dimensions[5].height, 425.0) # Full page bila peserta < 20 baris



        # Judul 'DAFTAR PESERTA DIKLAT' tanpa titik dua



        self.assertEqual(ws.cell(row=1, column=1).value, "DAFTAR PESERTA DIKLAT NAVIGASI UDARA ANGKATAN V")



        # Kolom TTD kosong tanpa angka dan tanpa titik-titik



        self.assertIn(ws.cell(row=5, column=6).value, (None, ''))







        # 2. Export PDF (.pdf) dengan kolom kustom dan kolom TTD



        res_pdf = self.client.get(



            '/diklat/export/',



            {



                'token': to_req.share_token,



                'format': 'pdf',



                'columns': 'no,name,gender,wa,room',



                'include_ttd': '1',



            }



        )



        self.assertEqual(res_pdf.status_code, 200)



        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')



        self.assertIn('Diklat_Navigasi_Udara_Angkatan_V', res_pdf['Content-Disposition'])



        self.assertTrue(len(res_pdf.content) > 1000)







        # 3. Export dengan filter baris spesifik



        res_excel_filtered = self.client.get(



            '/diklat/export/',



            {



                'token': to_req.share_token,



                'format': 'excel',



                'selected_rsv_ids': str(rsv.id),



                'include_ttd': '1',



            }



        )



        self.assertEqual(res_excel_filtered.status_code, 200)







        # 4. Uji Pemecahan Lembar & Penomoran Kamar yang Sama:



        # Peserta dengan kamar yang sama dijadikan satu nomor urut



        paired_participants = [



            {



                'guest_name': f'Peserta Diklat {i}',



                'gender': 'Laki-laki',



                'institution': 'BP3',



                'guest_wa': '081234',



                'building_name': 'Gatotkaca',



                'room_key': str(100 + (i + 1) // 2),



                'bed_code': 'A' if i % 2 == 1 else 'B'



            }



            for i in range(1, 26)



        ]



        from bookings.export_utils import generate_to_participants_excel, generate_to_participants_pdf



        excel_25 = generate_to_participants_excel(to_req, paired_participants, include_ttd=True)



        wb_25 = openpyxl.load_workbook(io.BytesIO(excel_25))



        ws_25 = wb_25.active



        self.assertEqual(len(ws_25.row_breaks), 1)



        self.assertEqual(ws_25.row_breaks.brk[0].id, 24) # Row break tepat setelah baris ke-20 peserta (baris excel 24)



        self.assertEqual(ws_25.row_dimensions[5].height, 21.25) # Lembar 1: 20 baris



        self.assertEqual(ws_25.row_dimensions[25].height, 21.25)  # Lembar 2: 5 baris (425 / 5 = 85.0 full page)







        # Verifikasi bahwa penghuni di kamar 101 (baris excel 5 dan 6) dijadikan satu nomor (merged A5:A6)



        merged_str = [str(r) for r in ws_25.merged_cells.ranges]



        self.assertIn('A5:A6', merged_str)



        self.assertEqual(ws_25.cell(row=5, column=1).value, 1)



        self.assertEqual(ws_25.cell(row=7, column=1).value, 2)



        # Kolom TTD tidak menggunakan angka dan titik-titik



        self.assertIn(ws_25.cell(row=5, column=7).value, (None, ''))







        pdf_25 = generate_to_participants_pdf(to_req, paired_participants, include_ttd=True)



        self.assertTrue(len(pdf_25) > 1000)



        self.assertIn(b'/Count 2', pdf_25) # Menghasilkan tepat 2 lembar (20 di lembar 1, 5 di lembar 2)







        pdf_10 = generate_to_participants_pdf(to_req, paired_participants[:10])



        self.assertIn(b'/Count 1', pdf_10) # 10 peserta pas dalam 1 lembar penuh (full page)

    def test_reservation_export_excel_with_custom_title_and_row_selection(self):
        """
        Uji export Daftar Reservasi Kamar ke Excel:
        - Pemilihan baris yang diinginkan (checklist / selected_ids)
        - Kustomisasi judul dokumen export (dapat mengganti judul)
        - Pemilihan kolom dan kolom TTD
        - Hasil export sama seperti menu TO (A4 Landscape, 1:4 title rows, full colour, bottom margin 1.5 cm)
        """
        self.client.force_login(self.admin)

        rsv1 = Reservation.objects.create(
            guest_name='Budi Santoso',
            gender='Laki-laki',
            institution='Kemenhub',
            guest_wa='0811111111',
            room=self.room,
            bed=self.bed,
            check_in=date(2026, 11, 10),
            check_out=date(2026, 11, 15),
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        rsv2 = Reservation.objects.create(
            guest_name='Siti Rahma',
            gender='Perempuan',
            institution='BP3 Curug',
            guest_wa='0822222222',
            room=self.room,
            bed=self.bed_b,
            check_in=date(2026, 11, 10),
            check_out=date(2026, 11, 15),
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        rsv3 = Reservation.objects.create(
            guest_name='Tamu Tidak Terpilih',
            gender='Laki-laki',
            institution='Swasta',
            guest_wa='0833333333',
            room=self.room2,
            bed=self.bed_r2,
            check_in=date(2026, 11, 10),
            check_out=date(2026, 11, 15),
            status=BookingRequest.STATUS_KONFIRMASI,
        )

        custom_title = "DAFTAR TAMU VIP GUEST HOUSE CURUG"

        res = self.client.post('/pemesanan/reservasi/export/', {
            'format': 'excel',
            'title': custom_title,
            'selected_ids': f"{rsv1.id},{rsv2.id}",
            'columns': 'no,name,gender,institution,wa,room,check_in,check_out',
            'include_ttd': '1',
        })

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.assertIn('DAFTAR_TAMU_VIP_GUEST_HOUSE_CURUG', res['Content-Disposition'])

        import openpyxl, io
        wb = openpyxl.load_workbook(io.BytesIO(res.content))
        ws = wb.active

        self.assertEqual(str(ws.page_setup.paperSize), str(ws.PAPERSIZE_A4))
        self.assertEqual(ws.page_setup.orientation, ws.ORIENTATION_LANDSCAPE)
        self.assertEqual(ws.print_title_rows.replace('$', ''), '1:4')
        self.assertEqual(round(ws.page_margins.bottom, 2), 0.59) # Margin bawah 1.5 cm

        # Judul dokumen pada cell A1 sesuai judul kustom yang diinputkan pengguna
        self.assertEqual(ws.cell(row=1, column=1).value, custom_title)

        # Baris tamu terpilih rsv1 dan rsv2 ada, tetapi rsv3 tidak ada
        guest_names = [ws.cell(row=r, column=2).value for r in range(5, 7)]
        self.assertIn('Budi Santoso', guest_names)
        self.assertIn('Siti Rahma', guest_names)
        self.assertNotIn('Tamu Tidak Terpilih', [ws.cell(row=r, column=2).value for r in range(5, 10) if ws.cell(row=r, column=2).value])

        # Kolom TTD ada di akhir kolom (kolom ke-9) dan bernilai kosong
        self.assertIn(ws.cell(row=5, column=9).value, (None, ''))

    def test_reservation_export_pdf_with_custom_title_and_row_selection(self):
        """
        Uji export Daftar Reservasi Kamar ke PDF:
        - Pemilihan baris yang diinginkan
        - Kustomisasi judul dokumen export
        - Content-Type application/pdf dan Content-Disposition
        """
        self.client.force_login(self.admin)

        rsv1 = Reservation.objects.create(
            guest_name='Ahmad Dahlan',
            gender='Laki-laki',
            institution='Kemenhub',
            room=self.room,
            bed=self.bed,
            check_in=date(2026, 11, 10),
            check_out=date(2026, 11, 15),
            status=BookingRequest.STATUS_KONFIRMASI,
        )

        custom_title = "DAFTAR TAMU VIP ASRAMA ARJUNA"

        res = self.client.post('/pemesanan/reservasi/export/', {
            'format': 'pdf',
            'title': custom_title,
            'selected_ids': str(rsv1.id),
            'columns': 'no,name,gender,room',
            'include_ttd': '0',
        })

        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
        self.assertIn('DAFTAR_TAMU_VIP_ASRAMA_ARJUNA', res['Content-Disposition'])
        self.assertTrue(len(res.content) > 1000)

    def test_reservation_export_unauthorized(self):
        """
        Pengguna belum login atau tanpa izin dilarang mengakses export reservasi kamar.
        """
        self.client.logout()
        res = self.client.get('/pemesanan/reservasi/export/', {'format': 'excel'})
        self.assertEqual(res.status_code, 403)

    def test_to_quota_delete_api_by_admin_and_permission(self):



        """



        Pengujian API Hapus Request Kuota Kamar TO:



        - Admin/Petugas dapat menghapus request kuota yang masuk beserta pembersihan reservasi dan kamar



        - Pengguna non-admin/petugas ditolak (403 Forbidden)



        """



        import datetime



        to_user = User.objects.create_user(



            username='to_del_user',



            password='password123',



            full_name='TO Delete Tester',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )



        regular_user = User.objects.create_user(



            username='regular_guest_del',



            password='password123',



            role='user',



            status=User.STATUS_ACTIVE,



        )







        to_req = TOAssignment.objects.create(



            to_user=to_user,



            code='TO-DEL-001',



            training_name='Diklat Aviation Security',



            check_in=date(2026, 12, 1),



            check_out=date(2026, 12, 5),



            rooms_requested=1,



            status=TOAssignment.STATUS_KONFIRMASI,



        )



        to_req.rooms.add(self.room)







        # Buat reservasi & BedNight



        rsv = Reservation.objects.create(



            code='RSV-DEL-001',



            to_assignment=to_req,



            room=self.room,



            bed=self.bed,



            guest_name='Peserta Hapus',



            gender='Laki-laki',



            check_in=to_req.check_in,



            check_out=to_req.check_out,



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        BedNight.objects.create(bed=self.bed, date=to_req.check_in, reservation=rsv)



        self.bed.is_occupied = True



        self.bed.current_occupant = 'Peserta Hapus'



        self.bed.save()







        # 1. User biasa mencoba menghapus -> 403 Forbidden



        self.client.login(username='regular_guest_del', password='password123')



        res_fail = self.client.delete(f'/api/bookings/to-requests/{to_req.id}/delete/')



        self.assertEqual(res_fail.status_code, 403)



        self.assertTrue(TOAssignment.objects.filter(id=to_req.id).exists())







        # 2. Admin menghapus -> 200 OK



        self.client.login(username='admin_booking', password='password123')



        res_ok = self.client.delete(f'/api/bookings/to-requests/{to_req.id}/delete/')



        self.assertEqual(res_ok.status_code, 200)



        self.assertFalse(TOAssignment.objects.filter(id=to_req.id).exists())



        self.assertFalse(Reservation.objects.filter(id=rsv.id).exists())



        self.assertFalse(BedNight.objects.filter(reservation_id=rsv.id).exists())



        self.bed.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)

    def test_to_quota_update_training_name_by_admin(self):
        """
        Pengujian API Ubah Nama Diklat oleh Admin/Petugas:
        1. Pengguna non-staff (user biasa) ditolak (403 Forbidden).
        2. Admin berhasil mengubah nama diklat (200 OK).
        3. Seluruh reservasi peserta yang terhubung otomatis tersinkronisasi nama diklat barunya.
        4. Validasi nama diklat kosong ditolak (400 Bad Request).
        """
        to_user = User.objects.create_user(
            username='to_edit_name_user',
            password='password123',
            full_name='TO Name Editor',
            role=User.TO,
            status=User.STATUS_ACTIVE,
        )
        regular_user = User.objects.create_user(
            username='regular_guest_edit_name',
            password='password123',
            role='user',
            status=User.STATUS_ACTIVE,
        )

        to_req = TOAssignment.objects.create(
            to_user=to_user,
            code='TO-EDIT-001',
            training_name='Diklat Awal Lama',
            check_in=date(2026, 12, 10),
            check_out=date(2026, 12, 15),
            rooms_requested=1,
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        to_req.rooms.add(self.room)

        rsv1 = Reservation.objects.create(
            code='RSV-EDIT-001',
            to_assignment=to_req,
            room=self.room,
            bed=self.bed,
            guest_name='Peserta Satu',
            gender='Laki-laki',
            training_name=to_req.training_name,
            check_in=to_req.check_in,
            check_out=to_req.check_out,
            status='Sudah Dikonfirmasi'
        )

        # 1. User biasa mencoba merubah nama diklat -> 403 Forbidden
        self.client.login(username='regular_guest_edit_name', password='password123')
        res_fail = self.client.post(f'/api/bookings/to-requests/{to_req.id}/update-name/', {
            'training_name': 'Nama Diklat Ilegal'
        }, content_type='application/json')
        self.assertEqual(res_fail.status_code, 403)
        to_req.refresh_from_db()
        self.assertEqual(to_req.training_name, 'Diklat Awal Lama')

        # 2. Admin mencoba mengirim nama kosong -> 400 Bad Request
        self.client.login(username='admin_booking', password='password123')
        res_empty = self.client.post(f'/api/bookings/to-requests/{to_req.id}/update-name/', {
            'training_name': '   '
        }, content_type='application/json')
        self.assertEqual(res_empty.status_code, 400)

        # 3. Admin mengubah nama diklat -> 200 OK
        new_name = 'Diklat Keamanan Penerbangan Tingkat Lanjut'
        res_ok = self.client.post(f'/api/bookings/to-requests/{to_req.id}/update-name/', {
            'training_name': new_name
        }, content_type='application/json')
        self.assertEqual(res_ok.status_code, 200)

        to_req.refresh_from_db()
        self.assertEqual(to_req.training_name, new_name)

        rsv1.refresh_from_db()
        self.assertEqual(rsv1.training_name, new_name)

    def test_to_quota_add_additional_request_same_training_same_period(self):



        """



        Pengujian TO dapat menambah request kuota dengan periode yang sama



        dan diklat yang sama jika masih kekurangan kuota.



        """



        import datetime



        to_user = User.objects.create_user(



            username='to_multi_req',



            password='password123',



            full_name='TO Multi Request',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )



        self.client.login(username='to_multi_req', password='password123')







        check_in = (datetime.date.today() + timedelta(days=20)).strftime('%Y-%m-%d')



        check_out = (datetime.date.today() + timedelta(days=25)).strftime('%Y-%m-%d')







        # Request pertama untuk Diklat X



        res1 = self.client.post('/api/bookings/to-requests/', {



            'training_name': 'Diklat Marshalling Angkatan I',



            'check_in': check_in,



            'check_out': check_out,



            'room_type_preference': 'Standard',



            'rooms_requested': 1,



            'fill_mode': 'Sharing Room',



            'gender_split': 'Sesama Jenis',



            'note': 'Alokasi batch 1',



        }, format='json')



        self.assertEqual(res1.status_code, 201)



        req1_id = res1.data['id']







        # Admin mengonfirmasi request 1 dengan room 1 (self.room)



        admin_client = APIClient()



        admin_client.force_authenticate(user=self.admin)



        confirm_res1 = admin_client.post(f'/api/bookings/to-requests/{req1_id}/confirm/', {



            'room_ids': [self.room.id]



        }, format='json')



        self.assertEqual(confirm_res1.status_code, 200)







        # TO mengajukan request TAMBAHAN dengan periode yang sama dan diklat yang sama



        to_client = APIClient()



        to_client.force_authenticate(user=to_user)



        res2 = to_client.post('/api/bookings/to-requests/', {



            'training_name': 'Diklat Marshalling Angkatan I',



            'check_in': check_in,



            'check_out': check_out,



            'room_type_preference': 'Standard',



            'rooms_requested': 1,



            'fill_mode': 'Sharing Room',



            'gender_split': 'Sesama Jenis',



            'note': 'Penambahan kuota kamar karena kekurangan peserta',



        }, format='json')



        self.assertEqual(res2.status_code, 201)



        req2_id = res2.data['id']



        self.assertEqual(req1_id, req2_id)
        self.assertEqual(res1.data['code'], res2.data['code'])
        self.assertEqual(res2.data['rooms_requested'], 2)
        self.assertTrue(res2.data.get('is_additional_quota'))







        # Admin mengonfirmasi request tambahan dengan room 2 (self.room2) pada nomor reservasi yang sama



        confirm_res2 = admin_client.post(f'/api/bookings/to-requests/{req2_id}/confirm/', {



            'room_ids': [self.room2.id]



        }, format='json')



        self.assertEqual(confirm_res2.status_code, 200)
        self.assertEqual(confirm_res2.data['code'], res1.data['code'])







        to_req1 = TOAssignment.objects.get(id=req1_id)



        to_req2 = TOAssignment.objects.get(id=req2_id)



        self.assertEqual(to_req1.id, to_req2.id)
        self.assertEqual(to_req1.code, to_req2.code)
        self.assertEqual(to_req1.rooms_requested, 2)
        self.assertEqual(set(to_req1.rooms.values_list('id', flat=True)), {self.room.id, self.room2.id})
        self.assertEqual(to_req1.share_token, to_req2.share_token)







    def test_to_quota_expired_auto_hide_logic_and_property(self):



        """



        Pengujian logika kedaluwarsa pada TOAssignment:



        - is_expired bernilai True jika check_out berada di masa lalu



        - Context halaman to_quota_list_view berisi today, active_count, dan expired_count



        """



        import datetime



        to_user = User.objects.create_user(



            username='to_expire_user',



            password='password123',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )



        past_check_in = datetime.date.today() - timedelta(days=10)



        past_check_out = datetime.date.today() - timedelta(days=5)







        expired_to = TOAssignment.objects.create(



            to_user=to_user,



            code='TO-EXP-PAST',



            training_name='Diklat Masa Lalu Selesai',



            check_in=past_check_in,



            check_out=past_check_out,



            rooms_requested=1,



            status=TOAssignment.STATUS_KONFIRMASI,



        )



        self.assertTrue(expired_to.is_expired)







        # Uji view



        self.client.login(username='admin_booking', password='password123')



        res = self.client.get('/pemesanan/diklat-to/')



        self.assertEqual(res.status_code, 200)



        self.assertIn('today', res.context)



        self.assertIn('active_count', res.context)



        self.assertIn('expired_count', res.context)



        self.assertGreaterEqual(res.context['expired_count'], 1)

    def test_to_quota_inline_form_default_hidden(self):
        """
        Pengujian posisi Form Daftar Nama Penghuni Asrama pada halaman Manajemen Kuota TO:
        - Secara default berstatus hidden (disembunyikan) pada saat membuka halaman.
        - Berlaku untuk diklat yang aktif maupun kedaluwarsa.
        """
        import datetime
        to_user = User.objects.create_user(
            username='to_default_hidden_user',
            password='password123',
            role=User.TO,
            status=User.STATUS_ACTIVE,
        )
        active_to = TOAssignment.objects.create(
            to_user=to_user,
            code='TO-ACT-DEFAULT-HIDDEN',
            training_name='Diklat Aktif Baru',
            check_in=datetime.date.today(),
            check_out=datetime.date.today() + timedelta(days=3),
            rooms_requested=1,
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        self.client.login(username='admin_booking', password='password123')
        res = self.client.get('/pemesanan/diklat-to/')
        self.assertEqual(res.status_code, 200)

        # Baris form inline harus ter-render dan memiliki class 'hidden'
        self.assertContains(res, f'id="toInlineFormRow-{active_to.id}"')
        content = res.content.decode('utf-8')
        row_start = content.find(f'id="toInlineFormRow-{active_to.id}"')
        self.assertNotEqual(row_start, -1)
        row_tag = content[row_start:row_start + 400]
        self.assertIn('hidden', row_tag)
        self.assertIn('to-inline-form-row', row_tag)








    def test_booking_delete_api_single_and_bulk(self):



        """



        Pengujian API Hapus Permohonan Pemesanan Masuk (Eksternal / Tamu):



        - Hapus tunggal via /api/bookings/<pk>/delete/



        - Hapus massal (checklist) via /api/bookings/delete/ dengan list ID



        - Pembersihan reservasi, BedNight, dan keterisian kamar/bed



        - Hak akses: ditolak untuk pengguna non-admin/petugas (403)



        """



        import datetime



        user_guest = User.objects.create_user(



            username='guest_bk_del',



            password='password123',



            role='user',



            status=User.STATUS_ACTIVE,



        )







        bk1 = BookingRequest.objects.create(



            requester_name='Tamu Eksternal 1',



            requester_wa='08111111111',



            check_in=date(2026, 12, 10),



            check_out=date(2026, 12, 12),



            rooms_requested=1,



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        rsv1 = Reservation.objects.create(



            code='RSV-BKDEL-1',



            booking_request=bk1,



            room=self.room,



            bed=self.bed,



            guest_name='Tamu Eksternal 1',



            check_in=bk1.check_in,



            check_out=bk1.check_out,



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        BedNight.objects.create(bed=self.bed, date=bk1.check_in, reservation=rsv1)



        self.bed.is_occupied = True



        self.bed.current_occupant = 'Tamu Eksternal 1'



        self.bed.save()







        bk2 = BookingRequest.objects.create(



            requester_name='Tamu Eksternal 2',



            requester_wa='08222222222',



            check_in=date(2026, 12, 15),



            check_out=date(2026, 12, 17),



            rooms_requested=1,



            status=BookingRequest.STATUS_MENUNGGU,



        )







        # 1. Non-admin mencoba menghapus -> 403 Forbidden



        guest_client = APIClient()



        guest_client.force_authenticate(user=user_guest)



        res_fail = guest_client.post('/api/bookings/delete/', {'ids': [bk1.id, bk2.id]}, format='json')



        self.assertEqual(res_fail.status_code, 403)



        self.assertTrue(BookingRequest.objects.filter(id=bk1.id).exists())







        # 2. Admin menghapus via checklist (bulk delete) -> 200 OK



        admin_client = APIClient()



        admin_client.force_authenticate(user=self.admin)



        res_bulk = admin_client.post('/api/bookings/delete/', {'ids': [bk1.id, bk2.id]}, format='json')



        self.assertEqual(res_bulk.status_code, 200)



        self.assertEqual(res_bulk.data['deleted_count'], 2)



        self.assertFalse(BookingRequest.objects.filter(id=bk1.id).exists())



        self.assertFalse(BookingRequest.objects.filter(id=bk2.id).exists())



        self.assertFalse(Reservation.objects.filter(id=rsv1.id).exists())



        self.assertFalse(BedNight.objects.filter(reservation_id=rsv1.id).exists())



        self.bed.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)







        # 3. Pengujian Hapus Tunggal via /api/bookings/<pk>/delete/



        bk3 = BookingRequest.objects.create(



            requester_name='Tamu Eksternal 3',



            requester_wa='08333333333',



            check_in=date(2026, 12, 20),



            check_out=date(2026, 12, 22),



            rooms_requested=1,



            status=BookingRequest.STATUS_MENUNGGU,



        )



        res_single = admin_client.delete(f'/api/bookings/{bk3.id}/delete/')



        self.assertEqual(res_single.status_code, 200)



        self.assertFalse(BookingRequest.objects.filter(id=bk3.id).exists())







    def test_reservation_bulk_checkout_api(self):



        """



        Pengujian API Check-Out Masal pada Daftar Reservasi Kamar Aktif:



        - Check-out masal via /api/reservations/bulk-checkout/



        - Check-out tunggal via /api/reservations/<pk>/checkout/



        - Status berubah menjadi 'Selesai'



        - Bed dikosongkan dan riwayat ActualCheckout & RoomHistory tercatat



        - BedNight dihapus



        - Hak akses ditolak bagi non-admin/petugas (403)



        """



        import datetime



        from .models import ActualCheckout



        from rooms.models import RoomHistory







        user_guest = User.objects.create_user(



            username='guest_co_tester',



            password='password123',



            role='user',



            status=User.STATUS_ACTIVE,



        )







        # Buat 2 reservasi aktif



        rsv1 = Reservation.objects.create(



            code='RSV-CO-001',



            room=self.room,



            bed=self.bed,



            guest_name='Tamu Checkout 1',



            check_in=date(2026, 11, 1),



            check_out=date(2026, 11, 5),



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        BedNight.objects.create(bed=self.bed, date=rsv1.check_in, reservation=rsv1)



        self.bed.is_occupied = True



        self.bed.current_occupant = 'Tamu Checkout 1'



        self.bed.save()







        rsv2 = Reservation.objects.create(



            code='RSV-CO-002',



            room=self.room2,



            bed=self.bed_r2,



            guest_name='Tamu Checkout 2',



            check_in=date(2026, 11, 1),



            check_out=date(2026, 11, 5),



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        BedNight.objects.create(bed=self.bed_r2, date=rsv2.check_in, reservation=rsv2)



        self.bed_r2.is_occupied = True



        self.bed_r2.current_occupant = 'Tamu Checkout 2'



        self.bed_r2.save()







        # 1. Non-admin mencoba checkout -> 403 Forbidden



        guest_client = APIClient()



        guest_client.force_authenticate(user=user_guest)



        res_fail = guest_client.post('/api/reservations/bulk-checkout/', {'ids': [rsv1.id, rsv2.id]}, format='json')



        self.assertEqual(res_fail.status_code, 403)



        rsv1.refresh_from_db()



        self.assertEqual(rsv1.status, BookingRequest.STATUS_KONFIRMASI)







        # 2. Admin checkout masal via checklist -> 200 OK



        admin_client = APIClient()



        admin_client.force_authenticate(user=self.admin)



        res_bulk = admin_client.post('/api/reservations/bulk-checkout/', {



            'ids': [rsv1.id, rsv2.id],



            'note': 'Checkout masal rombongan diklat'



        }, format='json')



        self.assertEqual(res_bulk.status_code, 200)



        self.assertEqual(res_bulk.data['checked_out_count'], 2)







        # Verifikasi status, bed, BedNight, dan log ActualCheckout



        rsv1.refresh_from_db()



        rsv2.refresh_from_db()



        self.assertEqual(rsv1.status, 'Selesai')



        self.assertEqual(rsv2.status, 'Selesai')







        self.bed.refresh_from_db()



        self.bed_r2.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)



        self.assertEqual(self.bed.current_occupant, '')



        self.assertFalse(self.bed_r2.is_occupied)



        self.assertEqual(self.bed_r2.current_occupant, '')







        self.assertFalse(BedNight.objects.filter(reservation_id=rsv1.id).exists())



        self.assertFalse(BedNight.objects.filter(reservation_id=rsv2.id).exists())







        self.assertTrue(ActualCheckout.objects.filter(reservation=rsv1).exists())



        self.assertTrue(ActualCheckout.objects.filter(reservation=rsv2).exists())



        self.assertTrue(RoomHistory.objects.filter(occupant_name='Tamu Checkout 1').exists())







        # 3. Check-out tunggal via /api/reservations/<pk>/checkout/



        rsv3 = Reservation.objects.create(



            code='RSV-CO-003',



            room=self.room,



            bed=self.bed_b,



            guest_name='Tamu Checkout 3',



            check_in=date(2026, 11, 2),



            check_out=date(2026, 11, 4),



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        self.bed_b.is_occupied = True



        self.bed_b.current_occupant = 'Tamu Checkout 3'



        self.bed_b.save()







        res_single = admin_client.post(f'/api/reservations/{rsv3.id}/checkout/', format='json')



        self.assertEqual(res_single.status_code, 200)



        rsv3.refresh_from_db()



        self.assertEqual(rsv3.status, 'Selesai')



        self.bed_b.refresh_from_db()



        self.assertFalse(self.bed_b.is_occupied)



        self.assertTrue(ActualCheckout.objects.filter(reservation=rsv3).exists())







    def test_booking_list_view_renders_successfully(self):



        """



        Memastikan halaman Daftar Pemesanan (/pemesanan/daftar/) dapat dibuka dan



        dirender dengan status 200 OK tanpa error 'models is not defined'.



        """



        self.client.login(username='admin_booking', password='password123')



        res = self.client.get('/pemesanan/daftar/')



        self.assertEqual(res.status_code, 200)



        self.assertIn('requests', res.context)



        self.assertIn('reservations', res.context)



        self.assertIn('to_requests', res.context)

    def test_confirmed_booking_moves_to_reservations_and_hidden_from_requests(self):
        """
        Memastikan jika permohonan pemesanan sudah dikonfirmasi:
        - Data otomatis muncul di Daftar Reservasi Kamar (reservations).
        - Data TIDAK dimunculkan lagi di tabel Permohonan Pemesanan Masuk (requests).
        """
        self.client.login(username='admin_booking', password='password123')

        # 1. Buat permohonan pemesanan baru berstatus 'Menunggu'
        booking = BookingRequest.objects.create(
            code='REQ-TEST-MOVE',
            requester_name='Tamu Pengujian Pindah',
            requester_wa='0899999999',
            requester_nik='3603000000000099',
            institution_address='Kemenhub Udara',
            rooms_requested=1,
            check_in=date(2026, 12, 1),
            check_out=date(2026, 12, 5),
            status=BookingRequest.STATUS_MENUNGGU,
        )

        # Halaman sebelum konfirmasi: booking ada di requests_list, belum ada di reservations
        res_before = self.client.get('/pemesanan/daftar/')
        self.assertEqual(res_before.status_code, 200)
        req_ids_before = [r.id for r in res_before.context['requests']]
        self.assertIn(booking.id, req_ids_before)

        # 2. Konfirmasi permohonan pemesanan dengan alokasi kamar/bed
        confirm_res = self.client.post(f'/api/bookings/{booking.id}/confirm/', {
            'bed_id': self.bed.id,
            'extra_bed': False,
        }, content_type='application/json')
        self.assertEqual(confirm_res.status_code, 200)

        # Reload booking dari database
        booking.refresh_from_db()
        self.assertEqual(booking.status, BookingRequest.STATUS_KONFIRMASI)

        # 3. Halaman setelah konfirmasi:
        # - Permohonan TIDAK LAGI muncul di requests (Permohonan Pemesanan Masuk)
        # - Reservasi kamar muncul di reservations (Daftar Reservasi Kamar)
        res_after = self.client.get('/pemesanan/daftar/')
        self.assertEqual(res_after.status_code, 200)

        req_ids_after = [r.id for r in res_after.context['requests']]
        self.assertNotIn(booking.id, req_ids_after)

        rsv_booking_ids_after = [r.booking_request_id for r in res_after.context['reservations']]
        self.assertIn(booking.id, rsv_booking_ids_after)

    def test_auto_checkout_when_lease_expired_and_settings_api(self):



        """



        Pengujian otomatisasi Check-Out saat masa sewa berakhir (F-PK):



        1. Pengaturan jam check-in & check-out dapat diubah oleh Admin via API /api/bookings/settings/.



        2. Tamu dengan tanggal check_out yang sudah lewat (atau hari ini setelah jam check-out)



           otomatis ter-checkout: status menjadi 'Selesai', bed dikosongkan, ActualCheckout & RoomHistory tercatat.



        """



        admin_client = APIClient()



        admin_client.force_authenticate(user=self.admin)







        # 1. Uji GET settings



        res_get = admin_client.get('/api/bookings/settings/')



        self.assertEqual(res_get.status_code, 200)



        self.assertIn('check_in_time', res_get.data)



        self.assertIn('check_out_time', res_get.data)







        # 2. Uji PATCH/POST settings



        res_post = admin_client.post('/api/bookings/settings/', {



            'check_in_time': '13:00',



            'check_out_time': '11:00',



            'auto_checkin_enabled': True,



            'auto_checkout_enabled': True,



        }, format='json')



        self.assertEqual(res_post.status_code, 200)



        self.assertEqual(res_post.data['check_in_time'], '13:00')



        self.assertEqual(res_post.data['check_out_time'], '11:00')







        setting = BookingSetting.get_settings()



        self.assertEqual(setting.check_in_time.strftime('%H:%M'), '13:00')



        self.assertEqual(setting.check_out_time.strftime('%H:%M'), '11:00')







        # 3. Buat reservasi yang sudah habis masa sewanya (kemarin)



        yesterday = date.today() - timedelta(days=1)



        two_days_ago = date.today() - timedelta(days=3)







        rsv_expired = Reservation.objects.create(



            room=self.room,



            bed=self.bed,



            guest_name='Tamu Kadaluwarsa',



            check_in=two_days_ago,



            check_out=yesterday,



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        self.bed.is_occupied = True



        self.bed.current_occupant = 'Tamu Kadaluwarsa'



        self.bed.save()



        BedNight.objects.create(bed=self.bed, date=two_days_ago, reservation=rsv_expired)



        BedNight.objects.create(bed=self.bed, date=yesterday, reservation=rsv_expired)







        # Jalankan auto check-in & auto check-out



        sync_res = process_auto_checkin_checkout()



        self.assertGreaterEqual(sync_res['checkout_count'], 1)







        # Verifikasi reservasi berstatus Selesai dan bed kosong



        rsv_expired.refresh_from_db()



        self.assertEqual(rsv_expired.status, 'Selesai')



        self.bed.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)



        self.assertEqual(self.bed.current_occupant, '')







        # Verifikasi ActualCheckout dan RoomHistory tercatat



        actual = ActualCheckout.objects.filter(reservation=rsv_expired).first()



        self.assertIsNotNone(actual)



        self.assertEqual(actual.source, 'Auto_Checkout')



        self.assertIn('Checkout otomatis sistem', actual.note)







        history = RoomHistory.objects.filter(room=self.room, bed=self.bed, occupant_name='Tamu Kadaluwarsa').last()



        self.assertIsNotNone(history)



        self.assertIn('Auto Check-Out', history.action)







        # Verifikasi BedNight telah dibersihkan



        self.assertFalse(BedNight.objects.filter(reservation=rsv_expired).exists())







    def test_auto_checkin_when_entry_date_arrives(self):
        """
        Pengujian sinkronisasi Daftar Reservasi Kamar Aktif ke Mapping Room & Auto Check-In (F-PK):
        1. Reservasi aktif yang masuk ke Daftar Reservasi Kamar Aktif pada bed kosong langsung masuk ke Mapping Room.
        2. Jika terdapat reservasi aktif di Daftar Reservasi Kamar Aktif yang bed-nya belum terisi di Mapping Room,
           proses auto check-in otomatis menandai bed terisi, memperbarui status kamar menjadi terisi,
           dan mencatat histori kamar.
        """
        import datetime as dt
        today = date.today()
        tomorrow = today + timedelta(days=1)
        next_week = today + timedelta(days=7)

        setting = BookingSetting.get_settings()
        setting.check_in_time = dt.time(14, 0)
        setting.check_out_time = dt.time(12, 0)
        setting.save()

        # 1. Buat reservasi mendatang (check-in belum tiba) -> bed belum terisi, penghuni belum aktif
        rsv_future = create_reservation_atomic(
            guest_name='Tamu Besok',
            room=self.room,
            bed=self.bed,
            check_in=tomorrow,
            check_out=next_week
        )
        self.assertEqual(rsv_future.status, BookingRequest.STATUS_KONFIRMASI)
        self.bed.refresh_from_db()
        self.room.refresh_from_db()
        self.assertFalse(self.bed.is_occupied)
        self.assertEqual(self.bed.current_occupant, '')
        self.assertNotEqual(self.room.status, Room.STATUS_TERISI)

        # 2. Ketika tanggal check-in tiba (check_in = today)
        rsv_future.check_in = today
        rsv_future.save()

        # Sebelum jam check-in tiba (09:00 < 14:00), tamu BELUM masuk ke Mapping Room
        simulated_before = dt.datetime.combine(today, dt.time(9, 0))
        sync_before = process_auto_checkin_checkout(now=simulated_before)
        self.assertEqual(sync_before['checkin_count'], 0)
        self.bed.refresh_from_db()
        self.room.refresh_from_db()
        self.assertFalse(self.bed.is_occupied)
        self.assertEqual(self.bed.current_occupant, '')

        # Saat jam check-in tiba (14:00 >= 14:00), reservasi aktif otomatis masuk ke Mapping Room via Auto Check-In
        simulated_now = dt.datetime.combine(today, dt.time(14, 0))
        sync_res = process_auto_checkin_checkout(now=simulated_now)
        self.assertGreaterEqual(sync_res['checkin_count'], 1)

        self.bed.refresh_from_db()
        self.room.refresh_from_db()
        self.assertTrue(self.bed.is_occupied)
        self.assertEqual(self.bed.current_occupant, 'Tamu Besok')
        self.assertEqual(self.room.status, Room.STATUS_TERISI)

        history = RoomHistory.objects.filter(room=self.room, bed=self.bed, occupant_name='Tamu Besok').first()
        self.assertIsNotNone(history)
        self.assertIn('Auto Check-In', history.action)

    def test_booking_list_and_mapping_room_follow_checkin_checkout_time_settings(self):
        """
        Pengujian bahwa Daftar Reservasi Kamar dan Mapping Room mengikuti pengaturan
        Jam Check-In & Check-Out secara sinkron (otomatis masuk dan keluar sesuai tanggal dan jam).
        """
        import datetime as dt
        from unittest.mock import patch
        from django.utils import timezone

        jakarta_tz = timezone.get_current_timezone()
        today = timezone.localdate()
        yesterday = today - timedelta(days=1)
        in_two_days = today + timedelta(days=2)

        setting = BookingSetting.get_settings()
        setting.check_in_time = dt.time(14, 0)
        setting.check_out_time = dt.time(12, 0)
        setting.auto_checkin_enabled = True
        setting.auto_checkout_enabled = True
        setting.save()

        # Tamu A check-out hari ini (12:00), Tamu B check-in hari ini (14:00) pada bed yang sama
        rsv_a = create_reservation_atomic(
            guest_name='Tamu Keluar Siang',
            room=self.room,
            bed=self.bed,
            check_in=yesterday,
            check_out=today,
            occupy_now=True,
        )
        rsv_b = create_reservation_atomic(
            guest_name='Tamu Masuk Sore',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=in_two_days,
            occupy_now=False,
        )

        def make_aware_wib(t):
            return timezone.make_aware(dt.datetime.combine(today, t), jakarta_tz)

        self.client.force_login(self.admin)

        # 1. Pukul 11:00 WIB (< 12:00 checkout & < 14:00 checkin)
        with patch('django.utils.timezone.now', return_value=make_aware_wib(dt.time(11, 0))):
            res_list = self.client.get('/pemesanan/daftar/')
            self.assertEqual(res_list.status_code, 200)
            html_list = res_list.content.decode('utf-8')
            self.assertIn('14:00 WIB', html_list)
            self.assertIn('12:00 WIB', html_list)

            rsvs_map = {r.id: r for r in res_list.context['reservations']}
            self.assertTrue(rsvs_map[rsv_a.id].is_active_guest)
            self.assertFalse(rsvs_map[rsv_b.id].is_active_guest)
            self.assertEqual(rsvs_map[rsv_b.id].guest_status_label, 'Mendatang')

            # Filter status Penghuni Aktif vs Mendatang harus akurat sesuai jam
            res_akt = self.client.get('/pemesanan/daftar/?guest_status=Aktif')
            ids_akt = [r.id for r in res_akt.context['reservations']]
            self.assertIn(rsv_a.id, ids_akt)
            self.assertNotIn(rsv_b.id, ids_akt)

            res_mend = self.client.get('/pemesanan/daftar/?guest_status=Mendatang')
            ids_mend = [r.id for r in res_mend.context['reservations']]
            self.assertIn(rsv_b.id, ids_mend)
            self.assertNotIn(rsv_a.id, ids_mend)

            # Mapping Room pukul 11:00 menampilkan Tamu A, belum Tamu B
            res_map = self.client.get('/kamar/mapping/')
            self.assertEqual(res_map.status_code, 200)
            map_html = res_map.content.decode('utf-8')
            self.assertIn('Tamu Keluar Siang', map_html)
            self.assertNotIn('Tamu Masuk Sore', map_html)

        # 2. Pukul 12:30 WIB (>= 12:00 checkout, < 14:00 checkin)
        with patch('django.utils.timezone.now', return_value=make_aware_wib(dt.time(12, 30))):
            res_map_noon = self.client.get('/kamar/mapping/')
            self.assertEqual(res_map_noon.status_code, 200)
            map_html_noon = res_map_noon.content.decode('utf-8')
            self.assertNotIn('Tamu Keluar Siang', map_html_noon)
            self.assertNotIn('Tamu Masuk Sore', map_html_noon)

            rsv_a.refresh_from_db()
            self.assertEqual(rsv_a.status, 'Selesai')
            self.bed.refresh_from_db()
            self.assertFalse(self.bed.is_occupied)
            self.assertEqual(self.bed.current_occupant, '')

        # 3. Pukul 14:05 WIB (>= 14:00 checkin) -> Tamu B otomatis masuk Mapping Room
        with patch('django.utils.timezone.now', return_value=make_aware_wib(dt.time(14, 5))):
            res_map_aft = self.client.get('/kamar/mapping/')
            self.assertEqual(res_map_aft.status_code, 200)
            map_html_aft = res_map_aft.content.decode('utf-8')
            self.assertIn('Tamu Masuk Sore', map_html_aft)

            self.bed.refresh_from_db()
            self.assertTrue(self.bed.is_occupied)
            self.assertEqual(self.bed.current_occupant, 'Tamu Masuk Sore')

            res_list_aft = self.client.get('/pemesanan/daftar/')
            rsvs_aft = {r.id: r for r in res_list_aft.context['reservations']}
            self.assertTrue(rsvs_aft[rsv_b.id].is_active_guest)

            # 4. Ubah jam check-in via API menjadi 15:00 (saat ini 14:05) -> Tamu B otomatis keluar dari Mapping Room
            api_client = APIClient()
            api_client.force_authenticate(user=self.admin)
            res_set = api_client.post('/api/bookings/settings/', {
                'check_in_time': '15:00',
                'check_out_time': '12:00',
                'auto_checkin_enabled': True,
                'auto_checkout_enabled': True,
            }, format='json')
            self.assertEqual(res_set.status_code, 200)

            self.bed.refresh_from_db()
            self.assertFalse(self.bed.is_occupied)
            self.assertEqual(self.bed.current_occupant, '')

            # Ubah kembali jam check-in menjadi 13:00 -> Tamu B langsung masuk kembali ke Mapping Room
            res_set2 = api_client.post('/api/bookings/settings/', {
                'check_in_time': '13:00',
                'check_out_time': '12:00',
                'auto_checkin_enabled': True,
                'auto_checkout_enabled': True,
            }, format='json')
            self.assertEqual(res_set2.status_code, 200)

            self.bed.refresh_from_db()
            self.assertTrue(self.bed.is_occupied)
            self.assertEqual(self.bed.current_occupant, 'Tamu Masuk Sore')

    def test_active_and_upcoming_residents_period_logic(self):
        """
        Pengujian bahwa penghuni yang aktif adalah penghuni yang berada dalam periode check-in dan check-out:
        1. Tamu yang reservasi tapi belum memasuki periode check-in (check_in > today) berstatus 'Mendatang',
           is_active_guest = False, dan bed tidak ditandai terisi.
        2. Tamu yang sedang dalam periode menginap (check_in <= today <= check_out) berstatus 'Aktif',
           is_active_guest = True.
        3. Filter guest_status='Aktif' hanya memuat penghuni dalam periode aktif.
        4. Filter guest_status='Mendatang' hanya memuat reservasi masa depan.
        5. Checkout ditolak untuk tamu yang belum memasuki periode check-in.
        """
        today = date.today()
        tomorrow = today + timedelta(days=2)
        next_week = today + timedelta(days=7)
        yesterday = today - timedelta(days=2)

        # 1. Reservasi Mendatang (Belum masuk periode)
        rsv_future = create_reservation_atomic(
            guest_name='Tamu Masa Depan',
            room=self.room,
            bed=self.bed,
            check_in=tomorrow,
            check_out=next_week
        )
        self.bed.refresh_from_db()
        self.assertFalse(self.bed.is_occupied)

        # 2. Reservasi Aktif (Saat ini sedang dalam periode menginap)
        rsv_active = create_reservation_atomic(
            guest_name='Tamu Hari Ini',
            room=self.room2,
            bed=self.bed_r2,
            check_in=yesterday,
            check_out=tomorrow
        )
        self.bed_r2.refresh_from_db()
        self.assertTrue(self.bed_r2.is_occupied)
        self.assertEqual(self.bed_r2.current_occupant, 'Tamu Hari Ini')

        # Cek fungsi is_reservation_active_for_period
        from billing.views import is_reservation_active_for_period
        is_act_future, lbl_future = is_reservation_active_for_period(rsv_future, today=today)
        self.assertFalse(is_act_future)
        self.assertEqual(lbl_future, 'Mendatang')

        is_act_curr, lbl_curr = is_reservation_active_for_period(rsv_active, today=today)
        self.assertTrue(is_act_curr)
        self.assertEqual(lbl_curr, 'Aktif')

        # 3. Test View & Filter guest_status='Aktif'
        self.client.login(username='admin_booking', password='password123')
        res_active_filter = self.client.get('/pemesanan/daftar/?guest_status=Aktif')
        self.assertEqual(res_active_filter.status_code, 200)
        rsv_ids_active = [r.id for r in res_active_filter.context['reservations']]
        self.assertIn(rsv_active.id, rsv_ids_active)
        self.assertNotIn(rsv_future.id, rsv_ids_active)

        # 4. Test View & Filter guest_status='Mendatang'
        res_future_filter = self.client.get('/pemesanan/daftar/?guest_status=Mendatang')
        self.assertEqual(res_future_filter.status_code, 200)
        rsv_ids_future = [r.id for r in res_future_filter.context['reservations']]
        self.assertIn(rsv_future.id, rsv_ids_future)
        self.assertNotIn(rsv_active.id, rsv_ids_future)

        # 5. Test API Checkout ditolak untuk reservasi mendatang
        chk_res = self.client.post(f'/api/reservations/{rsv_future.id}/checkout/', {
            'ids': [rsv_future.id]
        }, content_type='application/json')
        self.assertEqual(chk_res.status_code, 400)
        self.assertIn('belum memasuki periode check-in', chk_res.data.get('error', ''))

    def test_guest_status_batal_filter_dropdown_and_queryset(self):
        """
        Memastikan opsi filter Status Penghuni 'Batal' tersedia pada dropdown
        Filter & Pencarian Daftar Reservasi Kamar dan menyaring hanya reservasi berstatus 'Batal'.
        """
        today = date.today()
        yesterday = today - timedelta(days=1)
        tomorrow = today + timedelta(days=2)

        rsv_active = Reservation.objects.create(
            guest_name='Tamu Aktif Filter',
            room=self.room,
            bed=self.bed,
            check_in=yesterday,
            check_out=tomorrow,
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        rsv_selesai = Reservation.objects.create(
            guest_name='Tamu Selesai Filter',
            room=self.room,
            bed=self.bed_b,
            check_in=today - timedelta(days=5),
            check_out=today - timedelta(days=2),
            status='Selesai',
        )
        rsv_batal = Reservation.objects.create(
            guest_name='Tamu Batal Filter',
            room=self.room2,
            bed=self.bed_r2,
            check_in=yesterday,
            check_out=tomorrow,
            status=BookingRequest.STATUS_BATAL,
        )

        self.client.force_login(self.admin)

        # 1. Pastikan opsi dropdown 'Batal' tampil di halaman Daftar Reservasi Kamar
        res_all = self.client.get('/pemesanan/daftar/')
        self.assertEqual(res_all.status_code, 200)
        html_all = res_all.content.decode('utf-8')
        self.assertIn('<option value="Batal" >Batal</option>', html_all)

        # 2. Filter guest_status=Batal hanya menampilkan reservasi berstatus 'Batal'
        res_batal = self.client.get('/pemesanan/daftar/?guest_status=Batal')
        self.assertEqual(res_batal.status_code, 200)
        html_batal = res_batal.content.decode('utf-8')
        self.assertIn('<option value="Batal" selected>Batal</option>', html_batal)
        self.assertTrue(res_batal.context['has_active_filters'])

        rsv_ids = [r.id for r in res_batal.context['reservations']]
        self.assertEqual(rsv_ids, [rsv_batal.id])
        self.assertNotIn(rsv_active.id, rsv_ids)
        self.assertNotIn(rsv_selesai.id, rsv_ids)
        self.assertIn('Tamu Batal Filter', html_batal)
        self.assertNotIn('Tamu Aktif Filter', html_batal)
        self.assertNotIn('Tamu Selesai Filter', html_batal)

        # 3. Export berdasarkan filter guest_status=Batal tanpa selected_ids hanya memuat tamu Batal
        res_exp = self.client.post('/pemesanan/reservasi/export/', {
            'format': 'excel',
            'guest_status': 'Batal',
            'columns': 'no,name,status',
        })
        self.assertEqual(res_exp.status_code, 200)
        import openpyxl, io
        wb = openpyxl.load_workbook(io.BytesIO(res_exp.content))
        ws = wb.active
        exported_names = [ws.cell(row=r, column=2).value for r in range(5, 10) if ws.cell(row=r, column=2).value]
        self.assertEqual(exported_names, ['Tamu Batal Filter'])

    def test_reservation_delete_api_single_and_bulk(self):



        """



        Pengujian API Hapus Reservasi (Satuan & Masal / Bulk):



        1. Single delete via POST /api/reservations/<pk>/delete/



           - Mengosongkan bed, menghapus BedNight, mencatat RoomHistory, menghapus record reservasi.



        2. Bulk delete via POST /api/reservations/delete/ dengan daftar {ids: [...]}



           - Menghapus sekaligus beberapa reservasi aktif.



        3. Pengecekan otorisasi: pengguna non-staff/tamu ditolak dengan HTTP 403 Forbidden.



        """



        client = APIClient()



        today = date.today()



        tomorrow = today + timedelta(days=2)







        # Buat 2 reservasi aktif



        rsv1 = create_reservation_atomic(



            guest_name='Tamu Hapus 1',



            room=self.room,



            bed=self.bed,



            check_in=today,



            check_out=tomorrow,



            occupy_now=True



        )



        rsv2 = create_reservation_atomic(



            guest_name='Tamu Hapus 2',



            room=self.room,



            bed=self.bed_b,



            check_in=today,



            check_out=tomorrow,



            occupy_now=True



        )







        self.bed.refresh_from_db()



        self.bed_b.refresh_from_db()



        self.assertTrue(self.bed.is_occupied)



        self.assertTrue(self.bed_b.is_occupied)



        self.assertTrue(BedNight.objects.filter(reservation=rsv1).exists())



        self.assertTrue(BedNight.objects.filter(reservation=rsv2).exists())







        # 1. Non-staff / unauthorized tidak boleh menghapus



        res_unauth = client.post(f'/api/reservations/{rsv1.id}/delete/')



        self.assertIn(res_unauth.status_code, (401, 403))







        guest_user = User.objects.create_user(username='tamu_biasa', password='password123', role='guest')



        client.force_authenticate(user=guest_user)



        res_forbidden = client.post(f'/api/reservations/{rsv1.id}/delete/')



        self.assertEqual(res_forbidden.status_code, 403)







        # 2. Admin melakukan single delete pada rsv1



        client.force_authenticate(user=self.admin)



        res_single = client.post(f'/api/reservations/{rsv1.id}/delete/')



        self.assertEqual(res_single.status_code, 200)



        self.assertEqual(res_single.data['deleted_count'], 1)







        # Verifikasi rsv1 terhapus, bed kosong, BedNight bersih, histori tercatat



        self.assertFalse(Reservation.objects.filter(id=rsv1.id).exists())



        self.bed.refresh_from_db()



        self.assertFalse(self.bed.is_occupied)



        self.assertEqual(self.bed.current_occupant, '')



        self.assertFalse(BedNight.objects.filter(reservation_id=rsv1.id).exists())







        history = RoomHistory.objects.filter(room=self.room, bed=self.bed, occupant_name='Tamu Hapus 1').first()



        self.assertIsNotNone(history)



        self.assertIn('Hapus Reservasi', history.action)







        # 3. Admin melakukan bulk delete pada rsv2 dan reservasi baru rsv3



        rsv3 = create_reservation_atomic(



            guest_name='Tamu Hapus 3',



            room=self.room2,



            bed=self.bed_r2,



            check_in=today,



            check_out=tomorrow,



            occupy_now=True



        )



        self.bed_r2.refresh_from_db()



        self.assertTrue(self.bed_r2.is_occupied)







        res_bulk = client.post(



            '/api/reservations/delete/',



            {'ids': [rsv2.id, rsv3.id]},



            format='json'



        )



        self.assertEqual(res_bulk.status_code, 200)



        self.assertEqual(res_bulk.data['deleted_count'], 2)







        # Verifikasi rsv2 dan rsv3 terhapus dan bed kosong



        self.assertFalse(Reservation.objects.filter(id__in=[rsv2.id, rsv3.id]).exists())



        self.bed_b.refresh_from_db()



        self.bed_r2.refresh_from_db()



        self.assertFalse(self.bed_b.is_occupied)



        self.assertFalse(self.bed_r2.is_occupied)



        self.assertFalse(BedNight.objects.filter(reservation_id__in=[rsv2.id, rsv3.id]).exists())







    def test_shared_form_multiple_participants_same_device(self):



        """



        Pengujian Pengisian Formulir Bersama / Shared Link Diklat TO:



        1. Form dapat diisi oleh lebih dari satu orang peserta secara bergantian pada perangkat/client yang sama.



        2. Beberapa peserta dapat didaftarkan dengan nomor HP/WhatsApp yang sama (misal oleh PIC/Koordinator instansi).



        3. Pendaftaran dengan nama yang sama persis tetap dicegah untuk menghindari duplikasi.



        4. Tampilan formulir tetap aktif dan terbuka secara default, dan daftar peserta terbuka untuk dilihat.



        """



        today = date.today()



        check_out = today + timedelta(days=5)







        to_user = User.objects.create_user(



            username='to_officer_multi',



            password='password123',



            full_name='Bapak TO Multi',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )







        bed_r2_b = Bed.objects.create(room=self.room2, code='B')







        to_req = TOAssignment.objects.create(



            to_user=to_user,



            training_name='Diklat Penerbangan Terpadu',



            fill_mode='Sharing Room',



            gender_split='Beda Jenis Kelamin',



            rooms_requested=2,



            check_in=today,



            check_out=check_out,



            status=BookingRequest.STATUS_KONFIRMASI,



        )



        to_req.rooms.add(self.room, self.room2)







        public_client = APIClient()







        # 1. Pastikan halaman publik menampilkan informasi formulir dapat diisi bergantian



        res_page = public_client.get(f'/diklat/{to_req.share_token}/')



        self.assertEqual(res_page.status_code, 200)



        html = res_page.content.decode('utf-8')



        self.assertIn('Dapat diisi oleh beberapa peserta secara bergantian pada perangkat yang sama', html)



        self.assertIn('id="mainParticipantsTableCard"', html)







        # 2. Peserta 1 mendaftar di Kamar 1 Bed A



        res_p1 = public_client.post(



            f'/api/diklat/{to_req.share_token}/participants/',



            {



                'guest_name': 'Peserta Pertama',



                'gender': 'Laki-laki',



                'institution': 'Instansi Aviasi',



                'guest_wa': '081234567890',



                'bed_id': self.bed.id,



            },



            format='json'



        )



        self.assertEqual(res_p1.status_code, 201)



        self.assertEqual(res_p1.data['state']['remaining_slots'], 3)







        # 3. Peserta 2 mendaftar di perangkat yang sama (public_client sama) dan nomor WA yang sama (PIC sama)



        res_p2 = public_client.post(



            f'/api/diklat/{to_req.share_token}/participants/',



            {



                'guest_name': 'Peserta Kedua',



                'gender': 'Perempuan',



                'institution': 'Instansi Aviasi',



                'guest_wa': '081234567890',



                'bed_id': self.bed_b.id,



            },



            format='json'



        )



        self.assertEqual(res_p2.status_code, 201)



        self.assertEqual(res_p2.data['state']['remaining_slots'], 2)







        # 4. Peserta 3 mendaftar di Room 2 Bed A dengan public_client yang sama



        res_p3 = public_client.post(



            f'/api/diklat/{to_req.share_token}/participants/',



            {



                'guest_name': 'Peserta Ketiga',



                'gender': 'Laki-laki',



                'institution': 'Instansi Aviasi',



                'guest_wa': '081999888777',



                'bed_id': self.bed_r2.id,



            },



            format='json'



        )



        self.assertEqual(res_p3.status_code, 201)



        self.assertEqual(res_p3.data['state']['remaining_slots'], 1)







        # 5. Coba daftarkan nama yang sama ("peserta pertama" case-insensitive) -> Ditolak



        res_dup = public_client.post(



            f'/api/diklat/{to_req.share_token}/participants/',



            {



                'guest_name': 'peserta pertama',



                'gender': 'Laki-laki',



                'institution': 'Instansi Aviasi',



                'guest_wa': '081234567890',



                'bed_id': bed_r2_b.id,



            },



            format='json'



        )



        self.assertEqual(res_dup.status_code, 400)



        self.assertIn('sudah terdaftar', res_dup.data['error'])







        # Verifikasi bahwa ketiga peserta tersimpan dengan benar di database



        participants = Reservation.objects.filter(to_assignment=to_req, status=BookingRequest.STATUS_KONFIRMASI)



        self.assertEqual(participants.count(), 3)







    def test_bulk_checkin_availability_recommendations_and_submit(self):



        """



        Uji fitur Check In Massal:



        1. Halaman /pemesanan/checkin-massal/ merender dengan benar.



        2. Jika pada tanggal yang dipilih kamar penuh / kurang dari jumlah kamar dipesan,



           API mengembalikan 5 rekomendasi periode tanggal yang tersedia.



        3. Submit Check In Massal dengan data peserta hasil copy-paste Excel



           (Nama, Jenis Kelamin, Alamat/Instansi, No.HP/WA opsional),



           mematuhi aturan Sesama Jenis / Beda Jenis Kelamin dan Sharing Room / Single Room,



           serta Nama Diklat (opsional) dan Nama PIC (opsional).



        """



        bed_r2_b = Bed.objects.create(room=self.room2, code='B')



        self.client.force_login(self.admin)







        # 1. Buka halaman Check In Massal



        res_page = self.client.get('/pemesanan/checkin-massal/')



        self.assertEqual(res_page.status_code, 200)



        html = res_page.content.decode('utf-8')



        self.assertIn('Check In Massal', html)



        self.assertIn('excelPasteInput', html)



        self.assertIn('visualRoomAllocationBoard', html)



        self.assertIn('onParticipantDragStart', html)



        self.assertIn('onParticipantDropOnRow', html)



        self.assertIn('onParticipantDropOnBedSlot', html)







        # 2. Isi penuh seluruh kamar pada tanggal 20-22 Desember 2026 lalu cek rekomendasi 5 periode



        busy_in = date(2026, 12, 20)



        busy_out = date(2026, 12, 22)



        create_reservation_atomic('Tamu A1', self.room, self.bed, busy_in, busy_out, occupy_now=False)



        create_reservation_atomic('Tamu A2', self.room, self.bed_b, busy_in, busy_out, occupy_now=False)



        create_reservation_atomic('Tamu B1', self.room2, self.bed_r2, busy_in, busy_out, occupy_now=False)



        create_reservation_atomic('Tamu B2', self.room2, bed_r2_b, busy_in, busy_out, occupy_now=False)







        api_client = APIClient()



        api_client.force_authenticate(user=self.admin)







        res_avail_full = api_client.get(



            f'/api/bookings/bulk-checkin/availability/?from={busy_in.isoformat()}&to={busy_out.isoformat()}&room_type=Standar&rooms_requested=2&capacity_mode=Sharing+Room'



        )



        self.assertEqual(res_avail_full.status_code, 200)



        self.assertEqual(res_avail_full.data['available_rooms_count'], 0)



        self.assertFalse(res_avail_full.data['is_sufficient'])



        self.assertEqual(len(res_avail_full.data['recommended_periods']), 5)



        for rec in res_avail_full.data['recommended_periods']:



            self.assertEqual(rec['nights'], 2)



            self.assertGreaterEqual(rec['available_rooms_count'], 2)







        # 3. Pilih periode rekomendasi pertama dan lakukan Check In Massal (Sharing Room + Sesama Jenis)



        rec_period = res_avail_full.data['recommended_periods'][0]



        res_submit = api_client.post(



            '/api/bookings/bulk-checkin/submit/',



            {



                'check_in': rec_period['check_in'],



                'check_out': rec_period['check_out'],



                'rooms_requested': 2,



                'room_type': 'Standar',



                'building_ids': [self.building.id],



                'room_ids': [self.room.id, self.room2.id],



                'gender_rule': 'Sesama Jenis',



                'capacity_mode': 'Sharing Room',



                'training_name': 'Diklat Keselamatan Penerbangan',



                'pic_name': 'Bpk. Wahyu',



                'participants': [



                    {'name': 'Ahmad Fauzi', 'gender': 'L', 'institution': 'UPBU Kelas I', 'wa': '081200001'},



                    {'name': 'Siti Aisyah', 'gender': 'P', 'institution': 'UPBU Kelas II', 'wa': ''},



                    {'name': 'Budi Hartono', 'gender': 'Laki-laki', 'institution': 'Otoritas Bandara', 'wa': '081200002'},



                    {'name': 'Dewi Sartika', 'gender': 'Perempuan', 'institution': 'AirNav', 'wa': ''},



                ],



            },



            format='json',



        )



        self.assertEqual(res_submit.status_code, 201)



        self.assertEqual(res_submit.data['participants_count'], 4)



        self.assertEqual(res_submit.data['rooms_used_count'], 2)







        # Pastikan Sesama Jenis menempatkan Ahmad & Budi di kamar yang sama, serta Siti & Dewi di kamar yang sama



        rsvs = res_submit.data['reservations']



        male_rooms = {r['room_key'] for r in rsvs if r['gender'] == 'Laki-laki'}



        female_rooms = {r['room_key'] for r in rsvs if r['gender'] == 'Perempuan'}



        self.assertEqual(len(male_rooms), 1)



        self.assertEqual(len(female_rooms), 1)



        self.assertNotEqual(male_rooms, female_rooms)







        # 4. Uji Single Room (1 peserta per kamar) pada periode berikutnya



        single_in = date(2027, 1, 10)



        single_out = date(2027, 1, 12)



        res_single_fail = api_client.post(



            '/api/bookings/bulk-checkin/submit/',



            {



                'check_in': single_in.isoformat(),



                'check_out': single_out.isoformat(),



                'rooms_requested': 1,



                'room_type': 'Standar',



                'room_ids': [self.room.id],



                'gender_rule': 'Sesama Jenis',



                'capacity_mode': 'Single Room',



                'participants': [



                    {'name': 'Tamu Single 1', 'gender': 'Laki-laki', 'institution': 'Instansi A'},



                    {'name': 'Tamu Single 2', 'gender': 'Laki-laki', 'institution': 'Instansi B'},



                ],



            },



            format='json',



        )



        self.assertEqual(res_single_fail.status_code, 400)



        self.assertIn('Kapasitas kamar yang diceklist tidak mencukupi', res_single_fail.data['error'])







    def test_to_bulk_checkin_flow(self):



        """



        Pengujian Fitur Input Check In Massal untuk Training Officer (TO):



        1. Form Daftar Nama Penghuni Asrama / Peserta Diklat memuat opsi Check In Massal (Excel).



        2. Endpoint /api/diklat/<token>/participants/bulk/ memproses input peserta massal.



        3. Alokasi kamar & bed otomatis berjalan sesuai aturan 'Sesama Jenis' & 'Sharing Room'.



        4. Validasi duplikasi nama, kapasitas penuh, dan jenis kelamin tidak valid.



        5. Halaman kuota TO (/pemesanan/diklat-to/) menyediakan tombol Check In Massal (Excel).



        """



        bed_r2_b = Bed.objects.create(room=self.room2, code='B')



        to_user = User.objects.create_user(



            username='to_bulk_user',



            password='password123',



            full_name='Bapak TO Massal',



            role=User.TO,



            status=User.STATUS_ACTIVE,



        )







        today = date.today()



        check_out = today + timedelta(days=4)



        to_req = TOAssignment.objects.create(



            to_user=to_user,



            training_name='Diklat Aviasi Massal Angkatan I',



            fill_mode='Sharing Room',



            gender_split='Sesama Jenis',



            rooms_requested=2,



            check_in=today,



            check_out=check_out,



            status=TOAssignment.STATUS_KONFIRMASI,



        )



        to_req.rooms.set([self.room, self.room2])







        # 1. Pastikan publik/peserta tidak dapat melihat tombol/section Check In Massal (Excel)



        res_pub = self.client.get(f'/diklat/{to_req.share_token}/')



        self.assertEqual(res_pub.status_code, 200)



        html_pub = res_pub.content.decode('utf-8')



        self.assertNotIn('Input Check In Massal (Excel)', html_pub)



        self.assertNotIn('id="participantBulkSection"', html_pub)







        # Publik juga ditolak jika mencoba memanggil API Check In Massal langsung (403 Forbidden)



        api_client_pub = APIClient()



        res_pub_bulk = api_client_pub.post(



            f'/api/diklat/{to_req.share_token}/participants/bulk/',



            {'participants': [{'name': 'Peserta Liar', 'gender': 'Laki-laki'}]},



            format='json'



        )



        self.assertEqual(res_pub_bulk.status_code, 403)



        self.assertIn('Akses ditolak', res_pub_bulk.data['error'])







        # 2. Form Daftar Nama Penghuni Asrama (/diklat/<token>/) tidak lagi memuat fitur Check In Massal (dipindahkan ke tabel Kuota TO)



        self.client.force_login(to_user)



        res_to_shared = self.client.get(f'/diklat/{to_req.share_token}/')



        self.assertEqual(res_to_shared.status_code, 200)



        html_to_shared = res_to_shared.content.decode('utf-8')



        self.assertNotIn('Input Check In Massal (Excel)', html_to_shared)



        self.assertNotIn('id="participantBulkSection"', html_to_shared)







        # 3. Tabel Daftar Request Kuota Kamar Diklat TO (/pemesanan/diklat-to/) kini memuat tombol Check In Massal (Excel) langsung pada baris tabel & panel form



        res_to_page = self.client.get('/pemesanan/diklat-to/')



        self.assertEqual(res_to_page.status_code, 200)



        html_to = res_to_page.content.decode('utf-8')



        self.assertIn(f'btnDirectBulk-{to_req.id}', html_to)



        self.assertIn(f'btnInlineBulkToggle-{to_req.id}', html_to)



        self.assertIn(f'inlineBulkForm-{to_req.id}', html_to)



        self.assertIn('Check In Massal (Excel)', html_to)







        # 3. Input Check In Massal 4 peserta (2 Laki-laki, 2 Perempuan)



        bulk_participants = [



            {'name': 'Peserta Pria 1', 'gender': 'Laki-laki', 'institution': 'Instansi Alpha', 'wa': '081111111'},



            {'name': 'Peserta Pria 2', 'gender': 'L', 'institution': 'Instansi Alpha', 'wa': '081111112'},



            {'name': 'Peserta Wanita 1', 'gender': 'Perempuan', 'institution': 'Instansi Beta', 'wa': '082222221'},



            {'name': 'Peserta Wanita 2', 'gender': 'P', 'institution': 'Instansi Beta', 'wa': '082222222'},



        ]







        api_client = APIClient()



        api_client.force_authenticate(user=to_user)



        res_bulk = api_client.post(



            f'/api/diklat/{to_req.share_token}/participants/bulk/',



            {'participants': bulk_participants},



            format='json',



        )



        self.assertEqual(res_bulk.status_code, 201)



        self.assertEqual(res_bulk.data['count'], 4)







        # Verifikasi reservasi di database



        rsv_qs = Reservation.objects.filter(to_assignment=to_req, status='Sudah Dikonfirmasi')



        self.assertEqual(rsv_qs.count(), 4)







        # Pastikan pria dan wanita tidak dicampur dalam satu kamar (aturan Sesama Jenis)



        pria_rooms = {r.room_id for r in rsv_qs if r.gender == 'Laki-laki'}



        wanita_rooms = {r.room_id for r in rsv_qs if r.gender == 'Perempuan'}



        self.assertEqual(len(pria_rooms), 1)



        self.assertEqual(len(wanita_rooms), 1)



        self.assertNotEqual(pria_rooms, wanita_rooms)







        # 4. Uji validasi: kuota penuh jika mencoba memasukkan peserta tambahan



        res_extra = api_client.post(



            f'/api/diklat/{to_req.share_token}/participants/bulk/',



            {'participants': [{'name': 'Peserta Kelebihan', 'gender': 'Laki-laki'}]},



            format='json',



        )



        self.assertEqual(res_extra.status_code, 400)



        self.assertIn('melebihi sisa kapasitas kamar', res_extra.data['error'])







        # 5. Uji validasi duplikasi nama



        res_dup = api_client.post(



            f'/api/diklat/{to_req.share_token}/participants/bulk/',



            {'participants': [{'name': 'Peserta Pria 1', 'gender': 'Laki-laki'}]},



            format='json',



        )



        self.assertEqual(res_dup.status_code, 400)



        self.assertIn('sudah terdaftar', res_dup.data['error'])
    def test_to_participants_export_homoglyph_cyrillic_name(self):
        """
        Uji normalisasi nama peserta dengan karakter Cyrillic homoglyph (misal MOHAMMAD WIBOWO)
        dan zero-width characters agar terbaca sempurna 'MOHAMMAD WIBOWO' di PDF dan Excel.
        """
        import datetime
        from bookings.export_utils import clean_text_for_export, generate_to_participants_pdf, generate_to_participants_excel

        raw_name = '\u041c\u041e\u041d\u0410MMAD WIBOWO'
        cleaned = clean_text_for_export(raw_name)
        self.assertEqual(cleaned, 'MOHAMMAD WIBOWO')

        raw_zw = '\u2060WANDA PRADITA'
        cleaned_zw = clean_text_for_export(raw_zw)
        self.assertEqual(cleaned_zw, 'WANDA PRADITA')

        # Uji Reservation model auto-clean
        rsv = Reservation.objects.create(
            room=self.room,
            bed=self.bed,
            guest_name=raw_name,
            gender='Laki-laki',
            institution='BP3 Curug',
            check_in=date(2026, 11, 1),
            check_out=date(2026, 11, 5),
            status=BookingRequest.STATUS_KONFIRMASI,
        )
        self.assertEqual(rsv.guest_name, 'MOHAMMAD WIBOWO')

        # Uji generate PDF & Excel
        to_user = User.objects.create_user(
            username='to_unicode_test_user',
            password='password123',
            full_name='Bambang Training Officer',
            role=User.TO,
            status=User.STATUS_ACTIVE,
        )
        to_req = TOAssignment.objects.create(
            to_user=to_user,
            code='TO-HOMO-001',
            training_name='Diklat Uji Unicode',
            check_in=date(2026, 11, 1),
            check_out=date(2026, 11, 5),
            rooms_requested=1,
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        participants = [{
            'guest_name': raw_name,
            'gender': 'Laki-laki',
            'institution': 'BP3 Curug',
            'guest_wa': '081234567890',
            'building_name': 'Bisma',
            'room_number': '101',
            'bed_code': 'A',
        }]

        pdf_bytes = generate_to_participants_pdf(to_req, participants)
        self.assertTrue(len(pdf_bytes) > 1000)

        excel_bytes = generate_to_participants_excel(to_req, participants)
        self.assertTrue(len(excel_bytes) > 1000)

    # =========================================================================

    # =========================================================================
    # TESTS FITUR UBAH NOMOR KAMAR & BED PADA TABEL MANAJEMEN PEMESANAN
    # =========================================================================
    def test_unauthorized_user_cannot_change_room(self):
        """User tanpa role admin/petugas ditolak saat mencoba ubah kamar."""
        normal_user = User.objects.create_user(
            username='user_biasa',
            password='password123',
            role='tamu',
        )
        rsv = Reservation.objects.create(
            guest_name='Tamu Test',
            room=self.room,
            bed=self.bed,
            check_in=date(2026, 12, 1),
            check_out=date(2026, 12, 3),
            status=BookingRequest.STATUS_KONFIRMASI
        )
        self.client.login(username='user_biasa', password='password123')
        res_get = self.client.get(f'/api/reservations/{rsv.id}/change-room/')
        self.assertEqual(res_get.status_code, 403)

        res_post = self.client.post(
            f'/api/reservations/{rsv.id}/change-room/',
            data={'target_bed_id': self.bed_b.id},
            content_type='application/json'
        )
        self.assertEqual(res_post.status_code, 403)

    def test_admin_can_get_change_room_availability(self):
        """Admin/Petugas dapat melihat kamar & bed yang tersedia untuk reservasi."""
        rsv = Reservation.objects.create(
            guest_name='Tamu Test',
            room=self.room,
            bed=self.bed,
            check_in=date(2026, 12, 1),
            check_out=date(2026, 12, 3),
            status=BookingRequest.STATUS_KONFIRMASI
        )
        self.client.login(username='admin_booking', password='password123')
        res = self.client.get(f'/api/reservations/{rsv.id}/change-room/')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data['reservation_id'], rsv.id)
        self.assertEqual(data['guest_name'], rsv.guest_name)
        self.assertTrue('buildings' in data)

    def test_admin_can_change_room_and_bed_successfully(self):
        """Admin/Petugas dapat memindahkan tamu ke kamar & bed lain yang kosong."""
        c_in = date(2026, 12, 1)
        c_out = date(2026, 12, 3)
        rsv = Reservation.objects.create(
            guest_name='Tamu Pindah',
            room=self.room,
            bed=self.bed,
            check_in=c_in,
            check_out=c_out,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        BedNight.objects.create(bed=self.bed, date=c_in, reservation=rsv)
        BedNight.objects.create(bed=self.bed, date=c_in + timedelta(days=1), reservation=rsv)

        self.client.login(username='admin_booking', password='password123')
        res = self.client.post(
            f'/api/reservations/{rsv.id}/change-room/',
            data={
                'target_bed_id': self.bed_r2.id,
                'notify_wa': False,
                'note': 'Pindah ke Kamar 102'
            },
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn('berhasil diubah', res.json()['message'])

        rsv.refresh_from_db()
        self.assertEqual(rsv.bed_id, self.bed_r2.id)
        self.assertEqual(rsv.room_id, self.room2.id)

        # Pastikan BedNight sudah dipindahkan ke bed baru
        old_nights = BedNight.objects.filter(bed=self.bed, reservation=rsv).count()
        new_nights = BedNight.objects.filter(bed=self.bed_r2, reservation=rsv).count()
        self.assertEqual(old_nights, 0)
        self.assertEqual(new_nights, 2)

        # Pastikan RoomHistory tercatat
        hist = RoomHistory.objects.filter(occupant_name=rsv.guest_name, action__contains='Pindah Kamar')
        self.assertTrue(hist.exists())

    def test_change_room_rejects_conflicting_schedule(self):
        """Perubahan kamar ditolak jika bed tujuan sudah dipesan pada tanggal yang sama."""
        c_in = date(2026, 12, 1)
        c_out = date(2026, 12, 3)
        rsv1 = Reservation.objects.create(
            guest_name='Tamu 1',
            room=self.room,
            bed=self.bed,
            check_in=c_in,
            check_out=c_out,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        rsv2 = Reservation.objects.create(
            guest_name='Tamu 2',
            room=self.room2,
            bed=self.bed_r2,
            check_in=c_in,
            check_out=c_out,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        BedNight.objects.create(bed=self.bed_r2, date=c_in, reservation=rsv2)
        BedNight.objects.create(bed=self.bed_r2, date=c_in + timedelta(days=1), reservation=rsv2)

        self.client.login(username='admin_booking', password='password123')
        res = self.client.post(
            f'/api/reservations/{rsv1.id}/change-room/',
            data={'target_bed_id': self.bed_r2.id},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('sudah dipesan', res.json()['error'].lower())

    def test_change_room_enforces_single_bed_rule_b2(self):
        """Aturan B2: Menolak penempatan di Bed B pada kamar Single Bed Only."""
        c_in = date(2026, 12, 1)
        c_out = date(2026, 12, 3)
        rsv = Reservation.objects.create(
            guest_name='Tamu Single',
            room=self.room,
            bed=self.bed,
            check_in=c_in,
            check_out=c_out,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        single_room = Room.objects.create(
            building=self.building,
            number='999',
            key='Tetuko-999',
            single_bed_only=False,
            bed_count=2,
        )
        bed_b = Bed.objects.create(room=single_room, code='B')
        single_room.single_bed_only = True
        single_room.save(update_fields=['single_bed_only'])

        self.client.login(username='admin_booking', password='password123')
        res = self.client.post(
            f'/api/reservations/{rsv.id}/change-room/',
            data={'target_bed_id': bed_b.id},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 400)
        self.assertIn('single bed', res.json()['error'].lower())

    def test_admin_can_swap_room_and_bed_between_two_guests(self):
        """Admin/Petugas dapat menukar kamar & bed (Swap) antara dua tamu aktif."""
        c_in = date(2026, 12, 1)
        c_out = date(2026, 12, 3)
        rsv1 = Reservation.objects.create(
            guest_name='Tamu A',
            room=self.room,
            bed=self.bed,
            check_in=c_in,
            check_out=c_out,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        rsv2 = Reservation.objects.create(
            guest_name='Tamu B',
            room=self.room2,
            bed=self.bed_r2,
            check_in=c_in,
            check_out=c_out,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        BedNight.objects.create(bed=self.bed, date=c_in, reservation=rsv1)
        BedNight.objects.create(bed=self.bed, date=c_in + timedelta(days=1), reservation=rsv1)
        BedNight.objects.create(bed=self.bed_r2, date=c_in, reservation=rsv2)
        BedNight.objects.create(bed=self.bed_r2, date=c_in + timedelta(days=1), reservation=rsv2)

        self.client.login(username='admin_booking', password='password123')
        res = self.client.post(
            f'/api/reservations/{rsv1.id}/change-room/',
            data={
                'target_bed_id': self.bed_r2.id,
                'allow_swap': True,
                'note': 'Tukar posisi kamar'
            },
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json().get('is_swap'))

        rsv1.refresh_from_db()
        rsv2.refresh_from_db()
        self.assertEqual(rsv1.bed_id, self.bed_r2.id)
        self.assertEqual(rsv1.room_id, self.room2.id)
        self.assertEqual(rsv2.bed_id, self.bed.id)
        self.assertEqual(rsv2.room_id, self.room.id)




class BookingFormPhotoShowcaseTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_showcase', password='password123', role='admin'
        )
        self.regular_user = User.objects.create_user(
            username='user_biasa', password='password123', role='to'
        )

    def _create_dummy_image(self, name='kamar.png'):
        import io
        from PIL import Image as PILImage
        from django.core.files.uploadedfile import SimpleUploadedFile

        buf = io.BytesIO()
        img = PILImage.new('RGB', (400, 300), color=(30, 58, 138))
        img.save(buf, format='PNG')
        return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')

    def test_admin_can_add_edit_delete_left_and_right_photos_with_title_and_description(self):
        client = APIClient()
        client.force_authenticate(user=self.admin)

        # 1. Tambah foto di Sisi Kiri Form lengkap dengan link_url disamping judul
        res_left = client.post(
            '/api/bookings/showcase-photos/',
            {
                'title': 'Kamar Executive Gedung A',
                'description': 'Dilengkapi AC, Water Heater, Smart TV, dan 2 Bed Nyaman.',
                'link_url': 'https://bp3curug.id/kamar-executive',
                'position': 'left',
                'badge_text': 'Executive Room',
                'order': 1,
                'is_active': 'true',
                'photo': self._create_dummy_image('exec_left.png'),
            },
            format='multipart',
        )
        self.assertEqual(res_left.status_code, 201)
        left_id = res_left.data['item']['id']
        self.assertEqual(res_left.data['item']['position'], 'left')
        self.assertEqual(res_left.data['item']['title'], 'Kamar Executive Gedung A')
        self.assertEqual(res_left.data['item']['link_url'], 'https://bp3curug.id/kamar-executive')

        # 2. Tambah foto di Sisi Kanan Form
        res_right = client.post(
            '/api/bookings/showcase-photos/',
            {
                'title': 'Kamar Standard Asrama',
                'description': 'Kamar bersih, nyaman, dengan fasilitas meja belajar dan lemari.',
                'link_url': 'https://bp3curug.id/fasilitas',
                'position': 'right',
                'badge_text': 'Standard Room',
                'order': 1,
                'is_active': 'true',
                'photo': self._create_dummy_image('std_right.png'),
            },
            format='multipart',
        )
        self.assertEqual(res_right.status_code, 201)
        right_id = res_right.data['item']['id']
        self.assertEqual(res_right.data['item']['position'], 'right')
        self.assertEqual(res_right.data['item']['link_url'], 'https://bp3curug.id/fasilitas')

        # 3. Pastikan halaman publik /pesan-kamar/ untuk tamu non-login TIDAK menampilkan tombol "Kelola Foto"
        res_guest = self.client.get('/pesan-kamar/')
        self.assertEqual(res_guest.status_code, 200)
        html_guest = res_guest.content.decode('utf-8')
        self.assertNotIn('btnTopManagePhotos', html_guest)
        # Namun foto dan link disamping judul tetap tampil bagi publik
        self.assertIn('Kamar Executive Gedung A', html_guest)
        self.assertIn('https://bp3curug.id/kamar-executive', html_guest)
        self.assertIn('https://bp3curug.id/fasilitas', html_guest)

        # 4. Pastikan halaman publik /pesan-kamar/ untuk user biasa/TO TIDAK menampilkan tombol "Kelola Foto"
        self.client.force_login(self.regular_user)
        res_user = self.client.get('/pesan-kamar/')
        html_user = res_user.content.decode('utf-8')
        self.assertNotIn('btnTopManagePhotos', html_user)

        # 5. Pastikan halaman publik /pesan-kamar/ untuk Admin MENAMPILKAN tombol "Kelola Foto"
        self.client.force_login(self.admin)
        res_admin = self.client.get('/pesan-kamar/')
        html_admin = res_admin.content.decode('utf-8')
        self.assertIn('btnTopManagePhotos', html_admin)
        self.assertIn('Kelola Foto', html_admin)

        # 6. Edit judul, keterangan, dan tautan link foto
        res_edit = client.post(
            f'/api/bookings/showcase-photos/{left_id}/',
            {
                'title': 'Kamar Executive VIP Gedung A',
                'description': 'Keterangan terbaru kamar VIP.',
                'link_url': 'https://bp3curug.id/vip-gedung-a',
                'position': 'left',
            },
            format='multipart',
        )
        self.assertEqual(res_edit.status_code, 200)
        self.assertEqual(res_edit.data['item']['title'], 'Kamar Executive VIP Gedung A')
        self.assertEqual(res_edit.data['item']['description'], 'Keterangan terbaru kamar VIP.')
        self.assertEqual(res_edit.data['item']['link_url'], 'https://bp3curug.id/vip-gedung-a')

        # 7. User non-admin ditolak saat mencoba mengubah atau menghapus
        client_non_admin = APIClient()
        client_non_admin.force_authenticate(user=self.regular_user)
        res_forbidden_edit = client_non_admin.post(
            f'/api/bookings/showcase-photos/{right_id}/',
            {'title': 'Ubah Ilegal'},
            format='multipart',
        )
        self.assertEqual(res_forbidden_edit.status_code, 403)

        res_forbidden = client_non_admin.post(
            f'/api/bookings/showcase-photos/{right_id}/delete/',
            {'action': 'delete'},
            format='json',
        )
        self.assertEqual(res_forbidden.status_code, 403)

        # 8. Admin berhasil menghapus foto
        res_del = client.post(
            f'/api/bookings/showcase-photos/{right_id}/delete/',
            {'action': 'delete'},
            format='json',
        )
        self.assertEqual(res_del.status_code, 200)
        self.assertEqual(len(res_del.data['results']), 1)


class TORoomAvailabilityColorDifferentiationTests(TestCase):
    """Test pembeda warna dan indikator antara kamar yang masih tersedia 2 bed dengan kamar yang sudah terisi sebagian (sisa 1 bed)."""

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_to_color',
            password='Password123!',
            role='admin',
        )
        self.building = Building.objects.create(name='F1', room_type='Standard', visible=True)
        # Kamar 101: 2 bed kosong penuh
        self.room_full_free = Room.objects.create(building=self.building, number='101', key='F1-101')
        self.bed_101_a = Bed.objects.create(room=self.room_full_free, code='A')
        self.bed_101_b = Bed.objects.create(room=self.room_full_free, code='B')

        # Kamar 102: 2 bed, tetapi Bed A sudah terisi penghuni (terisi sebagian / sisa 1 bed)
        self.room_partial = Room.objects.create(building=self.building, number='102', key='F1-102')
        self.bed_102_a = Bed.objects.create(room=self.room_partial, code='A')
        self.bed_102_b = Bed.objects.create(room=self.room_partial, code='B')

        self.check_in = date.today() + timedelta(days=2)
        self.check_out = self.check_in + timedelta(days=3)

        # Buat reservasi aktif pada Kamar 102 Bed A
        create_reservation_atomic(
            guest_name='Penghuni Awal 102A',
            room=self.room_partial,
            bed=self.bed_102_a,
            check_in=self.check_in,
            check_out=self.check_out,
            gender='Laki-laki',
            by_user=self.admin,
        )

    def test_availability_api_distinguishes_two_beds_vs_partially_occupied_rooms(self):
        client = APIClient()
        client.force_authenticate(user=self.admin)

        res = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res.status_code, 200)
        buildings = res.data['buildings']
        self.assertEqual(len(buildings), 1)
        bldg_data = buildings[0]
        self.assertEqual(bldg_data['full_two_bed_rooms_count'], 1)
        self.assertEqual(bldg_data['partial_rooms_count'], 1)

        rooms_by_id = {r['room_id']: r for r in bldg_data['rooms']}
        self.assertIn(self.room_full_free.id, rooms_by_id)
        self.assertIn(self.room_partial.id, rooms_by_id)

        room_101_data = rooms_by_id[self.room_full_free.id]
        self.assertTrue(room_101_data['has_two_beds_available'])
        self.assertFalse(room_101_data['is_partially_occupied'])
        self.assertEqual(room_101_data['availability_status'], 'two_beds')
        self.assertEqual(room_101_data['available_beds_count'], 2)
        self.assertEqual(room_101_data['occupied_beds_count'], 0)

        room_102_data = rooms_by_id[self.room_partial.id]
        self.assertFalse(room_102_data['has_two_beds_available'])
        self.assertTrue(room_102_data['is_partially_occupied'])
        self.assertEqual(room_102_data['availability_status'], 'partial')
        self.assertEqual(room_102_data['available_beds_count'], 1)
        self.assertEqual(room_102_data['occupied_beds_count'], 1)
        self.assertEqual(room_102_data['existing_gender'], 'Laki-laki')

    def test_to_confirm_modal_contains_room_color_legend_and_differentiation_styles(self):
        self.client.force_login(self.admin)
        res = self.client.get('/pemesanan/diklat-to/')
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('modTORoomColorLegend', html)
        self.assertIn('Masih Tersedia 2 Bed', html)
        self.assertIn('Sudah Terisi Sebagian (Sisa 1 Bed)', html)
        self.assertIn('isRoomTwoBedsAvailable', html)
        self.assertIn('isRoomPartiallyOccupied', html)
        self.assertIn('Terisi Sebagian (Sisa', html)

    def test_to_add_quota_merges_into_same_reservation_code(self):
        # Buat kamar ke-3 yang kosong agar ada cukup kamar untuk penambahan kuota
        room_103 = Room.objects.create(building=self.building, number='103', key='F1-103')
        Bed.objects.create(room=room_103, code='A')
        Bed.objects.create(room=room_103, code='B')

        client = APIClient()
        client.force_authenticate(user=self.admin)

        # 1. Buat request kuota awal (1 kamar)
        res_initial = client.post(
            '/api/bookings/to-requests/',
            {
                'training_name': 'Diklat Navigasi Udara',
                'check_in': self.check_in.isoformat(),
                'check_out': self.check_out.isoformat(),
                'room_type_preference': 'Standard',
                'rooms_requested': 1,
                'fill_mode': 'Sharing Room',
                'gender_split': 'Sesama Jenis',
                'note': 'Kuota awal',
            },
            format='json',
        )
        self.assertEqual(res_initial.status_code, 201)
        initial_id = res_initial.data['id']
        initial_code = res_initial.data['code']
        self.assertEqual(res_initial.data['rooms_requested'], 1)

        # 2. Konfirmasi 1 kamar awal (room 101)
        res_confirm_1 = client.post(
            f'/api/bookings/to-requests/{initial_id}/confirm/',
            {'room_ids': [self.room_full_free.id]},
            format='json',
        )
        self.assertEqual(res_confirm_1.status_code, 200)

        # 3. Klik "+ Tambah Kuota" pada baris reservasi yang sama (mengirimkan target_to_id)
        res_add = client.post(
            '/api/bookings/to-requests/',
            {
                'target_to_id': initial_id,
                'is_additional_quota': True,
                'training_name': 'Diklat Navigasi Udara',
                'check_in': self.check_in.isoformat(),
                'check_out': self.check_out.isoformat(),
                'room_type_preference': 'Standard',
                'rooms_requested': 1,
                'fill_mode': 'Sharing Room',
                'gender_split': 'Sesama Jenis',
                'note': f'Penambahan kuota kamar pada reservasi {initial_code}',
            },
            format='json',
        )
        self.assertEqual(res_add.status_code, 201)
        # Nomor reservasi (code) dan ID harus tetap SAMA, tidak membuat baris baru
        self.assertEqual(res_add.data['id'], initial_id)
        self.assertEqual(res_add.data['code'], initial_code)
        self.assertEqual(res_add.data['rooms_requested'], 2)
        self.assertEqual(TOAssignment.objects.filter(training_name='Diklat Navigasi Udara').count(), 1)

        to_obj = TOAssignment.objects.get(pk=initial_id)
        self.assertEqual(to_obj.allocated_rooms_count, 1)
        self.assertEqual(to_obj.pending_additional_rooms, 1)

        # 4. Konfirmasi kamar tambahan (room 103) pada nomor reservasi yang sama
        res_confirm_2 = client.post(
            f'/api/bookings/to-requests/{initial_id}/confirm/',
            {'room_ids': [room_103.id]},
            format='json',
        )
        self.assertEqual(res_confirm_2.status_code, 200)
        self.assertEqual(res_confirm_2.data['code'], initial_code)

        to_obj.refresh_from_db()
        self.assertEqual(to_obj.rooms_requested, 2)
        self.assertEqual(to_obj.allocated_rooms_count, 2)
        self.assertEqual(to_obj.pending_additional_rooms, 0)
        self.assertEqual(set(to_obj.rooms.values_list('id', flat=True)), {self.room_full_free.id, room_103.id})


class PendingQuotaAndRecommendedPeriodsTests(TestCase):
    """
    Pengujian pengurangan kuota otomatis dari pesanan kamar berstatus 'Menunggu'
    (Publik & Request Kuota Diklat TO) pada periode tanggal yang beririsan,
    pemulihan kuota saat dibatalkan/dihapus Admin/Petugas, serta 5 rekomendasi periode tanggal.
    """

    def setUp(self):
        self.admin = User.objects.create_superuser(
            username='admin_quota_rec',
            password='Password123!',
            role='admin',
        )
        self.to_user = User.objects.create_user(
            username='to_quota_rec',
            password='Password123!',
            full_name='TO Penguji Kuota',
            role=User.TO,
            status=User.STATUS_ACTIVE,
        )

        # Gedung Standard: 3 kamar (6 bed)
        self.bldg_std = Building.objects.create(name='Tetuko', room_type='Standard', visible=True, order=1)
        for num in ('101', '102', '103'):
            rm = Room.objects.create(building=self.bldg_std, number=num, key=f'Tetuko-{num}')
            Bed.objects.create(room=rm, code='A')
            Bed.objects.create(room=rm, code='B')

        # Gedung Executive: 2 kamar (4 bed)
        self.bldg_exec = Building.objects.create(name='Arjuna', room_type='Executive', visible=True, order=2)
        for num in ('201', '202'):
            rm = Room.objects.create(building=self.bldg_exec, number=num, key=f'Arjuna-{num}')
            Bed.objects.create(room=rm, code='A')
            Bed.objects.create(room=rm, code='B')

        self.check_in = date.today() + timedelta(days=10)
        self.check_out = self.check_in + timedelta(days=3)

    def test_pending_to_and_public_bookings_deduct_availability_and_restore_on_cancel_or_delete(self):
        client = APIClient()

        # 0. Cek ketersediaan awal: 3 Standard (6 bed), 2 Executive (4 bed), 5 Semua Type (10 bed)
        res_std_init = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_std_init.status_code, 200)
        self.assertEqual(res_std_init.data['available_rooms_count'], 3)
        self.assertEqual(res_std_init.data['available_count'], 6)

        res_exec_init = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Executive'
        )
        self.assertEqual(res_exec_init.status_code, 200)
        self.assertEqual(res_exec_init.data['available_rooms_count'], 2)
        self.assertEqual(res_exec_init.data['available_count'], 4)

        res_all_init = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=ALL'
        )
        self.assertEqual(res_all_init.status_code, 200)
        self.assertEqual(res_all_init.data['available_rooms_count'], 5)
        self.assertEqual(res_all_init.data['available_count'], 10)

        # 1. TO mengajukan Request Kuota Kamar Diklat (status Menunggu) 1 kamar Executive
        to_client = APIClient()
        to_client.force_authenticate(user=self.to_user)
        res_to = to_client.post(
            '/api/bookings/to-requests/',
            {
                'training_name': 'Diklat Navigasi Udara',
                'check_in': self.check_in.isoformat(),
                'check_out': self.check_out.isoformat(),
                'room_type_preference': 'Executive',
                'rooms_requested': 1,
                'fill_mode': 'Sharing Room',
                'gender_split': 'Sesama Jenis',
            },
            format='json',
        )
        self.assertEqual(res_to.status_code, 201)
        to_id = res_to.data['id']
        self.assertEqual(res_to.data['status'], TOAssignment.STATUS_MENUNGGU)

        # Cek ketersediaan pada periode yang beririsan (check_in + 1 s.d check_out + 1)
        overlap_in = self.check_in + timedelta(days=1)
        overlap_out = self.check_out + timedelta(days=1)

        res_exec_after_to = client.get(
            f'/api/availability/?from={overlap_in.isoformat()}&to={overlap_out.isoformat()}&room_type=Executive'
        )
        self.assertEqual(res_exec_after_to.data['available_rooms_count'], 1)
        self.assertEqual(res_exec_after_to.data['available_count'], 2)

        res_all_after_to = client.get(
            f'/api/availability/?from={overlap_in.isoformat()}&to={overlap_out.isoformat()}&room_type=ALL'
        )
        self.assertEqual(res_all_after_to.data['available_rooms_count'], 4)
        self.assertEqual(res_all_after_to.data['available_count'], 8)

        # 2. Pemesanan Publik (status Menunggu) 2 kamar Standard pada periode beririsan
        res_pub1 = client.post(
            '/api/bookings/public/',
            {
                'requester_name': 'Pemesan Publik 1',
                'requester_wa': '081200001111',
                'requester_nik': '3603123456780011',
                'institution_address': 'BP3 Curug',
                'check_in': overlap_in.isoformat(),
                'check_out': overlap_out.isoformat(),
                'room_type_preference': 'Standard',
                'rooms_requested': 2,
            },
            format='json',
        )
        self.assertEqual(res_pub1.status_code, 200)
        bk1 = BookingRequest.objects.get(code=res_pub1.data['booking_code'])
        self.assertEqual(bk1.status, BookingRequest.STATUS_MENUNGGU)

        res_std_after_pub = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_std_after_pub.data['available_rooms_count'], 1)
        self.assertEqual(res_std_after_pub.data['available_count'], 2)

        res_all_after_pub = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=ALL'
        )
        self.assertEqual(res_all_after_pub.data['available_rooms_count'], 2)
        self.assertEqual(res_all_after_pub.data['available_count'], 4)

        # 3. Pemesanan Publik berikutnya meminta 2 kamar Standard pada tanggal beririsan -> ditolak + 5 rekomendasi periode
        res_pub2_fail = client.post(
            '/api/bookings/public/',
            {
                'requester_name': 'Pemesan Publik 2',
                'requester_wa': '081200002222',
                'requester_nik': '3603123456780022',
                'institution_address': 'Maskapai Nusantara',
                'check_in': self.check_in.isoformat(),
                'check_out': self.check_out.isoformat(),
                'room_type_preference': 'Standard',
                'rooms_requested': 2,
            },
            format='json',
        )
        self.assertEqual(res_pub2_fail.status_code, 400)
        self.assertEqual(res_pub2_fail.data['available_rooms_count'], 1)
        self.assertEqual(len(res_pub2_fail.data['recommended_periods']), 5)
        for rec in res_pub2_fail.data['recommended_periods']:
            self.assertGreaterEqual(rec['available_rooms_count'], 2)
            self.assertEqual(rec['nights'], 3)

        # 4. Request TO berikutnya meminta 2 kamar Executive pada tanggal beririsan -> ditolak + 5 rekomendasi periode
        res_to2_fail = to_client.post(
            '/api/bookings/to-requests/',
            {
                'training_name': 'Diklat Lainnya',
                'check_in': overlap_in.isoformat(),
                'check_out': overlap_out.isoformat(),
                'room_type_preference': 'Executive',
                'rooms_requested': 2,
                'fill_mode': 'Sharing Room',
                'gender_split': 'Sesama Jenis',
            },
            format='json',
        )
        self.assertEqual(res_to2_fail.status_code, 400)
        self.assertEqual(res_to2_fail.data['available_rooms_count'], 1)
        self.assertEqual(len(res_to2_fail.data['recommended_periods']), 5)
        for rec in res_to2_fail.data['recommended_periods']:
            self.assertGreaterEqual(rec['available_rooms_count'], 2)

        # 5. Admin membatalkan pemesanan publik -> kuota Standard kembali normal (3 kamar / 6 bed)
        admin_client = APIClient()
        admin_client.force_authenticate(user=self.admin)
        res_cancel_bk = admin_client.patch(
            f'/api/bookings/{bk1.id}/status/',
            {'status': BookingRequest.STATUS_BATAL},
            format='json',
        )
        self.assertEqual(res_cancel_bk.status_code, 200)

        res_std_restored = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_std_restored.data['available_rooms_count'], 3)
        self.assertEqual(res_std_restored.data['available_count'], 6)

        # 6. Admin menghapus Request Kuota Kamar Diklat (TO) -> kuota Executive kembali normal (2 kamar / 4 bed)
        res_del_to = admin_client.delete(f'/api/bookings/to-requests/{to_id}/delete/')
        self.assertEqual(res_del_to.status_code, 200)

        res_exec_restored = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Executive'
        )
        self.assertEqual(res_exec_restored.data['available_rooms_count'], 2)
        self.assertEqual(res_exec_restored.data['available_count'], 4)

        res_all_restored = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=ALL'
        )
        self.assertEqual(res_all_restored.data['available_rooms_count'], 5)
        self.assertEqual(res_all_restored.data['available_count'], 10)

    def test_recommended_periods_in_availability_api_and_ui_elements(self):
        client = APIClient()

        # Buat pesanan menunggu 3 kamar Standard sehingga periode self.check_in..self.check_out penuh (0 kamar Standard)
        BookingRequest.objects.create(
            requester_name='Pemesan Penuh',
            requester_wa='081233334444',
            requester_nik='3603123456780099',
            rooms_requested=3,
            room_type_preference='Standard',
            check_in=self.check_in,
            check_out=self.check_out,
            status=BookingRequest.STATUS_MENUNGGU,
        )

        # Cek /api/availability/ ketika kamar penuh/kurang -> harus menyertakan 5 recommended_periods
        res_avail = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard&rooms_requested=2'
        )
        self.assertEqual(res_avail.status_code, 200)
        self.assertEqual(res_avail.data['available_rooms_count'], 0)
        self.assertFalse(res_avail.data['is_sufficient'])
        self.assertEqual(len(res_avail.data['recommended_periods']), 5)
        for rec in res_avail.data['recommended_periods']:
            self.assertGreaterEqual(rec['available_rooms_count'], 2)
            # Pastikan periode rekomendasi tidak beririsan dengan pesanan penuh
            rec_in = date.fromisoformat(rec['check_in'])
            rec_out = date.fromisoformat(rec['check_out'])
            self.assertFalse(rec_in < self.check_out and rec_out > self.check_in)

        # Cek elemen UI rekomendasi di halaman publik (/pesan-kamar/)
        res_public_page = self.client.get('/pesan-kamar/')
        self.assertEqual(res_public_page.status_code, 200)
        public_html = res_public_page.content.decode('utf-8')
        self.assertIn('publicRecommendedPeriodsBox', public_html)
        self.assertIn('renderPublicRecommendedPeriods', public_html)
        self.assertIn('applyPublicRecommendedPeriod', public_html)

        # Cek elemen UI rekomendasi di halaman Request Kuota Kamar Diklat (/pemesanan/diklat-to/)
        self.client.force_login(self.to_user)
        res_to_page = self.client.get('/pemesanan/diklat-to/')
        self.assertEqual(res_to_page.status_code, 200)
        to_html = res_to_page.content.decode('utf-8')
        self.assertIn('toRecommendedPeriodsBox', to_html)
        self.assertIn('renderTORecommendedPeriods', to_html)
        self.assertIn('applyTORecommendedPeriod', to_html)

    def test_partially_occupied_rooms_not_detected_as_empty_rooms_becomes_zero(self):
        """
        Jika sisa kamar masing-masing sudah terisi sebagian (misal 2 kamar masing-masing terisi 1 orang),
        maka pada Ketersediaan Kamar (baik dari Form Publik maupun Form Request Kuota Kamar Diklat)
        tidak boleh terdeteksi sebagai kamar kosong (ketersediaan kamar menjadi 0).
        """
        client = APIClient()
        to_client = APIClient()
        to_client.force_authenticate(user=self.to_user)

        # Isi 1 bed (Bed A) di masing-masing 2 kamar Executive (Arjuna-201 dan Arjuna-202)
        exec_rooms = list(Room.objects.filter(building=self.bldg_exec).order_by('number'))
        self.assertEqual(len(exec_rooms), 2)
        for idx, rm in enumerate(exec_rooms, start=1):
            bed_a = Bed.objects.get(room=rm, code='A')
            create_reservation_atomic(
                guest_name=f'Penghuni Sebagian Exec {idx}',
                room=rm,
                bed=bed_a,
                check_in=self.check_in,
                check_out=self.check_out,
                gender='Laki-laki',
                by_user=self.admin,
            )

        # 1. Cek Ketersediaan Kamar Executive (Sharing Room & Single Room) -> harus 0 kamar (bukan 2 kamar)
        res_avail_exec = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Executive&rooms_requested=1&capacity_mode=Sharing+Room'
        )
        self.assertEqual(res_avail_exec.status_code, 200)
        self.assertEqual(res_avail_exec.data['available_rooms_count'], 0)
        self.assertEqual(res_avail_exec.data['available_count'], 0)
        self.assertFalse(res_avail_exec.data['is_sufficient'])
        self.assertEqual(len(res_avail_exec.data['recommended_periods']), 5)

        # 2. Submit dari Form Publik untuk 1 kamar Executive -> ditolak karena ketersediaan kamar = 0
        res_pub_exec = client.post(
            '/api/bookings/public/',
            {
                'requester_name': 'Pemohon Publik Exec',
                'requester_wa': '081277778888',
                'requester_nik': '3603123456780077',
                'institution_address': 'Umum',
                'check_in': self.check_in.isoformat(),
                'check_out': self.check_out.isoformat(),
                'room_type_preference': 'Executive',
                'rooms_requested': 1,
            },
            format='json',
        )
        self.assertEqual(res_pub_exec.status_code, 400)
        self.assertEqual(res_pub_exec.data['available_rooms_count'], 0)

        # 3. Submit dari Form Request Kuota Kamar Diklat (TO) untuk 1 kamar Executive -> ditolak karena ketersediaan kamar = 0
        res_to_exec = to_client.post(
            '/api/bookings/to-requests/',
            {
                'training_name': 'Diklat Uji Kamar Sebagian',
                'check_in': self.check_in.isoformat(),
                'check_out': self.check_out.isoformat(),
                'room_type_preference': 'Executive',
                'rooms_requested': 1,
                'fill_mode': 'Sharing Room',
                'gender_split': 'Sesama Jenis',
            },
            format='json',
        )
        self.assertEqual(res_to_exec.status_code, 400)
        self.assertEqual(res_to_exec.data['available_rooms_count'], 0)

        # 4. Untuk Gedung Standard (3 kamar: 101, 102, 103), isi 1 orang di 2 kamar (101 & 102), sisakan 103 kosong penuh
        std_rooms = list(Room.objects.filter(building=self.bldg_std).order_by('number'))
        for idx, rm in enumerate(std_rooms[:2], start=1):
            bed_a = Bed.objects.get(room=rm, code='A')
            create_reservation_atomic(
                guest_name=f'Penghuni Sebagian Std {idx}',
                room=rm,
                bed=bed_a,
                check_in=self.check_in,
                check_out=self.check_out,
                gender='Laki-laki',
                by_user=self.admin,
            )

        res_avail_std = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_avail_std.status_code, 200)
        # Hanya 1 kamar yang benar-benar kosong (Tetuko-103)
        self.assertEqual(res_avail_std.data['available_rooms_count'], 1)
        self.assertEqual(res_avail_std.data['available_count'], 2)

        # Jika kamar ke-3 (Tetuko-103) juga diisi 1 orang, maka ketersediaan Standard dan Semua Type menjadi 0
        bed_103_a = Bed.objects.get(room=std_rooms[2], code='A')
        create_reservation_atomic(
            guest_name='Penghuni Sebagian Std 3',
            room=std_rooms[2],
            bed=bed_103_a,
            check_in=self.check_in,
            check_out=self.check_out,
            gender='Laki-laki',
            by_user=self.admin,
        )

        res_avail_std_zero = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_avail_std_zero.data['available_rooms_count'], 0)
        self.assertEqual(res_avail_std_zero.data['available_count'], 0)

        res_avail_all_zero = client.get(
            f'/api/availability/?from={self.check_in.isoformat()}&to={self.check_out.isoformat()}&room_type=ALL'
        )
        self.assertEqual(res_avail_all_zero.data['available_rooms_count'], 0)
        self.assertEqual(res_avail_all_zero.data['available_count'], 0)

    def test_availability_returns_to_normal_when_no_reservation_in_selected_period(self):
        """
        Memastikan jumlah ketersediaan kamar kembali normal ketika tidak ada tanggal reservasi/TO
        pada periode yang dipilih:
        1. Bed yang diisi manual hari ini di Mapping Kamar hanya mengurangi ketersediaan hari ini,
           tidak mengurangi ketersediaan pada periode tanggal mendatang yang tidak ada reservasinya.
        2. Reservasi terkonfirmasi maupun request pending pada suatu periode hanya mengurangi periode
           yang beririsan, dan kembali normal penuh untuk periode lain yang tidak beririsan.
        """
        from django.utils import timezone
        client = APIClient()
        today = timezone.localdate()

        # Baseline normal: 3 kamar Standard (6 bed), 2 kamar Executive (4 bed), 5 kamar ALL (10 bed)
        # 1. Isi 1 bed secara manual hari ini di Mapping Kamar (tanpa Reservation)
        std_room_1 = Room.objects.filter(building=self.bldg_std).order_by('number').first()
        bed_manual = Bed.objects.get(room=std_room_1, code='A')
        bed_manual.is_occupied = True
        bed_manual.current_occupant = 'Tamu Walk-In Hari Ini'
        bed_manual.save()

        # Cek periode HARI INI (today s.d today+1) -> berkurang 1 kamar Standard (3 -> 2)
        res_today = client.get(
            f'/api/availability/?from={today.isoformat()}&to={(today + timedelta(days=1)).isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_today.status_code, 200)
        self.assertIn('no-store', res_today.get('Cache-Control', ''))
        self.assertEqual(res_today.data['available_rooms_count'], 2)

        # Cek periode MENDATANG yang tidak mencakup hari ini & tidak ada reservasi -> kembali NORMAL (3 kamar Standard, 5 ALL)
        future_in = today + timedelta(days=4)
        future_out = today + timedelta(days=5)
        res_future = client.get(
            f'/api/availability/?from={future_in.isoformat()}&to={future_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_future.status_code, 200)
        self.assertEqual(res_future.data['available_rooms_count'], 3)
        self.assertEqual(res_future.data['available_count'], 6)

        # 2. Buat reservasi terkonfirmasi + TO pending pada periode today+2 s.d today+3
        busy_in = today + timedelta(days=2)
        busy_out = today + timedelta(days=3)
        std_room_2 = Room.objects.filter(building=self.bldg_std).order_by('number')[1]
        create_reservation_atomic(
            guest_name='Tamu Periode Sibuk',
            room=std_room_2,
            bed=Bed.objects.get(room=std_room_2, code='A'),
            check_in=busy_in,
            check_out=busy_out,
            by_user=self.admin,
        )
        TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Diklat Periode Sibuk',
            check_in=busy_in,
            check_out=busy_out,
            room_type_preference='Standard',
            rooms_requested=1,
            status=TOAssignment.STATUS_MENUNGGU,
        )

        # Pada periode sibuk (today+2 s.d today+3): 3 - 1 rsv - 1 TO pending = 1 kamar Standard
        res_busy = client.get(
            f'/api/availability/?from={busy_in.isoformat()}&to={busy_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_busy.data['available_rooms_count'], 1)

        # Pada periode sebelum sibuk (today+1 s.d today+2) & setelah sibuk (today+4 s.d today+5): kembali NORMAL 3 kamar Standard!
        res_before = client.get(
            f'/api/availability/?from={(today + timedelta(days=1)).isoformat()}&to={busy_in.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_before.data['available_rooms_count'], 3)

        res_after = client.get(
            f'/api/availability/?from={future_in.isoformat()}&to={future_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_after.data['available_rooms_count'], 3)
        self.assertEqual(res_after.data['available_count'], 6)

    def test_pending_and_unconfirmed_bookings_deduct_overlapping_availability_and_recommend_periods(self):
        """
        Memastikan jika ada pemesanan kamar sebelumnya (baik status masih Menunggu / belum dikonfirmasi
        maupun reservasi berstatus Menunggu) pada suatu periode tanggal, maka pemesan berikutnya yang
        memilih periode tanggal beririsan mendeteksi jumlah ketersediaan kamar yang sudah dikurangi,
        serta menerima 5 rekomendasi periode tanggal yang tersedia saat kamar penuh dan dapat memesannya.
        """
        from django.utils import timezone
        client = APIClient()
        staff_client = APIClient()
        staff_client.force_authenticate(user=self.admin)

        today = timezone.localdate()
        p1_in = today + timedelta(days=5)
        p1_out = today + timedelta(days=8)

        # Baseline Standard = 3 kamar.
        # 1. Pemesan Pertama: BookingRequest status 'Menunggu' (1 kamar Standard)
        BookingRequest.objects.create(
            requester_name='Pemesan Pertama Menunggu',
            requester_wa='081211112222',
            requester_nik='3603111122223333',
            institution_address='Instansi A',
            check_in=p1_in,
            check_out=p1_out,
            room_type_preference='Standard',
            rooms_requested=1,
            status=BookingRequest.STATUS_MENUNGGU,
        )

        # 2. Pemesan Kedua: TOAssignment status 'Menunggu' pada periode beririsan (p1_in+1 s.d p1_out+1) (1 kamar Standard)
        p2_in = p1_in + timedelta(days=1)
        p2_out = p1_out + timedelta(days=1)
        TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Diklat Menunggu Konfirmasi',
            check_in=p2_in,
            check_out=p2_out,
            room_type_preference='Standard',
            rooms_requested=1,
            status=TOAssignment.STATUS_MENUNGGU,
        )

        # Pemesan berikutnya mengecek periode beririsan (p2_in s.d p1_out) -> terdeteksi sisa 3 - 1 - 1 = 1 kamar Standard
        res_overlap = client.get(
            f'/api/availability/?from={p2_in.isoformat()}&to={p1_out.isoformat()}&room_type=Standard'
        )
        self.assertEqual(res_overlap.status_code, 200)
        self.assertEqual(res_overlap.data['available_rooms_count'], 1)
        self.assertEqual(res_overlap.data['pending_rooms_deducted'], 2)

        # 3. Tambahkan 1 Reservasi berstatus 'Menunggu' (belum dikonfirmasi) pada kamar Standard di periode beririsan
        std_rm = Room.objects.filter(building=self.bldg_std).order_by('number').first()
        std_bed = Bed.objects.get(room=std_rm, code='A')
        Reservation.objects.create(
            guest_name='Tamu Reservasi Belum Dikonfirmasi',
            room=std_rm,
            bed=std_bed,
            room_type='Standard',
            check_in=p1_in,
            check_out=p1_out,
            status=BookingRequest.STATUS_MENUNGGU,
        )

        # Sekarang ketersediaan Standard pada periode beririsan menjadi 0 (penuh) & muncul 5 rekomendasi periode!
        res_full = client.get(
            f'/api/availability/?from={p2_in.isoformat()}&to={p1_out.isoformat()}&room_type=Standard&rooms_requested=1'
        )
        self.assertEqual(res_full.status_code, 200)
        self.assertEqual(res_full.data['available_rooms_count'], 0)
        self.assertFalse(res_full.data['is_sufficient'])
        recs = res_full.data['recommended_periods']
        self.assertEqual(len(recs), 5)
        for rec in recs:
            self.assertGreaterEqual(rec['available_rooms_count'], 1)

        # Cek juga pada Bulk Check-In Availability API & Submit API
        res_bulk_avail = staff_client.get(
            f'/api/bookings/bulk-checkin/availability/?from={p2_in.isoformat()}&to={p1_out.isoformat()}&room_type=Standard&rooms_requested=1'
        )
        self.assertEqual(res_bulk_avail.status_code, 200)
        self.assertEqual(res_bulk_avail.data['available_rooms_count'], 0)
        self.assertEqual(len(res_bulk_avail.data['recommended_periods']), 5)

        other_std_rm = Room.objects.filter(building=self.bldg_std).order_by('number').last()
        res_bulk_submit_fail = staff_client.post(
            '/api/bookings/bulk-checkin/submit/',
            {
                'check_in': p2_in.isoformat(),
                'check_out': p1_out.isoformat(),
                'room_type': 'Standard',
                'rooms_requested': 1,
                'room_ids': [other_std_rm.id],
                'participants': [{'name': 'Peserta Gagal', 'gender': 'Laki-laki'}],
            },
            format='json',
        )
        self.assertEqual(res_bulk_submit_fail.status_code, 400)
        self.assertEqual(len(res_bulk_submit_fail.data.get('recommended_periods', [])), 5)

        # 4. Pemesan memilih rekomendasi periode pertama yang tersedia -> pemesanan berhasil dibuat!
        chosen_rec = recs[0]
        res_book_rec = client.post(
            '/api/bookings/public/',
            {
                'requester_name': 'Pemesan Pilih Rekomendasi',
                'requester_wa': '081299998888',
                'requester_nik': '3603999988887777',
                'institution_address': 'BP3 Curug',
                'check_in': chosen_rec['check_in'],
                'check_out': chosen_rec['check_out'],
                'room_type_preference': 'Standard',
                'rooms_requested': 1,
            },
            format='json',
        )
        self.assertIn(res_book_rec.status_code, (200, 201))
        self.assertEqual(res_book_rec.data.get('status'), BookingRequest.STATUS_MENUNGGU)


class CurrentTrainingsMenubarTest(TestCase):
    """
    Pengujian menubar 'Diklat Saat Ini' (/pemesanan/diklat-saat-ini/):
    - Menampilkan nama-nama diklat yang sedang berjalan
    - Menampilkan jumlah peserta tiap diklat
    - Menampilkan informasi PIC (Training Officer / PIC Rombongan)
    - Mendukung pembaruan informasi nama diklat & PIC oleh Admin/Petugas/TO
    """
    def setUp(self):
        from django.utils import timezone
        self.today = timezone.localdate()
        self.admin = User.objects.create_user(
            username='admin_diklat',
            password='password123',
            role='Admin',
            full_name='Admin Asrama',
            status='active',
            is_superuser=True,
        )
        self.to_user = User.objects.create_user(
            username='to_risma',
            password='password123',
            role='TO',
            full_name='Risma Putri Dewanti',
            phone_wa='082139386925',
            status='active',
        )
        self.bldg = Building.objects.create(
            name='Tetuko',
            room_type=Building.TYPE_STANDARD,
            visible=True,
            is_asrama=True,
        )
        self.room1 = Room.objects.create(building=self.bldg, number='101', key='Tetuko-101')
        self.bed1a = Bed.objects.create(room=self.room1, code='A')
        self.bed1b = Bed.objects.create(room=self.room1, code='B')

        self.room2 = Room.objects.create(building=self.bldg, number='102', key='Tetuko-102')
        self.bed2a = Bed.objects.create(room=self.room2, code='A')
        self.bed2b = Bed.objects.create(room=self.room2, code='B')

        self.room3 = Room.objects.create(building=self.bldg, number='103', key='Tetuko-103')
        self.bed3a = Bed.objects.create(room=self.room3, code='A')
        self.bed3b = Bed.objects.create(room=self.room3, code='B')

        # 1. Diklat dari TOAssignment (Sedang Berjalan)
        self.to_running = TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Pelayanan Garbarata Refreshment Angkatan I',
            rooms_requested=1,
            check_in=self.today - timedelta(days=1),
            check_out=self.today + timedelta(days=2),
            status=TOAssignment.STATUS_KONFIRMASI,
        )
        self.to_running.rooms.add(self.room1)
        create_reservation_atomic(
            guest_name='Peserta Garbarata 1',
            room=self.room1,
            bed=self.bed1a,
            check_in=self.to_running.check_in,
            check_out=self.to_running.check_out,
            to_assignment=self.to_running,
            training_name=self.to_running.training_name,
            gender='Laki-laki',
            by_user=self.to_user,
        )
        create_reservation_atomic(
            guest_name='Peserta Garbarata 2',
            room=self.room1,
            bed=self.bed1b,
            check_in=self.to_running.check_in,
            check_out=self.to_running.check_out,
            to_assignment=self.to_running,
            training_name=self.to_running.training_name,
            gender='Perempuan',
            by_user=self.to_user,
        )

        # 2. Diklat dari Check In Massal / BookingRequest (Sedang Berjalan)
        self.bk_massal = BookingRequest.objects.create(
            requester_name='Bpk. Hendra',
            requester_wa='081299998888',
            institution_address='Diklat Avsec Nasional Angkatan X',
            rooms_requested=1,
            room_type_preference='Standard',
            check_in=self.today - timedelta(days=2),
            check_out=self.today + timedelta(days=3),
            note='Check In Massal (1 Penghuni, 1 Kamar) | Diklat: Diklat Avsec Nasional Angkatan X | PIC: Bpk. Hendra',
            status=BookingRequest.STATUS_KONFIRMASI,
            source='CheckIn_Massal',
            created_by=self.admin,
        )
        create_reservation_atomic(
            guest_name='Peserta Avsec 1',
            room=self.room2,
            bed=self.bed2a,
            check_in=self.bk_massal.check_in,
            check_out=self.bk_massal.check_out,
            booking_request=self.bk_massal,
            training_name='Diklat Avsec Nasional Angkatan X',
            institution='Otoritas Bandara (PIC: Bpk. Hendra)',
            gender='Laki-laki',
            by_user=self.admin,
        )

        # 3. Diklat yang Sudah Selesai (tidak tampil pada filter default 'running')
        self.to_completed = TOAssignment.objects.create(
            to_user=self.to_user,
            training_name='Diklat Masa Lalu Selesai',
            rooms_requested=1,
            check_in=self.today - timedelta(days=10),
            check_out=self.today - timedelta(days=5),
            status=TOAssignment.STATUS_SELESAI,
        )

    def test_current_trainings_menubar_and_view_content(self):
        from django.urls import reverse
        self.client.force_login(self.admin)
        url = reverse('current_trainings')
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)

        # Pastikan menubar "Diklat Saat Ini" muncul di sidebar
        self.assertContains(res, 'Diklat Saat Ini')
        self.assertContains(res, url)

        # Pastikan nama-nama diklat yang sedang berjalan, jumlah peserta, dan PIC tampil
        self.assertContains(res, 'Pelayanan Garbarata Refreshment Angkatan I')
        self.assertContains(res, 'Risma Putri Dewanti')
        self.assertContains(res, '2 Peserta')

        self.assertContains(res, 'Diklat Avsec Nasional Angkatan X')
        self.assertContains(res, 'Bpk. Hendra')
        self.assertContains(res, '1 Peserta')

        # Diklat yang sudah selesai tidak masuk daftar default 'running'
        self.assertNotContains(res, 'Diklat Masa Lalu Selesai')

        # Cek ringkasan statistik di context
        summary = res.context['summary']
        self.assertEqual(summary['running_count'], 2)
        self.assertEqual(summary['running_participants_total'], 3)
        self.assertEqual(summary['running_male_total'], 2)
        self.assertEqual(summary['running_female_total'], 1)
        self.assertEqual(summary['running_pics_count'], 2)

    def test_update_training_name_and_pic_from_current_trainings_page(self):
        from django.urls import reverse
        self.client.force_login(self.admin)
        url = reverse('current_trainings')
        res_post = self.client.post(url, {
            'action': 'update_training_info',
            'source_type': 'TO',
            'item_id': self.to_running.id,
            'training_name': 'Pelayanan Garbarata Refreshment Angkatan II',
            'pic_name': 'Ibu Dewi Sartika',
            'pic_phone': '081355556666',
        }, follow=True)
        self.assertEqual(res_post.status_code, 200)
        self.assertContains(res_post, 'Pelayanan Garbarata Refreshment Angkatan II')
        self.assertContains(res_post, 'Ibu Dewi Sartika')

        self.to_running.refresh_from_db()
        self.assertEqual(self.to_running.training_name, 'Pelayanan Garbarata Refreshment Angkatan II')
        self.assertIn('PIC: Ibu Dewi Sartika', self.to_running.note)


class ReservationWhatsAppFooterTest(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from rooms.models import Building, Room, Bed

        self.today = timezone.localdate()
        self.tomorrow = self.today + timedelta(days=2)
        self.bldg = Building.objects.create(
            name='Arjuna',
            room_type=Building.TYPE_EXECUTIVE,
            visible=True,
            is_asrama=True,
        )
        self.room = Room.objects.create(building=self.bldg, number='103', key='Arjuna-103')
        self.bed_a = Bed.objects.create(room=self.room, code='A')
        self.bed_b = Bed.objects.create(room=self.room, code='B')

    def test_valid_guest_wa_appends_resident_login_link_on_last_line(self):
        """
        Saat kirim notifikasi WA dengan nomor tujuan valid, baris terakhir pesan
        mencantumkan link login penghuni beserta instruksi Kode Reservasi.
        """
        from unittest.mock import patch
        from bookings.services import create_reservation_atomic, RESIDENT_PORTAL_WA_FOOTER

        expected_last_line = (
            "Informasi Pelayanan Asrama dapat diakses melalui link "
            "https://sadewa-bp3curug.web.id/login/penghuni dengan memasukkan Kode Reservasi."
        )
        self.assertEqual(RESIDENT_PORTAL_WA_FOOTER, expected_last_line)

        with patch('bookings.services.send_whatsapp_notification') as mock_send:
            rsv = create_reservation_atomic(
                guest_name='Mas Bang',
                room=self.room,
                bed=self.bed_b,
                check_in=self.today,
                check_out=self.tomorrow,
                guest_wa='081234567890',
            )
            mock_send.assert_called_once()
            phone_arg, msg_arg = mock_send.call_args[0]
            self.assertEqual(phone_arg, '081234567890')
            self.assertEqual(mock_send.call_args[1].get('booking_code'), rsv.code)
            lines = msg_arg.strip().splitlines()
            self.assertEqual(lines[-1], expected_last_line)

        # Jika guest_wa kosong / '-', tidak mengirim WA
        with patch('bookings.services.send_whatsapp_notification') as mock_send_empty:
            create_reservation_atomic(
                guest_name='Tamu Tanpa WA',
                room=self.room,
                bed=self.bed_a,
                check_in=self.today,
                check_out=self.tomorrow,
                guest_wa='-',
            )
            mock_send_empty.assert_not_called()





