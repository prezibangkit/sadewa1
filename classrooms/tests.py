import datetime
import io
import json
import openpyxl
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from access.models import ActionPermission
from accounts.models import RoleDefinition, User
from bookings.models import TOAssignment
from .layout_presets import count_layout_seats, generate_preset_layout
from .models import Classroom, ClassroomSetting, ClassroomUsage


class ClassroomManagementTests(TestCase):
    def setUp(self):
        RoleDefinition.ensure_default_roles()
        RoleDefinition.objects.get_or_create(
            code='admin_asrama',
            defaults={
                'name': 'Admin Asrama',
                'description': 'Pengelola operasional asrama dan ruang kelas',
                'badge_color': 'indigo',
                'is_system': False,
            },
        )
        RoleDefinition.clear_cache()

        self.super_admin = User.objects.create_user(
            username='superadmin_cls',
            password='password123',
            full_name='Super Admin Test',
            role=User.ADMIN,
            status=User.STATUS_ACTIVE,
            is_superuser=True,
        )
        self.admin_asrama = User.objects.create_user(
            username='admin_asrama_cls',
            password='password123',
            full_name='Admin Asrama Test',
            role='admin_asrama',
            status=User.STATUS_ACTIVE,
        )
        self.pj_kelas = User.objects.create_user(
            username='pj_kelas_cls',
            password='password123',
            full_name='PJ Kelas Test',
            role=User.PJ_KELAS,
            status=User.STATUS_ACTIVE,
        )
        self.petugas = User.objects.create_user(
            username='petugas_cls',
            password='password123',
            full_name='Petugas Test',
            role=User.PETUGAS,
            status=User.STATUS_ACTIVE,
        )
        self.to_user = User.objects.create_user(
            username='to_cls',
            password='password123',
            full_name='Training Officer Test',
            role=User.TO,
            status=User.STATUS_ACTIVE,
        )
        self.viewer = User.objects.create_user(
            username='viewer_cls',
            password='password123',
            full_name='Viewer Test',
            role=User.VIEWER,
            status=User.STATUS_ACTIVE,
        )

        self.classroom = Classroom.objects.create(
            name='Ruang Kelas Garuda 1',
            code='GRD-1',
            location='Gedung Diklat Lt. 2',
            capacity=24,
            layout_type=Classroom.LAYOUT_ROWS,
            created_by=self.super_admin,
        )

    def test_menubar_classroom_visible_and_pages_accessible(self):
        """Menubar Classroom tampil di sidebar dan halaman daftar/denah/jadwal dapat dibuka."""
        self.client.force_login(self.super_admin)
        res = self.client.get(reverse('classroom_list'))
        self.assertEqual(res.status_code, 200)
        html = res.content.decode('utf-8')
        self.assertIn('Classroom', html)
        self.assertIn('Daftar &amp; Denah Kelas', html)
        self.assertIn('Jadwal Penggunaan Kelas', html)
        self.assertIn('Ruang Kelas Garuda 1', html)

        res_designer = self.client.get(reverse('classroom_designer', args=[self.classroom.pk]))
        self.assertEqual(res_designer.status_code, 200)
        self.assertIn('Rows / Cols', res_designer.content.decode('utf-8'))
        self.assertIn('U-Shape', res_designer.content.decode('utf-8'))
        self.assertIn('Double U', res_designer.content.decode('utf-8'))
        self.assertIn('Groups', res_designer.content.decode('utf-8'))

        res_sched = self.client.get(reverse('classroom_schedule'))
        self.assertEqual(res_sched.status_code, 200)

    def test_super_admin_and_admin_asrama_can_add_edit_delete_classroom(self):
        """Super Admin dan Admin Asrama dapat menambah, mengubah, dan menghapus kelas serta kapasitas."""
        # 1. Admin Asrama menambah kelas baru
        self.client.force_login(self.admin_asrama)
        res_create = self.client.post(
            reverse('api_classroom_create'),
            data=json.dumps({
                'name': 'Ruang Kelas Nusantara',
                'code': 'NSR-01',
                'location': 'Gedung Utama Lt. 1',
                'capacity': 32,
                'layout_type': 'u_shape',
                'description': 'Proyektor + Sound System',
            }),
            content_type='application/json',
        )
        self.assertEqual(res_create.status_code, 201)
        payload = res_create.json()
        new_id = payload['classroom']['id']
        cls_obj = Classroom.objects.get(pk=new_id)
        self.assertEqual(cls_obj.name, 'Ruang Kelas Nusantara')
        self.assertEqual(cls_obj.capacity, 32)
        self.assertEqual(cls_obj.layout_type, 'u_shape')
        self.assertEqual(cls_obj.layout_seats_count, 32)

        # Duplikat nama kelas ditolak
        res_dup = self.client.post(
            reverse('api_classroom_create'),
            data=json.dumps({'name': 'ruang kelas nusantara', 'capacity': 20}),
            content_type='application/json',
        )
        self.assertEqual(res_dup.status_code, 400)

        # 2. Admin Asrama mengubah kapasitas & regenerate denah
        res_upd = self.client.post(
            reverse('api_classroom_update', args=[new_id]),
            data=json.dumps({
                'name': 'Ruang Kelas Nusantara VIP',
                'capacity': 36,
                'layout_type': 'groups',
                'regenerate_layout': True,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_upd.status_code, 200)
        cls_obj.refresh_from_db()
        self.assertEqual(cls_obj.name, 'Ruang Kelas Nusantara VIP')
        self.assertEqual(cls_obj.capacity, 36)
        self.assertEqual(cls_obj.layout_type, 'groups')
        self.assertEqual(cls_obj.layout_seats_count, 36)

        # 3. Super Admin menghapus kelas
        self.client.force_login(self.super_admin)
        res_del = self.client.post(
            reverse('api_classroom_delete', args=[new_id]),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del.status_code, 200)
        self.assertFalse(Classroom.objects.filter(pk=new_id).exists())

    def test_non_manager_roles_are_read_only_by_default_and_respect_rbac_override(self):
        """Role selain Super Admin & Admin Asrama secara bawaan hanya read-only, namun menghormati RBAC."""
        for u in (self.petugas, self.to_user, self.viewer):
            self.client.force_login(u)
            self.assertEqual(self.client.get(reverse('classroom_list')).status_code, 200)
            self.assertEqual(self.client.get(reverse('classroom_designer', args=[self.classroom.pk])).status_code, 200)
            self.assertEqual(self.client.get(reverse('classroom_schedule')).status_code, 200)

            res_add = self.client.post(
                reverse('api_classroom_create'),
                data=json.dumps({'name': f'Kelas {u.username}', 'capacity': 20}),
                content_type='application/json',
            )
            self.assertEqual(res_add.status_code, 403)

            res_del = self.client.post(
                reverse('api_classroom_delete', args=[self.classroom.pk]),
                data=json.dumps({}),
                content_type='application/json',
            )
            self.assertEqual(res_del.status_code, 403)

            res_layout = self.client.post(
                reverse('api_classroom_layout_save', args=[self.classroom.pk]),
                data=json.dumps({'layout_type': 'u_shape', 'layout_config': generate_preset_layout('u_shape', 24)}),
                content_type='application/json',
            )
            self.assertEqual(res_layout.status_code, 403)

        # Jika Super Admin memberi izin explicit Tambah pada Petugas via RBAC, maka diizinkan
        ActionPermission.objects.create(role='Petugas', menu_key='classroom_manage', action='add', allowed=True)
        ActionPermission.objects.create(role='Petugas', menu_key='tbl_classroom_list', action='add', allowed=True)
        self.client.force_login(self.petugas)
        res_allowed = self.client.post(
            reverse('api_classroom_create'),
            data=json.dumps({'name': 'Kelas Izin RBAC', 'capacity': 20}),
            content_type='application/json',
        )
        self.assertEqual(res_allowed.status_code, 201)

    def test_layout_presets_and_save_custom_layout_with_capacity_sync(self):
        """Preset Rows/Columns, U-Shape, Double U-Shape, Groups, Theater, Boardroom valid dan dapat disimpan."""
        for preset in ('rows_columns', 'u_shape', 'double_u_shape', 'groups', 'theater', 'boardroom'):
            cfg = generate_preset_layout(preset, 28)
            self.assertEqual(cfg['layout_type'], preset)
            self.assertEqual(count_layout_seats(cfg), 28)

        # Admin Asrama dapat merancang dan menyimpan denah baru + sinkron kapasitas
        self.client.force_login(self.admin_asrama)
        double_u = generate_preset_layout('double_u_shape', 34)
        res_save = self.client.post(
            reverse('api_classroom_layout_save', args=[self.classroom.pk]),
            data=json.dumps({
                'layout_type': 'double_u_shape',
                'layout_config': double_u,
                'sync_capacity': True,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_save.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.layout_type, 'double_u_shape')
        self.assertEqual(self.classroom.capacity, 34)
        self.assertEqual(self.classroom.layout_seats_count, 34)

        # API preset generator juga bekerja
        res_preset = self.client.post(
            reverse('api_classroom_layout_preset', args=[self.classroom.pk]),
            data=json.dumps({'layout_type': 'groups', 'capacity': 30, 'options': {'seats_per_group': 5}}),
            content_type='application/json',
        )
        self.assertEqual(res_preset.status_code, 200)
        self.assertEqual(res_preset.json()['layout_seats_count'], 30)

    def test_classroom_usage_diklat_period_and_custom_schedule_with_conflict_detection(self):
        """Penggunaan ruang kelas mendukung mode Periode Diklat & Custom Tanggal, serta deteksi bentrok."""
        today = timezone.localdate()
        to_req = TOAssignment.objects.create(
            to_user=self.to_user,
            rooms_requested=5,
            check_in=today,
            check_out=today + datetime.timedelta(days=4),
            training_name='Diklat Navigasi Udara Angkatan V',
            status=TOAssignment.STATUS_KONFIRMASI,
        )

        self.client.force_login(self.admin_asrama)

        # Pastikan diklat muncul di halaman classroom_list sebagai opsi
        res_list = self.client.get(reverse('classroom_list'))
        self.assertContains(res_list, 'Diklat Navigasi Udara Angkatan V')

        # 1. Jadwalkan mode 'diklat' sesuai periode diklat
        res_u1 = self.client.post(
            reverse('api_classroom_usage_create'),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'diklat',
                'training_name': to_req.training_name,
                'source_type': 'to_assignment',
                'source_ref': to_req.code,
                'start_date': to_req.check_in.isoformat(),
                'end_date': to_req.check_out.isoformat(),
                'pic_name': 'Training Officer Test',
                'participants_count': 20,
                'layout_type': 'u_shape',
            }),
            content_type='application/json',
        )
        self.assertEqual(res_u1.status_code, 201)
        u1_id = res_u1.json()['usage']['id']

        # 2. Coba jadwalkan bentrok pada rentang tanggal yang bertumpuk -> harus ditolak (400)
        res_conflict = self.client.post(
            reverse('api_classroom_usage_create'),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'custom',
                'training_name': 'Rapat Bentrok',
                'start_date': (today + datetime.timedelta(days=2)).isoformat(),
                'end_date': (today + datetime.timedelta(days=3)).isoformat(),
            }),
            content_type='application/json',
        )
        self.assertEqual(res_conflict.status_code, 400)
        self.assertIn('bentrok', res_conflict.json()['error'].lower())

        # 3. Jadwalkan mode 'custom' pada tanggal lain dengan jam sesi pagi & sesi siang (tidak bentrok!)
        custom_day = today + datetime.timedelta(days=10)
        res_morning = self.client.post(
            reverse('api_classroom_usage_create'),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'custom',
                'training_name': 'Workshop Custom Pagi',
                'start_date': custom_day.isoformat(),
                'end_date': custom_day.isoformat(),
                'start_time': '08:00',
                'end_time': '12:00',
                'participants_count': 18,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_morning.status_code, 201)

        res_afternoon = self.client.post(
            reverse('api_classroom_usage_create'),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'custom',
                'training_name': 'Workshop Custom Siang',
                'start_date': custom_day.isoformat(),
                'end_date': custom_day.isoformat(),
                'start_time': '13:00',
                'end_time': '17:00',
                'participants_count': 15,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_afternoon.status_code, 201)

        # 4. Update dan hapus jadwal
        res_edit = self.client.post(
            reverse('api_classroom_usage_update', args=[u1_id]),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'diklat',
                'training_name': 'Diklat Navigasi Udara Angkatan V (Updated)',
                'source_type': 'to_assignment',
                'source_ref': to_req.code,
                'start_date': to_req.check_in.isoformat(),
                'end_date': to_req.check_out.isoformat(),
                'participants_count': 22,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_edit.status_code, 200)
        self.assertEqual(ClassroomUsage.objects.get(pk=u1_id).training_name, 'Diklat Navigasi Udara Angkatan V (Updated)')

        res_delete = self.client.post(
            reverse('api_classroom_usage_delete', args=[u1_id]),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_delete.status_code, 200)
        self.assertFalse(ClassroomUsage.objects.filter(pk=u1_id).exists())

    def test_classroom_dashboard_shows_occupancy_before_classroom_list(self):
        """URL /classroom/ menampilkan Dashboard Manajemen Ruang Kelas lengkap dengan okupansi ruang kelas."""
        today = timezone.localdate()
        Classroom.objects.create(
            name='Ruang Kelas Rajawali 2',
            code='RJW-2',
            location='Gedung Diklat Lt. 3',
            capacity=36,
            layout_type=Classroom.LAYOUT_U_SHAPE,
            created_by=self.super_admin,
        )
        ClassroomUsage.objects.create(
            classroom=self.classroom,
            usage_mode=ClassroomUsage.MODE_CUSTOM,
            training_name='Diklat Keselamatan Penerbangan',
            start_date=today,
            end_date=today + datetime.timedelta(days=2),
            participants_count=18,
            pic_name='Budi PJ',
            created_by=self.super_admin,
        )

        self.client.force_login(self.super_admin)
        res = self.client.get(reverse('classroom_dashboard'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(reverse('classroom_dashboard'), '/classroom/')
        self.assertEqual(reverse('classroom_list'), '/classroom/daftar/')
        html = res.content.decode('utf-8')
        self.assertIn('RUANG KELAS BP3 CURUG', html)
        self.assertNotIn('Tanggal Pantau', html)
        self.assertNotIn('Dashboard Manajemen Ruang Kelas &mdash; SADEWA BP3 Curug', html)
        self.assertNotIn('Masuk Daftar &amp; Denah Kelas', html)
        self.assertNotIn('Isi Jadwal Kelas', html)
        self.assertIn('Dashboard Ruang Kelas', html)
        self.assertIn('Diagram Analitik Kelas', html)
        self.assertEqual(res.context['dashboard_summary']['room_occupancy_pct'], 50.0)
        self.assertIn('Diklat Keselamatan Penerbangan', html)

    def test_classroom_analytics_filters_and_excel_pdf_export(self):
        """Diagram Analitik mendukung filter periode tanggal, ruang kelas, nama diklat, serta ekspor Excel & PDF."""
        cls2 = Classroom.objects.create(
            name='Aula Nusantara',
            code='NSR-A',
            location='Gedung Utama Lt. 1',
            capacity=40,
            layout_type=Classroom.LAYOUT_GROUPS,
            created_by=self.super_admin,
        )
        d1 = datetime.date(2026, 6, 1)
        d2 = datetime.date(2026, 6, 5)
        d3 = datetime.date(2026, 6, 10)
        d4 = datetime.date(2026, 6, 12)

        ClassroomUsage.objects.create(
            classroom=self.classroom,
            usage_mode=ClassroomUsage.MODE_DIKLAT,
            training_name='Diklat ATC Dasar',
            start_date=d1,
            end_date=d2,
            participants_count=20,
            pic_name='PIC Alpha',
            created_by=self.super_admin,
        )
        ClassroomUsage.objects.create(
            classroom=cls2,
            usage_mode=ClassroomUsage.MODE_CUSTOM,
            training_name='Workshop Manajemen Mutu',
            start_date=d3,
            end_date=d4,
            participants_count=30,
            pic_name='PIC Beta',
            created_by=self.super_admin,
        )

        self.client.force_login(self.super_admin)

        # 1. Filter berdasarkan periode + ruang kelas + nama diklat
        query = (
            f"?start_date=2026-06-01&end_date=2026-06-30"
            f"&classroom={self.classroom.pk}&training_name=ATC"
        )
        res_page = self.client.get(reverse('classroom_analytics') + query)
        self.assertEqual(res_page.status_code, 200)
        detail_names = [r['training_name'] for r in res_page.context['report']['detail_rows']]
        self.assertEqual(detail_names, ['Diklat ATC Dasar'])
        self.assertNotIn('Workshop Manajemen Mutu', detail_names)

        # 2. Ekspor Excel (.xlsx) sesuai filter
        res_xlsx = self.client.get(reverse('classroom_analytics_export') + query + '&format=excel')
        self.assertEqual(res_xlsx.status_code, 200)
        self.assertIn('spreadsheetml', res_xlsx['Content-Type'])
        wb = openpyxl.load_workbook(io.BytesIO(res_xlsx.content))
        self.assertEqual(wb.sheetnames, ['Okupansi Ruang Kelas', 'Rekap per Diklat', 'Rincian Jadwal'])
        ws_detail = wb['Rincian Jadwal']
        detail_values = [cell.value for row in ws_detail.iter_rows(min_row=4) for cell in row if cell.value]
        self.assertIn('Diklat ATC Dasar', detail_values)
        self.assertNotIn('Workshop Manajemen Mutu', detail_values)

        # 3. Ekspor PDF (.pdf) sesuai filter
        res_pdf = self.client.get(reverse('classroom_analytics_export') + query + '&format=pdf')
        self.assertEqual(res_pdf.status_code, 200)
        self.assertEqual(res_pdf['Content-Type'], 'application/pdf')
        self.assertTrue(res_pdf.content.startswith(b'%PDF-'))

    def test_pj_kelas_role_can_fill_schedule_but_cannot_manage_master_classrooms(self):
        """Role PJ Kelas dapat mengakses Dashboard/Jadwal/Analitik dan mengisi/edit/hapus jadwal kelas, tetapi tidak dapat tambah/hapus master kelas atau ubah denah."""
        today = timezone.localdate()
        self.client.force_login(self.pj_kelas)

        # Dapat membuka seluruh halaman Classroom & ekspor analitik
        self.assertEqual(self.client.get(reverse('classroom_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('classroom_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('classroom_designer', args=[self.classroom.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('classroom_schedule')).status_code, 200)
        self.assertEqual(self.client.get(reverse('classroom_analytics')).status_code, 200)
        self.assertEqual(self.client.get(reverse('classroom_analytics_export') + '?format=pdf').status_code, 200)

        # Dapat mengisi jadwal penggunaan ruang kelas (create, update, delete)
        res_create = self.client.post(
            reverse('api_classroom_usage_create'),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'custom',
                'training_name': 'Diklat Diisi Oleh PJ Kelas',
                'start_date': today.isoformat(),
                'end_date': (today + datetime.timedelta(days=1)).isoformat(),
                'pic_name': 'PJ Kelas Test',
                'participants_count': 20,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_create.status_code, 201)
        usage_id = res_create.json()['usage']['id']

        res_upd = self.client.post(
            reverse('api_classroom_usage_update', args=[usage_id]),
            data=json.dumps({
                'classroom_id': self.classroom.pk,
                'usage_mode': 'custom',
                'training_name': 'Diklat Diubah PJ Kelas',
                'start_date': today.isoformat(),
                'end_date': (today + datetime.timedelta(days=2)).isoformat(),
                'participants_count': 22,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_upd.status_code, 200)

        res_del = self.client.post(
            reverse('api_classroom_usage_delete', args=[usage_id]),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del.status_code, 200)

        # Ditolak (403) untuk tambah/hapus master ruang kelas dan ubah denah meja/kursi
        res_add_cls = self.client.post(
            reverse('api_classroom_create'),
            data=json.dumps({'name': 'Kelas Ilegal PJ', 'capacity': 20}),
            content_type='application/json',
        )
        self.assertEqual(res_add_cls.status_code, 403)

        res_del_cls = self.client.post(
            reverse('api_classroom_delete', args=[self.classroom.pk]),
            data=json.dumps({}),
            content_type='application/json',
        )
        self.assertEqual(res_del_cls.status_code, 403)

        res_layout = self.client.post(
            reverse('api_classroom_layout_save', args=[self.classroom.pk]),
            data=json.dumps({'layout_type': 'u_shape', 'layout_config': generate_preset_layout('u_shape', 24)}),
            content_type='application/json',
        )
        self.assertEqual(res_layout.status_code, 403)

    def test_banner_action_buttons_only_show_primary_button_top_right(self):
        """Banner Daftar & Denah Kelas hanya menampilkan tombol Tambah Kelas di kanan atas, dan Banner Jadwal hanya menampilkan tombol Jadwalkan Penggunaan Kelas di kanan atas."""
        self.client.force_login(self.super_admin)

        # 1. Banner Daftar & Denah Kelas
        res_list = self.client.get(reverse('classroom_list'))
        self.assertEqual(res_list.status_code, 200)
        list_html = res_list.content.decode('utf-8')
        self.assertIn('id="classroomListBannerActions"', list_html)
        list_banner_section = list_html.split('id="classroomListBannerActions"', 1)[1].split('</div>', 1)[0]
        self.assertIn('Tambah Kelas', list_banner_section)
        self.assertNotIn('Jadwalkan Diklat', list_banner_section)
        self.assertNotIn('Dashboard', list_banner_section)
        self.assertNotIn('Analitik', list_banner_section)
        self.assertNotIn('Manajemen Ruang Kelas &amp; Tata Letak Meja / Tempat Duduk', list_html)
        self.assertIn('id="classroomListBannerTitle" class="text-center', list_html)
        self.assertIn('daftar ruang kelas', list_html.lower())

        # 2. Banner Jadwal Penggunaan Kelas
        res_sched = self.client.get(reverse('classroom_schedule'))
        self.assertEqual(res_sched.status_code, 200)
        sched_html = res_sched.content.decode('utf-8')
        self.assertIn('id="classroomScheduleBannerActions"', sched_html)
        sched_banner_section = sched_html.split('id="classroomScheduleBannerActions"', 1)[1].split('</div>', 1)[0]
        self.assertIn('Jadwalkan Penggunaan Kelas', sched_banner_section)
        self.assertNotIn('Dashboard', sched_banner_section)
        self.assertNotIn('Daftar &amp; Denah', sched_banner_section)
        self.assertNotIn('Analitik', sched_banner_section)

    def test_custom_layout_rename_and_preset_name_preservation_on_save(self):
        """Perancang denah mendukung rename nama pola custom serta mempertahankan nama pola preset saat hanya posisi instruktur/pintu berubah atau pola preset tetap dipilih."""
        self.client.force_login(self.admin_asrama)

        # 1. Ubah hanya posisi Meja Instruktur (podium) & Pintu (door) lalu simpan tetap dengan pola U-Shape
        u_cfg = generate_preset_layout('u_shape', 24)
        for item in u_cfg['items']:
            if item['kind'] == 'podium':
                item['x'] = 120
                item['y'] = 72
            elif item['kind'] == 'door':
                item['x'] = 880
                item['y'] = 510

        res_keep_preset = self.client.post(
            reverse('api_classroom_layout_save', args=[self.classroom.pk]),
            data=json.dumps({
                'layout_type': 'u_shape',
                'custom_layout_name': '',
                'layout_config': u_cfg,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_keep_preset.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.layout_type, Classroom.LAYOUT_U_SHAPE)
        self.assertEqual(self.classroom.custom_layout_name, '')
        self.assertEqual(self.classroom.layout_display_name, 'U-Shape (Bentuk U)')
        saved_podium = next(i for i in self.classroom.layout_config['items'] if i['kind'] == 'podium')
        saved_door = next(i for i in self.classroom.layout_config['items'] if i['kind'] == 'door')
        self.assertEqual((saved_podium['x'], saved_podium['y']), (120, 72))
        self.assertEqual((saved_door['x'], saved_door['y']), (880, 510))

        # 2. Ubah posisi meja peserta -> menjadi Custom dan rename nama pola tata letak
        custom_cfg = dict(self.classroom.layout_config)
        custom_cfg['items'] = [dict(i) for i in custom_cfg['items']]
        first_desk = next(i for i in custom_cfg['items'] if i['kind'] == 'desk')
        first_desk['x'] = 210
        first_desk['y'] = 220

        res_custom_rename = self.client.post(
            reverse('api_classroom_layout_save', args=[self.classroom.pk]),
            data=json.dumps({
                'layout_type': 'custom',
                'custom_layout_name': 'U-Shape Modifikasi VIP',
                'layout_config': custom_cfg,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_custom_rename.status_code, 200)
        payload = res_custom_rename.json()
        self.assertEqual(payload['layout_type'], 'custom')
        self.assertEqual(payload['custom_layout_name'], 'U-Shape Modifikasi VIP')
        self.assertEqual(payload['layout_type_label'], 'U-Shape Modifikasi VIP')
        self.assertIn('U-Shape Modifikasi VIP', payload['message'])

        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.layout_type, Classroom.LAYOUT_CUSTOM)
        self.assertEqual(self.classroom.custom_layout_name, 'U-Shape Modifikasi VIP')
        self.assertEqual(self.classroom.layout_display_name, 'U-Shape Modifikasi VIP')

        # Nama pola hasil rename tampil di halaman designer, daftar, dashboard, dan jadwal (effective_layout_label)
        today = timezone.localdate()
        usage = ClassroomUsage.objects.create(
            classroom=self.classroom,
            usage_mode=ClassroomUsage.MODE_CUSTOM,
            training_name='Diklat Pengujian Pola Custom',
            start_date=today,
            end_date=today,
            created_by=self.admin_asrama,
        )
        self.assertEqual(usage.effective_layout_label, 'U-Shape Modifikasi VIP')

        res_designer = self.client.get(reverse('classroom_designer', args=[self.classroom.pk]))
        self.assertEqual(res_designer.status_code, 200)
        designer_html = res_designer.content.decode('utf-8')
        self.assertIn('U-Shape Modifikasi VIP', designer_html)
        self.assertIn('id="customLayoutNameInput"', designer_html)
        self.assertIn('data-preset-btn="custom"', designer_html)
        self.assertIn('NON_PARTICIPANT_KINDS', designer_html)
        self.assertIn('isParticipantItem', designer_html)

        self.assertContains(self.client.get(reverse('classroom_list')), 'U-Shape Modifikasi VIP')
        self.assertContains(self.client.get(reverse('classroom_dashboard')), 'U-Shape Modifikasi VIP')

        # 3. Simpan custom dengan nama kosong -> fallback ke 'Custom (Kustom)'
        res_blank_custom = self.client.post(
            reverse('api_classroom_layout_save', args=[self.classroom.pk]),
            data=json.dumps({
                'layout_type': 'custom',
                'custom_layout_name': '   ',
                'layout_config': custom_cfg,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_blank_custom.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.custom_layout_name, '')
        self.assertEqual(self.classroom.layout_display_name, 'Custom (Kustom)')

        # 4. Posisi meja peserta berubah tetapi pengguna memilih kembali pola tersedia ('groups') lalu klik Simpan Denah
        res_choose_existing = self.client.post(
            reverse('api_classroom_layout_save', args=[self.classroom.pk]),
            data=json.dumps({
                'layout_type': 'groups',
                'custom_layout_name': 'Ignored Because Preset Chosen',
                'layout_config': custom_cfg,
            }),
            content_type='application/json',
        )
        self.assertEqual(res_choose_existing.status_code, 200)
        self.classroom.refresh_from_db()
        self.assertEqual(self.classroom.layout_type, Classroom.LAYOUT_GROUPS)
        self.assertEqual(self.classroom.custom_layout_name, '')
        self.assertEqual(self.classroom.layout_display_name, 'Groups (Kelompok / Cluster)')
        saved_desk = next(i for i in self.classroom.layout_config['items'] if i['id'] == first_desk['id'])
        self.assertEqual((saved_desk['x'], saved_desk['y']), (210, 220))

    def test_super_admin_hide_unhide_add_classroom_banner_button(self):
        """Super Admin dapat hide/unhide tombol Tambah Kelas di baner Daftar Ruang Kelas; saat di-hide hanya Super Admin yang melihatnya dan role lain tidak melihatnya."""
        # 1. Default (unhide): Super Admin melihat Tambah Kelas + tombol Hide; Admin Asrama melihat Tambah Kelas tanpa Hide/Unhide
        self.client.force_login(self.super_admin)
        res_sa_init = self.client.get(reverse('classroom_list'))
        self.assertEqual(res_sa_init.status_code, 200)
        sa_html = res_sa_init.content.decode('utf-8')
        self.assertIn('id="btnAddClassroomBanner"', sa_html)
        self.assertIn('id="btnHideAddClassroomBanner"', sa_html)
        self.assertIn('id="btnUnhideAddClassroomBanner"', sa_html)

        self.client.force_login(self.admin_asrama)
        res_asrama_init = self.client.get(reverse('classroom_list'))
        self.assertEqual(res_asrama_init.status_code, 200)
        asrama_html = res_asrama_init.content.decode('utf-8')
        self.assertIn('id="btnAddClassroomBanner"', asrama_html)
        self.assertNotIn('id="btnHideAddClassroomBanner"', asrama_html)
        self.assertNotIn('id="btnUnhideAddClassroomBanner"', asrama_html)

        # 2. Role selain Super Admin ditolak (403) saat mencoba memanggil API hide/unhide
        for non_sa in (self.admin_asrama, self.pj_kelas, self.petugas, self.to_user, self.viewer):
            self.client.force_login(non_sa)
            res_forbid = self.client.post(
                reverse('api_classroom_toggle_add_button'),
                data=json.dumps({'visible': False}),
                content_type='application/json',
            )
            self.assertEqual(res_forbid.status_code, 403)

        # 3. Super Admin melakukan HIDE tombol Tambah Kelas
        self.client.force_login(self.super_admin)
        res_hide = self.client.post(
            reverse('api_classroom_toggle_add_button'),
            data=json.dumps({'visible': False}),
            content_type='application/json',
        )
        self.assertEqual(res_hide.status_code, 200)
        self.assertFalse(res_hide.json()['show_add_classroom_button'])
        self.assertFalse(ClassroomSetting.get_setting().show_add_classroom_button)

        # Saat di-hide: Super Admin TETAP melihat tombol Tambah Kelas & tombol Unhide, serta tetap bisa menambah kelas
        res_sa_hidden = self.client.get(reverse('classroom_list'))
        sa_hidden_html = res_sa_hidden.content.decode('utf-8')
        self.assertIn('id="btnAddClassroomBanner"', sa_hidden_html)
        self.assertIn('id="btnUnhideAddClassroomBanner"', sa_hidden_html)
        self.assertTrue(res_sa_hidden.context['show_add_classroom_button_for_user'])

        res_sa_create = self.client.post(
            reverse('api_classroom_create'),
            data=json.dumps({'name': 'Kelas Khusus Super Admin', 'capacity': 25}),
            content_type='application/json',
        )
        self.assertEqual(res_sa_create.status_code, 201)

        # Saat di-hide: Admin Asrama dan Petugas (bahkan dengan izin RBAC add) TIDAK melihat tombol Tambah Kelas & ditolak menambah kelas
        ActionPermission.objects.create(role='Petugas', menu_key='classroom_manage', action='add', allowed=True)
        ActionPermission.objects.create(role='Petugas', menu_key='tbl_classroom_list', action='add', allowed=True)
        for other_user in (self.admin_asrama, self.petugas, self.pj_kelas, self.to_user, self.viewer):
            self.client.force_login(other_user)
            res_other = self.client.get(reverse('classroom_list'))
            self.assertEqual(res_other.status_code, 200)
            other_html = res_other.content.decode('utf-8')
            self.assertFalse(res_other.context['show_add_classroom_button_for_user'])
            self.assertNotIn('id="btnAddClassroomBanner"', other_html)
            self.assertNotIn('id="btnHideAddClassroomBanner"', other_html)
            self.assertNotIn('id="btnUnhideAddClassroomBanner"', other_html)

            res_create_blocked = self.client.post(
                reverse('api_classroom_create'),
                data=json.dumps({'name': f'Kelas Diblokir {other_user.username}', 'capacity': 20}),
                content_type='application/json',
            )
            self.assertEqual(res_create_blocked.status_code, 403)

        # 4. Super Admin melakukan UNHIDE -> Admin Asrama kembali melihat tombol Tambah Kelas dan bisa menambah kelas
        self.client.force_login(self.super_admin)
        res_unhide = self.client.post(
            reverse('api_classroom_toggle_add_button'),
            data=json.dumps({'visible': True}),
            content_type='application/json',
        )
        self.assertEqual(res_unhide.status_code, 200)
        self.assertTrue(res_unhide.json()['show_add_classroom_button'])
        self.assertTrue(ClassroomSetting.get_setting().show_add_classroom_button)

        self.client.force_login(self.admin_asrama)
        res_asrama_restored = self.client.get(reverse('classroom_list'))
        self.assertTrue(res_asrama_restored.context['show_add_classroom_button_for_user'])
        self.assertIn('id="btnAddClassroomBanner"', res_asrama_restored.content.decode('utf-8'))

        res_asrama_create = self.client.post(
            reverse('api_classroom_create'),
            data=json.dumps({'name': 'Kelas Setelah Unhide', 'capacity': 30}),
            content_type='application/json',
        )
        self.assertEqual(res_asrama_create.status_code, 201)

    def test_classroom_sidebar_active_menu_only_highlights_current_page(self):
        """Menu Dashboard Ruang Kelas tidak boleh tetap aktif saat membuka submenu Classroom lain."""
        self.client.force_login(self.super_admin)

        url_cases = [
            (reverse('classroom_dashboard'), reverse('classroom_dashboard')),
            (reverse('classroom_list'), reverse('classroom_list')),
            (reverse('classroom_designer', args=[self.classroom.pk]), reverse('classroom_list')),
            (reverse('classroom_schedule'), reverse('classroom_schedule')),
            (reverse('classroom_analytics'), reverse('classroom_analytics')),
        ]
        dashboard_href = f'href="{reverse("classroom_dashboard")}"'

        for page_url, expected_active_href in url_cases:
            res = self.client.get(page_url)
            self.assertEqual(res.status_code, 200)
            html = res.content.decode('utf-8')
            self.assertIn(f'{dashboard_href} data-exact-match="true"', html)

            # Ambil tag <a> untuk masing-masing menu Classroom
            for menu_href in (
                reverse('classroom_dashboard'),
                reverse('classroom_list'),
                reverse('classroom_schedule'),
                reverse('classroom_analytics'),
            ):
                marker = f'href="{menu_href}"'
                self.assertIn(marker, html)
                anchor_open = html.split(marker, 1)[1].split('>', 1)[0]
                if menu_href == expected_active_href:
                    self.assertIn('data-nav-active="true"', anchor_open, f'{menu_href} harus aktif di {page_url}')
                else:
                    self.assertNotIn('data-nav-active="true"', anchor_open, f'{menu_href} tidak boleh aktif di {page_url}')
                    self.assertNotIn('bg-slate-800 text-white font-medium', anchor_open, f'{menu_href} tidak boleh tersorot di {page_url}')



