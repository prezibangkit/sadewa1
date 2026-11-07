from django.db import transaction
from django.db.models import Q
from django.core.exceptions import ValidationError
from django.utils import timezone
from datetime import timedelta
from rooms.models import Room, Bed, Building, RoomHistory
from rooms.views import refresh_room_occupancy
from .models import Reservation, BedNight, BookingRequest, ActualCheckout, TOAssignment, BookingSetting
from notifications.services import send_whatsapp_notification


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
    occupied_bed_ids = occupied_bed_qs.values_list('bed_id', flat=True).distinct()

    # Kamar yang sudah dialokasikan ke TOAssignment berstatus Sudah Dikonfirmasi pada rentang tanggal bersinggungan
    to_qs = TOAssignment.objects.filter(
        status=TOAssignment.STATUS_KONFIRMASI,
        check_in__lt=check_out,
        check_out__gt=check_in,
    )
    if exclude_to_assignment_id:
        to_qs = to_qs.exclude(id=exclude_to_assignment_id)
    allocated_to_room_ids = to_qs.values_list('rooms__id', flat=True).distinct()

    # Bed yang sedang terisi manual tanpa reservasi aktif (misal dari Mapping Kamar langsung)
    beds_with_active_rsv_qs = (
        BedNight.objects.exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
    )
    if exclude_reservation_id:
        beds_with_active_rsv_qs = beds_with_active_rsv_qs.exclude(reservation_id=exclude_reservation_id)
    beds_with_active_rsv = beds_with_active_rsv_qs.values_list('bed_id', flat=True).distinct()
    manually_occupied_bed_ids = (
        Bed.objects.filter(is_occupied=True)
        .exclude(id__in=beds_with_active_rsv)
        .values_list('id', flat=True)
    )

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

    # Evaluasi apakah bed langsung di-check-in / diisi sekarang
    setting = BookingSetting.get_settings()
    now = timezone.localtime()
    today = now.date()
    current_time = now.time()

    if occupy_now is not None:
        should_occupy = bool(occupy_now)
    else:
        if setting.auto_checkin_enabled:
            # Check-in otomatis jika tanggal masuk sudah tiba dan waktu sudah mencapai jam check-in
            checkin_due = (check_in < today) or (check_in == today and current_time >= setting.check_in_time)
            # Pastikan juga belum lewat masa check-out
            not_expired = (check_out > today) or (check_out == today and current_time < setting.check_out_time)
            should_occupy = checkin_due and not_expired
        else:
            should_occupy = True

    if should_occupy:
        locked_bed.is_occupied = True
        locked_bed.current_occupant = guest_name
        locked_bed.save()
        refresh_room_occupancy(locked_bed.room)

        RoomHistory.objects.create(
            room=locked_bed.room,
            bed=locked_bed,
            occupant_name=guest_name,
            action=f"Pemesanan / Check-In ({reservation.code}): {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}",
            by_user=by_user if (by_user and getattr(by_user, 'is_authenticated', False)) else None
        )
    else:
        # Check-in terjadwal otomatis sesuai tanggal masuk (Aturan Auto Check-In)
        RoomHistory.objects.create(
            room=locked_bed.room,
            bed=locked_bed,
            occupant_name=guest_name,
            action=f"Pemesanan Terkonfirmasi ({reservation.code}): Jadwal Masuk {check_in.strftime('%d/%m/%Y')} (Pkl {setting.check_in_time.strftime('%H:%M')}) s.d {check_out.strftime('%d/%m/%Y')}",
            by_user=by_user if (by_user and getattr(by_user, 'is_authenticated', False)) else None
        )

    # Kirim notifikasi WA jika ada nomor tujuan (Aturan B5)
    if guest_wa:
        msg = (
            f"Halo {guest_name}, reservasi Anda di Asrama BP3 Curug telah BERHASIL dikonfirmasi.\n"
            f"Kode Reservasi: {reservation.code}\n"
            f"Kamar: {locked_bed.room.key} (Bed {locked_bed.code})\n"
            f"Periode: {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}."
        )
        send_whatsapp_notification(guest_wa, msg, booking_code=reservation.code)

    return reservation


def process_auto_checkin_checkout(now=None):
    """
    Menjalankan proses otomatisasi Check-In dan Check-Out berdasarkan
    jadwal reservasi dan pengaturan jam operasional (BookingSetting).
    - Auto Check-Out: Penghuni yang masa sewanya sudah berakhir otomatis di-checkout (status 'Selesai',
      bed dikosongkan, entri ActualCheckout & RoomHistory dicatat, BedNight dihapus, okupansi di-refresh).
    - Auto Check-In: Tamu yang reservasinya berstatus 'Sudah Dikonfirmasi' otomatis di-checkin saat tanggal
      masuk tiba (sesuai check_in_time), bed ditandai terisi dan okupansi di-refresh.
    """
    from display.models import ChangeStamp

    if now is None:
        now = timezone.localtime()

    today = now.date()
    current_time = now.time()

    setting = BookingSetting.get_settings()
    checkout_count = 0
    checkin_count = 0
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

    # 2. AUTO CHECK-IN
    if setting.auto_checkin_enabled:
        # Reservasi berstatus 'Sudah Dikonfirmasi' dengan tanggal check_in <= today
        confirmed_rsvs = Reservation.objects.filter(
            status='Sudah Dikonfirmasi',
            check_in__lte=today
        ).select_related('room', 'bed')

        for rsv in confirmed_rsvs:
            # Jika hari ini adalah tanggal check_in, periksa apakah sudah mencapai jam check_in_time
            if rsv.check_in == today and current_time < setting.check_in_time:
                continue
            # Lewati jika sudah kedaluwarsa (akan/sudah ditangani oleh auto-checkout)
            if rsv.check_out < today or (rsv.check_out == today and current_time >= setting.check_out_time):
                continue

            if rsv.bed:
                bed = rsv.bed
                # Jika bed belum ditandai terisi oleh tamu ini
                if not bed.is_occupied or bed.current_occupant != rsv.guest_name:
                    bed.is_occupied = True
                    bed.current_occupant = rsv.guest_name
                    bed.save()
                    if rsv.room:
                        affected_rooms.add(rsv.room)
                    RoomHistory.objects.create(
                        room=rsv.room,
                        bed=rsv.bed,
                        occupant_name=rsv.guest_name,
                        action=f"Auto Check-In ({rsv.code})",
                        by_user=None
                    )
                    checkin_count += 1

    # Sinkronisasi status okupansi kamar yang terdampak
    for room in affected_rooms:
        refresh_room_occupancy(room)

    # 3. Otomatis hapus akun pengguna penghuni yang masa sewanya sudah habis
    try:
        from accounts.services import cleanup_expired_resident_accounts
        cleanup_expired_resident_accounts(today=today)
    except Exception:
        pass

    if checkout_count > 0 or checkin_count > 0:
        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

    return {
        'checkout_count': checkout_count,
        'checkin_count': checkin_count,
    }
