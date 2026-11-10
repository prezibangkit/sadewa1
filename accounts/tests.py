from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
import datetime

from .models import User
from bookings.models import Reservation, BookingRequest
from rooms.models import Building, Room, Bed


class RegistrationAndRoleAssignmentTest(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_superuser(
            username='superadmin',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )

        self.building = Building.objects.create(name='Bisma', room_type='Standard', visible=True)
        self.room = Room.objects.create(building=self.building, number='201')
        self.bed = Bed.objects.create(room=self.room, code='A')

    def test_new_user_registration_default_viewer(self):
        """
        Pendaftaran akun baru otomatis menetapkan default role sebagai 'Viewer' dan status 'pending'.
        """
        response = self.client.post(reverse('register'), {
            'username': 'newuser1',
            'full_name': 'New User One',
            'nik': '1234567890123456',
            'phone_wa': '08123456789',
            'password': 'secretpassword',
        })
        self.assertEqual(response.status_code, 302)  # Redirect to login

        user = User.objects.get(username='newuser1')
        self.assertEqual(user.role, User.VIEWER)
        self.assertEqual(user.status, User.STATUS_PENDING)
        self.assertFalse(user.is_approved)

    def test_superadmin_approves_and_assigns_role(self):
        """
        Super Admin menyetujui akun baru dan menetapkan role pilihan (misal: 'Petugas').
        """
        user = User.objects.create_user(
            username='calon_petugas',
            password='password',
            role=User.VIEWER,
            status=User.STATUS_PENDING
        )

        self.client.login(username='superadmin', password='password123')
        response = self.client.post(reverse('account_management'), {
            'user_id': user.id,
            'action': 'approve',
            'role': User.PETUGAS,
        })
        self.assertEqual(response.status_code, 302)

        user.refresh_from_db()
        self.assertEqual(user.role, User.PETUGAS)
        self.assertEqual(user.status, User.STATUS_ACTIVE)
        self.assertTrue(user.is_approved)
        self.assertEqual(user.approved_by, self.superadmin)

    def test_login_page_has_resident_login_link(self):
        """
        Halaman login menampilkan tautan 'Login Penghuni Asrama'.
        """
        res = self.client.get(reverse('login'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Login Penghuni Asrama')
        self.assertContains(res, reverse('login_resident'))

    def test_resident_login_success_active_reservation(self):
        """
        Penghuni asrama dengan kode reservasi aktif dapat login dan otomatis memiliki role 'User'.
        """
        today = timezone.localdate()
        res_obj = Reservation.objects.create(
            code='RSV-AKTIF123',
            guest_name='Budi Penghuni',
            guest_wa='081233334444',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=today + datetime.timedelta(days=3),
            status=BookingRequest.STATUS_KONFIRMASI
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-AKTIF123'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['user'].is_authenticated)
        self.assertEqual(response.context['user'].role, User.USER)
        self.assertEqual(response.context['user'].full_name, 'Budi Penghuni')
        self.assertEqual(self.client.session.get('resident_code'), 'RSV-AKTIF123')
        self.assertTrue(self.client.session.get('is_resident'))

    def test_resident_login_expired_fails(self):
        """
        Kode reservasi yang masa sewanya sudah lewat (expired: check_out < today)
        tidak diizinkan login dan sistem menampilkan pesan galat.
        """
        today = timezone.localdate()
        res_expired = Reservation.objects.create(
            code='RSV-EXPIRED99',
            guest_name='Tamu Lama',
            guest_wa='081299998888',
            room=self.room,
            bed=self.bed,
            check_in=today - datetime.timedelta(days=5),
            check_out=today - datetime.timedelta(days=1),
            status=BookingRequest.STATUS_KONFIRMASI
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-EXPIRED99'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)
        self.assertContains(response, 'telah berakhir')
        self.assertContains(response, 'tidak aktif')

    def test_resident_login_unconfirmed_status_menunggu_fails(self):
        """
        Pemesanan yang belum dikonfirmasi (status 'Menunggu') tidak diizinkan login.
        """
        today = timezone.localdate()
        bk_menunggu = BookingRequest.objects.create(
            code='BK-MENUNGGU1',
            requester_name='Tamu Menunggu',
            requester_wa='081211112222',
            check_in=today,
            check_out=today + datetime.timedelta(days=2),
            rooms_requested=1,
            status=BookingRequest.STATUS_MENUNGGU
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'BK-MENUNGGU1'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)
        self.assertContains(response, 'Menunggu Konfirmasi')

    def test_resident_login_future_period_not_active_fails(self):
        """
        Pemesanan yang sudah dikonfirmasi tetapi periode menginapnya belum dimulai
        (today < check_in) tidak diizinkan login karena periode sewa belum aktif.
        """
        today = timezone.localdate()
        res_future = Reservation.objects.create(
            code='RSV-FUTURE88',
            guest_name='Tamu Masa Depan',
            guest_wa='081288889999',
            room=self.room,
            bed=self.bed,
            check_in=today + datetime.timedelta(days=3),
            check_out=today + datetime.timedelta(days=6),
            status=BookingRequest.STATUS_KONFIRMASI
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-FUTURE88'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)
        self.assertContains(response, 'belum aktif')

    def test_resident_login_cancelled_fails(self):
        """
        Kode reservasi yang dibatalkan tidak diizinkan login.
        """
        today = timezone.localdate()
        res_batal = Reservation.objects.create(
            code='RSV-BATAL77',
            guest_name='Tamu Batal',
            guest_wa='081277778888',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=today + datetime.timedelta(days=2),
            status=BookingRequest.STATUS_BATAL
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-BATAL77'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)
        self.assertContains(response, 'berstatus Batal')

    def test_resident_login_with_booking_request_code(self):
        """
        Penghuni juga dapat masuk menggunakan kode pemesanan kamar (BK-...).
        """
        today = timezone.localdate()
        bk = BookingRequest.objects.create(
            code='BK-BOOKING11',
            requester_name='Siti Rahma',
            requester_wa='081255556666',
            check_in=today,
            check_out=today + datetime.timedelta(days=4),
            rooms_requested=1,
            status=BookingRequest.STATUS_KONFIRMASI
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'BK-BOOKING11'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['user'].is_authenticated)
        self.assertEqual(response.context['user'].role, User.USER)
        self.assertEqual(response.context['user'].full_name, 'Siti Rahma')

    def test_login_nik_alias_compatibility(self):
        """
        Endpoint URL lama /login/nik/ tetap berfungsi mengarahkan ke login penghuni asrama.
        """
        res = self.client.get(reverse('login_nik'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Login Penghuni Asrama')

    def test_resident_login_booking_with_mixed_active_and_completed_reservations(self):
        """
        BookingRequest yang memiliki beberapa kamar/bed di mana salah satunya sudah 'Selesai'
        namun bed lainnya masih aktif 'Sudah Dikonfirmasi' tetap dapat login dengan sukses.
        """
        today = timezone.localdate()
        bk = BookingRequest.objects.create(
            code='BK-CAMPUR10',
            requester_name='Rombongan Aktif',
            requester_wa='081299990000',
            check_in=today,
            check_out=today + datetime.timedelta(days=3),
            rooms_requested=2,
            status=BookingRequest.STATUS_KONFIRMASI
        )
        bed2 = Bed.objects.create(room=self.room, code='B')
        # Reservasi 1: Sudah selesai check-out
        Reservation.objects.create(
            code='RSV-SELESAI01',
            booking_request=bk,
            guest_name='Tamu 1 (Selesai)',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=today + datetime.timedelta(days=3),
            status='Selesai'
        )
        # Reservasi 2: Masih aktif menginap
        Reservation.objects.create(
            code='RSV-MASIHAKTIF02',
            booking_request=bk,
            guest_name='Tamu 2 (Aktif)',
            room=self.room,
            bed=bed2,
            check_in=today,
            check_out=today + datetime.timedelta(days=3),
            status=BookingRequest.STATUS_KONFIRMASI
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'BK-CAMPUR10'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['user'].is_authenticated)
        self.assertEqual(response.context['user'].role, User.USER)
        self.assertEqual(response.context['user'].full_name, 'Rombongan Aktif')

    def test_resident_login_flexible_formatting_and_raw_code(self):
        """
        Penghuni dapat login dengan variasi format (huruf kecil, spasi, atau kode hex tanpa prefiks).
        """
        today = timezone.localdate()
        Reservation.objects.create(
            code='RSV-FORMAT12',
            guest_name='Tamu Format',
            guest_wa='081233332222',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=today + datetime.timedelta(days=2),
            status=BookingRequest.STATUS_KONFIRMASI
        )

        # Uji tanpa prefiks dan huruf kecil: 'format12'
        response1 = self.client.post(reverse('login_resident'), {
            'reservation_code': 'format12'
        }, follow=True)
        self.assertEqual(response1.status_code, 200)
        self.assertTrue(response1.context['user'].is_authenticated)

        self.client.logout()

        # Uji dengan spasi dan strip: ' rsv - format12 '
        response2 = self.client.post(reverse('login_resident'), {
            'reservation_code': ' rsv - format12 '
        }, follow=True)
        self.assertEqual(response2.status_code, 200)
        self.assertTrue(response2.context['user'].is_authenticated)

    def test_resident_login_completed_reservation_fails_with_checkout_message(self):
        """
        Reservasi yang seluruhnya berstatus 'Selesai' ditolak dengan pesan sesi telah selesai/check-out.
        """
        today = timezone.localdate()
        Reservation.objects.create(
            code='RSV-SUDAHCHECKOUT',
            guest_name='Tamu Checkout',
            guest_wa='081233331111',
            room=self.room,
            bed=self.bed,
            check_in=today,
            check_out=today + datetime.timedelta(days=2),
            status='Selesai'
        )

        response = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-SUDAHCHECKOUT'
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['user'].is_authenticated)
        self.assertContains(response, 'telah selesai / check-out')

    def test_expired_resident_account_automatically_deleted_from_account_table(self):
        """
        Pengujian otomatisasi penghapusan akun penghuni saat masa sewa habis:
        1. Penghuni login menggunakan kode reservasi aktif -> akun dibuat dengan username 'penghuni_<slug>'.
        2. Akun penghuni aktif tampil di tabel manajemen/pengaturan akun (/administrasi/akun/).
        3. Ketika periode sewa habis (check_out < today atau status Selesai),
           akun penghuni tersebut otomatis terhapus dari tabel pengaturan akun.
        4. Akun staf/admin/viewer tetap aman dan tidak terhapus.
        """
        today = timezone.localdate()
        res_obj = Reservation.objects.create(
            code='RSV-AUTOEXP01',
            guest_name='Tamu Sementara',
            guest_wa='081255556666',
            room=self.room,
            bed=self.bed,
            check_in=today - datetime.timedelta(days=1),
            check_out=today + datetime.timedelta(days=2),
            status=BookingRequest.STATUS_KONFIRMASI
        )

        # 1. Penghuni login dengan kode reservasi
        res_login = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-AUTOEXP01'
        }, follow=True)
        self.assertEqual(res_login.status_code, 200)

        # Verifikasi akun dibuat di tabel User
        resident_user = User.objects.filter(username='penghuni_rsv_autoexp01').first()
        self.assertIsNotNone(resident_user)
        self.assertEqual(resident_user.role, User.USER)
        self.assertEqual(resident_user.reservation_code, 'RSV-AUTOEXP01')
        self.assertEqual(resident_user.check_out_date, res_obj.check_out)

        # 2. Admin membuka tabel pengaturan akun saat masa sewa masih aktif
        self.client.login(username='superadmin', password='password123')
        res_manage = self.client.get(reverse('account_management'))
        self.assertEqual(res_manage.status_code, 200)
        self.assertContains(res_manage, 'penghuni_rsv_autoexp01')
        self.assertContains(res_manage, 'RSV-AUTOEXP01')

        # 3. Simulasikan masa sewa habis (check_out berubah ke kemarin)
        res_obj.check_out = today - datetime.timedelta(days=1)
        res_obj.status = 'Selesai'
        res_obj.save()

        # 4. Admin membuka kembali tabel pengaturan akun (/administrasi/akun/)
        res_manage_after = self.client.get(reverse('account_management'))
        self.assertEqual(res_manage_after.status_code, 200)

        # Akun penghuni otomatis terhapus dari database dan tidak lagi ada di tabel
        self.assertFalse(User.objects.filter(username='penghuni_rsv_autoexp01').exists())
        self.assertNotContains(res_manage_after, 'penghuni_rsv_autoexp01')

        # Akun admin tetap ada dan aman
        self.assertTrue(User.objects.filter(username='superadmin').exists())

    def test_registration_with_profile_photo(self):
        """
        Pendaftaran akun baru dapat menyertakan Foto Profil.
        """
        from django.core.files.uploadedfile import SimpleUploadedFile
        tiny_gif = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        avatar_file = SimpleUploadedFile("avatar.gif", tiny_gif, content_type="image/gif")

        response = self.client.post(reverse('register'), {
            'username': 'user_photo1',
            'full_name': 'User With Photo',
            'nik': '3201019988776655',
            'phone_wa': '081299887711',
            'password': 'password123',
            'profile_photo': avatar_file,
        })
        self.assertEqual(response.status_code, 302)

        u = User.objects.get(username='user_photo1')
        self.assertTrue(bool(u.profile_photo))
        self.assertTrue(bool(u.profile_photo_url))

    def test_admin_create_user_and_update_photo(self):
        """
        Superadmin dapat membuat akun baru dengan foto profil dan memperbarui foto profil.
        """
        from django.core.files.uploadedfile import SimpleUploadedFile
        tiny_gif = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        avatar_file = SimpleUploadedFile("avatar_admin.gif", tiny_gif, content_type="image/gif")

        self.client.login(username='superadmin', password='password123')
        res = self.client.post(reverse('account_management'), {
            'action': 'create_user',
            'username': 'petugas_baru_id',
            'full_name': 'Petugas Baru ID',
            'nik': '3201099881122334',
            'phone_wa': '081288990011',
            'role': User.PETUGAS,
            'password': 'password123',
            'profile_photo': avatar_file,
        })
        self.assertEqual(res.status_code, 302)

        u = User.objects.get(username='petugas_baru_id')
        self.assertEqual(u.role, User.PETUGAS)
        self.assertEqual(u.status, User.STATUS_ACTIVE)
        self.assertTrue(bool(u.profile_photo))

        # Update photo
        new_avatar = SimpleUploadedFile("avatar_update.gif", tiny_gif, content_type="image/gif")
        res_update = self.client.post(reverse('account_management'), {
            'action': 'update_photo',
            'user_id': u.id,
            'profile_photo': new_avatar,
        })
        self.assertEqual(res_update.status_code, 302)
        u.refresh_from_db()
        self.assertTrue(bool(u.profile_photo))

    def test_user_can_view_and_update_own_profile_photo(self):
        """
        Setiap pemilik akun dapat melihat halaman profilnya dan mengganti foto profil mandiri.
        """
        from django.core.files.uploadedfile import SimpleUploadedFile
        tiny_gif = b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;'
        
        user = User.objects.create_user(
            username='user_mandiri',
            password='password123',
            full_name='User Mandiri',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE
        )
        self.client.login(username='user_mandiri', password='password123')

        # 1. Buka halaman profil
        res = self.client.get(reverse('user_profile'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Profil Saya')
        self.assertContains(res, 'User Mandiri')

        # 2. Upload foto profil mandiri
        my_photo = SimpleUploadedFile("my_self_photo.gif", tiny_gif, content_type="image/gif")
        res_photo = self.client.post(reverse('user_profile'), {
            'action': 'update_photo',
            'profile_photo': my_photo,
        })
        self.assertEqual(res_photo.status_code, 302)
        user.refresh_from_db()
        self.assertTrue(bool(user.profile_photo))
        self.assertTrue('my_self_photo' in user.profile_photo.name)

        # 3. Update info WhatsApp mandiri
        res_info = self.client.post(reverse('user_profile'), {
            'action': 'update_info',
            'phone_wa': '081234567899',
            'full_name': 'User Mandiri Updated',
        })
        self.assertEqual(res_info.status_code, 302)
        user.refresh_from_db()
        self.assertEqual(user.phone_wa, '081234567899')
        self.assertEqual(user.full_name, 'User Mandiri Updated')

        # 4. Update via update_my_photo (quick modal)
        quick_photo = SimpleUploadedFile("quick_photo.gif", tiny_gif, content_type="image/gif")
        res_quick = self.client.post(reverse('update_my_photo'), {
            'action': 'update_photo',
            'profile_photo': quick_photo,
            'next': '/kehadiran/petugas-hari-ini/',
        })
        self.assertEqual(res_quick.status_code, 302)
        self.assertEqual(res_quick['Location'], '/kehadiran/petugas-hari-ini/')
        user.refresh_from_db()
        self.assertTrue('quick_photo' in user.profile_photo.name)

        # 5. Hapus foto profil mandiri
        res_del = self.client.post(reverse('user_profile'), {
            'action': 'remove_photo',
        })
        self.assertEqual(res_del.status_code, 302)
        user.refresh_from_db()
        self.assertFalse(bool(user.profile_photo))

    def test_admin_can_reset_and_change_password_and_username_all_accounts(self):
        """
        Admin dapat mereset dan mengganti password serta username untuk semua akun
        (staf, penghuni, maupun admin/superuser lainnya).
        """
        petugas = User.objects.create_user(
            username='petugas_lama',
            password='oldpassword',
            full_name='Petugas Lama',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )
        other_admin = User.objects.create_superuser(
            username='admin_kedua',
            password='adminpassword',
            full_name='Admin Kedua',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
        )

        self.client.login(username='superadmin', password='password123')

        # 1. Ganti username & password akun petugas via edit_credentials
        res_edit = self.client.post(reverse('account_management'), {
            'action': 'edit_credentials',
            'user_id': petugas.id,
            'username': 'petugas_baru',
            'full_name': 'Petugas Baru Nama',
            'new_password': 'newpassword99',
            'confirm_password': 'newpassword99',
            'role': User.CS,
        })
        self.assertEqual(res_edit.status_code, 302)
        petugas.refresh_from_db()
        self.assertEqual(petugas.username, 'petugas_baru')
        self.assertEqual(petugas.full_name, 'Petugas Baru Nama')
        self.assertEqual(petugas.role, User.CS)
        self.assertTrue(petugas.check_password('newpassword99'))

        # 2. Reset password akun superuser/admin lain via reset_password
        res_reset = self.client.post(reverse('account_management'), {
            'action': 'reset_password',
            'user_id': other_admin.id,
            'new_password': 'reset123456',
        })
        self.assertEqual(res_reset.status_code, 302)
        other_admin.refresh_from_db()
        self.assertTrue(other_admin.check_password('reset123456'))

        # 3. Ganti username khusus via change_username pada akun superuser lain
        res_uname = self.client.post(reverse('account_management'), {
            'action': 'change_username',
            'user_id': other_admin.id,
            'new_username': 'admin_kedua_updated',
        })
        self.assertEqual(res_uname.status_code, 302)
        other_admin.refresh_from_db()
        self.assertEqual(other_admin.username, 'admin_kedua_updated')

        # 4. Reset password massal (non_admin)
        res_mass = self.client.post(reverse('account_management'), {
            'action': 'reset_all_passwords',
            'scope': 'non_admin',
            'default_password': 'massal777',
        })
        self.assertEqual(res_mass.status_code, 302)
        petugas.refresh_from_db()
        self.assertTrue(petugas.check_password('massal777'))

    def test_admin_can_impersonate_all_accounts_and_return_to_admin(self):
        """
        Admin dapat menerobos masuk (impersonate) ke semua akun tanpa password pengguna
        (baik dari Manajemen Akun maupun dengan master password di halaman login),
        serta kembali ke akun Admin kapan saja.
        """
        target_petugas = User.objects.create_user(
            username='target_petugas',
            password='rahasia_user',
            full_name='Target Petugas',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )
        target_pending = User.objects.create_user(
            username='target_pending',
            password='rahasia_pending',
            full_name='Target Pending',
            role=User.VIEWER,
            status=User.STATUS_PENDING,
        )

        # 1. Login sebagai Admin lalu terobos masuk ke akun target_petugas dari Manajemen Akun
        self.client.login(username='superadmin', password='password123')
        res_imp = self.client.post(reverse('account_management'), {
            'action': 'impersonate',
            'user_id': target_petugas.id,
        }, follow=True)
        self.assertEqual(res_imp.status_code, 200)
        self.assertEqual(res_imp.context['user'].username, 'target_petugas')
        self.assertTrue(self.client.session.get('is_impersonating'))
        self.assertEqual(self.client.session.get('impersonator_id'), self.superadmin.id)
        self.assertContains(res_imp, 'Mode Terobos Admin')

        # 2. Dari sesi terobos, langsung pindah terobos ke akun berstatus pending
        res_imp_pending = self.client.get(reverse('impersonate_user', args=[target_pending.id]), follow=True)
        self.assertEqual(res_imp_pending.status_code, 200)
        self.assertEqual(res_imp_pending.context['user'].username, 'target_pending')
        self.assertTrue(self.client.session.get('is_impersonating'))

        # 3. Kembali ke akun Admin asli
        res_stop = self.client.post(reverse('stop_impersonation'), follow=True)
        self.assertEqual(res_stop.status_code, 200)
        self.assertEqual(res_stop.context['user'].username, 'superadmin')
        self.assertFalse(bool(self.client.session.get('is_impersonating')))

        # 4. Logout lalu uji menerobos masuk dari halaman /login/ menggunakan username target + password Admin
        self.client.logout()
        res_master = self.client.post(reverse('login'), {
            'username': 'target_petugas',
            'password': 'password123',  # password milik superadmin
        }, follow=True)
        self.assertEqual(res_master.status_code, 200)
        self.assertEqual(res_master.context['user'].username, 'target_petugas')
        self.assertTrue(self.client.session.get('is_impersonating'))
        self.assertEqual(self.client.session.get('impersonator_id'), self.superadmin.id)
