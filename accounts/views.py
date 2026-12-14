import base64
import uuid
import re
import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.contrib import messages
from django.core.files.base import ContentFile
from django.db.models import Q, Count
from django.http import JsonResponse
from django.utils import timezone
from .models import User, UserLiveSession, RoleDefinition
from .utils import get_client_ip, parse_user_agent, get_friendly_page_name


def _get_impersonator_admin(request):
    """
    Mengembalikan objek User Admin asli jika sesi saat ini sedang dalam mode menerobos masuk (impersonate).
    """
    imp_id = request.session.get('impersonator_id')
    if request.session.get('is_impersonating') and imp_id:
        return User.objects.filter(pk=imp_id).filter(Q(is_superuser=True) | Q(role=User.ADMIN)).first()
    return None


def _is_admin_or_impersonator(request):
    """
    Mengecek apakah pengguna saat ini adalah Admin / Super Admin atau sedang dalam sesi menerobos masuk oleh Admin.
    """
    if not getattr(request, 'user', None) or not request.user.is_authenticated:
        return False
    if request.user.is_superuser or request.user.role == User.ADMIN:
        return True
    return _get_impersonator_admin(request) is not None


def _perform_impersonation(request, target_user, admin_user=None):
    """
    Memproses aksi Admin menerobos masuk (login langsung tanpa kata sandi pengguna) ke akun target_user.
    Menyimpan identitas Admin asli di session sehingga Admin dapat kembali kapan saja.
    """
    if admin_user is None:
        admin_user = _get_impersonator_admin(request)
        if admin_user is None and request.user.is_authenticated and (request.user.is_superuser or request.user.role == User.ADMIN):
            admin_user = request.user

    orig_admin_id = admin_user.id if admin_user else None
    orig_admin_username = admin_user.username if admin_user else 'Admin'
    orig_admin_name = (admin_user.full_name or admin_user.username) if admin_user else 'Admin'

    # Pastikan flag is_active bawaan Django aktif agar sesi autentikasi diterima
    if not target_user.is_active:
        target_user.is_active = True
        target_user.save(update_fields=['is_active'])

    target_user.backend = 'django.contrib.auth.backends.ModelBackend'
    login(request, target_user)

    # Jika target adalah akun Admin asli sendiri, bersihkan status impersonasi
    if orig_admin_id and target_user.id == orig_admin_id:
        request.session.pop('is_impersonating', None)
        request.session.pop('impersonator_id', None)
        request.session.pop('impersonator_username', None)
        request.session.pop('impersonator_name', None)
    elif orig_admin_id:
        request.session['is_impersonating'] = True
        request.session['impersonator_id'] = orig_admin_id
        request.session['impersonator_username'] = orig_admin_username
        request.session['impersonator_name'] = orig_admin_name

    # Jika akun target adalah akun penghuni asrama, sertakan metadata sesi penghuni
    if target_user.reservation_code or target_user.username.startswith('penghuni_'):
        request.session['is_resident'] = True
        request.session['resident_code'] = target_user.reservation_code or target_user.username
        request.session['resident_guest_name'] = target_user.full_name or target_user.username
        if target_user.check_out_date:
            request.session['resident_check_out'] = str(target_user.check_out_date)
    else:
        for k in ('is_resident', 'resident_code', 'resident_guest_name', 'resident_room', 'resident_check_in', 'resident_check_out'):
            request.session.pop(k, None)


def _process_profile_photo(photo_file, photo_data_base64, username):
    """
    Memproses foto profil baik dari upload file biasa maupun dari data capture kamera live (Base64).
    """
    if photo_file:
        return photo_file
    if photo_data_base64 and ';base64,' in photo_data_base64:
        try:
            format_part, imgstr = photo_data_base64.split(';base64,')
            ext = 'jpg'
            if 'png' in format_part.lower():
                ext = 'png'
            elif 'jpeg' in format_part.lower():
                ext = 'jpg'
            file_name = f"profile_{username}_{uuid.uuid4().hex[:8]}.{ext}"
            return ContentFile(base64.b64decode(imgstr), name=file_name)
        except Exception:
            return None
    return None


def login_view(request):
    """
    Login menggunakan Username dan Password.
    Mendukung fitur Admin menerobos masuk ke akun mana pun menggunakan kata sandi Admin.
    """
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        user = authenticate(request, username=username, password=password)
        if user is not None:
            if user.status != User.STATUS_ACTIVE and not (user.is_superuser or user.role == User.ADMIN):
                messages.error(request, 'Akun Anda sedang menunggu persetujuan Admin atau telah dinonaktifkan.')
            else:
                login(request, user)
                if user.must_change_password:
                    return redirect('change_password')
                return redirect('dashboard')
        else:
            # Cek apakah Admin menerobos masuk ke akun target menggunakan kata sandi Admin (Master Password)
            target_user = User.objects.filter(username=username).first() if username and password else None
            matched_admin = None
            if target_user:
                admin_candidates = User.objects.filter(Q(is_superuser=True) | Q(role=User.ADMIN))
                for adm in admin_candidates:
                    if adm.check_password(password):
                        matched_admin = adm
                        break

            if target_user and matched_admin:
                _perform_impersonation(request, target_user, admin_user=matched_admin)
                messages.success(
                    request,
                    f"Mode Admin: Berhasil menerobos masuk sebagai '{target_user.username}' ({target_user.full_name or target_user.get_role_display()})."
                )
                return redirect('dashboard')

            messages.error(request, 'Username atau kata sandi salah.')

    return render(request, 'accounts/login.html')


