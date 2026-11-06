import base64
import uuid
import re
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.files.base import ContentFile
from django.utils import timezone
from .models import User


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
    """
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        password = request.POST.get('password', '')

        user = authenticate(request, username=username, password=password)
        if user is not None:
            if user.status != User.STATUS_ACTIVE:
                messages.error(request, 'Akun Anda sedang menunggu persetujuan Admin atau telah dinonaktifkan.')
            else:
                login(request, user)
                if user.must_change_password:
                    return redirect('change_password')
                return redirect('dashboard')
        else:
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
            if full_name:
                user.full_name = full_name
            user.phone_wa = phone_wa
            user.save(update_fields=['full_name', 'phone_wa'])
            messages.success(request, 'Informasi profil berhasil diperbarui.')
            return redirect('user_profile')

        elif action == 'change_password':
            old_pass = request.POST.get('old_password')
            new_pass = request.POST.get('new_password')
            confirm_pass = request.POST.get('confirm_password')

            if not user.check_password(old_pass):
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
def account_management_view(request):
    """
    Manajemen Akun dan Penetapan Role Pengguna oleh Super Admin (F-IN-2, Bab 18).
    Super Admin dapat:
    - Menyetujui pendaftaran akun baru dan menetapkan peran.
    - Membuat akun baru langsung lengkap dengan foto profil.
    - Mengunggah / memperbarui foto profil pengguna.
    - Mengubah role, menonaktifkan, dan menghapus akun.
    - Otomatis membersihkan akun penghuni yang masa sewanya sudah habis.
    """
    if not (request.user.is_superuser or request.user.role == User.ADMIN):
        messages.error(request, 'Hanya Super Admin / Admin yang dapat mengakses manajemen akun.')
        return redirect('dashboard')

    from .services import cleanup_expired_resident_accounts
    cleanup_expired_resident_accounts()

    if request.method == 'POST':
        action = request.POST.get('action')
        user_id = request.POST.get('user_id')
        new_role = request.POST.get('role')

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
                    role=c_role if c_role in dict(User.ROLE_CHOICES) else User.PETUGAS,
                    status=User.STATUS_ACTIVE,
                    profile_photo=c_photo,
                    approved_by=request.user,
                    approved_at=timezone.now()
                )
                messages.success(request, f"Akun '{new_u.username}' ({new_u.get_role_display()}) berhasil dibuat!")
            return redirect('account_management')

        # Untuk action yang memerlukan target_user
        target_user = get_object_or_404(User, pk=user_id) if user_id else None
        if not target_user:
            messages.error(request, 'Data pengguna tidak ditemukan.')
            return redirect('account_management')

        if action == 'approve':
            if new_role and new_role in dict(User.ROLE_CHOICES):
                target_user.role = new_role
            target_user.status = User.STATUS_ACTIVE
            target_user.approved_by = request.user
            target_user.approved_at = timezone.now()
            target_user.save()
            messages.success(request, f"Akun {target_user.username} telah DISETUJUI dengan role '{target_user.get_role_display()}'.")
        elif action == 'update_role':
            if new_role and new_role in dict(User.ROLE_CHOICES):
                target_user.role = new_role
                target_user.save()
                messages.success(request, f"Role akun {target_user.username} berhasil diubah menjadi '{target_user.get_role_display()}'.")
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
            if not target_user.is_superuser and target_user != request.user:
                deleted_name = target_user.username
                target_user.delete()
                messages.success(request, f"Akun {deleted_name} berhasil dihapus dari sistem.")
            else:
                messages.error(request, 'Tidak dapat menghapus akun Anda sendiri atau akun Super Admin.')

        return redirect('account_management')

    users = User.objects.all().order_by('-created_at')
    return render(request, 'accounts/manage.html', {
        'users': users,
        'role_choices': User.ROLE_CHOICES,
    })
