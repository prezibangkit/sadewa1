from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.authentication import SessionAuthentication
from rest_framework import status


class CsrfExemptSessionAuthentication(SessionAuthentication):
    def enforce_csrf(self, request):
        return
from django.shortcuts import render, get_object_or_404, redirect
from django.http import Http404, HttpResponse
from django.core.exceptions import ValidationError
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import models, transaction
from django.db.models import Q, Case, When, IntegerField
from django.utils import timezone
from datetime import datetime, timedelta
import json
from .models import BookingRequest, Reservation, BedNight, ActualCheckout, TOAssignment, BookingSetting
from .services import get_available_beds, create_reservation_atomic, process_auto_checkin_checkout
from .qr_generator import generate_qr_png_bytes
from rooms.models import Room, Bed, Building, RoomHistory
from rooms.views import refresh_room_occupancy
from access.permissions import can_view, can_do
from billing.models import InvoiceMeta, RoomTariff
from display.models import ChangeStamp
from notifications.models import InAppNotification
from notifications.services import send_whatsapp_notification
from .export_utils import generate_to_participants_excel, generate_to_participants_pdf, clean_filename


def _get_or_create_active_tariff():
    tariff = RoomTariff.objects.filter(is_active=True).first()
    if not tariff:
        tariff = RoomTariff.objects.create()
    return tariff


def _create_invoice_for_reservation(reservation, bed, check_in, check_out, extra_bed=False):
    tariff = _get_or_create_active_tariff()
    rate = tariff.executive if bed.room.building.room_type == 'Executive' else tariff.standard
    extra_price = tariff.extra_bed

    nights = max(1, (check_out - check_in).days)
    inv, created = InvoiceMeta.objects.get_or_create(
        reservation=reservation,
        defaults={
            'night_count': nights,
            'room_rate': rate,
            'extra_bed_count': 1 if extra_bed else 0,
            'extra_bed_price': extra_price,
        }
    )
    if not created and inv.room_rate == 0:
        inv.room_rate = rate
        inv.extra_bed_price = extra_price
        inv.night_count = nights
        inv.save()
    return inv


def _serialize_booking_status(booking):
    reservations = list(
        booking.reservations.select_related('room', 'bed', 'room__building').all()
    )
    total_tagihan = 0
    subtotal_tagihan = 0
    admin_fee_tagihan = 0
    deposit_tagihan = 0
    allocated_rooms = []
    reservation_codes = []
    invoice_numbers = []
    paid_statuses = []

    for rsv in reservations:
        inv = _create_invoice_for_reservation(
            rsv, rsv.bed, rsv.check_in, rsv.check_out, extra_bed=rsv.extra_bed
        )
        total_tagihan += int(inv.total_due)
        subtotal_tagihan += int(inv.subtotal)
        admin_fee_tagihan += int(inv.admin_fee)
        deposit_tagihan += int(inv.deposit)
        allocated_rooms.append({
            'building': rsv.room.building.name,
            'room_key': rsv.room.key,
            'room_number': rsv.room.number,
            'bed_code': rsv.bed.code,
            'room_type': rsv.room.building.room_type,
            'reservation_code': rsv.code,
            'invoice_number': inv.invoice_number,
            'night_count': inv.night_count,
            'room_rate': int(inv.room_rate),
            'extra_bed': rsv.extra_bed or (inv.extra_bed_count > 0),
            'extra_bed_count': inv.extra_bed_count,
            'extra_bed_price': int(inv.extra_bed_price) if (rsv.extra_bed or inv.extra_bed_count > 0) else 0,
            'subtotal': int(inv.subtotal),
            'total_due': int(inv.total_due),
            'paid_status': inv.paid_status,
        })
        reservation_codes.append(rsv.code)
        invoice_numbers.append(inv.invoice_number)
        paid_statuses.append(inv.paid_status)

    is_confirmed = (booking.status == BookingRequest.STATUS_KONFIRMASI) and len(reservations) > 0
    all_lunas = len(paid_statuses) > 0 and all(p == InvoiceMeta.PAID_LUNAS for p in paid_statuses)

    return {
        'booking_code': booking.code,
        'reservation_codes': reservation_codes,
        'invoice_numbers': invoice_numbers,
        'requester_name': booking.requester_name,
        'requester_nik': booking.requester_nik,
        'requester_wa': booking.requester_wa,
        'institution_address': booking.institution_address or '-',
        'room_type_preference': booking.room_type_preference,
        'rooms_requested': booking.rooms_requested,
        'check_in': booking.check_in.strftime('%d/%m/%Y'),
        'check_out': booking.check_out.strftime('%d/%m/%Y'),
        'night_count': max(1, (booking.check_out - booking.check_in).days),
        'status': booking.status,
        'is_confirmed': is_confirmed,
        'allocated_rooms': allocated_rooms,
        'subtotal_tagihan': subtotal_tagihan,
        'admin_fee_tagihan': admin_fee_tagihan,
        'deposit_tagihan': deposit_tagihan,
        'total_tagihan': total_tagihan,
        'paid_status': InvoiceMeta.PAID_LUNAS if all_lunas else InvoiceMeta.PAID_BELUM,
        'invoice_url': f"/pesan-kamar/invoice/{booking.code}/",
        'invoice_download_url': f"/pesan-kamar/invoice/{booking.code}/?download=1",
    }


