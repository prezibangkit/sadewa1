import re
import sys
import time
import threading
import requests
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.utils import timezone
from .models import NotificationLog, NotificationSetting, InAppNotification

_fonnte_device_cache = {}
_FONNTE_DEVICE_CACHE_TTL = 60.0


def clear_fonnte_device_cache():
    _fonnte_device_cache.clear()


def clean_target_destination(target):
    """
    Membersihkan format tujuan WhatsApp (nomor telepon personal maupun Group ID WhatsApp).
    - Format Group ID: string mengandung '@g.us' atau '@' dipertahankan format aslinya.
    - Format personal: dibersihkan menjadi digit numerik standar.
    """
    if not target:
        return ''
    t = str(target).strip()
    if '@g.us' in t or '@' in t:
        return t
    cleaned = re.sub(r'[^0-9+]', '', t)
    if cleaned.startswith('+'):
        cleaned = cleaned[1:]
    return cleaned


def clean_phone_number(phone):
    """
    Membersihkan format nomor telepon/WhatsApp menjadi digit angka atau Group ID WhatsApp.
    Mendukung format '0812-3456-7890' -> '081234567890' maupun '1203630xxxxxxxx@g.us'.
    """
    return clean_target_destination(phone)


def parse_target_list(raw_targets):
    """
    Memecah string target (bisa dipisah koma, titik koma, spasi, atau baris baru)
    menjadi list target bersih tanpa duplikasi.
    """
    if not raw_targets:
        return []
    targets = []
    items = re.split(r'[,;\n\r\t]+', str(raw_targets).strip())
    for item in items:
        cleaned = clean_target_destination(item)
        if cleaned and cleaned not in targets:
            targets.append(cleaned)
    return targets


def get_fonnte_token():
    """
    Mengambil token API Fonnte dari database (NotificationSetting) atau settings.FONNTE_TOKEN (.env).
    """
    try:
        setting = NotificationSetting.get_settings()
        if setting.fonnte_token and setting.fonnte_token.strip():
            return setting.fonnte_token.strip()
    except Exception:
        pass
    return getattr(settings, 'FONNTE_TOKEN', '').strip()


def check_fonnte_device_status(token=None, force_refresh=False):
    """
    Memeriksa status koneksi perangkat WhatsApp di gateway Fonnte via API /device.
    Mengembalikan dict informasi koneksi: status, device_status ('connect' / 'disconnect'), kuota, nama perangkat.
    Hasil di-cache singkat (60 detik) di luar mode test agar halaman pengaturan tidak tertahan timeout jaringan.
    """
    if not token:
        token = get_fonnte_token()

    if not token:
        return {
            'status': False,
            'device_status': 'no_token',
            'reason': 'Token Fonnte belum dikonfigurasi.',
            'raw': {}
        }

    is_testing = 'test' in sys.argv
    now_mono = time.monotonic()
    if not is_testing and not force_refresh:
        cached = _fonnte_device_cache.get(token)
        if cached and (now_mono - cached[0]) < _FONNTE_DEVICE_CACHE_TTL:
            return cached[1]

    url = 'https://api.fonnte.com/device'
    headers = {'Authorization': token}
    try:
        res = requests.post(url, headers=headers, timeout=5)
        if res.status_code == 200:
            data = res.json()
            result = {
                'status': data.get('status', False),
                'device_status': data.get('device_status', 'unknown'),
                'device': data.get('device', ''),
                'name': data.get('name', ''),
                'quota': data.get('quota', ''),
                'package': data.get('package', ''),
                'expired': data.get('expired', ''),
                'reason': data.get('reason', ''),
                'raw': data
            }
        else:
            result = {
                'status': False,
                'device_status': 'error',
                'reason': f'HTTP Error {res.status_code}',
                'raw': {}
            }
    except Exception as e:
        result = {
            'status': False,
            'device_status': 'error',
            'reason': str(e),
            'raw': {}
        }

    if not is_testing:
        _fonnte_device_cache[token] = (now_mono, result)
    return result


