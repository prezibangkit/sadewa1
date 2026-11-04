from django.test import TestCase
from django.urls import reverse
from accounts.models import User
from .models import MenuPermission, ActionPermission
from .permissions import can_view, can_do, ACCESS_CATALOG


class AccessRulesTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_test',
            password='password',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=True,
        )
        self.petugas = User.objects.create_user(
            username='petugas_test',
            password='password',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )
        self.cs_user = User.objects.create_user(
            username='cs_test',
            password='password',
            role=User.CS,
            status=User.STATUS_ACTIVE,
        )
        self.to_user = User.objects.create_user(
            username='to_test',
            password='password',
            role=User.TO,
            status=User.STATUS_ACTIVE,
        )
        self.viewer = User.objects.create_user(
            username='viewer_test',
            password='password',
            role=User.VIEWER,
            status=User.STATUS_ACTIVE,
        )

    def test_b17_admin_full_access_and_action_permissions(self):
        """
        B17: Hak akses aksi bawaan diizinkan; Admin memiliki akses penuh secara bawaan.
        """
        self.assertTrue(can_view(self.admin, 'tariffs'))
        self.assertTrue(can_do(self.admin, 'tariffs', 'delete'))

        # Petugas dibatasi hapus
        ActionPermission.objects.create(role='Petugas', menu_key='dashboard', action='delete', allowed=False)
        self.assertFalse(can_do(self.petugas, 'dashboard', 'delete'))

    def test_b12_to_restricted_menus(self):
        """
        B12: Role TO secara bawaan tidak mengakses Fasilitas Asrama, Menu Makanan, Polling Makanan, dan Dokumentasi.
        """
        self.assertFalse(can_view(self.to_user, 'facilities'))
        self.assertFalse(can_view(self.to_user, 'food_menu'))
        self.assertFalse(can_view(self.to_user, 'food_poll'))
        self.assertFalse(can_view(self.to_user, 'documentation'))

    def test_super_admin_controls_menubar_submenu_and_table_crud_for_all_roles(self):
        """
        Super Admin dapat mengontrol akses setiap Role pada semua Menubar, Sub Menu, dan Tabel
        dengan pengaturan (Lihat, Ubah, Tambah, Hapus).
        """
        self.client.force_login(self.admin)
        url = reverse('access_settings')

        # 1. Buka halaman Pengaturan Hak Akses
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('menubar_utama', html)
        self.assertIn('mapping_room', html)
        self.assertIn('tbl_mapping_room', html)
        self.assertIn('Lihat', html)
        self.assertIn('Ubah', html)
        self.assertIn('Tambah', html)
        self.assertIn('Hapus', html)

        # 2. Simpan pengaturan hak akses untuk role Petugas:
        #    Buka Lihat pada menubar_kamar, mapping_room, tbl_mapping_room, room_management
        #    Tetapi matikan Tambah & Hapus pada room_management dan matikan Ubah pada tbl_mapping_room
        post_data = {
            'action_type': 'update_rbac_permissions',
            'rbac_mode': 'full_crud',
            'target_role': 'Petugas',
            'active_role_tab': 'Petugas',
            'perm_Petugas_menubar_utama_view': 'on',
            'perm_Petugas_dashboard_view': 'on',
            'perm_Petugas_tbl_dashboard_summary_view': 'on',
            'perm_Petugas_menubar_kamar_view': 'on',
            'perm_Petugas_menubar_kamar_edit': 'on',
            'perm_Petugas_menubar_kamar_add': 'on',
            'perm_Petugas_menubar_kamar_delete': 'on',
            'perm_Petugas_mapping_room_view': 'on',
            'perm_Petugas_mapping_room_edit': 'on',
            'perm_Petugas_mapping_room_add': 'on',
            'perm_Petugas_tbl_mapping_room_view': 'on',
            # sengaja tidak mencentang perm_Petugas_tbl_mapping_room_edit (Ubah = False)
            'perm_Petugas_room_management_view': 'on',
            # sengaja tidak mencentang perm_Petugas_room_management_add & delete (Tambah = False, Hapus = False)
        }
        res_post = self.client.post(url, data=post_data)
        self.assertEqual(res_post.status_code, 302)

        # Verifikasi evaluasi hak akses Petugas pada Menubar, Sub Menu, dan Tabel
        self.assertTrue(can_view(self.petugas, 'menubar_kamar'))
        self.assertTrue(can_view(self.petugas, 'mapping_room'))
        self.assertTrue(can_view(self.petugas, 'tbl_mapping_room'))
        self.assertFalse(can_do(self.petugas, 'tbl_mapping_room', 'edit'))
        self.assertFalse(can_do(self.petugas, 'room_management', 'add'))
        self.assertFalse(can_do(self.petugas, 'room_management', 'delete'))
        # Menu yang tidak dicentang Lihat untuk Petugas menjadi False
        self.assertFalse(can_view(self.petugas, 'invoices'))

        # 3. Verifikasi penegakan Middleware saat Petugas mencoba akses yang dilarang
        self.client.force_login(self.petugas)
        # Coba buka menu invoices (Lihat = False) -> Ditolak & redirect ke dashboard
        res_inv = self.client.get(reverse('invoices'))
        self.assertEqual(res_inv.status_code, 302)

        # Coba panggil API tambah kamar (Tambah pada room_management = False) -> 403 Forbidden
        res_add_room = self.client.post(
            reverse('api_room_create'),
            data='{"building_id": 1, "number": "101"}',
            content_type='application/json',
        )
        self.assertEqual(res_add_room.status_code, 403)

    def test_save_permissions_for_super_admin_role_successfully(self):
        """
        Memastikan role Super Admin (Admin) dapat disimpan hak aksesnya tanpa error,
        dan modul hak akses tetap aman terkunci (anti-lockout).
        """
        self.client.force_login(self.admin)
        url = reverse('access_settings')

        post_data = {
            'action_type': 'update_rbac_permissions',
            'rbac_mode': 'full_crud',
            'target_role': 'Admin',
            'active_role_tab': 'Admin',
            'perm_Admin_menubar_utama_view': 'on',
            'perm_Admin_dashboard_view': 'on',
            'perm_Admin_tbl_dashboard_summary_view': 'on',
            # Simpan tanpa mencentang documentation
        }
        res = self.client.post(url, data=post_data)
        self.assertEqual(res.status_code, 302)

        # Cek record di DB untuk role Admin
        admin_doc_perm = MenuPermission.objects.filter(role='Admin', menu_key='documentation').first()
        self.assertIsNotNone(admin_doc_perm)
        self.assertFalse(admin_doc_perm.custom_allowed)

        # Modul krusial access_settings tetap dipaksa True
        admin_access_perm = MenuPermission.objects.filter(role='Admin', menu_key='access_settings').first()
        self.assertIsNotNone(admin_access_perm)
        self.assertTrue(admin_access_perm.custom_allowed)

        # Buat user admin tanpa superuser flag untuk menguji role-level evaluation
        admin_staff = User.objects.create_user(
            username='admin_staff',
            password='password',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=False,
        )
        self.assertFalse(can_view(admin_staff, 'documentation'))
        self.assertTrue(can_view(admin_staff, 'access_settings'))
        self.assertTrue(can_do(admin_staff, 'access_settings', 'edit'))

    def test_admin_controls_notification_history_access(self):
        """
        Super Admin dapat mengontrol akses menu Riwayat Notifikasi per Role.
        Jika akses Lihat dinonaktifkan, role bersangkutan diblokir membuka /notifications/.
        """
        # Awalnya petugas dapat melihat riwayat notifikasi (level 0 bawaan)
        self.assertTrue(can_view(self.petugas, 'notification_history'))

        # Super Admin menonaktifkan izin Lihat untuk role Petugas pada notification_history
        MenuPermission.objects.update_or_create(
            role='Petugas',
            menu_key='notification_history',
            defaults={'custom_allowed': False}
        )
        self.assertFalse(can_view(self.petugas, 'notification_history'))

        # Saat Petugas mencoba membuka /notifications/, ditolak & diarahkan ke dashboard
        self.client.force_login(self.petugas)
        res = self.client.get(reverse('notification_history'))
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.url, reverse('dashboard'))

        # Kembalikan izin Lihat untuk role Petugas
        MenuPermission.objects.filter(role='Petugas', menu_key='notification_history').update(custom_allowed=True)
        self.assertTrue(can_view(self.petugas, 'notification_history'))
        res_allowed = self.client.get(reverse('notification_history'))
        self.assertEqual(res_allowed.status_code, 200)

    def test_cs_role_permissions_configured_via_access_settings(self):
        """
        Memastikan role 'CS' terdaftar di sistem, muncul di Pengaturan Hak Akses & Manajemen Akun,
        dan seluruh hak aksesnya (Lihat, Ubah, Tambah, Hapus) diatur sesuai menu Pengaturan Hak Akses.
        """
        self.client.force_login(self.admin)

        # 1. Pastikan role 'CS' tampil di halaman Pengaturan Hak Akses
        url_access = reverse('access_settings')
        res_get = self.client.get(url_access)
        self.assertEqual(res_get.status_code, 200)
        self.assertIn('CS', res_get.context['roles'])
        self.assertContains(res_get, 'data-role-col="CS"')

        # 2. Pastikan role 'CS' dapat dipilih dan ditetapkan pada Manajemen Akun
        url_accounts = reverse('account_management')
        res_acc = self.client.post(url_accounts, data={
            'user_id': self.viewer.id,
            'action': 'update_role',
            'role': User.CS,
        })
        self.assertEqual(res_acc.status_code, 302)
        self.viewer.refresh_from_db()
        self.assertEqual(self.viewer.role, User.CS)

        # 3. Atur hak akses role 'CS' melalui Menu Pengaturan Hak Akses:
        #    Izinkan Lihat & Ubah pada booking_list / tbl_booking_list, tetapi nonaktifkan Hapus (delete)
        #    dan nonaktifkan akses ke invoices.
        post_data = {
            'action_type': 'update_rbac_permissions',
            'rbac_mode': 'full_crud',
            'target_role': 'CS',
            'active_role_tab': 'CS',
            'perm_CS_menubar_utama_view': 'on',
            'perm_CS_dashboard_view': 'on',
            'perm_CS_tbl_dashboard_summary_view': 'on',
            'perm_CS_menubar_pemesanan_view': 'on',
            'perm_CS_menubar_pemesanan_edit': 'on',
            'perm_CS_menubar_pemesanan_add': 'on',
            'perm_CS_booking_list_view': 'on',
            'perm_CS_booking_list_edit': 'on',
            'perm_CS_booking_list_add': 'on',
            'perm_CS_tbl_booking_list_view': 'on',
            'perm_CS_tbl_booking_list_edit': 'on',
            'perm_CS_tbl_booking_list_add': 'on',
            # perm_CS_tbl_booking_list_delete tidak dicentang (False)
            # perm_CS_invoices_view tidak dicentang (False)
        }
        res_post = self.client.post(url_access, data=post_data)
        self.assertEqual(res_post.status_code, 302)

        self.assertTrue(can_view(self.cs_user, 'booking_list'))
        self.assertTrue(can_do(self.cs_user, 'tbl_booking_list', 'edit'))
        self.assertFalse(can_do(self.cs_user, 'tbl_booking_list', 'delete'))
        self.assertFalse(can_view(self.cs_user, 'invoices'))

        # 4. Verifikasi ketika user CS mengakses halaman sesuai hak akses yang telah diatur
        self.client.force_login(self.cs_user)
        res_booking = self.client.get(reverse('booking_list'))
        self.assertEqual(res_booking.status_code, 200)
        self.assertTrue(res_booking.context['is_admin_or_petugas'])

        # Halaman invoices yang tidak diizinkan harus ditolak (redirect ke dashboard)
        res_inv = self.client.get(reverse('invoices'))
        self.assertEqual(res_inv.status_code, 302)
