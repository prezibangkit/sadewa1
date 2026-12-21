from django.db import transaction
from django.db.models import Q
from django.core.exceptions import ValidationError
from django.utils import timezone
from datetime import datetime, timedelta
import sys
import time
from rooms.models import Room, Bed, Building, RoomHistory
from rooms.views import refresh_room_occupancy
from .models import Reservation, BedNight, BookingRequest, ActualCheckout, TOAssignment, BookingSetting
from notifications.services import send_whatsapp_notification, clean_target_destination

RESIDENT_PORTAL_WA_FOOTER = (
    "Informasi Pelayanan Asrama dapat diakses melalui link "
    "https://sadewa-bp3curug.web.id/login/penghuni dengan memasukkan Kode Reservasi."
)

_last_auto_sync_mono = 0.0
_last_auto_sync_date = None
_last_auto_sync_stamp = None


def evaluate_reservation_schedule(rsv, setting=None, now=None):
    """
    Mengevaluasi apakah suatu reservasi sedang aktif secara operasional pada waktu `now`
    berdasarkan tanggal Check-In, tanggal Check-Out, serta pengaturan Jam Check-In
    dan Jam Check-Out (BookingSetting).

    Mengembalikan tuple: (is_active: bool, status_label: str, reason: str)
    """
    if not rsv:
        return False, 'Tidak Aktif', 'inactive_status'

    if rsv.status == 'Batal':
        return False, 'Batal', 'inactive_status'
    if rsv.status == 'Check Out Dipercepat':
        return False, 'Checkout Cepat', 'inactive_status'
    if rsv.status == 'Selesai':
        return False, 'Selesai', 'inactive_status'
    if rsv.status != BookingRequest.STATUS_KONFIRMASI:
        return False, rsv.status or 'Tidak Aktif', 'inactive_status'

    ci = rsv.check_in
    co = rsv.check_out
    if not ci or not co:
        return False, 'Tidak Aktif', 'inactive_status'

    if setting is None:
        setting = BookingSetting.get_settings()
    if now is None:
        now = timezone.localtime()
    elif timezone.is_aware(now):
        now = timezone.localtime(now)

    today = now.date()
    current_time = now.time()

    if today < ci:
        return False, 'Mendatang', 'upcoming_date'

    if today > co:
        return False, 'Selesai', 'expired_date'

    if today == co and setting.auto_checkout_enabled and current_time >= setting.check_out_time:
        return False, 'Selesai', 'after_checkout_time'

    if today == ci and current_time < setting.check_in_time:
        return False, 'Mendatang', 'before_checkin_time'

    return True, 'Aktif', 'active'