def fetch_fonnte_whatsapp_groups(token=None):
    """
    Mengambil daftar grup WhatsApp yang terhubung di akun Fonnte via API /get-whatsapp-group.
    Jika belum tersinkron di Fonnte, mencoba panggil /fetch-group lalu ulangi pengambilan.
    Mengembalikan dict: {'status': bool, 'groups': [{'id': '...', 'name': '...'}], 'message': '...'}
    """
    if not token:
        token = get_fonnte_token()

    if not token:
        return {
            'status': False,
            'groups': [],
            'message': 'Token Fonnte belum dikonfigurasi. Silakan isi token di pengaturan.'
        }

    url_get = 'https://api.fonnte.com/get-whatsapp-group'
    headers = {'Authorization': token}
    try:
        res = requests.post(url_get, headers=headers, timeout=10)
        data = res.json() if res.status_code == 200 else {}
        raw_data = data.get('data') or data.get('data_group') or []

        # Jika kosong, coba panggil /fetch-group sekali untuk sinkronisasi grup di gateway Fonnte
        if not raw_data and res.status_code == 200:
            try:
                requests.post('https://api.fonnte.com/fetch-group', headers=headers, timeout=10)
                res2 = requests.post(url_get, headers=headers, timeout=10)
                if res2.status_code == 200:
                    data2 = res2.json()
                    raw_data = data2.get('data') or data2.get('data_group') or []
            except Exception:
                pass

        groups = []
        if isinstance(raw_data, list):
            for g in raw_data:
                if isinstance(g, dict):
                    gid = g.get('id') or g.get('group_id') or ''
                    name = g.get('name') or g.get('group_name') or gid
                    if gid:
                        groups.append({'id': str(gid).strip(), 'name': str(name).strip()})
        elif isinstance(raw_data, dict):
            for gid, name in raw_data.items():
                if gid:
                    groups.append({'id': str(gid).strip(), 'name': str(name).strip()})

        # Urutkan grup berdasarkan nama secara alfabetis
        groups.sort(key=lambda x: x['name'].lower())

        is_success = bool(data.get('status') is True or groups)
        msg = f"Berhasil memuat {len(groups)} grup WhatsApp." if groups else (data.get('message') or data.get('reason') or "Tidak ada grup yang ditemukan di akun WhatsApp Fonnte.")

        return {
            'status': is_success,
            'groups': groups,
            'message': msg
        }
    except Exception as e:
        return {
            'status': False,
            'groups': [],
            'message': f"Gagal menghubungi server Fonnte: {str(e)}"
        }