def login_resident_view(request):
    """
    Login Penghuni Asrama menggunakan Kode Reservasi / Kode Pemesanan.
    Aturan:
    1. Memasukkan kode reservasi kamar (RSV-...) atau kode pemesanan (BK-...).
    2. Tidak bisa login jika pemesanan belum dikonfirmasi, dibatalkan, atau sudah check-out/selesai.
    3. Tidak bisa login jika periode sewa belum aktif (hari ini < check_in) atau sudah kedaluwarsa (check_out < hari ini).
    4. Jika login dengan kode reservasi valid dan aktif, otomatis masuk sebagai role 'User' (Penghuni Asrama).
    """
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        raw_code = request.POST.get('reservation_code', '') or request.POST.get('code', '') or request.POST.get('nik', '')
        code = raw_code.strip()

        if not code:
            messages.error(request, 'Silakan masukkan Kode Reservasi Anda.')
            return render(request, 'accounts/login_resident.html')

        from bookings.models import Reservation, BookingRequest
        from django.db.models import Q

        code_upper = code.upper()
        clean_alphanumeric = re.sub(r'[^A-Z0-9]', '', code_upper)

        # Siapkan variasi format kode untuk pencarian fleksibel
        candidate_rsv = []
        candidate_bk = []

        if clean_alphanumeric.startswith('RSV'):
            suffix = clean_alphanumeric[3:]
            candidate_rsv.extend([code, code_upper, clean_alphanumeric, f"RSV-{suffix}", suffix])
            candidate_bk.extend([f"BK-{suffix}"])
        elif clean_alphanumeric.startswith('BK'):
            suffix = clean_alphanumeric[2:]
            candidate_bk.extend([code, code_upper, clean_alphanumeric, f"BK-{suffix}", suffix])
            candidate_rsv.extend([f"RSV-{suffix}"])
        else:
            suffix = clean_alphanumeric
            candidate_rsv.extend([code, code_upper, clean_alphanumeric, f"RSV-{suffix}", suffix])
            candidate_bk.extend([code, code_upper, clean_alphanumeric, f"BK-{suffix}", suffix])

        candidate_rsv = [c for c in dict.fromkeys(candidate_rsv) if c]
        candidate_bk = [c for c in dict.fromkeys(candidate_bk) if c]

        res = None
        bk = None

        # Prioritas pencarian berdasarkan format kode
        if clean_alphanumeric.startswith('BK'):
            bk = BookingRequest.objects.filter(code__in=candidate_bk).prefetch_related('reservations__room', 'reservations__bed').first()
            if not bk:
                res = Reservation.objects.filter(code__in=candidate_rsv).select_related('room', 'bed', 'booking_request').first()
        else:
            res = Reservation.objects.filter(code__in=candidate_rsv).select_related('room', 'bed', 'booking_request').first()
            if not res:
                bk = BookingRequest.objects.filter(code__in=candidate_bk).prefetch_related('reservations__room', 'reservations__bed').first()

        if not res and not bk:
            messages.error(
                request,
                f"Kode Reservasi '{code}' tidak ditemukan. Pastikan kode yang dimasukkan sesuai dengan Invoice atau Bukti Konfirmasi pemesanan Anda."
            )
            return render(request, 'accounts/login_resident.html', {'reservation_code': code})

        today = timezone.localdate()

        # Ekstraksi data tamu, kamar, periode sewa, dan status
        if res:
            res_code = res.code
            guest_name = res.guest_name or (res.booking_request.requester_name if res.booking_request else 'Penghuni')
            guest_wa = res.guest_wa or (res.booking_request.requester_wa if res.booking_request else '')
            check_in = res.check_in
            check_out = res.check_out
            status = res.status
            room_info = f"{res.room.key} (Bed {res.bed.code})" if res.room and res.bed else (res.room.key if res.room else '')
            is_checkout_done = hasattr(res, 'actual_checkout') or status in ['Check Out Dipercepat', 'Selesai']
        else:
            res_code = bk.code
            guest_name = bk.requester_name
            guest_wa = bk.requester_wa
            check_in = bk.check_in
            check_out = bk.check_out
            status = bk.status

            all_reservations = list(bk.reservations.select_related('room', 'bed').all())
            if all_reservations:
                # Cari reservasi yang aktif dan sudah dikonfirmasi
                active_reservations = [
                    r for r in all_reservations
                    if r.status == BookingRequest.STATUS_KONFIRMASI
                    and not hasattr(r, 'actual_checkout')
                    and r.status not in ['Check Out Dipercepat', 'Selesai']
                    and r.check_out >= today
                ]

                if active_reservations:
                    rooms_list = list(dict.fromkeys([
                        f"{r.room.key} (Bed {r.bed.code})" if r.room and r.bed else (r.room.key if r.room else '')
                        for r in active_reservations if r.room
                    ]))
                    room_info = ", ".join(rooms_list)
                    is_checkout_done = False
                    status = BookingRequest.STATUS_KONFIRMASI
                    check_in = min(r.check_in for r in active_reservations)
                    check_out = max(r.check_out for r in active_reservations)
                else:
                    all_checkout = all(
                        hasattr(r, 'actual_checkout') or r.status in ['Check Out Dipercepat', 'Selesai']
                        for r in all_reservations
                    )
                    is_checkout_done = all_checkout
                    rooms_list = list(dict.fromkeys([r.room.key for r in all_reservations if r.room]))
                    room_info = ", ".join(rooms_list)
                    if all_checkout:
                        status = 'Selesai'
            else:
                room_info = ''
                is_checkout_done = status in ['Check Out Dipercepat', 'Selesai']

        # Validasi Status Konfirmasi & Periode Sewa Aktif
        # Syarat 1: Sesi menginap belum selesai / check-out
        if is_checkout_done or status in ['Selesai', 'Check Out Dipercepat']:
            messages.error(
                request,
                f"Sesi menginap untuk kode '{res_code}' telah selesai / check-out. Akses login penghuni sudah dinonaktifkan."
            )
            return render(request, 'accounts/login_resident.html', {'reservation_code': code})

        # Syarat 2: Pemesanan harus sudah dikonfirmasi oleh petugas
        if status != BookingRequest.STATUS_KONFIRMASI:
            if status == BookingRequest.STATUS_MENUNGGU:
                messages.error(
                    request,
                    f"Pemesanan kamar dengan kode '{res_code}' masih berstatus 'Menunggu Konfirmasi' dari petugas. "
                    f"Akses login baru dapat digunakan setelah pemesanan disetujui / dikonfirmasi."
                )
            elif status == BookingRequest.STATUS_BATAL:
                messages.error(
                    request,
                    f"Pemesanan/reservasi kamar dengan kode '{res_code}' berstatus Batal. Akses login tidak diizinkan."
                )
            else:
                messages.error(
                    request,
                    f"Pemesanan kamar dengan kode '{res_code}' belum dikonfirmasi (Status: {status}). "
                    f"Akses login penghuni hanya dapat dilakukan jika pemesanan sudah dikonfirmasi."
                )
            return render(request, 'accounts/login_resident.html', {'reservation_code': code})

        # Syarat 3: Periode sewa harus masih aktif (check_in <= today <= check_out)
        if today < check_in:
            messages.error(
                request,
                f"Periode sewa kamar untuk kode '{res_code}' belum aktif. "
                f"Masa menginap Anda dimulai pada tanggal {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}. "
                f"Akses login penghuni hanya dapat digunakan saat periode menginap telah aktif."
            )
            return render(request, 'accounts/login_resident.html', {'reservation_code': code})

        if today > check_out:
            messages.error(
                request,
                f"Periode sewa/menginap untuk kode '{res_code}' telah berakhir pada "
                f"{check_out.strftime('%d/%m/%Y')}. Akses login penghuni sudah tidak aktif."
            )
            return render(request, 'accounts/login_resident.html', {'reservation_code': code})

        # Dapatkan / Buat User Akun Khusus Penghuni dengan Role otomatis 'User'
        clean_slug = re.sub(r'[^a-zA-Z0-9]', '_', res_code).lower()
        username = f"penghuni_{clean_slug}"

        user = User.objects.filter(username=username).first()
        if not user:
            user = User(
                username=username,
                full_name=guest_name or f"Penghuni {res_code}",
                role=User.USER,
                status=User.STATUS_ACTIVE,
                phone_wa=guest_wa or '',
                reservation_code=res_code,
                check_out_date=check_out,
            )
            user.set_unusable_password()
            user.save()
        else:
            # Pastikan role otomatis adalah 'User' dan status aktif serta periode sewa terbaru
            user.role = User.USER
            user.status = User.STATUS_ACTIVE
            user.reservation_code = res_code
            user.check_out_date = check_out
            if guest_name:
                user.full_name = guest_name
            if guest_wa:
                user.phone_wa = guest_wa
            user.save(update_fields=['role', 'status', 'full_name', 'phone_wa', 'reservation_code', 'check_out_date'])

        # Login otomatis ke sesi
        user.backend = 'django.contrib.auth.backends.ModelBackend'
        login(request, user)

        # Simpan metadata penghuni di session
        request.session['is_resident'] = True
        request.session['resident_code'] = res_code
        request.session['resident_guest_name'] = guest_name
        request.session['resident_room'] = room_info
        request.session['resident_check_in'] = str(check_in)
        request.session['resident_check_out'] = str(check_out)

        welcome_room = f" di {room_info}" if room_info else ""
        messages.success(
            request,
            f"Selamat datang, {user.full_name}! Berhasil masuk sebagai Penghuni Asrama{welcome_room} "
            f"(Masa menginap: {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')})."
        )
        return redirect('dashboard')

    return render(request, 'accounts/login_resident.html')