def get_available_beds(check_in, check_out, room_type=None, building_id=None, exclude_to_assignment_id=None, exclude_reservation_id=None):
    """
    Mengambil daftar bed yang tersedia pada rentang tanggal check_in s.d check_out.
    """
    # Ambil semua tanggal dalam rentang menginap (malam ke malam)
    current_date = check_in
    nights = []
    while current_date < check_out:
        nights.append(current_date)
        current_date += timedelta(days=1)

    # Bed yang sudah terisi di rentang tanggal tersebut (kecuali reservasi yang sudah batal/selesai)
    occupied_bed_qs = (
        BedNight.objects.filter(date__in=nights)
        .exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
    )
    if exclude_reservation_id:
        occupied_bed_qs = occupied_bed_qs.exclude(reservation_id=exclude_reservation_id)
    if exclude_to_assignment_id:
        occupied_bed_qs = occupied_bed_qs.exclude(reservation__to_assignment_id=exclude_to_assignment_id)
    occupied_bed_ids = set(occupied_bed_qs.values_list('bed_id', flat=True).distinct())

    # Pastikan juga reservasi aktif maupun yang masih menunggu konfirmasi pada periode beririsan ikut diperhitungkan
    rsv_bed_qs = (
        Reservation.objects.filter(
            check_in__lt=check_out,
            check_out__gt=check_in,
        )
        .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .exclude(bed__isnull=True)
    )
    if exclude_reservation_id:
        rsv_bed_qs = rsv_bed_qs.exclude(id=exclude_reservation_id)
    if exclude_to_assignment_id:
        rsv_bed_qs = rsv_bed_qs.exclude(to_assignment_id=exclude_to_assignment_id)
    occupied_bed_ids.update(rsv_bed_qs.values_list('bed_id', flat=True).distinct())

    # Kamar yang sudah dialokasikan ke TOAssignment aktif/menunggu pada rentang tanggal bersinggungan
    to_qs = (
        TOAssignment.objects.filter(
            check_in__lt=check_out,
            check_out__gt=check_in,
        )
        .exclude(status__in=['Ditolak', 'Batal', 'Selesai'])
    )
    if exclude_to_assignment_id:
        to_qs = to_qs.exclude(id=exclude_to_assignment_id)
    allocated_to_room_ids = to_qs.exclude(rooms__isnull=True).values_list('rooms__id', flat=True).distinct()

    # Bed yang sedang terisi manual tanpa reservasi (misal diisi langsung dari Mapping Kamar hari ini)
    # Hanya mengurangi ketersediaan jika periode yang dipilih mencakup hari ini (check_in <= today < check_out).
    # Jika periode yang dipilih di luar hari ini dan tidak ada reservasi pada tanggal tersebut, kamar kembali normal.
    today = timezone.localdate()
    if check_in <= today < check_out:
        beds_with_active_rsv = set(
            BedNight.objects.exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
            .values_list('bed_id', flat=True)
            .distinct()
        ) | set(
            Reservation.objects.exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
            .exclude(bed__isnull=True)
            .values_list('bed_id', flat=True)
            .distinct()
        )
        manually_occupied_bed_ids = list(
            Bed.objects.filter(is_occupied=True)
            .exclude(id__in=beds_with_active_rsv)
            .values_list('id', flat=True)
        )
    else:
        manually_occupied_bed_ids = []

    # Query bed kosong yang kamarnya aktif dan gedungnya visible
    beds_query = (
        Bed.objects.select_related('room', 'room__building')
        .exclude(id__in=manually_occupied_bed_ids)
        .exclude(id__in=occupied_bed_ids)
        .exclude(room_id__in=allocated_to_room_ids)
        .exclude(room__status__in=[Room.STATUS_RUSAK, Room.STATUS_HOLD])
        .exclude(Q(room__single_bed_only=True) & Q(code__iexact='B'))
        .filter(room__building__visible=True)
    )

    normalized_type = 'Standard' if room_type == 'Standar' else room_type
    if normalized_type and normalized_type not in ('ALL', 'Semua Type'):
        beds_query = beds_query.filter(room__building__room_type=normalized_type)
    if building_id:
        beds_query = beds_query.filter(room__building_id=building_id)

    return beds_query.order_by('room__building__order', 'room__building__name', 'room__number', 'code')


def _normalize_room_type_pref(room_type):
    """
    Menormalisasi preferensi tipe kamar menjadi 'Executive', 'Standard', atau 'Semua Type'.
    """
    rt = str(room_type or '').strip().lower()
    if rt in ('standar', 'standard'):
        return 'Standard'
    if rt in ('executive', 'eksekutif'):
        return 'Executive'
    return 'Semua Type'