class CheckAvailabilityAPIView(APIView):
    """
    Cek ketersediaan kamar/bed per tanggal (F-PK-2).
    Mengembalikan daftar bed serta pengelompokan per Gedung -> Kamar -> Bed.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        from_str = request.query_params.get('from')
        to_str = request.query_params.get('to')
        room_type = request.query_params.get('room_type')
        building_id = request.query_params.get('building_id')
        exclude_to_id = request.query_params.get('exclude_to_id')

        if not from_str or not to_str:
            return Response({'error': 'Parameter from dan to (YYYY-MM-DD) wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            check_in = datetime.strptime(from_str, '%Y-%m-%d').date()
            check_out = datetime.strptime(to_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Format tanggal salah. Gunakan YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)

        if check_in >= check_out:
            return Response({
                'error': 'Tanggal Check-Out harus setelah Tanggal Check-In.',
                'available_count': 0,
                'available_rooms_count': 0,
                'beds': [],
                'buildings': [],
            }, status=status.HTTP_400_BAD_REQUEST)

        beds = get_available_beds(
            check_in, check_out, room_type=room_type, building_id=building_id, exclude_to_assignment_id=exclude_to_id
        )
        result = []
        buildings_map = {}

        for b in beds:
            b_item = {
                'bed_id': b.id,
                'bed_code': b.code,
                'room_id': b.room.id,
                'room_key': b.room.key,
                'room_number': b.room.number,
                'building_id': b.room.building.id,
                'building': b.room.building.name,
                'room_type': b.room.building.room_type,
            }
            result.append(b_item)

            bldg_id = b.room.building.id
            if bldg_id not in buildings_map:
                buildings_map[bldg_id] = {
                    'building_id': bldg_id,
                    'building_name': b.room.building.name,
                    'room_type': b.room.building.room_type,
                    'rooms_dict': {},
                }
            rooms_dict = buildings_map[bldg_id]['rooms_dict']
            r_id = b.room.id
            if r_id not in rooms_dict:
                rooms_dict[r_id] = {
                    'room_id': r_id,
                    'room_key': b.room.key,
                    'room_number': b.room.number,
                    'building_id': bldg_id,
                    'building_name': b.room.building.name,
                    'room_type': b.room.building.room_type,
                    'beds': [],
                }
            rooms_dict[r_id]['beds'].append({
                'bed_id': b.id,
                'bed_code': b.code,
            })

        buildings_list = []
        for bldg_data in buildings_map.values():
            rooms_list = list(bldg_data['rooms_dict'].values())
            buildings_list.append({
                'building_id': bldg_data['building_id'],
                'building_name': bldg_data['building_name'],
                'room_type': bldg_data['room_type'],
                'available_rooms_count': len(rooms_list),
                'rooms': rooms_list,
            })

        available_rooms_count = len({b['room_id'] for b in result})
        return Response({
            'available_count': len(result),
            'available_rooms_count': available_rooms_count,
            'beds': result,
            'buildings': buildings_list,
        })


class PublicBookingAPIView(APIView):
    """
    Formulir pemesanan eksternal publik (F-PK-3).
    Status awal untuk tautan publik SELALU 'Menunggu' (menunggu konfirmasi Admin/Petugas).
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        name = str(request.data.get('requester_name', '')).strip()
        wa = str(request.data.get('requester_wa', '')).strip()
        nik = str(request.data.get('requester_nik', '')).strip()
        instansi = str(request.data.get('institution_address', '')).strip()
        try:
            rooms_requested = max(1, int(request.data.get('rooms_requested', 1) or 1))
        except (ValueError, TypeError):
            rooms_requested = 1
        room_type = request.data.get('room_type_preference', 'Standard') or 'Standard'
        check_in_str = request.data.get('check_in')
        check_out_str = request.data.get('check_out')
        note = str(request.data.get('note', '')).strip()
        source = str(request.data.get('source', 'Publik')).strip() or 'Publik'

        if not all([name, wa, check_in_str, check_out_str]):
            return Response({'error': 'Nama, WhatsApp, tanggal check-in dan check-out wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)

        if source == 'Publik' and not nik:
            return Response({'error': 'Nomor KTP (NIK) wajib diisi (16 digit angka).'}, status=status.HTTP_400_BAD_REQUEST)

        if nik and (not nik.isdigit() or len(nik) != 16):
            return Response({'error': 'Nomor KTP (NIK) harus terdiri dari tepat 16 digit angka.'}, status=status.HTTP_400_BAD_REQUEST)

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
            source=source
        )

        # Notifikasi lonceng & WA otomatis ke staf & pemohon ditangani via notifications.signals

        ChangeStamp.bump('sync')
        return Response({
            'message': 'Permohonan pemesanan berhasil dikirim dan sedang menunggu konfirmasi Admin/Petugas.',
            'booking_code': booking.code,
            'status': booking.status,
        })


class PublicBookingStatusAPIView(APIView):
    """
    Cek status pemesanan dari halaman publik berdasarkan Kode Pemesanan (BK-...),
    Kode Reservasi (RSV-...), atau 16 digit Nomor KTP (NIK).
    Jika sudah dikonfirmasi, mengembalikan rincian kamar, total tagihan, dan link unduh INVOICE.
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        query = str(request.query_params.get('q', '')).strip()
        if not query:
            return Response(
                {'error': 'Masukkan Kode Pemesanan / Kode Reservasi atau 16 digit Nomor KTP (NIK).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        matched_bookings = []

        # 1. Cari berdasarkan Kode BookingRequest (mis. BK-XXXX)
        by_code = BookingRequest.objects.filter(code__iexact=query)
        if by_code.exists():
            matched_bookings = list(by_code)
        else:
            # 2. Cari berdasarkan Kode Reservasi (mis. RSV-XXXX)
            rsv = Reservation.objects.select_related('booking_request', 'room', 'bed', 'room__building').filter(code__iexact=query).first()
            if rsv and rsv.booking_request:
                matched_bookings = [rsv.booking_request]
            elif rsv:
                # Reservasi internal tanpa BookingRequest induk -> buatkan representasi status langsung
                inv = _create_invoice_for_reservation(rsv, rsv.bed, rsv.check_in, rsv.check_out, extra_bed=rsv.extra_bed)
                single_result = {
                    'booking_code': rsv.code,
                    'reservation_codes': [rsv.code],
                    'invoice_numbers': [inv.invoice_number],
                    'requester_name': rsv.guest_name,
                    'requester_nik': '-',
                    'requester_wa': rsv.guest_wa,
                    'institution_address': rsv.institution or '-',
                    'room_type_preference': rsv.room_type,
                    'rooms_requested': 1,
                    'check_in': rsv.check_in.strftime('%d/%m/%Y'),
                    'check_out': rsv.check_out.strftime('%d/%m/%Y'),
                    'night_count': inv.night_count,
                    'status': rsv.status,
                    'is_confirmed': rsv.status == BookingRequest.STATUS_KONFIRMASI,
                    'allocated_rooms': [{
                        'building': rsv.room.building.name,
                        'room_key': rsv.room.key,
                        'room_number': rsv.room.number,
                        'bed_code': rsv.bed.code,
                        'room_type': rsv.room.building.room_type,
                        'reservation_code': rsv.code,
                        'invoice_number': inv.invoice_number,
                        'night_count': inv.night_count,
                        'room_rate': int(inv.room_rate),
                        'extra_bed': rsv.extra_bed or (inv.extra_bed_count > 0),
                        'extra_bed_count': inv.extra_bed_count,
                        'extra_bed_price': int(inv.extra_bed_price) if (rsv.extra_bed or inv.extra_bed_count > 0) else 0,
                        'subtotal': int(inv.subtotal),
                        'total_due': int(inv.total_due),
                        'paid_status': inv.paid_status,
                    }],
                    'subtotal_tagihan': int(inv.subtotal),
                    'admin_fee_tagihan': int(inv.admin_fee),
                    'deposit_tagihan': int(inv.deposit),
                    'total_tagihan': int(inv.total_due),
                    'paid_status': inv.paid_status,
                    'invoice_url': f"/pesan-kamar/invoice/{rsv.code}/",
                    'invoice_download_url': f"/pesan-kamar/invoice/{rsv.code}/?download=1",
                }
                return Response({'count': 1, 'results': [single_result]})
            else:
                # 3. Cari berdasarkan NIK (Nomor KTP)
                by_nik = BookingRequest.objects.filter(requester_nik__iexact=query).order_by('-created_at')
                if by_nik.exists():
                    matched_bookings = list(by_nik)

        if not matched_bookings:
            return Response(
                {'error': f"Data pemesanan dengan Kode / NIK '{query}' tidak ditemukan."},
                status=status.HTTP_404_NOT_FOUND
            )

        results = [_serialize_booking_status(b) for b in matched_bookings]
        return Response({
            'count': len(results),
            'results': results,
        })


class ConfirmBookingWithRoomAPIView(APIView):
    """
    Konfirmasi pemesanan oleh Admin/Petugas dengan memilih Gedung & Nomor Kamar/Bed (F-PK-4).
    Mendukung alokasi 1 atau banyak kamar/bed sekaligus sesuai jumlah pesanan kamar.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        booking = get_object_or_404(BookingRequest, pk=pk)
        bed_id = request.data.get('bed_id')
        bed_ids = request.data.get('bed_ids')
        room_ids = request.data.get('room_ids')
        extra_bed = bool(request.data.get('extra_bed', False))

        selected_beds = []

        if bed_ids and isinstance(bed_ids, list):
            for bid in bed_ids:
                bed_obj = get_object_or_404(Bed.objects.select_related('room', 'room__building'), pk=bid)
                selected_beds.append(bed_obj)
        elif room_ids and isinstance(room_ids, list):
            avail_beds = list(get_available_beds(booking.check_in, booking.check_out))
            avail_by_room = {}
            for b in avail_beds:
                avail_by_room.setdefault(b.room_id, []).append(b)
            for rid in room_ids:
                rid_int = int(rid)
                room_beds = avail_by_room.get(rid_int)
                if not room_beds:
                    room_obj = Room.objects.filter(pk=rid_int).first()
                    room_label = room_obj.key if room_obj else str(rid)
                    return Response(
                        {'error': f"Kamar {room_label} tidak memiliki bed kosong pada periode tersebut."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                selected_beds.append(room_beds[0])
        elif bed_id:
            bed_obj = get_object_or_404(Bed.objects.select_related('room', 'room__building'), pk=bed_id)
            selected_beds.append(bed_obj)

        if not selected_beds:
            return Response(
                {'error': 'Silakan ceklist gedung dan pilih nomor kamar/bed untuk konfirmasi pemesanan.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        allocated_labels = []
        reservation_codes = []

        try:
            with transaction.atomic():
                for idx, bed in enumerate(selected_beds):
                    rsv = create_reservation_atomic(
                        guest_name=booking.requester_name,
                        room=bed.room,
                        bed=bed,
                        check_in=booking.check_in,
                        check_out=booking.check_out,
                        booking_request=booking,
                        guest_wa=booking.requester_wa,
                        institution=booking.institution_address,
                        training_name=booking.note,
                        extra_bed=extra_bed,
                        source='Pemesanan Eksternal',
                        by_user=request.user
                    )

                    _create_invoice_for_reservation(
                        rsv, bed, booking.check_in, booking.check_out, extra_bed=extra_bed
                    )
                    allocated_labels.append(f"{bed.room.key} (Bed {bed.code})")
                    reservation_codes.append(rsv.code)

                booking.status = BookingRequest.STATUS_KONFIRMASI
                booking.save()

            rooms_str = ', '.join(allocated_labels)

            if booking.created_by:
                try:
                    InAppNotification.objects.create(
                        title=f"Pesanan Kamar Dikonfirmasi: {booking.code}",
                        message=f"Pesanan kamar atas nama {booking.requester_name} ({booking.code}) telah DIKONFIRMASI oleh {request.user.get_full_name() or request.user.username}. Kamar dialokasikan: {rooms_str}.",
                        category=InAppNotification.CATEGORY_BOOKING,
                        link_url=f"/pesan-kamar/invoice/{reservation_codes[0]}/" if reservation_codes else "/pemesanan/daftar/",
                        recipient=booking.created_by,
                        target_role='TO' if str(getattr(booking.created_by, 'role', '')).lower() == 'to' else ''
                    )
                except Exception:
                    pass

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            return Response({
                'message': f"Pemesanan {booking.code} berhasil dikonfirmasi ke kamar: {rooms_str}. Kartu kamar kini telah terisi.",
                'reservation_code': reservation_codes[0],
                'reservation_codes': reservation_codes,
                'allocated_rooms': allocated_labels,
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

            if new_status == BookingRequest.STATUS_KONFIRMASI and booking.created_by:
                try:
                    InAppNotification.objects.create(
                        title=f"Pesanan Kamar Dikonfirmasi: {booking.code}",
                        message=f"Status pesanan kamar {booking.code} ({booking.requester_name}) telah diubah menjadi DIKONFIRMASI oleh {request.user.get_full_name() or request.user.username}.",
                        category=InAppNotification.CATEGORY_BOOKING,
                        link_url="/pemesanan/daftar/",
                        recipient=booking.created_by,
                        target_role='TO' if str(getattr(booking.created_by, 'role', '')).lower() == 'to' else ''
                    )
                except Exception:
                    pass

            # Jika status diubah menjadi Batal atau Check Out Dipercepat, kosongkan bed terkait jika ada
            if new_status in [BookingRequest.STATUS_BATAL, BookingRequest.STATUS_CHECKOUT_CEPAT]:
                for rsv in booking.reservations.filter(status=BookingRequest.STATUS_KONFIRMASI):
                    rsv.status = new_status
                    rsv.save()
                    bed = rsv.bed
                    bed.is_occupied = False
                    bed.current_occupant = ''
                    bed.save()
                    refresh_room_occupancy(rsv.room)

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')
            return Response({'message': f"Status pemesanan {booking.code} diubah menjadi {new_status}."})

        return Response({'error': 'Status tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)


class BookingDeleteAPIView(APIView):
    """
    API bagi Admin / Petugas untuk menghapus satu atau beberapa Permohonan Pemesanan Masuk (Eksternal / Tamu).
    Mendukung penghapusan massal (bulk) berdasarkan checklist ID yang dipilih.
    Membersihkan reservasi terkait, BedNight, dan melepaskan keterisian kamar/bed secara atomik.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):
        return self.delete(request, pk=pk)

    def delete(self, request, pk=None):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'tbl_booking_list', 'delete')
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang menghapus permohonan pemesanan.'},
                status=status.HTTP_403_FORBIDDEN
            )

        ids = request.data.get('ids') if isinstance(request.data, dict) else None
        if not ids and pk:
            ids = [pk]
        if not ids and isinstance(request.data, dict) and request.data.get('id'):
            ids = [request.data.get('id')]

        if not ids or not isinstance(ids, list):
            return Response(
                {'error': 'Silakan pilih atau checklist minimal satu permohonan pemesanan yang ingin dihapus.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        clean_ids = []
        for i in ids:
            try:
                clean_ids.append(int(i))
            except (ValueError, TypeError):
                continue

        if not clean_ids:
            return Response(
                {'error': 'ID permohonan pemesanan tidak valid.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            bookings = list(BookingRequest.objects.filter(id__in=clean_ids))
            if not bookings:
                return Response(
                    {'error': 'Tidak ada permohonan pemesanan yang cocok untuk dihapus.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            affected_rooms = set()
            deleted_count = len(bookings)
            deleted_codes = []

            for booking in bookings:
                deleted_codes.append(booking.code)
                for rsv in booking.reservations.select_related('room', 'bed').all():
                    BedNight.objects.filter(reservation=rsv).delete()
                    bed = rsv.bed
                    if bed:
                        bed.is_occupied = False
                        bed.current_occupant = ''
                        bed.save()
                    if rsv.room:
                        affected_rooms.add(rsv.room)
                    rsv.delete()
                booking.delete()

            for r in affected_rooms:
                refresh_room_occupancy(r)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        codes_str = ', '.join(deleted_codes[:4])
        if len(deleted_codes) > 4:
            codes_str += f" dan {len(deleted_codes) - 4} lainnya"

        return Response({
            'message': f"Berhasil menghapus {deleted_count} permohonan pemesanan ({codes_str}).",
            'deleted_count': deleted_count,
            'deleted_ids': clean_ids,
        }, status=status.HTTP_200_OK)


class ReservationBulkCheckoutAPIView(APIView):
    """
    API bagi Admin / Petugas untuk melakukan Check-Out secara masal (bulk)
    maupun satuan terhadap Reservasi Kamar Aktif yang dipilih melalui checklist.
    Mengosongkan bed, memperbarui status okupansi kamar, membuat catatan Checkout Aktual (B6),
    mencatat histori kamar, dan memperbarui status reservasi menjadi 'Selesai'.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'tbl_booking_list', 'edit') or can_do(request.user, 'tbl_actual_checkout', 'add')
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang melakukan check-out tamu.'},
                status=status.HTTP_403_FORBIDDEN
            )

        ids = request.data.get('ids') if isinstance(request.data, dict) else None
        if not ids and pk:
            ids = [pk]
        if not ids and isinstance(request.data, dict) and request.data.get('id'):
            ids = [request.data.get('id')]

        if not ids or not isinstance(ids, list):
            return Response(
                {'error': 'Silakan pilih atau checklist minimal satu reservasi aktif untuk di-checkout.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        clean_ids = []
        for i in ids:
            try:
                clean_ids.append(int(i))
            except (ValueError, TypeError):
                continue

        if not clean_ids:
            return Response(
                {'error': 'ID reservasi tidak valid.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        note = str(request.data.get('note', '')).strip() if isinstance(request.data, dict) else ''

        with transaction.atomic():
            reservations = list(
                Reservation.objects.select_related('room', 'bed', 'room__building')
                .filter(id__in=clean_ids)
            )
            if not reservations:
                return Response(
                    {'error': 'Tidak ada data reservasi yang cocok untuk di-checkout.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            # Filter hanya reservasi yang masih aktif (Sudah Dikonfirmasi)
            active_rsvs = [r for r in reservations if r.status == BookingRequest.STATUS_KONFIRMASI]
            if not active_rsvs:
                return Response(
                    {'error': 'Semua reservasi yang dipilih sudah berstatus selesai atau batal.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            checked_out_names = []
            affected_rooms = set()

            for rsv in active_rsvs:
                room_label = rsv.room.key if rsv.room else '-'
                bed_label = f"Bed {rsv.bed.code}" if rsv.bed else ''
                checked_out_names.append(f"{rsv.guest_name} ({room_label} {bed_label})".strip())

                # 1. Kosongkan bed
                if rsv.bed:
                    bed = rsv.bed
                    bed.is_occupied = False
                    bed.current_occupant = ''
                    bed.save()

                # 2. Catat Checkout Aktual (B6)
                if rsv.room and rsv.bed:
                    ActualCheckout.objects.create(
                        reservation=rsv,
                        room=rsv.room,
                        bed=rsv.bed,
                        guest_name=rsv.guest_name,
                        check_in=rsv.check_in,
                        scheduled_checkout=rsv.check_out,
                        checked_out_by=request.user,
                        note=note or 'Checkout masal dari Daftar Reservasi Aktif'
                    )

                    RoomHistory.objects.create(
                        room=rsv.room,
                        bed=rsv.bed,
                        occupant_name=rsv.guest_name,
                        action=f"Check-Out Aktual ({rsv.code})",
                        by_user=request.user
                    )

                # 3. Ubah status reservasi menjadi Selesai
                rsv.status = 'Selesai'
                rsv.save()

                # 4. Hapus BedNight agar ketersediaan bed segera kembali terbuka
                BedNight.objects.filter(reservation=rsv).delete()

                if rsv.room:
                    affected_rooms.add(rsv.room)

            # 5. Sinkronkan status & ringkasan penghuni kamar
            for room in affected_rooms:
                refresh_room_occupancy(room)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        try:
            from accounts.services import cleanup_expired_resident_accounts
            cleanup_expired_resident_accounts()
        except Exception:
            pass

        names_str = ', '.join(checked_out_names[:4])
        if len(checked_out_names) > 4:
            names_str += f" dan {len(checked_out_names) - 4} tamu lainnya"

        return Response({
            'message': f"Berhasil melakukan check-out {len(active_rsvs)} tamu ({names_str}).",
            'checked_out_count': len(active_rsvs),
            'checked_out_ids': [r.id for r in active_rsvs],
        }, status=status.HTTP_200_OK)


class ReservationDeleteAPIView(APIView):
    """
    API bagi Admin / Petugas untuk menghapus satu atau beberapa Reservasi Kamar Aktif / Terkonfirmasi.
    Mendukung penghapusan massal (bulk) berdasarkan checklist ID yang dipilih.
    Mengosongkan bed, menghapus BedNight, mencatat riwayat histori kamar, dan menghapus record reservasi.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):
        return self.delete(request, pk=pk)

    def delete(self, request, pk=None):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'tbl_booking_list', 'delete')
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang menghapus data reservasi.'},
                status=status.HTTP_403_FORBIDDEN
            )

        ids = request.data.get('ids') if isinstance(request.data, dict) else None
        if not ids and pk:
            ids = [pk]
        if not ids and isinstance(request.data, dict) and request.data.get('id'):
            ids = [request.data.get('id')]

        if not ids or not isinstance(ids, list):
            return Response(
                {'error': 'Silakan pilih atau checklist minimal satu reservasi yang ingin dihapus.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        clean_ids = []
        for i in ids:
            try:
                clean_ids.append(int(i))
            except (ValueError, TypeError):
                continue

        if not clean_ids:
            return Response(
                {'error': 'ID reservasi tidak valid.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            reservations = list(
                Reservation.objects.select_related('room', 'bed', 'room__building')
                .filter(id__in=clean_ids)
            )
            if not reservations:
                return Response(
                    {'error': 'Tidak ada data reservasi yang cocok untuk dihapus.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            deleted_count = len(reservations)
            deleted_summaries = []
            affected_rooms = set()

            for rsv in reservations:
                room_label = rsv.room.key if rsv.room else '-'
                bed_label = f"Bed {rsv.bed.code}" if rsv.bed else ''
                deleted_summaries.append(f"{rsv.guest_name} ({room_label} {bed_label}) [{rsv.code}]".strip())

                # 1. Hapus BedNight agar ketersediaan kalender segera terbuka
                BedNight.objects.filter(reservation=rsv).delete()

                # 2. Kosongkan bed jika ditempati oleh tamu ini
                if rsv.bed:
                    bed = rsv.bed
                    bed.is_occupied = False
                    bed.current_occupant = ''
                    bed.save()

                # 3. Catat histori kamar
                if rsv.room:
                    RoomHistory.objects.create(
                        room=rsv.room,
                        bed=rsv.bed,
                        occupant_name=rsv.guest_name,
                        action=f"Hapus Reservasi ({rsv.code})",
                        by_user=request.user
                    )
                    affected_rooms.add(rsv.room)

                # 4. Hapus reservasi
                rsv.delete()

            # 5. Sinkronkan status keterisian kamar
            for room in affected_rooms:
                refresh_room_occupancy(room)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        try:
            from accounts.services import cleanup_expired_resident_accounts
            cleanup_expired_resident_accounts()
        except Exception:
            pass

        names_str = ', '.join(deleted_summaries[:4])
        if len(deleted_summaries) > 4:
            names_str += f" dan {len(deleted_summaries) - 4} reservasi lainnya"

        return Response({
            'message': f"Berhasil menghapus {deleted_count} reservasi ({names_str}).",
            'deleted_count': deleted_count,
            'deleted_ids': clean_ids,
        }, status=status.HTTP_200_OK)


# Web Views
def public_booking_page(request):
    """
    Halaman publik untuk pemesanan sewa asrama BP3 Curug (F-PK-3).
    """
    return render(request, 'bookings/public_form.html')


def public_booking_invoice_view(request, code):
    """
    Halaman cetak / unduh Invoice untuk calon penghuni dari tautan publik
    berdasarkan Kode Pemesanan (BK-...) atau Kode Reservasi (RSV-...).
    Hanya dapat diakses jika pemesanan sudah dikonfirmasi.
    """
    code_clean = str(code).strip()
    booking = BookingRequest.objects.filter(code__iexact=code_clean).first()

    if booking:
        if booking.status != BookingRequest.STATUS_KONFIRMASI:
            raise Http404("Invoice belum tersedia karena pemesanan belum dikonfirmasi.")
        data = _serialize_booking_status(booking)
        if not data['allocated_rooms']:
            raise Http404("Belum ada rincian kamar untuk pemesanan ini.")
        context = {
            'booking_data': data,
            'created_date': booking.updated_at or booking.created_at,
            'auto_download': request.GET.get('download') == '1',
        }
        return render(request, 'bookings/public_invoice.html', context)

    rsv = Reservation.objects.select_related('booking_request', 'room', 'bed', 'room__building').filter(code__iexact=code_clean).first()
    if rsv:
        if rsv.booking_request and rsv.booking_request.status == BookingRequest.STATUS_KONFIRMASI:
            data = _serialize_booking_status(rsv.booking_request)
            context = {
                'booking_data': data,
                'created_date': rsv.booking_request.updated_at or rsv.booking_request.created_at,
                'auto_download': request.GET.get('download') == '1',
            }
            return render(request, 'bookings/public_invoice.html', context)

        if rsv.status == BookingRequest.STATUS_KONFIRMASI:
            inv = _create_invoice_for_reservation(rsv, rsv.bed, rsv.check_in, rsv.check_out, extra_bed=rsv.extra_bed)
            data = {
                'booking_code': rsv.code,
                'reservation_codes': [rsv.code],
                'invoice_numbers': [inv.invoice_number],
                'requester_name': rsv.guest_name,
                'requester_nik': '-',
                'requester_wa': rsv.guest_wa,
                'institution_address': rsv.institution or '-',
                'room_type_preference': rsv.room_type,
                'rooms_requested': 1,
                'check_in': rsv.check_in.strftime('%d/%m/%Y'),
                'check_out': rsv.check_out.strftime('%d/%m/%Y'),
                'night_count': inv.night_count,
                'status': rsv.status,
                'is_confirmed': True,
                'allocated_rooms': [{
                    'building': rsv.room.building.name,
                    'room_key': rsv.room.key,
                    'room_number': rsv.room.number,
                    'bed_code': rsv.bed.code,
                    'room_type': rsv.room.building.room_type,
                    'reservation_code': rsv.code,
                    'invoice_number': inv.invoice_number,
                    'night_count': inv.night_count,
                    'room_rate': int(inv.room_rate),
                    'extra_bed': rsv.extra_bed or (inv.extra_bed_count > 0),
                    'extra_bed_count': inv.extra_bed_count,
                    'extra_bed_price': int(inv.extra_bed_price) if (rsv.extra_bed or inv.extra_bed_count > 0) else 0,
                    'subtotal': int(inv.subtotal),
                    'total_due': int(inv.total_due),
                    'paid_status': inv.paid_status,
                }],
                'subtotal_tagihan': int(inv.subtotal),
                'admin_fee_tagihan': int(inv.admin_fee),
                'deposit_tagihan': int(inv.deposit),
                'total_tagihan': int(inv.total_due),
                'paid_status': inv.paid_status,
            }
            return render(request, 'bookings/public_invoice.html', {
                'booking_data': data,
                'created_date': rsv.created_at,
                'auto_download': request.GET.get('download') == '1',
            })

    raise Http404("Data Invoice tidak ditemukan atau pemesanan belum dikonfirmasi.")


@login_required
def booking_list_view(request):
    """
    Daftar seluruh pemesanan dan reservasi kamar, termasuk Request Kuota Kamar Diklat (TO).
    Secara otomatis mengevaluasi dan menjalankan Auto Check-In & Auto Check-Out.
    """
    # Jalankan proses auto check-in dan auto check-out sistem
    process_auto_checkin_checkout()
    booking_setting = BookingSetting.get_settings()

    requests_list = BookingRequest.objects.all()[:100]
    reservations = list(
        Reservation.objects.select_related('room', 'bed', 'room__building').filter(
            Q(room__isnull=True) | Q(room__building__visible=True)
        ).order_by(
            models.Case(
                models.When(status=BookingRequest.STATUS_KONFIRMASI, then=0),
                default=1,
                output_field=models.IntegerField(),
            ),
            '-check_in'
        )[:100]
    )
    is_admin_or_petugas = bool(
        request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'tbl_booking_list', 'edit')
    )
    to_qs = TOAssignment.objects.select_related('to_user', 'confirmed_by').prefetch_related(
        'rooms', 'rooms__building', 'reservations'
    )
    if not is_admin_or_petugas and str(getattr(request.user, 'role', '')).lower() == 'to':
        to_qs = to_qs.filter(to_user=request.user)
    to_requests = list(to_qs[:50])
    return render(request, 'bookings/list.html', {
        'requests': requests_list,
        'reservations': reservations,
        'to_requests': to_requests,
        'is_admin_or_petugas': is_admin_or_petugas,
        'booking_setting': booking_setting,
    })


def _build_to_shared_state(to_req, request=None):
    """
    Menyusun data lengkap untuk halaman & API Link Khusus Daftar Nama Penghuni Asrama / Peserta Diklat.
    """
    today = timezone.localdate()
    is_confirmed = (to_req.status == TOAssignment.STATUS_KONFIRMASI)
    is_expired = (today > to_req.check_out) or (to_req.status in [TOAssignment.STATUS_BATAL, TOAssignment.STATUS_SELESAI])
    is_active_period = is_confirmed and not is_expired

    allocated_rooms_qs = to_req.rooms.filter(building__visible=True).select_related('building').prefetch_related('beds').order_by(
        'building__order', 'building__name', 'number'
    )
    allocated_rooms_list = list(allocated_rooms_qs)
    room_ids = [r.id for r in allocated_rooms_list]

    # Ambil reservasi aktif pada kamar-kamar yang dialokasikan untuk rentang tanggal Diklat ini (atau yang terhubung dengan TOAssignment ini)
    rsv_filter = Q(to_assignment=to_req)
    if room_ids:
        rsv_filter |= (
            Q(room_id__in=room_ids) & Q(check_in__lt=to_req.check_out) & Q(check_out__gt=to_req.check_in)
        )
    active_rsvs = list(
        Reservation.objects.select_related('room', 'bed', 'room__building')
        .filter(rsv_filter)
        .exclude(status=BookingRequest.STATUS_BATAL)
        .order_by('room__building__order', 'room__number', 'bed__code')
    )

    rsv_by_bed_id = {r.bed_id: r for r in active_rsvs}
    rsvs_by_room_id = {}
    for r in active_rsvs:
        rsvs_by_room_id.setdefault(r.room_id, []).append(r)

    rooms_data = []
    total_bed_capacity = 0
    total_occupied_beds = 0

    for room in allocated_rooms_list:
        room_rsvs = rsvs_by_room_id.get(room.id, [])
        is_single_mode = (to_req.fill_mode == 'Single Room') or bool(room.single_bed_only)
        max_room_occupants = 1 if is_single_mode else 2

        occupant_genders = [r.gender for r in room_rsvs if r.gender]
        if to_req.gender_split == 'Sesama Jenis' and len(occupant_genders) > 0:
            allowed_gender = occupant_genders[0]
        else:
            allowed_gender = 'Bebas'

        room_occupied_count = len(room_rsvs)
        room_is_full = room_occupied_count >= max_room_occupants

        beds_data = []
        valid_bed_index = 0
        for bed in room.beds.all().order_by('code'):
            if room.single_bed_only and bed.code.upper() == 'B':
                continue
            valid_bed_index += 1
            rsv = rsv_by_bed_id.get(bed.id)
            is_occupied = rsv is not None

            # Jika Single Room, hanya 1 bed di kamar ini yang boleh dipakai
            locked_single = False
            if is_single_mode and not is_occupied:
                if room_occupied_count >= 1 or valid_bed_index > 1:
                    locked_single = True

            is_selectable = (not is_occupied) and (not locked_single) and is_active_period

            beds_data.append({
                'bed_id': bed.id,
                'bed_code': bed.code,
                'room_id': room.id,
                'room_key': room.key,
                'building_name': room.building.name,
                'is_occupied': is_occupied,
                'locked_single': locked_single,
                'is_selectable': is_selectable,
                'allowed_gender': allowed_gender,
                'occupant': {
                    'rsv_id': rsv.id,
                    'rsv_code': rsv.code,
                    'guest_name': rsv.guest_name,
                    'gender': rsv.gender or '-',
                    'institution': rsv.institution or '-',
                    'guest_wa': rsv.guest_wa or '-',
                } if rsv else None,
            })

        total_bed_capacity += max_room_occupants
        total_occupied_beds += min(room_occupied_count, max_room_occupants)

        rooms_data.append({
            'room_id': room.id,
            'room_key': room.key,
            'room_number': room.number,
            'building_id': room.building_id,
            'building_name': room.building.name,
            'room_type': room.building.room_type,
            'max_capacity': max_room_occupants,
            'occupied_count': room_occupied_count,
            'is_full': room_is_full,
            'allowed_gender': allowed_gender,
            'beds': beds_data,
        })

    participants_data = []
    for rsv in active_rsvs:
        participants_data.append({
            'rsv_id': rsv.id,
            'rsv_code': rsv.code,
            'guest_name': rsv.guest_name,
            'gender': rsv.gender or '-',
            'institution': rsv.institution or '-',
            'guest_wa': rsv.guest_wa or '-',
            'room_id': rsv.room_id,
            'room_key': rsv.room.key,
            'room_number': rsv.room.number,
            'building_name': rsv.room.building.name,
            'room_type': rsv.room.building.room_type,
            'bed_id': rsv.bed_id,
            'bed_code': rsv.bed.code,
            'created_at': timezone.localtime(rsv.created_at).strftime('%d/%m/%Y %H:%M') if rsv.created_at else '-',
        })

    share_path = f"/diklat/{to_req.share_token}/"
    share_url = request.build_absolute_uri(share_path) if request else share_path

    return {
        'id': to_req.id,
        'code': to_req.code,
        'training_name': to_req.training_name,
        'to_name': to_req.to_user.full_name or to_req.to_user.username,
        'rooms_requested': to_req.rooms_requested,
        'allocated_rooms_count': len(rooms_data),
        'room_type_preference': to_req.room_type_preference,
        'fill_mode': to_req.fill_mode,
        'gender_split': to_req.gender_split,
        'check_in': to_req.check_in.strftime('%d/%m/%Y'),
        'check_out': to_req.check_out.strftime('%d/%m/%Y'),
        'check_in_iso': to_req.check_in.strftime('%Y-%m-%d'),
        'check_out_iso': to_req.check_out.strftime('%Y-%m-%d'),
        'status': to_req.status,
        'is_confirmed': is_confirmed,
        'is_expired': is_expired,
        'is_active_period': is_active_period,
        'total_bed_capacity': total_bed_capacity,
        'total_occupied_beds': total_occupied_beds,
        'remaining_slots': max(0, total_bed_capacity - total_occupied_beds),
        'share_token': to_req.share_token,
        'share_path': share_path,
        'share_url': share_url,
        'rooms': rooms_data,
        'participants': participants_data,
    }


@login_required
def to_quota_list_view(request):
    """
    Halaman khusus Training Officer (TO) & Admin/Petugas untuk:
    - Mengajukan Request Kuota Kamar Diklat (TO)
    - Mengonfirmasi Lokasi Gedung & Nomor Kamar (Admin/Petugas)
    - Mendapatkan Link & QR Code khusus Form Daftar Nama Penghuni Asrama / Peserta Diklat
    """
    is_admin_or_petugas = bool(
        request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'edit'))
    )
    qs = TOAssignment.objects.select_related('to_user', 'confirmed_by').prefetch_related(
        'rooms', 'rooms__building', 'reservations'
    )
    if not is_admin_or_petugas:
        qs = qs.filter(to_user=request.user)

    today = timezone.localdate()
    to_requests = list(qs[:100])
    active_count = 0
    expired_count = 0
    for item in to_requests:
        if not item.share_token or not item.code:
            item.save()
        if item.is_expired:
            expired_count += 1
        else:
            active_count += 1

    return render(request, 'bookings/to_quota.html', {
        'to_requests': to_requests,
        'is_admin_or_petugas': is_admin_or_petugas,
        'today': today,
        'active_count': active_count,
        'expired_count': expired_count,
    })


def to_shared_qr_image_view(request, token):
    """
    Endpoint gambar PNG QR Code untuk tautan khusus peserta Diklat (/diklat/<token>/qr.png).
    Mendukung parameter ?download=1 untuk mengunduh langsung file PNG.
    """
    to_req = get_object_or_404(TOAssignment, share_token=token)
    share_url = request.build_absolute_uri(f"/diklat/{to_req.share_token}/")
    png_bytes = generate_qr_png_bytes(share_url, box_size=8, border=4)
    response = HttpResponse(png_bytes, content_type='image/png')
    if request.GET.get('download') == '1':
        safe_code = (to_req.code or 'DIKLAT').replace(' ', '_')
        response['Content-Disposition'] = f'attachment; filename="QR-{safe_code}.png"'
    return response


def to_shared_form_view(request, token):
    """
    Halaman Tautan Khusus (/diklat/<token>/) berisi Form Daftar Nama Penghuni Asrama / Peserta Diklat.
    Dapat diakses oleh calon peserta diklat untuk mengisi kamar/bed dan oleh TO untuk menghapus/memindahkan penghuni.
    """
    to_req = get_object_or_404(
        TOAssignment.objects.select_related('to_user', 'confirmed_by'),
        share_token=token
    )
    state = _build_to_shared_state(to_req, request=request)
    is_to_or_staff = bool(
        request.user.is_authenticated and (
            request.user.is_superuser
            or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu', 'cs', 'to')
            or can_do(request.user, 'tbl_to_quota', 'edit')
            or to_req.to_user_id == request.user.id
        )
    )
    return render(request, 'bookings/to_shared_form.html', {
        'to_req': to_req,
        'state': state,
        'state_json': json.dumps(state),
        'is_to_or_staff': is_to_or_staff,
    })


def to_export_participants_view(request):
    """
    Endpoint export data peserta Diklat ke Excel (.xlsx) dan PDF:
    - Menentukan baris dan kolom yang akan diexport
    - Opsi kolom TTD di akhir kolom
    - Full colour
    - Judul file & Tabel: Nama Diklat
    - Nama TO ditempatkan tepat di atas kolom terakhir
    - Ukuran huruf tabel: 14pt, spasi antar baris 1.8
    - Header tabel: Center (Huruf Kapital)
    """
    token = request.GET.get('token') or request.POST.get('token')
    item_id = request.GET.get('item_id') or request.POST.get('item_id')

    to_req = None
    if token:
        to_req = get_object_or_404(TOAssignment.objects.select_related('to_user'), share_token=token)
    elif item_id:
        to_req = get_object_or_404(TOAssignment.objects.select_related('to_user'), pk=item_id)
    else:
        raise Http404("Tautan atau ID Diklat tidak ditemukan.")

    if not token and not request.user.is_authenticated:
        return HttpResponse("Akses ditolak. Silakan login terlebih dahulu.", status=403)

    if request.user.is_authenticated and not token:
        user_role = str(getattr(request.user, 'role', '')).lower()
        if not (request.user.is_superuser or user_role in ('admin', 'petugas', 'upu', 'cs', 'to') or can_view(request.user, 'to_quota_list') or to_req.to_user_id == request.user.id):
            return HttpResponse("Akses ditolak untuk akun Anda.", status=403)

    export_format = (request.GET.get('format') or request.POST.get('format') or 'excel').lower()
    include_ttd_raw = request.GET.get('include_ttd') or request.POST.get('include_ttd') or ''
    include_ttd = str(include_ttd_raw).lower() in ('1', 'true', 'yes', 'on')

    # Kolom terpilih
    columns_raw = request.GET.get('columns') or request.POST.get('columns')
    selected_columns = None
    if columns_raw:
        if isinstance(columns_raw, str):
            selected_columns = [c.strip().lower() for c in columns_raw.split(',') if c.strip()]
        elif isinstance(columns_raw, list):
            selected_columns = [str(c).strip().lower() for c in columns_raw if str(c).strip()]

    # Baris peserta terpilih
    selected_rsv_ids_raw = request.GET.get('selected_rsv_ids') or request.POST.get('selected_rsv_ids')
    selected_rsv_ids = None
    if selected_rsv_ids_raw:
        if isinstance(selected_rsv_ids_raw, str):
            selected_rsv_ids = [s.strip() for s in selected_rsv_ids_raw.split(',') if s.strip()]
        elif isinstance(selected_rsv_ids_raw, list):
            selected_rsv_ids = [str(s).strip() for s in selected_rsv_ids_raw if str(s).strip()]

    state = _build_to_shared_state(to_req, request=request)
    all_participants = state.get('participants', [])

    if selected_rsv_ids:
        id_set = set(str(sid) for sid in selected_rsv_ids)
        participants = [p for p in all_participants if str(p.get('rsv_id')) in id_set]
    else:
        participants = list(all_participants)

    safe_training = clean_filename(to_req.training_name or 'Diklat')
    date_str = timezone.localdate().strftime('%Y%m%d')

    if export_format == 'pdf':
        pdf_bytes = generate_to_participants_pdf(to_req, participants, selected_columns, include_ttd)
        filename = f"{safe_training}_Daftar_Peserta_{date_str}.pdf"
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    else:
        excel_bytes = generate_to_participants_excel(to_req, participants, selected_columns, include_ttd)
        filename = f"{safe_training}_Daftar_Peserta_{date_str}.xlsx"
        response = HttpResponse(excel_bytes, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


class TOQuotaRequestCreateAPIView(APIView):
    """
    API bagi Training Officer (TO) / Admin untuk mengajukan Request Kuota Kamar Diklat.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        training_name = str(request.data.get('training_name', '')).strip()
        check_in_str = str(request.data.get('check_in', '')).strip()
        check_out_str = str(request.data.get('check_out', '')).strip()
        room_type_pref = str(request.data.get('room_type_preference', 'Semua Type')).strip() or 'Semua Type'
        if room_type_pref == 'Standar':
            room_type_pref = 'Standard'
        if room_type_pref not in ('Executive', 'Standard', 'Semua Type'):
            room_type_pref = 'Semua Type'

        fill_mode = str(request.data.get('fill_mode', 'Sharing Room')).strip() or 'Sharing Room'
        if fill_mode not in ('Sharing Room', 'Single Room'):
            fill_mode = 'Sharing Room'

        gender_split = str(request.data.get('gender_split', 'Sesama Jenis')).strip() or 'Sesama Jenis'
        if gender_split not in ('Sesama Jenis', 'Beda Jenis Kelamin'):
            gender_split = 'Sesama Jenis'

        note = str(request.data.get('note', '')).strip()

        try:
            rooms_requested = int(request.data.get('rooms_requested', 1) or 1)
        except (ValueError, TypeError):
            rooms_requested = 0

        if not all([training_name, check_in_str, check_out_str]):
            return Response(
                {'error': 'Nama Diklat, Tanggal Check-In, dan Tanggal Check-Out wajib diisi.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if rooms_requested < 1:
            return Response(
                {'error': 'Jumlah kuota kamar minimal 1 kamar.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            check_in = datetime.strptime(check_in_str, '%Y-%m-%d').date()
            check_out = datetime.strptime(check_out_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Format tanggal tidak valid (gunakan YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)

        if check_in >= check_out:
            return Response({'error': 'Tanggal Check-Out harus setelah Tanggal Check-In.'}, status=status.HTTP_400_BAD_REQUEST)

        # Validasi jumlah kuota kamar terhadap ketersediaan kamar pada periode & tipe yang dipilih
        avail_beds = list(get_available_beds(check_in, check_out, room_type=room_type_pref))
        avail_rooms_count = len({b.room_id for b in avail_beds})
        if rooms_requested > avail_rooms_count:
            return Response(
                {
                    'error': (
                        f"Jumlah kuota kamar yang diminta ({rooms_requested} kamar) melebihi ketersediaan kamar "
                        f"({avail_rooms_count} kamar tersedia) untuk tipe '{room_type_pref}' pada periode tersebut."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        to_req = TOAssignment.objects.create(
            to_user=request.user,
            rooms_requested=rooms_requested,
            room_type_preference=room_type_pref,
            check_in=check_in,
            check_out=check_out,
            training_name=training_name,
            fill_mode=fill_mode,
            gender_split=gender_split,
            note=note,
            status=TOAssignment.STATUS_MENUNGGU,
        )

        ChangeStamp.bump('sync')
        return Response({
            'message': f"Request Kuota Kamar Diklat '{training_name}' ({to_req.code}) berhasil diajukan dan menunggu konfirmasi Admin/Petugas.",
            'id': to_req.id,
            'code': to_req.code,
            'status': to_req.status,
        }, status=status.HTTP_201_CREATED)


class TOQuotaConfirmAPIView(APIView):
    """
    API bagi Admin / Petugas untuk mengonfirmasi Request Kuota Kamar TO
    dengan menentukan Lokasi Gedung dan Nomor Kamar yang tersedia.
    Menghasilkan Link dan QR Code khusus bagi Training Officer (TO).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'edit'))
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang dapat mengonfirmasi alokasi gedung dan kamar TO.'},
                status=status.HTTP_403_FORBIDDEN
            )

        to_req = get_object_or_404(TOAssignment, pk=pk)
        room_ids = request.data.get('room_ids') or []
        if not isinstance(room_ids, list) or len(room_ids) == 0:
            return Response(
                {'error': 'Silakan ceklist Lokasi Gedung dan pilih Nomor Kamar yang tersedia.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Pastikan urutan unik integer
        clean_room_ids = []
        for rid in room_ids:
            rid_int = int(rid)
            if rid_int not in clean_room_ids:
                clean_room_ids.append(rid_int)

        if len(clean_room_ids) != to_req.rooms_requested:
            return Response(
                {
                    'error': (
                        f"Jumlah kamar yang dipilih ({len(clean_room_ids)} kamar) harus sesuai dengan "
                        f"jumlah request kuota kamar ({to_req.rooms_requested} kamar)."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        avail_beds = list(
            get_available_beds(
                to_req.check_in,
                to_req.check_out,
                room_type=to_req.room_type_preference,
                exclude_to_assignment_id=to_req.id,
            )
        )
        avail_room_ids = {b.room_id for b in avail_beds}

        for rid in clean_room_ids:
            if rid not in avail_room_ids:
                r_obj = Room.objects.filter(pk=rid).first()
                r_label = r_obj.key if r_obj else str(rid)
                return Response(
                    {'error': f"Kamar {r_label} tidak tersedia pada periode {to_req.check_in.strftime('%d/%m/%Y')} s.d {to_req.check_out.strftime('%d/%m/%Y')}."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        selected_rooms = list(Room.objects.select_related('building').filter(id__in=clean_room_ids).order_by('building__order', 'number'))

        with transaction.atomic():
            to_req.rooms.set(selected_rooms)
            to_req.status = TOAssignment.STATUS_KONFIRMASI
            to_req.confirmed_by = request.user
            to_req.confirmed_at = timezone.now()
            to_req.save()

        share_path = f"/diklat/{to_req.share_token}/"
        share_url = request.build_absolute_uri(share_path)
        room_labels = [r.key for r in selected_rooms]

        if getattr(to_req.to_user, 'phone_wa', ''):
            msg = (
                f"Halo {to_req.to_user.full_name or to_req.to_user.username}, Request Kuota Kamar Diklat "
                f"'{to_req.training_name}' ({to_req.code}) telah DIKONFIRMASI.\n"
                f"Kamar Dialokasikan ({len(room_labels)} kamar): {', '.join(room_labels)}\n"
                f"Link Form Peserta: {share_url}"
            )
            send_whatsapp_notification(to_req.to_user.phone_wa, msg, booking_code=to_req.code)

        try:
            InAppNotification.objects.create(
                title=f"Pesanan Kamar Diklat Dikonfirmasi: {to_req.training_name}",
                message=(
                    f"Pesanan kuota kamar ({to_req.code}) untuk Diklat '{to_req.training_name}' "
                    f"telah DIKONFIRMASI oleh {request.user.get_full_name() or request.user.username}. "
                    f"Kamar dialokasikan ({len(room_labels)} kamar): {', '.join(room_labels)}. "
                    f"Link & QR Code formulir peserta siap digunakan."
                ),
                category=InAppNotification.CATEGORY_BOOKING,
                link_url="/pemesanan/diklat-to/",
                recipient=to_req.to_user,
                target_role='TO'
            )
        except Exception:
            pass

        ChangeStamp.bump('sync')
        return Response({
            'message': f"Request Kuota Kamar {to_req.code} berhasil dikonfirmasi ({len(room_labels)} kamar). Link & QR Code siap dibagikan.",
            'code': to_req.code,
            'status': to_req.status,
            'allocated_rooms': room_labels,
            'share_token': to_req.share_token,
            'share_path': share_path,
            'share_url': share_url,
        })


class TOQuotaStatusUpdateAPIView(APIView):
    """
    Update status Request Kuota Kamar TO (mis. Batal atau Selesai).
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'edit'))
        )
        to_req = get_object_or_404(TOAssignment, pk=pk)
        if not is_staff_allowed and to_req.to_user_id != request.user.id:
            return Response({'error': 'Tidak memiliki akses.'}, status=status.HTTP_403_FORBIDDEN)

        new_status = request.data.get('status')
        if new_status not in dict(TOAssignment.STATUS_CHOICES):
            return Response({'error': 'Status tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            to_req.status = new_status
            if new_status == TOAssignment.STATUS_KONFIRMASI:
                to_req.confirmed_by = request.user
                to_req.confirmed_at = timezone.now()
            to_req.save()

            if new_status in (TOAssignment.STATUS_BATAL, TOAssignment.STATUS_SELESAI):
                for rsv in to_req.reservations.filter(status=BookingRequest.STATUS_KONFIRMASI).select_related('room', 'bed'):
                    rsv.status = BookingRequest.STATUS_BATAL if new_status == TOAssignment.STATUS_BATAL else 'Selesai'
                    rsv.save()
                    BedNight.objects.filter(reservation=rsv).delete()
                    bed = rsv.bed
                    bed.is_occupied = False
                    bed.current_occupant = ''
                    bed.save()
                    refresh_room_occupancy(rsv.room)

        if new_status == TOAssignment.STATUS_KONFIRMASI and to_req.to_user:
            try:
                InAppNotification.objects.create(
                    title=f"Pesanan Kamar Diklat Dikonfirmasi: {to_req.training_name}",
                    message=f"Request kuota kamar ({to_req.code}) untuk Diklat '{to_req.training_name}' telah DIKONFIRMASI oleh {request.user.get_full_name() or request.user.username}.",
                    category=InAppNotification.CATEGORY_BOOKING,
                    link_url="/pemesanan/diklat-to/",
                    recipient=to_req.to_user,
                    target_role='TO'
                )
            except Exception:
                pass

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        return Response({'message': f"Status Request Kuota Kamar {to_req.code} diubah menjadi {new_status}."})


class TOQuotaDeleteAPIView(APIView):
    """
    API bagi Admin / Petugas untuk menghapus satu atau beberapa Request Kuota Kamar Diklat (Training Officer) yang masuk.
    Mendukung penghapusan massal (bulk) berdasarkan checklist ID yang dipilih.
    Membersihkan BedNight, melepaskan keterisian kamar/bed, membersihkan reservasi peserta terkait,
    dan menghapus TOAssignment dari sistem secara atomik.
    """
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk=None):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'delete'))
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang menghapus request kuota kamar Diklat.'},
                status=status.HTTP_403_FORBIDDEN
            )

        ids = request.data.get('ids') if isinstance(request.data, dict) else None
        if not ids and pk:
            ids = [pk]
        if not ids and isinstance(request.data, dict) and request.data.get('id'):
            ids = [request.data.get('id')]

        if not ids or not isinstance(ids, list):
            return Response(
                {'error': 'Silakan pilih atau checklist minimal satu request kuota kamar Diklat yang ingin dihapus.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        clean_ids = []
        for i in ids:
            try:
                clean_ids.append(int(i))
            except (ValueError, TypeError):
                continue

        if not clean_ids:
            return Response(
                {'error': 'Daftar ID request kuota kamar Diklat tidak valid.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        to_reqs = list(TOAssignment.objects.filter(pk__in=clean_ids))
        if not to_reqs:
            return Response(
                {'error': 'Data request kuota kamar Diklat tidak ditemukan.'},
                status=status.HTTP_404_NOT_FOUND
            )

        deleted_count = 0
        first_code = to_reqs[0].code or f"ID-{to_reqs[0].id}"
        first_training_name = to_reqs[0].training_name

        with transaction.atomic():
            for to_req in to_reqs:
                # 1. Bersihkan semua reservasi peserta yang terkait dengan TOAssignment ini
                linked_rsvs = list(to_req.reservations.select_related('room', 'bed').all())
                affected_rooms = set(to_req.rooms.all())
                for rsv in linked_rsvs:
                    BedNight.objects.filter(reservation=rsv).delete()
                    bed = rsv.bed
                    if bed:
                        bed.is_occupied = False
                        bed.current_occupant = ''
                        bed.save()
                    if rsv.room:
                        affected_rooms.add(rsv.room)
                    rsv.delete()

                # 2. Lepaskan alokasi kamar ManyToMany
                to_req.rooms.clear()

                # 3. Refresh occupancy kamar-kamar yang terpengaruh
                for r in affected_rooms:
                    refresh_room_occupancy(r)

                # 4. Hapus TOAssignment
                to_req.delete()
                deleted_count += 1

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        if deleted_count == 1:
            message = f"Request Kuota Kamar Diklat '{first_training_name}' ({first_code}) berhasil dihapus."
        else:
            message = f"{deleted_count} Request Kuota Kamar Diklat berhasil dihapus."

        return Response({
            'message': message,
            'count': deleted_count,
        }, status=status.HTTP_200_OK)

    def post(self, request, pk=None):
        return self.delete(request, pk=pk)


class TOSharedParticipantAPIView(APIView):
    """
    API Publik pada Link Khusus TO (/api/diklat/<token>/participants/):
    - GET: Mengambil status kamar, bed, kapasitas, dan daftar peserta.
    - POST: Calon Penghuni Asrama / Peserta Diklat mengisi form daftar kamar & nomor kamar
            (Nama Lengkap, Jenis Kelamin, Unit Kerja/Alamat, No HP/WA, Pilihan Kamar/Bed).
    """
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request, token):
        to_req = get_object_or_404(TOAssignment.objects.select_related('to_user', 'confirmed_by'), share_token=token)
        return Response(_build_to_shared_state(to_req, request=request))

    def post(self, request, token):
        to_req = get_object_or_404(TOAssignment.objects.select_related('to_user', 'confirmed_by'), share_token=token)

        if to_req.status != TOAssignment.STATUS_KONFIRMASI:
            return Response(
                {'error': 'Formulir ini belum aktif karena kuota kamar belum dikonfirmasi atau telah ditutup.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if timezone.localdate() > to_req.check_out:
            return Response(
                {'error': f"Masa berlaku formulir untuk periode {to_req.check_in.strftime('%d/%m/%Y')} s.d {to_req.check_out.strftime('%d/%m/%Y')} telah berakhir."},
                status=status.HTTP_400_BAD_REQUEST
            )

        guest_name = str(request.data.get('guest_name', '')).strip()
        gender = str(request.data.get('gender', '')).strip()
        institution = str(request.data.get('institution', '')).strip()
        guest_wa = str(request.data.get('guest_wa', '')).strip()
        bed_id = request.data.get('bed_id')
        room_id = request.data.get('room_id')

        if not all([guest_name, gender, institution, guest_wa]):
            return Response(
                {'error': 'Nama Lengkap, Jenis Kelamin, Unit Kerja/Alamat, dan No HP/WA wajib diisi lengkap.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if gender not in ('Laki-laki', 'Perempuan'):
            return Response(
                {'error': 'Jenis Kelamin harus dipilih (Laki-laki atau Perempuan).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not bed_id and not room_id:
            return Response(
                {'error': 'Silakan pilih Nomor Kamar / Bed yang tersedia.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Cegah peserta dengan nama yang sama mendaftar ulang / pindah kamar sendiri
        existing_self = (
            Reservation.objects.select_related('room', 'bed')
            .filter(
                to_assignment=to_req,
                status=BookingRequest.STATUS_KONFIRMASI,
                guest_name__iexact=guest_name,
            )
            .first()
        )
        if existing_self:
            return Response(
                {
                    'error': (
                        f"Peserta atas nama {existing_self.guest_name} sudah terdaftar di Kamar {existing_self.room.key} "
                        f"(Bed {existing_self.bed.code}). Peserta tidak dapat melakukan pindah kamar sendiri; "
                        f"pemindahan kamar hanya dapat dilakukan oleh Training Officer (TO)."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            with transaction.atomic():
                if bed_id:
                    target_bed = get_object_or_404(Bed.objects.select_for_update().select_related('room', 'room__building'), pk=bed_id)
                    target_room = target_bed.room
                else:
                    target_room = get_object_or_404(Room.objects.select_related('building'), pk=room_id)
                    target_bed = None

                if not to_req.rooms.filter(id=target_room.id).exists():
                    return Response(
                        {'error': 'Kamar yang dipilih tidak termasuk dalam alokasi kuota Diklat ini.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Kunci semua bed di kamar tersebut untuk validasi kapasitas & jenis kelamin secara atomik
                room_beds = list(Bed.objects.select_for_update().filter(room=target_room).order_by('code'))
                existing_rsvs = list(
                    Reservation.objects.filter(
                        room=target_room,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lt=to_req.check_out,
                        check_out__gt=to_req.check_in,
                    )
                )

                is_single_mode = (to_req.fill_mode == 'Single Room') or bool(target_room.single_bed_only)
                max_occupants = 1 if is_single_mode else 2

                if len(existing_rsvs) >= max_occupants:
                    return Response(
                        {'error': f"Kamar {target_room.key} sudah penuh ({to_req.fill_mode}: maksimal {max_occupants} penghuni per kamar)."},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Validasi aturan Penghuni dalam 1 Kamar (Sesama Jenis vs Beda Jenis Kelamin)
                if to_req.gender_split == 'Sesama Jenis' and len(existing_rsvs) > 0:
                    for ex in existing_rsvs:
                        if ex.gender and ex.gender != gender:
                            return Response(
                                {
                                    'error': (
                                        f"Kamar {target_room.key} sudah terisi penghuni berjenis kelamin {ex.gender}. "
                                        f"Sesuai ketentuan 'Sesama Jenis', kamar ini hanya dapat diisi oleh peserta {ex.gender}."
                                    )
                                },
                                status=status.HTTP_400_BAD_REQUEST
                            )

                occupied_bed_ids_in_room = {r.bed_id for r in existing_rsvs}

                if target_bed is not None:
                    if target_bed.id in occupied_bed_ids_in_room:
                        return Response(
                            {'error': f"Kamar {target_room.key} Bed {target_bed.code} sudah terisi oleh peserta lain."},
                            status=status.HTTP_400_BAD_REQUEST
                        )
                    if is_single_mode and target_bed.code.upper() == 'B':
                        # Pada Single Room gunakan Bed A
                        bed_a = next((b for b in room_beds if b.code.upper() == 'A'), target_bed)
                        target_bed = bed_a
                else:
                    for b in room_beds:
                        if target_room.single_bed_only and b.code.upper() == 'B':
                            continue
                        if b.id not in occupied_bed_ids_in_room:
                            target_bed = b
                            break
                    if not target_bed:
                        return Response(
                            {'error': f"Tidak ada bed kosong di kamar {target_room.key}."},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                rsv = create_reservation_atomic(
                    guest_name=guest_name,
                    room=target_room,
                    bed=target_bed,
                    check_in=to_req.check_in,
                    check_out=to_req.check_out,
                    to_assignment=to_req,
                    guest_wa=guest_wa,
                    gender=gender,
                    institution=institution,
                    training_name=to_req.training_name,
                    source='Peserta Diklat (TO)',
                    by_user=request.user if request.user.is_authenticated else to_req.to_user,
                )

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            if to_req.to_user:
                try:
                    InAppNotification.objects.create(
                        title=f"Peserta Baru Terdaftar: {to_req.training_name}",
                        message=f"{guest_name} ({institution or 'Peserta'}) telah terdaftar di Kamar {target_room.key} (Bed {target_bed.code}) untuk Diklat '{to_req.training_name}'.",
                        category=InAppNotification.CATEGORY_BOOKING,
                        link_url="/pemesanan/diklat-to/",
                        recipient=to_req.to_user,
                        target_role='TO'
                    )
                except Exception:
                    pass

            return Response({
                'message': f"Pendaftaran berhasil! {guest_name} telah terdaftar di kamar {target_room.key} (Bed {target_bed.code}).",
                'reservation_code': rsv.code,
                'rsv_id': rsv.id,
                'allocated_room': f"{target_room.key} (Bed {target_bed.code})",
                'state': _build_to_shared_state(to_req, request=request),
            }, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)



class TOSharedParticipantBulkAPIView(APIView):
    """
    API Input Check In Massal pada Link / Form Khusus TO (/api/diklat/<token>/participants/bulk/):
    Memproses daftar peserta massal (misal hasil copy-paste Excel atau tabel input multi-baris),
    mengalokasikan kamar & bed sesuai ketentuan Diklat (Sharing/Single Room & Sesama/Beda Jenis Kelamin),
    serta membuat reservasi secara atomik.
    """
    authentication_classes = [CsrfExemptSessionAuthentication]
    permission_classes = [AllowAny]

    def _get_session_user(self, request):
        user = getattr(request, 'user', None)
        if user and getattr(user, 'is_authenticated', False):
            return user
        raw_req = getattr(request, '_request', None)
        raw_user = getattr(raw_req, 'user', None) if raw_req else None
        if raw_user and getattr(raw_user, 'is_authenticated', False):
            return raw_user
        return None

    def _is_authorized_to(self, request, to_req):
        user = self._get_session_user(request)
        if not user:
            return False
        if user.is_superuser or str(getattr(user, 'role', '')).lower() in ('to', 'admin', 'petugas', 'upu', 'cs') or can_do(user, 'tbl_to_quota', 'edit'):
            return True
        if to_req.to_user_id == user.id:
            return True
        return False

    def post(self, request, token):
        to_req = get_object_or_404(TOAssignment.objects.select_related('to_user', 'confirmed_by'), share_token=token)

        if not self._is_authorized_to(request, to_req):
            return Response(
                {'error': 'Akses ditolak. Fitur Input Check In Massal hanya dapat diakses dan diubah oleh Training Officer (TO) atau Petugas/Admin.'},
                status=status.HTTP_403_FORBIDDEN
            )

        if to_req.status != TOAssignment.STATUS_KONFIRMASI:
            return Response(
                {'error': 'Formulir ini belum aktif karena kuota kamar belum dikonfirmasi atau telah ditutup.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if timezone.localdate() > to_req.check_out:
            return Response(
                {'error': f"Masa berlaku formulir untuk periode {to_req.check_in.strftime('%d/%m/%Y')} s.d {to_req.check_out.strftime('%d/%m/%Y')} telah berakhir."},
                status=status.HTTP_400_BAD_REQUEST
            )

        raw_participants = request.data.get('participants') or []
        if not isinstance(raw_participants, list) or len(raw_participants) == 0:
            return Response(
                {'error': 'Silakan masukkan minimal 1 nama calon penghuni / peserta diklat.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        parsed_participants = []
        seen_names = set()
        for idx, row in enumerate(raw_participants, start=1):
            if not isinstance(row, dict):
                continue
            p_name = str(row.get('name', '') or row.get('guest_name', '') or '').strip()
            if not p_name:
                return Response(
                    {'error': f"Baris ke-{idx}: Nama lengkap penghuni / peserta wajib diisi."},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if p_name.lower() in seen_names:
                return Response(
                    {'error': f"Baris ke-{idx}: Terdapat duplikasi nama '{p_name}' dalam daftar input massal."},
                    status=status.HTTP_400_BAD_REQUEST
                )
            seen_names.add(p_name.lower())

            p_gender = _normalize_gender_input(row.get('gender', ''))
            if p_gender not in ('Laki-laki', 'Perempuan'):
                return Response(
                    {
                        'error': (
                            f"Baris ke-{idx} ({p_name}): Jenis Kelamin tidak valid atau belum diisi. "
                            f"Gunakan 'Laki-laki' (L) atau 'Perempuan' (P)."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )
            p_inst = str(row.get('institution', '') or '').strip() or to_req.training_name
            p_wa = str(row.get('wa', '') or row.get('guest_wa', '') or '').strip() or '-'
            p_bed_id = row.get('bed_id')
            p_room_id = row.get('room_id')

            parsed_participants.append({
                'index': idx,
                'name': p_name,
                'gender': p_gender,
                'institution': p_inst,
                'wa': p_wa,
                'bed_id': int(p_bed_id) if str(p_bed_id or '').isdigit() else None,
                'room_id': int(p_room_id) if str(p_room_id or '').isdigit() else None,
            })

        if not parsed_participants:
            return Response(
                {'error': 'Data penghuni masih kosong. Pastikan kolom Nama dan Jenis Kelamin terisi.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        existing_active_rsvs = list(
            Reservation.objects.filter(
                to_assignment=to_req,
                status=BookingRequest.STATUS_KONFIRMASI
            ).values_list('guest_name', flat=True)
        )
        existing_names_lower = {en.strip().lower() for en in existing_active_rsvs if en}
        for p in parsed_participants:
            if p['name'].strip().lower() in existing_names_lower:
                return Response(
                    {
                        'error': (
                            f"Peserta atas nama '{p['name']}' sudah terdaftar dalam Diklat ini. "
                            f"Peserta yang sudah terdaftar tidak dapat didaftarkan ulang."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        try:
            with transaction.atomic():
                allocated_rooms = list(
                    to_req.rooms.filter(building__visible=True)
                    .select_related('building')
                    .prefetch_related('beds')
                    .order_by('building__order', 'building__name', 'number')
                )
                if not allocated_rooms:
                    return Response(
                        {'error': 'Belum ada alokasi kamar yang dikonfirmasi untuk Diklat ini.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                is_single_mode = (to_req.fill_mode == 'Single Room')

                room_states = []
                room_state_by_id = {}
                total_free_slots = 0

                for room in allocated_rooms:
                    locked_beds = list(Bed.objects.select_for_update().filter(room=room).order_by('code'))
                    existing_rsvs = list(
                        Reservation.objects.filter(
                            room=room,
                            status=BookingRequest.STATUS_KONFIRMASI,
                            check_in__lt=to_req.check_out,
                            check_out__gt=to_req.check_in,
                        )
                    )
                    occupied_bed_ids = {r.bed_id for r in existing_rsvs}
                    occupant_genders = [r.gender for r in existing_rsvs if r.gender]

                    room_single = is_single_mode or bool(room.single_bed_only)
                    max_occupants = 1 if room_single else 2
                    remaining_slots = max(0, max_occupants - len(existing_rsvs))

                    free_beds = []
                    for b in locked_beds:
                        if room.single_bed_only and b.code.upper() == 'B':
                            continue
                        if b.id in occupied_bed_ids:
                            continue
                        if len(free_beds) < remaining_slots:
                            free_beds.append(b)

                    total_free_slots += len(free_beds)

                    st = {
                        'room': room,
                        'free_beds': free_beds,
                        'occupant_genders': occupant_genders,
                        'max_occupants': max_occupants,
                    }
                    room_states.append(st)
                    room_state_by_id[room.id] = st

                if len(parsed_participants) > total_free_slots:
                    return Response(
                        {
                            'error': (
                                f"Jumlah peserta yang dimasukkan ({len(parsed_participants)} orang) "
                                f"melebihi sisa kapasitas kamar yang tersedia ({total_free_slots} slot tersisa)."
                            )
                        },
                        status=status.HTTP_400_BAD_REQUEST
                    )

                def _can_assign(st, gender_val):
                    if not st['free_beds']:
                        return False
                    if to_req.gender_split == 'Sesama Jenis' and st['occupant_genders']:
                        if any(g != gender_val for g in st['occupant_genders']):
                            return False
                    return True

                allocations = [None] * len(parsed_participants)

                # Pass 1: Peserta yang memilih bed spesifik
                for i, p in enumerate(parsed_participants):
                    if p['bed_id']:
                        target_st = None
                        target_bed_obj = None
                        for st in room_states:
                            for idx_b, b in enumerate(st['free_beds']):
                                if b.id == p['bed_id']:
                                    target_st = st
                                    if not _can_assign(st, p['gender']):
                                        return Response(
                                            {
                                                'error': (
                                                    f"Kamar {st['room'].key} (Bed {b.code}) tidak dapat diisi oleh {p['name']} ({p['gender']}) "
                                                    f"karena tidak sesuai ketentuan '{to_req.gender_split}'."
                                                )
                                            },
                                            status=status.HTTP_400_BAD_REQUEST
                                        )
                                    target_bed_obj = st['free_beds'].pop(idx_b)
                                    break
                            if target_bed_obj:
                                break
                        if target_bed_obj:
                            target_st['occupant_genders'].append(p['gender'])
                            allocations[i] = (target_st['room'], target_bed_obj)

                # Pass 2: Peserta yang memilih room spesifik (belum bed)
                for i, p in enumerate(parsed_participants):
                    if allocations[i] is None and p['room_id'] and p['room_id'] in room_state_by_id:
                        st = room_state_by_id[p['room_id']]
                        if not _can_assign(st, p['gender']):
                            return Response(
                                {
                                    'error': (
                                        f"Kamar {st['room'].key} tidak dapat diisi oleh {p['name']} ({p['gender']}) "
                                        f"karena tidak sesuai ketentuan '{to_req.gender_split}' atau kamar sudah penuh."
                                    )
                                },
                                status=status.HTTP_400_BAD_REQUEST
                            )
                        chosen_bed = st['free_beds'].pop(0)
                        st['occupant_genders'].append(p['gender'])
                        allocations[i] = (st['room'], chosen_bed)

                # Pass 3: Alokasi otomatis untuk sisa peserta
                for i, p in enumerate(parsed_participants):
                    if allocations[i] is not None:
                        continue

                    chosen_state = None
                    if to_req.gender_split == 'Sesama Jenis' and not is_single_mode:
                        # Prioritaskan kamar yang sudah ada 1 orang bergender sama
                        for st in room_states:
                            if _can_assign(st, p['gender']) and len(st['occupant_genders']) > 0:
                                chosen_state = st
                                break

                    if chosen_state is None:
                        for st in room_states:
                            if _can_assign(st, p['gender']):
                                chosen_state = st
                                break

                    if chosen_state is None:
                        return Response(
                            {
                                'error': (
                                    f"Tidak dapat menemukan kamar kosong yang sesuai untuk peserta ke-{p['index']} "
                                    f"({p['name']} - {p['gender']}) dengan aturan '{to_req.fill_mode}' & '{to_req.gender_split}'. "
                                    f"Silakan periksa komposisi jenis kelamin peserta."
                                )
                            },
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    chosen_bed = chosen_state['free_beds'].pop(0)
                    chosen_state['occupant_genders'].append(p['gender'])
                    allocations[i] = (chosen_state['room'], chosen_bed)

                acting_user = self._get_session_user(request) or to_req.to_user
                created_rsvs = []

                for i, p in enumerate(parsed_participants):
                    target_room, target_bed = allocations[i]
                    rsv = create_reservation_atomic(
                        guest_name=p['name'],
                        room=target_room,
                        bed=target_bed,
                        check_in=to_req.check_in,
                        check_out=to_req.check_out,
                        to_assignment=to_req,
                        guest_wa=p['wa'],
                        gender=p['gender'],
                        institution=p['institution'],
                        training_name=to_req.training_name,
                        source='Peserta Diklat (TO - Massal)',
                        by_user=acting_user,
                    )
                    try:
                        _create_invoice_for_reservation(rsv, target_bed, to_req.check_in, to_req.check_out, extra_bed=False)
                    except Exception:
                        pass

                    created_rsvs.append({
                        'rsv_id': rsv.id,
                        'rsv_code': rsv.code,
                        'guest_name': rsv.guest_name,
                        'gender': rsv.gender,
                        'institution': rsv.institution,
                        'room_key': target_room.key,
                        'bed_code': target_bed.code,
                        'building_name': target_room.building.name,
                    })

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            if to_req.to_user:
                try:
                    InAppNotification.objects.create(
                        title=f"Check In Massal: {to_req.training_name}",
                        message=f"Berhasil melakukan check in massal untuk {len(created_rsvs)} peserta pada Diklat '{to_req.training_name}'.",
                        category=InAppNotification.CATEGORY_BOOKING,
                        link_url="/pemesanan/diklat-to/",
                        recipient=to_req.to_user,
                        target_role='TO'
                    )
                except Exception:
                    pass

            return Response({
                'message': f"Check In Massal berhasil! {len(created_rsvs)} peserta telah didaftarkan ke kamar masing-masing.",
                'count': len(created_rsvs),
                'created_participants': created_rsvs,
                'state': _build_to_shared_state(to_req, request=request),
            }, status=status.HTTP_201_CREATED)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


class TOSharedParticipantManageAPIView(APIView):
    """
    API pada Link Khusus TO (/api/diklat/<token>/participants/<rsv_id>/manage/)
    agar HANYA Training Officer (TO) / Admin / Petugas yang dapat menghapus
    atau memindahkan / menukar kamar calon penghuni.
    Peserta tidak diizinkan memindahkan kamar sendiri.
    """
    authentication_classes = [CsrfExemptSessionAuthentication]
    permission_classes = [AllowAny]

    def _get_session_user(self, request):
        user = getattr(request, 'user', None)
        if user and getattr(user, 'is_authenticated', False):
            return user
        raw_req = getattr(request, '_request', None)
        raw_user = getattr(raw_req, 'user', None) if raw_req else None
        if raw_user and getattr(raw_user, 'is_authenticated', False):
            return raw_user
        return None

    def _is_authorized_to(self, request, to_req):
        user = self._get_session_user(request)
        if not user:
            return False
        if user.is_superuser or str(getattr(user, 'role', '')).lower() in ('to', 'admin', 'petugas', 'upu', 'cs') or can_do(user, 'tbl_to_quota', 'edit'):
            return True
        if to_req.to_user_id == user.id:
            return True
        return False

    def delete(self, request, token, rsv_id):
        to_req = get_object_or_404(TOAssignment, share_token=token)
        if not self._is_authorized_to(request, to_req):
            return Response(
                {'error': 'Peserta tidak dapat menghapus atau memindahkan kamar sendiri. Hanya Training Officer (TO) yang dapat mengelola kamar peserta.'},
                status=status.HTTP_403_FORBIDDEN
            )
        return self._handle_delete(request, token, rsv_id)

    def post(self, request, token, rsv_id):
        to_req = get_object_or_404(TOAssignment, share_token=token)
        if not self._is_authorized_to(request, to_req):
            return Response(
                {'error': 'Peserta tidak dapat melakukan pindah kamar sendiri. Pemindahan kamar peserta hanya dapat dilakukan oleh Training Officer (TO).'},
                status=status.HTTP_403_FORBIDDEN
            )
        action = str(request.data.get('action', '')).strip().lower()
        if action == 'delete':
            return self._handle_delete(request, token, rsv_id)
        elif action == 'move':
            return self._handle_move(request, token, rsv_id)
        return Response({'error': "Aksi tidak valid. Gunakan 'delete' atau 'move'."}, status=status.HTTP_400_BAD_REQUEST)

    def _get_reservation_for_to(self, to_req, rsv_id):
        allocated_room_ids = list(to_req.rooms.values_list('id', flat=True))
        return get_object_or_404(
            Reservation.objects.select_related('room', 'bed', 'room__building'),
            pk=rsv_id,
            room_id__in=allocated_room_ids,
            status=BookingRequest.STATUS_KONFIRMASI,
        )

    def _handle_delete(self, request, token, rsv_id):
        to_req = get_object_or_404(TOAssignment, share_token=token)
        rsv = self._get_reservation_for_to(to_req, rsv_id)

        guest_name = rsv.guest_name
        room_key = rsv.room.key
        bed_code = rsv.bed.code

        with transaction.atomic():
            bed = Bed.objects.select_for_update().get(pk=rsv.bed_id)
            room = rsv.room

            BedNight.objects.filter(reservation=rsv).delete()
            rsv.status = BookingRequest.STATUS_BATAL
            rsv.save()

            bed.is_occupied = False
            bed.current_occupant = ''
            bed.save()

            refresh_room_occupancy(room)

            RoomHistory.objects.create(
                room=room,
                bed=bed,
                occupant_name=guest_name,
                action=f"Hapus Calon Penghuni oleh TO ({to_req.training_name})",
                by_user=request.user if request.user.is_authenticated else to_req.to_user,
            )

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        return Response({
            'message': f"Calon penghuni {guest_name} berhasil dihapus dari kamar {room_key} (Bed {bed_code}).",
            'state': _build_to_shared_state(to_req, request=request),
        })

    def _handle_move(self, request, token, rsv_id):
        to_req = get_object_or_404(TOAssignment, share_token=token)
        rsv = self._get_reservation_for_to(to_req, rsv_id)

        target_bed_id = request.data.get('target_bed_id')
        target_room_id = request.data.get('target_room_id')

        if not target_bed_id and not target_room_id:
            return Response({'error': 'Pilih nomor kamar / bed tujuan pemindahan.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                if target_bed_id:
                    target_bed = get_object_or_404(
                        Bed.objects.select_for_update().select_related('room', 'room__building'),
                        pk=target_bed_id
                    )
                    target_room = target_bed.room
                else:
                    target_room = get_object_or_404(Room.objects.select_related('building'), pk=target_room_id)
                    target_bed = Bed.objects.select_for_update().select_related('room', 'room__building').filter(
                        room=target_room
                    ).order_by('code').first()

                if not to_req.rooms.filter(id=target_room.id).exists():
                    return Response(
                        {'error': 'Kamar tujuan tidak termasuk dalam kuota Diklat ini.'},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                if target_bed.id == rsv.bed_id:
                    return Response({
                        'message': f"Posisi kamar {rsv.guest_name} tetap di {rsv.room.key} (Bed {rsv.bed.code}).",
                        'state': _build_to_shared_state(to_req, request=request),
                    })

                old_bed = Bed.objects.select_for_update().select_related('room', 'room__building').get(pk=rsv.bed_id)
                old_room = old_bed.room

                # Cek apakah bed tujuan sedang ditempati peserta lain dalam periode Diklat
                target_rsv = (
                    Reservation.objects.select_for_update()
                    .select_related('room', 'bed')
                    .filter(
                        bed=target_bed,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lt=to_req.check_out,
                        check_out__gt=to_req.check_in,
                    )
                    .exclude(pk=rsv.pk)
                    .first()
                )

                # Hitung daftar malam untuk pembaruan BedNight
                def _build_nights(c_in, c_out):
                    d = c_in
                    res = []
                    while d < c_out:
                        res.append(d)
                        d += timedelta(days=1)
                    return res

                if target_rsv is None:
                    # Pemindahan ke bed kosong
                    is_single_mode = (to_req.fill_mode == 'Single Room') or bool(target_room.single_bed_only)
                    other_target_rsvs = list(
                        Reservation.objects.filter(
                            room=target_room,
                            status=BookingRequest.STATUS_KONFIRMASI,
                            check_in__lt=to_req.check_out,
                            check_out__gt=to_req.check_in,
                        ).exclude(pk=rsv.pk)
                    )
                    if is_single_mode and len(other_target_rsvs) >= 1:
                        return Response(
                            {'error': f"Kamar tujuan {target_room.key} sudah terisi (ketentuan Single Room maksimal 1 penghuni)."},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    if is_single_mode and target_bed.code.upper() == 'B':
                        bed_a = Bed.objects.select_for_update().select_related('room', 'room__building').filter(
                            room=target_room, code__iexact='A'
                        ).first()
                        if bed_a:
                            target_bed = bed_a

                    if to_req.gender_split == 'Sesama Jenis' and len(other_target_rsvs) > 0:
                        for oth in other_target_rsvs:
                            if oth.gender and rsv.gender and oth.gender != rsv.gender:
                                return Response(
                                    {
                                        'error': (
                                            f"Kamar tujuan {target_room.key} dihuni peserta {oth.gender}. "
                                            f"Tidak dapat memindahkan peserta {rsv.gender} karena ketentuan Sesama Jenis."
                                        )
                                    },
                                    status=status.HTTP_400_BAD_REQUEST
                                )

                    nights = _build_nights(rsv.check_in, rsv.check_out)
                    BedNight.objects.filter(reservation=rsv).delete()
                    BedNight.objects.filter(
                        bed=target_bed,
                        date__in=nights,
                        reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
                    ).delete()
                    BedNight.objects.bulk_create([
                        BedNight(bed=target_bed, date=dt, reservation=rsv)
                        for dt in nights
                    ])

                    old_bed.is_occupied = False
                    old_bed.current_occupant = ''
                    old_bed.save()

                    target_bed.is_occupied = True
                    target_bed.current_occupant = rsv.guest_name
                    target_bed.save()

                    rsv.bed = target_bed
                    rsv.room = target_room
                    rsv.room_type = target_room.building.room_type
                    rsv.save()

                    refresh_room_occupancy(old_room)
                    if old_room.id != target_room.id:
                        refresh_room_occupancy(target_room)

                    RoomHistory.objects.create(
                        room=target_room,
                        bed=target_bed,
                        occupant_name=rsv.guest_name,
                        action=f"Pindah Kamar oleh TO dari {old_room.key} (Bed {old_bed.code}) ke {target_room.key} (Bed {target_bed.code})",
                        by_user=request.user if request.user.is_authenticated else to_req.to_user,
                    )
                    action_msg = f"Calon penghuni {rsv.guest_name} berhasil dipindahkan dari {old_room.key} (Bed {old_bed.code}) ke {target_room.key} (Bed {target_bed.code})."
                else:
                    # Tukar kamar (Swap) dengan penghuni di target_bed
                    if to_req.gender_split == 'Sesama Jenis' and old_room.id != target_room.id:
                        rem_old = Reservation.objects.filter(
                            room=old_room,
                            status=BookingRequest.STATUS_KONFIRMASI,
                            check_in__lt=to_req.check_out,
                            check_out__gt=to_req.check_in,
                        ).exclude(pk__in=[rsv.pk, target_rsv.pk])
                        for oth in rem_old:
                            if oth.gender and target_rsv.gender and oth.gender != target_rsv.gender:
                                return Response(
                                    {'error': f"Tidak dapat menukar kamar karena kamar {old_room.key} memiliki penghuni {oth.gender} (ketentuan Sesama Jenis)."},
                                    status=status.HTTP_400_BAD_REQUEST
                                )
                        rem_target = Reservation.objects.filter(
                            room=target_room,
                            status=BookingRequest.STATUS_KONFIRMASI,
                            check_in__lt=to_req.check_out,
                            check_out__gt=to_req.check_in,
                        ).exclude(pk__in=[rsv.pk, target_rsv.pk])
                        for oth in rem_target:
                            if oth.gender and rsv.gender and oth.gender != rsv.gender:
                                return Response(
                                    {'error': f"Tidak dapat menukar kamar karena kamar {target_room.key} memiliki penghuni {oth.gender} (ketentuan Sesama Jenis)."},
                                    status=status.HTTP_400_BAD_REQUEST
                                )

                    nights_1 = _build_nights(rsv.check_in, rsv.check_out)
                    nights_2 = _build_nights(target_rsv.check_in, target_rsv.check_out)

                    BedNight.objects.filter(reservation__in=[rsv, target_rsv]).delete()
                    BedNight.objects.filter(
                        bed__in=[old_bed, target_bed],
                        reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
                    ).delete()

                    BedNight.objects.bulk_create([
                        BedNight(bed=target_bed, date=dt, reservation=rsv)
                        for dt in nights_1
                    ] + [
                        BedNight(bed=old_bed, date=dt, reservation=target_rsv)
                        for dt in nights_2
                    ])

                    old_bed.is_occupied = True
                    old_bed.current_occupant = target_rsv.guest_name
                    old_bed.save()

                    target_bed.is_occupied = True
                    target_bed.current_occupant = rsv.guest_name
                    target_bed.save()

                    rsv.bed = target_bed
                    rsv.room = target_room
                    rsv.room_type = target_room.building.room_type
                    rsv.save()

                    target_rsv.bed = old_bed
                    target_rsv.room = old_room
                    target_rsv.room_type = old_room.building.room_type
                    target_rsv.save()

                    refresh_room_occupancy(old_room)
                    if old_room.id != target_room.id:
                        refresh_room_occupancy(target_room)

                    RoomHistory.objects.create(
                        room=target_room,
                        bed=target_bed,
                        occupant_name=rsv.guest_name,
                        action=f"Tukar Kamar oleh TO: {rsv.guest_name} ({old_room.key}) <-> {target_rsv.guest_name} ({target_room.key})",
                        by_user=request.user if request.user.is_authenticated else to_req.to_user,
                    )
                    action_msg = (
                        f"Berhasil menukar kamar: {rsv.guest_name} kini di {target_room.key} (Bed {target_bed.code}) "
                        f"dan {target_rsv.guest_name} di {old_room.key} (Bed {old_bed.code})."
                    )

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')
            return Response({
                'message': action_msg,
                'state': _build_to_shared_state(to_req, request=request),
            })
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)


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

        # Sinkronkan status & ringkasan penghuni kamar
        refresh_room_occupancy(rsv.room)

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

        RoomHistory.objects.create(
            room=rsv.room,
            bed=rsv.bed,
            occupant_name=rsv.guest_name,
            action=f"Check-Out Aktual ({rsv.code})",
            by_user=request.user
        )

        rsv.status = 'Selesai'
        rsv.save()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        messages.success(request, f"Tamu {rsv.guest_name} berhasil checkout dari {rsv.room.key}.")
        return redirect('actual_checkout')

    process_auto_checkin_checkout()
    active_reservations = Reservation.objects.filter(status='Sudah Dikonfirmasi').select_related('room', 'bed')
    checkout_logs = ActualCheckout.objects.select_related('room', 'bed', 'checked_out_by').all()[:50]
    return render(request, 'bookings/actual_checkout.html', {
        'active_reservations': active_reservations,
        'checkout_logs': checkout_logs,
    })


class BookingSettingsAPIView(APIView):
    """
    API untuk melihat dan memperbarui pengaturan jam operasional Check-In dan Check-Out (F-PK).
    Hanya Admin / Petugas yang berwenang mengubah pengaturan ini.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        setting = BookingSetting.get_settings()
        return Response({
            'check_in_time': setting.check_in_time.strftime('%H:%M') if setting.check_in_time else '14:00',
            'check_out_time': setting.check_out_time.strftime('%H:%M') if setting.check_out_time else '12:00',
            'auto_checkin_enabled': setting.auto_checkin_enabled,
            'auto_checkout_enabled': setting.auto_checkout_enabled,
            'updated_at': setting.updated_at.strftime('%d/%m/%Y %H:%M') if setting.updated_at else '-',
            'updated_by': setting.updated_by.get_full_name() or setting.updated_by.username if setting.updated_by else '-'
        })

    def post(self, request):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'booking_list', 'edit')
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang mengubah pengaturan jam check-in & check-out.'},
                status=status.HTTP_403_FORBIDDEN
            )

        setting = BookingSetting.get_settings()
        data = request.data or {}

        check_in_str = data.get('check_in_time')
        check_out_str = data.get('check_out_time')
        auto_checkin = data.get('auto_checkin_enabled')
        auto_checkout = data.get('auto_checkout_enabled')

        if check_in_str:
            try:
                parts = str(check_in_str).strip().split(':')
                h, m = int(parts[0]), int(parts[1])
                setting.check_in_time = datetime.strptime(f"{h:02d}:{m:02d}", "%H:%M").time()
            except Exception:
                return Response({'error': 'Format jam mulai check in tidak valid (gunakan format JJ:MM, contoh: 14:00).'}, status=status.HTTP_400_BAD_REQUEST)

        if check_out_str:
            try:
                parts = str(check_out_str).strip().split(':')
                h, m = int(parts[0]), int(parts[1])
                setting.check_out_time = datetime.strptime(f"{h:02d}:{m:02d}", "%H:%M").time()
            except Exception:
                return Response({'error': 'Format jam batas check out tidak valid (gunakan format JJ:MM, contoh: 12:00).'}, status=status.HTTP_400_BAD_REQUEST)

        if auto_checkin is not None:
            if isinstance(auto_checkin, str):
                setting.auto_checkin_enabled = auto_checkin.lower() in ('true', '1', 'yes', 'on')
            else:
                setting.auto_checkin_enabled = bool(auto_checkin)

        if auto_checkout is not None:
            if isinstance(auto_checkout, str):
                setting.auto_checkout_enabled = auto_checkout.lower() in ('true', '1', 'yes', 'on')
            else:
                setting.auto_checkout_enabled = bool(auto_checkout)

        setting.updated_by = request.user
        setting.save()

        # Otomatis sinkronkan status setelah perubahan setting
        sync_result = process_auto_checkin_checkout()

        return Response({
            'message': 'Pengaturan jam operasional check-in dan check-out berhasil disimpan.',
            'check_in_time': setting.check_in_time.strftime('%H:%M'),
            'check_out_time': setting.check_out_time.strftime('%H:%M'),
            'auto_checkin_enabled': setting.auto_checkin_enabled,
            'auto_checkout_enabled': setting.auto_checkout_enabled,
            'sync_result': sync_result,
        })


class RunAutoCheckInOutAPIView(APIView):
    """
    API untuk memicu sinkronisasi manual Auto Check-In dan Auto Check-Out segera.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'booking_list', 'edit') or can_do(request.user, 'actual_checkout', 'edit')
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang menjalankan sinkronisasi.'},
                status=status.HTTP_403_FORBIDDEN
            )

        result = process_auto_checkin_checkout()
        return Response({
            'message': f"Sinkronisasi berhasil: {result['checkout_count']} tamu otomatis di-checkout, {result['checkin_count']} tamu otomatis di-checkin.",
            'checkout_count': result['checkout_count'],
            'checkin_count': result['checkin_count'],
        })


def _normalize_gender_input(raw_val):
    """
    Menormalisasi input jenis kelamin dari form atau hasil copy-paste Excel
    menjadi 'Laki-laki' atau 'Perempuan'.
    """
    val = str(raw_val or '').strip().lower()
    if not val:
        return ''
    if val in ('l', 'lk', 'laki', 'laki-laki', 'laki - laki', 'laki2', 'pria', 'cowok', 'm', 'male', 'bapak', 'tn', 'tuan'):
        return 'Laki-laki'
    if val in ('p', 'pr', 'perempuan', 'wanita', 'cewek', 'f', 'female', 'w', 'ibu', 'ny', 'nona', 'nn'):
        return 'Perempuan'
    if val.startswith('l') or 'laki' in val or 'pria' in val:
        return 'Laki-laki'
    if val.startswith('p') or 'perempuan' in val or 'wanita' in val:
        return 'Perempuan'
    return ''


def _normalize_room_type_param(room_type):
    rt = str(room_type or '').strip()
    if rt in ('Standar', 'Standard', 'standard', 'standar'):
        return 'Standard'
    if rt in ('Executive', 'executive', 'Eksekutif', 'eksekutif'):
        return 'Executive'
    return 'Semua Type'


def _find_recommended_periods(check_in, check_out, room_type='Semua Type', rooms_requested=1, capacity_mode='Sharing Room', limit=5):
    """
    Mencari 5 rekomendasi periode tanggal yang tersedia dengan durasi malam (nights) yang sama
    apabila pada tanggal yang dipilih tidak ada kamar tersedia atau jumlah kamar kurang dari pesanan.
    """
    nights_count = max(1, (check_out - check_in).days)
    norm_type = _normalize_room_type_param(room_type)
    today = timezone.localdate()

    # Bangun kandidat tanggal mulai (prioritas tanggal terdekat setelah/sekitar check_in)
    candidate_starts = []
    seen_starts = {check_in}
    for delta in range(1, 95):
        fwd = check_in + timedelta(days=delta)
        if fwd not in seen_starts:
            seen_starts.add(fwd)
            candidate_starts.append(fwd)
        bwd = check_in - timedelta(days=delta)
        if bwd >= today and bwd not in seen_starts:
            seen_starts.add(bwd)
            candidate_starts.append(bwd)

    if not candidate_starts:
        return []

    min_date = min(candidate_starts)
    max_date = max(candidate_starts) + timedelta(days=nights_count)

    beds_with_active_rsv = (
        BedNight.objects.exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .values_list('bed_id', flat=True)
        .distinct()
    )
    manually_occupied_bed_ids = set(
        Bed.objects.filter(is_occupied=True)
        .exclude(id__in=beds_with_active_rsv)
        .values_list('id', flat=True)
    )

    beds_qs = (
        Bed.objects.select_related('room', 'room__building')
        .exclude(id__in=manually_occupied_bed_ids)
        .exclude(room__status__in=[Room.STATUS_RUSAK, Room.STATUS_HOLD])
        .exclude(Q(room__single_bed_only=True) & Q(code__iexact='B'))
        .filter(room__building__visible=True)
    )
    if norm_type in ('Executive', 'Standard'):
        beds_qs = beds_qs.filter(room__building__room_type=norm_type)

    eligible_beds = list(beds_qs.order_by('room__building__order', 'room__building__name', 'room__number', 'code'))
    if not eligible_beds:
        return []

    eligible_bed_ids = [b.id for b in eligible_beds]
    eligible_room_ids = list({b.room_id for b in eligible_beds})

    # Preload BedNight pada rentang [min_date, max_date]
    active_bed_nights = (
        BedNight.objects.filter(
            bed_id__in=eligible_bed_ids,
            date__gte=min_date,
            date__lt=max_date,
        )
        .exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .values_list('bed_id', 'bed__room_id', 'date')
    )
    occupied_dates_by_bed = {}
    occupied_dates_by_room = {}
    for b_id, r_id, dt in active_bed_nights:
        occupied_dates_by_bed.setdefault(b_id, set()).add(dt)
        occupied_dates_by_room.setdefault(r_id, set()).add(dt)

    # Preload TOAssignment terkonfirmasi pada rentang [min_date, max_date]
    to_locks = (
        TOAssignment.objects.filter(
            status=TOAssignment.STATUS_KONFIRMASI,
            check_in__lt=max_date,
            check_out__gt=min_date,
            rooms__id__in=eligible_room_ids,
        )
        .values_list('rooms__id', 'check_in', 'check_out')
    )
    to_intervals_by_room = {}
    for r_id, t_in, t_out in to_locks:
        if r_id:
            to_intervals_by_room.setdefault(r_id, []).append((t_in, t_out))

    is_single_mode = (capacity_mode == 'Single Room')
    full_matches = []
    partial_matches = []

    for cand_in in candidate_starts:
        cand_out = cand_in + timedelta(days=nights_count)
        cand_nights = [cand_in + timedelta(days=i) for i in range(nights_count)]
        cand_nights_set = set(cand_nights)

        rooms_free_beds = {}
        for b in eligible_beds:
            r_id = b.room_id
            # Cek apakah kamar dikunci TOAssignment pada periode ini
            to_locked = False
            for t_in, t_out in to_intervals_by_room.get(r_id, []):
                if t_in < cand_out and t_out > cand_in:
                    to_locked = True
                    break
            if to_locked:
                continue

            # Jika Single Room, kamar harus benar-benar kosong (tidak ada bed lain yang terisi di kamar tsb)
            if is_single_mode and (occupied_dates_by_room.get(r_id, set()) & cand_nights_set):
                continue

            # Cek apakah bed ini kosong di seluruh malam cand_nights
            if occupied_dates_by_bed.get(b.id, set()) & cand_nights_set:
                continue

            rooms_free_beds.setdefault(r_id, []).append(b.id)

        avail_rooms_count = len(rooms_free_beds)
        if avail_rooms_count <= 0:
            continue

        if is_single_mode:
            avail_beds_count = avail_rooms_count
        else:
            avail_beds_count = sum(len(b_list) for b_list in rooms_free_beds.values())

        item = {
            'check_in': cand_in.strftime('%Y-%m-%d'),
            'check_out': cand_out.strftime('%Y-%m-%d'),
            'check_in_label': cand_in.strftime('%d/%m/%Y'),
            'check_out_label': cand_out.strftime('%d/%m/%Y'),
            'nights': nights_count,
            'available_rooms_count': avail_rooms_count,
            'available_beds_count': avail_beds_count,
            'meets_requested_quota': avail_rooms_count >= rooms_requested,
        }

        if avail_rooms_count >= rooms_requested:
            full_matches.append(item)
            if len(full_matches) >= limit:
                break
        else:
            partial_matches.append(item)

    recommendations = list(full_matches[:limit])
    if len(recommendations) < limit and partial_matches:
        partial_sorted = sorted(
            partial_matches,
            key=lambda x: (-x['available_rooms_count'], x['check_in'])
        )
        for pm in partial_sorted:
            if len(recommendations) >= limit:
                break
            recommendations.append(pm)

    return recommendations[:limit]


@login_required
def bulk_checkin_view(request):
    """
    Halaman Menubar Check In Massal:
    Memungkinkan Admin/Petugas memesan & check-in kamar secara massal berdasarkan:
    - Periode tanggal & jumlah kamar yang dipesan
    - Pilihan Type Kamar (Executive / Standar / Semua Type)
    - Checklist Gedung & Checklist Nomor Kamar sesuai ketersediaan
    - Penghuni dalam 1 Kamar (Sesama Jenis / Beda Jenis Kelamin)
    - Kapasitas Per Kamar (Sharing Room / Single Room)
    - Nama Diklat (Opsional) & Nama PIC (Opsional)
    - 5 Rekomendasi Periode Tanggal otomatis jika kamar tidak tersedia / kurang pada tanggal yang dipilih
    - Input Massal peserta/penghuni dengan Copy-Paste dari Excel (Nama, Jenis Kelamin, Alamat/Instansi, No.HP/WA opsional)
    """
    process_auto_checkin_checkout()
    recent_bulk_bookings = list(
        BookingRequest.objects.filter(source='CheckIn_Massal')
        .prefetch_related('reservations', 'reservations__room', 'reservations__bed', 'reservations__room__building')
        .order_by('-created_at')[:25]
    )
    buildings = list(Building.objects.filter(visible=True).order_by('order', 'name'))
    return render(request, 'bookings/bulk_checkin.html', {
        'recent_bulk_bookings': recent_bulk_bookings,
        'buildings': buildings,
    })


class BulkCheckInAvailabilityAPIView(APIView):
    """
    API Cek Ketersediaan Kamar untuk Check In Massal (/api/bookings/bulk-checkin/availability/).
    Mengembalikan:
    - Daftar gedung dan kamar yang tersedia beserta status hunian eksisting di kamar tersebut
    - 5 rekomendasi periode tanggal yang tersedia apabila kamar penuh atau kurang dari jumlah yang dipesan
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from_str = str(request.query_params.get('from', '')).strip()
        to_str = str(request.query_params.get('to', '')).strip()
        raw_room_type = request.query_params.get('room_type', 'Semua Type')
        room_type = _normalize_room_type_param(raw_room_type)
        capacity_mode = str(request.query_params.get('capacity_mode', 'Sharing Room')).strip() or 'Sharing Room'
        if capacity_mode not in ('Sharing Room', 'Single Room'):
            capacity_mode = 'Sharing Room'

        try:
            rooms_requested = max(1, int(request.query_params.get('rooms_requested', 1) or 1))
        except (ValueError, TypeError):
            rooms_requested = 1

        if not from_str or not to_str:
            return Response(
                {'error': 'Parameter tanggal Check-In (from) dan Check-Out (to) wajib diisi.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            check_in = datetime.strptime(from_str, '%Y-%m-%d').date()
            check_out = datetime.strptime(to_str, '%Y-%m-%d').date()
        except ValueError:
            return Response(
                {'error': 'Format tanggal tidak valid (gunakan YYYY-MM-DD).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if check_in >= check_out:
            return Response(
                {'error': 'Tanggal Check-Out harus setelah Tanggal Check-In.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        nights = max(1, (check_out - check_in).days)
        avail_beds = list(get_available_beds(check_in, check_out, room_type=room_type))
        candidate_room_ids = list({b.room_id for b in avail_beds})

        # Cek apakah di kamar yang memiliki bed kosong tersebut sudah ada penghuni (mis. 1 bed terisi, 1 bed kosong)
        existing_rsvs = []
        if candidate_room_ids:
            existing_rsvs = list(
                Reservation.objects.filter(
                    room_id__in=candidate_room_ids,
                    status=BookingRequest.STATUS_KONFIRMASI,
                    check_in__lt=check_out,
                    check_out__gt=check_in,
                ).order_by('id')
            )
        existing_by_room = {}
        for rsv in existing_rsvs:
            existing_by_room.setdefault(rsv.room_id, []).append(rsv)

        is_single_mode = (capacity_mode == 'Single Room')

        # Kelompokkan per Gedung -> Kamar -> Bed
        buildings_map = {}
        all_buildings_qs = Building.objects.filter(visible=True).order_by('order', 'name')
        if room_type in ('Executive', 'Standard'):
            all_buildings_qs = all_buildings_qs.filter(room_type=room_type)

        for bldg in all_buildings_qs:
            buildings_map[bldg.id] = {
                'building_id': bldg.id,
                'building_name': bldg.name,
                'room_type': bldg.room_type,
                'rooms_dict': {},
            }

        filtered_beds = []
        for b in avail_beds:
            r_id = b.room_id
            room_existing = existing_by_room.get(r_id, [])
            # Jika Single Room, kamar yang sudah ada penghuninya tidak bisa dipilih sebagai Single Room
            if is_single_mode and len(room_existing) > 0:
                continue

            bldg_id = b.room.building_id
            if bldg_id not in buildings_map:
                buildings_map[bldg_id] = {
                    'building_id': bldg_id,
                    'building_name': b.room.building.name,
                    'room_type': b.room.building.room_type,
                    'rooms_dict': {},
                }

            rooms_dict = buildings_map[bldg_id]['rooms_dict']
            if r_id not in rooms_dict:
                existing_genders = [er.gender for er in room_existing if er.gender]
                existing_gender = existing_genders[0] if existing_genders else None
                rooms_dict[r_id] = {
                    'room_id': r_id,
                    'room_key': b.room.key,
                    'room_number': b.room.number,
                    'building_id': bldg_id,
                    'building_name': b.room.building.name,
                    'room_type': b.room.building.room_type,
                    'single_bed_only': bool(b.room.single_bed_only),
                    'existing_occupants_count': len(room_existing),
                    'existing_gender': existing_gender,
                    'beds': [],
                }

            # Jika Single Room, cukup gunakan 1 bed (Bed A / bed pertama yang tersedia) untuk kamar tersebut
            if is_single_mode and len(rooms_dict[r_id]['beds']) >= 1:
                continue

            rooms_dict[r_id]['beds'].append({
                'bed_id': b.id,
                'bed_code': b.code,
            })
            filtered_beds.append({
                'bed_id': b.id,
                'bed_code': b.code,
                'room_id': r_id,
                'room_key': b.room.key,
                'room_number': b.room.number,
                'building_id': bldg_id,
                'building_name': b.room.building.name,
                'room_type': b.room.building.room_type,
            })

        buildings_list = []
        total_available_rooms = 0
        for bldg_data in buildings_map.values():
            rooms_list = list(bldg_data['rooms_dict'].values())
            for r_info in rooms_list:
                r_info['available_beds_count'] = len(r_info['beds'])
            total_available_rooms += len(rooms_list)
            buildings_list.append({
                'building_id': bldg_data['building_id'],
                'building_name': bldg_data['building_name'],
                'room_type': bldg_data['room_type'],
                'available_rooms_count': len(rooms_list),
                'rooms': rooms_list,
            })

        is_sufficient = (total_available_rooms > 0) and (total_available_rooms >= rooms_requested)
        recommended_periods = []
        if not is_sufficient or request.query_params.get('include_recommendations') == '1':
            recommended_periods = _find_recommended_periods(
                check_in=check_in,
                check_out=check_out,
                room_type=room_type,
                rooms_requested=rooms_requested,
                capacity_mode=capacity_mode,
                limit=5,
            )

        return Response({
            'check_in': check_in.strftime('%Y-%m-%d'),
            'check_out': check_out.strftime('%Y-%m-%d'),
            'nights': nights,
            'room_type': room_type,
            'capacity_mode': capacity_mode,
            'rooms_requested': rooms_requested,
            'available_count': len(filtered_beds),
            'available_rooms_count': total_available_rooms,
            'is_sufficient': is_sufficient,
            'buildings': buildings_list,
            'recommended_periods': recommended_periods,
        })


class BulkCheckInSubmitAPIView(APIView):
    """
    API Eksekusi Check In Massal (/api/bookings/bulk-checkin/submit/).
    Memproses pemilihan gedung, nomor kamar, aturan jenis kelamin (Sesama Jenis / Beda Jenis Kelamin),
    kapasitas kamar (Sharing Room / Single Room), Nama Diklat (opsional), Nama PIC (opsional),
    serta daftar penghuni hasil input massal / copy-paste Excel.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'bulk_checkin', 'add')
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang dapat memproses Check In Massal.'},
                status=status.HTTP_403_FORBIDDEN
            )

        data = request.data or {}
        check_in_str = str(data.get('check_in', '')).strip()
        check_out_str = str(data.get('check_out', '')).strip()
        raw_room_type = data.get('room_type', 'Semua Type')
        room_type = _normalize_room_type_param(raw_room_type)

        gender_rule = str(data.get('gender_rule', 'Sesama Jenis')).strip() or 'Sesama Jenis'
        if gender_rule not in ('Sesama Jenis', 'Beda Jenis Kelamin'):
            gender_rule = 'Sesama Jenis'

        capacity_mode = str(data.get('capacity_mode', 'Sharing Room')).strip() or 'Sharing Room'
        if capacity_mode not in ('Sharing Room', 'Single Room'):
            capacity_mode = 'Sharing Room'

        training_name = str(data.get('training_name', '') or '').strip()
        pic_name = str(data.get('pic_name', '') or '').strip()

        try:
            rooms_requested = max(1, int(data.get('rooms_requested', 1) or 1))
        except (ValueError, TypeError):
            rooms_requested = 1

        if not check_in_str or not check_out_str:
            return Response(
                {'error': 'Periode tanggal Check-In dan Check-Out wajib diisi.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            check_in = datetime.strptime(check_in_str, '%Y-%m-%d').date()
            check_out = datetime.strptime(check_out_str, '%Y-%m-%d').date()
        except ValueError:
            return Response(
                {'error': 'Format tanggal tidak valid (gunakan YYYY-MM-DD).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        if check_in >= check_out:
            return Response(
                {'error': 'Tanggal Check-Out harus setelah Tanggal Check-In.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        raw_room_ids = data.get('room_ids') or []
        if not isinstance(raw_room_ids, list) or len(raw_room_ids) == 0:
            return Response(
                {'error': 'Silakan ceklist minimal 1 Nomor Kamar yang tersedia.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        clean_room_ids = []
        for rid in raw_room_ids:
            try:
                rid_int = int(rid)
                if rid_int not in clean_room_ids:
                    clean_room_ids.append(rid_int)
            except (ValueError, TypeError):
                continue

        if not clean_room_ids:
            return Response(
                {'error': 'Nomor kamar yang dipilih tidak valid.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        raw_participants = data.get('participants') or []
        if not isinstance(raw_participants, list) or len(raw_participants) == 0:
            return Response(
                {'error': 'Silakan masukkan daftar penghuni/peserta (bisa melalui Copy-Paste dari Excel atau tabel input).'},
                status=status.HTTP_400_BAD_REQUEST
            )

        parsed_participants = []
        for idx, row in enumerate(raw_participants, start=1):
            if not isinstance(row, dict):
                continue
            p_name = str(row.get('name', '') or '').strip()
            if not p_name:
                continue
            p_gender = _normalize_gender_input(row.get('gender', ''))
            if p_gender not in ('Laki-laki', 'Perempuan'):
                return Response(
                    {
                        'error': (
                            f"Baris ke-{idx} ({p_name}): Jenis Kelamin tidak valid atau belum diisi. "
                            f"Gunakan 'Laki-laki' (L) atau 'Perempuan' (P)."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )
            p_inst = str(row.get('institution', '') or '').strip()
            p_wa = str(row.get('wa', '') or '').strip()
            p_room_id = row.get('room_id')
            p_bed_id = row.get('bed_id')
            parsed_participants.append({
                'index': idx,
                'name': p_name,
                'gender': p_gender,
                'institution': p_inst,
                'wa': p_wa,
                'room_id': int(p_room_id) if str(p_room_id or '').isdigit() else None,
                'bed_id': int(p_bed_id) if str(p_bed_id or '').isdigit() else None,
            })

        if not parsed_participants:
            return Response(
                {'error': 'Data penghuni masih kosong. Pastikan kolom Nama dan Jenis Kelamin terisi.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Cek ketersediaan kamar secara keseluruhan terlebih dahulu
        avail_beds = list(get_available_beds(check_in, check_out, room_type=room_type))
        avail_bed_ids = {b.id for b in avail_beds}
        avail_room_ids = {b.room_id for b in avail_beds}

        for rid in clean_room_ids:
            if rid not in avail_room_ids:
                r_obj = Room.objects.filter(pk=rid).first()
                r_label = r_obj.key if r_obj else str(rid)
                recommended = _find_recommended_periods(
                    check_in=check_in,
                    check_out=check_out,
                    room_type=room_type,
                    rooms_requested=rooms_requested,
                    capacity_mode=capacity_mode,
                    limit=5,
                )
                return Response(
                    {
                        'error': f"Kamar {r_label} tidak tersedia pada periode {check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}.",
                        'recommended_periods': recommended,
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

        selected_rooms = list(
            Room.objects.select_related('building')
            .filter(id__in=clean_room_ids)
            .order_by('building__order', 'building__name', 'number')
        )

        is_single_mode = (capacity_mode == 'Single Room')

        try:
            with transaction.atomic():
                # Kunci bed di semua kamar terpilih dan bangun state alokasi kamar
                room_states = []
                room_state_by_id = {}

                for room in selected_rooms:
                    locked_beds = list(Bed.objects.select_for_update().filter(room=room).order_by('code'))
                    existing_rsvs = list(
                        Reservation.objects.filter(
                            room=room,
                            status=BookingRequest.STATUS_KONFIRMASI,
                            check_in__lt=check_out,
                            check_out__gt=check_in,
                        )
                    )
                    occupied_bed_ids_in_room = {r.bed_id for r in existing_rsvs}
                    occupant_genders = [r.gender for r in existing_rsvs if r.gender]

                    room_single = is_single_mode or bool(room.single_bed_only)
                    max_occupants = 1 if room_single else 2
                    remaining_slots = max(0, max_occupants - len(existing_rsvs))

                    free_beds = []
                    for b in locked_beds:
                        if room.single_bed_only and b.code.upper() == 'B':
                            continue
                        if b.id in occupied_bed_ids_in_room:
                            continue
                        if b.id not in avail_bed_ids:
                            continue
                        if len(free_beds) < remaining_slots:
                            free_beds.append(b)

                    st = {
                        'room': room,
                        'free_beds': free_beds,
                        'occupant_genders': occupant_genders,
                        'max_occupants': max_occupants,
                    }
                    room_states.append(st)
                    room_state_by_id[room.id] = st

                def _can_assign(st, gender_val):
                    if not st['free_beds']:
                        return False
                    if gender_rule == 'Sesama Jenis' and st['occupant_genders']:
                        if any(g != gender_val for g in st['occupant_genders']):
                            return False
                    return True

                allocations = [None] * len(parsed_participants)

                # Pass 1: Peserta yang memilih kamar/bed spesifik dari preview
                for i, p in enumerate(parsed_participants):
                    if p['room_id'] and p['room_id'] in room_state_by_id:
                        st = room_state_by_id[p['room_id']]
                        if not _can_assign(st, p['gender']):
                            raise ValidationError(
                                f"Peserta {p['name']} ({p['gender']}) tidak dapat ditempatkan di kamar {st['room'].key} "
                                f"karena keterbatasan kapasitas atau aturan '{gender_rule}'."
                            )
                        chosen_bed = None
                        if p['bed_id']:
                            for idx_b, b_obj in enumerate(st['free_beds']):
                                if b_obj.id == p['bed_id']:
                                    chosen_bed = st['free_beds'].pop(idx_b)
                                    break
                        if not chosen_bed:
                            chosen_bed = st['free_beds'].pop(0)
                        st['occupant_genders'].append(p['gender'])
                        allocations[i] = (st['room'], chosen_bed)

                # Pass 2: Alokasi otomatis untuk peserta lainnya
                for i, p in enumerate(parsed_participants):
                    if allocations[i] is not None:
                        continue

                    chosen_state = None
                    if gender_rule == 'Sesama Jenis' and not is_single_mode:
                        # Prioritaskan kamar yang sudah terisi 1 orang dengan jenis kelamin yang sama
                        for st in room_states:
                            if _can_assign(st, p['gender']) and len(st['occupant_genders']) > 0:
                                chosen_state = st
                                break

                    if chosen_state is None:
                        for st in room_states:
                            if _can_assign(st, p['gender']):
                                chosen_state = st
                                break

                    if chosen_state is None:
                        raise ValidationError(
                            f"Kapasitas kamar yang diceklist tidak mencukupi untuk menempatkan peserta ke-{p['index']} "
                            f"({p['name']} - {p['gender']}) dengan aturan '{capacity_mode}' & '{gender_rule}'. "
                            f"Silakan tambah ceklist nomor kamar yang dipilih."
                        )

                    chosen_bed = chosen_state['free_beds'].pop(0)
                    chosen_state['occupant_genders'].append(p['gender'])
                    allocations[i] = (chosen_state['room'], chosen_bed)

                used_room_ids = {rm.id for rm, _ in allocations if rm}
                first_p = parsed_participants[0]
                requester_display = pic_name or training_name or first_p['name']
                requester_wa = first_p['wa'] or '-'
                institution_display = training_name or first_p['institution'] or '-'
                booking_room_type = room_type if room_type in ('Executive', 'Standard') else selected_rooms[0].building.room_type

                note_parts = [
                    f"Check In Massal ({len(parsed_participants)} Penghuni, {len(used_room_ids)} Kamar)",
                    f"Type: {raw_room_type}",
                    f"Kapasitas: {capacity_mode}",
                    f"Penghuni: {gender_rule}",
                ]
                if training_name:
                    note_parts.append(f"Diklat: {training_name}")
                if pic_name:
                    note_parts.append(f"PIC: {pic_name}")

                booking = BookingRequest.objects.create(
                    requester_name=requester_display,
                    requester_wa=requester_wa,
                    institution_address=institution_display,
                    rooms_requested=max(len(used_room_ids), rooms_requested),
                    room_type_preference=booking_room_type,
                    check_in=check_in,
                    check_out=check_out,
                    note=' | '.join(note_parts),
                    status=BookingRequest.STATUS_KONFIRMASI,
                    source='CheckIn_Massal',
                    created_by=request.user,
                )

                created_reservations = []
                for i, p in enumerate(parsed_participants):
                    target_room, target_bed = allocations[i]
                    inst_val = p['institution']
                    if pic_name and inst_val:
                        inst_val = f"{inst_val} (PIC: {pic_name})"
                    elif pic_name and not inst_val:
                        inst_val = f"PIC: {pic_name}"

                    rsv = create_reservation_atomic(
                        guest_name=p['name'],
                        room=target_room,
                        bed=target_bed,
                        check_in=check_in,
                        check_out=check_out,
                        booking_request=booking,
                        guest_wa=p['wa'],
                        gender=p['gender'],
                        institution=inst_val,
                        training_name=training_name,
                        source='CheckIn_Massal',
                        by_user=request.user,
                    )
                    inv = _create_invoice_for_reservation(
                        rsv, target_bed, check_in, check_out, extra_bed=False
                    )
                    created_reservations.append({
                        'rsv_id': rsv.id,
                        'rsv_code': rsv.code,
                        'invoice_number': inv.invoice_number,
                        'guest_name': rsv.guest_name,
                        'gender': rsv.gender,
                        'institution': p['institution'] or '-',
                        'guest_wa': rsv.guest_wa or '-',
                        'building_name': target_room.building.name,
                        'room_key': target_room.key,
                        'room_number': target_room.number,
                        'bed_code': target_bed.code,
                        'room_type': target_room.building.room_type,
                    })

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            return Response({
                'message': (
                    f"Check In Massal berhasil diproses! {len(created_reservations)} penghuni telah ditempatkan "
                    f"di {len(used_room_ids)} kamar (Kode Booking: {booking.code})."
                ),
                'booking_id': booking.id,
                'booking_code': booking.code,
                'training_name': training_name,
                'pic_name': pic_name,
                'check_in': check_in.strftime('%d/%m/%Y'),
                'check_out': check_out.strftime('%d/%m/%Y'),
                'rooms_used_count': len(used_room_ids),
                'participants_count': len(created_reservations),
                'reservations': created_reservations,
            }, status=status.HTTP_201_CREATED)

        except ValidationError as ve:
            err_msg = ve.messages[0] if hasattr(ve, 'messages') and ve.messages else str(ve)
            return Response({'error': err_msg}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