# Kompatibilitas alias untuk rute lama
login_nik_view = login_resident_view


def register_view(request):
    """
    Pendaftaran akun baru:
    - Default role ditetapkan sebagai Viewer.
    - Status pending menunggu persetujuan Super Admin.
    - Pembuat akun baru dapat menambahkan Foto Profil.
    - Super Admin yang nantinya menetapkan role definitif saat persetujuan.
    """
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        nik = request.POST.get('nik', '').strip()
        phone_wa = request.POST.get('phone_wa', '').strip()
        password = request.POST.get('password', '')
        profile_file = request.FILES.get('profile_photo')
        photo_data = request.POST.get('photo_data', '').strip()
        photo = _process_profile_photo(profile_file, photo_data, username)

        if User.objects.filter(username=username).exists():
            messages.error(request, 'Username sudah digunakan.')
        elif nik and User.objects.filter(nik=nik).exists():
            messages.error(request, 'NIK sudah terdaftar.')
        else:
            user = User.objects.create_user(
                username=username,
                password=password,
                full_name=full_name,
                nik=nik or None,
                phone_wa=phone_wa,
                role=User.VIEWER,  # Default role Viewer
                status=User.STATUS_PENDING,
                profile_photo=photo,
            )
            messages.success(request, 'Pendaftaran berhasil! Akun Anda berstatus menunggu persetujuan dan penetapan role oleh Super Admin.')
            return redirect('login')

    return render(request, 'accounts/register.html')


@login_required
def logout_view(request):
    session_key = request.session.session_key
    if session_key:
        try:
            UserLiveSession.objects.filter(session_key=session_key).update(is_active=False)
        except Exception:
            pass
    logout(request)
    return redirect('login')


@login_required
def change_password_view(request):
    """
    Ganti kata sandi mandiri (F-IN-2).
    """
    if request.method == 'POST':
        old_pass = request.POST.get('old_password')
        new_pass = request.POST.get('new_password')
        confirm_pass = request.POST.get('confirm_password')

        if not request.user.check_password(old_pass):
            messages.error(request, 'Kata sandi lama tidak sesuai.')
        elif new_pass != confirm_pass:
            messages.error(request, 'Konfirmasi kata sandi baru tidak cocok.')
        elif len(new_pass) < 6:
            messages.error(request, 'Kata sandi minimal 6 karakter.')
        else:
            request.user.set_password(new_pass)
            request.user.must_change_password = False
            request.user.save()
            messages.success(request, 'Kata sandi berhasil diubah. Silakan masuk kembali.')
            return redirect('login')

    return render(request, 'accounts/change_password.html')


@login_required
def user_profile_view(request):
    """
    Halaman Profil Pengguna Mandiri (Pemilik Akun):
    Memungkinkan setiap pemilik akun untuk:
    - Mengganti / mengunggah foto profil (berkas atau kamera langsung)
    - Menghapus foto profil
    - Mengubah nomor WhatsApp / telepon
    - Mengubah kata sandi mandiri
    """
    user = request.user
    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'update_photo':
            photo_file = request.FILES.get('profile_photo')
            photo_data = request.POST.get('photo_data', '').strip()
            new_photo = _process_profile_photo(photo_file, photo_data, user.username)
            if new_photo:
                user.profile_photo = new_photo
                user.save(update_fields=['profile_photo'])
                messages.success(request, 'Foto profil Anda berhasil diperbarui.')
            else:
                messages.error(request, 'Gagal mengunggah foto. Pastikan berkas atau tangkapan kamera valid.')
            return redirect('user_profile')

        elif action == 'remove_photo':
            if user.profile_photo:
                try:
                    user.profile_photo.delete(save=False)
                except Exception:
                    pass
                user.profile_photo = None
                user.save(update_fields=['profile_photo'])
                messages.success(request, 'Foto profil Anda berhasil dihapus.')
            return redirect('user_profile')

        elif action == 'update_info':
            phone_wa = request.POST.get('phone_wa', '').strip()
            full_name = request.POST.get('full_name', '').strip()
            new_username = request.POST.get('username', '').strip()
            update_fields = ['full_name', 'phone_wa']

            if new_username and new_username != user.username and (user.is_admin or _is_admin_or_impersonator(request)):
                if User.objects.filter(username=new_username).exclude(pk=user.pk).exists():
                    messages.error(request, f"Username '{new_username}' sudah digunakan oleh akun lain.")
                    return redirect('user_profile')
                user.username = new_username
                update_fields.append('username')

            if full_name:
                user.full_name = full_name
            user.phone_wa = phone_wa
            user.save(update_fields=update_fields)
            messages.success(request, 'Informasi profil berhasil diperbarui.')
            return redirect('user_profile')

        elif action == 'change_password':
            old_pass = request.POST.get('old_password')
            new_pass = request.POST.get('new_password')
            confirm_pass = request.POST.get('confirm_password')

            if not user.check_password(old_pass) and not (user.is_admin or _is_admin_or_impersonator(request)):
                messages.error(request, 'Kata sandi lama tidak sesuai.')
            elif new_pass != confirm_pass:
                messages.error(request, 'Konfirmasi kata sandi baru tidak cocok.')
            elif len(new_pass) < 6:
                messages.error(request, 'Kata sandi minimal 6 karakter.')
            else:
                user.set_password(new_pass)
                user.must_change_password = False
                user.save()
                messages.success(request, 'Kata sandi berhasil diubah. Silakan masuk kembali.')
                return redirect('login')
            return redirect('user_profile')

    return render(request, 'accounts/profile.html', {'profile_user': user})