def send_whatsapp_detailed(phone_number, message, booking_code=''):
    """
    Mengirim pesan notifikasi WhatsApp via Fonnte API dan mengembalikan (is_success, status_or_reason).
    Mendukung pengiriman ke nomor personal maupun WhatsApp Group ID.
    Mencatat status pengiriman nyata ke NotificationLog berdasarkan respons JSON Fonnte.
    """
    clean_target = clean_target_destination(phone_number)
    token = get_fonnte_token()

    if not token:
        NotificationLog.objects.create(
            target_wa=clean_target or 'KOSONG',
            message=message,
            status='Gagal: Token Kosong',
            response_payload='Token Fonnte belum dikonfigurasi pada pengaturan maupun file .env.',
            booking_code=booking_code
        )
        return False, 'Token Fonnte belum dikonfigurasi. Silakan isi token di menu Pengaturan WA & Lonceng.'

    if not clean_target:
        NotificationLog.objects.create(
            target_wa='KOSONG',
            message=message,
            status='Gagal: Target Kosong',
            response_payload='Nomor WhatsApp atau Group ID tujuan kosong atau tidak valid.',
            booking_code=booking_code
        )
        return False, 'Nomor atau Group ID WhatsApp tujuan kosong.'

    url = 'https://api.fonnte.com/send'
    headers = {'Authorization': token}
    payload = {
        'target': clean_target,
        'message': message,
    }
    # Hanya tambahkan countryCode jika bukan WhatsApp Group ID (tidak mengandung '@')
    if '@' not in clean_target:
        payload['countryCode'] = '62'

    try:
        response = requests.post(url, headers=headers, data=payload, timeout=12)
        try:
            res_data = response.json()
        except Exception:
            res_data = {}

        # Fonnte mengembalikan status: true/false di JSON payload
        is_success = bool(res_data.get('status') is True)
        reason = res_data.get('reason') or res_data.get('message') or ''

        if is_success:
            status_text = 'Sent'
            user_msg = 'Pesan terkirim ke gateway WhatsApp Fonnte.'
        else:
            if 'disconnected device' in reason.lower():
                status_text = 'Failed: Device Disconnected'
                user_msg = 'Perangkat WhatsApp di Fonnte berstatus DISCONNECTED (terputus). Silakan scan QR ulang di dashboard https://fonnte.com.'
            else:
                status_text = f'Failed: {reason or response.status_code}'
                user_msg = reason or f'Gagal mengirim ke gateway (HTTP {response.status_code}).'

        NotificationLog.objects.create(
            target_wa=clean_target,
            message=message,
            status=status_text,
            response_payload=response.text[:1000],
            booking_code=booking_code
        )
        return is_success, user_msg
    except Exception as e:
        NotificationLog.objects.create(
            target_wa=clean_target,
            message=message,
            status='Error',
            response_payload=str(e),
            booking_code=booking_code
        )
        return False, str(e)


def send_whatsapp_notification(phone_number, message, booking_code='', async_send=None):
    """
    Wrapper fungsi pengiriman pesan WhatsApp standar mengembalikan boolean.
    Pada runtime server live (di luar unit test), pengiriman ke API Fonnte dijalankan
    di background thread agar request pengguna dan transaksi database tidak tertahan
    oleh latensi jaringan eksternal.
    """
    if async_send is None:
        async_send = ('test' not in sys.argv)

    if not async_send:
        is_success, _ = send_whatsapp_detailed(phone_number, message, booking_code=booking_code)
        return is_success

    clean_target = clean_target_destination(phone_number)
    token = get_fonnte_token()
    if not token or not clean_target:
        is_success, _ = send_whatsapp_detailed(phone_number, message, booking_code=booking_code)
        return is_success

    def _bg_worker():
        try:
            close_old_connections()
            send_whatsapp_detailed(phone_number, message, booking_code=booking_code)
        except Exception:
            pass
        finally:
            close_old_connections()

    threading.Thread(target=_bg_worker, daemon=True).start()
    return True


def get_staff_wa_targets(category):
    """
    Mengambil daftar nomor WhatsApp tujuan staf berdasarkan kategori notifikasi.
    Prioritas:
    1. Pengaturan di NotificationSetting (jika diisi)
    2. Nomor WA dari akun pengguna aktif sesuai peran (Role)
    """
    setting = NotificationSetting.get_settings()
    raw_targets = ''

    if category == 'booking':
        raw_targets = setting.wa_target_booking
    elif category == 'food':
        raw_targets = setting.wa_target_food
    elif category == 'damage':
        raw_targets = setting.wa_target_damage

    targets = set()
    if raw_targets:
        for t in re.split(r'[,;\s]+', raw_targets.strip()):
            cleaned = clean_phone_number(t)
            if cleaned:
                targets.add(cleaned)

    # Fallback / Pelengkap: Ambil nomor WA dari pengguna aktif sesuai role
    if not targets:
        User = get_user_model()
        role_map = {
            'booking': ['Admin', 'Petugas', 'CS'],
            'food': ['Kitchen', 'Penjual', 'Admin'],
            'damage': ['Teknisi', 'Admin', 'Petugas'],
        }
        target_roles = role_map.get(category, ['Admin'])
        users_with_wa = User.objects.filter(
            role__in=target_roles,
            status='active'
        ).exclude(phone_wa__isnull=True).exclude(phone_wa='')

        for u in users_with_wa:
            cleaned = clean_phone_number(u.phone_wa)
            if cleaned:
                targets.add(cleaned)

    return list(targets)


