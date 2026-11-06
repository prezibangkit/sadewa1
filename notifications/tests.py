from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from django.conf import settings
from unittest.mock import patch
from datetime import date, timedelta
import json
import os

from .models import InAppNotification, NotificationSetting, NotificationLog
from .services import check_fonnte_device_status, send_whatsapp_detailed, get_fonnte_token
from bookings.models import BookingRequest, TOAssignment
from food.models import PaidFoodOrder, PaidFoodItem
from maintenance.models import DamageReport
from rooms.models import Building, Room, Bed

User = get_user_model()


class NotificationTriggerAndBellTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_notif',
            password='password123',
            role='Admin',
            status='active',
            phone_wa='081234567890',
            full_name='Admin Notifikasi'
        )
        self.petugas = User.objects.create_user(
            username='petugas_notif',
            password='password123',
            role='Petugas',
            status='active',
            phone_wa='081298765432',
            full_name='Petugas Jaga'
        )
        self.kitchen = User.objects.create_user(
            username='kitchen_notif',
            password='password123',
            role='Kitchen',
            status='active',
            phone_wa='081311112222',
            full_name='Kepala Dapur'
        )
        self.teknisi = User.objects.create_user(
            username='teknisi_notif',
            password='password123',
            role='Teknisi',
            status='active',
            phone_wa='081333334444',
            full_name='Teknisi Sarana'
        )

        self.building = Building.objects.create(name='Bisma', room_type='Standard', visible=True)
        self.room = Room.objects.create(building=self.building, number='101')
        self.bed_a = Bed.objects.create(room=self.room, code='A')
        self.bed_b = Bed.objects.create(room=self.room, code='B')

        self.client = Client()

    def test_1_booking_request_triggers_bell_and_wa(self):
        """
        Pemesanan kamar masuk otomatis membuat notifikasi lonceng (In-App)
        dan mengirimkan notifikasi WhatsApp ke staf dan pemohon.
        """
        initial_notif_count = InAppNotification.objects.count()
        initial_wa_count = NotificationLog.objects.count()

        check_in = timezone.localdate() + timezone.timedelta(days=1)
        check_out = timezone.localdate() + timezone.timedelta(days=3)

        booking = BookingRequest.objects.create(
            requester_name='Putra Bangkit W',
            requester_wa='081299998888',
            requester_nik='3201012345670001',
            institution_address='PT Aviasi Mandiri',
            rooms_requested=2,
            room_type_preference='Standard',
            check_in=check_in,
            check_out=check_out,
            status=BookingRequest.STATUS_MENUNGGU
        )

        # 1. Cek notifikasi lonceng terbuat
        notif = InAppNotification.objects.filter(category=InAppNotification.CATEGORY_BOOKING).first()
        self.assertIsNotNone(notif)
        self.assertIn('Putra Bangkit W', notif.title)
        self.assertIn(booking.code, notif.message)
        self.assertFalse(notif.is_read)

        # 2. Cek notifikasi WhatsApp tercatat di log
        wa_logs = NotificationLog.objects.filter(booking_code=booking.code)
        self.assertTrue(wa_logs.exists())

    def test_2_food_order_triggers_bell_and_wa(self):
        """
        Pesanan makanan masuk otomatis membuat notifikasi lonceng
        dan mengirimkan notifikasi WhatsApp ke tim dapur/kantin.
        """
        item = PaidFoodItem.objects.create(
            name='Nasi Goreng Spesial',
            price=25000,
            category='Makanan Berat',
            is_available=True
        )

        order = PaidFoodOrder.objects.create(
            buyer=self.petugas,
            buyer_name='Petugas Jaga',
            room_info='Kamar 101',
            total_price=25000,
            status=PaidFoodOrder.STATUS_MENUNGGU
        )

        notif = InAppNotification.objects.filter(category=InAppNotification.CATEGORY_FOOD).first()
        self.assertIsNotNone(notif)
        self.assertIn(order.order_code, notif.title)
        self.assertIn('Petugas Jaga', notif.message)

        wa_logs = NotificationLog.objects.filter(booking_code=order.order_code)
        self.assertTrue(wa_logs.exists())

    def test_3_damage_report_triggers_bell_and_wa(self):
        """
        Laporan kerusakan fasilitas masuk otomatis membuat notifikasi lonceng
        dan mengirimkan notifikasi WhatsApp ke tim teknisi/pemeliharaan.
        """
        report = DamageReport.objects.create(
            room=self.room,
            reporter=self.petugas,
            reporter_name='Petugas Jaga',
            description='AC kamar bocor dan tidak dingin.'
        )

        notif = InAppNotification.objects.filter(category=InAppNotification.CATEGORY_DAMAGE).first()
        self.assertIsNotNone(notif)
        self.assertIn(report.code, notif.title)
        self.assertIn(self.room.key, notif.message)

        wa_logs = NotificationLog.objects.filter(booking_code=report.code)
        self.assertTrue(wa_logs.exists())

    def test_4_unread_api_and_mark_read(self):
        """
        API /api/notifications/unread/ mengembalikan jumlah unread yang akurat,
        dan /api/notifications/mark-read/ dapat menandai dibaca.
        """
        InAppNotification.objects.create(
            title='Test Notif 1',
            message='Pesan 1',
            category='booking',
            target_role='Admin,Petugas'
        )
        InAppNotification.objects.create(
            title='Test Notif 2',
            message='Pesan 2',
            category='food',
            target_role='Admin,Kitchen'
        )

        self.client.login(username='admin_notif', password='password123')

        # Cek API unread
        url_unread = reverse('api_notifications_unread')
        res = self.client.get(url_unread)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data['unread_count'], 2)
        self.assertEqual(len(data['notifications']), 2)

        # Tandai satu dibaca
        first_id = data['notifications'][0]['id']
        url_mark = reverse('api_notifications_mark_read')
        res_mark = self.client.post(url_mark, json.dumps({'id': first_id}), content_type='application/json')
        self.assertEqual(res_mark.status_code, 200)
        self.assertEqual(res_mark.json()['unread_count'], 1)

        # Tandai semua dibaca
        res_all = self.client.post(url_mark, json.dumps({'all': True}), content_type='application/json')
        self.assertEqual(res_all.status_code, 200)
        self.assertEqual(res_all.json()['unread_count'], 0)

    def test_5_notification_settings_admin(self):
        """
        Halaman pengaturan notifikasi dapat diakses oleh Admin untuk mengatur nomor target WA.
        """
        self.client.login(username='admin_notif', password='password123')
        url_settings = reverse('notification_settings')

        # GET halaman
        res = self.client.get(url_settings)
        self.assertEqual(res.status_code, 200)
        self.assertContains(res, 'Konfigurasi Token Fonnte &amp; Target Nomor WhatsApp')

        # Simpan pengaturan
        res_post = self.client.post(url_settings, {
            'action': 'save_settings',
            'wa_target_booking': '081200001111, 081200002222',
            'wa_target_food': '081300003333',
            'wa_target_damage': '081400004444',
            'send_wa_booking': '1',
            'send_wa_food': '1',
            'send_wa_damage': '1',
            'sound_enabled': '1',
        }, follow=True)
        self.assertEqual(res_post.status_code, 200)

        setting = NotificationSetting.get_settings()
        self.assertEqual(setting.wa_target_booking, '081200001111, 081200002222')
        self.assertEqual(setting.wa_target_food, '081300003333')
        self.assertEqual(setting.wa_target_damage, '081400004444')
        self.assertTrue(setting.sound_enabled)

    def test_6_fonnte_device_status_and_detailed_send(self):
        """
        Memastikan diagnostik status perangkat Fonnte dan penanganan error
        seperti 'request invalid on disconnected device' ditangani dan dicatat dengan benar.
        """
        # Test 1: Device status connect
        with patch('requests.post') as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = {
                'status': True,
                'device_status': 'connect',
                'device': '6285336696731',
                'quota': '999',
                'name': 'operator'
            }
            status_res = check_fonnte_device_status(token='mock_token_123')
            self.assertTrue(status_res['status'])
            self.assertEqual(status_res['device_status'], 'connect')
            self.assertEqual(status_res['device'], '6285336696731')

        # Test 2: Disconnected device send returns False and records exact status
        with patch('requests.post') as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.text = '{"status": false, "reason": "request invalid on disconnected device"}'
            mock_post.return_value.json.return_value = {
                'status': False,
                'reason': 'request invalid on disconnected device'
            }
            success, user_msg = send_whatsapp_detailed('081299990000', 'Uji coba pesan', 'TEST-001')
            self.assertFalse(success)
            self.assertIn('DISCONNECTED', user_msg)
            
            log = NotificationLog.objects.filter(booking_code='TEST-001').last()
            self.assertIsNotNone(log)
            self.assertEqual(log.status, 'Failed: Device Disconnected')

        # Test 3: Success send returns True and records Sent status
        with patch('requests.post') as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.text = '{"status": true, "target": ["081299990000"]}'
            mock_post.return_value.json.return_value = {
                'status': True,
                'target': ['081299990000']
            }
            success, user_msg = send_whatsapp_detailed('081299990000', 'Uji coba sukses', 'TEST-002')
            self.assertTrue(success)
            self.assertIn('terkirim', user_msg.lower())
            
            log = NotificationLog.objects.filter(booking_code='TEST-002').last()
            self.assertIsNotNone(log)
            self.assertEqual(log.status, 'Sent')

    def test_7_settings_view_updates_token_and_test_dispatch(self):
        """
        Pengaturan dapat menyimpan fonnte_token dan mengeksekusi test WA dengan diagnostik.
        """
        self.client.login(username='admin_notif', password='password123')
        url_settings = reverse('notification_settings')

        # Simpan pengaturan dengan fonnte_token kustom
        res_save = self.client.post(url_settings, {
            'action': 'save_settings',
            'fonnte_token': 'custom_token_xyz',
            'wa_target_booking': '081234567890',
            'wa_target_food': '',
            'wa_target_damage': '',
            'sound_enabled': '1',
        }, follow=True)
        self.assertEqual(res_save.status_code, 200)

        setting = NotificationSetting.get_settings()
        self.assertEqual(setting.fonnte_token, 'custom_token_xyz')
        self.assertEqual(get_fonnte_token(), 'custom_token_xyz')

        # Test WA via form
        with patch('requests.post') as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.text = '{"status": true, "target": ["081299998888"]}'
            mock_post.return_value.json.return_value = {'status': True, 'target': ['081299998888']}

            res_test = self.client.post(url_settings, {
                'action': 'test_wa',
                'test_number': '081299998888',
                'test_category': 'booking'
            }, follow=True)
            self.assertEqual(res_test.status_code, 200)
            self.assertContains(res_test, 'Pesan uji coba WhatsApp berhasil dikirim')

    def test_8_notification_bell_audio_file_exists(self):
        """
        Memastikan file audio lonceng /static/audio/notification_bell.mp3 telah terpasang.
        """
        audio_path = os.path.join(settings.BASE_DIR, 'static', 'audio', 'notification_bell.mp3')
        self.assertTrue(os.path.exists(audio_path), f"File audio lonceng tidak ditemukan di {audio_path}")
        self.assertGreater(os.path.getsize(audio_path), 10000, "Ukuran file audio terlalu kecil")

    def test_9_notification_target_url_and_open_redirect(self):
        """
        Memastikan tautan halaman terkait (get_target_url) valid untuk setiap kategori
        dan endpoint /notifications/<id>/buka/ menandai dibaca serta me-redirect dengan benar.
        """
        self.client.login(username='admin_notif', password='password123')

        # 1. Notifikasi Kamar (termasuk penanganan tautan lama /bookings/to-shared/)
        notif_booking = InAppNotification.objects.create(
            title='Pemesanan Baru',
            message='Ada pemesanan kamar baru',
            category='booking',
            link_url='/bookings/to-shared/'
        )
        self.assertEqual(notif_booking.get_target_url(), reverse('booking_list'))

        url_open = reverse('notification_open', args=[notif_booking.id])
        res = self.client.get(url_open)
        self.assertEqual(res.status_code, 302)
        self.assertEqual(res.url, reverse('booking_list'))

        notif_booking.refresh_from_db()
        self.assertTrue(notif_booking.is_read)

        # 2. Notifikasi Makanan
        notif_food = InAppNotification.objects.create(
            title='Pesanan Baru',
            message='Ada pesanan makanan baru',
            category='food',
            link_url='/food/paid-orders/'
        )
        self.assertEqual(notif_food.get_target_url(), reverse('paid_food_orders'))
        res_food = self.client.get(reverse('notification_open', args=[notif_food.id]))
        self.assertEqual(res_food.status_code, 302)
        self.assertEqual(res_food.url, reverse('paid_food_orders'))

        # 3. Notifikasi Kerusakan
        notif_damage = InAppNotification.objects.create(
            title='Laporan Baru',
            message='Ada laporan kerusakan',
            category='damage',
            link_url='/maintenance/repairs/'
        )
        self.assertEqual(notif_damage.get_target_url(), reverse('repair_status'))
        res_damage = self.client.get(reverse('notification_open', args=[notif_damage.id]))
        self.assertEqual(res_damage.status_code, 302)
        self.assertEqual(res_damage.url, reverse('repair_status'))

        # 4. Halaman Riwayat Notifikasi Render Tombol Buka Halaman Terkait
        res_history = self.client.get(reverse('notification_history'))
        self.assertEqual(res_history.status_code, 200)
        self.assertContains(res_history, 'Buka Halaman Terkait')
        self.assertContains(res_history, f'/notifications/{notif_booking.id}/buka/')

    def test_10_booking_request_dispatches_to_wa_group(self):
        """
        Pemesanan kamar masuk otomatis mengirim notifikasi WhatsApp ke WA Grup
        sesuai konfigurasi target wa_group_booking.
        """
        setting = NotificationSetting.get_settings()
        setting.wa_group_booking = '120363024848382348@g.us'
        setting.send_wa_group_booking = True
        setting.save()

        check_in = timezone.localdate() + timezone.timedelta(days=2)
        check_out = timezone.localdate() + timezone.timedelta(days=5)

        with patch('notifications.services.send_whatsapp_detailed') as mock_send:
            mock_send.return_value = (True, 'Sent')

            booking = BookingRequest.objects.create(
                requester_name='Ahmad Fauzi',
                requester_wa='081288887777',
                requester_nik='3201019999990002',
                institution_address='Ditjen Perhubungan Udara',
                rooms_requested=1,
                room_type_preference='Standard',
                check_in=check_in,
                check_out=check_out,
                status=BookingRequest.STATUS_MENUNGGU
            )

            # Cek bahwa send_whatsapp_detailed dipanggil dengan target ID grup WhatsApp
            called_targets = [call.args[0] for call in mock_send.call_args_list]
            self.assertIn('120363024848382348@g.us', called_targets)

            # Pastikan isi pesan ke grup memuat informasi pemesanan
            group_call = [call for call in mock_send.call_args_list if call.args[0] == '120363024848382348@g.us'][0]
            group_msg = group_call.args[1]
            self.assertIn('NOTIFIKASI GRUP SADEWA: PEMESANAN KAMAR BARU', group_msg)
            self.assertIn(booking.code, group_msg)
            self.assertIn('Ahmad Fauzi', group_msg)

    def test_11_damage_report_dispatches_to_wa_group(self):
        """
        Laporan kerusakan fasilitas masuk otomatis mengirim notifikasi WhatsApp ke WA Grup
        sesuai konfigurasi target wa_group_damage.
        """
        setting = NotificationSetting.get_settings()
        setting.wa_group_damage = '120363098765432100@g.us'
        setting.send_wa_group_damage = True
        setting.save()

        with patch('notifications.services.send_whatsapp_detailed') as mock_send:
            mock_send.return_value = (True, 'Sent')

            report = DamageReport.objects.create(
                room=self.room,
                reporter=self.petugas,
                reporter_name='Petugas Jaga',
                description='Kran air wastafel patah dan bocor deras.'
            )

            called_targets = [call.args[0] for call in mock_send.call_args_list]
            self.assertIn('120363098765432100@g.us', called_targets)

            group_call = [call for call in mock_send.call_args_list if call.args[0] == '120363098765432100@g.us'][0]
            group_msg = group_call.args[1]
            self.assertIn('NOTIFIKASI GRUP SADEWA: LAPORAN KERUSAKAN FASILITAS', group_msg)
            self.assertIn(report.code, group_msg)
            self.assertIn(self.room.key, group_msg)

    def test_12_fetch_fonnte_groups_api_and_sanitization(self):
        """
        Endpoint API /api/notifications/fonnte-groups/ mengembalikan daftar grup WhatsApp
        dari Fonnte, dan clean_target_destination mempertahankan Group ID.
        """
        from notifications.services import clean_target_destination, fetch_fonnte_whatsapp_groups

        # Cek sanitasi: jangan hapus @g.us
        self.assertEqual(clean_target_destination(' 120363024848382348@g.us '), '120363024848382348@g.us')
        self.assertEqual(clean_target_destination('0812-3456-7890'), '081234567890')
        self.assertEqual(clean_target_destination('+62812-3456-7890'), '6281234567890')

        self.client.login(username='admin_notif', password='password123')
        url_groups = reverse('api_notifications_fonnte_groups')

        with patch('requests.post') as mock_post:
            mock_post.return_value.status_code = 200
            mock_post.return_value.json.return_value = {
                'status': True,
                'data': [
                    {'id': '120363011111111111@g.us', 'name': 'Grup Reservasi BP3'},
                    {'id': '120363022222222222@g.us', 'name': 'Grup Teknisi Sarana'}
                ]
            }

            res = self.client.get(url_groups)
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertTrue(data['status'])
            self.assertEqual(len(data['groups']), 2)
            self.assertEqual(data['groups'][0]['id'], '120363011111111111@g.us')
            self.assertEqual(data['groups'][0]['name'], 'Grup Reservasi BP3')

    def test_13_save_settings_with_groups(self):
        """
        Admin dapat menyimpan target WA Grup untuk pemesanan kamar dan laporan kerusakan.
        """
        self.client.login(username='admin_notif', password='password123')
        url_settings = reverse('notification_settings')

        res = self.client.post(url_settings, {
            'action': 'save_settings',
            'fonnte_token': 'my_token_abc',
            'wa_target_booking': '081234567890',
            'wa_target_damage': '081298765432',
            'wa_target_food': '',
            'wa_group_booking': '120363099999999999@g.us',
            'wa_group_damage': '120363088888888888@g.us',
            'wa_group_food': '',
            'send_wa_booking': '1',
            'send_wa_damage': '1',
            'send_wa_group_booking': '1',
            'send_wa_group_damage': '1',
            'sound_enabled': '1',
        }, follow=True)
        self.assertEqual(res_post_status := res.status_code, 200)

        setting = NotificationSetting.get_settings()
        self.assertEqual(setting.wa_group_booking, '120363099999999999@g.us')
        self.assertEqual(setting.wa_group_damage, '120363088888888888@g.us')
        self.assertTrue(setting.send_wa_group_booking)
        self.assertTrue(setting.send_wa_group_damage)

    def test_14_service_worker_and_manifest_views(self):
        """
        Memastikan endpoint /sw.js dan /manifest.json dapat diakses dengan header yang sesuai
        untuk integrasi Desktop Notification dan PWA.
        """
        res_sw = self.client.get(reverse('service_worker'))
        self.assertEqual(res_sw.status_code, 200)
        self.assertIn('javascript', res_sw['Content-Type'])
        self.assertEqual(res_sw['Service-Worker-Allowed'], '/')

        res_mf = self.client.get(reverse('manifest'))
        self.assertEqual(res_mf.status_code, 200)
        self.assertIn('json', res_mf['Content-Type'])

    def test_15_desktop_notifier_command(self):
        """
        Memastikan command run_desktop_notifier --test dapat dijalankan tanpa error.
        """
        from django.core.management import call_command
        from io import StringIO
        out = StringIO()
        call_command('run_desktop_notifier', test=True, stdout=out)
        output = out.getvalue()
        self.assertIn('UJI COBA', output)
        self.assertIn('Berhasil diputar', output)

    def test_16_to_quota_request_and_tambah_kuota_triggers_bell_and_wa(self):
        """
        Request kuota kamar baru dan penambahan kuota (tambah kuota) dari TO
        otomatis memicu notifikasi Lonceng (In-App) dan pesan WhatsApp (ke staf & grup).
        """
        setting = NotificationSetting.get_settings()
        setting.wa_group_booking = '120363099999999999@g.us'
        setting.send_wa_group_booking = True
        setting.send_wa_booking = True
        setting.save()

        # TO User
        to_user = User.objects.create_user(
            username='to_officer',
            password='password123',
            role='to',
            phone_wa='081234567890'
        )

        check_in = timezone.localdate() + timezone.timedelta(days=2)
        check_out = timezone.localdate() + timezone.timedelta(days=5)

        # 1. Request Kuota Kamar TO Baru
        to_req1 = TOAssignment.objects.create(
            to_user=to_user,
            training_name='Diklat FOO Angkatan I',
            rooms_requested=3,
            room_type_preference='Standard',
            check_in=check_in,
            check_out=check_out,
            fill_mode='Sharing Room',
            gender_split='Sesama Jenis',
            note='Mohon gedung dekat kelas',
        )

        # Cek Notifikasi Lonceng (In-App) untuk Request Baru
        notif1 = InAppNotification.objects.filter(category=InAppNotification.CATEGORY_BOOKING).order_by('-created_at').first()
        self.assertIsNotNone(notif1)
        self.assertIn('Request Kuota Kamar TO Baru', notif1.title)
        self.assertIn('Diklat FOO Angkatan I', notif1.title)
        self.assertIn('3 kamar', notif1.message)
        self.assertIn(to_req1.code, notif1.message)
        self.assertEqual(notif1.link_url, '/pemesanan/diklat-to/')

        # Cek Notifikasi WhatsApp
        wa_logs1 = NotificationLog.objects.filter(booking_code=to_req1.code)
        self.assertTrue(wa_logs1.exists())
        staff_log1 = wa_logs1.filter(message__contains='REQUEST KUOTA KAMAR DIKLAT (TO)').first()
        self.assertIsNotNone(staff_log1)
        self.assertIn('Diklat FOO Angkatan I', staff_log1.message)

        # 2. Penambahan Kuota (Tambah Kuota) untuk Diklat & Periode yang Sama
        to_req2 = TOAssignment.objects.create(
            to_user=to_user,
            training_name='Diklat FOO Angkatan I',
            rooms_requested=2,
            room_type_preference='Standard',
            check_in=check_in,
            check_out=check_out,
            fill_mode='Sharing Room',
            gender_split='Sesama Jenis',
            note='Tambah kuota peserta tambahan',
        )

        # Cek Notifikasi Lonceng (In-App) untuk Penambahan Kuota
        notif2 = InAppNotification.objects.filter(category=InAppNotification.CATEGORY_BOOKING).order_by('-created_at').first()
        self.assertIsNotNone(notif2)
        self.assertIn('Penambahan Kuota Kamar TO', notif2.title)
        self.assertIn('Diklat FOO Angkatan I', notif2.title)
        self.assertIn('+2 kamar', notif2.message)
        self.assertIn(to_req2.code, notif2.message)

        # Cek Notifikasi WhatsApp untuk Penambahan Kuota
        wa_logs2 = NotificationLog.objects.filter(booking_code=to_req2.code)
        self.assertTrue(wa_logs2.exists())
        tambah_log = wa_logs2.filter(message__contains='PENAMBAHAN KUOTA KAMAR').first()
        self.assertIsNotNone(tambah_log)
        self.assertIn('+2 Kamar', tambah_log.message)

    def test_to_role_notification_bell_isolation_and_confirmation(self):
        """
        Pengujian Notifikasi Lonceng Role TO:
        1. Role TO hanya bisa menerima dan melihat notifikasi yang berhubungan dengan TO
           sesuai akun TO masing-masing (recipient=user).
        2. Role TO tidak melihat notifikasi broadcast peran lain (kerusakan, makanan, pesanan publik).
        3. Role TO 1 tidak melihat notifikasi milik Role TO 2.
        4. Saat Admin mengonfirmasi pesanan kamar / request kuota TO, TO terkait
           mendapatkan notifikasi lonceng dengan rincian kamar yang dialokasikan.
        """
        User = get_user_model()
        to_user1 = User.objects.create_user(
            username='to_budi', password='password123', role='to', full_name='Putra Bangkit W'
        )
        to_user2 = User.objects.create_user(
            username='to_siti', password='password123', role='to', full_name='Siti Rahma'
        )

        # 1. Buat request kuota oleh to_user1
        to_req = TOAssignment.objects.create(
            to_user=to_user1,
            training_name='Diklat Penerbang Angkatan 10',
            rooms_requested=1,
            room_type_preference='Standard',
            check_in=date.today(),
            check_out=date.today() + timedelta(days=3),
            fill_mode='Sharing Room',
            gender_split='Sesama Jenis'
        )

        # 2. Buat notifikasi broadcast umum (kerusakan, pesanan makanan, booking tamu umum)
        InAppNotification.objects.create(
            title='Laporan Kerusakan AC',
            message='AC Rusak di Kamar 102',
            category=InAppNotification.CATEGORY_DAMAGE,
            target_role='Teknisi,Admin,Petugas'
        )
        InAppNotification.objects.create(
            title='Pesanan Makanan Nasi Goreng',
            message='Pesanan baru dari tamu',
            category=InAppNotification.CATEGORY_FOOD,
            target_role='Kitchen,Penjual,Admin'
        )
        InAppNotification.objects.create(
            title='Pemesanan Kamar Tamu Luar',
            message='Pemesanan kamar dari tamu umum',
            category=InAppNotification.CATEGORY_BOOKING,
            target_role='Admin,Petugas'
        )

        # Sebelum dikonfirmasi admin, to_user1 dan to_user2 tidak melihat notifikasi broadcast di lonceng
        self.client.login(username='to_budi', password='password123')
        res_to1 = self.client.get(reverse('api_notifications_unread'))
        self.assertEqual(res_to1.status_code, 200)
        self.assertEqual(res_to1.json()['unread_count'], 0)

        self.client.login(username='to_siti', password='password123')
        res_to2 = self.client.get(reverse('api_notifications_unread'))
        self.assertEqual(res_to2.status_code, 200)
        self.assertEqual(res_to2.json()['unread_count'], 0)

        # 3. Admin mengonfirmasi pesanan kuota kamar to_user1
        self.client.login(username='admin_notif', password='password123')
        res_confirm = self.client.post(
            f'/api/bookings/to-requests/{to_req.id}/confirm/',
            {'room_ids': [self.room.id]},
            content_type='application/json'
        )
        self.assertEqual(res_confirm.status_code, 200)

        # 4. to_user1 login -> mendapat notifikasi lonceng masuk!
        self.client.login(username='to_budi', password='password123')
        res_to1_after = self.client.get(reverse('api_notifications_unread'))
        self.assertEqual(res_to1_after.status_code, 200)
        data_to1 = res_to1_after.json()
        self.assertEqual(data_to1['unread_count'], 1)
        self.assertIn('Pesanan Kamar Diklat Dikonfirmasi', data_to1['notifications'][0]['title'])
        self.assertIn('Diklat Penerbang Angkatan 10', data_to1['notifications'][0]['title'])
        self.assertIn(self.room.key, data_to1['notifications'][0]['message'])

        # 5. to_user2 login -> ISOLASI: tidak melihat notifikasi milik to_user1!
        self.client.login(username='to_siti', password='password123')
        res_to2_after = self.client.get(reverse('api_notifications_unread'))
        self.assertEqual(res_to2_after.status_code, 200)
        self.assertEqual(res_to2_after.json()['unread_count'], 0)