def get_pending_rooms_breakdown(
    check_in,
    check_out,
    exclude_to_assignment_id=None,
    exclude_booking_request_id=None,
):
    """
    Menghitung jumlah kamar yang sedang dipesan dan masih menunggu konfirmasi
    (baik dari pemesanan publik BookingRequest berstatus 'Menunggu' maupun
    Request Kuota Kamar Diklat TOAssignment yang menunggu konfirmasi / memiliki
    sisa kuota tambahan yang belum dialokasikan) pada periode tanggal yang beririsan.
    """
    breakdown = {
        'Executive': 0,
        'Standard': 0,
        'Semua Type': 0,
        'total': 0,
    }

    # 1. Pemesanan publik / internal (BookingRequest) yang masih menunggu konfirmasi atau memiliki kuota belum dialokasikan
    bk_qs = (
        BookingRequest.objects.filter(
            check_in__lt=check_out,
            check_out__gt=check_in,
        )
        .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .prefetch_related('reservations')
    )
    if exclude_booking_request_id:
        try:
            bk_qs = bk_qs.exclude(id=int(exclude_booking_request_id))
        except (ValueError, TypeError):
            pass

    for bk in bk_qs:
        active_rsv_rooms = len({
            r.room_id
            for r in bk.reservations.all()
            if r.room_id and r.status not in ('Batal', 'Selesai', 'Check Out Dipercepat')
        })
        if bk.status == BookingRequest.STATUS_KONFIRMASI and active_rsv_rooms > 0:
            # Jika sudah dikonfirmasi penuh/sebagian, kamar yang sudah dialokasikan sudah terhitung fisik
            continue
        unalloc = max(0, (bk.rooms_requested or 0) - active_rsv_rooms)
        if unalloc > 0:
            pref = _normalize_room_type_pref(bk.room_type_preference)
            breakdown[pref] += unalloc
            breakdown['total'] += unalloc

    # 2. Request Kuota Kamar Diklat (TOAssignment) berstatus Menunggu atau kuota tambahan belum dialokasikan
    to_qs = (
        TOAssignment.objects.filter(
            check_in__lt=check_out,
            check_out__gt=check_in,
        )
        .exclude(status__in=['Ditolak', 'Batal', 'Selesai'])
        .prefetch_related('rooms')
    )
    if exclude_to_assignment_id:
        try:
            to_qs = to_qs.exclude(id=int(exclude_to_assignment_id))
        except (ValueError, TypeError):
            pass

    for to_req in to_qs:
        allocated_count = len(to_req.rooms.all())
        unalloc = max(0, (to_req.rooms_requested or 0) - allocated_count)
        if unalloc > 0:
            pref = _normalize_room_type_pref(to_req.room_type_preference)
            breakdown[pref] += unalloc
            breakdown['total'] += unalloc

    # 3. Reservasi mandiri (tanpa BookingRequest/TOAssignment) yang belum memiliki kamar dan masih menunggu konfirmasi
    unalloc_rsvs = (
        Reservation.objects.filter(
            room__isnull=True,
            booking_request__isnull=True,
            to_assignment__isnull=True,
            check_in__lt=check_out,
            check_out__gt=check_in,
        )
        .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
    )
    for ur in unalloc_rsvs:
        pref = _normalize_room_type_pref(ur.room_type)
        breakdown[pref] += 1
        breakdown['total'] += 1

    return breakdown