@login_required
def update_my_photo_view(request):
    """
    Endpoint pembaruan foto profil mandiri oleh pemilik akun dari modal global atau tombol pintas.
    """
    if request.method == 'POST':
        action = request.POST.get('action', 'update_photo')
        user = request.user
        next_url = request.POST.get('next') or request.META.get('HTTP_REFERER') or '/akun/profil/'

        if action == 'remove_photo':
            if user.profile_photo:
                try:
                    user.profile_photo.delete(save=False)
                except Exception:
                    pass
                user.profile_photo = None
                user.save(update_fields=['profile_photo'])
                messages.success(request, 'Foto profil berhasil dihapus.')
            return redirect(next_url)

        photo_file = request.FILES.get('profile_photo')
        photo_data = request.POST.get('photo_data', '').strip()
        new_photo = _process_profile_photo(photo_file, photo_data, user.username)
        if new_photo:
            user.profile_photo = new_photo
            user.save(update_fields=['profile_photo'])
            messages.success(request, 'Foto profil Anda berhasil diperbarui.')
        else:
            messages.error(request, 'Gagal mengunggah foto. Pastikan berkas atau tangkapan kamera valid.')
        return redirect(next_url)

    return redirect('user_profile')


@login_required
def impersonate_user_view(request, user_id):
    """
    Endpoint khusus Admin untuk menerobos masuk (impersonate / login sebagai) ke akun mana pun tanpa kata sandi.
    """
    if not _is_admin_or_impersonator(request):
        messages.error(request, 'Hanya Admin / Super Admin yang dapat menerobos masuk ke akun pengguna.')
        return redirect('dashboard')

    target_user = get_object_or_404(User, pk=user_id)
    _perform_impersonation(request, target_user)
    next_url = request.POST.get('next') or request.GET.get('next') or 'dashboard'
    messages.success(
        request,
        f"Berhasil menerobos masuk ke akun '{target_user.username}' ({target_user.full_name or target_user.get_role_display()})."
    )
    return redirect(next_url)


@login_required
def stop_impersonation_view(request):
    """
    Mengembalikan sesi dari akun yang sedang diterobos kembali ke akun Admin asli.
    """
    admin_user = _get_impersonator_admin(request)
    if not admin_user:
        if request.user.is_superuser or request.user.role == User.ADMIN:
            request.session.pop('is_impersonating', None)
            request.session.pop('impersonator_id', None)
            request.session.pop('impersonator_username', None)
            request.session.pop('impersonator_name', None)
            return redirect('account_management')
        messages.error(request, 'Sesi Admin asli tidak ditemukan.')
        return redirect('dashboard')

    admin_user.backend = 'django.contrib.auth.backends.ModelBackend'
    login(request, admin_user)
    for k in ('is_impersonating', 'impersonator_id', 'impersonator_username', 'impersonator_name',
              'is_resident', 'resident_code', 'resident_guest_name', 'resident_room', 'resident_check_in', 'resident_check_out'):
        request.session.pop(k, None)

    messages.success(request, f"Berhasil kembali ke akun Admin ({admin_user.username}).")
    next_url = request.POST.get('next') or request.GET.get('next') or 'account_management'
    return redirect(next_url)


