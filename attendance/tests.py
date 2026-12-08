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


class DutyScheduleAsramaTests(TestCase):
    """
    Pengujian lengkap Menu 'Jadwal Piket Asrama':
    - Kalender & Tanggal Merah / Hari Libur Nasional otomatis sesuai bulan terpilih + kustom Admin
    - Pengaturan & perubahan skema jadwal + pola rotasi oleh Admin
    - Penambahan, pengubahan, penggantian, pengurutan, dan penghapusan personel berdasarkan akun
    - Distribusi otomatis jadwal ke akun & sinkronisasi wajib dengan Presensi Petugas
    - Edit sel shift langsung (AJAX) + otorisasi non-Admin
    - Export Excel (.xlsx) dan PDF
    """

    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_piket',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin Asrama',
        )
        self.officers = []
        names = [
            ('ari_s', 'Ari Sulaeman', 'Petugas'),
            ('andriana', 'Andriana', 'Petugas'),
            ('nur_a', 'Nur Afriyanti', 'Petugas'),
            ('rani_r', 'Rani Hartian', 'Petugas'),
            ('raya_k', 'Raya Kastara', 'CS'),
            ('khaerudin', 'Khaerudin', 'Petugas'),
            ('raden_s', 'Raden Syaifullah', 'CS'),
            ('agus_s', 'Agus Syahril', 'CS'),
        ]
        for uname, fname, role in names:
            self.officers.append(
                User.objects.create_user(
                    username=uname,
                    password='password123',
                    role=role,
                    status='active',
                    full_name=fname,
                )
            )
        self.extra_officer = User.objects.create_user(
            username='budi_baru',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Budi Santoso',
        )
        self.client = Client()

    def test_automatic_holidays_follow_selected_calendar_month(self):
        self.client.login(username='admin_piket', password='password123')

        # Desember 2026: harus otomatis memuat Hari Raya Natal (25 Des 2026)
        res_dec = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertEqual(res_dec.status_code, 200)
        self.assertContains(res_dec, 'Hari Raya Natal')
        self.assertContains(res_dec, 'JADWAL SHIFT KERJA BULAN DESEMBER 2026')

        # Agustus 2026: harus otomatis memuat 17 Agu (Hari Kemerdekaan RI) & 25 Agu (Maulid Nabi)
        res_aug = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 8})
        self.assertEqual(res_aug.status_code, 200)
        self.assertContains(res_aug, 'Hari Kemerdekaan RI')
        self.assertContains(res_aug, 'Maulid Nabi Muhammad SAW')

        # Admin menambahkan Cuti Bersama kustom pada 24 Des 2026
        res_add_hol = self.client.post(reverse('duty_schedule'), {
            'action': 'save_holiday',
            'year': 2026,
            'month': 12,
            'holiday_date': '2026-12-24',
            'holiday_name': 'Cuti Bersama Natal',
            'holiday_category': 'cuti_bersama',
        })
        self.assertEqual(res_add_hol.status_code, 302)
        res_dec2 = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertContains(res_dec2, 'Cuti Bersama Natal')

    def test_add_8_personnel_balanced_distribution_and_rekap_beban_kerja(self):
        from .models import DutySchedulePlan, DutyScheduleEntry

        self.client.login(username='admin_piket', password='password123')
        res = self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(u.id) for u in self.officers],
            'rebalance_after': '1',
        })
        self.assertEqual(res.status_code, 302)

        plan = DutySchedulePlan.objects.get(year=2026, month=12)
        self.assertEqual(plan.personnel.count(), 8)
        # 8 personel x 31 hari di Desember 2026 = 248 entri terdistribusi
        self.assertEqual(DutyScheduleEntry.objects.filter(plan=plan).count(), 8 * 31)

        # Dengan 8 personel & siklus 8 hari P,P,S,S,M,M,L,L, setiap hari memiliki tepat 2 P, 2 S, 2 M, 2 L
        res_view = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertEqual(res_view.status_code, 200)
        rows = res_view.context['rows']
        self.assertEqual(len(rows), 31)
        for row in rows:
            self.assertEqual(row['counts']['P'], 2)
            self.assertEqual(row['counts']['S'], 2)
            self.assertEqual(row['counts']['M'], 2)
            self.assertEqual(row['counts']['L'], 2)

        # Pastikan 25 Des 2026 bertanda Libur Nasional (Hari Raya Natal)
        dec25 = next(r for r in rows if r['date_iso'] == '2026-12-25')
        self.assertTrue(dec25['is_holiday'])
        self.assertIn('Hari Raya Natal', dec25['keterangan'])

        # Pastikan Rekapitulasi Beban Kerja Personil tampil lengkap
        self.assertContains(res_view, 'REKAPITULASI BEBAN KERJA PERSONIL')
        self.assertContains(res_view, 'Ari Sulaeman')
        self.assertContains(res_view, 'TOTAL KESELURUHAN')

    def test_admin_change_scheme_and_manage_personnel(self):
        from .models import DutySchedulePlan, DutySchedulePersonnel, DutyScheduleEntry

        self.client.login(username='admin_piket', password='password123')
        # Tambah 4 personel untuk Desember 2026
        self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(u.id) for u in self.officers[:4]],
            'rebalance_after': '1',
        })

        # Admin mengubah skema menjadi 2 Shift (Pagi, Siang) Pola 4 Kerja - 2 Libur
        res_scheme = self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL 2 SHIFT DESEMBER 2026',
            'scheme_preset': '2_shift_ps_4_2',
            'rotation_pattern': 'P,P,S,S,L,L',
            'enforce_attendance': '1',
            'apply_now': '1',
            'rebalance_offsets': '1',
        })
        self.assertEqual(res_scheme.status_code, 302)
        plan = DutySchedulePlan.objects.get(year=2026, month=12)
        self.assertEqual(plan.rotation_pattern, 'P,P,S,S,L,L')
        # Tidak boleh ada kode M lagi pada entri bulan ini
        self.assertFalse(DutyScheduleEntry.objects.filter(plan=plan, shift_code='M').exists())

        # Admin mengganti personel pertama (Ari Sulaeman -> Budi Santoso)
        first_p = DutySchedulePersonnel.objects.filter(plan=plan).order_by('order').first()
        res_upd = self.client.post(reverse('duty_schedule'), {
            'action': 'update_personnel',
            'year': 2026,
            'month': 12,
            'personnel_id': first_p.id,
            'officer_id': self.extra_officer.id,
            'display_name': 'Budi S',
            'rotation_offset': '0',
        })
        self.assertEqual(res_upd.status_code, 302)
        first_p.refresh_from_db()
        self.assertEqual(first_p.officer_id, self.extra_officer.id)
        self.assertEqual(first_p.label_name, 'Budi S')
        # Jadwal otomatis berpindah distribusi ke akun Budi Santoso
        self.assertEqual(DutyScheduleEntry.objects.filter(plan=plan, officer=self.extra_officer).count(), 31)
        self.assertEqual(DutyScheduleEntry.objects.filter(plan=plan, officer=self.officers[0]).count(), 0)

        # Admin edit satu sel secara manual via AJAX
        res_cell = self.client.post(
            reverse('duty_schedule_update_cell'),
            data={
                'year': 2026,
                'month': 12,
                'officer_id': self.extra_officer.id,
                'work_date': '2026-12-10',
                'shift_code': 'M',
            },
            content_type='application/json',
        )
        self.assertEqual(res_cell.status_code, 200)
        self.assertTrue(res_cell.json().get('success'))
        entry = DutyScheduleEntry.objects.get(plan=plan, officer=self.extra_officer, work_date='2026-12-10')
        self.assertEqual(entry.shift_code, 'M')
        self.assertTrue(entry.is_manual_override)

        # Non-admin dilarang mengubah sel via AJAX (403)
        self.client.login(username='ari_s', password='password123')
        res_forbid = self.client.post(
            reverse('duty_schedule_update_cell'),
            data={
                'year': 2026,
                'month': 12,
                'officer_id': self.extra_officer.id,
                'work_date': '2026-12-10',
                'shift_code': 'P',
            },
            content_type='application/json',
        )
        self.assertEqual(res_forbid.status_code, 403)

    def test_distributed_schedule_enforces_presensi_shift_and_off_duty(self):
        from .models import DutySchedulePlan, DutyScheduleEntry

        today = timezone.localdate()
        officer_work = self.officers[0]
        officer_off = self.officers[1]

        self.client.login(username='admin_piket', password='password123')
        self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': today.year,
            'month': today.month,
            'officer_ids': [str(officer_work.id), str(officer_off.id)],
        })

        plan = DutySchedulePlan.objects.get(year=today.year, month=today.month)
        # Paksa hari ini officer_work = Shift Siang (S), dan officer_off = Libur (L)
        DutyScheduleEntry.objects.filter(plan=plan, officer=officer_work, work_date=today).update(shift_code='S')
        DutyScheduleEntry.objects.filter(plan=plan, officer=officer_off, work_date=today).update(shift_code='L')

        # 1. Login sebagai officer_work (terjadwal Siang):
        #    Meskipun form POST mencoba mengirim shift 'Pagi', backend memaksa 'Siang' sesuai jadwal terdistribusi!
        self.client.login(username=officer_work.username, password='password123')
        res_get = self.client.get(reverse('attendance'))
        self.assertEqual(res_get.status_code, 200)
        self.assertContains(res_get, 'Jadwal Piket Hari Ini: Shift Siang')
        self.assertContains(res_get, 'Sesuai Jadwal')

        res_post = self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',  # mencoba memilih shift berbeda
            'gps': '-6.239123,106.561234',
            'location_area': 'Asrama BP3 Curug',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        self.assertEqual(res_post.status_code, 302)
        sess = AttendanceSession.objects.filter(officer=officer_work, work_date=today).first()
        self.assertIsNotNone(sess)
        self.assertEqual(sess.shift, 'Siang')

        # 2. Login sebagai officer_off (terjadwal Libur / L):
        #    Presensi masuk ditolak karena jadwal hari ini adalah Libur.
        self.client.login(username=officer_off.username, password='password123')
        res_off_get = self.client.get(reverse('attendance'))
        self.assertEqual(res_off_get.status_code, 200)
        self.assertContains(res_off_get, 'Libur / Off Duty (L)')

        res_off_post = self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',
            'gps': '-6.239123,106.561234',
            'location_area': 'Asrama BP3 Curug',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        self.assertEqual(res_off_post.status_code, 302)
        self.assertFalse(AttendanceSession.objects.filter(officer=officer_off, work_date=today).exists())

    def test_duty_schedule_export_excel_and_pdf(self):
        import io
        import openpyxl

        self.client.login(username='admin_piket', password='password123')
        self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(u.id) for u in self.officers],
            'rebalance_after': '1',
        })

        # Export Excel
        res_xl = self.client.get(reverse('duty_schedule_export'), {'year': 2026, 'month': 12, 'format': 'excel'})
        self.assertEqual(res_xl.status_code, 200)
        self.assertIn('.xlsx"', res_xl['Content-Disposition'])
        wb = openpyxl.load_workbook(io.BytesIO(res_xl.content))
        self.assertIn('Jadwal Shift', wb.sheetnames)
        self.assertIn('Rekap Beban Kerja', wb.sheetnames)
        # Pastikan tulisan cetak berada di footer halaman (margin bawah) pada kedua sheet
        for sheet_name in ('Jadwal Shift', 'Rekap Beban Kerja'):
            ws = wb[sheet_name]
            self.assertIn('Dicetak melalui Sistem SADEWA Asrama BP3 Curug', ws.oddFooter.left.text or '')

        # Export PDF
        res_pdf = self.client.get(reverse('duty_schedule_export'), {'year': 2026, 'month': 12, 'format': 'pdf'})
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF'))

    def test_avoid_morning_shift_on_weekdays_checkbox_rule(self):
        """
        Pengujian aturan ceklist/unchecklist 'Hindari Shift Pagi Selain Sabtu, Minggu & Tanggal Merah':
        - Saat dicentang: Senin–Jumat bukan tanggal merah TIDAK memiliki shift P (Cek P == 0),
          sedangkan Sabtu, Minggu, dan Tanggal Merah (misal 25 Des Natal & Cuti Bersama kustom) tetap memiliki shift P.
        - Saat centang dihapus (unchecklist): Shift P kembali aktif di semua hari kerja.
        """
        from .models import DutySchedulePlan

        self.client.login(username='admin_piket', password='password123')
        self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(u.id) for u in self.officers],
            'rebalance_after': '1',
        })

        # 1. Aktifkan ceklist 'avoid_morning_on_weekdays'
        res_on = self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL SHIFT KERJA BULAN DESEMBER 2026',
            'scheme_preset': '3_shift_6_2',
            'rotation_pattern': 'P,P,S,S,M,M,L,L',
            'enforce_attendance': '1',
            'avoid_morning_on_weekdays': '1',
            'apply_now': '1',
            'rebalance_offsets': '1',
        })
        self.assertEqual(res_on.status_code, 302)

        plan = DutySchedulePlan.objects.get(year=2026, month=12)
        self.assertTrue(plan.avoid_morning_on_weekdays)

        res_view = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertEqual(res_view.status_code, 200)
        self.assertContains(res_view, 'Hindari Shift Pagi (Selain Sabtu, Minggu &amp; Tanggal Merah)')

        for row in res_view.context['rows']:
            if row['is_weekend'] or row['is_holiday']:
                # Sabtu, Minggu, dan Tanggal Merah (termasuk Jumat 25 Des Natal) tetap ada Shift Pagi (2 orang)
                self.assertEqual(row['counts']['P'], 2, f"Tanggal {row['date_iso']} ({row['day_name']}) harus tetap ada shift P")
            else:
                # Senin–Jumat biasa: TIDAK ada shift Pagi
                self.assertEqual(row['counts']['P'], 0, f"Tanggal {row['date_iso']} ({row['day_name']}) harus menghindari shift P")
            # Shift Siang & Malam tetap terjaga 2 orang setiap hari
            self.assertEqual(row['counts']['S'], 2)
            self.assertEqual(row['counts']['M'], 2)

        # 2. Tambahkan Tanggal Merah kustom pada Kamis 24 Des 2026 -> otomatis Shift Pagi aktif pada 24 Des!
        self.client.post(reverse('duty_schedule'), {
            'action': 'save_holiday',
            'year': 2026,
            'month': 12,
            'holiday_date': '2026-12-24',
            'holiday_name': 'Cuti Bersama Natal',
            'holiday_category': 'cuti_bersama',
        })
        res_hol = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        dec24 = next(r for r in res_hol.context['rows'] if r['date_iso'] == '2026-12-24')
        self.assertTrue(dec24['is_holiday'])
        self.assertEqual(dec24['counts']['P'], 2)

        # 3. Hapus centang (unchecklist) 'avoid_morning_on_weekdays' -> Shift Pagi kembali aktif di semua hari
        res_off = self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL SHIFT KERJA BULAN DESEMBER 2026',
            'scheme_preset': '3_shift_6_2',
            'rotation_pattern': 'P,P,S,S,M,M,L,L',
            'enforce_attendance': '1',
            'apply_now': '1',
            'rebalance_offsets': '1',
        })
        self.assertEqual(res_off.status_code, 302)
        plan.refresh_from_db()
        self.assertFalse(plan.avoid_morning_on_weekdays)

        res_view_off = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        for row in res_view_off.context['rows']:
            self.assertEqual(row['counts']['P'], 2)

    def test_per_personnel_allowed_shifts_assignment_and_distribution(self):
        """
        Pengujian penentuan shift per personel pada Kelola Personel Piket:
        - Muslimah: P (hanya dijadwalkan shift Pagi + Libur)
        - Koswara: P, S (hanya dijadwalkan shift Pagi & Siang + Libur)
        - Ari: P, S, M (bisa semua shift: Pagi, Siang, Malam + Libur)
        - Pengubahan shift personel eksisting langsung menyinkronkan jadwal bulan berjalan
        - Salin dari bulan sebelumnya tetap mempertahankan pengaturan shift per personel
        - Pola dengan jumlah hari kerja ganjil (P,S,M,L) tetap membagi P dan S secara seimbang
        """
        from .models import DutySchedulePlan, DutySchedulePersonnel, DutyScheduleEntry
        from .schedule_services import build_personnel_effective_pattern

        muslimah = User.objects.create_user(
            username='muslimah',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Muslimah',
        )
        koswara = User.objects.create_user(
            username='koswara',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Koswara',
        )
        ari = self.officers[0]  # Ari Sulaeman

        # 1. Uji pola efektif langsung pada helper
        base_8 = ['P', 'P', 'S', 'S', 'M', 'M', 'L', 'L']
        self.assertEqual(
            build_personnel_effective_pattern(base_8, ['P']),
            ['P', 'P', 'P', 'P', 'P', 'P', 'L', 'L'],
        )
        self.assertEqual(
            build_personnel_effective_pattern(base_8, ['P', 'S']),
            ['P', 'P', 'P', 'S', 'S', 'S', 'L', 'L'],
        )
        self.assertEqual(
            build_personnel_effective_pattern(base_8, ['P', 'S', 'M']),
            base_8,
        )
        # Pola 3 kerja - 1 libur dengan 2 shift (P, S) -> 2 siklus = 3 P, 3 S, 2 L seimbang
        eff_3_1_ps = build_personnel_effective_pattern(['P', 'S', 'M', 'L'], ['P', 'S'])
        self.assertEqual(eff_3_1_ps, ['P', 'P', 'S', 'L', 'P', 'S', 'S', 'L'])
        self.assertEqual(eff_3_1_ps.count('P'), 3)
        self.assertEqual(eff_3_1_ps.count('S'), 3)
        self.assertEqual(eff_3_1_ps.count('L'), 2)

        # 2. Tambah Muslimah (P), Koswara (P, S), dan Ari (P, S, M) via Kelola Personel Piket
        self.client.login(username='admin_piket', password='password123')
        res_add = self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(muslimah.id), str(koswara.id), str(ari.id)],
            f'allowed_shifts_{muslimah.id}': ['P'],
            f'allowed_shifts_{koswara.id}': ['P', 'S'],
            f'allowed_shifts_{ari.id}': ['P', 'S', 'M'],
            'rebalance_after': '1',
        })
        self.assertEqual(res_add.status_code, 302)

        plan = DutySchedulePlan.objects.get(year=2026, month=12)
        p_muslimah = DutySchedulePersonnel.objects.get(plan=plan, officer=muslimah)
        p_koswara = DutySchedulePersonnel.objects.get(plan=plan, officer=koswara)
        p_ari = DutySchedulePersonnel.objects.get(plan=plan, officer=ari)

        self.assertEqual(p_muslimah.allowed_shifts, 'P')
        self.assertEqual(p_koswara.allowed_shifts, 'P,S')
        self.assertEqual(p_ari.allowed_shifts, 'P,S,M')

        # Verifikasi entri jadwal Muslimah: hanya P dan L (tidak pernah S atau M)
        muslimah_codes = set(
            DutyScheduleEntry.objects.filter(plan=plan, officer=muslimah).values_list('shift_code', flat=True)
        )
        self.assertEqual(muslimah_codes, {'P', 'L'})

        # Verifikasi entri jadwal Koswara: hanya P, S, dan L (tidak pernah M)
        koswara_codes = set(
            DutyScheduleEntry.objects.filter(plan=plan, officer=koswara).values_list('shift_code', flat=True)
        )
        self.assertEqual(koswara_codes, {'P', 'S', 'L'})

        # Verifikasi entri jadwal Ari: mendapatkan P, S, M, dan L
        ari_codes = set(
            DutyScheduleEntry.objects.filter(plan=plan, officer=ari).values_list('shift_code', flat=True)
        )
        self.assertEqual(ari_codes, {'P', 'S', 'M', 'L'})

        # Verifikasi setiap hari di Desember 2026 ter-cover shift P minimal 1 orang berkat rebalance heterogen
        res_view = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertEqual(res_view.status_code, 200)
        self.assertContains(res_view, 'Shift Dilaksanakan:')
        for row in res_view.context['rows']:
            self.assertGreaterEqual(row['counts']['P'], 1)

        # 3. Ubah shift Koswara dari P,S menjadi S,M melalui update_personnel -> otomatis sinkron
        res_upd = self.client.post(reverse('duty_schedule'), {
            'action': 'update_personnel',
            'year': 2026,
            'month': 12,
            'personnel_id': p_koswara.id,
            'officer_id': koswara.id,
            'display_name': 'Koswara',
            'rotation_offset': '0',
            'has_allowed_shifts_field': '1',
            'allowed_shifts': ['S', 'M'],
        })
        self.assertEqual(res_upd.status_code, 302)
        p_koswara.refresh_from_db()
        self.assertEqual(p_koswara.allowed_shifts, 'S,M')
        koswara_codes_after = set(
            DutyScheduleEntry.objects.filter(plan=plan, officer=koswara).values_list('shift_code', flat=True)
        )
        self.assertEqual(koswara_codes_after, {'S', 'M', 'L'})

        # 4. Salin jadwal ke Januari 2027 -> pengaturan allowed_shifts ikut tersalin & tetap berlaku
        res_copy = self.client.post(reverse('duty_schedule'), {
            'action': 'copy_prev_month',
            'year': 2027,
            'month': 1,
            'continue_rotation': '1',
        })
        self.assertEqual(res_copy.status_code, 302)
        jan_plan = DutySchedulePlan.objects.get(year=2027, month=1)
        jan_muslimah = DutySchedulePersonnel.objects.get(plan=jan_plan, officer=muslimah)
        jan_koswara = DutySchedulePersonnel.objects.get(plan=jan_plan, officer=koswara)
        self.assertEqual(jan_muslimah.allowed_shifts, 'P')
        self.assertEqual(jan_koswara.allowed_shifts, 'S,M')
        self.assertEqual(
            set(DutyScheduleEntry.objects.filter(plan=jan_plan, officer=muslimah).values_list('shift_code', flat=True)),
            {'P', 'L'},
        )
        self.assertEqual(
            set(DutyScheduleEntry.objects.filter(plan=jan_plan, officer=koswara).values_list('shift_code', flat=True)),
            {'S', 'M', 'L'},
        )

    def test_scheme_shift_quotas_management_and_constraints(self):
        """
        Pengujian pengelolaan jumlah personel per shift pada Pengaturan Skema Jadwal:
        1. Atur kuota harian P=3, S=2, M=1 untuk 8 personel -> setiap hari tepat 3 P, 2 S, 1 M, 2 L
           dan tidak ada transisi berbahaya M -> P secara berturut-turut.
        2. Kombinasi kuota P=2, S=2, M=1 dengan pembatasan shift per personel (Muslimah: P, Koswara: P,S):
           setiap hari tetap memenuhi P=2, S=2, M=1 serta mematuhi allowed_shifts masing-masing personel.
        3. Kombinasi dengan aturan avoid_morning_on_weekdays: hari kerja biasa P=0 sementara S=2 & M=1 tetap terpenuhi.
        4. Salin ke bulan berikutnya mempertahankan shift_quotas.
        5. Kosongkan semua kuota (Reset Auto) mengembalikan ke pembagian pola rotasi standar (2 P, 2 S, 2 M, 2 L).
        """
        from .models import DutySchedulePlan, DutySchedulePersonnel, DutyScheduleEntry

        self.client.login(username='admin_piket', password='password123')
        # Tambahkan 8 personel standar
        self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(u.id) for u in self.officers],
            'rebalance_after': '1',
        })

        # 1. Simpan skema dengan kuota P=3, S=2, M=1
        res_q1 = self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL SHIFT KUOTA DESEMBER 2026',
            'scheme_preset': '3_shift_6_2',
            'rotation_pattern': 'P,P,S,S,M,M,L,L',
            'has_shift_quotas_field': '1',
            'quota_P': '3',
            'quota_S': '2',
            'quota_M': '1',
            'quota_F1': '',
            'quota_F2': '',
            'enforce_attendance': '1',
            'apply_now': '1',
        })
        self.assertEqual(res_q1.status_code, 302)

        plan = DutySchedulePlan.objects.get(year=2026, month=12)
        self.assertEqual(plan.get_shift_quotas(), {'P': 3, 'S': 2, 'M': 1})

        res_view1 = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertEqual(res_view1.status_code, 200)
        self.assertContains(res_view1, 'Kuota/Hari: P: 3')
        self.assertContains(res_view1, 'Target: 3')
        for row in res_view1.context['rows']:
            self.assertEqual(row['counts']['P'], 3)
            self.assertEqual(row['counts']['S'], 2)
            self.assertEqual(row['counts']['M'], 1)
            self.assertEqual(row['counts']['L'], 2)

        # Pastikan tidak ada transisi langsung M -> P pada seluruh personel
        for u in self.officers:
            seq = list(
                DutyScheduleEntry.objects.filter(plan=plan, officer=u)
                .order_by('work_date')
                .values_list('shift_code', flat=True)
            )
            for prev_c, cur_c in zip(seq, seq[1:]):
                self.assertFalse(prev_c == 'M' and cur_c == 'P', f"Transisi M -> P tidak boleh terjadi untuk {u.username}")

        # 2. Batasi shift personel #0 (P saja) dan #1 (P, S) lalu atur kuota P=2, S=2, M=1
        p0 = DutySchedulePersonnel.objects.get(plan=plan, officer=self.officers[0])
        p1 = DutySchedulePersonnel.objects.get(plan=plan, officer=self.officers[1])
        p0.allowed_shifts = 'P'
        p0.save(update_fields=['allowed_shifts'])
        p1.allowed_shifts = 'P,S'
        p1.save(update_fields=['allowed_shifts'])

        self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL SHIFT KUOTA DESEMBER 2026',
            'scheme_preset': '3_shift_6_2',
            'rotation_pattern': 'P,P,S,S,M,M,L,L',
            'has_shift_quotas_field': '1',
            'quota_P': '2',
            'quota_S': '2',
            'quota_M': '1',
            'enforce_attendance': '1',
            'apply_now': '1',
        })
        res_view2 = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        for row in res_view2.context['rows']:
            self.assertEqual(row['counts']['P'], 2)
            self.assertEqual(row['counts']['S'], 2)
            self.assertEqual(row['counts']['M'], 1)
            self.assertEqual(row['counts']['L'], 3)

        p0_codes = set(DutyScheduleEntry.objects.filter(plan=plan, officer=self.officers[0]).values_list('shift_code', flat=True))
        p1_codes = set(DutyScheduleEntry.objects.filter(plan=plan, officer=self.officers[1]).values_list('shift_code', flat=True))
        self.assertTrue(p0_codes.issubset({'P', 'L'}))
        self.assertTrue(p1_codes.issubset({'P', 'S', 'L'}))

        # 3. Aktifkan avoid_morning_on_weekdays dengan kuota P=2, S=2, M=1
        self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL SHIFT KUOTA DESEMBER 2026',
            'scheme_preset': '3_shift_6_2',
            'rotation_pattern': 'P,P,S,S,M,M,L,L',
            'has_shift_quotas_field': '1',
            'quota_P': '2',
            'quota_S': '2',
            'quota_M': '1',
            'avoid_morning_on_weekdays': '1',
            'enforce_attendance': '1',
            'apply_now': '1',
        })
        res_view3 = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        for row in res_view3.context['rows']:
            if row['is_weekend'] or row['is_holiday']:
                self.assertEqual(row['counts']['P'], 2)
            else:
                self.assertEqual(row['counts']['P'], 0)
            self.assertEqual(row['counts']['S'], 2)
            self.assertEqual(row['counts']['M'], 1)

        # 4. Salin ke Januari 2027 -> kuota tetap tersalin & berlaku
        self.client.post(reverse('duty_schedule'), {
            'action': 'copy_prev_month',
            'year': 2027,
            'month': 1,
            'continue_rotation': '1',
        })
        jan_plan = DutySchedulePlan.objects.get(year=2027, month=1)
        self.assertEqual(jan_plan.get_shift_quotas(), {'P': 2, 'S': 2, 'M': 1})

        # 5. Reset Auto (kosongkan semua kuota) -> kembali ke pola rotasi standar (2 P, 2 S, 2 M, 2 L)
        p0.allowed_shifts = ''
        p0.save(update_fields=['allowed_shifts'])
        p1.allowed_shifts = ''
        p1.save(update_fields=['allowed_shifts'])
        self.client.post(reverse('duty_schedule'), {
            'action': 'save_scheme',
            'year': 2026,
            'month': 12,
            'title': 'JADWAL SHIFT AUTO DESEMBER 2026',
            'scheme_preset': '3_shift_6_2',
            'rotation_pattern': 'P,P,S,S,M,M,L,L',
            'has_shift_quotas_field': '1',
            'quota_P': '',
            'quota_S': '',
            'quota_M': '',
            'quota_F1': '',
            'quota_F2': '',
            'enforce_attendance': '1',
            'apply_now': '1',
            'rebalance_offsets': '1',
        })
        plan.refresh_from_db()
        self.assertEqual(plan.get_shift_quotas(), {})
        res_auto = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        for row in res_auto.context['rows']:
            self.assertEqual(row['counts']['P'], 2)
            self.assertEqual(row['counts']['S'], 2)
            self.assertEqual(row['counts']['M'], 2)
            self.assertEqual(row['counts']['L'], 2)

    def test_personnel_modal_stays_open_after_actions(self):
        """
        Memastikan modal Kelola Personel Piket tetap terbuka (open_modal=personnelModal)
        setelah melakukan aksi tambah, simpan, geser urutan, rebalance, maupun hapus.
        """
        from .models import DutySchedulePlan, DutySchedulePersonnel

        self.client.login(username='admin_piket', password='password123')

        # 1. Tambah personel
        res_add = self.client.post(reverse('duty_schedule'), {
            'action': 'add_personnel',
            'year': 2026,
            'month': 12,
            'officer_ids': [str(self.officers[0].id), str(self.officers[1].id)],
            'keep_modal': 'personnelModal',
        })
        self.assertEqual(res_add.status_code, 302)
        self.assertIn('open_modal=personnelModal', res_add.url)

        res_open = self.client.get(res_add.url)
        self.assertEqual(res_open.status_code, 200)
        self.assertEqual(res_open.context['open_modal'], 'personnelModal')
        self.assertContains(res_open, '<div id="personnelModal" class="fixed inset-0 z-50 bg-slate-950/70')

        plan = DutySchedulePlan.objects.get(year=2026, month=12)
        p_first = DutySchedulePersonnel.objects.filter(plan=plan).order_by('order').first()

        # 2. Simpan perubahan personel
        res_save = self.client.post(reverse('duty_schedule'), {
            'action': 'update_personnel',
            'year': 2026,
            'month': 12,
            'personnel_id': p_first.id,
            'officer_id': p_first.officer_id,
            'display_name': 'Ari Pagi',
            'rotation_offset': '0',
            'has_allowed_shifts_field': '1',
            'allowed_shifts': ['P'],
            'keep_modal': 'personnelModal',
        })
        self.assertEqual(res_save.status_code, 302)
        self.assertIn('open_modal=personnelModal', res_save.url)

        # 3. Geser urutan personel
        res_move = self.client.post(reverse('duty_schedule'), {
            'action': 'update_personnel',
            'year': 2026,
            'month': 12,
            'personnel_id': p_first.id,
            'move_dir': 'down',
            'keep_modal': 'personnelModal',
        })
        self.assertEqual(res_move.status_code, 302)
        self.assertIn('open_modal=personnelModal', res_move.url)

        # 4. Seimbangkan offset
        res_rebal = self.client.post(reverse('duty_schedule'), {
            'action': 'auto_generate',
            'year': 2026,
            'month': 12,
            'rebalance_offsets': '1',
            'overwrite_manual': '1',
            'keep_modal': 'personnelModal',
        })
        self.assertEqual(res_rebal.status_code, 302)
        self.assertIn('open_modal=personnelModal', res_rebal.url)

        # 5. Hapus personel
        res_del = self.client.post(reverse('duty_schedule'), {
            'action': 'remove_personnel',
            'year': 2026,
            'month': 12,
            'personnel_id': p_first.id,
            'keep_modal': 'personnelModal',
        })
        self.assertEqual(res_del.status_code, 302)
        self.assertIn('open_modal=personnelModal', res_del.url)

        # 6. Akses normal tanpa open_modal -> modal tertutup (hidden)
        res_normal = self.client.get(reverse('duty_schedule'), {'year': 2026, 'month': 12})
        self.assertEqual(res_normal.context['open_modal'], '')
        self.assertContains(res_normal, '<div id="personnelModal" class="fixed inset-0 z-50 hidden bg-slate-950/70')


class AttendanceGeofenceTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_geo',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin Geofence'
        )
        self.officer = User.objects.create_user(
            username='petugas_geo',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas Geofence'
        )
        self.client = Client()

    def test_only_admin_sees_and_can_update_geofence_setting(self):
        from .models import AttendanceGeofenceSetting

        # 1. Petugas biasa tidak melihat kontrol pengaturan lokasi & radius
        self.client.login(username='petugas_geo', password='password123')
        res_officer = self.client.get(reverse('attendance'))
        self.assertEqual(res_officer.status_code, 200)
        self.assertNotContains(res_officer, 'id="geofenceModal"')

        # Petugas mencoba POST update_geofence -> ditolak
        self.client.post(reverse('attendance'), {
            'action_type': 'update_geofence',
            'is_active': '1',
            'location_name': 'Lokasi Ilegal',
            'latitude': '-6.265400',
            'longitude': '106.567800',
            'radius_meters': '150',
        })
        setting = AttendanceGeofenceSetting.get_solo()
        self.assertFalse(setting.is_active)
        self.assertNotEqual(setting.location_name, 'Lokasi Ilegal')

        # 2. Admin melihat modal & berhasil mengatur titik lokasi + radius
        self.client.login(username='admin_geo', password='password123')
        res_admin = self.client.get(reverse('attendance'))
        self.assertEqual(res_admin.status_code, 200)
        self.assertContains(res_admin, 'id="geofenceModal"')
        self.assertContains(res_admin, 'Atur Lokasi &amp; Radius')

        res_save = self.client.post(reverse('attendance'), {
            'action_type': 'update_geofence',
            'is_active': '1',
            'location_name': 'Asrama BP3 Curug',
            'latitude': '-6.265400',
            'longitude': '106.567800',
            'radius_meters': '100',
        })
        self.assertEqual(res_save.status_code, 302)

        setting.refresh_from_db()
        self.assertTrue(setting.is_active)
        self.assertTrue(setting.is_enforced())
        self.assertEqual(setting.location_name, 'Asrama BP3 Curug')
        self.assertAlmostEqual(setting.latitude, -6.265400, places=5)
        self.assertAlmostEqual(setting.longitude, 106.567800, places=5)
        self.assertEqual(setting.radius_meters, 100)

        # 3. Admin dapat mengisi koordinat lewat paste link Google Maps
        self.client.post(reverse('attendance'), {
            'action_type': 'update_geofence',
            'is_active': '1',
            'location_name': 'Pos Jaga Utama',
            'coords_paste': 'https://www.google.com/maps/@-6.266000,106.568500,18z',
            'radius_meters': '75',
        })
        setting.refresh_from_db()
        self.assertEqual(setting.location_name, 'Pos Jaga Utama')
        self.assertAlmostEqual(setting.latitude, -6.266000, places=5)
        self.assertAlmostEqual(setting.longitude, 106.568500, places=5)
        self.assertEqual(setting.radius_meters, 75)

    def test_geofence_enforces_radius_on_check_in_and_check_out(self):
        from .models import AttendanceGeofenceSetting

        setting = AttendanceGeofenceSetting.get_solo()
        setting.is_active = True
        setting.location_name = 'Asrama BP3 Curug'
        setting.latitude = -6.265400
        setting.longitude = 106.567800
        setting.radius_meters = 100
        setting.save()

        self.client.login(username='petugas_geo', password='password123')
        today = timezone.localdate()

        # 1. Check-in tanpa GPS -> ditolak
        self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',
            'gps': '',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        self.assertFalse(AttendanceSession.objects.filter(officer=self.officer, work_date=today).exists())

        # 2. Check-in di luar radius (~550 meter dari pusat) -> ditolak
        self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',
            'gps': '-6.270400,106.567800',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        self.assertFalse(AttendanceSession.objects.filter(officer=self.officer, work_date=today).exists())

        # 3. Check-in di dalam radius (~22 meter dari pusat) -> diterima
        self.client.post(reverse('attendance'), {
            'action_type': 'check_in',
            'shift': 'Pagi',
            'gps': '-6.265600,106.567800',
            'location_area': 'Asrama BP3 Curug',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        session = AttendanceSession.objects.filter(officer=self.officer, work_date=today).first()
        self.assertIsNotNone(session)
        self.assertIsNotNone(session.departure_at)

        # 4. Check-out di luar radius (~550 meter) -> ditolak
        self.client.post(reverse('attendance'), {
            'action_type': 'check_out',
            'gps': '-6.270400,106.567800',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        session.refresh_from_db()
        self.assertIsNone(session.return_at)

        # 5. Check-out di dalam radius (~15 meter) -> diterima
        self.client.post(reverse('attendance'), {
            'action_type': 'check_out',
            'gps': '-6.265500,106.567850',
            'location_area': 'Asrama BP3 Curug',
            'photo_data': DUMMY_BASE64_IMAGE,
        })
        session.refresh_from_db()
        self.assertIsNotNone(session.return_at)
        if session.departure_photo:
            session.departure_photo.delete(save=False)
        if session.return_photo:
            session.return_photo.delete(save=False)


class AttendanceRecapToleranceAndAbsenceTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_tol',
            password='password123',
            role='Admin',
            status='active',
            full_name='Admin Toleransi'
        )
        self.officer = User.objects.create_user(
            username='petugas_tol',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas Toleransi'
        )
        self.officer_absent = User.objects.create_user(
            username='petugas_alpha',
            password='password123',
            role='Petugas',
            status='active',
            full_name='Petugas Tidak Hadir'
        )
        self.client = Client()

    def test_admin_can_configure_tolerance_and_non_admin_blocked(self):
        from .models import AttendanceRecapSetting
        from access.models import MenuPermission

        MenuPermission.objects.update_or_create(
            role='Petugas', menu_key='attendance_recap', defaults={'custom_allowed': True, 'level': 0}
        )

        # Petugas biasa tidak melihat tombol pengaturan toleransi & ditolak saat POST
        self.client.login(username='petugas_tol', password='password123')
        res_officer = self.client.get(reverse('attendance_recap'))
        self.assertEqual(res_officer.status_code, 200)
        self.assertNotContains(res_officer, 'id="toleranceSettingModal"')

        self.client.post(reverse('attendance_recap'), {
            'action': 'update_tolerance',
            'late_tolerance_minutes': '45',
        })
        self.assertEqual(AttendanceRecapSetting.get_solo().late_tolerance_minutes, 15)

        # Admin dapat melihat modal & memperbarui toleransi
        self.client.login(username='admin_tol', password='password123')
        res_admin = self.client.get(reverse('attendance_recap'))
        self.assertEqual(res_admin.status_code, 200)
        self.assertContains(res_admin, 'id="toleranceSettingModal"')
        self.assertContains(res_admin, 'Atur Toleransi')

        res_save = self.client.post(reverse('attendance_recap'), {
            'action': 'update_tolerance',
            'late_tolerance_minutes': '20',
        })
        self.assertEqual(res_save.status_code, 302)
        self.assertEqual(AttendanceRecapSetting.get_solo().late_tolerance_minutes, 20)

    def test_late_duration_and_missing_attendance_evaluation_in_recap_and_export(self):
        import datetime
        import io
        import openpyxl
        from .models import (
            AttendanceRecapSetting,
            DutySchedulePlan,
            DutySchedulePersonnel,
            DutyScheduleEntry,
            evaluate_attendance_status,
        )

        setting = AttendanceRecapSetting.get_solo()
        setting.late_tolerance_minutes = 15
        setting.save()

        tz = timezone.get_current_timezone()
        past_date = timezone.localdate() - datetime.timedelta(days=3)

        # 1. Uji helper evaluate_attendance_status langsung
        # Tepat waktu (masuk 07:12 dengan toleransi 15 menit)
        st_ontime = evaluate_attendance_status(
            past_date,
            AttendanceSession.SHIFT_PAGI,
            timezone.make_aware(datetime.datetime.combine(past_date, datetime.time(7, 12)), tz),
            timezone.make_aware(datetime.datetime.combine(past_date, datetime.time(15, 2)), tz),
            tolerance_minutes=15,
        )
        self.assertFalse(st_ontime['is_late'])
        self.assertEqual(st_ontime['departure_status'], 'Tepat Waktu')
        self.assertEqual(st_ontime['return_status'], 'Selesai')

        # Terlambat 1 Jam 35 Menit (masuk 08:35 untuk shift Pagi 07:00) & tidak presensi pulang
        dep_late = timezone.make_aware(datetime.datetime.combine(past_date, datetime.time(8, 35)), tz)
        st_late_no_out = evaluate_attendance_status(
            past_date,
            AttendanceSession.SHIFT_PAGI,
            dep_late,
            None,
            tolerance_minutes=15,
        )
        self.assertTrue(st_late_no_out['is_late'])
        self.assertEqual(st_late_no_out['departure_status'], 'Terlambat 1 Jam 35 Menit')
        self.assertTrue(st_late_no_out['return_missing'])
        self.assertEqual(st_late_no_out['return_status'], 'Tidak Melakukan Presensi')

        # Shift Malam melewati tengah malam (23:00 -> check-in 00:20 keesokan hari = Terlambat 1 Jam 20 Menit)
        dep_night_late = timezone.make_aware(
            datetime.datetime.combine(past_date + datetime.timedelta(days=1), datetime.time(0, 20)),
            tz,
        )
        st_night = evaluate_attendance_status(
            past_date,
            AttendanceSession.SHIFT_MALAM,
            dep_night_late,
            None,
            tolerance_minutes=15,
        )
        self.assertTrue(st_night['is_late'])
        self.assertEqual(st_night['departure_status'], 'Terlambat 1 Jam 20 Menit')
        self.assertEqual(st_night['return_status'], 'Tidak Melakukan Presensi')

        # 2. Simpan sesi terlambat tanpa presensi pulang di DB + jadwal piket petugas yang tidak presensi sama sekali
        AttendanceSession.objects.create(
            officer=self.officer,
            shift=AttendanceSession.SHIFT_PAGI,
            work_date=past_date,
            departure_at=dep_late,
            return_at=None,
            departure_location='Pos Utama',
        )

        plan = DutySchedulePlan.objects.create(year=past_date.year, month=past_date.month)
        pers = DutySchedulePersonnel.objects.create(
            plan=plan,
            officer=self.officer_absent,
            display_name=self.officer_absent.full_name,
            order=1,
        )
        DutyScheduleEntry.objects.create(
            plan=plan,
            personnel=pers,
            officer=self.officer_absent,
            work_date=past_date,
            shift_code='S',
        )

        self.client.login(username='admin_tol', password='password123')
        res = self.client.get(reverse('attendance_recap'), {
            'start_date': past_date.isoformat(),
            'end_date': past_date.isoformat(),
        })
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Terlambat 1 Jam 35 Menit')
        self.assertContains(res, 'Tidak Melakukan Presensi')
        self.assertContains(res, 'Petugas Tidak Hadir')

        # 3. Verifikasi Export Excel menyertakan keterangan Terlambat & Tidak Melakukan Presensi
        res_xlsx = self.client.get(reverse('attendance_recap_export'), {
            'format': 'excel',
            'start_date': past_date.isoformat(),
            'end_date': past_date.isoformat(),
        })
        self.assertEqual(res_xlsx.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(res_xlsx.content))
        ws = wb.active
        all_text = " ".join(
            str(cell.value) for row in ws.iter_rows() for cell in row if cell.value is not None
        )
        self.assertIn('Terlambat 1 Jam 35 Menit', all_text)
        self.assertIn('Tidak Melakukan Presensi', all_text)
        self.assertIn('Petugas Tidak Hadir', all_text)