def compute_quota_adjusted_counts(
    exec_room_bed_counts,
    std_room_bed_counts,
    pending_breakdown,
    room_type=None,
):
    """
    Mengurangi jumlah kamar & bed tersedia fisik dengan kuota pesanan berstatus Menunggu.
    Kamar dengan kapasitas bed lebih besar (2 bed) diprioritaskan untuk mencadangkan pesanan
    yang sedang menunggu konfirmasi.
    """
    exec_sorted = sorted((int(c) for c in exec_room_bed_counts if c > 0), reverse=True)
    std_sorted = sorted((int(c) for c in std_room_bed_counts if c > 0), reverse=True)

    r_exec = max(0, int(pending_breakdown.get('Executive', 0) or 0))
    r_std = max(0, int(pending_breakdown.get('Standard', 0) or 0))
    r_any = max(0, int(pending_breakdown.get('Semua Type', 0) or 0))

    exec_deducted = min(len(exec_sorted), r_exec)
    std_deducted = min(len(std_sorted), r_std)

    rem_exec = exec_sorted[exec_deducted:]
    rem_std = std_sorted[std_deducted:]

    # Pesanan bertipe 'Semua Type' mengurangi sisa Standard terlebih dahulu lalu overflow ke Executive
    any_from_std = min(len(rem_std), r_any)
    rem_std = rem_std[any_from_std:]
    r_any_left = r_any - any_from_std

    any_from_exec = min(len(rem_exec), r_any_left)
    rem_exec = rem_exec[any_from_exec:]

    norm_type = _normalize_room_type_pref(room_type)
    if norm_type == 'Executive':
        available_rooms_count = len(rem_exec)
        available_beds_count = sum(rem_exec)
        deducted_for_type = exec_deducted + any_from_exec
    elif norm_type == 'Standard':
        available_rooms_count = len(rem_std)
        available_beds_count = sum(rem_std)
        deducted_for_type = std_deducted + any_from_std
    else:
        available_rooms_count = len(rem_exec) + len(rem_std)
        available_beds_count = sum(rem_exec) + sum(rem_std)
        deducted_for_type = exec_deducted + std_deducted + any_from_std + any_from_exec

    return {
        'available_rooms_count': available_rooms_count,
        'available_beds_count': available_beds_count,
        'pending_rooms_deducted': deducted_for_type,
        'total_pending_rooms_deducted': exec_deducted + std_deducted + any_from_std + any_from_exec,
        'exec_available_rooms': len(rem_exec),
        'std_available_rooms': len(rem_std),
        'exec_available_beds': sum(rem_exec),
        'std_available_beds': sum(rem_std),
    }


def get_effective_room_availability(
    check_in,
    check_out,
    room_type=None,
    building_id=None,
    exclude_to_assignment_id=None,
    exclude_reservation_id=None,
    exclude_booking_request_id=None,
    capacity_mode='Sharing Room',
):
    """
    Menghitung ketersediaan kamar & bed efektif pada rentang tanggal check_in s.d check_out,
    setelah otomatis dikurangi pesanan kamar berstatus 'Menunggu' (baik dari formulir publik
    maupun Request Kuota Kamar Diklat / TO) yang periodenya beririsan.
    Kamar yang sudah terisi sebagian (misal 1 bed sudah terisi) tidak dideteksi sebagai kamar kosong.
    """
    phys_beds = list(
        get_available_beds(
            check_in,
            check_out,
            room_type=None,
            building_id=building_id,
            exclude_to_assignment_id=exclude_to_assignment_id,
            exclude_reservation_id=exclude_reservation_id,
        )
    )

    is_single_mode = (str(capacity_mode or '').strip() == 'Single Room')
    occupied_room_ids = set()
    total_beds_by_room = {}

    if phys_beds:
        candidate_room_ids = list({b.room_id for b in phys_beds})
        occ_rsv_qs = (
            Reservation.objects.filter(
                room_id__in=candidate_room_ids,
                check_in__lt=check_out,
                check_out__gt=check_in,
            )
            .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        )
        if exclude_reservation_id:
            try:
                occ_rsv_qs = occ_rsv_qs.exclude(id=int(exclude_reservation_id))
            except (ValueError, TypeError):
                pass
        if exclude_to_assignment_id:
            try:
                occ_rsv_qs = occ_rsv_qs.exclude(to_assignment_id=int(exclude_to_assignment_id))
            except (ValueError, TypeError):
                pass
        occupied_room_ids = set(occ_rsv_qs.values_list('room_id', flat=True))

        all_room_beds = (
            Bed.objects.filter(room_id__in=candidate_room_ids)
            .exclude(Q(room__single_bed_only=True) & Q(code__iexact='B'))
        )
        for rb in all_room_beds:
            total_beds_by_room[rb.room_id] = total_beds_by_room.get(rb.room_id, 0) + 1

    avail_beds_by_room = {}
    room_obj_by_id = {}
    for b in phys_beds:
        r_id = b.room_id
        avail_beds_by_room.setdefault(r_id, []).append(b)
        room_obj_by_id[r_id] = b.room

    exec_rooms = {}
    std_rooms = {}
    for r_id, r_beds in avail_beds_by_room.items():
        total_room_beds = total_beds_by_room.get(r_id, len(r_beds))
        # Jika kamar sudah terisi sebagian (ada penghuni/reservasi aktif atau jumlah bed kosong < total bed kamar),
        # jangan deteksi sebagai kamar kosong.
        if r_id in occupied_room_ids or len(r_beds) < total_room_beds:
            continue
        r_type = room_obj_by_id[r_id].building.room_type
        target_map = exec_rooms if r_type == 'Executive' else std_rooms
        if is_single_mode:
            target_map[r_id] = 1
        else:
            target_map[r_id] = len(r_beds)

    norm_type = _normalize_room_type_pref(room_type)
    if norm_type == 'Executive':
        physical_rooms_count = len(exec_rooms)
        physical_beds_count = sum(exec_rooms.values())
    elif norm_type == 'Standard':
        physical_rooms_count = len(std_rooms)
        physical_beds_count = sum(std_rooms.values())
    else:
        physical_rooms_count = len(exec_rooms) + len(std_rooms)
        physical_beds_count = sum(exec_rooms.values()) + sum(std_rooms.values())

    pending_breakdown = get_pending_rooms_breakdown(
        check_in,
        check_out,
        exclude_to_assignment_id=exclude_to_assignment_id,
        exclude_booking_request_id=exclude_booking_request_id,
    )
    adjusted = compute_quota_adjusted_counts(
        list(exec_rooms.values()),
        list(std_rooms.values()),
        pending_breakdown,
        room_type=room_type,
    )
    adjusted['physical_available_rooms_count'] = physical_rooms_count
    adjusted['physical_available_beds_count'] = physical_beds_count
    adjusted['pending_breakdown'] = pending_breakdown
    return adjusted


