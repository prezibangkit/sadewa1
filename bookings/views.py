from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from datetime import datetime
from .models import BookingRequest, Reservation, BedNight, ActualCheckout, TOAssignment
from .services import get_available_beds, create_reservation_atomic
from rooms.models import Room, Bed, Building
from billing.models import InvoiceMeta, RoomTariff
from display.models import ChangeStamp
from notifications.services import send_whatsapp_notification


class CheckAvailabilityAPIView(APIView):
    """
    Cek ketersediaan kamar/bed per tanggal (F-PK-2).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        from_str = request.query_params.get('from')
        to_str = request.query_params.get('to')
        room_type = request.query_params.get('room_type')

        if not from_str or not to_str:
            return Response({'error': 'Parameter from dan to (YYYY-MM-DD) wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            check_in = datetime.strptime(from_str, '%Y-%m-%d').date()
            check_out = datetime.strptime(to_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Format tanggal salah. Gunakan YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)

        beds = get_available_beds(check_in, check_out, room_type=room_type)
        result = [
            {
                'bed_id': b.id,
                'bed_code': b.code,
                'room_id': b.room.id,
                'room_key': b.room.key,
                'building': b.room.building.name,
                'room_type': b.room.building.room_type,
            }
            for b in beds
        ]
        return Response({'available_count': len(result), 'beds': result})


class PublicBookingAPIView(APIView):
    """
    Formulir pemesanan eksternal publik (F-PK-3).
    Status awal: Menunggu. Notifikasi WA dikirim ke operator (B5).
    """
    permission_classes = [AllowAny]

    def post(self, request):
        name = request.data.get('requester_name')
        wa = request.data.get('requester_wa')
        nik = request.data.get('requester_nik', '')
        instansi = request.data.get('institution_address', '')
        rooms_requested = int(request.data.get('rooms_requested', 1))
        room_type = request.data.get('room_type_preference', 'Standard')
        check_in_str = request.data.get('check_in')
        check_out_str = request.data.get('check_out')
        note = request.data.get('note', '')

        if not all([name, wa, check_in_str, check_out_str]):
            return Response({'error': 'Nama, WhatsApp, tanggal check-in dan check-out wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            check_in = datetime.strptime(check_in_str, '%Y-%m-%d').date()
            check_out = datetime.strptime(check_out_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Format tanggal tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)

        if check_in >= check_out:
            return Response({'error': 'Tanggal Check-Out harus setelah Check-In.'}, status=status.HTTP_400_BAD_REQUEST)

        booking = BookingRequest.objects.create(
            requester_name=name,
            requester_wa=wa,
            requester_nik=nik,
            institution_address=instansi,
            rooms_requested=rooms_requested,
            room_type_preference=room_type,
            check_in=check_in,
            check_out=check_out,
            note=note,
            status=BookingRequest.STATUS_MENUNGGU,
            source='Publik'
        )

        # Kirim notifikasi WA konfirmasi penerimaan pesanan
        msg = (
            f"Terima kasih {name}. Permohonan sewa kamar Asrama BP3 Curug telah kami terima.\n"
            f"Kode Pemesanan: {booking.code}\n"
            f"Status: Menunggu Konfirmasi Petugas.\n"
            f"Periode: {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}."
        )
        send_whatsapp_notification(wa, msg, booking_code=booking.code)

        ChangeStamp.bump('sync')
        return Response({
            'message': 'Pemesanan berhasil dikirim. Petugas kami akan segera menghubungi Anda.',
            'booking_code': booking.code,
        })


class ConfirmBookingWithRoomAPIView(APIView):
    """
    Konfirmasi pemesanan eksternal dengan memilih kamar & bed (F-PK-4).
    Atomic reservation creation with collision protection (B4, F-PK-7).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        booking = get_object_or_404(BookingRequest, pk=pk)
        bed_id = request.data.get('bed_id')
        extra_bed = bool(request.data.get('extra_bed', False))

        if not bed_id:
            return Response({'error': 'Pilih bed untuk konfirmasi pemesanan.'}, status=status.HTTP_400_BAD_REQUEST)

        bed = get_object_or_404(Bed, pk=bed_id)

        try:
            reservation = create_reservation_atomic(
                guest_name=booking.requester_name,
                room=bed.room,
                bed=bed,
                check_in=booking.check_in,
                check_out=booking.check_out,
                booking_request=booking,
                guest_wa=booking.requester_wa,
                institution=booking.institution_address,
                extra_bed=extra_bed,
                source='Pemesanan Eksternal'
            )

            # Buat Invoice Otomatis
            tariff = RoomTariff.objects.filter(is_active=True).first()
            rate = 0
            extra_price = 0
            if tariff:
                rate = tariff.executive if bed.room.building.room_type == 'Executive' else tariff.standard
                extra_price = tariff.extra_bed

            nights = (booking.check_out - booking.check_in).days
            InvoiceMeta.objects.create(
                reservation=reservation,
                night_count=max(1, nights),
                room_rate=rate,
                extra_bed_count=1 if extra_bed else 0,
                extra_bed_price=extra_price,
            )

            booking.status = BookingRequest.STATUS_KONFIRMASI
            booking.save()

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            return Response({
                'message': f"Pemesanan berhasil dikonfirmasi ke kamar {bed.room.key} (Bed {bed.code}).",
                'reservation_code': reservation.code,
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class BookingStatusUpdateAPIView(APIView):
    """
    Update status pemesanan (Menunggu, Sudah Dikonfirmasi, Check Out Dipercepat, Batal) (B3).
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        booking = get_object_or_404(BookingRequest, pk=pk)
        new_status = request.data.get('status')

        if new_status in dict(BookingRequest.STATUS_CHOICES):
            booking.status = new_status
            booking.save()
            ChangeStamp.bump('sync')
            return Response({'message': f"Status pemesanan diubah menjadi {new_status}."})

        return Response({'error': 'Status tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)


# Web Views
def public_booking_page(request):
    """
    Halaman publik untuk pemesanan sewa asrama BP3 Curug (F-PK-3).
    """
    return render(request, 'bookings/public_form.html')


@login_required
def booking_list_view(request):
    """
    Daftar seluruh pemesanan dan reservasi kamar.
    """
    requests_list = BookingRequest.objects.all()[:50]
    reservations = Reservation.objects.select_related('room', 'bed', 'room__building').all()[:50]
    return render(request, 'bookings/list.html', {
        'requests': requests_list,
        'reservations': reservations,
    })


@login_required
def actual_checkout_view(request):
    """
    Formulir & riwayat checkout aktual (Aturan B6).
    """
    if request.method == 'POST':
        reservation_id = request.POST.get('reservation_id')
        rsv = get_object_or_404(Reservation, pk=reservation_id)
        
        # Kosongkan bed
        bed = rsv.bed
        bed.is_occupied = False
        bed.current_occupant = ''
        bed.save()

        # Update room status bila tidak ada bed lain terisi
        other_occupied = Bed.objects.filter(room=rsv.room, is_occupied=True).exists()
        if not other_occupied:
            rsv.room.status = Room.STATUS_TERSEDIA
            rsv.room.occupant_summary = ''
            rsv.room.save()

        # Buat entri Checkout Aktual (B6)
        ActualCheckout.objects.create(
            reservation=rsv,
            room=rsv.room,
            bed=rsv.bed,
            guest_name=rsv.guest_name,
            check_in=rsv.check_in,
            scheduled_checkout=rsv.check_out,
            checked_out_by=request.user,
            note=request.POST.get('note', '')
        )

        rsv.status = 'Selesai'
        rsv.save()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        messages.success(request, f"Tamu {rsv.guest_name} berhasil checkout dari {rsv.room.key}.")
        return redirect('actual_checkout')

    active_reservations = Reservation.objects.filter(status='Sudah Dikonfirmasi').select_related('room', 'bed')
    checkout_logs = ActualCheckout.objects.select_related('room', 'bed', 'checked_out_by').all()[:50]
    return render(request, 'bookings/actual_checkout.html', {
        'active_reservations': active_reservations,
        'checkout_logs': checkout_logs,
    })