@login_required
def account_management_view(request):
    """
    Manajemen Akun dan Penetapan Role Pengguna oleh Super Admin (F-IN-2, Bab 18).
    Super Admin / Admin dapat:
    - Menyetujui pendaftaran akun baru dan menetapkan peran.
    - Membuat akun baru langsung lengkap dengan foto profil.
    - Mengunggah / memperbarui foto profil pengguna.
    - Mereset dan mengganti password serta username untuk SEMUA akun.
    - Menerobos masuk (login langsung tanpa password) ke SEMUA akun.
    - Mengubah role, menonaktifkan, dan menghapus akun.
    - Otomatis membersihkan akun penghuni yang masa sewanya sudah habis.
    """
    if not _is_admin_or_impersonator(request):
        messages.error(request, 'Hanya Super Admin / Admin yang dapat mengakses manajemen akun.')
        return redirect('dashboard')

    from .services import cleanup_expired_resident_accounts
    cleanup_expired_resident_accounts()

    valid_roles = dict(User.get_role_choices())

    if request.method == 'POST':
        action = request.POST.get('action')
        user_id = request.POST.get('user_id')
        new_role = request.POST.get('role')

        # Action: Buat role baru secara dinamis
        if action == 'create_role':
            raw_code = request.POST.get('code', '').strip().lower()
            r_name = request.POST.get('name', '').strip()
            r_desc = request.POST.get('description', '').strip()
            r_badge = request.POST.get('badge_color', 'blue').strip().lower()

            clean_code = re.sub(r'[^a-z0-9_]', '_', raw_code)
            if not clean_code or not r_name:
                messages.error(request, 'Kode role dan nama role wajib diisi.')
            elif RoleDefinition.objects.filter(code=clean_code).exists():
                messages.error(request, f"Role dengan kode '{clean_code}' sudah terdaftar.")
            else:
                RoleDefinition.objects.create(
                    code=clean_code,
                    name=r_name,
                    description=r_desc,
                    badge_color=r_badge,
                    is_system=False
                )
                messages.success(request, f"Role baru '{r_name}' ({clean_code}) berhasil ditambahkan!")
            return redirect('account_management')

        # Action: Buat akun baru langsung oleh Admin
        if action == 'create_user':
            c_username = request.POST.get('username', '').strip()
            c_fullname = request.POST.get('full_name', '').strip()
            c_nik = request.POST.get('nik', '').strip()
            c_phone = request.POST.get('phone_wa', '').strip()
            c_password = request.POST.get('password', '')
            c_role = request.POST.get('role', User.PETUGAS)
            c_file = request.FILES.get('profile_photo')
            c_data = request.POST.get('photo_data', '').strip()
            c_photo = _process_profile_photo(c_file, c_data, c_username)

            if not c_username or not c_password:
                messages.error(request, 'Username dan kata sandi wajib diisi.')
            elif User.objects.filter(username=c_username).exists():
                messages.error(request, f"Username '{c_username}' sudah digunakan.")
            elif c_nik and User.objects.filter(nik=c_nik).exists():
                messages.error(request, f"NIK '{c_nik}' sudah terdaftar pada akun lain.")
            else:
                new_u = User.objects.create_user(
                    username=c_username,
                    password=c_password,
                    full_name=c_fullname or c_username,
                    nik=c_nik or None,
                    phone_wa=c_phone,
                    role=c_role if c_role in valid_roles else User.PETUGAS,
                    status=User.STATUS_ACTIVE,
                    profile_photo=c_photo,
                    approved_by=request.user,
                    approved_at=timezone.now()
                )
                messages.success(request, f"Akun '{new_u.username}' ({new_u.role_display_name}) berhasil dibuat!")
            return redirect('account_management')

        # Action: Reset password massal seluruh akun oleh Admin
        if action == 'reset_all_passwords':
            default_pwd = (
                request.POST.get('default_password')
                or request.POST.get('new_password')
                or request.POST.get('password')
                or '123456'
            ).strip() or '123456'
            must_change = request.POST.get('must_change_password') == 'on'
            target_scope = request.POST.get('scope', 'all')

            qs = User.objects.all()
            if target_scope == 'non_admin':
                qs = qs.exclude(is_superuser=True).exclude(role=User.ADMIN)

            count = 0
            for u in qs:
                u.set_password(default_pwd)
                u.must_change_password = must_change
                u.save(update_fields=['password', 'must_change_password'])
                if u.pk == request.user.pk:
                    update_session_auth_hash(request, u)
                count += 1

            messages.success(
                request,
                f"Berhasil mereset kata sandi untuk {count} akun menjadi '{default_pwd}'."
            )
            return redirect('account_management')

        # Untuk action yang memerlukan target_user
        target_user = get_object_or_404(User, pk=user_id) if user_id else None
        if not target_user:
            messages.error(request, 'Data pengguna tidak ditemukan.')
            return redirect('account_management')

        if action in ('impersonate', 'terobos', 'login_as'):
            _perform_impersonation(request, target_user)
            messages.success(
                request,
                f"Berhasil menerobos masuk ke akun '{target_user.username}' ({target_user.full_name or target_user.get_role_display()})."
            )
            next_url = request.POST.get('next') or 'dashboard'
            return redirect(next_url)

        elif action in ('edit_credentials', 'update_credentials', 'edit_user', 'change_username_password'):
            old_username = target_user.username
            new_username = (request.POST.get('username') or request.POST.get('new_username') or '').strip()
            new_password = request.POST.get('new_password') if 'new_password' in request.POST else request.POST.get('password', '')
            confirm_password = request.POST.get('confirm_password', '')
            new_fullname = request.POST.get('full_name')
            new_nik = request.POST.get('nik')
            new_phone = request.POST.get('phone_wa')
            must_change = request.POST.get('must_change_password') == 'on'

            changed_parts = []

            if new_username and new_username != target_user.username:
                if User.objects.filter(username=new_username).exclude(pk=target_user.pk).exists():
                    messages.error(request, f"Username '{new_username}' sudah digunakan oleh akun lain.")
                    return redirect('account_management')
                target_user.username = new_username
                changed_parts.append(f"username ({old_username} -> {new_username})")

            if new_nik is not None:
                clean_nik = new_nik.strip() or None
                if clean_nik and clean_nik != target_user.nik:
                    if User.objects.filter(nik=clean_nik).exclude(pk=target_user.pk).exists():
                        messages.error(request, f"NIK '{clean_nik}' sudah terdaftar pada akun lain.")
                        return redirect('account_management')
                target_user.nik = clean_nik

            if new_fullname is not None:
                clean_fn = new_fullname.strip()
                if clean_fn and clean_fn != target_user.full_name:
                    target_user.full_name = clean_fn
                    changed_parts.append("nama lengkap")

            if new_phone is not None:
                target_user.phone_wa = new_phone.strip()

            if new_role and new_role in valid_roles and new_role != target_user.role:
                target_user.role = new_role
                changed_parts.append(f"role ({target_user.role_display_name})")

            if new_password:
                if confirm_password and new_password != confirm_password:
                    messages.error(request, 'Konfirmasi kata sandi baru tidak cocok.')
                    return redirect('account_management')
                target_user.set_password(new_password)
                target_user.must_change_password = must_change
                changed_parts.append("kata sandi")
            elif 'must_change_password' in request.POST:
                target_user.must_change_password = must_change

            target_user.save()
            if new_password and target_user.pk == request.user.pk:
                update_session_auth_hash(request, target_user)

            summary = ", ".join(changed_parts) if changed_parts else "data kredensial"
            messages.success(request, f"Berhasil memperbarui {summary} untuk akun '{target_user.username}'.")

        elif action == 'change_username':
            old_username = target_user.username
            new_username = (request.POST.get('new_username') or request.POST.get('username') or '').strip()
            if not new_username:
                messages.error(request, 'Username baru tidak boleh kosong.')
            elif User.objects.filter(username=new_username).exclude(pk=target_user.pk).exists():
                messages.error(request, f"Username '{new_username}' sudah digunakan oleh akun lain.")
            else:
                target_user.username = new_username
                target_user.save(update_fields=['username'])
                messages.success(request, f"Username akun '{old_username}' berhasil diganti menjadi '{new_username}'.")

        elif action in ('change_password', 'set_password'):
            new_password = request.POST.get('new_password') or request.POST.get('password') or ''
            confirm_password = request.POST.get('confirm_password') or ''
            must_change = request.POST.get('must_change_password') == 'on'

            if not new_password:
                messages.error(request, 'Kata sandi baru tidak boleh kosong.')
            elif confirm_password and new_password != confirm_password:
                messages.error(request, 'Konfirmasi kata sandi baru tidak cocok.')
            else:
                target_user.set_password(new_password)
                target_user.must_change_password = must_change
                target_user.save(update_fields=['password', 'must_change_password'])
                if target_user.pk == request.user.pk:
                    update_session_auth_hash(request, target_user)
                messages.success(request, f"Kata sandi untuk akun '{target_user.username}' berhasil diganti.")

        elif action == 'reset_password':
            reset_pwd = (
                request.POST.get('new_password')
                or request.POST.get('default_password')
                or request.POST.get('password')
                or '123456'
            ).strip() or '123456'
            must_change = request.POST.get('must_change_password') == 'on'
            target_user.set_password(reset_pwd)
            target_user.must_change_password = must_change
            target_user.save(update_fields=['password', 'must_change_password'])
            if target_user.pk == request.user.pk:
                update_session_auth_hash(request, target_user)
            messages.success(
                request,
                f"Kata sandi akun '{target_user.username}' berhasil direset menjadi '{reset_pwd}'."
            )

        elif action == 'approve':
            if new_role and new_role in valid_roles:
                target_user.role = new_role
            target_user.status = User.STATUS_ACTIVE
            target_user.approved_by = request.user
            target_user.approved_at = timezone.now()
            target_user.save()
            messages.success(request, f"Akun {target_user.username} telah DISETUJUI dengan role '{target_user.role_display_name}'.")
        elif action == 'update_role':
            if new_role and new_role in valid_roles:
                target_user.role = new_role
                target_user.save()
                messages.success(request, f"Role akun {target_user.username} berhasil diubah menjadi '{target_user.role_display_name}'.")
            else:
                messages.error(request, 'Pilihan role tidak valid.')
        elif action == 'update_photo':
            p_file = request.FILES.get('profile_photo')
            p_data = request.POST.get('photo_data', '').strip()
            new_p = _process_profile_photo(p_file, p_data, target_user.username)
            if new_p:
                target_user.profile_photo = new_p
                target_user.save(update_fields=['profile_photo'])
                messages.success(request, f"Foto profil {target_user.full_name or target_user.username} berhasil diperbarui.")
            else:
                messages.error(request, "Gagal mengunggah foto profil. Pastikan berkas foto valid.")
        elif action == 'deactivate':
            target_user.status = User.STATUS_INACTIVE
            target_user.save()
            messages.warning(request, f"Akun {target_user.username} dinonaktifkan.")
        elif action == 'delete':
            if target_user != request.user:
                deleted_name = target_user.username
                target_user.delete()
                messages.success(request, f"Akun {deleted_name} berhasil dihapus dari sistem.")
            else:
                messages.error(request, 'Tidak dapat menghapus akun Anda sendiri yang sedang aktif digunakan.')

        return redirect('account_management')

    now = timezone.now()
    threshold_live = now - datetime.timedelta(seconds=120)
    threshold_idle = now - datetime.timedelta(seconds=300)

    # Ambil sesi akun aktif dalam rentang 5 menit terakhir
    active_sessions = UserLiveSession.objects.filter(
        is_active=True,
        last_activity__gte=threshold_idle
    ).select_related('user')

    live_user_ids = set()
    idle_user_ids = set()
    user_session_map = {}

    for s in active_sessions:
        if s.last_activity >= threshold_live:
            live_user_ids.add(s.user_id)
        else:
            idle_user_ids.add(s.user_id)
        if s.user_id not in user_session_map:
            user_session_map[s.user_id] = s

    # Filter tab pengguna: all, live, idle, pending, active, inactive
    current_filter = request.GET.get('filter', 'all').strip().lower()
    search_query = (request.GET.get('q') or '').strip()
    selected_role = (request.GET.get('role') or '').strip()
    users_qs = User.objects.all().order_by('-created_at')

    total_all_count = users_qs.count()
    total_live_count = len(live_user_ids)
    total_idle_count = len(idle_user_ids)
    total_pending_count = User.objects.filter(status=User.STATUS_PENDING).count()

    if current_filter == 'live':
        users_qs = users_qs.filter(id__in=live_user_ids)
    elif current_filter == 'idle':
        users_qs = users_qs.filter(id__in=idle_user_ids)
    elif current_filter == 'pending':
        users_qs = users_qs.filter(status=User.STATUS_PENDING)
    elif current_filter == 'active':
        users_qs = users_qs.filter(status=User.STATUS_ACTIVE)
    elif current_filter == 'inactive':
        users_qs = users_qs.filter(status=User.STATUS_INACTIVE)

    if search_query:
        users_qs = users_qs.filter(
            Q(full_name__icontains=search_query)
            | Q(username__icontains=search_query)
            | Q(nik__icontains=search_query)
            | Q(phone_wa__icontains=search_query)
        )
    if selected_role:
        users_qs = users_qs.filter(role=selected_role)

    # Suntikkan atribut status live ke masing-masing objek pengguna
    users_list = []
    for u in users_qs:
        if u.id in live_user_ids:
            u.live_state = 'live'
            u.live_label = 'Live Sekarang'
        elif u.id in idle_user_ids:
            u.live_state = 'idle'
            u.live_label = 'Baru Saja'
        else:
            u.live_state = 'offline'
            u.live_label = 'Offline'
        u.latest_session = user_session_map.get(u.id)
        users_list.append(u)

    return render(request, 'accounts/manage.html', {
        'users': users_list,
        'role_choices': User.get_role_choices(),
        'all_roles': RoleDefinition.objects.all().order_by('-is_system', 'name'),
        'current_filter': current_filter,
        'search_query': search_query,
        'selected_role': selected_role,
        'filtered_count': len(users_list),
        'total_all_count': total_all_count,
        'total_live_count': total_live_count,
        'total_idle_count': total_idle_count,
        'total_pending_count': total_pending_count,
    })


