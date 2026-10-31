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
            full_name='Budi Santoso'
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