def dispatch_whatsapp_broadcast(target_numbers, message, code=''):
    """
    Mengirim pesan WhatsApp ke beberapa nomor tujuan sekaligus.
    """
    for phone in target_numbers:
        send_whatsapp_notification(phone, message, booking_code=code)


# =============================================================================
# 1. NOTIFIKASI PEMESANAN KAMAR MASUK
# =============================================================================
def create_booking_notification(booking):
    """
    Membuat notifikasi lonceng dan mengirim WhatsApp saat ada pemesanan kamar baru.
    """
    setting = NotificationSetting.get_settings()

    # A. Buat Notifikasi Lonceng (In-App)
    check_in_str = booking.check_in.strftime('%d/%m/%Y') if hasattr(booking.check_in, 'strftime') else str(booking.check_in)
    check_out_str = booking.check_out.strftime('%d/%m/%Y') if hasattr(booking.check_out, 'strftime') else str(booking.check_out)

    in_app_title = f"Pemesanan Kamar Baru: {booking.requester_name}"
    in_app_message = (
        f"Permohonan sewa {booking.rooms_requested} kamar ({booking.room_type_preference}) "
        f"dari {booking.institution_address or 'Umum'} untuk periode {check_in_str} - {check_out_str}. "
        f"Kode: {booking.code}"
    )

    InAppNotification.objects.create(
        title=in_app_title,
        message=in_app_message,
        category=InAppNotification.CATEGORY_BOOKING,
        link_url='/pemesanan/daftar/',
        target_role='Admin,Petugas,CS'
    )

    # B. Kirim Notifikasi WhatsApp ke Petugas / Admin
    if setting.send_wa_booking:
        staff_targets = get_staff_wa_targets('booking')
        staff_msg = (
            "🔔 *NOTIFIKASI SADEWA: PEMESANAN KAMAR BARU*\n\n"
            f"Halo Petugas SADEWA, terdapat pemesanan kamar baru yang masuk:\n"
            f"• *Kode Pemesanan:* {booking.code}\n"
            f"• *Pemohon:* {booking.requester_name}\n"
            f"• *Instansi:* {booking.institution_address or '-'}\n"
            f"• *No. WhatsApp Pemohon:* {booking.requester_wa or '-'}\n"
            f"• *Jumlah Kamar:* {booking.rooms_requested} Kamar ({booking.room_type_preference})\n"
            f"• *Periode Menginap:* {check_in_str} s.d {check_out_str}\n"
            f"• *Status:* Menunggu Konfirmasi Petugas\n\n"
            "Silakan buka sistem SADEWA untuk verifikasi pemesanan."
        )
        dispatch_whatsapp_broadcast(staff_targets, staff_msg, code=booking.code)

    # C. Kirim Notifikasi WhatsApp Konfirmasi ke Pemohon
    if booking.requester_wa:
        applicant_msg = (
            f"Terima kasih {booking.requester_name}. Permohonan sewa kamar Asrama BP3 Curug telah kami terima.\n\n"
            f"• *Kode Pemesanan:* {booking.code}\n"
            f"• *Jumlah Kamar:* {booking.rooms_requested} Kamar ({booking.room_type_preference})\n"
            f"• *Periode:* {check_in_str} s.d {check_out_str}\n"
            f"• *Status:* Menunggu Konfirmasi Petugas\n\n"
            "Notifikasi kelanjutan status pemesanan akan dikirimkan otomatis melalui pesan WhatsApp ini."
        )
        send_whatsapp_notification(booking.requester_wa, applicant_msg, booking_code=booking.code)

    # D. Kirim Notifikasi WhatsApp ke WA Grup Pemesanan Kamar
    if getattr(setting, 'send_wa_group_booking', True) and getattr(setting, 'wa_group_booking', ''):
        group_targets = parse_target_list(setting.wa_group_booking)
        if group_targets:
            group_msg = (
                "📢 *NOTIFIKASI GRUP SADEWA: PEMESANAN KAMAR BARU*\n\n"
                f"Halo Rekan Tim SADEWA, terdapat pemesanan kamar baru yang masuk:\n"
                f"• *Kode Pemesanan:* {booking.code}\n"
                f"• *Pemohon:* {booking.requester_name}\n"
                f"• *Instansi:* {booking.institution_address or '-'}\n"
                f"• *No. WhatsApp Pemohon:* {booking.requester_wa or '-'}\n"
                f"• *Jumlah Kamar:* {booking.rooms_requested} Kamar ({booking.room_type_preference})\n"
                f"• *Periode Menginap:* {check_in_str} s.d {check_out_str}\n"
                f"• *Status:* Menunggu Konfirmasi Petugas\n\n"
                "Mohon petugas reservasi dapat memverifikasi pemesanan di sistem SADEWA."
            )
            dispatch_whatsapp_broadcast(group_targets, group_msg, code=booking.code)


