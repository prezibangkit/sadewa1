from django.test import TestCase
from django.urls import reverse
from .models import User


class RegistrationAndRoleAssignmentTest(TestCase):
    def setUp(self):
        self.superadmin = User.objects.create_superuser(
            username='superadmin',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE
        )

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