@transaction.atomic
def create_reservation_atomic(
    guest_name,
    room,
    bed,
    check_in,
    check_out,
    booking_request=None,
    to_assignment=None,
    guest_wa='',
    gender='',
    institution='',
    training_name='',
    extra_bed=False,
    source='Internal',
    by_user=None,
    occupy_now=None
):
    """
    Membuat reservasi secara atomik dengan lock dan pembuatan BedNight.
    Mencegah bentrok pemesanan pada bed yang sama di tanggal yang sama.
    Jika occupy_now=None, status keterisian bed ditentukan otomatis berdasarkan
    tanggal masuk dan jam check-in operasional (BookingSetting).
    """
    if check_in >= check_out:
        raise ValidationError("Tanggal Check-Out harus lebih besar dari Tanggal Check-In.")

    # Kunci baris bed agar transaksi lain menunggu (Pencegahan Race Condition)
    locked_bed = Bed.objects.select_for_update().select_related('room', 'room__building').get(id=bed.id)

    # Validasi aturan B2: Arjuna-102 hanya Single Bed (Bed A)
    if locked_bed.room.single_bed_only and locked_bed.code.upper() == 'B':
        raise ValidationError("Kamar ini hanya mendukung Single Bed. Tidak dapat menempatkan di Bed B.")

    # Hitung daftar tanggal
    current_date = check_in
    nights = []
    while current_date < check_out:
        nights.append(current_date)
        current_date += timedelta(days=1)

    # Cek apakah ada tanggal yang bentrok (abaikan reservasi yang sudah Batal/Selesai)
    conflicts = (
        BedNight.objects.filter(bed=locked_bed, date__in=nights)
        .exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .exists()
    )
    if conflicts:
        raise ValidationError(f"Bed {locked_bed} sudah dipesan pada rentang tanggal tersebut (Konflik Jadwal).")

    # Hapus BedNight lama yang berstatus Batal/Selesai pada tanggal yang sama agar tidak terkena unique_together
    BedNight.objects.filter(
        bed=locked_bed,
        date__in=nights,
        reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
    ).delete()

    # Buat Reservasi
    reservation = Reservation.objects.create(
        booking_request=booking_request,
        to_assignment=to_assignment,
        guest_name=guest_name,
        guest_wa=guest_wa,
        room=locked_bed.room,
        room_type=locked_bed.room.building.room_type,
        bed=locked_bed,
        check_in=check_in,
        check_out=check_out,
        status=Reservation.STATUS_CHOICES[1][0],  # Sudah Dikonfirmasi
        source=source,
        gender=gender,
        institution=institution,
        training_name=training_name,
        extra_bed=extra_bed
    )

    # Buat entri BedNight untuk setiap malam
    bed_nights = [
        BedNight(bed=locked_bed, date=date, reservation=reservation)
        for date in nights
    ]
    BedNight.objects.bulk_create(bed_nights)

    # Evaluasi apakah bed langsung di-check-in / diisi sekarang ke Mapping Room
    setting = BookingSetting.get_settings()
    now = timezone.localtime()

    if occupy_now is not None:
        should_occupy = bool(occupy_now)
    else:
        # Penghuni otomatis masuk ke Mapping Room hanya jika tanggal & jam check-in sudah tiba,
        # belum melewati batas jam check-out, dan fitur Auto Check-In aktif.
        is_current_period, _, _ = evaluate_reservation_schedule(reservation, setting=setting, now=now)
        should_occupy = bool(is_current_period and setting.auto_checkin_enabled)

    if should_occupy:
        locked_bed.is_occupied = True
        locked_bed.current_occupant = guest_name
        locked_bed.save()
        refresh_room_occupancy(locked_bed.room)

        RoomHistory.objects.create(
            room=locked_bed.room,
            bed=locked_bed,
            occupant_name=guest_name,
            action=f"Check-In ({reservation.code}): {check_in.strftime('%d/%m/%Y')} {setting.check_in_time.strftime('%H:%M')} - {check_out.strftime('%d/%m/%Y')} {setting.check_out_time.strftime('%H:%M')}"[:100],
            by_user=by_user if (by_user and getattr(by_user, 'is_authenticated', False)) else None
        )
    else:
        # Check-in terjadwal otomatis sesuai tanggal dan jam masuk (Aturan Auto Check-In)
        RoomHistory.objects.create(
            room=locked_bed.room,
            bed=locked_bed,
            occupant_name=guest_name,
            action=f"Terjadwal ({reservation.code}): {check_in.strftime('%d/%m/%Y')} {setting.check_in_time.strftime('%H:%M')} - {check_out.strftime('%d/%m/%Y')} {setting.check_out_time.strftime('%H:%M')}"[:100],
            by_user=by_user if (by_user and getattr(by_user, 'is_authenticated', False)) else None
        )

    # Kirim notifikasi WA jika ada nomor tujuan yang valid (Aturan B5)
    if guest_wa and str(guest_wa).strip() not in ('', '-') and clean_target_destination(guest_wa):
        msg = (
            f"Halo {guest_name}, reservasi Anda di Asrama BP3 Curug telah BERHASIL dikonfirmasi.\n"
            f"Kode Reservasi: {reservation.code}\n"
            f"Kamar: {locked_bed.room.key} (Bed {locked_bed.code})\n"
            f"Periode: {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}.\n"
            f"{RESIDENT_PORTAL_WA_FOOTER}"
        )
        send_whatsapp_notification(guest_wa, msg, booking_code=reservation.code)

    return reservation