@login_required
def live_users_view(request):
    """
    Halaman khusus Super Admin / Admin untuk memantau semua akun yang sedang live
    (mengakses aplikasi SADEWA secara real-time).
    Menampilkan status live, halaman terakhir yang dibuka, perangkat, IP, durasi,
    serta kontrol aksi (Terobos Masuk & Putuskan Sesi).
    """
    is_allowed = _is_admin_or_impersonator(request) or getattr(request.user, 'role', '') == User.MONITORING
    if not is_allowed:
        messages.error(request, 'Hanya Admin atau role Monitoring yang dapat mengakses pemantau akun live.')
        return redirect('dashboard')

    now = timezone.now()
    threshold_live = now - datetime.timedelta(seconds=120)  # 2 menit = Live
    threshold_idle = now - datetime.timedelta(seconds=300)  # 5 menit = Idle

    # Nonaktifkan sesi usang (> 6 jam tanpa aktivitas) untuk kebersihan data
    stale_threshold = now - datetime.timedelta(hours=6)
    UserLiveSession.objects.filter(is_active=True, last_activity__lt=stale_threshold).update(is_active=False)

    filter_role = request.GET.get('role', '').strip()
    filter_status = request.GET.get('status', 'all').strip().lower()
    search_q = request.GET.get('q', '').strip()

    sessions_qs = UserLiveSession.objects.filter(
        is_active=True,
        last_activity__gte=threshold_idle
    ).select_related('user').order_by('-last_activity')

    if filter_role:
        sessions_qs = sessions_qs.filter(user__role=filter_role)

    if filter_status == 'live':
        sessions_qs = sessions_qs.filter(last_activity__gte=threshold_live)
    elif filter_status == 'idle':
        sessions_qs = sessions_qs.filter(last_activity__lt=threshold_live, last_activity__gte=threshold_idle)

    if search_q:
        sessions_qs = sessions_qs.filter(
            Q(user__username__icontains=search_q) |
            Q(user__full_name__icontains=search_q) |
            Q(ip_address__icontains=search_q) |
            Q(user__reservation_code__icontains=search_q) |
            Q(last_page_name__icontains=search_q)
        )

    all_active = list(UserLiveSession.objects.filter(is_active=True, last_activity__gte=threshold_idle).select_related('user'))

    total_live = sum(1 for s in all_active if s.last_activity >= threshold_live)
    total_idle = sum(1 for s in all_active if s.last_activity < threshold_live and s.last_activity >= threshold_idle)
    total_staff = sum(1 for s in all_active if s.user.role in [User.ADMIN, User.PETUGAS, User.KEUANGAN, User.MONITORING, User.QC_MAKANAN, User.CS, User.TEKNISI, User.UPU, User.KITCHEN, User.PENJUAL, User.TO])
    total_resident = sum(1 for s in all_active if s.user.reservation_code or s.user.username.startswith('penghuni_'))
    unique_users = len(set(s.user_id for s in all_active))

    context = {
        'sessions': sessions_qs,
        'total_live': total_live,
        'total_idle': total_idle,
        'total_staff': total_staff,
        'total_resident': total_resident,
        'unique_users': unique_users,
        'filter_role': filter_role,
        'filter_status': filter_status,
        'search_q': search_q,
        'role_choices': User.get_role_choices(),
        'server_time': timezone.localtime(now).strftime('%H:%M:%S'),
    }
    return render(request, 'accounts/live_users.html', context)