# =============================================================================
# 1B. NOTIFIKASI REQUEST KUOTA KAMAR & TAMBAH KUOTA DARI TO
# =============================================================================
def create_to_quota_notification(to_req, is_additional=False):
    """
    Membuat notifikasi lonceng dan mengirim WhatsApp saat ada Request Kuota Kamar TO
    atau Penambahan Kuota Kamar (Tambah Kuota) dari Training Officer.
    """
    setting = NotificationSetting.get_settings()

    check_in_str = to_req.check_in.strftime('%d/%m/%Y') if hasattr(to_req.check_in, 'strftime') else str(to_req.check_in)
    check_out_str = to_req.check_out.strftime('%d/%m/%Y') if hasattr(to_req.check_out, 'strftime') else str(to_req.check_out)
    to_user = getattr(to_req, 'to_user', None)
    to_name = (to_user.get_full_name() or to_user.username) if to_user else 'Training Officer'

    # A. Buat Notifikasi Lonceng (In-App Bell)
    if is_additional:
        in_app_title = f"Penambahan Kuota Kamar TO: {to_req.training_name}"
        in_app_message = (
            f"Training Officer {to_name} mengajukan penambahan kuota +{to_req.rooms_requested} kamar "
            f"({to_req.room_type_preference}, {to_req.fill_mode}) untuk Diklat '{to_req.training_name}' "
            f"periode {check_in_str} s.d {check_out_str}. Kode: {to_req.code}"
        )
    else:
        in_app_title = f"Request Kuota Kamar TO Baru: {to_req.training_name}"
        in_app_message = (
            f"Training Officer {to_name} mengajukan kuota {to_req.rooms_requested} kamar "
            f"({to_req.room_type_preference}, {to_req.fill_mode}) untuk Diklat '{to_req.training_name}' "
            f"periode {check_in_str} s.d {check_out_str}. Kode: {to_req.code}"
        )

    InAppNotification.objects.create(
        title=in_app_title,
        message=in_app_message,
        category=InAppNotification.CATEGORY_BOOKING,
        link_url='/pemesanan/diklat-to/',
        target_role='Admin,Petugas,UPU,CS'
    )

    # B. Kirim Notifikasi WhatsApp ke Petugas / Admin SADEWA
    if setting.send_wa_booking:
        staff_targets = get_staff_wa_targets('booking')
        if is_additional:
            headline = "🔔 *NOTIFIKASI SADEWA: PENAMBAHAN KUOTA KAMAR DIKLAT (TO)*"
            desc_intro = f"Halo Petugas SADEWA, terdapat permohonan *PENAMBAHAN KUOTA KAMAR* dari Training Officer:"
            quota_label = f"• *Kuota Tambahan:* +{to_req.rooms_requested} Kamar ({to_req.room_type_preference})"
        else:
            headline = "🔔 *NOTIFIKASI SADEWA: REQUEST KUOTA KAMAR DIKLAT (TO)*"
            desc_intro = f"Halo Petugas SADEWA, terdapat request kuota kamar baru dari Training Officer:"
            quota_label = f"• *Jumlah Kuota:* {to_req.rooms_requested} Kamar ({to_req.room_type_preference})"

        staff_msg = (
            f"{headline}\n\n"
            f"{desc_intro}\n"
            f"• *Kode Request:* {to_req.code}\n"
            f"• *Training Officer:* {to_name}\n"
            f"• *Nama Diklat:* {to_req.training_name}\n"
            f"{quota_label}\n"
            f"• *Kapasitas:* {to_req.fill_mode} ({to_req.gender_split})\n"
            f"• *Periode Menginap:* {check_in_str} s.d {check_out_str}\n"
            f"• *Catatan:* {to_req.note or '-'}\n"
            f"• *Status:* Menunggu Konfirmasi & Alokasi Kamar Petugas\n\n"
            "Silakan buka sistem SADEWA untuk konfirmasi dan alokasi kamar."
        )
        dispatch_whatsapp_broadcast(staff_targets, staff_msg, code=to_req.code)

    # C. Kirim Notifikasi WhatsApp ke WA Grup Pemesanan Kamar (jika diaktifkan)
    if getattr(setting, 'send_wa_group_booking', True) and getattr(setting, 'wa_group_booking', ''):
        group_targets = parse_target_list(setting.wa_group_booking)
        if group_targets:
            action_tag = "PENAMBAHAN" if is_additional else "REQUEST"
            action_desc = "permohonan penambahan" if is_additional else "request"
            group_msg = (
                f"📢 *NOTIFIKASI GRUP SADEWA: {action_tag} KUOTA KAMAR (TO)*\n\n"
                f"Halo Rekan Tim SADEWA, terdapat {action_desc} kuota kamar dari Training Officer:\n"
                f"• *Kode Request:* {to_req.code}\n"
                f"• *Training Officer:* {to_name}\n"
                f"• *Nama Diklat:* {to_req.training_name}\n"
                f"• *Jumlah Kuota:* {'+' if is_additional else ''}{to_req.rooms_requested} Kamar ({to_req.room_type_preference})\n"
                f"• *Kapasitas:* {to_req.fill_mode} ({to_req.gender_split})\n"
                f"• *Periode Menginap:* {check_in_str} s.d {check_out_str}\n"
                f"• *Catatan:* {to_req.note or '-'}\n"
                f"• *Status:* Menunggu Konfirmasi & Alokasi Kamar Petugas\n\n"
                "Mohon petugas reservasi dapat memverifikasi dan mengalokasikan kamar di sistem SADEWA."
            )
            dispatch_whatsapp_broadcast(group_targets, group_msg, code=to_req.code)

    # D. Kirim Konfirmasi WhatsApp ke Training Officer (jika terdaftar phone_wa)
    to_wa = getattr(to_user, 'phone_wa', '') if to_user else ''
    if to_wa:
        action_word = "penambahan kuota" if is_additional else "request kuota"
        to_msg = (
            f"Halo {to_name}, permohonan {action_word} kamar Diklat '{to_req.training_name}' ({to_req.code}) telah diterima sistem SADEWA.\n\n"
            f"• *Jumlah Kuota:* {'+' if is_additional else ''}{to_req.rooms_requested} Kamar ({to_req.room_type_preference})\n"
            f"• *Periode:* {check_in_str} s.d {check_out_str}\n"
            f"• *Status:* Menunggu Konfirmasi & Alokasi Kamar oleh Admin/Petugas\n\n"
            "Tautan registrasi peserta dan QR Code akan dikirimkan otomatis setelah kamar dialokasikan oleh Admin/Petugas."
        )
        send_whatsapp_notification(to_wa, to_msg, booking_code=to_req.code)