def process_auto_checkin_checkout(now=None, force=False):
    """
    Menjalankan proses otomatisasi Check-In dan Check-Out berdasarkan
    jadwal reservasi dan pengaturan jam operasional (BookingSetting).
    - Auto Check-Out: Penghuni yang masa sewanya sudah berakhir otomatis di-checkout (status 'Selesai',
      bed dikosongkan, entri ActualCheckout & RoomHistory dicatat, BedNight dihapus, okupansi di-refresh).
    - Auto Check-In: Tamu yang reservasinya berstatus 'Sudah Dikonfirmasi' otomatis di-checkin saat tanggal
      masuk tiba (sesuai check_in_time), bed ditandai terisi dan okupansi di-refresh.
    """
    global _last_auto_sync_mono, _last_auto_sync_date, _last_auto_sync_stamp
    from display.models import ChangeStamp

    is_auto_call = (now is None and not force and 'test' not in sys.argv)
    if now is None:
        now = timezone.localtime()
    elif timezone.is_aware(now):
        now = timezone.localtime(now)

    today = now.date()
    current_time = now.time()

    if is_auto_call:
        mono_now = time.monotonic()
        if _last_auto_sync_date == today and (mono_now - _last_auto_sync_mono) < 20.0:
            return {'checkout_count': 0, 'checkin_count': 0, 'cleared_count': 0, 'throttled': True}
        _last_auto_sync_mono = mono_now
        _last_auto_sync_date = today

    setting = BookingSetting.get_settings()
    checkout_count = 0
    checkin_count = 0
    cleared_count = 0
    affected_rooms = set()

    # 1. AUTO CHECK-OUT
    if setting.auto_checkout_enabled:
        # Reservasi aktif (Sudah Dikonfirmasi) dengan tanggal check_out <= today
        active_rsvs = Reservation.objects.filter(
            status='Sudah Dikonfirmasi',
            check_out__lte=today
        ).select_related('room', 'bed')

        for rsv in active_rsvs:
            if rsv.check_out > today:
                continue
            # Jika check_out == today, hanya proses jika current_time >= check_out_time
            if rsv.check_out == today and current_time < setting.check_out_time:
                continue

            # Kosongkan bed jika ditempati oleh tamu ini (atau terhubung ke reservasi ini)
            if rsv.bed:
                bed = rsv.bed
                bed.is_occupied = False
                bed.current_occupant = ''
                bed.save()

            if rsv.room and rsv.bed:
                ActualCheckout.objects.create(
                    reservation=rsv,
                    room=rsv.room,
                    bed=rsv.bed,
                    guest_name=rsv.guest_name,
                    check_in=rsv.check_in,
                    scheduled_checkout=rsv.check_out,
                    source='Auto_Checkout',
                    checked_out_by=None,
                    note='Checkout otomatis sistem (masa sewa berakhir)'
                )
                RoomHistory.objects.create(
                    room=rsv.room,
                    bed=rsv.bed,
                    occupant_name=rsv.guest_name,
                    action=f"Auto Check-Out ({rsv.code})",
                    by_user=None
                )

            rsv.status = 'Selesai'
            rsv.save()
            BedNight.objects.filter(reservation=rsv).delete()

            if rsv.room:
                affected_rooms.add(rsv.room)
            checkout_count += 1

        # Sinkronisasi status TOAssignment yang sudah lewat check_out
        expired_tos = TOAssignment.objects.filter(
            status=TOAssignment.STATUS_KONFIRMASI,
            check_out__lte=today
        )
        for to in expired_tos:
            if to.check_out == today and current_time < setting.check_out_time:
                continue
            to.status = TOAssignment.STATUS_SELESAI
            to.save()

    # 2. AUTO CHECK-IN & SINKRONISASI DAFTAR RESERVASI KAMAR AKTIF KE MAPPING ROOM
    # Hanya reservasi berstatus 'Sudah Dikonfirmasi' yang sudah tiba tanggal & jam check-in
    # serta belum melewati batas tanggal & jam check-out sesuai BookingSetting.
    confirmed_rsvs = (
        Reservation.objects.filter(
            status='Sudah Dikonfirmasi',
            check_in__lte=today,
            check_out__gte=today
        )
        .select_related('room', 'bed')
        .order_by('check_in', 'id')
    )

    active_rsv_by_bed = {}
    for rsv in confirmed_rsvs:
        if not rsv.bed_id:
            continue
        is_active_now, _, _ = evaluate_reservation_schedule(rsv, setting=setting, now=now)
        if not is_active_now:
            continue

        if rsv.bed_id not in active_rsv_by_bed:
            active_rsv_by_bed[rsv.bed_id] = rsv

    if setting.auto_checkin_enabled:
        for bed_id, rsv in active_rsv_by_bed.items():
            bed = rsv.bed
            if not bed:
                continue

            if not bed.is_occupied or bed.current_occupant != rsv.guest_name:
                bed.is_occupied = True
                bed.current_occupant = rsv.guest_name
                bed.save()
                if rsv.room:
                    affected_rooms.add(rsv.room)
                RoomHistory.objects.create(
                    room=rsv.room,
                    bed=bed,
                    occupant_name=rsv.guest_name,
                    action=f"Auto Check-In ({rsv.code})",
                    by_user=None
                )
                checkin_count += 1
            elif bed.is_occupied and rsv.room and (
                rsv.room.status != Room.STATUS_TERISI or rsv.guest_name not in (rsv.room.occupant_summary or '')
            ):
                affected_rooms.add(rsv.room)

    # Kosongkan bed yang sebelumnya keliru terisi oleh tamu dari reservasi yang BELUM masuk
    # tanggal/jam check-in atau sudah tidak aktif
    active_rsv_ids = [r.id for r in active_rsv_by_bed.values()]
    occupied_beds = Bed.objects.filter(is_occupied=True).select_related('room')
    for b in occupied_beds:
        if b.id not in active_rsv_by_bed:
            occ_name = (b.current_occupant or '').strip()
            should_clear = False
            if occ_name:
                has_inactive_rsv = Reservation.objects.filter(
                    bed=b,
                    guest_name__iexact=occ_name
                ).exclude(id__in=active_rsv_ids).exists()
                if has_inactive_rsv:
                    should_clear = True

            if not should_clear:
                has_pending_rsv_this_bed = Reservation.objects.filter(
                    bed=b,
                    status='Sudah Dikonfirmasi',
                    check_in__gte=today
                ).exclude(id__in=active_rsv_ids).exists()
                if has_pending_rsv_this_bed:
                    if not occ_name or Reservation.objects.filter(
                        bed=b,
                        guest_name__iexact=occ_name
                    ).exclude(id__in=active_rsv_ids).exists():
                        should_clear = True

            if should_clear:
                b.is_occupied = False
                b.current_occupant = ''
                b.save()
                if b.room:
                    affected_rooms.add(b.room)
                cleared_count += 1

    # Pastikan setiap kamar yang memiliki bed terisi berstatus 'terisi' di Mapping Room
    for rm in Room.objects.filter(beds__is_occupied=True).exclude(status=Room.STATUS_TERISI).distinct():
        affected_rooms.add(rm)

    # Sinkronisasi status okupansi kamar yang terdampak
    for room in affected_rooms:
        refresh_room_occupancy(room)

    # 3. Otomatis hapus akun pengguna penghuni yang masa sewanya sudah habis
    try:
        from accounts.services import cleanup_expired_resident_accounts
        cleanup_expired_resident_accounts(today=today)
    except Exception:
        pass

    if checkout_count > 0 or checkin_count > 0 or cleared_count > 0:
        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

    return {
        'checkout_count': checkout_count,
        'checkin_count': checkin_count,
        'cleared_count': cleared_count,
    }
