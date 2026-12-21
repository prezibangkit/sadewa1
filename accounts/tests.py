from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
import datetime

from .models import User, RoleDefinition, UserLiveSession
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


class UserLiveSessionTests(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_superuser(
            username='admin_live_test',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )
        self.regular_user = User.objects.create_user(
            username='petugas_live_test',
            password='password123',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE
        )

    def test_user_activity_creates_live_session(self):
        """
        Pengguna yang terautentikasi otomatis dicatat sesi live-nya oleh middleware pelacak.
        """
        from accounts.models import UserLiveSession
        self.client.login(username='petugas_live_test', password='password123')
        res = self.client.get('/', HTTP_USER_AGENT='Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/120.0.0.0')
        self.assertEqual(res.status_code, 200)

        session_obj = UserLiveSession.objects.filter(user=self.regular_user).first()
        self.assertIsNotNone(session_obj)
        self.assertTrue(session_obj.is_active)
        self.assertEqual(session_obj.device_type, 'Desktop')
        self.assertEqual(session_obj.os_name, 'Windows 10/11')
        self.assertEqual(session_obj.browser, 'Google Chrome')
        self.assertEqual(session_obj.last_path, '/')

    def test_ping_api_updates_live_status(self):
        """
        Endpoint heartbeat /api/live-status/ping/ memperbarui posisi halaman dan status aktif pengguna.
        """
        from accounts.models import UserLiveSession
        self.client.login(username='petugas_live_test', password='password123')
        
        # Kirim detak ping
        res = self.client.post(reverse('api_live_user_ping'), {
            'path': '/pemesanan/daftar/',
            'title': 'Daftar Reservasi & Tamu - SADEWA'
        })
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertTrue(data.get('is_live'))

        session_obj = UserLiveSession.objects.filter(user=self.regular_user).first()
        self.assertIsNotNone(session_obj)
        self.assertEqual(session_obj.last_path, '/pemesanan/daftar/')
        self.assertEqual(session_obj.last_page_name, 'Daftar Reservasi & Tamu')

    def test_admin_can_view_live_users_page_and_api(self):
        """
        Super Admin dapat membuka halaman pemantau live dan API JSON-nya.
        """
        from accounts.models import UserLiveSession
        self.client.login(username='admin_live_test', password='password123')

        # 1. Halaman web pemantau live
        res_page = self.client.get(reverse('live_users'))
        self.assertEqual(res_page.status_code, 200)
        self.assertContains(res_page, 'Pemantau Akun Sedang Live')

        # 2. Endpoint API JSON live
        res_api = self.client.get(reverse('api_live_users'))
        self.assertEqual(res_api.status_code, 200)
        data = res_api.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertIn('stats', data)
        self.assertIn('sessions', data)

    def test_non_admin_forbidden_from_live_monitor(self):
        """
        Pengguna non-admin ditolak saat mencoba mengakses pemantau akun live.
        """
        viewer = User.objects.create_user(
            username='viewer_live_test',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_ACTIVE
        )
        self.client.login(username='viewer_live_test', password='password123')

        # Halaman ditolak (redirect ke dashboard dengan notifikasi pesan)
        res_page = self.client.get(reverse('live_users'))
        self.assertEqual(res_page.status_code, 302)

        # API ditolak dengan status 403 Forbidden
        res_api = self.client.get(reverse('api_live_users'))
        self.assertEqual(res_api.status_code, 403)

    def test_admin_terminate_session_force_logout(self):
        """
        Admin dapat memutuskan sesi pengguna aktif (Force Logout).
        """
        from accounts.models import UserLiveSession
        from django.contrib.sessions.models import Session

        # Buat sesi untuk regular user
        self.client.login(username='petugas_live_test', password='password123')
        self.client.get('/')
        petugas_session_key = self.client.session.session_key
        live_session = UserLiveSession.objects.filter(user=self.regular_user).first()
        self.assertIsNotNone(live_session)
        self.assertTrue(live_session.is_active)

        # Login sebagai Admin untuk memutuskan sesi
        self.client.login(username='admin_live_test', password='password123')
        res_term = self.client.post(reverse('terminate_live_session', args=[live_session.id]), follow=True)
        self.assertEqual(res_term.status_code, 200)

        live_session.refresh_from_db()
        self.assertFalse(live_session.is_active)
        self.assertFalse(Session.objects.filter(session_key=petugas_session_key).exists())

    def test_user_logout_deactivates_live_session(self):
        """
        Saat pengguna logout secara normal, sesi live otomatis ditandai tidak aktif.
        """
        from accounts.models import UserLiveSession
        self.client.login(username='petugas_live_test', password='password123')
        self.client.get('/')
        live_session = UserLiveSession.objects.filter(user=self.regular_user).first()
        self.assertIsNotNone(live_session)
        self.assertTrue(live_session.is_active)

        # Lakukan logout melalui endpoint logout
        self.client.get(reverse('logout'))
        live_session.refresh_from_db()
        self.assertFalse(live_session.is_active)


class RoleKeuanganTests(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_superuser(
            username='admin_keuangan_test',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )

    def test_keuangan_role_choice_exists(self):
        """
        Memastikan konstanta role KEUANGAN dan pilihannya terdaftar di User.ROLE_CHOICES.
        """
        self.assertEqual(User.KEUANGAN, 'Keuangan')
        role_codes = [c[0] for c in User.ROLE_CHOICES]
        self.assertIn(User.KEUANGAN, role_codes)

    def test_admin_assigns_keuangan_role(self):
        """
        Admin dapat menetapkan role Keuangan pada akun pengguna dari manajemen akun.
        """
        user = User.objects.create_user(
            username='staf_keuangan',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_PENDING
        )
        self.client.login(username='admin_keuangan_test', password='password123')
        res = self.client.post(reverse('account_management'), {
            'user_id': user.id,
            'action': 'approve',
            'role': User.KEUANGAN,
        })
        self.assertEqual(res.status_code, 302)

        user.refresh_from_db()
        self.assertEqual(user.role, User.KEUANGAN)
        self.assertEqual(user.status, User.STATUS_ACTIVE)
        self.assertEqual(user.get_role_display(), 'Keuangan')

    def test_keuangan_role_permissions(self):
        """
        Role Keuangan secara bawaan memiliki akses ke Menubar Keuangan, Invoices, dan Rekap Sewa.
        """
        from access.permissions import can_view, can_do
        keuangan_user = User.objects.create_user(
            username='keuangan_user_test',
            password='password123',
            role=User.KEUANGAN,
            status=User.STATUS_ACTIVE
        )
        self.assertTrue(can_view(keuangan_user, 'menubar_keuangan'))
        self.assertTrue(can_view(keuangan_user, 'invoices'))
        self.assertTrue(can_view(keuangan_user, 'rent_recap'))
        self.assertTrue(can_view(keuangan_user, 'menubar_utama'))
        self.assertTrue(can_view(keuangan_user, 'dashboard'))
        self.assertTrue(can_do(keuangan_user, 'tbl_invoices', 'edit'))


class RoleMonitoringAndQCTests(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_superuser(
            username='admin_role_test',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )

    def test_monitoring_and_qc_role_choices_exist(self):
        """
        Memastikan konstanta role Monitoring dan QC Permakanan terdaftar pada User.ROLE_CHOICES.
        """
        self.assertEqual(User.MONITORING, 'Monitoring')
        self.assertEqual(User.QC_MAKANAN, 'QC Permakanan')

        role_codes = [c[0] for c in User.ROLE_CHOICES]
        self.assertIn(User.MONITORING, role_codes)
        self.assertIn(User.QC_MAKANAN, role_codes)

    def test_admin_assigns_monitoring_and_qc_roles(self):
        """
        Admin dapat menetapkan role Monitoring dan QC Permakanan pada akun pengguna.
        """
        user_m = User.objects.create_user(
            username='staf_monitoring',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_PENDING
        )
        user_qc = User.objects.create_user(
            username='staf_qc',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_PENDING
        )

        self.client.login(username='admin_role_test', password='password123')

        # Tetapkan role Monitoring
        res_m = self.client.post(reverse('account_management'), {
            'user_id': user_m.id,
            'action': 'approve',
            'role': User.MONITORING,
        })
        self.assertEqual(res_m.status_code, 302)
        user_m.refresh_from_db()
        self.assertEqual(user_m.role, User.MONITORING)
        self.assertEqual(user_m.get_role_display(), 'Monitoring')

        # Tetapkan role QC Permakanan
        res_qc = self.client.post(reverse('account_management'), {
            'user_id': user_qc.id,
            'action': 'approve',
            'role': User.QC_MAKANAN,
        })
        self.assertEqual(res_qc.status_code, 302)
        user_qc.refresh_from_db()
        self.assertEqual(user_qc.role, User.QC_MAKANAN)
        self.assertEqual(user_qc.get_role_display(), 'QC Permakanan')

    def test_monitoring_role_permissions(self):
        """
        Role Monitoring dapat melihat dashboard, okupansi kamar, pemesanan, presensi, dan QC permakanan.
        Secara bawaan bersifat pemantauan (read-only / aksi ubah False).
        """
        from access.permissions import can_view, can_do
        monitoring_user = User.objects.create_user(
            username='monitor_agent',
            password='password123',
            role=User.MONITORING,
            status=User.STATUS_ACTIVE
        )
        self.assertTrue(can_view(monitoring_user, 'menubar_utama'))
        self.assertTrue(can_view(monitoring_user, 'dashboard'))
        self.assertTrue(can_view(monitoring_user, 'mapping_room'))
        self.assertTrue(can_view(monitoring_user, 'booking_list'))
        self.assertTrue(can_view(monitoring_user, 'food_qc'))
        self.assertTrue(can_view(monitoring_user, 'today_officers'))

        # Monitoring bersifat memantau (aksi ubah secara bawaan False sebelum diizinkan admin)
        self.assertFalse(can_do(monitoring_user, 'tbl_mapping_room', 'edit'))

    def test_qc_permakanan_role_permissions(self):
        """
        Role QC Permakanan berfokus pada menubar konsumsi (QC Permakanan, Katalog Menu, Polling, Alergi).
        Dapat melakukan aksi ubah/tambah inspeksi pada modul QC Permakanan.
        """
        from access.permissions import can_view, can_do
        qc_user = User.objects.create_user(
            username='petugas_qc_test',
            password='password123',
            role=User.QC_MAKANAN,
            status=User.STATUS_ACTIVE
        )
        self.assertTrue(can_view(qc_user, 'menubar_konsumsi'))
        self.assertTrue(can_view(qc_user, 'food_qc'))
        self.assertTrue(can_view(qc_user, 'food_menu'))
        self.assertTrue(can_view(qc_user, 'food_poll'))
        self.assertTrue(can_view(qc_user, 'food_allergies'))
        self.assertTrue(can_view(qc_user, 'dashboard'))

        # Dapat melakukan inspeksi QC makanan
        self.assertTrue(can_do(qc_user, 'food_qc', 'edit'))

        # Tidak dapat mengakses modul di luar tupoksinya (misal: invoice keuangan)
        self.assertFalse(can_view(qc_user, 'invoices'))

    def test_monitoring_can_view_live_users_monitor(self):
        """
        Role Monitoring memiliki izin membuka halaman pemantau akun live dan endpoint JSON-nya.
        """
        monitoring_user = User.objects.create_user(
            username='live_monitor_user',
            password='password123',
            role=User.MONITORING,
            status=User.STATUS_ACTIVE
        )
        self.client.login(username='live_monitor_user', password='password123')

        res_page = self.client.get(reverse('live_users'))
        self.assertEqual(res_page.status_code, 200)
        self.assertContains(res_page, 'Pemantau Akun Sedang Live')

        res_api = self.client.get(reverse('api_live_users'))
        self.assertEqual(res_api.status_code, 200)
        data = res_api.json()
        self.assertEqual(data.get('status'), 'ok')


class DynamicRoleManagementTests(TestCase):
    def setUp(self):
        RoleDefinition.ensure_default_roles()
        self.admin = User.objects.create_superuser(
            username='admin_role_mgr',
            password='password123',
            email='admin@test.com'
        )
        self.staff_user = User.objects.create_user(
            username='staff_test',
            password='password123',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE
        )

    def test_default_roles_seeded(self):
        """Memastikan seluruh role bawaan sistem terdaftar di RoleDefinition."""
        self.assertGreaterEqual(RoleDefinition.objects.count(), 13)
        choices = dict(User.get_role_choices())
        self.assertIn('Admin', choices)
        self.assertEqual(choices['Admin'], 'Super Admin')
        admin_role_user = User(username='superadmin_check', role=User.ADMIN)
        self.assertEqual(admin_role_user.get_role_display(), 'Super Admin')
        self.assertEqual(admin_role_user.role_display_name, 'Super Admin')
        self.assertIn('Petugas', choices)
        self.assertIn('Keuangan', choices)
        self.assertIn('Monitoring', choices)
        self.assertIn('QC Permakanan', choices)

    def test_admin_access_role_management_view(self):
        """Admin dapat mengakses halaman manajemen role, non-admin dialihkan."""
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.get(reverse('role_management'))
        self.assertEqual(res.status_code, 200)
        self.assertTemplateUsed(res, 'accounts/roles.html')
        self.assertContains(res, 'Manajemen Role Pengguna')

        # Non-admin tidak dapat mengakses
        self.client.login(username='staff_test', password='password123')
        res_non = self.client.get(reverse('role_management'))
        self.assertEqual(res_non.status_code, 302)

    def test_create_custom_role_dynamically(self):
        """Admin dapat membuat role kustom baru secara dinamis."""
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.post(reverse('role_management'), {
            'action': 'create_role',
            'name': 'Auditor Mutu',
            'code': 'auditor_mutu',
            'description': 'Petugas audit mutu layanan',
            'badge_color': 'amber',
        })
        self.assertEqual(res.status_code, 302)

        role_obj = RoleDefinition.objects.filter(code='auditor_mutu').first()
        self.assertIsNotNone(role_obj)
        self.assertEqual(role_obj.name, 'Auditor Mutu')
        self.assertFalse(role_obj.is_system)
        self.assertEqual(role_obj.badge_color, 'amber')

        # Muncul di get_role_choices
        choices = dict(User.get_role_choices())
        self.assertIn('auditor_mutu', choices)
        self.assertEqual(choices['auditor_mutu'], 'Auditor Mutu')

    def test_assign_and_display_custom_role_on_user(self):
        """Akun pengguna dapat diberikan role kustom dan atribut display/badge menyesuaikan."""
        RoleDefinition.objects.create(
            code='surveyor',
            name='Surveyor Kepuasan',
            description='Survei kepuasan penghuni',
            badge_color='teal',
            is_system=False
        )

        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.post(reverse('account_management'), {
            'action': 'create_user',
            'username': 'surveyor_user',
            'password': 'password123',
            'full_name': 'Budi Surveyor',
            'role': 'surveyor',
        })
        self.assertEqual(res.status_code, 302)

        user_s = User.objects.get(username='surveyor_user')
        self.assertEqual(user_s.role, 'surveyor')
        self.assertEqual(user_s.role_display_name, 'Surveyor Kepuasan')
        self.assertIn('teal', user_s.role_badge_class)

    def test_edit_custom_role(self):
        """Admin dapat mengubah nama, deskripsi, dan badge role kustom."""
        role_obj = RoleDefinition.objects.create(
            code='inspektur',
            name='Inspektur Lapangan',
            description='Inspeksi awal',
            badge_color='blue',
            is_system=False
        )
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.post(reverse('role_management'), {
            'action': 'edit_role',
            'role_id': role_obj.id,
            'name': 'Inspektur Wilayah',
            'description': 'Inspeksi seluruh wilayah',
            'badge_color': 'rose',
        })
        self.assertEqual(res.status_code, 302)
        role_obj.refresh_from_db()
        self.assertEqual(role_obj.name, 'Inspektur Wilayah')
        self.assertEqual(role_obj.badge_color, 'rose')

    def test_protected_system_role_cannot_be_deleted(self):
        """Role bawaan sistem tidak boleh dapat dihapus."""
        admin_role = RoleDefinition.objects.get(code='Admin')
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.post(reverse('role_management'), {
            'action': 'delete_role',
            'role_id': admin_role.id,
        })
        self.assertEqual(res.status_code, 302)
        self.assertTrue(RoleDefinition.objects.filter(code='Admin').exists())

    def test_custom_role_with_users_cannot_be_deleted(self):
        """Role kustom yang masih digunakan pengguna tidak boleh dapat dihapus."""
        role_obj = RoleDefinition.objects.create(
            code='kasir_kantin',
            name='Kasir Kantin',
            is_system=False
        )
        User.objects.create_user(
            username='user_kasir_1',
            password='password123',
            role='kasir_kantin',
            status=User.STATUS_ACTIVE
        )
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.post(reverse('role_management'), {
            'action': 'delete_role',
            'role_id': role_obj.id,
        })
        self.assertEqual(res.status_code, 302)
        self.assertTrue(RoleDefinition.objects.filter(code='kasir_kantin').exists())

    def test_custom_role_without_users_can_be_deleted(self):
        """Role kustom yang tidak memiliki pengguna dapat dihapus dengan aman."""
        role_obj = RoleDefinition.objects.create(
            code='temp_role',
            name='Role Sementara',
            is_system=False
        )
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.post(reverse('role_management'), {
            'action': 'delete_role',
            'role_id': role_obj.id,
        })
        self.assertEqual(res.status_code, 302)
        self.assertFalse(RoleDefinition.objects.filter(code='temp_role').exists())

    def test_dynamic_role_appears_in_rbac_matrix_and_can_receive_permissions(self):
        """Role kustom muncul di matriks hak akses dan dapat diatur hak aksesnya."""
        RoleDefinition.objects.create(
            code='security_officer',
            name='Petugas Keamanan',
            is_system=False
        )
        self.client.login(username='admin_role_mgr', password='password123')
        res = self.client.get(reverse('access_settings'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'security_officer')
        self.assertContains(res, 'Petugas Keamanan')

        # Berikan hak akses menu damage_report ke security_officer
        from access.models import MenuPermission
        from access.permissions import can_view
        MenuPermission.objects.create(
            role='security_officer',
            menu_key='damage_report',
            custom_allowed=True
        )

        sec_user = User.objects.create_user(
            username='satpam1',
            password='password123',
            role='security_officer',
            status=User.STATUS_ACTIVE
        )
        self.assertTrue(can_view(sec_user, 'damage_report'))

    def test_account_management_search_by_name_and_role(self):
        """Memastikan halaman Manajemen Akun mendukung filter pencarian berdasarkan nama dan role."""
        User.objects.create_user(
            username='budi_tek',
            password='password123',
            full_name='Budi Santoso',
            role=User.TEKNISI,
            status=User.STATUS_ACTIVE,
        )
        User.objects.create_user(
            username='siti_cs',
            password='password123',
            full_name='Siti Rahmawati',
            role=User.CS,
            status=User.STATUS_ACTIVE,
        )
        User.objects.create_user(
            username='budi_cs',
            password='password123',
            full_name='Budi Pratama',
            role=User.CS,
            status=User.STATUS_ACTIVE,
        )

        self.client.login(username='admin_role_mgr', password='password123')
        url = reverse('account_management')

        # 1. Filter berdasarkan nama
        res_name = self.client.get(url, {'q': 'Budi'})
        self.assertEqual(res_name.status_code, 200)
        usernames_name = [u.username for u in res_name.context['users']]
        self.assertIn('budi_tek', usernames_name)
        self.assertIn('budi_cs', usernames_name)
        self.assertNotIn('siti_cs', usernames_name)

        # 2. Filter berdasarkan role
        res_role = self.client.get(url, {'role': User.TEKNISI})
        self.assertEqual(res_role.status_code, 200)
        usernames_role = [u.username for u in res_role.context['users']]
        self.assertEqual(usernames_role, ['budi_tek'])

        # 3. Kombinasi filter nama + role
        res_combo = self.client.get(url, {'q': 'Budi', 'role': User.CS})
        self.assertEqual(res_combo.status_code, 200)
        usernames_combo = [u.username for u in res_combo.context['users']]
        self.assertEqual(usernames_combo, ['budi_cs'])
        self.assertEqual(res_combo.context['filtered_count'], 1)


class UserSidebarRoomInfoTest(TestCase):
    def setUp(self):
        from datetime import timedelta
        from django.utils import timezone
        from rooms.models import Building, Room, Bed
        from bookings.models import Reservation, BookingRequest

        self.today = timezone.localdate()
        self.tomorrow = self.today + timedelta(days=2)

        self.bldg = Building.objects.create(
            name='Arjuna',
            room_type=Building.TYPE_EXECUTIVE,
            visible=True,
            is_asrama=True,
        )
        self.room = Room.objects.create(building=self.bldg, number='103', key='Arjuna-103')
        self.bed_b = Bed.objects.create(room=self.room, code='B')

        self.rsv = Reservation.objects.create(
            code='RSV-MASBANG01',
            guest_name='Mas Bang',
            room=self.room,
            bed=self.bed_b,
            check_in=self.today,
            check_out=self.tomorrow,
            status=BookingRequest.STATUS_KONFIRMASI,
        )

    def test_user_internal_sidebar_shows_name_building_room_before_dashboard(self):
        """
        Khusus role User (internal) dengan kode reservasi aktif:
        sidebar menampilkan 'Mas Bang (Arjuna-103B)' tepat sebelum menu Dashboard utama.
        """
        res = self.client.post(reverse('login_resident'), {
            'reservation_code': 'RSV-MASBANG01',
        }, follow=True)
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')

        self.assertIn('id="sidebarResidentRoomCard"', html)
        self.assertIn('Mas Bang (Arjuna-103B)', html)
        self.assertIn('RSV-MASBANG01', html)

        # Pastikan posisi kartu kamar berada di sidebar SEBELUM menu Dashboard utama
        pos_card = html.index('id="sidebarResidentRoomCard"')
        pos_utama = html.index('<!-- Group 1: Utama -->')
        self.assertLess(pos_card, pos_utama)

    def test_non_user_roles_do_not_see_resident_room_sidebar_card(self):
        """Role selain User (misal Petugas / Admin) tidak menampilkan kartu kamar penghuni di sidebar."""
        petugas = User.objects.create_user(
            username='petugas_sidebar_test',
            password='password123',
            full_name='Petugas Uji',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
            reservation_code='RSV-MASBANG01',
        )
        self.client.force_login(petugas)
        res = self.client.get(reverse('dashboard'))
        self.assertEqual(res.status_code, 200)
        self.assertNotContains(res, 'id="sidebarResidentRoomCard"')
        self.assertIsNone(res.context['user_sidebar_room_info'])