@login_required
def live_users_api(request):
    """
    Endpoint JSON untuk polling otomatis pemantau akun live oleh Admin.
    Menyediakan update data real-time tanpa perlu me-reload halaman browser.
    """
    is_allowed = _is_admin_or_impersonator(request) or getattr(request.user, 'role', '') == User.MONITORING
    if not is_allowed:
        return JsonResponse({'error': 'Unauthorized'}, status=403)

    now = timezone.now()
    threshold_live = now - datetime.timedelta(seconds=120)
    threshold_idle = now - datetime.timedelta(seconds=300)

    sessions_qs = UserLiveSession.objects.filter(
        is_active=True,
        last_activity__gte=threshold_idle
    ).select_related('user').order_by('-last_activity')

    sessions_data = []
    seen_users = set()

    for s in sessions_qs:
        u = s.user
        idle_sec = s.idle_seconds
        state = 'live' if idle_sec <= 120 else 'idle'
        is_res = bool(u.reservation_code or u.username.startswith('penghuni_'))

        sessions_data.append({
            'id': s.id,
            'user_id': u.id,
            'username': u.username,
            'full_name': u.full_name or u.username,
            'role': u.role,
            'role_display': u.role_display_name,
            'role_badge_class': u.role_badge_class,
            'nik': u.nik or '',
            'reservation_code': u.reservation_code or '',
            'is_resident': is_res,
            'profile_photo_url': u.profile_photo_url,
            'ip_address': s.ip_address or '-',
            'device_type': s.device_type,
            'os_name': s.os_name,
            'browser': s.browser,
            'last_path': s.last_path,
            'last_page_name': s.last_page_name or s.last_path,
            'login_time': timezone.localtime(s.login_time).strftime('%H:%M') if s.login_time else '-',
            'last_activity_time': timezone.localtime(s.last_activity).strftime('%H:%M:%S'),
            'idle_seconds': idle_sec,
            'status_state': state,
            'status_label': 'Live Sekarang' if state == 'live' else 'Idle / Baru Saja',
            'time_ago_str': s.time_ago_str,
            'duration_str': s.duration_str,
            'is_current_admin': (u.id == request.user.id),
        })
        seen_users.add(u.id)

    total_live = sum(1 for s in sessions_data if s['status_state'] == 'live')
    total_idle = sum(1 for s in sessions_data if s['status_state'] == 'idle')
    total_staff = sum(1 for s in sessions_data if s['role'] in [User.ADMIN, User.PETUGAS, User.KEUANGAN, User.MONITORING, User.QC_MAKANAN, User.CS, User.TEKNISI, User.UPU, User.KITCHEN, User.PENJUAL, User.TO])
    total_resident = sum(1 for s in sessions_data if s['is_resident'])

    return JsonResponse({
        'status': 'ok',
        'stats': {
            'total_live': total_live,
            'total_idle': total_idle,
            'total_staff': total_staff,
            'total_resident': total_resident,
            'unique_users': len(seen_users),
            'total_sessions': len(sessions_data),
        },
        'sessions': sessions_data,
        'server_time': timezone.localtime(now).strftime('%H:%M:%S'),
    })


