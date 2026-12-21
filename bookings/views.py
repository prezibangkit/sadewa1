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
from datetime import datetime, timedelta, date
import json
import re
from .models import BookingRequest, Reservation, BedNight, ActualCheckout, TOAssignment, BookingSetting, InternalOrder, BookingFormPhoto
from .services import (
    get_available_beds,
    create_reservation_atomic,
    process_auto_checkin_checkout,
    evaluate_reservation_schedule,
    get_pending_rooms_breakdown,
    compute_quota_adjusted_counts,
    get_effective_room_availability,
    RESIDENT_PORTAL_WA_FOOTER,
)
from .qr_generator import generate_qr_png_bytes
from rooms.models import Room, Bed, Building, RoomHistory
from rooms.views import refresh_room_occupancy
from access.permissions import can_view, can_do
from billing.models import InvoiceMeta, RoomTariff, InvoiceSetting
from display.models import ChangeStamp
from notifications.models import InAppNotification
from notifications.services import send_whatsapp_notification
from .export_utils import (
    generate_to_participants_excel,
    generate_to_participants_pdf,
    clean_filename,
    generate_reservations_excel,
    generate_reservations_pdf,
)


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
        exclude_rsv_id = request.query_params.get('exclude_reservation_id')
        exclude_booking_id = request.query_params.get('exclude_booking_id')
        capacity_mode = str(
            request.query_params.get('capacity_mode')
            or request.query_params.get('fill_mode')
            or 'Sharing Room'
        ).strip() or 'Sharing Room'
        if capacity_mode not in ('Sharing Room', 'Single Room'):
            capacity_mode = 'Sharing Room'
        try:
            rooms_requested = max(1, int(request.query_params.get('rooms_requested', 1) or 1))
        except (ValueError, TypeError):
            rooms_requested = 1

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
                'is_sufficient': False,
                'recommended_periods': [],
                'beds': [],
                'buildings': [],
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            process_auto_checkin_checkout(force=True)
        except Exception:
            pass

        beds = list(get_available_beds(
            check_in, check_out, room_type=room_type, building_id=building_id,
            exclude_to_assignment_id=exclude_to_id, exclude_reservation_id=exclude_rsv_id
        ))
        candidate_room_ids = list({b.room_id for b in beds})

        existing_by_room = {}
        total_beds_by_room = {}
        if candidate_room_ids:
            rsv_qs = (
                Reservation.objects.filter(
                    room_id__in=candidate_room_ids,
                    check_in__lt=check_out,
                    check_out__gt=check_in,
                )
                .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
            )
            if exclude_rsv_id:
                rsv_qs = rsv_qs.exclude(id=exclude_rsv_id)
            if exclude_to_id:
                rsv_qs = rsv_qs.exclude(to_assignment_id=exclude_to_id)
            for rsv in rsv_qs.order_by('id'):
                existing_by_room.setdefault(rsv.room_id, []).append(rsv)

            all_room_beds = (
                Bed.objects.filter(room_id__in=candidate_room_ids)
                .exclude(Q(room__single_bed_only=True) & Q(code__iexact='B'))
            )
            for rb in all_room_beds:
                total_beds_by_room[rb.room_id] = total_beds_by_room.get(rb.room_id, 0) + 1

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
                    'single_bed_only': bool(b.room.single_bed_only),
                    'beds': [],
                }
            rooms_dict[r_id]['beds'].append({
                'bed_id': b.id,
                'bed_code': b.code,
            })

        buildings_list = []
        for bldg_data in buildings_map.values():
            rooms_list = list(bldg_data['rooms_dict'].values())
            full_two_bed_count = 0
            partial_count = 0
            for rm in rooms_list:
                r_id = rm['room_id']
                avail_cnt = len(rm['beds'])
                room_existing = existing_by_room.get(r_id, [])
                default_total = 1 if rm['single_bed_only'] else 2
                total_cnt = max(total_beds_by_room.get(r_id, default_total), avail_cnt)
                occupied_cnt = max(len(room_existing), total_cnt - avail_cnt)
                is_partial = bool(avail_cnt > 0 and (occupied_cnt > 0 or (avail_cnt == 1 and not rm['single_bed_only'])))
                has_two_beds = bool(avail_cnt >= 2 and not is_partial)
                existing_genders = [er.gender for er in room_existing if er.gender]
                existing_gender = existing_genders[0] if existing_genders else None

                rm['available_beds_count'] = avail_cnt
                rm['total_beds_count'] = total_cnt
                rm['occupied_beds_count'] = occupied_cnt
                rm['existing_occupants_count'] = len(room_existing)
                rm['existing_gender'] = existing_gender
                rm['is_partially_occupied'] = is_partial
                rm['has_two_beds_available'] = has_two_beds
                rm['availability_status'] = 'partial' if is_partial else ('two_beds' if has_two_beds else 'single_bed')

                if is_partial:
                    partial_count += 1
                elif has_two_beds:
                    full_two_bed_count += 1

            buildings_list.append({
                'building_id': bldg_data['building_id'],
                'building_name': bldg_data['building_name'],
                'room_type': bldg_data['room_type'],
                'available_rooms_count': len(rooms_list),
                'full_two_bed_rooms_count': full_two_bed_count,
                'partial_rooms_count': partial_count,
                'rooms': rooms_list,
            })

        eff = get_effective_room_availability(
            check_in,
            check_out,
            room_type=room_type,
            building_id=building_id,
            exclude_to_assignment_id=exclude_to_id,
            exclude_reservation_id=exclude_rsv_id,
            exclude_booking_request_id=exclude_booking_id,
            capacity_mode=capacity_mode,
        )
        physical_available_rooms_count = eff['physical_available_rooms_count']
        available_rooms_count = eff['available_rooms_count']
        available_count = eff['available_beds_count']
        is_sufficient = (available_rooms_count > 0) and (available_rooms_count >= rooms_requested)

        recommended_periods = []
        any_type_exhausted = (
            (not room_type or str(room_type).strip() in ('', 'ALL', 'Semua Type'))
            and (eff['exec_available_rooms'] < rooms_requested or eff['std_available_rooms'] < rooms_requested)
        )
        if not is_sufficient or any_type_exhausted or request.query_params.get('include_recommendations') == '1':
            recommended_periods = _find_recommended_periods(
                check_in=check_in,
                check_out=check_out,
                room_type=room_type or 'Semua Type',
                rooms_requested=rooms_requested,
                capacity_mode=capacity_mode,
                limit=5,
            )

        resp = Response({
            'available_count': available_count,
            'available_rooms_count': available_rooms_count,
            'physical_available_rooms_count': physical_available_rooms_count,
            'pending_rooms_deducted': eff['pending_rooms_deducted'],
            'total_pending_rooms_deducted': eff['total_pending_rooms_deducted'],
            'exec_available_rooms': eff['exec_available_rooms'],
            'std_available_rooms': eff['std_available_rooms'],
            'exec_available_beds': eff['exec_available_beds'],
            'std_available_beds': eff['std_available_beds'],
            'pending_breakdown': eff['pending_breakdown'],
            'rooms_requested': rooms_requested,
            'is_sufficient': is_sufficient,
            'recommended_periods': recommended_periods,
            'beds': result,
            'buildings': buildings_list,
        })
        resp['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp


def _parse_date_flexible(val):
    if not val:
        return None
    val = str(val).strip()
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.strptime(val, fmt).date()
        except ValueError:
            pass
    return None


class PublicBookingAPIView(APIView):
    """
    Formulir pemesanan eksternal publik (F-PK-3).
    Status awal untuk tautan publik SELALU 'Menunggu' (menunggu konfirmasi Admin/Petugas).
    """
    authentication_classes = [CsrfExemptSessionAuthentication]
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

        check_in = _parse_date_flexible(check_in_str)
        check_out = _parse_date_flexible(check_out_str)
        if not check_in or not check_out:
            return Response({'error': 'Format tanggal tidak valid. Gunakan format YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)

        if check_in >= check_out:
            return Response({'error': 'Tanggal Check-Out harus setelah Check-In.'}, status=status.HTTP_400_BAD_REQUEST)

        eff = get_effective_room_availability(
            check_in,
            check_out,
            room_type=room_type,
        )
        avail_rooms_count = eff['available_rooms_count']
        if rooms_requested > avail_rooms_count:
            recommended = _find_recommended_periods(
                check_in=check_in,
                check_out=check_out,
                room_type=room_type,
                rooms_requested=rooms_requested,
                limit=5,
            )
            if avail_rooms_count <= 0:
                err_msg = (
                    f"Mohon maaf, kamar tipe '{room_type}' tidak tersedia pada periode "
                    f"{check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}."
                )
            else:
                err_msg = (
                    f"Jumlah kamar yang dipesan ({rooms_requested} kamar) melebihi sisa kamar yang tersedia "
                    f"({avail_rooms_count} kamar tersedia) untuk tipe '{room_type}' pada periode tersebut."
                )
            return Response(
                {
                    'error': err_msg,
                    'available_rooms_count': avail_rooms_count,
                    'recommended_periods': recommended,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = getattr(request, 'user', None)
        created_by_user = user if (user and getattr(user, 'is_authenticated', False)) else None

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
            source=source,
            created_by=created_by_user,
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
    authentication_classes = [CsrfExemptSessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        query = str(request.query_params.get('q', '') or request.query_params.get('code', '') or request.query_params.get('nik', '')).strip()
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
                # Bersihkan alokasi reservasi lama jika pemesanan ini sebelumnya sudah memiliki reservasi
                old_rsvs = list(booking.reservations.select_related('room', 'bed').all())
                for old_rsv in old_rsvs:
                    if old_rsv.bed and old_rsv.bed.current_occupant == old_rsv.guest_name:
                        old_rsv.bed.is_occupied = False
                        old_rsv.bed.current_occupant = ''
                        old_rsv.bed.save()
                        refresh_room_occupancy(old_rsv.room)
                    BedNight.objects.filter(reservation=old_rsv).delete()
                if old_rsvs:
                    booking.reservations.all().delete()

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
                    BedNight.objects.filter(reservation=rsv).delete()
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

            # Validasi bahwa tamu sudah memasuki periode check-in (tanggal & jam atau sudah terisi manual)
            now_dt = timezone.localtime()
            setting_chk = BookingSetting.get_settings()
            premature_rsvs = []
            for r in active_rsvs:
                is_act_now, _, reason = evaluate_reservation_schedule(r, setting=setting_chk, now=now_dt)
                is_manually_occupied = bool(r.bed and r.bed.is_occupied and r.bed.current_occupant == r.guest_name)
                if not is_act_now and reason in ('upcoming_date', 'before_checkin_time') and not is_manually_occupied:
                    premature_rsvs.append(r)
            if premature_rsvs:
                premature_names = ", ".join([f"{r.guest_name} ({r.code})" for r in premature_rsvs[:3]])
                return Response(
                    {'error': f"Reservasi {premature_names} belum memasuki periode check-in sehingga belum dapat di-checkout."},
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
            process_auto_checkin_checkout(force=True)
        except Exception:
            pass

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


class ReservationChangeRoomAPIView(APIView):
    """
    API bagi Admin / Petugas untuk melihat ketersediaan kamar/bed (GET)
    dan melakukan perubahan nomor kamar serta bed pada Reservasi Aktif (POST).
    """
    permission_classes = [IsAuthenticated]

    def _has_permission(self, user):
        return bool(
            user.is_superuser or
            str(getattr(user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or
            can_do(user, 'tbl_booking_list', 'edit')
        )

    def get(self, request, pk):
        if not self._has_permission(request.user):
            return Response(
                {'error': 'Akses ditolak. Hanya Admin atau Petugas yang dapat melihat dan mengubah kamar reservasi.'},
                status=status.HTTP_403_FORBIDDEN
            )

        rsv = get_object_or_404(
            Reservation.objects.select_related('room', 'bed', 'room__building', 'to_assignment'),
            pk=pk
        )

        avail_beds = list(get_available_beds(
            check_in=rsv.check_in,
            check_out=rsv.check_out,
            exclude_to_assignment_id=rsv.to_assignment_id,
            exclude_reservation_id=rsv.id
        ))

        buildings_map = {}
        total_available_beds = 0
        total_swappable_beds = 0

        def _ensure_room_entry(b_obj, r_obj):
            if b_obj.id not in buildings_map:
                buildings_map[b_obj.id] = {
                    'building_id': b_obj.id,
                    'building_name': b_obj.name,
                    'room_type': b_obj.room_type,
                    'rooms': {}
                }
            if r_obj.id not in buildings_map[b_obj.id]['rooms']:
                buildings_map[b_obj.id]['rooms'][r_obj.id] = {
                    'room_id': r_obj.id,
                    'room_number': r_obj.number,
                    'room_key': r_obj.key,
                    'single_bed_only': r_obj.single_bed_only,
                    'beds': []
                }
            return buildings_map[b_obj.id]['rooms'][r_obj.id]['beds']

        for b in avail_beds:
            bldg = b.room.building
            beds_list = _ensure_room_entry(bldg, b.room)
            is_cur = (b.id == rsv.bed_id)
            beds_list.append({
                'bed_id': b.id,
                'bed_code': b.code,
                'is_current': is_cur,
                'is_occupied_by_other': False,
                'occupant_name': '',
                'occupant_code': '',
                'occupant_rsv_id': None,
            })
            if not is_cur:
                total_available_beds += 1

        # Sertakan juga bed yang sedang ditempati reservasi aktif lain pada periode yang bersinggungan
        # agar Admin/Petugas dapat melakukan Tukar Kamar/Bed (Swap) antar tamu/peserta.
        overlapping_rsvs = (
            Reservation.objects.filter(
                status=BookingRequest.STATUS_KONFIRMASI,
                check_in__lt=rsv.check_out,
                check_out__gt=rsv.check_in,
                room__building__visible=True,
            )
            .exclude(pk=rsv.pk)
            .exclude(room__status__in=[Room.STATUS_RUSAK, Room.STATUS_HOLD])
            .select_related('bed', 'room', 'room__building')
        )
        for oth in overlapping_rsvs:
            if not oth.bed or not oth.room or not oth.room.building:
                continue
            if oth.room.single_bed_only and oth.bed.code.upper() == 'B':
                continue
            beds_list = _ensure_room_entry(oth.room.building, oth.room)
            if not any(x['bed_id'] == oth.bed_id for x in beds_list):
                beds_list.append({
                    'bed_id': oth.bed_id,
                    'bed_code': oth.bed.code,
                    'is_current': False,
                    'is_occupied_by_other': True,
                    'occupant_name': oth.guest_name,
                    'occupant_code': oth.code,
                    'occupant_rsv_id': oth.id,
                })
                total_swappable_beds += 1

        # Pastikan posisi kamar & bed saat ini selalu tercantum di data
        if rsv.room and rsv.room.building and rsv.bed:
            cur_beds = _ensure_room_entry(rsv.room.building, rsv.room)
            if not any(x['bed_id'] == rsv.bed.id for x in cur_beds):
                cur_beds.insert(0, {
                    'bed_id': rsv.bed.id,
                    'bed_code': rsv.bed.code,
                    'is_current': True,
                    'is_occupied_by_other': False,
                    'occupant_name': '',
                    'occupant_code': '',
                    'occupant_rsv_id': None,
                })

        buildings_list = []
        for b_data in buildings_map.values():
            rooms_list = list(b_data['rooms'].values())
            for rm in rooms_list:
                rm['beds'].sort(key=lambda bd: bd['bed_code'])
            rooms_list.sort(key=lambda r: (len(r['room_number']), r['room_number']))
            buildings_list.append({
                'building_id': b_data['building_id'],
                'building_name': b_data['building_name'],
                'room_type': b_data['room_type'],
                'rooms': rooms_list
            })

        return Response({
            'reservation_id': rsv.id,
            'code': rsv.code,
            'guest_name': rsv.guest_name,
            'guest_wa': rsv.guest_wa,
            'gender': rsv.gender,
            'check_in': rsv.check_in.strftime('%Y-%m-%d'),
            'check_out': rsv.check_out.strftime('%Y-%m-%d'),
            'check_in_formatted': rsv.check_in.strftime('%d/%m/%Y'),
            'check_out_formatted': rsv.check_out.strftime('%d/%m/%Y'),
            'current_room_id': rsv.room_id,
            'current_room_key': rsv.room.key if rsv.room else '',
            'current_room_number': rsv.room.number if rsv.room else '',
            'current_bed_id': rsv.bed_id,
            'current_bed_code': rsv.bed.code if rsv.bed else '',
            'current_building_id': rsv.room.building_id if rsv.room else None,
            'current_building_name': rsv.room.building.name if (rsv.room and rsv.room.building) else '',
            'current_room_type': rsv.room_type,
            'status': rsv.status,
            'total_available_beds': total_available_beds,
            'total_swappable_beds': total_swappable_beds,
            'buildings': buildings_list,
        })

    def post(self, request, pk):
        if not self._has_permission(request.user):
            return Response(
                {'error': 'Akses ditolak. Hanya Admin atau Petugas yang dapat mengubah kamar reservasi.'},
                status=status.HTTP_403_FORBIDDEN
            )

        target_bed_id = request.data.get('target_bed_id')
        allow_swap = bool(request.data.get('allow_swap', False))
        notify_wa = bool(request.data.get('notify_wa', False))
        note = str(request.data.get('note', '')).strip()

        if not target_bed_id:
            return Response({'error': 'Pilih nomor kamar dan bed tujuan terlebih dahulu.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            target_bed_id = int(target_bed_id)
        except (ValueError, TypeError):
            return Response({'error': 'ID bed tujuan tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)

        def _build_nights(c_in, c_out):
            d = c_in
            res = []
            while d < c_out:
                res.append(d)
                d += timedelta(days=1)
            return res

        def _is_rsv_active_now(r_obj, setting_obj, today_dt, cur_time):
            now_dt = timezone.localtime()
            is_act, _, _ = evaluate_reservation_schedule(r_obj, setting=setting_obj, now=now_dt)
            return bool(is_act and setting_obj.auto_checkin_enabled)

        with transaction.atomic():
            rsv = get_object_or_404(
                Reservation.objects.select_for_update().select_related('room', 'bed', 'room__building', 'to_assignment'),
                pk=pk
            )

            if rsv.status in ['Selesai', 'Batal', 'Check Out Dipercepat']:
                return Response(
                    {'error': f"Tidak dapat mengubah kamar karena reservasi sudah berstatus '{rsv.status}'."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            old_bed = Bed.objects.select_for_update().select_related('room', 'room__building').get(pk=rsv.bed_id)
            old_room = old_bed.room

            target_bed = get_object_or_404(
                Bed.objects.select_for_update().select_related('room', 'room__building'),
                pk=target_bed_id
            )
            target_room = target_bed.room

            # Jika memilih bed yang sama persis
            if old_bed.id == target_bed.id:
                return Response({
                    'status': 'success',
                    'message': f"Posisi kamar {rsv.guest_name} tidak berubah (tetap di {old_room.key} Bed {old_bed.code}).",
                    'room_key': old_room.key,
                    'bed_code': old_bed.code,
                })

            # Validasi aturan Single Bed Only (B2)
            if target_room.single_bed_only and target_bed.code.upper() == 'B':
                return Response(
                    {'error': f"Kamar {target_room.key} hanya mendukung Single Bed (Bed A). Bed B tidak diizinkan."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Validasi status kamar target
            if target_room.status in [Room.STATUS_RUSAK, Room.STATUS_HOLD]:
                return Response(
                    {'error': f"Kamar tujuan ({target_room.key}) sedang berstatus {target_room.get_status_display()} dan tidak dapat dipilih."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            nights = _build_nights(rsv.check_in, rsv.check_out)

            # Cek apakah bed tujuan memiliki konflik jadwal BedNight
            conflicting_bns = list(
                BedNight.objects.filter(
                    bed=target_bed,
                    date__in=nights
                ).exclude(
                    reservation=rsv
                ).exclude(
                    reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
                ).select_related('reservation')
            )

            target_rsv = None
            if conflicting_bns:
                conflicting_rsv_ids = list({bn.reservation_id for bn in conflicting_bns if bn.reservation_id})
                if not allow_swap or len(conflicting_rsv_ids) != 1:
                    return Response(
                        {'error': f"Bed tujuan ({target_room.key} Bed {target_bed.code}) sudah dipesan pada rentang tanggal tersebut (Konflik Jadwal)."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                target_rsv = Reservation.objects.select_for_update().select_related(
                    'room', 'bed', 'room__building', 'to_assignment'
                ).filter(pk=conflicting_rsv_ids[0]).first()
                if not target_rsv:
                    return Response(
                        {'error': f"Bed tujuan ({target_room.key} Bed {target_bed.code}) sudah dipesan pada rentang tanggal tersebut (Konflik Jadwal)."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            elif allow_swap:
                # Cek jika ada reservasi aktif di target_bed pada periode yang bersinggungan walaupun belum ada BedNight
                target_rsv = (
                    Reservation.objects.select_for_update()
                    .select_related('room', 'bed', 'room__building', 'to_assignment')
                    .filter(
                        bed=target_bed,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lt=rsv.check_out,
                        check_out__gt=rsv.check_in,
                    )
                    .exclude(pk=rsv.pk)
                    .first()
                )

            setting = BookingSetting.get_settings()
            now = timezone.localtime()
            today = now.date()
            current_time = now.time()
            is_active_now = _is_rsv_active_now(rsv, setting, today, current_time)
            actor_name = request.user.get_full_name() or request.user.username
            note_suffix = f" (Alasan: {note})" if note else ""

            if target_rsv is not None:
                # =============================================================
                # MODE TUKAR KAMAR & BED (SWAP) ANTARA rsv DAN target_rsv
                # =============================================================
                if old_room.single_bed_only and old_bed.code.upper() == 'B':
                    return Response(
                        {'error': f"Kamar {old_room.key} hanya mendukung Single Bed (Bed A)."},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                nights_2 = _build_nights(target_rsv.check_in, target_rsv.check_out)
                # Pastikan old_bed tidak bentrok dengan reservasi ketiga saat ditempati target_rsv
                other_old_conflicts = BedNight.objects.filter(
                    bed=old_bed,
                    date__in=nights_2
                ).exclude(
                    reservation__in=[rsv, target_rsv]
                ).exclude(
                    reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
                ).exists()
                if other_old_conflicts:
                    return Response(
                        {'error': f"Tidak dapat menukar kamar karena {old_room.key} (Bed {old_bed.code}) memiliki jadwal bentrok lain pada periode tamu {target_rsv.guest_name}."},
                        status=status.HTTP_400_BAD_REQUEST
                    )

                # Validasi Sesama Jenis jika bagian dari TOAssignment
                if rsv.to_assignment and rsv.to_assignment.gender_split == 'Sesama Jenis' and old_room.id != target_room.id:
                    rem_target = Reservation.objects.filter(
                        room=target_room,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lt=rsv.check_out,
                        check_out__gt=rsv.check_in,
                    ).exclude(pk__in=[rsv.pk, target_rsv.pk])
                    for oth in rem_target:
                        if oth.gender and rsv.gender and oth.gender != rsv.gender:
                            return Response(
                                {'error': f"Tidak dapat menukar kamar karena kamar {target_room.key} memiliki penghuni {oth.gender} (ketentuan Sesama Jenis)."},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                if target_rsv.to_assignment and target_rsv.to_assignment.gender_split == 'Sesama Jenis' and old_room.id != target_room.id:
                    rem_old = Reservation.objects.filter(
                        room=old_room,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lt=target_rsv.check_out,
                        check_out__gt=target_rsv.check_in,
                    ).exclude(pk__in=[rsv.pk, target_rsv.pk])
                    for oth in rem_old:
                        if oth.gender and target_rsv.gender and oth.gender != target_rsv.gender:
                            return Response(
                                {'error': f"Tidak dapat menukar kamar karena kamar {old_room.key} memiliki penghuni {oth.gender} (ketentuan Sesama Jenis)."},
                                status=status.HTTP_400_BAD_REQUEST
                            )

                if rsv.to_assignment and not rsv.to_assignment.rooms.filter(id=target_room.id).exists():
                    rsv.to_assignment.rooms.add(target_room)
                if target_rsv.to_assignment and not target_rsv.to_assignment.rooms.filter(id=old_room.id).exists():
                    target_rsv.to_assignment.rooms.add(old_room)

                # Hapus BedNight keduanya terlebih dahulu agar tidak melanggar unique_together (bed, date)
                BedNight.objects.filter(reservation__in=[rsv, target_rsv]).delete()
                BedNight.objects.filter(
                    bed__in=[old_bed, target_bed],
                    date__in=list(set(nights + nights_2)),
                    reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
                ).delete()

                BedNight.objects.bulk_create([
                    BedNight(bed=target_bed, date=dt, reservation=rsv)
                    for dt in nights
                ] + [
                    BedNight(bed=old_bed, date=dt, reservation=target_rsv)
                    for dt in nights_2
                ])

                is_target_active_now = _is_rsv_active_now(target_rsv, setting, today, current_time)
                if is_target_active_now:
                    old_bed.current_occupant = target_rsv.guest_name
                    old_bed.is_occupied = True
                elif old_bed.current_occupant == rsv.guest_name:
                    old_bed.current_occupant = ''
                    old_bed.is_occupied = False
                old_bed.save()

                if is_active_now:
                    target_bed.current_occupant = rsv.guest_name
                    target_bed.is_occupied = True
                elif target_bed.current_occupant == target_rsv.guest_name:
                    target_bed.current_occupant = ''
                    target_bed.is_occupied = False
                target_bed.save()

                rsv.bed = target_bed
                rsv.room = target_room
                rsv.room_type = target_room.building.room_type
                rsv.save()

                target_rsv.bed = old_bed
                target_rsv.room = old_room
                target_rsv.room_type = old_room.building.room_type
                target_rsv.save()

                InternalOrder.objects.filter(reservation=rsv).update(bed=target_bed, room=target_room)
                InternalOrder.objects.filter(reservation=target_rsv).update(bed=old_bed, room=old_room)

                tariff = _get_or_create_active_tariff()
                for cur_r, cur_rm in [(rsv, target_room), (target_rsv, old_room)]:
                    inv = InvoiceMeta.objects.filter(reservation=cur_r).first()
                    if inv:
                        inv.room_rate = tariff.executive if cur_rm.building.room_type == 'Executive' else tariff.standard
                        inv.save()

                refresh_room_occupancy(old_room)
                if old_room.id != target_room.id:
                    refresh_room_occupancy(target_room)

                RoomHistory.objects.create(
                    room=target_room,
                    bed=target_bed,
                    occupant_name=rsv.guest_name,
                    action=(f"Tukar Kamar: {rsv.guest_name} ({old_room.key} Bed {old_bed.code}) <-> {target_rsv.guest_name} ({target_room.key} Bed {target_bed.code}) oleh {actor_name}{note_suffix}")[:100],
                    by_user=request.user,
                )
                RoomHistory.objects.create(
                    room=old_room,
                    bed=old_bed,
                    occupant_name=target_rsv.guest_name,
                    action=(f"Tukar Kamar: {target_rsv.guest_name} ({target_room.key} Bed {target_bed.code}) <-> {rsv.guest_name} ({old_room.key} Bed {old_bed.code}) oleh {actor_name}{note_suffix}")[:100],
                    by_user=request.user,
                )

                ChangeStamp.bump('sync')
                ChangeStamp.bump('analytics')

                if notify_wa and rsv.guest_wa:
                    msg = (
                        f"Halo {rsv.guest_name}, terdapat perubahan penempatan kamar/bed reservasi Anda di Asrama BP3 Curug.\n"
                        f"Kode Reservasi: {rsv.code}\n"
                        f"Kamar Baru: {target_room.key} (Bed {target_bed.code})\n"
                        f"Gedung: {target_room.building.name} ({target_room.building.room_type})\n"
                        f"Periode: {rsv.check_in.strftime('%d/%m/%Y')} s.d {rsv.check_out.strftime('%d/%m/%Y')}.\n"
                        f"{RESIDENT_PORTAL_WA_FOOTER}"
                    )
                    try:
                        send_whatsapp_notification(rsv.guest_wa, msg, booking_code=rsv.code)
                    except Exception:
                        pass

                return Response({
                    'status': 'success',
                    'is_swap': True,
                    'message': (
                        f"Berhasil menukar kamar & bed: {rsv.guest_name} kini di {target_room.key} (Bed {target_bed.code}) "
                        f"dan {target_rsv.guest_name} kini di {old_room.key} (Bed {old_bed.code})."
                    ),
                    'reservation_id': rsv.id,
                    'room_key': target_room.key,
                    'bed_code': target_bed.code,
                    'building_name': target_room.building.name,
                    'room_type': target_room.building.room_type,
                })

            # =================================================================
            # MODE PINDAH KE KAMAR & BED KOSONG (MOVE)
            # =================================================================
            # Validasi kamar dialokasikan untuk Diklat lain yang bersinggungan
            conflicting_to = TOAssignment.objects.filter(
                status=TOAssignment.STATUS_KONFIRMASI,
                check_in__lt=rsv.check_out,
                check_out__gt=rsv.check_in,
                rooms=target_room
            )
            if rsv.to_assignment_id:
                conflicting_to = conflicting_to.exclude(id=rsv.to_assignment_id)
            if conflicting_to.exists():
                to_title = conflicting_to.first().training_name
                return Response(
                    {'error': f"Kamar {target_room.key} telah dialokasikan khusus untuk kegiatan Diklat '{to_title}'."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Validasi aturan Sesama Jenis jika bagian dari TOAssignment
            if rsv.to_assignment:
                to_req = rsv.to_assignment
                if to_req.gender_split == 'Sesama Jenis':
                    other_target_rsvs = Reservation.objects.filter(
                        room=target_room,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lt=rsv.check_out,
                        check_out__gt=rsv.check_in,
                    ).exclude(pk=rsv.pk)
                    for oth in other_target_rsvs:
                        if oth.gender and rsv.gender and oth.gender != rsv.gender:
                            return Response(
                                {'error': f"Kamar tujuan {target_room.key} dihuni peserta {oth.gender}. Tidak dapat menempatkan peserta {rsv.gender} karena ketentuan Sesama Jenis."},
                                status=status.HTTP_400_BAD_REQUEST
                            )
                if not to_req.rooms.filter(id=target_room.id).exists():
                    to_req.rooms.add(target_room)

            # Jika saat ini aktif, pastikan target_bed tidak ditempati orang lain
            if is_active_now and target_bed.is_occupied and target_bed.current_occupant and target_bed.current_occupant != rsv.guest_name:
                return Response(
                    {'error': f"Bed tujuan ({target_room.key} Bed {target_bed.code}) saat ini sedang terisi oleh penghuni '{target_bed.current_occupant}'."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            # Update BedNight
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

            # Kosongkan bed lama jika ditempati oleh tamu ini
            if old_bed.current_occupant == rsv.guest_name:
                old_bed.current_occupant = ''
                old_bed.is_occupied = False
                old_bed.save()

            # Isi bed target jika saat ini sedang aktif
            if is_active_now:
                target_bed.current_occupant = rsv.guest_name
                target_bed.is_occupied = True
                target_bed.save()

            # Update data Reservation
            rsv.bed = target_bed
            rsv.room = target_room
            rsv.room_type = target_room.building.room_type
            rsv.save()

            # Update InternalOrder jika ada
            InternalOrder.objects.filter(bed=old_bed, reservation=rsv).update(
                bed=target_bed, room=target_room
            )

            # Update InvoiceMeta jika jenis kamar / tarif berubah
            inv = InvoiceMeta.objects.filter(reservation=rsv).first()
            if inv:
                tariff = _get_or_create_active_tariff()
                new_rate = tariff.executive if target_room.building.room_type == 'Executive' else tariff.standard
                inv.room_rate = new_rate
                inv.save()

            # Refresh okupansi kedua kamar
            refresh_room_occupancy(old_room)
            if old_room.id != target_room.id:
                refresh_room_occupancy(target_room)

            # Catat RoomHistory pada kedua kamar
            RoomHistory.objects.create(
                room=old_room,
                bed=old_bed,
                occupant_name=rsv.guest_name,
                action=(f"Pindah Kamar: Dipindahkan ke {target_room.key} (Bed {target_bed.code}) oleh {actor_name}{note_suffix}")[:100],
                by_user=request.user,
            )
            RoomHistory.objects.create(
                room=target_room,
                bed=target_bed,
                occupant_name=rsv.guest_name,
                action=(f"Pindah Kamar: Dipindahkan dari {old_room.key} (Bed {old_bed.code}) oleh {actor_name}{note_suffix}")[:100],
                by_user=request.user,
            )

            # Bump display / sync stamp
            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            # Kirim notifikasi WhatsApp jika diminta dan ada nomor WA
            if notify_wa and rsv.guest_wa:
                msg = (
                    f"Halo {rsv.guest_name}, terdapat perubahan penempatan kamar/bed reservasi Anda di Asrama BP3 Curug.\n"
                    f"Kode Reservasi: {rsv.code}\n"
                    f"Kamar Baru: {target_room.key} (Bed {target_bed.code})\n"
                    f"Gedung: {target_room.building.name} ({target_room.building.room_type})\n"
                    f"Periode: {rsv.check_in.strftime('%d/%m/%Y')} s.d {rsv.check_out.strftime('%d/%m/%Y')}.\n"
                    f"{RESIDENT_PORTAL_WA_FOOTER}"
                )
                try:
                    send_whatsapp_notification(rsv.guest_wa, msg, booking_code=rsv.code)
                except Exception:
                    pass

            return Response({
                'status': 'success',
                'is_swap': False,
                'message': f"Kamar & bed untuk tamu {rsv.guest_name} ({rsv.code}) berhasil diubah ke {target_room.key} (Bed {target_bed.code}).",
                'reservation_id': rsv.id,
                'room_key': target_room.key,
                'bed_code': target_bed.code,
                'building_name': target_room.building.name,
                'room_type': target_room.building.room_type,
            })


class ReservationChangeDatesAPIView(APIView):
    """
    API bagi Admin / Petugas untuk melihat informasi durasi & pemesanan (GET)
    dan melakukan perubahan tanggal check-in, check-out, serta perpanjangan sewa (Extend)
    pada Reservasi Kamar Aktif (POST).
    """
    authentication_classes = [CsrfExemptSessionAuthentication]
    permission_classes = [IsAuthenticated]

    def _has_permission(self, user):
        return bool(
            user.is_superuser or
            str(getattr(user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or
            can_do(user, 'tbl_booking_list', 'edit')
        )

    def get(self, request, pk):
        if not self._has_permission(request.user):
            return Response(
                {'error': 'Akses ditolak. Hanya Admin atau Petugas yang dapat melihat dan mengubah tanggal reservasi.'},
                status=status.HTTP_403_FORBIDDEN
            )

        rsv = get_object_or_404(
            Reservation.objects.select_related('room', 'bed', 'room__building', 'to_assignment'),
            pk=pk
        )

        # Cek apakah setelah tanggal check_out saat ini ada reservasi lain pada bed yang sama
        next_booking = (
            BedNight.objects.filter(bed=rsv.bed, date__gte=rsv.check_out)
            .exclude(reservation=rsv)
            .exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
            .select_related('reservation')
            .order_by('date')
            .first()
        )

        next_booking_info = None
        max_extend_until = None
        if next_booking:
            next_booking_info = {
                'date': next_booking.date.strftime('%d/%m/%Y'),
                'date_iso': next_booking.date.strftime('%Y-%m-%d'),
                'guest_name': next_booking.reservation.guest_name,
                'code': next_booking.reservation.code,
            }
            max_extend_until = next_booking.date.strftime('%Y-%m-%d')

        return Response({
            'reservation_id': rsv.id,
            'code': rsv.code,
            'guest_name': rsv.guest_name,
            'guest_wa': rsv.guest_wa,
            'room_key': rsv.room.key if rsv.room else '',
            'bed_code': rsv.bed.code if rsv.bed else '',
            'building_name': rsv.room.building.name if (rsv.room and rsv.room.building) else '',
            'room_type': rsv.room_type,
            'check_in': rsv.check_in.strftime('%Y-%m-%d'),
            'check_out': rsv.check_out.strftime('%Y-%m-%d'),
            'check_in_formatted': rsv.check_in.strftime('%d/%m/%Y'),
            'check_out_formatted': rsv.check_out.strftime('%d/%m/%Y'),
            'duration_nights': (rsv.check_out - rsv.check_in).days,
            'status': rsv.status,
            'next_booking': next_booking_info,
            'max_extend_until': max_extend_until,
        })

    def post(self, request, pk):
        if not self._has_permission(request.user):
            return Response(
                {'error': 'Akses ditolak. Hanya Admin atau Petugas yang dapat mengubah tanggal reservasi.'},
                status=status.HTTP_403_FORBIDDEN
            )

        check_in_str = str(request.data.get('check_in', '')).strip()
        check_out_str = str(request.data.get('check_out', '')).strip()
        note = str(request.data.get('note', '')).strip()
        notify_wa = bool(request.data.get('notify_wa', False))

        if not check_in_str or not check_out_str:
            return Response({'error': 'Tanggal Check-In dan Tanggal Check-Out wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            new_check_in = datetime.strptime(check_in_str, '%Y-%m-%d').date()
            new_check_out = datetime.strptime(check_out_str, '%Y-%m-%d').date()
        except ValueError:
            return Response({'error': 'Format tanggal tidak valid. Gunakan format YYYY-MM-DD.'}, status=status.HTTP_400_BAD_REQUEST)

        if new_check_in >= new_check_out:
            return Response({'error': 'Tanggal Check-Out harus lebih besar dari Tanggal Check-In (minimal 1 malam menginap).'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            rsv = get_object_or_404(
                Reservation.objects.select_for_update().select_related('room', 'bed', 'room__building', 'to_assignment', 'booking_request'),
                pk=pk
            )

            if rsv.status in ['Selesai', 'Batal', 'Check Out Dipercepat']:
                return Response(
                    {'error': f"Tidak dapat mengubah tanggal karena reservasi sudah berstatus '{rsv.status}'."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            old_check_in = rsv.check_in
            old_check_out = rsv.check_out

            if old_check_in == new_check_in and old_check_out == new_check_out:
                return Response({'error': 'Tanggal Check-In dan Check-Out baru sama persis dengan tanggal saat ini.'}, status=status.HTTP_400_BAD_REQUEST)

            # Hitung daftar tanggal malam
            def _get_nights(c_in, c_out):
                d = c_in
                nights = []
                while d < c_out:
                    nights.append(d)
                    d += timedelta(days=1)
                return nights

            old_nights = _get_nights(old_check_in, old_check_out)
            new_nights = _get_nights(new_check_in, new_check_out)

            added_nights = set(new_nights) - set(old_nights)
            removed_nights = set(old_nights) - set(new_nights)

            # Validasi bentrok pada bed yang sama untuk malam yang baru ditambahkan
            if added_nights:
                conflicts = (
                    BedNight.objects.filter(bed=rsv.bed, date__in=added_nights)
                    .exclude(reservation=rsv)
                    .exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
                    .select_related('reservation')
                    .order_by('date')
                )
                if conflicts.exists():
                    c = conflicts.first()
                    return Response({
                        'error': (
                            f"Gagal memperpanjang/mengubah tanggal: Bed {rsv.room.key} (Bed {rsv.bed.code}) "
                            f"sudah dipesan pada tanggal {c.date.strftime('%d/%m/%Y')} oleh {c.reservation.guest_name} "
                            f"(ID: {c.reservation.code}). Silakan pilih tanggal lain atau gunakan fitur 'Ubah Kamar/Bed' "
                            f"terlebih dahulu untuk memindahkan tamu."
                        )
                    }, status=status.HTTP_400_BAD_REQUEST)

                # Validasi jika kamar dialokasikan untuk TOAssignment lain
                to_conflicts = TOAssignment.objects.filter(
                    status=TOAssignment.STATUS_KONFIRMASI,
                    rooms=rsv.room,
                    check_in__lt=new_check_out,
                    check_out__gt=new_check_in
                ).exclude(id=rsv.to_assignment_id)
                if to_conflicts.exists():
                    tc = to_conflicts.first()
                    return Response({
                        'error': f"Kamar {rsv.room.key} telah dialokasikan untuk kegiatan Diklat/TO '{tc.training_name}' pada periode tersebut."
                    }, status=status.HTTP_400_BAD_REQUEST)

            # Kunci objek Bed
            locked_bed = Bed.objects.select_for_update().select_related('room', 'room__building').get(pk=rsv.bed_id)

            # Hapus BedNight lama yang keluar dari rentang tanggal baru
            if removed_nights:
                BedNight.objects.filter(reservation=rsv, date__in=removed_nights).delete()

            # Bersihkan BedNight berstatus batal/selesai pada tanggal baru agar tidak collision
            if added_nights:
                BedNight.objects.filter(
                    bed=locked_bed,
                    date__in=added_nights,
                    reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat']
                ).delete()
                new_bns = [
                    BedNight(bed=locked_bed, date=d, reservation=rsv)
                    for d in sorted(added_nights)
                ]
                BedNight.objects.bulk_create(new_bns)

            # Simpan perubahan tanggal pada Reservasi
            rsv.check_in = new_check_in
            rsv.check_out = new_check_out
            rsv.save(update_fields=['check_in', 'check_out', 'updated_at'])

            # Sinkronisasi ke BookingRequest jika berelasi 1-to-1
            if rsv.booking_request:
                br = rsv.booking_request
                if br.reservations.count() <= 1:
                    br.check_in = new_check_in
                    br.check_out = new_check_out
                    br.save(update_fields=['check_in', 'check_out', 'updated_at'])

            # Evaluasi Keterisian Kamar / Bed (Mapping Room)
            now_dt = timezone.localtime()
            today = now_dt.date()
            setting = BookingSetting.get_settings()

            is_active_today, _, _ = evaluate_reservation_schedule(rsv, setting=setting, now=now_dt)
            is_active_today = bool(is_active_today and setting.auto_checkin_enabled)

            if is_active_today:
                if not locked_bed.is_occupied:
                    locked_bed.is_occupied = True
                    locked_bed.current_occupant = rsv.guest_name
                    locked_bed.save(update_fields=['is_occupied', 'current_occupant'])
            else:
                other_active = any(
                    evaluate_reservation_schedule(oth, setting=setting, now=now_dt)[0]
                    for oth in Reservation.objects.filter(
                        bed=locked_bed,
                        status=BookingRequest.STATUS_KONFIRMASI,
                        check_in__lte=today,
                        check_out__gte=today,
                    ).exclude(pk=rsv.pk)
                )
                if not other_active and locked_bed.current_occupant == rsv.guest_name:
                    locked_bed.is_occupied = False
                    locked_bed.current_occupant = ''
                    locked_bed.save(update_fields=['is_occupied', 'current_occupant'])

            refresh_room_occupancy(locked_bed.room)

            # Hitung selisih durasi
            old_dur = len(old_nights)
            new_dur = len(new_nights)
            dur_diff = new_dur - old_dur
            if dur_diff > 0:
                diff_label = f"+{dur_diff} Malam (Extend)"
            elif dur_diff < 0:
                diff_label = f"{dur_diff} Malam (Dipersingkat)"
            else:
                diff_label = "Pergeseran Tanggal (Durasi Tetap)"

            action_desc = (
                f"Ubah/Extend ({rsv.code}): {new_check_in.strftime('%d/%m/%y')}-{new_check_out.strftime('%d/%m/%y')} [{diff_label}]"
            )[:100]

            RoomHistory.objects.create(
                room=locked_bed.room,
                bed=locked_bed,
                occupant_name=rsv.guest_name,
                action=action_desc,
                by_user=request.user
            )

            # Audit Log
            try:
                from audit.models import AuditLog
                AuditLog.objects.create(
                    user=request.user,
                    action="Ubah Tanggal / Extend Reservasi",
                    target_model="Reservation",
                    target_id=str(rsv.id),
                    details={
                        "code": rsv.code,
                        "guest_name": rsv.guest_name,
                        "room": locked_bed.room.key,
                        "bed": locked_bed.code,
                        "old_check_in": str(old_check_in),
                        "old_check_out": str(old_check_out),
                        "new_check_in": str(new_check_in),
                        "new_check_out": str(new_check_out),
                        "duration_change": dur_diff,
                        "note": note,
                    },
                    ip_address=request.META.get('REMOTE_ADDR')
                )
            except Exception:
                pass

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            # Notifikasi WhatsApp Tamu jika dicentang
            if notify_wa and rsv.guest_wa:
                wa_msg = (
                    f"Halo {rsv.guest_name}, jadwal sewa kamar Anda di Asrama BP3 Curug telah berhasil diperbarui.\n\n"
                    f"• ID Reservasi: *{rsv.code}*\n"
                    f"• Kamar: *{locked_bed.room.key} (Bed {locked_bed.code})*\n"
                    f"• Periode Baru: *{new_check_in.strftime('%d/%m/%Y')} s.d {new_check_out.strftime('%d/%m/%Y')}* ({new_dur} Malam)\n"
                )
                if note:
                    wa_msg += f"• Catatan: {note}\n"
                wa_msg += f"\nTerima kasih atas kunjungan Anda.\n{RESIDENT_PORTAL_WA_FOOTER}"
                send_whatsapp_notification(rsv.guest_wa, wa_msg, booking_code=rsv.code)

            return Response({
                'status': 'success',
                'message': f"Periode reservasi {rsv.code} ({rsv.guest_name}) berhasil diperbarui menjadi {new_check_in.strftime('%d/%m/%Y')} s.d {new_check_out.strftime('%d/%m/%Y')} ({diff_label}).",
                'check_in': new_check_in.strftime('%Y-%m-%d'),
                'check_out': new_check_out.strftime('%Y-%m-%d'),
                'check_in_formatted': new_check_in.strftime('%d/%m/%Y'),
                'check_out_formatted': new_check_out.strftime('%d/%m/%Y'),
                'duration_nights': new_dur,
                'diff_nights': dur_diff,
            })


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
            process_auto_checkin_checkout(force=True)
        except Exception:
            pass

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


def _serialize_showcase_photo(item):
    photo_url = ''
    try:
        if item.photo and hasattr(item.photo, 'url'):
            photo_url = item.photo.url
    except Exception:
        photo_url = ''
    return {
        'id': item.id,
        'title': item.title,
        'description': item.description or '',
        'link_url': getattr(item, 'link_url', '') or '',
        'photo_url': photo_url,
        'position': item.position,
        'position_label': 'Sisi Kiri' if item.position == BookingFormPhoto.POSITION_LEFT else 'Sisi Kanan',
        'badge_text': item.badge_text or '',
        'order': item.order,
        'is_active': bool(item.is_active),
        'updated_at': timezone.localtime(item.updated_at).strftime('%d/%m/%Y %H:%M') if item.updated_at else '-',
    }


def _can_manage_showcase_photos(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return bool(
        user.is_superuser
        or str(getattr(user, 'role', '')).lower() == 'admin'
        or getattr(user, 'is_admin', False)
    )


def _ensure_default_showcase_photos():
    """
    Menyiapkan foto awal di samping Kiri & Kanan Form Pemesanan Kamar Asrama
    apabila tabel BookingFormPhoto masih kosong dan file media tersedia,
    sehingga Admin dapat langsung mengganti foto, mengubah judul/keterangan, atau menambah foto baru.
    """
    if BookingFormPhoto.objects.exists():
        return
    import os
    from django.conf import settings

    defaults = [
        {
            'position': BookingFormPhoto.POSITION_LEFT,
            'order': 1,
            'badge_text': 'Executive Room',
            'title': 'Kamar Executive Asrama',
            'description': 'Kamar tipe Executive yang nyaman dilengkapi AC, Smart TV, kamar mandi dalam dengan water heater, dan tempat tidur berkualitas.',
            'candidates': [
                'facilities/Asrama_Dalem_2_bed.jpg',
                'documentation/EXECUTIVE.webp',
                'facilities/Asrama-Dalem-2-bed-2-1620x1080.jpg',
                'facilities/Asrama_Dalem_2_bed_Raykrqx.jpg',
            ],
        },
        {
            'position': BookingFormPhoto.POSITION_LEFT,
            'order': 2,
            'badge_text': 'Fasilitas Kamar',
            'title': 'Interior Kamar Twin Bed Nyaman',
            'description': 'Tata ruang kamar asrama yang bersih, terang, dan dilengkapi tempat tidur berkualitas beserta meja kerja.',
            'candidates': [
                'facilities/DSC03396.jpg',
                'facilities/DSC08276.jpg',
                'facilities/Asrama-Dalem-2-bed-2-1620x1080.jpg',
            ],
        },
        {
            'position': BookingFormPhoto.POSITION_RIGHT,
            'order': 1,
            'badge_text': 'Kantin & Makan',
            'title': 'Ruang Makan & Kantin Asrama',
            'description': 'Fasilitas kantin dan ruang makan asrama yang bersih dan nyaman bagi para penghuni dan peserta diklat.',
            'candidates': [
                'facilities/kantin_baru.jpg',
                'facilities/SADEWA_FASILITAS_Ruang_Makan_Asrama_20261005_234737.jpg',
                'facilities/kantin_baru_TqYedy4.jpg',
            ],
        },
        {
            'position': BookingFormPhoto.POSITION_RIGHT,
            'order': 2,
            'badge_text': 'Fasilitas Olahraga',
            'title': 'Area Olahraga & Lingkungan Asrama',
            'description': 'Fasilitas olahraga dan suasana lingkungan asrama yang asri, aman, dan strategis di kawasan kampus BP3 Curug.',
            'candidates': [
                'facilities/lapangan_tenis.jpg',
                'facilities/lapangan_tenis_ti10ENr.jpg',
                'documentation/diklat_batch1.jpg',
                'documentation/gedung-kanan-2-1536x864.jpg',
            ],
        },
    ]

    for item in defaults:
        chosen_rel = None
        for cand in item.get('candidates', []):
            full_path = os.path.join(settings.MEDIA_ROOT, cand.replace('/', os.sep))
            if os.path.exists(full_path):
                chosen_rel = cand
                break
        if chosen_rel:
            obj = BookingFormPhoto(
                title=item['title'],
                description=item['description'],
                position=item['position'],
                badge_text=item['badge_text'],
                order=item['order'],
                is_active=True,
            )
            obj.photo.name = chosen_rel
            obj.save()


# Web Views
def public_booking_page(request):
    """
    Halaman publik untuk pemesanan sewa asrama BP3 Curug (F-PK-3),
    dilengkapi galeri showcase foto di samping kiri dan kanan form pemesanan.
    """
    _ensure_default_showcase_photos()
    user = getattr(request, 'user', None)
    is_admin = _can_manage_showcase_photos(user)
    is_admin_or_petugas = is_admin
    active_qs = BookingFormPhoto.objects.filter(is_active=True).order_by('order', 'id')
    left_photos = [p for p in active_qs if p.position == BookingFormPhoto.POSITION_LEFT]
    right_photos = [p for p in active_qs if p.position == BookingFormPhoto.POSITION_RIGHT]

    all_photos_qs = BookingFormPhoto.objects.all().order_by('position', 'order', 'id')
    all_serialized = [_serialize_showcase_photo(p) for p in all_photos_qs]
    active_serialized = [p for p in all_serialized if p['is_active']]

    return render(request, 'bookings/public_form.html', {
        'left_photos': left_photos,
        'right_photos': right_photos,
        'all_showcase_photos': list(all_photos_qs),
        'showcase_photos_json': json.dumps(all_serialized if is_admin else active_serialized),
        'active_photos_json': json.dumps(active_serialized),
        'is_admin': is_admin,
        'is_admin_or_petugas': is_admin_or_petugas,
    })


def public_booking_invoice_view(request, code):
    """
    Halaman cetak / unduh Invoice untuk calon penghuni dari tautan publik
    berdasarkan Kode Pemesanan (BK-...), Kode Reservasi (RSV-...), atau NIK 16 digit.
    Jika pemesanan masih berstatus Menunggu, menampilkan halaman informasi status pending yang ramah pengguna
    tanpa memicu galat 404.
    """
    code_clean = str(code).strip()
    clean_nik = re.sub(r'\D', '', code_clean)

    # 1. Cari berdasarkan kode BookingRequest (BK-...)
    booking = BookingRequest.objects.filter(code__iexact=code_clean).first()

    # 2. Jika tidak ditemukan dan input berupa 16 digit angka, cari berdasarkan NIK
    if not booking and len(clean_nik) == 16:
        booking = BookingRequest.objects.filter(requester_nik=clean_nik).order_by('-id').first()

    if booking:
        # Jika belum dikonfirmasi (mis. status 'Menunggu' atau lainnya)
        if booking.status != BookingRequest.STATUS_KONFIRMASI:
            return render(request, 'bookings/public_invoice_pending.html', {
                'booking': booking,
                'night_count': max(1, (booking.check_out - booking.check_in).days),
            })

        data = _serialize_booking_status(booking)
        if not data.get('allocated_rooms'):
            # Terkonfirmasi tapi belum ada alokasi kamar
            return render(request, 'bookings/public_invoice_pending.html', {
                'booking': booking,
                'night_count': max(1, (booking.check_out - booking.check_in).days),
                'notice': 'Pemesanan telah disetujui, alokasi nomor kamar sedang diproses oleh petugas.'
            })

        invoice_setting = InvoiceSetting.get_setting()
        context = {
            'booking_data': data,
            'created_date': booking.updated_at or booking.created_at,
            'auto_download': request.GET.get('download') == '1',
            'invoice_setting': invoice_setting,
        }
        return render(request, 'bookings/public_invoice.html', context)

    # 3. Cari berdasarkan Kode Reservasi (RSV-...)
    rsv = Reservation.objects.select_related('booking_request', 'room', 'bed', 'room__building').filter(code__iexact=code_clean).first()
    if rsv:
        invoice_setting = InvoiceSetting.get_setting()
        if rsv.booking_request:
            if rsv.booking_request.status == BookingRequest.STATUS_KONFIRMASI:
                data = _serialize_booking_status(rsv.booking_request)
                return render(request, 'bookings/public_invoice.html', {
                    'booking_data': data,
                    'created_date': rsv.booking_request.updated_at or rsv.booking_request.created_at,
                    'auto_download': request.GET.get('download') == '1',
                    'invoice_setting': invoice_setting,
                })
            else:
                return render(request, 'bookings/public_invoice_pending.html', {
                    'booking': rsv.booking_request,
                    'night_count': max(1, (rsv.booking_request.check_out - rsv.booking_request.check_in).days),
                })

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
                'invoice_setting': invoice_setting,
            })
        else:
            dummy_booking = {
                'code': rsv.code,
                'requester_name': rsv.guest_name,
                'requester_wa': rsv.guest_wa,
                'requester_nik': '-',
                'institution_address': rsv.institution or '-',
                'check_in': rsv.check_in,
                'check_out': rsv.check_out,
                'room_type_preference': rsv.room_type,
                'rooms_requested': 1,
                'status': rsv.status,
                'note': rsv.training_name or '',
            }
            return render(request, 'bookings/public_invoice_pending.html', {
                'booking': dummy_booking,
                'night_count': max(1, (rsv.check_out - rsv.check_in).days),
            })

    # 4. Jika tidak ditemukan sama sekali, tampilkan halaman informasi ramah pengguna
    return render(request, 'bookings/public_invoice_not_found.html', {'query_code': code_clean}, status=404)


def _get_filtered_reservations_queryset(request):
    """
    Menyaring queryset Reservation pada Daftar Reservasi Kamar Aktif
    dengan parameter pencarian yang selaras dengan Rekap Sewa:
    - start_date & end_date (periode tanggal Check-In / Check-Out)
    - q_name (Nama Penghuni / ID Reservasi / Nomor Kamar)
    - q_diklat_alamat (Nama Diklat / Alamat / Unit Kerja)
    - guest_status (Aktif / Mendatang / Tidak Aktif / Batal)
    - room_type (Executive / Standard)
    """
    qs = Reservation.objects.select_related(
        'room', 'bed', 'room__building', 'to_assignment', 'booking_request'
    ).filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    )

    start_date = (request.GET.get('start_date') or request.POST.get('start_date') or '').strip()
    end_date = (request.GET.get('end_date') or request.POST.get('end_date') or '').strip()
    q_name = (request.GET.get('q_name') or request.POST.get('q_name') or '').strip()
    q_diklat_alamat = (request.GET.get('q_diklat_alamat') or request.POST.get('q_diklat_alamat') or '').strip()
    guest_status = (request.GET.get('guest_status') or request.POST.get('guest_status') or '').strip()
    room_type = (request.GET.get('room_type') or request.POST.get('room_type') or '').strip()

    today = timezone.localdate()
    sd = None
    ed = None

    # 1. Filter Periode Tanggal Check-In / Check-Out
    if start_date:
        try:
            sd = datetime.strptime(start_date, '%Y-%m-%d').date()
            qs = qs.filter(check_out__gte=sd)
        except ValueError:
            pass
    if end_date:
        try:
            ed = datetime.strptime(end_date, '%Y-%m-%d').date()
            qs = qs.filter(check_in__lte=ed)
        except ValueError:
            pass

    # 2. Filter Nama Penghuni (juga mendukung pencarian Kode Reservasi atau Nomor Kamar)
    if q_name:
        qs = qs.filter(
            Q(guest_name__icontains=q_name) |
            Q(code__icontains=q_name) |
            Q(room__key__icontains=q_name)
        )

    # 3. Filter Nama Diklat / Alamat / Unit Kerja
    if q_diklat_alamat:
        qs = qs.filter(
            Q(training_name__icontains=q_diklat_alamat) |
            Q(to_assignment__training_name__icontains=q_diklat_alamat) |
            Q(booking_request__note__icontains=q_diklat_alamat) |
            Q(institution__icontains=q_diklat_alamat) |
            Q(booking_request__institution_address__icontains=q_diklat_alamat)
        )

    # 4. Filter Status Penghuni (Aktif / Mendatang / Tidak Aktif / Batal) berdasarkan tanggal & jam pengaturan
    if guest_status in ('Aktif', 'Mendatang', 'Tidak Aktif'):
        setting_flt = BookingSetting.get_settings()
        now_flt = timezone.localtime()
        today_flt = now_flt.date()
        cur_time_flt = now_flt.time()
        has_passed_checkin = (cur_time_flt >= setting_flt.check_in_time)
        has_passed_checkout = (setting_flt.auto_checkout_enabled and cur_time_flt >= setting_flt.check_out_time)

        if guest_status == 'Aktif':
            ci_q = Q(check_in__lte=today_flt) if has_passed_checkin else Q(check_in__lt=today_flt)
            co_q = Q(check_out__gt=today_flt) if has_passed_checkout else Q(check_out__gte=today_flt)
            qs = qs.filter(Q(status='Sudah Dikonfirmasi') & ci_q & co_q)
        elif guest_status == 'Mendatang':
            up_q = Q(check_in__gt=today_flt) if has_passed_checkin else Q(check_in__gte=today_flt)
            qs = qs.filter(Q(status='Sudah Dikonfirmasi') & up_q)
        elif guest_status == 'Tidak Aktif':
            exp_q = Q(check_out__lte=today_flt) if has_passed_checkout else Q(check_out__lt=today_flt)
            qs = qs.filter(
                Q(status__in=['Selesai', 'Check Out Dipercepat', 'Batal']) | exp_q
            )
    elif guest_status in ('Sudah Dikonfirmasi', 'Selesai', 'Check Out Dipercepat', 'Batal'):
        qs = qs.filter(status=guest_status)

    # 5. Filter Type Kamar
    if room_type in ('Executive', 'Standard'):
        qs = qs.filter(
            Q(room_type=room_type) |
            Q(room__building__room_type=room_type)
        )

    filters = {
        'start_date': start_date,
        'end_date': end_date,
        'q_name': q_name,
        'q_diklat_alamat': q_diklat_alamat,
        'guest_status': guest_status,
        'room_type': room_type,
    }
    return qs, filters, sd, ed, today


@login_required
def booking_list_view(request):
    """
    Daftar seluruh pemesanan dan reservasi kamar, termasuk Request Kuota Kamar Diklat (TO).
    Secara otomatis mengevaluasi dan menjalankan Auto Check-In & Auto Check-Out.
    Dilengkapi filter pencarian komprehensif seperti pada Rekap Sewa.
    """
    from billing.views import is_reservation_active_for_period

    # Jalankan proses auto check-in dan auto check-out sistem
    process_auto_checkin_checkout(force=True)
    booking_setting = BookingSetting.get_settings()
    now_dt = timezone.localtime()

    requests_list = BookingRequest.objects.prefetch_related(
        'reservations', 'reservations__room', 'reservations__bed', 'reservations__room__building'
    ).exclude(status=BookingRequest.STATUS_KONFIRMASI).order_by('-created_at')[:100]

    rsv_qs, filters, sd, ed, today = _get_filtered_reservations_queryset(request)
    reservations = list(
        rsv_qs.order_by(
            models.Case(
                models.When(status=BookingRequest.STATUS_KONFIRMASI, then=0),
                default=1,
                output_field=models.IntegerField(),
            ),
            '-check_in'
        )[:500]
    )

    active_rsv_count = 0
    upcoming_rsv_count = 0
    for rsv in reservations:
        # Siapkan informasi Nama Diklat & Alamat/Instansi untuk tampilan tabel dan pencarian
        diklat_val = ''
        if rsv.training_name:
            diklat_val = rsv.training_name.strip()
        elif rsv.to_assignment and rsv.to_assignment.training_name:
            diklat_val = rsv.to_assignment.training_name.strip()
        elif rsv.booking_request and rsv.booking_request.note:
            diklat_val = rsv.booking_request.note.strip()
        rsv.display_training_name = diklat_val

        inst_val = ''
        if rsv.institution:
            inst_val = rsv.institution.strip()
        elif rsv.booking_request and rsv.booking_request.institution_address:
            inst_val = rsv.booking_request.institution_address.strip()
        rsv.display_institution = inst_val

        is_act, guest_lbl = is_reservation_active_for_period(
            rsv, today=today, start_date=sd, end_date=ed, now=now_dt, setting=booking_setting
        )
        rsv.is_active_guest = is_act
        rsv.guest_status_label = guest_lbl
        if is_act:
            active_rsv_count += 1
        elif guest_lbl == 'Mendatang':
            upcoming_rsv_count += 1

    has_active_filters = any(bool(v) for v in filters.values())

    is_admin = _can_manage_showcase_photos(request.user)
    is_admin_or_petugas = bool(
        request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or can_do(request.user, 'tbl_booking_list', 'edit')
    )
    to_qs = TOAssignment.objects.select_related('to_user', 'confirmed_by').prefetch_related(
        'rooms', 'rooms__building', 'reservations'
    )
    if not is_admin_or_petugas and str(getattr(request.user, 'role', '')).lower() == 'to':
        to_qs = to_qs.filter(to_user=request.user)
    to_requests = list(to_qs[:50])
    _ensure_default_showcase_photos()
    showcase_photos_qs = list(BookingFormPhoto.objects.all().order_by('position', 'order', 'id'))
    showcase_photos_serialized = [_serialize_showcase_photo(p) for p in showcase_photos_qs]
    return render(request, 'bookings/list.html', {
        'requests': requests_list,
        'reservations': reservations,
        'total_rsv_count': len(reservations),
        'active_rsv_count': active_rsv_count,
        'upcoming_rsv_count': upcoming_rsv_count,
        'filters': filters,
        'has_active_filters': has_active_filters,
        'to_requests': to_requests,
        'is_admin': is_admin,
        'is_admin_or_petugas': is_admin_or_petugas,
        'booking_setting': booking_setting,
        'today': today,
        'showcase_photos': showcase_photos_qs,
        'showcase_photos_json': json.dumps(showcase_photos_serialized),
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
    is_admin = _can_manage_showcase_photos(request.user)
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
        allocated_list = list(item.rooms.all())
        item.allocated_count = len(allocated_list)
        if item.status in (TOAssignment.STATUS_BATAL, TOAssignment.STATUS_SELESAI):
            item.pending_additional_count = 0
        else:
            item.pending_additional_count = max(0, (item.rooms_requested or 0) - item.allocated_count)
        item.allocated_room_ids_json = json.dumps([r.id for r in allocated_list])
        item.allocated_room_keys_str = ', '.join(r.key for r in allocated_list)
        if item.is_expired:
            expired_count += 1
        else:
            active_count += 1

    return render(request, 'bookings/to_quota.html', {
        'to_requests': to_requests,
        'is_admin': is_admin,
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

    custom_title = (request.GET.get('title') or request.POST.get('title') or '').strip()
    safe_training = clean_filename(custom_title or to_req.training_name or 'Diklat')
    date_str = timezone.localdate().strftime('%Y%m%d')

    if export_format == 'pdf':
        pdf_bytes = generate_to_participants_pdf(to_req, participants, selected_columns, include_ttd, title=custom_title or None)
        filename = f"{safe_training}_Daftar_Peserta_{date_str}.pdf"
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    else:
        excel_bytes = generate_to_participants_excel(to_req, participants, selected_columns, include_ttd, title=custom_title or None)
        filename = f"{safe_training}_Daftar_Peserta_{date_str}.xlsx"
        response = HttpResponse(excel_bytes, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


def reservation_export_view(request):
    """
    Endpoint export data Daftar Reservasi Kamar ke Excel (.xlsx) dan PDF (A4 Landscape):
    - Memilih baris reservasi (selected_ids)
    - Memilih kolom yang diexport (columns)
    - Kustomisasi judul dokumen export (title)
    - Opsi kolom tanda tangan (ttd)
    - Tampilan persis sama seperti menu TO (Navy header full colour, A4 landscape, 20 baris per lembar, dll)
    """
    if not request.user.is_authenticated:
        return HttpResponse("Akses ditolak. Silakan login terlebih dahulu.", status=403)

    user_role = str(getattr(request.user, 'role', '')).lower()
    if not (request.user.is_superuser or user_role in ('admin', 'petugas', 'upu') or can_view(request.user, 'booking_list')):
        return HttpResponse("Akses ditolak untuk akun Anda.", status=403)

    export_format = (request.GET.get('format') or request.POST.get('format') or 'excel').lower()
    include_ttd_raw = request.GET.get('include_ttd') or request.POST.get('include_ttd') or ''
    include_ttd = str(include_ttd_raw).lower() in ('1', 'true', 'yes', 'on')

    # Judul dokumen kustom
    custom_title = (request.GET.get('title') or request.POST.get('title') or '').strip()
    doc_title = custom_title if custom_title else "DAFTAR RESERVASI KAMAR"

    # Kolom terpilih
    columns_raw = request.GET.get('columns') or request.POST.get('columns')
    selected_columns = None
    if columns_raw:
        if isinstance(columns_raw, str):
            selected_columns = [c.strip().lower() for c in columns_raw.split(',') if c.strip()]
        elif isinstance(columns_raw, list):
            selected_columns = [str(c).strip().lower() for c in columns_raw if str(c).strip()]

    # Baris reservasi terpilih
    selected_ids_raw = request.GET.get('selected_ids') or request.POST.get('selected_ids') or request.GET.get('selected_rsv_ids') or request.POST.get('selected_rsv_ids')
    selected_ids = []
    if selected_ids_raw:
        if isinstance(selected_ids_raw, str):
            parts = [s.strip() for s in selected_ids_raw.split(',') if s.strip()]
        elif isinstance(selected_ids_raw, list):
            parts = [str(s).strip() for s in selected_ids_raw if str(s).strip()]
        else:
            parts = []
        for p in parts:
            try:
                selected_ids.append(int(p))
            except ValueError:
                pass

    if selected_ids:
        qs = Reservation.objects.select_related('room', 'bed', 'room__building', 'to_assignment').filter(id__in=selected_ids)
    else:
        qs, _, _, _, _ = _get_filtered_reservations_queryset(request)

    # Urutkan berdasarkan gedung, kamar, bed, dan check-in agar tamu sekamar berdampingan
    reservations = list(qs.order_by(
        'room__building__name',
        'room__number',
        'bed__code',
        '-check_in'
    )[:500])

    from billing.views import is_reservation_active_for_period

    booking_setting = BookingSetting.get_settings()
    in_time_str = booking_setting.check_in_time.strftime('%H:%M') if booking_setting.check_in_time else '14:00'
    out_time_str = booking_setting.check_out_time.strftime('%H:%M') if booking_setting.check_out_time else '12:00'

    reservations_data = []
    now_dt = timezone.localtime()
    today = now_dt.date()
    for rsv in reservations:
        room = rsv.room
        bed = rsv.bed
        bldg = room.building if room else None

        is_act, guest_lbl = is_reservation_active_for_period(
            rsv, today=today, now=now_dt, setting=booking_setting
        )
        if rsv.status == BookingRequest.STATUS_KONFIRMASI:
            if is_act:
                export_status = 'Penghuni Aktif'
            elif guest_lbl == 'Mendatang':
                export_status = 'Mendatang'
            else:
                export_status = 'Selesai'
        else:
            export_status = rsv.status or '-'

        reservations_data.append({
            'rsv_id': rsv.id,
            'rsv_code': rsv.code,
            'code': rsv.code,
            'guest_name': rsv.guest_name,
            'gender': rsv.gender or '-',
            'institution': rsv.institution or '-',
            'guest_wa': rsv.guest_wa or '-',
            'room_id': room.id if room else None,
            'room_key': room.key if room else '',
            'room_number': room.number if room else '',
            'building_name': bldg.name if bldg else '',
            'room_type': bldg.room_type if bldg else getattr(rsv, 'room_type', ''),
            'bed_id': bed.id if bed else None,
            'bed_code': bed.code if bed else '',
            'check_in': f"{rsv.check_in.strftime('%d/%m/%Y')} ({in_time_str})" if rsv.check_in else '-',
            'check_out': f"{rsv.check_out.strftime('%d/%m/%Y')} ({out_time_str})" if rsv.check_out else '-',
            'status': export_status,
            'extra_bed': getattr(rsv, 'extra_bed', False),
        })

    meta_info = {
        'printed_by': getattr(request.user, 'full_name', '') or getattr(request.user, 'username', 'Petugas'),
    }

    safe_title = clean_filename(doc_title)
    date_str = timezone.localdate().strftime('%Y%m%d')

    if export_format == 'pdf':
        pdf_bytes = generate_reservations_pdf(
            reservations_data=reservations_data,
            title=doc_title,
            meta_info=meta_info,
            selected_columns=selected_columns,
            include_ttd=include_ttd
        )
        filename = f"{safe_title}_{date_str}.pdf"
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    else:
        excel_bytes = generate_reservations_excel(
            reservations_data=reservations_data,
            title=doc_title,
            meta_info=meta_info,
            selected_columns=selected_columns,
            include_ttd=include_ttd
        )
        filename = f"{safe_title}_{date_str}.xlsx"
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

        # Cek apakah request ini merupakan penambahan kuota pada baris reservasi TO yang sudah ada
        raw_target_to_id = (
            request.data.get('target_to_id')
            or request.data.get('to_id')
            or request.data.get('existing_to_id')
        )
        existing_to_req = None
        if raw_target_to_id and str(raw_target_to_id).isdigit():
            existing_to_req = get_object_or_404(TOAssignment, pk=int(raw_target_to_id))
        else:
            # Jika tidak menyertakan ID eksplisit namun terdapat reservasi aktif untuk diklat & periode yang sama
            matching_qs = TOAssignment.objects.exclude(
                status__in=[TOAssignment.STATUS_BATAL, TOAssignment.STATUS_SELESAI]
            ).filter(
                training_name__iexact=training_name,
                check_in=check_in,
                check_out=check_out,
            )
            is_staff_user = bool(
                request.user.is_superuser
                or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu')
                or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'edit'))
            )
            if not is_staff_user:
                matching_qs = matching_qs.filter(to_user=request.user)
            existing_to_req = matching_qs.order_by('created_at', 'id').first()

        if existing_to_req is not None:
            is_staff_user = bool(
                request.user.is_superuser
                or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu')
                or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'edit'))
            )
            if not is_staff_user and existing_to_req.to_user_id != request.user.id:
                return Response(
                    {'error': 'Anda tidak memiliki akses untuk menambah kuota pada nomor reservasi ini.'},
                    status=status.HTTP_403_FORBIDDEN
                )
            if existing_to_req.status == TOAssignment.STATUS_BATAL:
                return Response(
                    {'error': 'Tidak dapat menambah kuota pada reservasi yang sudah berstatus Batal.'},
                    status=status.HTTP_400_BAD_REQUEST
                )

            target_check_in = existing_to_req.check_in
            target_check_out = existing_to_req.check_out
            already_allocated_count = (
                existing_to_req.rooms.count()
                if existing_to_req.status == TOAssignment.STATUS_KONFIRMASI
                else 0
            )
            eff = get_effective_room_availability(
                target_check_in,
                target_check_out,
                room_type=room_type_pref,
                capacity_mode=fill_mode,
            )
            max_can_add = eff['available_rooms_count']

            if rooms_requested > max_can_add:
                recommended = _find_recommended_periods(
                    check_in=target_check_in,
                    check_out=target_check_out,
                    room_type=room_type_pref,
                    rooms_requested=rooms_requested,
                    capacity_mode=fill_mode,
                    limit=5,
                )
                return Response(
                    {
                        'error': (
                            f"Jumlah tambahan kuota kamar yang diminta ({rooms_requested} kamar) melebihi sisa ketersediaan kamar "
                            f"({max_can_add} kamar tersedia) untuk tipe '{room_type_pref}' pada periode tersebut."
                        ),
                        'available_rooms_count': max_can_add,
                        'recommended_periods': recommended,
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )

            with transaction.atomic():
                prev_rooms = existing_to_req.rooms_requested or 0
                existing_to_req.rooms_requested = prev_rooms + rooms_requested
                if already_allocated_count == 0:
                    existing_to_req.room_type_preference = room_type_pref
                    existing_to_req.fill_mode = fill_mode
                    existing_to_req.gender_split = gender_split
                elif room_type_pref != existing_to_req.room_type_preference:
                    existing_to_req.room_type_preference = 'Semua Type'
                if note:
                    existing_to_req.note = note
                existing_to_req.save()

            ChangeStamp.bump('sync')
            return Response({
                'message': (
                    f"Kuota tambahan +{rooms_requested} kamar berhasil ditambahkan pada nomor reservasi "
                    f"{existing_to_req.code} (Total kuota: {existing_to_req.rooms_requested} kamar)."
                ),
                'id': existing_to_req.id,
                'code': existing_to_req.code,
                'status': existing_to_req.status,
                'rooms_requested': existing_to_req.rooms_requested,
                'added_rooms': rooms_requested,
                'is_additional_quota': True,
            }, status=status.HTTP_201_CREATED)

        # Validasi jumlah kuota kamar terhadap ketersediaan kamar pada periode & tipe yang dipilih
        eff = get_effective_room_availability(
            check_in,
            check_out,
            room_type=room_type_pref,
            capacity_mode=fill_mode,
        )
        avail_rooms_count = eff['available_rooms_count']
        if rooms_requested > avail_rooms_count:
            recommended = _find_recommended_periods(
                check_in=check_in,
                check_out=check_out,
                room_type=room_type_pref,
                rooms_requested=rooms_requested,
                capacity_mode=fill_mode,
                limit=5,
            )
            return Response(
                {
                    'error': (
                        f"Jumlah kuota kamar yang diminta ({rooms_requested} kamar) melebihi ketersediaan kamar "
                        f"({avail_rooms_count} kamar tersedia) untuk tipe '{room_type_pref}' pada periode tersebut."
                    ),
                    'available_rooms_count': avail_rooms_count,
                    'recommended_periods': recommended,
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
            'rooms_requested': to_req.rooms_requested,
            'added_rooms': rooms_requested,
            'is_additional_quota': False,
        }, status=status.HTTP_201_CREATED)


class TOQuotaConfirmAPIView(APIView):
    """
    API bagi Admin / Petugas untuk mengonfirmasi Request Kuota Kamar TO
    dengan menentukan Lokasi Gedung dan Nomor Kamar yang tersedia.
    Menghasilkan Link dan QR Code khusus bagi Training Officer (TO).
    Mendukung konfirmasi awal maupun konfirmasi kuota tambahan pada nomor reservasi yang sama.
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

        existing_rooms = list(to_req.rooms.select_related('building').all().order_by('building__order', 'number'))
        existing_room_ids = [r.id for r in existing_rooms]
        existing_room_id_set = set(existing_room_ids)
        additional_needed = max(0, (to_req.rooms_requested or 0) - len(existing_room_ids))

        # Mode 1: Konfirmasi kuota tambahan (mengirimkan hanya kamar tambahan sejumlah additional_needed)
        if (
            len(existing_room_ids) > 0
            and additional_needed > 0
            and len(clean_room_ids) == additional_needed
            and not any(rid in existing_room_id_set for rid in clean_room_ids)
        ):
            new_room_ids = clean_room_ids
            final_room_ids = existing_room_ids + new_room_ids
        # Mode 2: Konfirmasi penuh (mengirimkan seluruh kamar sejumlah to_req.rooms_requested)
        elif len(clean_room_ids) == to_req.rooms_requested:
            new_room_ids = [rid for rid in clean_room_ids if rid not in existing_room_id_set]
            final_room_ids = clean_room_ids
        else:
            expected_msg = (
                f"{additional_needed} kamar tambahan (atau total {to_req.rooms_requested} kamar)"
                if len(existing_room_ids) > 0 and additional_needed > 0
                else f"{to_req.rooms_requested} kamar"
            )
            return Response(
                {
                    'error': (
                        f"Jumlah kamar yang dipilih ({len(clean_room_ids)} kamar) harus sesuai dengan "
                        f"jumlah request kuota kamar ({expected_msg})."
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

        for rid in new_room_ids:
            if rid not in avail_room_ids:
                r_obj = Room.objects.filter(pk=rid).first()
                r_label = r_obj.key if r_obj else str(rid)
                return Response(
                    {'error': f"Kamar {r_label} tidak tersedia pada periode {to_req.check_in.strftime('%d/%m/%Y')} s.d {to_req.check_out.strftime('%d/%m/%Y')}."},
                    status=status.HTTP_400_BAD_REQUEST
                )

        selected_rooms = list(Room.objects.select_related('building').filter(id__in=final_room_ids).order_by('building__order', 'number'))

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


class TOQuotaUpdateNameAPIView(APIView):
    """
    API bagi Admin / Petugas untuk merubah nama diklat / rombongan pada Request Kuota Kamar Diklat (TO).
    Memperbarui field training_name pada TOAssignment dan menyinkronkan nama diklat pada
    seluruh data reservasi peserta yang terhubung pada request kuota ini.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'edit'))
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang merubah nama diklat.'},
                status=status.HTTP_403_FORBIDDEN
            )

        to_req = get_object_or_404(TOAssignment, pk=pk)
        training_name = str(request.data.get('training_name', '')).strip()

        if not training_name:
            return Response(
                {'error': 'Nama diklat / rombongan tidak boleh kosong.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        old_name = to_req.training_name
        with transaction.atomic():
            to_req.training_name = training_name
            to_req.save(update_fields=['training_name'])

            # Sinkronkan nama diklat pada seluruh data reservasi peserta yang terhubung
            updated_rsv_count = to_req.reservations.all().update(training_name=training_name)

            # Sinkronkan pada internal order jika ada yang terhubung
            InternalOrder.objects.filter(reservation__to_assignment=to_req).update(training_name=training_name)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'message': f"Nama Diklat ({to_req.code}) berhasil diperbarui menjadi '{training_name}'.",
            'id': to_req.id,
            'code': to_req.code,
            'old_training_name': old_name,
            'training_name': training_name,
            'updated_reservations': updated_rsv_count,
        }, status=status.HTTP_200_OK)

    def patch(self, request, pk):
        return self.post(request, pk)


class TOQuotaDeleteAPIView(APIView):
    """
    API bagi Admin / Petugas untuk menghapus Request Kuota Kamar Diklat (Training Officer) yang masuk.
    Membersihkan BedNight, melepaskan keterisian kamar/bed, membersihkan reservasi peserta terkait,
    dan menghapus TOAssignment dari sistem.
    """
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        is_staff_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu') or (str(getattr(request.user, 'role', '')).lower() != 'to' and can_do(request.user, 'tbl_to_quota', 'delete'))
        )
        if not is_staff_allowed:
            return Response(
                {'error': 'Hanya Admin atau Petugas yang berwenang menghapus request kuota kamar Diklat.'},
                status=status.HTTP_403_FORBIDDEN
            )

        to_req = get_object_or_404(TOAssignment, pk=pk)
        code = to_req.code or f"ID-{to_req.id}"
        training_name = to_req.training_name

        with transaction.atomic():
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

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        return Response({
            'message': f"Request Kuota Kamar Diklat '{training_name}' ({code}) berhasil dihapus."
        }, status=status.HTTP_200_OK)

    def post(self, request, pk):
        return self.delete(request, pk)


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
                action=(f"Hapus Calon Penghuni oleh TO ({to_req.training_name})")[:100],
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

                setting_to = BookingSetting.get_settings()
                now_to = timezone.localtime()

                def _is_to_rsv_active_now(r_obj):
                    is_act_to, _, _ = evaluate_reservation_schedule(r_obj, setting=setting_to, now=now_to)
                    return bool(is_act_to and setting_to.auto_checkin_enabled)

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

                    if old_bed.current_occupant == rsv.guest_name:
                        old_bed.is_occupied = False
                        old_bed.current_occupant = ''
                        old_bed.save()

                    if _is_to_rsv_active_now(rsv):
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
                        action=(f"Pindah Kamar oleh TO dari {old_room.key} (Bed {old_bed.code}) ke {target_room.key} (Bed {target_bed.code})")[:100],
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

                    if _is_to_rsv_active_now(target_rsv):
                        old_bed.is_occupied = True
                        old_bed.current_occupant = target_rsv.guest_name
                    elif old_bed.current_occupant == rsv.guest_name:
                        old_bed.is_occupied = False
                        old_bed.current_occupant = ''
                    old_bed.save()

                    if _is_to_rsv_active_now(rsv):
                        target_bed.is_occupied = True
                        target_bed.current_occupant = rsv.guest_name
                    elif target_bed.current_occupant == target_rsv.guest_name:
                        target_bed.is_occupied = False
                        target_bed.current_occupant = ''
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
                        action=(f"Tukar Kamar oleh TO: {rsv.guest_name} ({old_room.key}) <-> {target_rsv.guest_name} ({target_room.key})")[:100],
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
        BedNight.objects.filter(reservation=rsv).delete()
        process_auto_checkin_checkout(force=True)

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
        sync_result = process_auto_checkin_checkout(force=True)
        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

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

        result = process_auto_checkin_checkout(force=True)
        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        return Response({
            'message': f"Sinkronisasi berhasil: {result['checkout_count']} tamu otomatis di-checkout, {result['checkin_count']} tamu otomatis di-checkin.",
            'checkout_count': result['checkout_count'],
            'checkin_count': result['checkin_count'],
            'cleared_count': result.get('cleared_count', 0),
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
    apabila pada tanggal yang dipilih tidak ada kamar tersedia atau jumlah kamar kurang dari pesanan,
    termasuk memperhitungkan pengurangan kuota dari pesanan yang masih berstatus 'Menunggu'.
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

    beds_with_active_rsv = set(
        BedNight.objects.exclude(reservation__status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .values_list('bed_id', flat=True)
        .distinct()
    ) | set(
        Reservation.objects.filter(status=BookingRequest.STATUS_KONFIRMASI)
        .exclude(bed__isnull=True)
        .values_list('bed_id', flat=True)
        .distinct()
    )
    manually_occupied_bed_ids = set(
        Bed.objects.filter(is_occupied=True)
        .exclude(id__in=beds_with_active_rsv)
        .values_list('id', flat=True)
    )
    manually_occupied_room_ids = set(
        Bed.objects.filter(id__in=manually_occupied_bed_ids).values_list('room_id', flat=True)
    )

    beds_qs = (
        Bed.objects.select_related('room', 'room__building')
        .exclude(room__status__in=[Room.STATUS_RUSAK, Room.STATUS_HOLD])
        .exclude(Q(room__single_bed_only=True) & Q(code__iexact='B'))
        .filter(room__building__visible=True)
    )

    eligible_beds = list(beds_qs.order_by('room__building__order', 'room__building__name', 'room__number', 'code'))
    if not eligible_beds:
        return []

    eligible_bed_ids = [b.id for b in eligible_beds]
    eligible_room_ids = list({b.room_id for b in eligible_beds})
    room_type_by_room_id = {b.room_id: b.room.building.room_type for b in eligible_beds}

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

    # Preload juga Reservation aktif maupun menunggu konfirmasi pada rentang [min_date, max_date]
    active_rsv_intervals = (
        Reservation.objects.filter(
            room_id__in=eligible_room_ids,
            check_in__lt=max_date,
            check_out__gt=min_date,
        )
        .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .values_list('room_id', 'bed_id', 'check_in', 'check_out')
    )
    for r_id, b_id, r_in, r_out in active_rsv_intervals:
        cur_dt = max(min_date, r_in)
        end_dt = min(max_date, r_out)
        while cur_dt < end_dt:
            if r_id:
                occupied_dates_by_room.setdefault(r_id, set()).add(cur_dt)
            if b_id:
                occupied_dates_by_bed.setdefault(b_id, set()).add(cur_dt)
            cur_dt += timedelta(days=1)

    # Preload TOAssignment yang sudah memiliki kamar pada rentang [min_date, max_date]
    to_locks = (
        TOAssignment.objects.filter(
            check_in__lt=max_date,
            check_out__gt=min_date,
            rooms__id__in=eligible_room_ids,
        )
        .exclude(status__in=['Ditolak', 'Batal', 'Selesai'])
        .values_list('rooms__id', 'check_in', 'check_out')
    )
    to_intervals_by_room = {}
    for r_id, t_in, t_out in to_locks:
        if r_id:
            to_intervals_by_room.setdefault(r_id, []).append((t_in, t_out))

    # Preload pesanan berstatus Menunggu / belum dialokasikan (BookingRequest, TOAssignment, & Reservation mandiri)
    pending_items = []
    pending_bks = (
        BookingRequest.objects.filter(
            check_in__lt=max_date,
            check_out__gt=min_date,
        )
        .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
        .prefetch_related('reservations')
    )
    for bk in pending_bks:
        active_rsv_rooms = len({
            r.room_id
            for r in bk.reservations.all()
            if r.room_id and r.status not in ('Batal', 'Selesai', 'Check Out Dipercepat')
        })
        if bk.status == BookingRequest.STATUS_KONFIRMASI and active_rsv_rooms > 0:
            continue
        unalloc = max(0, (bk.rooms_requested or 0) - active_rsv_rooms)
        if unalloc > 0:
            pending_items.append((
                bk.check_in,
                bk.check_out,
                _normalize_room_type_param(bk.room_type_preference),
                unalloc,
            ))

    pending_tos = (
        TOAssignment.objects.filter(
            check_in__lt=max_date,
            check_out__gt=min_date,
        )
        .exclude(status__in=['Ditolak', 'Batal', 'Selesai'])
        .prefetch_related('rooms')
    )
    for to_req in pending_tos:
        allocated_cnt = len(to_req.rooms.all())
        unalloc = max(0, (to_req.rooms_requested or 0) - allocated_cnt)
        if unalloc > 0:
            pending_items.append((
                to_req.check_in,
                to_req.check_out,
                _normalize_room_type_param(to_req.room_type_preference),
                unalloc,
            ))

    unalloc_rsvs = (
        Reservation.objects.filter(
            room__isnull=True,
            booking_request__isnull=True,
            to_assignment__isnull=True,
            check_in__lt=max_date,
            check_out__gt=min_date,
        )
        .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
    )
    for ur in unalloc_rsvs:
        pending_items.append((
            ur.check_in,
            ur.check_out,
            _normalize_room_type_param(ur.room_type),
            1,
        ))

    is_single_mode = (capacity_mode == 'Single Room')
    full_matches = []
    partial_matches = []

    for cand_in in candidate_starts:
        cand_out = cand_in + timedelta(days=nights_count)
        cand_nights = [cand_in + timedelta(days=i) for i in range(nights_count)]
        cand_nights_set = set(cand_nights)

        exec_rooms_free_beds = {}
        std_rooms_free_beds = {}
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

            # Kamar yang terisi manual hari ini hanya memblokir kandidat periode yang mencakup hari ini
            if (today in cand_nights_set) and (r_id in manually_occupied_room_ids or b.id in manually_occupied_bed_ids):
                continue

            # Kamar yang sudah terisi sebagian (ada bed lain yang terisi reservasi pada malam tsb) tidak dihitung sebagai kamar kosong
            if occupied_dates_by_room.get(r_id, set()) & cand_nights_set:
                continue

            # Cek apakah bed ini kosong di seluruh malam cand_nights
            if occupied_dates_by_bed.get(b.id, set()) & cand_nights_set:
                continue

            if room_type_by_room_id.get(r_id) == 'Executive':
                exec_rooms_free_beds.setdefault(r_id, []).append(b.id)
            else:
                std_rooms_free_beds.setdefault(r_id, []).append(b.id)

        if is_single_mode:
            exec_counts = [1] * len(exec_rooms_free_beds)
            std_counts = [1] * len(std_rooms_free_beds)
        else:
            exec_counts = [len(b_list) for b_list in exec_rooms_free_beds.values()]
            std_counts = [len(b_list) for b_list in std_rooms_free_beds.values()]

        pending_bd = {'Executive': 0, 'Standard': 0, 'Semua Type': 0}
        for p_in, p_out, p_type, p_cnt in pending_items:
            if p_in < cand_out and p_out > cand_in:
                pending_bd[p_type] = pending_bd.get(p_type, 0) + p_cnt

        adj = compute_quota_adjusted_counts(
            exec_counts,
            std_counts,
            pending_bd,
            room_type=norm_type,
        )
        avail_rooms_count = adj['available_rooms_count']
        if avail_rooms_count <= 0:
            continue

        avail_beds_count = adj['available_beds_count']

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
    buildings = list(Building.objects.filter(visible=True, is_asrama=True).order_by('order', 'name'))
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

        try:
            process_auto_checkin_checkout(force=True)
        except Exception:
            pass

        nights = max(1, (check_out - check_in).days)
        avail_beds = list(get_available_beds(check_in, check_out, room_type=room_type))
        candidate_room_ids = list({b.room_id for b in avail_beds})

        # Cek apakah di kamar yang memiliki bed kosong tersebut sudah ada penghuni (mis. 1 bed terisi, 1 bed kosong)
        existing_rsvs = []
        if candidate_room_ids:
            existing_rsvs = list(
                Reservation.objects.filter(
                    room_id__in=candidate_room_ids,
                    check_in__lt=check_out,
                    check_out__gt=check_in,
                )
                .exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
                .order_by('id')
            )
        existing_by_room = {}
        for rsv in existing_rsvs:
            existing_by_room.setdefault(rsv.room_id, []).append(rsv)

        is_single_mode = (capacity_mode == 'Single Room')

        # Kelompokkan per Gedung -> Kamar -> Bed
        buildings_map = {}
        all_buildings_qs = Building.objects.filter(visible=True, is_asrama=True).order_by('order', 'name')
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
                avail_cnt = len(r_info['beds'])
                r_info['available_beds_count'] = avail_cnt
                is_partial = bool(
                    r_info.get('existing_occupants_count', 0) > 0
                    or (avail_cnt == 1 and not r_info.get('single_bed_only') and not is_single_mode)
                )
                r_info['is_partially_occupied'] = is_partial
                r_info['has_two_beds_available'] = bool(avail_cnt >= 2 and not is_partial)
            total_available_rooms += len(rooms_list)
            buildings_list.append({
                'building_id': bldg_data['building_id'],
                'building_name': bldg_data['building_name'],
                'room_type': bldg_data['room_type'],
                'available_rooms_count': len(rooms_list),
                'rooms': rooms_list,
            })

        eff = get_effective_room_availability(
            check_in,
            check_out,
            room_type=room_type,
            capacity_mode=capacity_mode,
        )
        effective_avail_rooms = eff['available_rooms_count']
        effective_avail_beds = eff['available_beds_count']

        is_sufficient = (effective_avail_rooms > 0) and (effective_avail_rooms >= rooms_requested)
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

        resp = Response({
            'check_in': check_in.strftime('%Y-%m-%d'),
            'check_out': check_out.strftime('%Y-%m-%d'),
            'nights': nights,
            'room_type': room_type,
            'capacity_mode': capacity_mode,
            'rooms_requested': rooms_requested,
            'available_count': effective_avail_beds,
            'available_rooms_count': effective_avail_rooms,
            'physical_available_rooms_count': total_available_rooms,
            'pending_rooms_deducted': eff['pending_rooms_deducted'],
            'total_pending_rooms_deducted': eff['total_pending_rooms_deducted'],
            'exec_available_rooms': eff['exec_available_rooms'],
            'std_available_rooms': eff['std_available_rooms'],
            'exec_available_beds': eff['exec_available_beds'],
            'std_available_beds': eff['std_available_beds'],
            'pending_breakdown': eff['pending_breakdown'],
            'is_sufficient': is_sufficient,
            'buildings': buildings_list,
            'recommended_periods': recommended_periods,
        })
        resp['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        return resp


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

        # Cek ketersediaan kamar efektif (termasuk pengurangan dari pesanan berstatus Menunggu yang beririsan)
        eff = get_effective_room_availability(
            check_in,
            check_out,
            room_type=room_type,
            capacity_mode=capacity_mode,
        )
        effective_avail_rooms = eff['available_rooms_count']
        needed_rooms_count = max(rooms_requested, len(clean_room_ids))
        if effective_avail_rooms <= 0 or len(clean_room_ids) > effective_avail_rooms:
            recommended = _find_recommended_periods(
                check_in=check_in,
                check_out=check_out,
                room_type=room_type,
                rooms_requested=needed_rooms_count,
                capacity_mode=capacity_mode,
                limit=5,
            )
            if effective_avail_rooms <= 0:
                err_msg = (
                    f"Tidak ada kamar ({room_type}) yang tersedia pada periode "
                    f"{check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')} "
                    f"(sudah terisi atau dicadangkan pemesan sebelumnya). Silakan pilih rekomendasi periode tanggal yang tersedia."
                )
            else:
                err_msg = (
                    f"Jumlah kamar yang dipilih ({len(clean_room_ids)} kamar) melebihi sisa ketersediaan kamar "
                    f"({effective_avail_rooms} kamar tersedia setelah dikurangi pemesan sebelumnya) pada periode "
                    f"{check_in.strftime('%d/%m/%Y')} s.d {check_out.strftime('%d/%m/%Y')}."
                )
            return Response(
                {
                    'error': err_msg,
                    'available_rooms_count': effective_avail_rooms,
                    'recommended_periods': recommended,
                },
                status=status.HTTP_400_BAD_REQUEST
            )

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
                        'available_rooms_count': effective_avail_rooms,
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
                            check_in__lt=check_out,
                            check_out__gt=check_in,
                        ).exclude(status__in=['Batal', 'Selesai', 'Check Out Dipercepat'])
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




class BookingFormPhotoListCreateAPIView(APIView):
    """
    API untuk mengambil daftar foto samping kiri & kanan Form Pemesanan Kamar Asrama (GET)
    dan menambahkan foto baru beserta judul & keterangan oleh Admin (POST).
    """
    authentication_classes = [CsrfExemptSessionAuthentication]
    permission_classes = [AllowAny]

    def get(self, request):
        is_staff = _can_manage_showcase_photos(request.user)
        qs = BookingFormPhoto.objects.all().order_by('position', 'order', 'id')
        if not is_staff:
            qs = qs.filter(is_active=True)

        items = [_serialize_showcase_photo(p) for p in qs]
        return Response({
            'results': items,
            'left_photos': [i for i in items if i['position'] == BookingFormPhoto.POSITION_LEFT],
            'right_photos': [i for i in items if i['position'] == BookingFormPhoto.POSITION_RIGHT],
        })

    def post(self, request):
        if not _can_manage_showcase_photos(request.user):
            return Response(
                {'error': 'Hanya Admin yang berwenang mengelola foto Form Pemesanan Kamar.'},
                status=status.HTTP_403_FORBIDDEN
            )

        title = str(request.data.get('title', '') or '').strip()
        description = str(request.data.get('description', '') or '').strip()
        link_url = str(request.data.get('link_url', '') or '').strip()[:500]
        position = str(request.data.get('position', BookingFormPhoto.POSITION_LEFT) or '').strip().lower()
        if position not in (BookingFormPhoto.POSITION_LEFT, BookingFormPhoto.POSITION_RIGHT):
            position = BookingFormPhoto.POSITION_LEFT

        badge_text = str(request.data.get('badge_text', '') or '').strip()[:60]
        try:
            order = int(request.data.get('order', 0) or 0)
        except (ValueError, TypeError):
            order = 0

        raw_active = request.data.get('is_active', True)
        if isinstance(raw_active, str):
            is_active = raw_active.lower() in ('true', '1', 'yes', 'on')
        else:
            is_active = bool(raw_active)

        photo_file = request.FILES.get('photo')
        if not title:
            return Response({'error': 'Judul foto wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)
        if not photo_file:
            return Response({'error': 'Silakan pilih file foto yang akan diunggah.'}, status=status.HTTP_400_BAD_REQUEST)

        ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
        if ext not in ('jpg', 'jpeg', 'png', 'webp', 'gif'):
            return Response(
                {'error': 'Format file tidak didukung. Gunakan JPG, PNG, atau WEBP.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        if photo_file.size > 25 * 1024 * 1024:
            return Response(
                {'error': 'Ukuran file foto maksimal 25 MB.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        item = BookingFormPhoto.objects.create(
            title=title,
            description=description,
            link_url=link_url,
            photo=photo_file,
            position=position,
            badge_text=badge_text,
            order=order,
            is_active=is_active,
            created_by=request.user,
        )

        all_items = [_serialize_showcase_photo(p) for p in BookingFormPhoto.objects.all().order_by('position', 'order', 'id')]
        pos_label = 'Sisi Kiri' if position == BookingFormPhoto.POSITION_LEFT else 'Sisi Kanan'
        return Response({
            'message': f"Foto '{item.title}' berhasil ditambahkan pada {pos_label} Form Pemesanan Kamar.",
            'item': _serialize_showcase_photo(item),
            'results': all_items,
        }, status=status.HTTP_201_CREATED)


class BookingFormPhotoDetailAPIView(APIView):
    """
    API bagi Admin untuk mengubah (judul, keterangan, posisi kiri/kanan, foto, urutan, status tampil)
    atau menghapus foto pada Form Pemesanan Kamar Asrama.
    """
    authentication_classes = [CsrfExemptSessionAuthentication]
    permission_classes = [AllowAny]

    def post(self, request, pk):
        action = str(request.data.get('action', '') or '').strip().lower()
        if action == 'delete':
            return self.delete(request, pk)
        return self.patch(request, pk)

    def patch(self, request, pk):
        if not _can_manage_showcase_photos(request.user):
            return Response(
                {'error': 'Hanya Admin yang berwenang mengubah foto Form Pemesanan Kamar.'},
                status=status.HTTP_403_FORBIDDEN
            )

        item = get_object_or_404(BookingFormPhoto, pk=pk)

        if 'title' in request.data:
            title = str(request.data.get('title', '') or '').strip()
            if not title:
                return Response({'error': 'Judul foto tidak boleh kosong.'}, status=status.HTTP_400_BAD_REQUEST)
            item.title = title

        if 'link_url' in request.data:
            item.link_url = str(request.data.get('link_url', '') or '').strip()[:500]

        if 'description' in request.data:
            item.description = str(request.data.get('description', '') or '').strip()

        if 'position' in request.data:
            pos = str(request.data.get('position', '') or '').strip().lower()
            if pos in (BookingFormPhoto.POSITION_LEFT, BookingFormPhoto.POSITION_RIGHT):
                item.position = pos

        if 'badge_text' in request.data:
            item.badge_text = str(request.data.get('badge_text', '') or '').strip()[:60]

        if 'order' in request.data:
            try:
                item.order = int(request.data.get('order', 0) or 0)
            except (ValueError, TypeError):
                pass

        if 'is_active' in request.data:
            raw_active = request.data.get('is_active')
            if isinstance(raw_active, str):
                item.is_active = raw_active.lower() in ('true', '1', 'yes', 'on')
            else:
                item.is_active = bool(raw_active)

        photo_file = request.FILES.get('photo')
        if photo_file:
            ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
            if ext not in ('jpg', 'jpeg', 'png', 'webp', 'gif'):
                return Response(
                    {'error': 'Format file tidak didukung. Gunakan JPG, PNG, atau WEBP.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if photo_file.size > 25 * 1024 * 1024:
                return Response(
                    {'error': 'Ukuran file foto maksimal 25 MB.'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            item.photo = photo_file

        item.save()
        all_items = [_serialize_showcase_photo(p) for p in BookingFormPhoto.objects.all().order_by('position', 'order', 'id')]
        return Response({
            'message': f"Data foto '{item.title}' berhasil diperbarui.",
            'item': _serialize_showcase_photo(item),
            'results': all_items,
        })

    def delete(self, request, pk):
        if not _can_manage_showcase_photos(request.user):
            return Response(
                {'error': 'Hanya Admin yang berwenang menghapus foto Form Pemesanan Kamar.'},
                status=status.HTTP_403_FORBIDDEN
            )

        item = get_object_or_404(BookingFormPhoto, pk=pk)
        title = item.title
        item.delete()

        all_items = [_serialize_showcase_photo(p) for p in BookingFormPhoto.objects.all().order_by('position', 'order', 'id')]
        return Response({
            'message': f"Foto '{title}' berhasil dihapus.",
            'results': all_items,
        })


def _format_wa_phone_number(phone):
    """
    Mengubah nomor telepon lokal (08xxx) menjadi format internasional (628xxx) untuk tautan wa.me.
    """
    if not phone or str(phone).strip() == '-':
        return ''
    digits = re.sub(r'[^0-9]', '', str(phone))
    if not digits:
        return ''
    if digits.startswith('0'):
        return '62' + digits[1:]
    if digits.startswith('8'):
        return '62' + digits
    return digits


def _extract_note_tag(note_text, tag_name):
    """
    Mengekstrak nilai tag seperti 'Diklat: ...' atau 'PIC: ...' dari string catatan yang dipisahkan oleh '|' atau baris baru.
    """
    if not note_text:
        return ''
    pattern = rf'(?:^|[|\n])\s*{re.escape(tag_name)}\s*:\s*([^|\n]+)'
    m = re.search(pattern, str(note_text), flags=re.IGNORECASE)
    return m.group(1).strip() if m else ''


def _set_note_tag(note_text, tag_name, new_value):
    """
    Memperbarui atau menambahkan tag 'Tag: Nilai' pada string catatan yang dipisahkan oleh ' | '.
    """
    raw = str(note_text or '').strip()
    parts = [p.strip() for p in raw.split('|') if p.strip()] if raw else []
    tag_prefix_lower = f"{tag_name.lower()}:"
    updated = False
    new_parts = []
    for p in parts:
        if p.lower().startswith(tag_prefix_lower):
            if new_value:
                new_parts.append(f"{tag_name}: {new_value}")
            updated = True
        else:
            new_parts.append(p)
    if not updated and new_value:
        new_parts.append(f"{tag_name}: {new_value}")
    return ' | '.join(new_parts)


def _extract_pic_from_inst(inst_text):
    """
    Mengekstrak nama PIC dari kolom institution reservasi seperti 'UPG (PIC: SUCI)' atau 'PIC: SUCI'.
    """
    if not inst_text:
        return ''
    text = str(inst_text).strip()
    m1 = re.search(r'\(PIC\s*:\s*([^)]+)\)', text, flags=re.IGNORECASE)
    if m1:
        return m1.group(1).strip()
    m2 = re.match(r'^PIC\s*:\s*(.+)$', text, flags=re.IGNORECASE)
    if m2:
        return m2.group(1).strip()
    return ''


def _clean_inst_without_pic(inst_text):
    """
    Membersihkan teks '(PIC: ...)' dari nama instansi peserta agar tampilan instansi lebih rapi.
    """
    if not inst_text:
        return '-'
    cleaned = re.sub(r'\s*\(PIC\s*:\s*[^)]+\)', '', str(inst_text), flags=re.IGNORECASE).strip()
    if re.match(r'^PIC\s*:\s*.+$', cleaned, flags=re.IGNORECASE):
        return '-'
    return cleaned or '-'


def get_current_trainings_data(selected_date=None, status_filter='running', search_q='', user=None):
    """
    Mengumpulkan dan menggabungkan seluruh data Diklat (Pelatihan / Rombongan) di Asrama SADEWA
    dari:
    1. Request Kuota Kamar Diklat / Training Officer (TOAssignment)
    2. Pemesanan Rombongan / Check-In Massal (BookingRequest)
    3. Reservasi Kamar yang mencantumkan Nama Diklat (Reservation)

    Mengembalikan informasi lengkap untuk setiap diklat:
    - Nama Diklat (training_name)
    - Jumlah Peserta (participants_count, male_count, female_count, bed_capacity, rooms_count)
    - PIC / Penanggung Jawab (pic_name, pic_phone, pic_wa, pic_role, pic_photo_url)
    - Periode Pelaksanaan (check_in, check_out, duration_days, remaining_days)
    - Gedung & Nomor Kamar yang digunakan
    - Daftar Peserta lengkap
    """
    if selected_date is None:
        selected_date = timezone.localdate()

    all_rsvs = list(
        Reservation.objects.select_related(
            'room', 'bed', 'room__building', 'booking_request', 'booking_request__created_by'
        )
        .exclude(status=BookingRequest.STATUS_BATAL)
        .filter(Q(room__isnull=True) | Q(room__building__visible=True))
        .order_by('room__building__order', 'room__building__name', 'room__number', 'bed__code', 'id')
    )

    rsvs_by_to_id = {}
    rsvs_by_room_id = {}
    rsvs_by_bk_id = {}
    for rsv in all_rsvs:
        if rsv.to_assignment_id:
            rsvs_by_to_id.setdefault(rsv.to_assignment_id, []).append(rsv)
        if rsv.room_id:
            rsvs_by_room_id.setdefault(rsv.room_id, []).append(rsv)
        if rsv.booking_request_id:
            rsvs_by_bk_id.setdefault(rsv.booking_request_id, []).append(rsv)

    consumed_rsv_ids = set()
    all_trainings = []

    is_staff = bool(
        user and getattr(user, 'is_authenticated', False) and (
            user.is_superuser
            or str(getattr(user, 'role', '')).lower() in ('admin', 'petugas', 'upu')
            or can_do(user, 'tbl_current_trainings', 'edit')
            or can_do(user, 'tbl_to_quota', 'edit')
        )
    )

    # =========================================================================
    # 1. SUMBER 1: KUOTA KAMAR DIKLAT - TRAINING OFFICER (TOAssignment)
    # =========================================================================
    to_qs = (
        TOAssignment.objects.select_related('to_user', 'confirmed_by')
        .prefetch_related('rooms', 'rooms__building')
        .exclude(status=TOAssignment.STATUS_BATAL)
        .order_by('-check_in', '-id')
    )

    for to_req in to_qs:
        allocated_rooms = [
            rm for rm in to_req.rooms.all()
            if getattr(rm.building, 'visible', True)
        ]
        allocated_rooms.sort(key=lambda r: (getattr(r.building, 'order', 0), getattr(r.building, 'name', ''), r.number))
        allocated_room_ids = {rm.id for rm in allocated_rooms}

        linked_rsvs_dict = {}
        for rsv in rsvs_by_to_id.get(to_req.id, []):
            linked_rsvs_dict[rsv.id] = rsv
        for rm_id in allocated_room_ids:
            for rsv in rsvs_by_room_id.get(rm_id, []):
                if rsv.id not in linked_rsvs_dict and not rsv.to_assignment_id:
                    if rsv.check_in < to_req.check_out and rsv.check_out > to_req.check_in:
                        linked_rsvs_dict[rsv.id] = rsv

        linked_rsvs = list(linked_rsvs_dict.values())
        for rsv in linked_rsvs:
            consumed_rsv_ids.add(rsv.id)

        raw_to_training_name = (to_req.training_name or '').strip()
        explicit_training_name = '' if raw_to_training_name in ('', '-', '--', '—') else raw_to_training_name
        has_training_name = bool(explicit_training_name)
        training_name = explicit_training_name or f"Diklat {to_req.code}"

        # Informasi PIC (Training Officer atau custom PIC di catatan)
        custom_pic = _extract_note_tag(to_req.note, 'PIC')
        custom_pic_wa = _extract_note_tag(to_req.note, 'WA PIC')
        to_user = to_req.to_user
        default_to_name = (to_user.full_name or to_user.username or '-').strip() if to_user else '-'
        pic_name = custom_pic or default_to_name
        pic_username = to_user.username if to_user else ''
        raw_phone = custom_pic_wa or (getattr(to_user, 'phone_wa', '') or '').strip()
        pic_phone = '' if raw_phone == '-' else raw_phone
        pic_wa = _format_wa_phone_number(pic_phone)
        pic_role = 'Training Officer (TO)'
        pic_photo_url = ''
        if to_user and getattr(to_user, 'profile_photo', None):
            try:
                if bool(to_user.profile_photo):
                    pic_photo_url = to_user.profile_photo.url
            except Exception:
                pic_photo_url = ''

        # Kamar & Gedung
        rsv_rooms = {rsv.room for rsv in linked_rsvs if rsv.room}
        combined_rooms_map = {rm.id: rm for rm in allocated_rooms}
        for rm in rsv_rooms:
            if rm.id not in combined_rooms_map:
                combined_rooms_map[rm.id] = rm
        combined_rooms = sorted(
            combined_rooms_map.values(),
            key=lambda r: (getattr(r.building, 'order', 0), getattr(r.building, 'name', ''), r.number)
        )
        buildings_set = []
        seen_bldgs = set()
        for rm in combined_rooms:
            b_name = rm.building.name if rm.building else ''
            if b_name and b_name not in seen_bldgs:
                seen_bldgs.add(b_name)
                buildings_set.append(b_name)

        rooms_count = len(combined_rooms) if combined_rooms else (to_req.rooms_requested or 0)
        is_single = (to_req.fill_mode == 'Single Room')
        if combined_rooms:
            bed_capacity = sum((1 if (is_single or rm.single_bed_only) else 2) for rm in combined_rooms)
        else:
            bed_capacity = (to_req.rooms_requested or 0) * (1 if is_single else 2)

        participants_list = []
        male_count = 0
        female_count = 0
        for rsv in linked_rsvs:
            if rsv.gender == 'Laki-laki':
                male_count += 1
            elif rsv.gender == 'Perempuan':
                female_count += 1
            participants_list.append({
                'rsv_id': rsv.id,
                'rsv_code': rsv.code,
                'guest_name': rsv.guest_name,
                'gender': rsv.gender or '-',
                'institution': _clean_inst_without_pic(rsv.institution),
                'guest_wa': rsv.guest_wa if (rsv.guest_wa and rsv.guest_wa != '-') else '-',
                'room_key': rsv.room.key if rsv.room else '-',
                'room_number': rsv.room.number if rsv.room else '-',
                'building_name': rsv.room.building.name if (rsv.room and rsv.room.building) else '-',
                'bed_code': rsv.bed.code if rsv.bed else '-',
                'status': rsv.status,
            })

        participants_count = len(participants_list)

        # Evaluasi status berjalan terhadap selected_date
        is_active_status = to_req.status in (TOAssignment.STATUS_KONFIRMASI, TOAssignment.STATUS_MENUNGGU)
        if is_active_status and (to_req.check_in <= selected_date <= to_req.check_out):
            running_state = 'running'
            running_label = 'Sedang Berjalan'
        elif is_active_status and (to_req.check_in > selected_date):
            running_state = 'upcoming'
            running_label = 'Akan Datang'
        else:
            running_state = 'completed'
            running_label = 'Selesai'

        duration_days = max(1, (to_req.check_out - to_req.check_in).days)
        remaining_days = max(0, (to_req.check_out - selected_date).days) if running_state == 'running' else 0
        can_edit_item = bool(is_staff or (user and getattr(user, 'is_authenticated', False) and to_req.to_user_id == user.id))

        all_trainings.append({
            'uid': f"TO-{to_req.id}",
            'item_id': to_req.id,
            'source_type': 'TO',
            'source_label': 'Kuota Diklat (TO)',
            'code': to_req.code or f"TO-{to_req.id}",
            'training_name': training_name,
            'has_training_name': has_training_name,
            'pic_name': pic_name,
            'pic_username': pic_username,
            'pic_phone': pic_phone,
            'pic_wa': pic_wa,
            'pic_role': pic_role,
            'pic_photo_url': pic_photo_url,
            'participants_count': participants_count,
            'male_count': male_count,
            'female_count': female_count,
            'bed_capacity': bed_capacity,
            'rooms_count': rooms_count,
            'rooms_requested': to_req.rooms_requested or rooms_count,
            'room_type': to_req.get_room_type_preference_display() if hasattr(to_req, 'get_room_type_preference_display') else to_req.room_type_preference,
            'fill_mode': to_req.fill_mode,
            'buildings_list': buildings_set,
            'buildings_str': ', '.join(buildings_set) if buildings_set else '-',
            'room_keys': [rm.key for rm in combined_rooms],
            'room_keys_str': ', '.join(rm.key for rm in combined_rooms) if combined_rooms else '-',
            'check_in': to_req.check_in,
            'check_out': to_req.check_out,
            'check_in_str': to_req.check_in.strftime('%d/%m/%Y'),
            'check_out_str': to_req.check_out.strftime('%d/%m/%Y'),
            'duration_days': duration_days,
            'remaining_days': remaining_days,
            'status': to_req.status,
            'running_state': running_state,
            'running_label': running_label,
            'share_token': to_req.share_token,
            'share_path': f"/diklat/{to_req.share_token}/" if to_req.share_token else '',
            'export_excel_url': f"/diklat/export/?item_id={to_req.id}&format=excel",
            'export_pdf_url': f"/diklat/export/?item_id={to_req.id}&format=pdf",
            'participants': participants_list,
            'participants_json': json.dumps(participants_list),
            'can_edit': can_edit_item,
        })

    # =========================================================================
    # 2. SUMBER 2: CHECK IN MASSAL / PEMESANAN ROMBONGAN DIKLAT (BookingRequest)
    # =========================================================================
    bk_qs = (
        BookingRequest.objects.select_related('created_by')
        .exclude(status=BookingRequest.STATUS_BATAL)
        .order_by('-check_in', '-id')
    )

    for bk in bk_qs:
        bk_rsvs = [r for r in rsvs_by_bk_id.get(bk.id, []) if r.id not in consumed_rsv_ids]
        raw_note_diklat = (_extract_note_tag(bk.note, 'Diklat') or '').strip()
        note_diklat = '' if raw_note_diklat in ('', '-', '--', '—') else raw_note_diklat
        rsv_training = next(
            (
                (r.training_name or '').strip()
                for r in bk_rsvs
                if (r.training_name or '').strip() not in ('', '-', '--', '—')
            ),
            ''
        )

        is_diklat_booking = (
            bk.source == 'CheckIn_Massal'
            or bool(note_diklat)
            or bool(rsv_training)
        )
        if not is_diklat_booking:
            continue

        for rsv in bk_rsvs:
            consumed_rsv_ids.add(rsv.id)

        inst_addr = (bk.institution_address or '').strip()
        if inst_addr == '-':
            inst_addr = ''
        explicit_bk_training_name = rsv_training or note_diklat
        has_training_name = bool(explicit_bk_training_name)
        training_name = explicit_bk_training_name or inst_addr or bk.requester_name or f"Diklat {bk.code}"

        note_pic = _extract_note_tag(bk.note, 'PIC')
        inst_pic = next((_extract_pic_from_inst(r.institution) for r in bk_rsvs if _extract_pic_from_inst(r.institution)), '')
        pic_name = note_pic or inst_pic or (bk.requester_name or '').strip()
        if not pic_name and bk.created_by:
            pic_name = (bk.created_by.full_name or bk.created_by.username or '-').strip()
        pic_name = pic_name or '-'

        raw_phone = (bk.requester_wa or '').strip()
        if raw_phone in ('', '-'):
            raw_phone = next(((r.guest_wa or '').strip() for r in bk_rsvs if (r.guest_wa or '').strip() not in ('', '-')), '')
        if raw_phone in ('', '-') and bk.created_by:
            raw_phone = (getattr(bk.created_by, 'phone_wa', '') or '').strip()
        pic_phone = '' if raw_phone == '-' else raw_phone
        pic_wa = _format_wa_phone_number(pic_phone)
        pic_role = 'PIC Check-In Massal' if bk.source == 'CheckIn_Massal' else 'PIC Rombongan'
        pic_photo_url = ''
        if bk.created_by and getattr(bk.created_by, 'profile_photo', None):
            try:
                if bool(bk.created_by.profile_photo):
                    pic_photo_url = bk.created_by.profile_photo.url
            except Exception:
                pic_photo_url = ''

        unique_rooms_map = {}
        for rsv in bk_rsvs:
            if rsv.room and rsv.room_id not in unique_rooms_map:
                unique_rooms_map[rsv.room_id] = rsv.room
        combined_rooms = sorted(
            unique_rooms_map.values(),
            key=lambda r: (getattr(r.building, 'order', 0), getattr(r.building, 'name', ''), r.number)
        )
        buildings_set = []
        seen_bldgs = set()
        for rm in combined_rooms:
            b_name = rm.building.name if rm.building else ''
            if b_name and b_name not in seen_bldgs:
                seen_bldgs.add(b_name)
                buildings_set.append(b_name)

        rooms_count = len(combined_rooms) if combined_rooms else (bk.rooms_requested or 0)

        participants_list = []
        male_count = 0
        female_count = 0
        for rsv in bk_rsvs:
            if rsv.gender == 'Laki-laki':
                male_count += 1
            elif rsv.gender == 'Perempuan':
                female_count += 1
            participants_list.append({
                'rsv_id': rsv.id,
                'rsv_code': rsv.code,
                'guest_name': rsv.guest_name,
                'gender': rsv.gender or '-',
                'institution': _clean_inst_without_pic(rsv.institution),
                'guest_wa': rsv.guest_wa if (rsv.guest_wa and rsv.guest_wa != '-') else '-',
                'room_key': rsv.room.key if rsv.room else '-',
                'room_number': rsv.room.number if rsv.room else '-',
                'building_name': rsv.room.building.name if (rsv.room and rsv.room.building) else '-',
                'bed_code': rsv.bed.code if rsv.bed else '-',
                'status': rsv.status,
            })

        participants_count = len(participants_list)
        cap_mode = _extract_note_tag(bk.note, 'Kapasitas') or 'Sharing Room'
        bed_capacity = max(participants_count, rooms_count * (1 if cap_mode == 'Single Room' else 2))

        has_active_rsv = any(r.status == BookingRequest.STATUS_KONFIRMASI for r in bk_rsvs) if bk_rsvs else (bk.status in (BookingRequest.STATUS_KONFIRMASI, BookingRequest.STATUS_MENUNGGU))
        is_active_status = bk.status in (BookingRequest.STATUS_KONFIRMASI, BookingRequest.STATUS_MENUNGGU) and has_active_rsv

        if is_active_status and (bk.check_in <= selected_date <= bk.check_out):
            running_state = 'running'
            running_label = 'Sedang Berjalan'
        elif is_active_status and (bk.check_in > selected_date):
            running_state = 'upcoming'
            running_label = 'Akan Datang'
        else:
            running_state = 'completed'
            running_label = 'Selesai'

        duration_days = max(1, (bk.check_out - bk.check_in).days)
        remaining_days = max(0, (bk.check_out - selected_date).days) if running_state == 'running' else 0
        rsv_ids_csv = ','.join(str(r['rsv_id']) for r in participants_list)

        all_trainings.append({
            'uid': f"BK-{bk.id}",
            'item_id': bk.id,
            'source_type': 'Booking',
            'source_label': 'Check-In Massal' if bk.source == 'CheckIn_Massal' else 'Pemesanan Diklat',
            'code': bk.code,
            'training_name': training_name,
            'has_training_name': has_training_name,
            'pic_name': pic_name,
            'pic_username': bk.created_by.username if bk.created_by else '',
            'pic_phone': pic_phone,
            'pic_wa': pic_wa,
            'pic_role': pic_role,
            'pic_photo_url': pic_photo_url,
            'participants_count': participants_count,
            'male_count': male_count,
            'female_count': female_count,
            'bed_capacity': bed_capacity,
            'rooms_count': rooms_count,
            'rooms_requested': bk.rooms_requested or rooms_count,
            'room_type': bk.room_type_preference,
            'fill_mode': cap_mode,
            'buildings_list': buildings_set,
            'buildings_str': ', '.join(buildings_set) if buildings_set else '-',
            'room_keys': [rm.key for rm in combined_rooms],
            'room_keys_str': ', '.join(rm.key for rm in combined_rooms) if combined_rooms else '-',
            'check_in': bk.check_in,
            'check_out': bk.check_out,
            'check_in_str': bk.check_in.strftime('%d/%m/%Y'),
            'check_out_str': bk.check_out.strftime('%d/%m/%Y'),
            'duration_days': duration_days,
            'remaining_days': remaining_days,
            'status': bk.status if has_active_rsv else 'Selesai',
            'running_state': running_state,
            'running_label': running_label,
            'share_token': '',
            'share_path': '',
            'export_excel_url': f"/pemesanan/reservasi/export/?selected_ids={rsv_ids_csv}&format=excel&title={training_name}" if rsv_ids_csv else '',
            'export_pdf_url': f"/pemesanan/reservasi/export/?selected_ids={rsv_ids_csv}&format=pdf&title={training_name}" if rsv_ids_csv else '',
            'participants': participants_list,
            'participants_json': json.dumps(participants_list),
            'can_edit': is_staff,
        })

    # =========================================================================
    # 3. SUMBER 3: RESERVASI MANDIRI YANG MEMILIKI NAMA DIKLAT (Reservation)
    # =========================================================================
    standalone_groups = {}
    for rsv in all_rsvs:
        if rsv.id in consumed_rsv_ids:
            continue
        t_name = (rsv.training_name or '').strip()
        if t_name in ('', '-', '--', '—'):
            continue
        norm_key = t_name.lower()
        standalone_groups.setdefault(norm_key, []).append(rsv)

    for norm_key, group_rsvs in standalone_groups.items():
        first_rsv = group_rsvs[0]
        training_name = first_rsv.training_name.strip()

        inst_pic = next((_extract_pic_from_inst(r.institution) for r in group_rsvs if _extract_pic_from_inst(r.institution)), '')
        bk_requester = next(((r.booking_request.requester_name or '').strip() for r in group_rsvs if r.booking_request and (r.booking_request.requester_name or '').strip()), '')
        first_inst = next((_clean_inst_without_pic(r.institution) for r in group_rsvs if _clean_inst_without_pic(r.institution) != '-'), '')
        pic_name = inst_pic or bk_requester or first_inst or first_rsv.guest_name or '-'

        raw_phone = next(((r.booking_request.requester_wa or '').strip() for r in group_rsvs if r.booking_request and (r.booking_request.requester_wa or '').strip() not in ('', '-')), '')
        if not raw_phone:
            raw_phone = next(((r.guest_wa or '').strip() for r in group_rsvs if (r.guest_wa or '').strip() not in ('', '-')), '')
        pic_phone = '' if raw_phone == '-' else raw_phone
        pic_wa = _format_wa_phone_number(pic_phone)

        unique_rooms_map = {}
        for rsv in group_rsvs:
            if rsv.room and rsv.room_id not in unique_rooms_map:
                unique_rooms_map[rsv.room_id] = rsv.room
        combined_rooms = sorted(
            unique_rooms_map.values(),
            key=lambda r: (getattr(r.building, 'order', 0), getattr(r.building, 'name', ''), r.number)
        )
        buildings_set = []
        seen_bldgs = set()
        for rm in combined_rooms:
            b_name = rm.building.name if rm.building else ''
            if b_name and b_name not in seen_bldgs:
                seen_bldgs.add(b_name)
                buildings_set.append(b_name)

        rooms_count = len(combined_rooms) or 1
        min_ci = min(r.check_in for r in group_rsvs)
        max_co = max(r.check_out for r in group_rsvs)

        participants_list = []
        male_count = 0
        female_count = 0
        for rsv in group_rsvs:
            if rsv.gender == 'Laki-laki':
                male_count += 1
            elif rsv.gender == 'Perempuan':
                female_count += 1
            participants_list.append({
                'rsv_id': rsv.id,
                'rsv_code': rsv.code,
                'guest_name': rsv.guest_name,
                'gender': rsv.gender or '-',
                'institution': _clean_inst_without_pic(rsv.institution),
                'guest_wa': rsv.guest_wa if (rsv.guest_wa and rsv.guest_wa != '-') else '-',
                'room_key': rsv.room.key if rsv.room else '-',
                'room_number': rsv.room.number if rsv.room else '-',
                'building_name': rsv.room.building.name if (rsv.room and rsv.room.building) else '-',
                'bed_code': rsv.bed.code if rsv.bed else '-',
                'status': rsv.status,
            })

        participants_count = len(participants_list)
        has_running = any(r.status == BookingRequest.STATUS_KONFIRMASI and (r.check_in <= selected_date <= r.check_out) for r in group_rsvs)
        has_upcoming = any(r.status == BookingRequest.STATUS_KONFIRMASI and (r.check_in > selected_date) for r in group_rsvs)

        if has_running:
            running_state = 'running'
            running_label = 'Sedang Berjalan'
            status_val = BookingRequest.STATUS_KONFIRMASI
        elif has_upcoming:
            running_state = 'upcoming'
            running_label = 'Akan Datang'
            status_val = BookingRequest.STATUS_KONFIRMASI
        else:
            running_state = 'completed'
            running_label = 'Selesai'
            status_val = 'Selesai'

        duration_days = max(1, (max_co - min_ci).days)
        remaining_days = max(0, (max_co - selected_date).days) if running_state == 'running' else 0
        rsv_ids_csv = ','.join(str(r['rsv_id']) for r in participants_list)

        all_trainings.append({
            'uid': f"RSV-{first_rsv.id}",
            'item_id': first_rsv.id,
            'rsv_ids_csv': rsv_ids_csv,
            'source_type': 'Reservasi',
            'source_label': 'Reservasi Diklat',
            'code': first_rsv.code,
            'training_name': training_name,
            'has_training_name': bool(training_name and training_name not in ('-', '--', '—')),
            'pic_name': pic_name,
            'pic_username': '',
            'pic_phone': pic_phone,
            'pic_wa': pic_wa,
            'pic_role': 'Koordinator / PIC',
            'pic_photo_url': '',
            'participants_count': participants_count,
            'male_count': male_count,
            'female_count': female_count,
            'bed_capacity': max(participants_count, rooms_count * 2),
            'rooms_count': rooms_count,
            'rooms_requested': rooms_count,
            'room_type': first_rsv.room_type,
            'fill_mode': 'Sharing Room',
            'buildings_list': buildings_set,
            'buildings_str': ', '.join(buildings_set) if buildings_set else '-',
            'room_keys': [rm.key for rm in combined_rooms],
            'room_keys_str': ', '.join(rm.key for rm in combined_rooms) if combined_rooms else '-',
            'check_in': min_ci,
            'check_out': max_co,
            'check_in_str': min_ci.strftime('%d/%m/%Y'),
            'check_out_str': max_co.strftime('%d/%m/%Y'),
            'duration_days': duration_days,
            'remaining_days': remaining_days,
            'status': status_val,
            'running_state': running_state,
            'running_label': running_label,
            'share_token': '',
            'share_path': '',
            'export_excel_url': f"/pemesanan/reservasi/export/?selected_ids={rsv_ids_csv}&format=excel&title={training_name}" if rsv_ids_csv else '',
            'export_pdf_url': f"/pemesanan/reservasi/export/?selected_ids={rsv_ids_csv}&format=pdf&title={training_name}" if rsv_ids_csv else '',
            'participants': participants_list,
            'participants_json': json.dumps(participants_list),
            'can_edit': is_staff,
        })

    # Urutkan: Sedang Berjalan (0), Akan Datang (1), Selesai (2), lalu berdasarkan jumlah peserta & tanggal check-in
    state_order = {'running': 0, 'upcoming': 1, 'completed': 2}
    all_trainings.sort(
        key=lambda x: (
            state_order.get(x['running_state'], 9),
            -x['participants_count'],
            -x['check_in'].toordinal() if x.get('check_in') else 0,
        )
    )

    running_items = [t for t in all_trainings if t['running_state'] == 'running']
    upcoming_items = [t for t in all_trainings if t['running_state'] == 'upcoming']
    completed_items = [t for t in all_trainings if t['running_state'] == 'completed']

    summary = {
        'running_count': len(running_items),
        'upcoming_count': len(upcoming_items),
        'completed_count': len(completed_items),
        'total_count': len(all_trainings),
        'running_participants_total': sum(t['participants_count'] for t in running_items),
        'running_male_total': sum(t['male_count'] for t in running_items),
        'running_female_total': sum(t['female_count'] for t in running_items),
        'running_rooms_total': sum(t['rooms_count'] for t in running_items),
        'running_pics_count': len({t['pic_name'].lower() for t in running_items if t['pic_name'] and t['pic_name'] != '-'}),
    }

    # Filter berdasarkan status_filter
    norm_status = (status_filter or 'running').strip().lower()
    if norm_status == 'running':
        filtered = list(running_items)
    elif norm_status == 'upcoming':
        filtered = list(upcoming_items)
    elif norm_status == 'completed':
        filtered = list(completed_items)
    else:
        filtered = list(all_trainings)

    # Filter berdasarkan pencarian teks (Nama Diklat, PIC, Kode, Gedung, Kamar)
    q_clean = (search_q or '').strip().lower()
    if q_clean:
        filtered = [
            t for t in filtered
            if q_clean in t['training_name'].lower()
            or q_clean in t['pic_name'].lower()
            or q_clean in t['pic_phone'].lower()
            or q_clean in t['code'].lower()
            or q_clean in t['buildings_str'].lower()
            or q_clean in t['room_keys_str'].lower()
        ]

    return {
        'trainings': filtered,
        'running_trainings': running_items,
        'all_trainings': all_trainings,
        'summary': summary,
    }


@login_required
def current_trainings_view(request):
    """
    Halaman Menubar 'Diklat Saat Ini' (/pemesanan/diklat-saat-ini/):
    Menampilkan informasi lengkap mengenai:
    - Nama-nama diklat yang sedang berjalan
    - Jumlah peserta masing-masing diklat (beserta rincian Laki-laki/Perempuan, kamar, dan daftar peserta)
    - Informasi PIC / Penanggung Jawab (beserta nomor WhatsApp / telepon)
    """
    if not (
        request.user.is_superuser
        or str(getattr(request.user, 'role', '')).lower() == 'admin'
        or can_view(request.user, 'current_trainings')
    ):
        messages.error(request, 'Anda tidak memiliki hak akses untuk membuka menu Diklat Saat Ini.')
        return redirect('dashboard')

    process_auto_checkin_checkout()

    if request.method == 'POST' and request.POST.get('action') == 'update_training_info':
        source_type = (request.POST.get('source_type') or '').strip()
        item_id_raw = (request.POST.get('item_id') or '').strip()
        new_training_name = (request.POST.get('training_name') or '').strip()
        new_pic_name = (request.POST.get('pic_name') or '').strip()
        new_pic_phone = (request.POST.get('pic_phone') or '').strip()
        rsv_ids_csv = (request.POST.get('rsv_ids_csv') or '').strip()

        is_staff_allowed = bool(
            request.user.is_superuser
            or str(getattr(request.user, 'role', '')).lower() in ('admin', 'petugas', 'upu')
            or can_do(request.user, 'tbl_current_trainings', 'edit')
            or can_do(request.user, 'tbl_to_quota', 'edit')
        )

        if not new_training_name:
            messages.error(request, 'Nama Diklat tidak boleh kosong.')
            return redirect(request.get_full_path())

        if source_type == 'TO' and item_id_raw.isdigit():
            to_req = TOAssignment.objects.select_related('to_user').filter(pk=int(item_id_raw)).first()
            if to_req and (is_staff_allowed or to_req.to_user_id == request.user.id):
                with transaction.atomic():
                    to_req.training_name = new_training_name
                    if new_pic_name:
                        default_to_name = (to_req.to_user.full_name or to_req.to_user.username or '').strip() if to_req.to_user else ''
                        if new_pic_name != default_to_name:
                            to_req.note = _set_note_tag(to_req.note, 'PIC', new_pic_name)
                        else:
                            to_req.note = _set_note_tag(to_req.note, 'PIC', '')
                    if new_pic_phone and to_req.to_user:
                        to_req.to_user.phone_wa = new_pic_phone
                        to_req.to_user.save(update_fields=['phone_wa'])
                    to_req.save()
                    to_req.reservations.all().update(training_name=new_training_name)
                ChangeStamp.bump('sync')
                messages.success(request, f"Informasi Diklat '{new_training_name}' & PIC berhasil diperbarui.")
            else:
                messages.error(request, 'Anda tidak memiliki izin untuk mengubah data diklat ini.')

        elif source_type == 'Booking' and item_id_raw.isdigit() and is_staff_allowed:
            bk = BookingRequest.objects.filter(pk=int(item_id_raw)).first()
            if bk:
                with transaction.atomic():
                    if bk.source == 'CheckIn_Massal':
                        bk.institution_address = new_training_name
                    if new_pic_name:
                        bk.requester_name = new_pic_name
                        bk.note = _set_note_tag(bk.note, 'PIC', new_pic_name)
                    if new_pic_phone:
                        bk.requester_wa = new_pic_phone
                    bk.note = _set_note_tag(bk.note, 'Diklat', new_training_name)
                    bk.save()
                    bk.reservations.all().update(training_name=new_training_name)
                ChangeStamp.bump('sync')
                messages.success(request, f"Informasi Diklat '{new_training_name}' & PIC berhasil diperbarui.")

        elif source_type == 'Reservasi' and is_staff_allowed:
            ids = [int(x) for x in rsv_ids_csv.split(',') if x.strip().isdigit()]
            if not ids and item_id_raw.isdigit():
                ids = [int(item_id_raw)]
            if ids:
                with transaction.atomic():
                    rsv_qs = Reservation.objects.filter(id__in=ids)
                    rsv_qs.update(training_name=new_training_name)
                    if new_pic_name:
                        for r in rsv_qs:
                            base_inst = _clean_inst_without_pic(r.institution)
                            r.institution = f"{base_inst} (PIC: {new_pic_name})" if base_inst != '-' else f"PIC: {new_pic_name}"
                            if new_pic_phone:
                                r.guest_wa = new_pic_phone
                            r.save(update_fields=['institution', 'guest_wa'])
                ChangeStamp.bump('sync')
                messages.success(request, f"Informasi Diklat '{new_training_name}' & PIC berhasil diperbarui.")
        else:
            messages.error(request, 'Anda tidak memiliki izin untuk mengubah data diklat ini.')

        return redirect(request.get_full_path())

    today = timezone.localdate()
    date_str = (request.GET.get('date') or '').strip()
    selected_date = today
    if date_str:
        try:
            selected_date = date.fromisoformat(date_str)
        except ValueError:
            selected_date = today

    status_filter = (request.GET.get('status') or 'running').strip().lower()
    if status_filter not in ('running', 'upcoming', 'completed', 'all'):
        status_filter = 'running'

    search_q = (request.GET.get('q') or '').strip()

    data = get_current_trainings_data(
        selected_date=selected_date,
        status_filter=status_filter,
        search_q=search_q,
        user=request.user,
    )

    can_view_table = bool(
        request.user.is_superuser
        or str(getattr(request.user, 'role', '')).lower() == 'admin'
        or can_view(request.user, 'tbl_current_trainings')
    )

    return render(request, 'bookings/current_trainings.html', {
        'trainings': data['trainings'],
        'running_trainings': data['running_trainings'],
        'summary': data['summary'],
        'today': today,
        'selected_date': selected_date,
        'is_today': selected_date == today,
        'status_filter': status_filter,
        'search_q': search_q,
        'can_view_table': can_view_table,
    })

