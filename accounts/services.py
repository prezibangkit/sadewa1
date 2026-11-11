import re
from django.utils import timezone
from .models import User


def cleanup_expired_resident_accounts(today=None):
    """
    Menghapus akun pengguna yang masuk menggunakan kode reservasi / pemesanan
    apabila masa periode sewa sudah habis (expired), atau reservasi sudah checkout / selesai / batal.

    Kriteria akun penghuni (resident):
    - username berawalan 'penghuni_' ATAU role == User.USER dan memiliki reservation_code.
    - Bukan superuser dan bukan staf operasional (Admin, Petugas, TO, Teknisi, Kitchen, Penjual, UPU, CS).

    Kondisi penghapusan akun:
    1. today > check_out_date (tanggal akhir sewa sudah lewat).
    2. Data Reservation terkait memiliki check_out < today ATAU status in ('Selesai', 'Batal', 'Check Out Dipercepat')
       ATAU memiliki actual_checkout.
    3. Data BookingRequest terkait memiliki check_out < today ATAU status in ('Selesai', 'Batal', 'Check Out Dipercepat')
       ATAU semua reservasinya sudah selesai/checkout.
    4. Data Reservation / BookingRequest terkait sudah tidak ada di sistem (misal telah dihapus oleh admin).
    """
    if today is None:
        today = timezone.localdate()

    from bookings.models import Reservation, BookingRequest
    from django.db.models import Q

    # Target hanya akun penghuni (User.USER atau username diawali 'penghuni_')
    resident_users = User.objects.filter(
        Q(username__startswith='penghuni_') | (Q(role=User.USER) & ~Q(reservation_code=''))
    ).exclude(is_superuser=True).exclude(
        role__in=[User.ADMIN, User.PETUGAS, User.KEUANGAN, User.MONITORING, User.QC_MAKANAN, User.TO, User.TEKNISI, User.KITCHEN, User.PENJUAL, User.UPU, User.CS]
    )

    deleted_usernames = []

    for u in list(resident_users):
        should_delete = False

        # 1. Cek langsung dari field check_out_date pada akun pengguna
        if u.check_out_date and today > u.check_out_date:
            should_delete = True

        # 2. Cek status reservasi / pemesanan aktual di database
        res_code = (u.reservation_code or '').strip()
        if not res_code and u.username.startswith('penghuni_'):
            # Ekstrak dari username: penghuni_rsv_xxx atau penghuni_bk_xxx
            slug = u.username[len('penghuni_'):]
            res_code = slug

        if not should_delete and res_code:
            code_upper = res_code.upper()
            clean_alnum = re.sub(r'[^A-Z0-9]', '', code_upper)

            # Cari Reservation yang cocok
            rsv = Reservation.objects.filter(
                Q(code__iexact=res_code) | Q(code__iexact=code_upper) | Q(code__iexact=clean_alnum)
            ).first()

            if not rsv and clean_alnum.startswith('RSV'):
                suffix = clean_alnum[3:]
                rsv = Reservation.objects.filter(code__icontains=suffix).first()

            if rsv:
                # Periksa apakah masa sewa habis atau status sudah selesai/batal
                if today > rsv.check_out or rsv.status in ['Selesai', 'Batal', 'Check Out Dipercepat'] or hasattr(rsv, 'actual_checkout'):
                    should_delete = True
            else:
                # Cari BookingRequest yang cocok
                bk = BookingRequest.objects.filter(
                    Q(code__iexact=res_code) | Q(code__iexact=code_upper) | Q(code__iexact=clean_alnum)
                ).prefetch_related('reservations').first()

                if not bk and clean_alnum.startswith('BK'):
                    suffix = clean_alnum[2:]
                    bk = BookingRequest.objects.filter(code__icontains=suffix).first()

                if bk:
                    all_rsvs = list(bk.reservations.all())
                    if all_rsvs:
                        active_rsvs = [
                            r for r in all_rsvs
                            if r.status == BookingRequest.STATUS_KONFIRMASI
                            and not hasattr(r, 'actual_checkout')
                            and r.status not in ['Check Out Dipercepat', 'Selesai']
                            and r.check_out >= today
                        ]
                        if not active_rsvs:
                            should_delete = True
                    else:
                        if today > bk.check_out or bk.status in ['Selesai', 'Batal', 'Check Out Dipercepat']:
                            should_delete = True
                else:
                    # Data reservasi/pemesanan sudah tidak ada di sistem sama sekali (telah dihapus)
                    should_delete = True
        elif not should_delete and not res_code:
            # Akun penghuni tanpa kode dan tanpa tanggal checkout -> bersihkan
            should_delete = True

        if should_delete:
            deleted_usernames.append(u.username)
            u.delete()

    return deleted_usernames