# =============================================================================
# 2. NOTIFIKASI PESANAN MAKANAN MASUK
# =============================================================================
def create_food_order_notification(order):
    """
    Membuat notifikasi lonceng dan mengirim WhatsApp saat ada pesanan makanan baru.
    """
    setting = NotificationSetting.get_settings()

    # A. Buat Notifikasi Lonceng (In-App)
    formatted_total = f"Rp {order.total_price:,.0f}".replace(',', '.')
    in_app_title = f"Pesanan Makanan Baru: #{order.order_code}"
    in_app_message = (
        f"Pesanan dari {order.buyer_name} ({order.room_info or 'Kantin/Lobi'}). "
        f"Total Tagihan: {formatted_total}. Status: Menunggu."
    )

    InAppNotification.objects.create(
        title=in_app_title,
        message=in_app_message,
        category=InAppNotification.CATEGORY_FOOD,
        link_url='/makanan/pesanan/',
        target_role='Kitchen,Penjual,Admin'
    )

    # B. Kirim Notifikasi WhatsApp ke Petugas Dapur / Kantin
    if setting.send_wa_food:
        kitchen_targets = get_staff_wa_targets('food')
        kitchen_msg = (
            "🔔 *NOTIFIKASI SADEWA: PESANAN MAKANAN MASUK*\n\n"
            f"Halo Tim Dapur / Kantin, terdapat pesanan makanan baru:\n"
            f"• *Nomor Pesanan:* #{order.order_code}\n"
            f"• *Pemesan:* {order.buyer_name}\n"
            f"• *Lokasi / Kamar:* {order.room_info or 'Kantin/Lobi'}\n"
            f"• *Total Tagihan:* {formatted_total}\n"
            f"• *Status:* Menunggu Pemrosesan\n\n"
            "Mohon segera dipersiapkan hidangan pesanan."
        )
        dispatch_whatsapp_broadcast(kitchen_targets, kitchen_msg, code=order.order_code)

    # C. Kirim Notifikasi WhatsApp ke Pemesan (Jika terdaftar phone_wa)
    buyer = getattr(order, 'buyer', None)
    if buyer and getattr(buyer, 'phone_wa', None):
        buyer_msg = (
            f"Halo {order.buyer_name}. Pesanan makanan #{order.order_code} Anda telah diterima sistem SADEWA.\n\n"
            f"• *Total Tagihan:* {formatted_total}\n"
            f"• *Lokasi Pengantaran:* {order.room_info or 'Kantin/Lobi'}\n"
            f"• *Status:* Menunggu Pemrosesan oleh Petugas Dapur/Kantin."
        )
        send_whatsapp_notification(buyer.phone_wa, buyer_msg, booking_code=order.order_code)

    # D. Kirim Notifikasi WhatsApp ke WA Grup Pesanan Makanan (jika diaktifkan)
    if getattr(setting, 'send_wa_group_food', True) and getattr(setting, 'wa_group_food', ''):
        group_targets = parse_target_list(setting.wa_group_food)
        if group_targets:
            group_msg = (
                "📢 *NOTIFIKASI GRUP SADEWA: PESANAN MAKANAN MASUK*\n\n"
                f"Halo Tim Dapur & Kantin, terdapat pesanan makanan baru:\n"
                f"• *Nomor Pesanan:* #{order.order_code}\n"
                f"• *Pemesan:* {order.buyer_name}\n"
                f"• *Lokasi / Kamar:* {order.room_info or 'Kantin/Lobi'}\n"
                f"• *Total Tagihan:* {formatted_total}\n"
                f"• *Status:* Menunggu Pemrosesan\n\n"
                "Mohon segera dipersiapkan hidangan pesanan."
            )
            dispatch_whatsapp_broadcast(group_targets, group_msg, code=order.order_code)


