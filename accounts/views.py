from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import User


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


def login_nik_view(request):
    """
    Login User internal menggunakan NIK (F-IN-2, Bab 2, 18).
    """
    if request.user.is_authenticated:
        return redirect('dashboard')

    if request.method == 'POST':
        nik = request.POST.get('nik', '').strip()
        user = User.objects.filter(nik=nik).first()

        if user:
            if user.status != User.STATUS_ACTIVE:
                messages.error(request, 'Akun Anda berstatus non-aktif atau menunggu persetujuan.')
            else:
                login(request, user)
                return redirect('dashboard')
        else:
            messages.error(request, f"Pengguna dengan NIK '{nik}' tidak ditemukan.")

    return render(request, 'accounts/login_nik.html')


def register_view(request):
    """
    Pendaftaran akun baru:
    - Default role ditetapkan sebagai Viewer.
    - Status pending menunggu persetujuan Super Admin.
    - Super Admin yang nantinya menetapkan role definitif saat persetujuan.
    """
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        full_name = request.POST.get('full_name', '').strip()
        nik = request.POST.get('nik', '').strip()
        phone_wa = request.POST.get('phone_wa', '').strip()
        password = request.POST.get('password', '')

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
                status=User.STATUS_PENDING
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
def account_management_view(request):
    """
    Manajemen Akun dan Penetapan Role Pengguna oleh Super Admin (F-IN-2, Bab 18).
    Super Admin dapat menetapkan role saat menyetujui akun baru atau mengubah role akun yang ada.
    """
    if not (request.user.is_superuser or request.user.role == User.ADMIN):
        messages.error(request, 'Hanya Super Admin / Admin yang dapat mengakses manajemen akun.')
        return redirect('dashboard')

    if request.method == 'POST':
        user_id = request.POST.get('user_id')
        action = request.POST.get('action')
        new_role = request.POST.get('role')
        target_user = get_object_or_404(User, pk=user_id)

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
        elif action == 'deactivate':
            target_user.status = User.STATUS_INACTIVE
            target_user.save()
            messages.warning(request, f"Akun {target_user.username} dinonaktifkan.")

        return redirect('account_management')

    users = User.objects.all().order_by('-created_at')
    return render(request, 'accounts/manage.html', {
        'users': users,
        'role_choices': User.ROLE_CHOICES,
    })
