from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from .models import AttendanceSession

User = get_user_model()

# 1x1 pixel transparent PNG in base64
DUMMY_BASE64_IMAGE = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk"
    "+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


class AttendanceLiveCameraAndGPSTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='petugas_jaga',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Putra Bangkit W'
        )
        self.admin = User.objects.create_user(
            username='admin_asrama',
            password='password123',
            role='Admin',
            status='active',
            full_name='Ade Sugandi'
        )
        self.client = Client()
        self.client.login(username='petugas_jaga', password='password123')

    def test_live_camera_check_in_and_check_out(self):
        today = timezone.localdate()

        # 1. Presensi Masuk (Check-In) with live camera Base64 photo & GPS area
        response = self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',
            'gps': '-6.239123,106.561234',
            'location_area': 'Kompleks Asrama BP3 Curug, Tangerang',
            'photo_data': DUMMY_BASE64_IMAGE,
            'notes': 'Serah terima pos jaga dalam keadaan kondusif'
        })
        self.assertEqual(response.status_code, 302)

        session = AttendanceSession.objects.filter(officer=self.user, work_date=today).first()
        self.assertIsNotNone(session)
        self.assertEqual(session.shift, 'Pagi')
        self.assertEqual(session.departure_gps, '-6.239123,106.561234')
        self.assertEqual(session.departure_location, 'Kompleks Asrama BP3 Curug, Tangerang')
        self.assertTrue(bool(session.departure_photo))
        self.assertIsNotNone(session.departure_at)
        self.assertIsNone(session.return_at)

        # 2. Presensi Pulang (Check-Out) with live camera Base64 photo & GPS area
        response = self.client.post(reverse('attendance'), {
            'action_type': 'check_out',
            'gps': '-6.239150,106.561280',
            'location_area': 'Pos Satpam Utama, Curug, Tangerang',
            'photo_data': DUMMY_BASE64_IMAGE,
            'notes': 'Tugas shift pagi selesai, situasi aman'
        })
        self.assertEqual(response.status_code, 302)

        session.refresh_from_db()
        self.assertIsNotNone(session.return_at)
        self.assertEqual(session.return_gps, '-6.239150,106.561280')
        self.assertEqual(session.return_location, 'Pos Satpam Utama, Curug, Tangerang')
        self.assertTrue(bool(session.return_photo))
        self.assertIn('Tugas shift pagi selesai', session.notes)

    def test_check_in_with_native_photo_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        test_img = SimpleUploadedFile("kamera_hp.jpg", b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xff\xdb\x00C\x00", content_type="image/jpeg")
        response = self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Malam',
            'gps': '-6.239100,106.561200',
            'location_area': 'Pos Utara',
            'native_photo': test_img,
        })
        self.assertEqual(response.status_code, 302)
        today = timezone.localdate()
        session = AttendanceSession.objects.filter(officer=self.user, work_date=today).first()
        self.assertIsNotNone(session)
        self.assertTrue(bool(session.departure_photo))

    def test_check_in_without_photo_fails(self):
        # Should fail if neither camera photo nor file is provided
        response = self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Siang',
            'gps': '-6.239000,106.560000',
            'photo_data': '',
        })
        self.assertEqual(response.status_code, 302)
        today = timezone.localdate()
        self.assertFalse(AttendanceSession.objects.filter(officer=self.user, work_date=today).exists())

    def test_attendance_recap_view(self):
        # Test admin viewing attendance recap
        self.client.login(username='admin_asrama', password='password123')
        response = self.client.get(reverse('attendance_recap'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Daftar Sesi Kerja &amp; Shift Petugas')

    def test_attendance_recap_date_range_filter(self):
        """
        Pengujian filter rentang periode tanggal (start_date & end_date) pada Rekap Kehadiran.
        """
        import datetime
        self.client.login(username='admin_asrama', password='password123')

        # Buat sesi kehadiran di tanggal berbeda
        d1 = datetime.date(2026, 10, 1)
        d2 = datetime.date(2026, 10, 10)
        d3 = datetime.date(2026, 10, 25)

        s1 = AttendanceSession.objects.create(officer=self.user, work_date=d1, shift='Pagi')
        s2 = AttendanceSession.objects.create(officer=self.user, work_date=d2, shift='Siang')
        s3 = AttendanceSession.objects.create(officer=self.user, work_date=d3, shift='Malam')

        # Filter periode 05-10-2026 s.d 15-10-2026
        res = self.client.get(reverse('attendance_recap'), {
            'start_date': '2026-10-05',
            'end_date': '2026-10-15'
        })
        self.assertEqual(res.status_code, 200)
        attendances = list(res.context['attendances'])
        att_ids = [a.id for a in attendances]
        self.assertIn(s2.id, att_ids)
        self.assertNotIn(s1.id, att_ids)
        self.assertNotIn(s3.id, att_ids)

    def test_attendance_export_excel_with_columns_and_rows(self):
        """
        Pengujian ekspor Excel (.xlsx) dengan pemilihan baris (selected_ids) dan kolom spesifik.
        """
        import datetime
        self.client.login(username='admin_asrama', password='password123')

        d = datetime.date(2026, 10, 20)
        s1 = AttendanceSession.objects.create(
            officer=self.user, work_date=d, shift='Pagi',
            departure_at=timezone.now(),
            departure_location='Pos Utama Asrama'
        )

        res = self.client.get(reverse('attendance_recap_export'), {
            'format': 'excel',
            'selected_ids': str(s1.id),
            'columns': 'no,officer_name,work_date,shift,departure_time,departure_location',
            'include_ttd': '1'
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(
            res['Content-Type'],
            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        self.assertIn('attachment; filename="Rekap_Presensi_', res['Content-Disposition'])
        self.assertIn('.xlsx"', res['Content-Disposition'])
        self.assertGreater(len(res.content), 1000)

    def test_attendance_export_pdf_with_columns_and_rows(self):
        """
        Pengujian ekspor PDF (A4 Landscape) dengan pemilihan baris dan kolom.
        """
        import datetime
        self.client.login(username='admin_asrama', password='password123')

        d = datetime.date(2026, 10, 21)
        s1 = AttendanceSession.objects.create(
            officer=self.user, work_date=d, shift='Siang',
            departure_at=timezone.now(),
            return_at=timezone.now() + datetime.timedelta(hours=8),
            departure_location='Pos Selatan',
            return_location='Pos Selatan'
        )

        res = self.client.get(reverse('attendance_recap_export'), {
            'format': 'pdf',
            'selected_ids': str(s1.id),
            'columns': 'no,officer_name,work_date,shift,departure_time,return_time,work_duration,ttd',
            'include_ttd': '1'
        })
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res['Content-Type'], 'application/pdf')
        self.assertIn('attachment; filename="Rekap_Presensi_', res['Content-Disposition'])
        self.assertIn('.pdf"', res['Content-Disposition'])
        # File PDF dimulai dengan magic bytes %PDF
        self.assertTrue(res.content.startswith(b'%PDF'))

    def test_attendance_export_unauthorized(self):
        """
        Pengguna tanpa izin dilarang mengakses export rekap presensi.
        """
        user_biasa = User.objects.create_user(
            username='user_biasa',
            password='password123',
            role='User',
            status='active'
        )
        self.client.login(username='user_biasa', password='password123')
        res = self.client.get(reverse('attendance_recap_export'), {'format': 'excel'})
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.url, reverse('dashboard'))


    def test_admin_bulk_delete_attendance_json(self):
        """
        Admin dapat menghapus beberapa riwayat presensi sekaligus melalui request JSON.
        """
        import datetime
        self.client.login(username='admin_asrama', password='password123')

        d1 = datetime.date(2026, 10, 11)
        d2 = datetime.date(2026, 10, 12)
        d3 = datetime.date(2026, 10, 13)

        s1 = AttendanceSession.objects.create(officer=self.user, work_date=d1, shift='Pagi')
        s2 = AttendanceSession.objects.create(officer=self.user, work_date=d2, shift='Siang')
        s3 = AttendanceSession.objects.create(officer=self.user, work_date=d3, shift='Malam')

        # Admin menceklist dan menghapus s1 dan s2
        res = self.client.post(
            reverse('attendance_recap_delete'),
            data={'ids': [s1.id, s2.id]},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data.get('success'))
        self.assertEqual(data.get('deleted_count'), 2)

        # Pastikan s1 dan s2 terhapus, sedangkan s3 tetap ada
        self.assertFalse(AttendanceSession.objects.filter(id=s1.id).exists())
        self.assertFalse(AttendanceSession.objects.filter(id=s2.id).exists())
        self.assertTrue(AttendanceSession.objects.filter(id=s3.id).exists())

    def test_admin_bulk_delete_attendance_form_data(self):
        """
        Admin dapat menghapus riwayat presensi melalui form POST standard.
        """
        import datetime
        self.client.login(username='admin_asrama', password='password123')

        d = datetime.date(2026, 10, 14)
        s = AttendanceSession.objects.create(officer=self.user, work_date=d, shift='Pagi')

        res = self.client.post(
            reverse('attendance_recap_delete'),
            data={'ids': [s.id]}
        )
        self.assertEqual(res.status_code, 302)
        self.assertFalse(AttendanceSession.objects.filter(id=s.id).exists())

    def test_unauthorized_user_cannot_delete_attendance(self):
        """
        Pengguna non-admin / petugas biasa tidak berhak menghapus riwayat presensi (403 Forbidden).
        """
        import datetime
        # Petugas biasa yang login
        self.client.login(username='petugas_jaga', password='password123')

        d = datetime.date(2026, 10, 15)
        s = AttendanceSession.objects.create(officer=self.user, work_date=d, shift='Pagi')

        res = self.client.post(
            reverse('attendance_recap_delete'),
            data={'ids': [s.id]},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 403)
        # Pastikan data TIDAK terhapus
        self.assertTrue(AttendanceSession.objects.filter(id=s.id).exists())

    def test_bulk_delete_empty_or_invalid_ids(self):
        """
        Validasi error ketika IDs yang dikirim kosong atau tidak valid.
        """
        self.client.login(username='admin_asrama', password='password123')

        # Kosong
        res = self.client.post(
            reverse('attendance_recap_delete'),
            data={'ids': []},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 400)

        # ID tidak valid / tidak ada di DB
        res = self.client.post(
            reverse('attendance_recap_delete'),
            data={'ids': [999999]},
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 404)

    def test_recap_view_can_delete_context_for_admin(self):
        """
        Context can_delete bernilai True untuk Admin di halaman Rekap Kehadiran.
        """
        self.client.login(username='admin_asrama', password='password123')
        res = self.client.get(reverse('attendance_recap'))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.context['can_delete'])
        self.assertContains(res, 'Hapus Terpilih')

    def test_full_time_shifts_dropdown_and_workflow(self):
        """
        Pengujian dropdown Shift Jaga baru:
        Full time 1 (07:00 - 23:00) dan Full time 2 (15:00 - 07:00).
        """
        import datetime
        self.client.login(username='petugas_jaga', password='password123')

        # 1. Halaman presensi menampilkan opsi Full time 1 dan Full time 2
        res_presensi = self.client.get(reverse('attendance'))
        self.assertEqual(res_presensi.status_code, 200)
        self.assertContains(res_presensi, 'Full time 1 (07:00 - 23:00)')
        self.assertContains(res_presensi, 'Full time 2 (15:00 - 07:00)')

        # 2. Halaman rekap menampilkan opsi Full time 1 dan Full time 2 di filter
        self.client.login(username='admin_asrama', password='password123')
        res_recap = self.client.get(reverse('attendance_recap'))
        self.assertEqual(res_recap.status_code, 200)
        self.assertContains(res_recap, 'Full time 1 (07:00 - 23:00)')
        self.assertContains(res_recap, 'Full time 2 (15:00 - 07:00)')

        # 3. Buat sesi dengan shift Full time 1 dan Full time 2
        d1 = datetime.date(2026, 11, 1)
        d2 = datetime.date(2026, 11, 2)
        s1 = AttendanceSession.objects.create(officer=self.user, work_date=d1, shift='Full time 1')
        s2 = AttendanceSession.objects.create(officer=self.user, work_date=d2, shift='Full time 2')

        # Filter shift Full time 1 di rekap
        res_filter = self.client.get(reverse('attendance_recap'), {'shift': 'Full time 1'})
        self.assertEqual(res_filter.status_code, 200)
        att_ids = [a.id for a in res_filter.context['attendances']]
        self.assertIn(s1.id, att_ids)
        self.assertIn(s1.id, att_ids)
        self.assertNotIn(s2.id, att_ids)

    def test_today_officers_menubar_and_view_from_attendance_data(self):
        """
        Pengujian menubar & halaman Petugas Hari Ini:
        Menampilkan Nama Petugas, Shift, No WA/Telpon, dan Foto dari data presensi hari ini.
        """
        self.user.phone_wa = '081234567890'
        self.user.save()

        self.client.login(username='petugas_jaga', password='password123')
        today = timezone.localdate()

        # Lakukan presensi masuk dengan foto dan nomor WA
        res_checkin = self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',
            'phone_wa': '081299887766',
            'gps': '-6.239123,106.561234',
            'location_area': 'Pos Jaga Utama Asrama',
            'photo_data': DUMMY_BASE64_IMAGE,
            'notes': 'Bertugas shift pagi'
        })
        self.assertEqual(res_checkin.status_code, 302)

        # Pastikan phone_wa tersimpan pada profil petugas
        self.user.refresh_from_db()
        self.assertEqual(self.user.phone_wa, '081299887766')

        # Buka halaman Petugas Hari Ini
        res_today = self.client.get(reverse('today_officers'))
        self.assertEqual(res_today.status_code, 200)
        self.assertContains(res_today, 'Petugas Hari Ini')
        self.assertContains(res_today, 'Putra Bangkit W')
        self.assertContains(res_today, 'Pagi (07:00 - 15:00)')
        self.assertContains(res_today, '081299887766')
        self.assertContains(res_today, 'https://wa.me/6281299887766')

        officers = res_today.context['today_officers']
        self.assertEqual(len(officers), 1)
        self.assertEqual(officers[0].officer_name, 'Putra Bangkit W')
        self.assertEqual(officers[0].shift, 'Pagi')
        self.assertEqual(officers[0].officer_phone, '081299887766')
        self.assertTrue(bool(officers[0].photo_url))

        # ID Card sekarang mendukung foto profil petugas
        from django.core.files.uploadedfile import SimpleUploadedFile
        tiny_gif = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        self.user.profile_photo = SimpleUploadedFile("my_profile.gif", tiny_gif, content_type="image/gif")
        self.user.save()

        res_today_profile = self.client.get(reverse('today_officers'))
        self.assertEqual(res_today_profile.status_code, 200)
        self.assertContains(res_today_profile, 'ID CARD')
        officers_prof = res_today_profile.context['today_officers']
        self.assertTrue(officers_prof[0].has_profile_photo)
        self.assertEqual(officers_prof[0].photo_url, self.user.profile_photo.url)

        # Petugas atau admin dapat memperbarui foto profil langsung dari halaman Petugas Hari Ini
        new_prof = SimpleUploadedFile("new_profile.gif", tiny_gif, content_type="image/gif")
        res_post_photo = self.client.post(reverse('today_officers'), {
            'action': 'update_profile_photo',
            'officer_id': self.user.id,
            'profile_photo': new_prof,
        })
        self.assertEqual(res_post_photo.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue('new_profile' in self.user.profile_photo.name)

    def test_today_officers_table_hidden_when_access_denied(self):
        """
        Jika hak akses tbl_today_officers tidak diizinkan, tabel dan judul tabel disembunyikan.
        """
        from access.models import MenuPermission
        # Default: user can view table
        res_default = self.client.get(reverse('today_officers'))
        self.assertEqual(res_default.status_code, 200)
        self.assertTrue(res_default.context['can_view_table'])
        self.assertContains(res_default, 'Tabel Daftar Petugas Jaga')

        # Custom denied
        MenuPermission.objects.update_or_create(
            role=self.user.role,
            menu_key='tbl_today_officers',
            defaults={'custom_allowed': False, 'level': 0}
        )

        res_denied = self.client.get(reverse('today_officers'))
        self.assertEqual(res_denied.status_code, 200)
        self.assertFalse(res_denied.context['can_view_table'])
        self.assertNotContains(res_denied, 'Tabel Daftar Petugas Jaga')
        # ID Card still rendered
        self.assertContains(res_denied, 'ID CARD')

    def test_attendance_export_custom_header_no_total_and_signature_layout(self):
        """
        Verifikasi aturan ekspor Rekap Kehadiran (PDF & Excel):
        1. Tidak ada tulisan judul 'BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)'
        2. Tidak ada baris jumlah total data pada tabel
        3. Tanda tangan Mengetahui Kepala Unit Asrama (ADE SUGANDI) di sebelah kiri,
           sedangkan Pembuat Laporan di sebelah kanan sesuai nama akun
        4. Mendukung pembubuhan tanda tangan (TTD)
        """
        import datetime
        import io
        import openpyxl

        from access.models import MenuPermission
        MenuPermission.objects.update_or_create(role='Petugas', menu_key='attendance_recap', defaults={'custom_allowed': True, 'level': 0})
        MenuPermission.objects.update_or_create(role='Petugas', menu_key='tbl_attendance_recap', defaults={'custom_allowed': True, 'level': 0})

        # Login sebagai petugas_jaga (Putra Bangkit W)
        self.client.login(username='petugas_jaga', password='password123')

        d = datetime.date(2026, 10, 22)
        s1 = AttendanceSession.objects.create(
            officer=self.user,
            work_date=d,
            shift='Pagi',
            departure_at=timezone.now(),
            departure_location='Pos Jaga Asrama'
        )

        # 1. Uji Export Excel via POST beserta tanda tangan pembuat laporan
        res_excel = self.client.post(reverse('attendance_recap_export'), {
            'format': 'excel',
            'selected_ids': str(s1.id),
            'columns': 'no,officer_name,work_date,shift,departure_time,return_time',
            'reporter_signature': DUMMY_BASE64_IMAGE,
            'show_kanit_ttd': '1',
        })
        self.assertEqual(res_excel.status_code, 200)

        wb = openpyxl.load_workbook(io.BytesIO(res_excel.content))
        ws = wb.active

        all_values = []
        for row in ws.iter_rows(values_only=True):
            for v in row:
                if v is not None:
                    all_values.append(str(v))
        joined_text = "\n".join(all_values)

        # Pastikan sub-judul BP3 CURUG dan baris TOTAL sudah dihilangkan
        self.assertNotIn("BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)", joined_text)
        self.assertNotIn("TOTAL KESELURUHAN", joined_text)

        # Pastikan Kepala Unit Asrama (ADE SUGANDI) di sebelah kiri (kolom 2) dan Pembuat Laporan (Putra Bangkit W) di sebelah kanan
        left_col_vals = [str(ws.cell(row=r, column=2).value or '') for r in range(1, ws.max_row + 1)]
        self.assertIn("Mengetahui,", left_col_vals)
        self.assertIn("Kepala Unit Asrama,", left_col_vals)
        self.assertIn("ADE SUGANDI", left_col_vals)

        self.assertIn("Pembuat Laporan,", joined_text)
        self.assertIn("Putra Bangkit W", joined_text)

        # 2. Uji Export PDF via POST beserta tanda tangan pembuat laporan
        res_pdf = self.client.post(reverse('attendance_recap_export'), {
            'format': 'pdf',
            'selected_ids': str(s1.id),
            'columns': 'no,officer_name,work_date,shift,departure_time,return_time',
            'reporter_signature': DUMMY_BASE64_IMAGE,
            'show_kanit_ttd': '1',
        })
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF'))
