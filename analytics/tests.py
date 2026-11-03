from django.test import TestCase
from django.urls import reverse
from accounts.models import User
from access.models import ActionPermission, MenuPermission
from display.models import ChangeStamp
from .models import AnalyticsSetting


class AnalyticsDiagramAndTargetTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_analytics',
            password='password123',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=True,
        )
        self.petugas = User.objects.create_user(
            username='petugas_analytics',
            password='password123',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )
        self.viewer = User.objects.create_user(
            username='viewer_analytics',
            password='password123',
            role=User.VIEWER,
            status=User.STATUS_ACTIVE,
        )

    def test_analytics_page_renders_with_csrf_and_permissions(self):
        self.client.force_login(self.admin)
        res = self.client.get(reverse('analytics_diagram'))
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Pengaturan Diagram &amp; Target')
        self.assertContains(res, 'csrfmiddlewaretoken')
        self.assertTrue(res.context['can_edit'])

    def test_analytics_summary_api_contains_targets(self):
        self.client.force_login(self.admin)
        res = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn('cards', data)
        self.assertIn('target_occupancy', data['cards'])
        self.assertIn('target_revenue', data['cards'])
        self.assertIn('building_occupancy', data)
        self.assertIn('trends', data)

    def test_admin_can_update_targets_and_settings_via_put_and_post(self):
        self.client.force_login(self.admin)
        url = reverse('api_analytics_settings')

        # 1. Update via PUT
        payload = {
            'target_occupancy': 85,
            'target_revenue': 30000000,
            'trend_range': 12,
        }
        res_put = self.client.put(url, data=payload, content_type='application/json')
        self.assertEqual(res_put.status_code, 200)
        data_put = res_put.json()
        self.assertTrue(data_put.get('success'))
        self.assertEqual(data_put.get('target_occupancy'), 85)
        self.assertEqual(data_put.get('target_revenue'), 30000000.0)
        self.assertEqual(data_put.get('trend_range'), 12)

        # Verifikasi di database
        setting = AnalyticsSetting.get_settings()
        self.assertEqual(setting.target_occupancy, 85)
        self.assertEqual(float(setting.target_revenue), 30000000.0)
        self.assertEqual(setting.trend_range, 12)
        self.assertEqual(setting.updated_by, self.admin)

        # 2. Update via POST
        payload_post = {
            'target_occupancy': 90,
            'target_revenue': 35000000,
            'trend_range': 6,
        }
        res_post = self.client.post(url, data=payload_post, content_type='application/json')
        self.assertEqual(res_post.status_code, 200)
        setting.refresh_from_db()
        self.assertEqual(setting.target_occupancy, 90)

    def test_validation_error_on_invalid_target_occupancy_or_negative_revenue(self):
        self.client.force_login(self.admin)
        url = reverse('api_analytics_settings')

        # Target okupansi > 100
        res = self.client.put(url, data={'target_occupancy': 150}, content_type='application/json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('error', res.json())

        # Target pendapatan negatif
        res2 = self.client.put(url, data={'target_revenue': -5000}, content_type='application/json')
        self.assertEqual(res2.status_code, 400)
        self.assertIn('error', res2.json())

    def test_rbac_permission_enforcement(self):
        url = reverse('api_analytics_settings')

        # Viewer dilarang mengubah target
        self.client.force_login(self.viewer)
        res_viewer = self.client.put(url, data={'target_occupancy': 75}, content_type='application/json')
        self.assertEqual(res_viewer.status_code, 403)

        # Berikan hak edit tbl_analytics kepada role Petugas lewat ActionPermission
        ActionPermission.objects.create(
            role='Petugas',
            menu_key='tbl_analytics',
            action='edit',
            allowed=True,
        )
        self.client.force_login(self.petugas)
        res_petugas = self.client.put(url, data={'target_occupancy': 75, 'trend_range': 3}, content_type='application/json')
        self.assertEqual(res_petugas.status_code, 200)
        setting = AnalyticsSetting.get_settings()
        self.assertEqual(setting.target_occupancy, 75)

    def test_role_based_diagram_display_and_api_isolation(self):
        """
        Memastikan diagram keseluruhan hanya menampilkan data dan grafik
        sesuai yang diizinkan menurut role masing-masing pengguna.
        """
        # 1. Admin memiliki hak penuh untuk semua modul
        self.client.force_login(self.admin)
        res_admin = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res_admin.status_code, 200)
        perms_admin = res_admin.json().get('permissions', {})
        self.assertTrue(perms_admin.get('occupancy'))
        self.assertTrue(perms_admin.get('maintenance'))
        self.assertTrue(perms_admin.get('revenue'))
        self.assertTrue(perms_admin.get('attendance'))

        page_admin = self.client.get(reverse('analytics_diagram'))
        self.assertContains(page_admin, 'id="chartOkupansiGedung"')
        self.assertContains(page_admin, 'id="chartKerusakanGedung"')
        self.assertContains(page_admin, 'id="chartTrenPendapatan"')
        self.assertContains(page_admin, 'id="chartPresensi14"')

        # 2. Teknisi: hanya boleh okupansi & pemeliharaan, dilarang keuangan & presensi
        teknisi = User.objects.create_user(
            username='teknisi_diagram_test',
            password='password123',
            role=User.TEKNISI,
            status=User.STATUS_ACTIVE,
        )
        MenuPermission.objects.update_or_create(
            role='Teknisi', menu_key='analytics', defaults={'custom_allowed': True}
        )
        self.client.force_login(teknisi)
        res_tek = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res_tek.status_code, 200)
        perms_tek = res_tek.json().get('permissions', {})
        self.assertTrue(perms_tek.get('occupancy'))
        self.assertTrue(perms_tek.get('maintenance'))
        self.assertFalse(perms_tek.get('revenue'))
        self.assertFalse(perms_tek.get('attendance'))

        page_tek = self.client.get(reverse('analytics_diagram'))
        self.assertContains(page_tek, 'id="chartOkupansiGedung"')
        self.assertContains(page_tek, 'id="chartKerusakanGedung"')
        self.assertNotContains(page_tek, 'id="chartTrenPendapatan"')
        self.assertNotContains(page_tek, 'id="chartPresensi14"')

        # 3. Viewer: hanya boleh okupansi, dilarang pemeliharaan, keuangan & presensi
        MenuPermission.objects.update_or_create(
            role='Viewer', menu_key='analytics', defaults={'custom_allowed': True}
        )
        self.client.force_login(self.viewer)
        res_view = self.client.get(reverse('api_analytics_summary'))
        self.assertEqual(res_view.status_code, 200)
        perms_view = res_view.json().get('permissions', {})
        self.assertTrue(perms_view.get('occupancy'))
        self.assertFalse(perms_view.get('maintenance'))
        self.assertFalse(perms_view.get('revenue'))
        self.assertFalse(perms_view.get('attendance'))

        page_view = self.client.get(reverse('analytics_diagram'))
        self.assertContains(page_view, 'id="chartOkupansiGedung"')
        self.assertNotContains(page_view, 'id="chartKerusakanGedung"')
        self.assertNotContains(page_view, 'id="chartTrenPendapatan"')
        self.assertNotContains(page_view, 'id="chartPresensi14"')