class NotificationDeletionTest(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username='admin_del',
            password='password123',
            role='Admin',
            status='active'
        )
        self.petugas = User.objects.create_user(
            username='petugas_del',
            password='password123',
            role='Petugas',
            status='active'
        )
        self.notif1 = InAppNotification.objects.create(
            title='Notifikasi Satu',
            message='Pesan Notifikasi Satu',
            category=InAppNotification.CATEGORY_BOOKING,
            target_role='Admin,Petugas'
        )
        self.notif2 = InAppNotification.objects.create(
            title='Notifikasi Dua',
            message='Pesan Notifikasi Dua',
            category=InAppNotification.CATEGORY_FOOD,
            target_role='Admin,Kitchen'
        )
        self.notif3 = InAppNotification.objects.create(
            title='Notifikasi Tiga',
            message='Pesan Notifikasi Tiga',
            category=InAppNotification.CATEGORY_DAMAGE,
            target_role='Admin,Teknisi'
        )

    def test_notification_history_view_can_delete_flag(self):
        self.client.login(username='admin_del', password='password123')
        res = self.client.get(reverse('notification_history'))
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.context['can_delete'])
        self.assertContains(res, 'Hapus Semua')
        self.assertContains(res, 'btnDeleteSelectedNotif')

        self.client.login(username='petugas_del', password='password123')
        res = self.client.get(reverse('notification_history'))
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.context['can_delete'])
        self.assertNotContains(res, 'btnDeleteSelectedNotif')

    def test_admin_delete_single_notification_via_delete_view(self):
        self.client.login(username='admin_del', password='password123')
        res = self.client.post(reverse('notification_delete'), {'id': self.notif1.id})
        self.assertEqual(res.status_code, 302)
        self.assertFalse(InAppNotification.objects.filter(id=self.notif1.id).exists())
        self.assertTrue(InAppNotification.objects.filter(id=self.notif2.id).exists())

    def test_admin_delete_selected_notifications_via_json(self):
        self.client.login(username='admin_del', password='password123')
        res = self.client.post(
            reverse('notification_delete'),
            json.dumps({'ids': [self.notif1.id, self.notif2.id]}),
            content_type='application/json'
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data['success'])
        self.assertEqual(data['deleted_count'], 2)
        self.assertFalse(InAppNotification.objects.filter(id=self.notif1.id).exists())
        self.assertFalse(InAppNotification.objects.filter(id=self.notif2.id).exists())
        self.assertTrue(InAppNotification.objects.filter(id=self.notif3.id).exists())

    def test_admin_delete_all_notifications(self):
        self.client.login(username='admin_del', password='password123')
        res = self.client.post(
            reverse('notification_delete'),
            {'all': 'true'}
        )
        self.assertEqual(res.status_code, 302)
        self.assertEqual(InAppNotification.objects.count(), 0)

    def test_non_admin_cannot_delete(self):
        self.client.login(username='petugas_del', password='password123')
        res_json = self.client.post(
            reverse('notification_delete'),
            json.dumps({'id': self.notif1.id}),
            content_type='application/json'
        )
        self.assertEqual(res_json.status_code, 403)
        self.assertTrue(InAppNotification.objects.filter(id=self.notif1.id).exists())

        res_form = self.client.post(
            reverse('notification_delete'),
            {'all': 'true'}
        )
        self.assertEqual(res_form.status_code, 302)
        self.assertTrue(InAppNotification.objects.filter(id=self.notif1.id).exists())
        self.assertEqual(InAppNotification.objects.count(), 3)

    def test_admin_delete_bulk_form_post(self):
        self.client.login(username='admin_del', password='password123')
        res = self.client.post(
            reverse('notification_delete'),
            {'ids': [self.notif1.id, self.notif2.id], 'action': 'delete_selected'}
        )
        self.assertEqual(res.status_code, 302)
        self.assertFalse(InAppNotification.objects.filter(id=self.notif1.id).exists())
        self.assertFalse(InAppNotification.objects.filter(id=self.notif2.id).exists())
        self.assertTrue(InAppNotification.objects.filter(id=self.notif3.id).exists())
