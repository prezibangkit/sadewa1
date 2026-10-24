from django.db import transaction
from django.core.exceptions import ValidationError
from django.utils import timezone
from datetime import timedelta
from rooms.models import Room, Bed, Building
from .models import Reservation, BedNight, BookingRequest, ActualCheckout
from notifications.services import send_whatsapp_notification


def get_available_beds(check_in, check_out, room_type=None, building_id=None):
    """
    Mengambil daftar bed yang tersedia pada rentang tanggal check_in s.d check_out.
    """
    # Ambil semua tanggal dalam rentang menginap (malam ke malam)
    current_date = check_in
    nights = []
    while current_date < check_out:
        nights.append(current_date)
        current_date += timedelta(days=1)

    # Bed yang sudah terisi di rentang tanggal tersebut
    occupied_bed_ids = BedNight.objects.filter(date__in=nights).values_list('bed_id', flat=True).distinct()

    # Query bed yang kamarnya aktif dan gedungnya visible
    beds_query = Bed.objects.select_related('room', 'room.building').exclude(id__in=occupied_bed_ids)
    beds_query = beds_query.exclude(room__status__in=[Room.STATUS_RUSAK, Room.STATUS_HOLD])
    beds_query = beds_query.filter(room__building__visible=True)

    if room_type:
        beds_query = beds_query.filter(room__building__room_type=room_type)
    if building_id:
        beds_query = beds_query.filter(room__building_id=building_id)

    return beds_query


@transaction.atomic
def create_reservation_atomic(
    guest_name,
    room,
    bed,
    check_in,
    check_out,
    booking_request=None,
    guest_wa='',
    gender='',
    institution='',
    training_name='',
    extra_bed=False,
    source='Internal'
):
    """
    Membuat reservasi secara atomik dengan lock dan pembuatan BedNight.
    Mencegah bentrok pemesanan pada bed yang sama di tanggal yang sama.
    """
    if check_in >= check_out:
        raise ValidationError("Tanggal Check-Out harus lebih besar dari Tanggal Check-In.")

    # Kunci baris bed agar transaksi lain menunggu (Pencegahan Race Condition)
    locked_bed = Bed.objects.select_for_update().get(id=bed.id)

    # Validasi aturan B2: Arjuna-102 hanya Single Bed (Bed A)
    if locked_bed.room.single_bed_only and locked_bed.code.upper() == 'B':
        raise ValidationError("Kamar ini hanya mendukung Single Bed. Tidak dapat menempatkan di Bed B.")

    # Hitung daftar tanggal
    current_date = check_in
    nights = []
    while current_date < check_out:
        nights.append(current_date)
        current_date += timedelta(days=1)

    # Cek apakah ada tanggal yang bentrok
    conflicts = BedNight.objects.filter(bed=locked_bed, date__in=nights).exists()
    if conflicts:
        raise ValidationError(f"Bed {locked_bed} sudah dipesan pada rentang tanggal tersebut (Konflik Jadwal).")

    # Buat Reservasi
    reservation = Reservation.objects.create(
        booking_request=booking_request,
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

    # Update status kamar jika tanggal check-in adalah hari ini
    today = timezone.localdate() if hasattr(timezone, 'localdate') else check_in
    if check_in <= today <= check_out:
        locked_bed.is_occupied = True
        locked_bed.current_occupant = guest_name
        locked_bed.save()

        locked_bed.room.status = Room.STATUS_TERISI
        locked_bed.room.save()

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