# =============================================================================
# 3. NOTIFIKASI LAPORAN KERUSAKAN MASUK
# =============================================================================
def create_damage_report_notification(report):
    """
    Membuat notifikasi lonceng dan mengirim WhatsApp saat ada laporan kerusakan baru.
    """
    setting = NotificationSetting.get_settings()

    lokasi = report.room.key if report.room else (report.other_area or 'Area Umum Asrama')
    reporter_str = report.reporter_name or (report.reporter.full_name if report.reporter else 'Penghuni')

    # A. Buat Notifikasi Lonceng (In-App)
    in_app_title = f"Laporan Kerusakan Baru: #{report.code}"
    in_app_message = f"Kerusakan di {lokasi}. Pelapor: {reporter_str}. Keterangan: {report.description[:100]}"

    InAppNotification.objects.create(
        title=in_app_title,
        message=in_app_message,
        category=InAppNotification.CATEGORY_DAMAGE,
        link_url='/pemeliharaan/status-perbaikan/',
        target_role='Teknisi,Petugas,Admin'
    )

    # B. Kirim Notifikasi WhatsApp ke Tim Teknisi / Pemeliharaan
    if setting.send_wa_damage:
        tech_targets = get_staff_wa_targets('damage')
        time_str = timezone.localtime(report.reported_at).strftime('%d/%m/%Y %H:%M') if hasattr(report, 'reported_at') and report.reported_at else timezone.localtime().strftime('%d/%m/%Y %H:%M')
        tech_msg = (
            "🔔 *NOTIFIKASI SADEWA: LAPORAN KERUSAKAN FASILITAS*\n\n"
            f"Halo Tim Teknisi / Pemeliharaan, terdapat laporan kerusakan baru:\n"
            f"• *Nomor Tiket:* #{report.code}\n"
            f"• *Lokasi Kerusakan:* {lokasi}\n"
            f"• *Pelapor:* {reporter_str}\n"
            f"• *Keterangan Kerusakan:* {report.description}\n"
            f"• *Waktu Lapor:* {time_str} WIB\n"
            f"• *Status:* Menunggu Penanganan Teknisi\n\n"
            "Mohon segera dilakukan pengecekan dan tindakan perbaikan di lokasi."
        )
        dispatch_whatsapp_broadcast(tech_targets, tech_msg, code=report.code)

    # C. Kirim Notifikasi WhatsApp ke Pelapor (Jika terdaftar phone_wa)
    reporter = getattr(report, 'reporter', None)
    if reporter and getattr(reporter, 'phone_wa', None):
        rep_msg = (
            f"Halo {reporter_str}. Laporan kerusakan fasilitas #{report.code} untuk {lokasi} telah kami terima.\n\n"
            f"Status: Menunggu Penanganan oleh Tim Teknisi SADEWA.\n"
            "Terima kasih atas laporan Anda."
        )
        send_whatsapp_notification(reporter.phone_wa, rep_msg, booking_code=report.code)

    # D. Kirim Notifikasi WhatsApp ke WA Grup Laporan Kerusakan
    if getattr(setting, 'send_wa_group_damage', True) and getattr(setting, 'wa_group_damage', ''):
        group_targets = parse_target_list(setting.wa_group_damage)
        if group_targets:
            time_str = timezone.localtime(report.reported_at).strftime('%d/%m/%Y %H:%M') if hasattr(report, 'reported_at') and report.reported_at else timezone.localtime().strftime('%d/%m/%Y %H:%M')
            group_msg = (
                "📢 *NOTIFIKASI GRUP SADEWA: LAPORAN KERUSAKAN FASILITAS*\n\n"
                f"Halo Tim SADEWA & Teknisi, terdapat laporan kerusakan baru:\n"
                f"• *Nomor Tiket:* #{report.code}\n"
                f"• *Lokasi Kerusakan:* {lokasi}\n"
                f"• *Pelapor:* {reporter_str}\n"
                f"• *Keterangan Kerusakan:* {report.description}\n"
                f"• *Waktu Lapor:* {time_str} WIB\n"
                f"• *Status:* Menunggu Penanganan Teknisi\n\n"
                "Mohon tim teknisi dan petugas terkait segera melakukan pengecekan di lokasi."
            )
            dispatch_whatsapp_broadcast(group_targets, group_msg, code=report.code)
