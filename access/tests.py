from django.test import TestCase
from accounts.models import User
from .models import MenuPermission, ActionPermission
from .permissions import can_view, can_do


class AccessRulesTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(username='admin_test', password='password', role=User.ADMIN, status=User.STATUS_ACTIVE)
        self.petugas = User.objects.create_user(username='petugas_test', password='password', role=User.PETUGAS, status=User.STATUS_ACTIVE)
        self.to_user = User.objects.create_user(username='to_test', password='password', role=User.TO, status=User.STATUS_ACTIVE)
        self.viewer = User.objects.create_user(username='viewer_test', password='password', role=User.VIEWER, status=User.STATUS_ACTIVE)

    def test_b17_admin_full_access_and_action_permissions(self):
        """
        B17: Hak akses aksi hanya membatasi (bawaan diizinkan); Admin tidak dapat dibatasi.
        """
        # Admin selalu punya akses
        self.assertTrue(can_view(self.admin, 'tariffs'))
        self.assertTrue(can_do(self.admin, 'tariffs', 'delete'))

        # Petugas dibatasi hapus
        ActionPermission.objects.create(role='Petugas', menu_key='dashboard', action='delete', allowed=False)
        self.assertFalse(can_do(self.petugas, 'dashboard', 'delete'))

    def test_b12_to_restricted_menus(self):
        """
        B12: Role TO tidak mengakses Fasilitas Asrama, Menu Makanan, Polling Makanan, dan Dokumentasi.
        """
        self.assertFalse(can_view(self.to_user, 'facilities'))
        self.assertFalse(can_view(self.to_user, 'food_menu'))
        self.assertFalse(can_view(self.to_user, 'food_poll'))
        self.assertFalse(can_view(self.to_user, 'documentation'))