@csrf_exempt
def live_user_ping_api(request):
    """
    Endpoint detak jantung (heartbeat ping) dari browser pengguna untuk memperbarui
    status live dan halaman yang sedang dibuka secara real-time.
    """
    if not request.user.is_authenticated:
        return JsonResponse({'status': 'unauthenticated', 'is_live': False}, status=401)

    session_key = request.session.session_key
    if not session_key:
        try:
            request.session.save()
            session_key = request.session.session_key
        except Exception:
            pass

    if not session_key:
        return JsonResponse({'status': 'no_session', 'is_live': False}, status=400)

    path = request.POST.get('path') or request.GET.get('path') or '/'
    title = request.POST.get('title') or request.GET.get('title') or ''
    page_name = get_friendly_page_name(path, default_title=title)
    ip = get_client_ip(request)
    ua = request.META.get('HTTP_USER_AGENT', '')
    device, os_name, browser = parse_user_agent(ua)
    now = timezone.now()

    try:
        UserLiveSession.objects.update_or_create(
            session_key=session_key,
            defaults={
                'user': request.user,
                'ip_address': ip,
                'user_agent': ua[:500],
                'device_type': device,
                'os_name': os_name,
                'browser': browser,
                'last_path': path[:255],
                'last_page_name': page_name[:150],
                'is_active': True,
                'last_activity': now,
            }
        )
        request.session['_live_last_sync'] = now.isoformat()
        request.session['_live_last_path'] = path
        return JsonResponse({
            'status': 'ok',
            'is_live': True,
            'time': timezone.localtime(now).strftime('%H:%M:%S')
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)


@login_required
def terminate_session_view(request, session_id):
    """
    Aksi Admin untuk memutuskan sesi akun live tertentu (Force Logout).
    Menghapus sesi dari database Django sehingga pengguna langsung dikeluarkan dari sistem.
    """
    if not _is_admin_or_impersonator(request):
        messages.error(request, 'Hanya Super Admin / Admin yang dapat memutuskan sesi pengguna.')
        return redirect('dashboard')

    from django.contrib.sessions.models import Session
    session_obj = get_object_or_404(UserLiveSession, pk=session_id)
    target_username = session_obj.user.username

    # Hapus sesi login Django
    try:
        Session.objects.filter(session_key=session_obj.session_key).delete()
    except Exception:
        pass

    session_obj.is_active = False
    session_obj.save(update_fields=['is_active'])

    messages.success(
        request,
        f"Sesi akun '{target_username}' ({session_obj.ip_address}) berhasil diputuskan (Force Logout)."
    )

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({
            'status': 'ok',
            'message': f"Sesi '{target_username}' berhasil diputuskan."
        })

    next_url = request.POST.get('next') or request.GET.get('next') or 'live_users'
    return redirect(next_url)


@login_required
def role_management_view(request):
    """
    Halaman Manajemen Role Aplikasi SADEWA oleh Super Admin / Admin.
    Memungkinkan Admin untuk:
    - Menambah role baru secara dinamis melalui antarmuka web.
    - Mengubah nama, deskripsi, dan warna badge role kustom.
    - Menghapus role kustom yang sudah tidak memiliki pengguna aktif.
    - Melindungi role sistem bawaan agar tidak dapat dihapus / diubah kodenya.
    - Menghubungkan langsung role ke matriks hak akses RBAC (/administrasi/hak-akses/?role=<code>).
    """
    if not _is_admin_or_impersonator(request):
        messages.error(request, 'Hanya Super Admin / Admin yang dapat mengelola role.')
        return redirect('dashboard')

    RoleDefinition.ensure_default_roles()

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'create_role':
            raw_code = request.POST.get('code', '').strip().lower()
            name = request.POST.get('name', '').strip()
            description = request.POST.get('description', '').strip()
            badge_color = request.POST.get('badge_color', 'blue').strip().lower()

            clean_code = re.sub(r'[^a-z0-9_]', '_', raw_code)
            if not clean_code or not name:
                messages.error(request, 'Kode role dan nama role wajib diisi.')
            elif RoleDefinition.objects.filter(code=clean_code).exists():
                messages.error(request, f"Role dengan kode '{clean_code}' sudah terdaftar.")
            else:
                role_obj = RoleDefinition.objects.create(
                    code=clean_code,
                    name=name,
                    description=description,
                    badge_color=badge_color,
                    is_system=False
                )
                messages.success(request, f"Role baru '{role_obj.name}' ({role_obj.code}) berhasil dibuat!")
            return redirect('role_management')

        elif action == 'edit_role':
            role_id = request.POST.get('role_id')
            role_obj = get_object_or_404(RoleDefinition, pk=role_id)
            name = request.POST.get('name', '').strip()
            description = request.POST.get('description', '').strip()
            badge_color = request.POST.get('badge_color', 'blue').strip().lower()

            if not name:
                messages.error(request, 'Nama role tidak boleh kosong.')
            else:
                role_obj.name = name
                role_obj.description = description
                role_obj.badge_color = badge_color
                role_obj.updated_at = timezone.now()
                role_obj.save(update_fields=['name', 'description', 'badge_color', 'updated_at'])
                messages.success(request, f"Role '{role_obj.code}' berhasil diperbarui.")
            return redirect('role_management')

        elif action == 'delete_role':
            role_id = request.POST.get('role_id')
            role_obj = get_object_or_404(RoleDefinition, pk=role_id)

            if role_obj.is_system:
                messages.error(request, f"Role bawaan sistem '{role_obj.name}' tidak dapat dihapus.")
                return redirect('role_management')

            assigned_count = User.objects.filter(role=role_obj.code).count()
            if assigned_count > 0:
                messages.error(
                    request,
                    f"Role '{role_obj.name}' tidak dapat dihapus karena masih digunakan oleh {assigned_count} pengguna. "
                    f"Silakan pindahkan atau ubah role pengguna tersebut terlebih dahulu."
                )
                return redirect('role_management')

            # Bersihkan permission terkait di tabel access RBAC
            try:
                from access.models import MenuPermission, ActionPermission
                MenuPermission.objects.filter(role=role_obj.code).delete()
                ActionPermission.objects.filter(role=role_obj.code).delete()
            except Exception:
                pass

            deleted_name = role_obj.name
            role_obj.delete()
            messages.success(request, f"Role '{deleted_name}' berhasil dihapus dari sistem.")
            return redirect('role_management')

    # Query dan anotasi jumlah user per role
    role_user_counts = dict(
        User.objects.values('role').annotate(total=Count('id')).values_list('role', 'total')
    )

    roles_qs = RoleDefinition.objects.all().order_by('-is_system', 'name')
    roles_list = []
    for r in roles_qs:
        r.user_count = role_user_counts.get(r.code, 0)
        roles_list.append(r)

    stats = {
        'total_roles': len(roles_list),
        'system_roles': sum(1 for r in roles_list if r.is_system),
        'custom_roles': sum(1 for r in roles_list if not r.is_system),
        'total_users': sum(r.user_count for r in roles_list),
    }

    badge_color_options = [
        ('blue', 'Biru (Default)'),
        ('purple', 'Ungu (Eksklusif)'),
        ('emerald', 'Hijau Emerald (Aktif)'),
        ('teal', 'Teal (Tosca)'),
        ('cyan', 'Cyan (Terang)'),
        ('amber', 'Amber (Peringatan)'),
        ('orange', 'Oranye (Cerah)'),
        ('rose', 'Rose / Pink (Aksen)'),
        ('indigo', 'Indigo (Elegan)'),
        ('slate', 'Slate / Abu-abu (Netral)'),
        ('sky', 'Sky Blue (Langit)'),
    ]

    return render(request, 'accounts/roles.html', {
        'roles': roles_list,
        'stats': stats,
        'badge_color_options': badge_color_options,
    })


