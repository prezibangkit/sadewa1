import os
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse
from django.utils import timezone
from django.db.models import Q
from decimal import Decimal, InvalidOperation
from datetime import datetime
from .models import RoomTariff, InvoiceMeta, InvoiceDocument, InvoiceSetting
from .export_utils import (
    generate_rent_recap_excel,
    generate_rent_recap_pdf,
    format_room_bed_from_rsv,
    clean_filename
)
from bookings.models import Reservation
from access.permissions import can_view, can_do
from display.models import ChangeStamp


def _parse_decimal(val, default=Decimal('0')):
    if val is None or val == '':
        return default
    try:
        cleaned = str(val).replace('.', '').replace(',', '').strip() if isinstance(val, str) and '.' in str(val) and not str(val).replace('.', '', 1).isdigit() else str(val).strip()
        return max(Decimal('0'), Decimal(cleaned))
    except (InvalidOperation, ValueError, TypeError):
        return default


class TariffAPIView(APIView):
    """
    Mengambil dan mengubah tarif sewa kamar (F-PK-6, B9).
    Hanya Admin yang boleh mengubah tarif.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        tariff = RoomTariff.objects.filter(is_active=True).first()
        if not tariff:
            tariff = RoomTariff.objects.create()
        return Response({
            'executive': float(tariff.executive),
            'standard': float(tariff.standard),
            'extra_bed': float(tariff.extra_bed),
            'effective_from': tariff.effective_from,
        })

    def put(self, request):
        if not (request.user.is_superuser or request.user.role in ('Admin', 'Keuangan') or can_do(request.user, 'tariffs', 'edit')):
            return Response({'error': 'Hanya Admin yang dapat mengubah tarif sewa.'}, status=status.HTTP_403_FORBIDDEN)

        exec_rate = request.data.get('executive')
        std_rate = request.data.get('standard')
        extra_rate = request.data.get('extra_bed')

        tariff = RoomTariff.objects.create(
            executive=exec_rate or 350000,
            standard=std_rate or 250000,
            extra_bed=extra_rate or 100000,
            is_active=True
        )
        return Response({
            'message': 'Tarif baru berhasil disimpan.',
            'executive': float(tariff.executive),
            'standard': float(tariff.standard),
            'extra_bed': float(tariff.extra_bed),
        })


class InvoiceMetaAPIView(APIView):
    """
    Update metadata invoice (deposit, extra bed, biaya admin, status lunas) (F-IV-1, F-IV-2).
    Dapat diakses oleh Admin dan Petugas (serta role dengan izin edit invoice).
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not (
            request.user.is_superuser
            or getattr(request.user, 'role', '') in ('Admin', 'Petugas', 'UPU', 'Keuangan')
            or can_do(request.user, 'tbl_invoices', 'edit')
        ):
            return Response({'error': 'Anda tidak memiliki hak akses untuk mengubah rincian tagihan invoice.'}, status=status.HTTP_403_FORBIDDEN)

        invoice = get_object_or_404(InvoiceMeta.objects.select_related('reservation'), pk=pk)

        deposit = request.data.get('deposit')
        admin_fee = request.data.get('admin_fee')
        paid_status = request.data.get('paid_status')
        notes = request.data.get('notes')
        extra_bed_count = request.data.get('extra_bed_count')
        extra_bed_price = request.data.get('extra_bed_price')

        if deposit is not None:
            invoice.deposit = _parse_decimal(deposit)
        if admin_fee is not None:
            invoice.admin_fee = _parse_decimal(admin_fee)
        if extra_bed_price is not None and str(extra_bed_price).strip() != '':
            invoice.extra_bed_price = _parse_decimal(extra_bed_price)
        if extra_bed_count is not None:
            try:
                invoice.extra_bed_count = max(0, int(extra_bed_count or 0))
            except (ValueError, TypeError):
                invoice.extra_bed_count = 0
            if invoice.extra_bed_count > 0 and invoice.extra_bed_price <= 0:
                tariff = RoomTariff.objects.filter(is_active=True).first()
                invoice.extra_bed_price = tariff.extra_bed if tariff else Decimal('100000')
            if invoice.reservation_id:
                has_extra = invoice.extra_bed_count > 0
                if invoice.reservation.extra_bed != has_extra:
                    invoice.reservation.extra_bed = has_extra
                    invoice.reservation.save(update_fields=['extra_bed'])

        if paid_status is not None and paid_status in dict(InvoiceMeta.PAID_CHOICES):
            invoice.paid_status = paid_status
            if paid_status == InvoiceMeta.PAID_LUNAS and not invoice.paid_at:
                invoice.paid_at = timezone.now()
            elif paid_status == InvoiceMeta.PAID_BELUM:
                invoice.paid_at = None
        if notes is not None:
            invoice.notes = str(notes)

        invoice.save()
        ChangeStamp.bump('analytics')
        return Response({
            'message': 'Rincian tagihan & invoice berhasil diperbarui.',
            'room_total': float(invoice.room_total),
            'extra_bed_count': invoice.extra_bed_count,
            'extra_bed_price': float(invoice.extra_bed_price),
            'extra_bed_total': float(invoice.extra_bed_total),
            'subtotal': float(invoice.subtotal),
            'admin_fee': float(invoice.admin_fee),
            'deposit': float(invoice.deposit),
            'total_due': float(invoice.total_due),
            'status': invoice.paid_status,
        })


class InvoiceSettingAPIView(APIView):
    """
    Mengambil dan mengubah Pengaturan Format Invoice:
    - No Rekening Resmi (Bank, No. Rekening, Atas Nama, Petunjuk Pembayaran)
    - QR Code / QRIS
    - TTD Digital (unggah gambar atau kanvas base64)
    - Tulisan di atas TTD (Jabatan, misal "Petugas Administrasi Asrama,")
    - Tulisan di bawah TTD (misal "BP3 CURUG")
    - Kota Dokumen
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        setting = InvoiceSetting.get_setting()
        return Response({
            'bank_name': setting.bank_name,
            'bank_account_number': setting.bank_account_number,
            'bank_account_name': setting.bank_account_name,
            'payment_instructions': setting.payment_instructions,
            'qr_code_url': setting.qr_code_image.url if setting.qr_code_image else None,
            'signature_url': setting.signature_url,
            'sign_title': setting.sign_title,
            'sign_name': setting.sign_name,
            'sign_nip': setting.sign_nip,
            'sign_city': setting.sign_city,
            'show_signature': setting.show_signature,
            'show_setting_button': setting.show_setting_button,
        })

    def post(self, request):
        if not (
            request.user.is_superuser
            or getattr(request.user, 'role', '') in ('Admin', 'Petugas', 'UPU', 'Keuangan')
            or can_do(request.user, 'tbl_invoices', 'edit')
        ):
            return Response({'error': 'Anda tidak memiliki hak akses untuk mengubah pengaturan format invoice.'}, status=status.HTTP_403_FORBIDDEN)

        setting = InvoiceSetting.get_setting()

        if 'bank_name' in request.data:
            setting.bank_name = str(request.data.get('bank_name') or '').strip()
        if 'bank_account_number' in request.data:
            setting.bank_account_number = str(request.data.get('bank_account_number') or '').strip()
        if 'bank_account_name' in request.data:
            setting.bank_account_name = str(request.data.get('bank_account_name') or '').strip()
        if 'payment_instructions' in request.data:
            setting.payment_instructions = str(request.data.get('payment_instructions') or '').strip()

        if 'sign_title' in request.data:
            val = str(request.data.get('sign_title') or '').strip()
            if val:
                setting.sign_title = val
        if 'sign_name' in request.data:
            val = str(request.data.get('sign_name') or '').strip()
            if val:
                setting.sign_name = val
        if 'sign_nip' in request.data:
            setting.sign_nip = str(request.data.get('sign_nip') or '').strip()
        if 'sign_city' in request.data:
            val = str(request.data.get('sign_city') or '').strip()
            if val:
                setting.sign_city = val
        if 'show_signature' in request.data:
            val = request.data.get('show_signature')
            setting.show_signature = str(val).lower() in ('1', 'true', 'on', 'yes')
        if 'show_setting_button' in request.data:
            is_admin_user = getattr(request.user, 'is_admin', False) or request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'
            if is_admin_user:
                val = request.data.get('show_setting_button')
                setting.show_setting_button = str(val).lower() in ('1', 'true', 'on', 'yes')

        # QR Code: Upload file baru atau Hapus
        clear_qr = request.data.get('clear_qr_code')
        if str(clear_qr).lower() in ('1', 'true', 'yes'):
            if setting.qr_code_image:
                try:
                    setting.qr_code_image.delete(save=False)
                except Exception:
                    pass
            setting.qr_code_image = None

        qr_file = request.FILES.get('qr_code_image')
        if qr_file:
            ext = os.path.splitext(qr_file.name)[1].lower()
            if ext in ['.jpg', '.jpeg', '.png', '.webp', '.svg']:
                if setting.qr_code_image:
                    try:
                        setting.qr_code_image.delete(save=False)
                    except Exception:
                        pass
                setting.qr_code_image = qr_file

        # Tanda Tangan: Upload gambar, Base64 Kanvas, atau Hapus
        clear_sig = request.data.get('clear_signature')
        if str(clear_sig).lower() in ('1', 'true', 'yes'):
            if setting.signature_image:
                try:
                    setting.signature_image.delete(save=False)
                except Exception:
                    pass
            setting.signature_image = None
            setting.signature_data = ''

        sig_file = request.FILES.get('signature_image')
        if sig_file:
            ext = os.path.splitext(sig_file.name)[1].lower()
            if ext in ['.jpg', '.jpeg', '.png', '.webp', '.svg']:
                if setting.signature_image:
                    try:
                        setting.signature_image.delete(save=False)
                    except Exception:
                        pass
                setting.signature_image = sig_file
                setting.signature_data = ''
        elif 'signature_data' in request.data:
            sig_data = str(request.data.get('signature_data') or '').strip()
            if sig_data.startswith('data:image'):
                setting.signature_data = sig_data
                if setting.signature_image:
                    try:
                        setting.signature_image.delete(save=False)
                    except Exception:
                        pass
                    setting.signature_image = None

        setting.updated_by = request.user
        setting.save()

        try:
            ChangeStamp.bump('analytics')
        except Exception:
            pass

        return Response({
            'message': 'Pengaturan format invoice berhasil diperbarui.',
            'bank_name': setting.bank_name,
            'bank_account_number': setting.bank_account_number,
            'bank_account_name': setting.bank_account_name,
            'payment_instructions': setting.payment_instructions,
            'qr_code_url': setting.qr_code_image.url if setting.qr_code_image else None,
            'signature_url': setting.signature_url,
            'sign_title': setting.sign_title,
            'sign_name': setting.sign_name,
            'sign_nip': setting.sign_nip,
            'sign_city': setting.sign_city,
            'show_signature': setting.show_signature,
            'show_setting_button': setting.show_setting_button,
        })


class ToggleInvoiceSettingButtonAPIView(APIView):
    """
    API khusus Admin untuk menyembunyikan (hide) atau memunculkan kembali (unhide)
    tombol 'Atur Rekening, QR & TTD' pada halaman Daftar Tagihan & Invoice Kamar.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        is_admin = getattr(request.user, 'is_admin', False) or request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'
        if not is_admin:
            return Response(
                {'error': 'Hanya Admin yang berhak menyembunyikan atau menampilkan tombol ini.'},
                status=status.HTTP_403_FORBIDDEN
            )

        setting = InvoiceSetting.get_setting()
        visible = request.data.get('visible')
        if visible is not None:
            setting.show_setting_button = str(visible).lower() in ('1', 'true', 'on', 'yes')
        else:
            setting.show_setting_button = not setting.show_setting_button

        setting.updated_by = request.user
        setting.save()

        try:
            ChangeStamp.bump('analytics')
        except Exception:
            pass

        return Response({
            'success': True,
            'show_setting_button': setting.show_setting_button,
            'message': 'Tombol Atur Rekening berhasil dimunculkan.' if setting.show_setting_button else 'Tombol Atur Rekening berhasil disembunyikan.'
        })


def _ensure_invoices_for_reservations(need_tariff=True):
    """
    Pastikan setiap reservasi berstatus Sudah Dikonfirmasi / Selesai memiliki InvoiceMeta.
    """
    missing_rsvs = list(
        Reservation.objects.filter(
            status__in=['Sudah Dikonfirmasi', 'Selesai'],
            invoice_meta__isnull=True,
        ).select_related('room', 'room__building')
    )
    if not missing_rsvs and not need_tariff:
        return None

    tariff = RoomTariff.objects.filter(is_active=True).first()
    if not tariff:
        tariff = RoomTariff.objects.create()

    for rsv in missing_rsvs:
        nights = max(1, (rsv.check_out - rsv.check_in).days)
        room_type = rsv.room.building.room_type if (rsv.room_id and rsv.room.building_id) else rsv.room_type
        rate = tariff.executive if room_type == 'Executive' else tariff.standard
        InvoiceMeta.objects.get_or_create(
            reservation=rsv,
            defaults={
                'night_count': nights,
                'room_rate': rate,
                'extra_bed_count': 1 if rsv.extra_bed else 0,
                'extra_bed_price': tariff.extra_bed,
            }
        )
    return tariff


@login_required
def invoice_list_view(request):
    """
    Daftar Invoice dan kelola pembayaran (deposit, extra bed, biaya admin, pelunasan).
    """
    if not can_view(request.user, 'invoices'):
        messages.error(request, 'Anda tidak memiliki hak akses untuk melihat menu Invoice.')
        return redirect('dashboard')

    tariff = _ensure_invoices_for_reservations()
    invoices = InvoiceMeta.objects.filter(deleted_at__isnull=True).select_related(
        'reservation', 'reservation__room', 'reservation__room__building', 'reservation__bed'
    )
    is_admin = getattr(request.user, 'is_admin', False) or request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'
    can_edit_invoice = (
        is_admin
        or getattr(request.user, 'role', '') in ('Petugas', 'UPU', 'Keuangan')
        or can_do(request.user, 'tbl_invoices', 'edit')
    )
    invoice_setting = InvoiceSetting.get_setting()
    return render(request, 'billing/invoices.html', {
        'invoices': invoices,
        'tariff': tariff,
        'can_edit_invoice': can_edit_invoice,
        'invoice_setting': invoice_setting,
        'is_admin': is_admin,
    })


@login_required
def invoice_detail_print_view(request, pk):
    """
    Tampilan cetak / PDF dokumen Invoice (F-IV-2).
    """
    invoice = get_object_or_404(
        InvoiceMeta.objects.select_related('reservation', 'reservation__room', 'reservation__bed'),
        pk=pk
    )
    invoice_setting = InvoiceSetting.get_setting()
    is_admin = getattr(request.user, 'is_admin', False) or request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'
    can_edit_setting = (
        is_admin
        or getattr(request.user, 'role', '') in ('Petugas', 'UPU', 'Keuangan')
        or can_do(request.user, 'tbl_invoices', 'edit')
    )
    return render(request, 'billing/invoice_print.html', {
        'invoice': invoice,
        'invoice_setting': invoice_setting,
        'can_edit_setting': can_edit_setting,
        'is_admin': is_admin,
    })


def is_reservation_active_for_period(rsv, today=None, start_date=None, end_date=None, now=None, setting=None):
    """
    Menghitung keaktifan penghuni kamar berdasarkan periode tanggal serta Jam Check-In
    dan Jam Check-Out pada pengaturan operasional (BookingSetting), bukan tanggal pemesanan (created_at).
    """
    from bookings.models import BookingSetting
    from bookings.services import evaluate_reservation_schedule

    if setting is None:
        setting = BookingSetting.get_settings()

    if now is None:
        local_now = timezone.localtime()
        if today is None or today == local_now.date():
            now = local_now
        else:
            naive_dt = datetime.combine(today, setting.check_in_time)
            now = timezone.make_aware(naive_dt, timezone.get_current_timezone())

    is_active, label, _ = evaluate_reservation_schedule(rsv, setting=setting, now=now)
    return is_active, label


def _prepare_invoice_dict(inv, today=None, start_date=None, end_date=None):
    if today is None:
        today = timezone.localdate()
    rsv = getattr(inv, 'reservation', None)

    # 1. Alamat / Unit Kerja
    alamat = '-'
    if rsv:
        if rsv.institution:
            alamat = rsv.institution.strip()
        elif rsv.booking_request and rsv.booking_request.institution_address:
            alamat = rsv.booking_request.institution_address.strip()

    # 2. Nama Diklat / Kegiatan
    nama_diklat = '-'
    if rsv:
        if rsv.training_name:
            nama_diklat = rsv.training_name.strip()
        elif rsv.to_assignment and rsv.to_assignment.training_name:
            nama_diklat = rsv.to_assignment.training_name.strip()
        elif rsv.booking_request and rsv.booking_request.note:
            nama_diklat = rsv.booking_request.note.strip()

    # 3. Format Kamar & Gedung (Arjuna-101 Bed A)
    room_label = format_room_bed_from_rsv(rsv)

    # 4. Type Kamar
    room_type = 'Standard'
    if rsv:
        if rsv.room_id and hasattr(rsv.room, 'building') and rsv.room.building_id:
            room_type = rsv.room.building.room_type or rsv.room_type or 'Standard'
        else:
            room_type = rsv.room_type or 'Standard'

    # 5. Status Keaktifan Penghuni (Aktif vs Tidak Aktif / Selesai / Mendatang)
    is_active, guest_status_label = is_reservation_active_for_period(
        rsv, today=today, start_date=start_date, end_date=end_date
    )

    check_in_str = rsv.check_in.strftime('%d/%m/%Y') if (rsv and rsv.check_in) else '-'
    check_out_str = rsv.check_out.strftime('%d/%m/%Y') if (rsv and rsv.check_out) else '-'
    paid_at_str = timezone.localtime(inv.paid_at).strftime('%d/%m/%Y %H:%M') if inv.paid_at else '-'

    return {
        'id': inv.id,
        'invoice_number': inv.invoice_number,
        'guest_name': rsv.guest_name if rsv else '-',
        'training_name': nama_diklat,
        'institution': alamat,
        'check_in': check_in_str,
        'check_out': check_out_str,
        'check_in_raw': rsv.check_in.isoformat() if (rsv and rsv.check_in) else '',
        'check_out_raw': rsv.check_out.isoformat() if (rsv and rsv.check_out) else '',
        'room_label': room_label,
        'room_type': room_type,
        'night_count': inv.night_count,
        'extra_bed_count': inv.extra_bed_count,
        'extra_bed_total': float(inv.extra_bed_total),
        'subtotal': float(inv.subtotal),
        'admin_fee': float(inv.admin_fee),
        'deposit': float(inv.deposit),
        'total_due': float(inv.total_due),
        'paid_status': inv.paid_status,
        'paid_at': paid_at_str,
        'is_active': is_active,
        'guest_status': guest_status_label,
        'rsv_status': rsv.status if rsv else '-',
    }


def _get_filtered_invoices_queryset(request):
    """Filter queryset InvoiceMeta berdasarkan parameter pencarian."""
    _ensure_invoices_for_reservations(need_tariff=False)
    qs = InvoiceMeta.objects.filter(deleted_at__isnull=True).select_related(
        'reservation',
        'reservation__room',
        'reservation__room__building',
        'reservation__bed',
        'reservation__to_assignment',
        'reservation__booking_request',
    ).order_by('-reservation__check_in', '-created_at')

    start_date = request.GET.get('start_date') or request.POST.get('start_date')
    end_date = request.GET.get('end_date') or request.POST.get('end_date')
    q_name = (request.GET.get('q_name') or request.POST.get('q_name') or '').strip()
    q_diklat_alamat = (request.GET.get('q_diklat_alamat') or request.POST.get('q_diklat_alamat') or '').strip()
    guest_status = request.GET.get('guest_status') or request.POST.get('guest_status') or ''
    room_type = request.GET.get('room_type') or request.POST.get('room_type') or ''

    today = timezone.localdate()
    sd = None
    ed = None

    # Filter Periode Tanggal
    if start_date:
        try:
            sd = datetime.strptime(start_date, '%Y-%m-%d').date()
            qs = qs.filter(reservation__check_out__gte=sd)
        except ValueError:
            pass
    if end_date:
        try:
            ed = datetime.strptime(end_date, '%Y-%m-%d').date()
            qs = qs.filter(reservation__check_in__lte=ed)
        except ValueError:
            pass

    # Filter Nama Penghuni
    if q_name:
        qs = qs.filter(reservation__guest_name__icontains=q_name)

    # Filter Nama Diklat / Alamat
    if q_diklat_alamat:
        qs = qs.filter(
            Q(reservation__training_name__icontains=q_diklat_alamat) |
            Q(reservation__to_assignment__training_name__icontains=q_diklat_alamat) |
            Q(reservation__booking_request__note__icontains=q_diklat_alamat) |
            Q(reservation__institution__icontains=q_diklat_alamat) |
            Q(reservation__booking_request__institution_address__icontains=q_diklat_alamat)
        )

    # Filter Status Penghuni (Aktif / Mendatang / Tidak Aktif) berdasarkan tanggal & jam pengaturan
    if guest_status in ('Aktif', 'Mendatang', 'Tidak Aktif'):
        from bookings.models import BookingSetting
        setting = BookingSetting.get_settings()
        now_dt = timezone.localtime()
        today = now_dt.date()
        cur_time = now_dt.time()
        has_passed_checkin = (cur_time >= setting.check_in_time)
        has_passed_checkout = (setting.auto_checkout_enabled and cur_time >= setting.check_out_time)

        if guest_status == 'Aktif':
            ci_q = Q(reservation__check_in__lte=today) if has_passed_checkin else Q(reservation__check_in__lt=today)
            co_q = Q(reservation__check_out__gt=today) if has_passed_checkout else Q(reservation__check_out__gte=today)
            qs = qs.filter(Q(reservation__status='Sudah Dikonfirmasi') & ci_q & co_q)
        elif guest_status == 'Mendatang':
            up_q = Q(reservation__check_in__gt=today) if has_passed_checkin else Q(reservation__check_in__gte=today)
            qs = qs.filter(Q(reservation__status='Sudah Dikonfirmasi') & up_q)
        elif guest_status == 'Tidak Aktif':
            exp_q = Q(reservation__check_out__lte=today) if has_passed_checkout else Q(reservation__check_out__lt=today)
            qs = qs.filter(
                Q(reservation__status__in=['Selesai', 'Check Out Dipercepat', 'Batal']) | exp_q
            )

    # Filter Type Kamar
    if room_type in ['Executive', 'Standard']:
        qs = qs.filter(
            Q(reservation__room_type=room_type) |
            Q(reservation__room__building__room_type=room_type)
        )

    return qs


@login_required
def rent_recap_view(request):
    """
    Laporan Rekap Sewa Kamar Asrama (F-IV-3):
    - Kolom Check In & Check Out, Alamat, Nama Diklat
    - Filter berdasarkan periode tanggal, Nama Penghuni, Nama Diklat/Alamat, Penghuni Aktif/Tidak Aktif, Type Kamar
    - Penghitungan Pengguna Aktif Kamar dihitung berdasarkan periode tanggal check-in/check-out, bukan tanggal pemesanan
    - Dukungan export PDF dan Excel dengan pemilihan baris & kolom
    """
    if not can_view(request.user, 'rent_recap'):
        messages.error(request, 'Anda tidak memiliki hak akses untuk melihat menu Rekap Sewa.')
        return redirect('dashboard')

    qs = _get_filtered_invoices_queryset(request)
    today = timezone.localdate()

    start_date_str = request.GET.get('start_date', '')
    end_date_str = request.GET.get('end_date', '')
    sd = None
    ed = None
    if start_date_str:
        try:
            sd = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        except ValueError:
            pass
    if end_date_str:
        try:
            ed = datetime.strptime(end_date_str, '%Y-%m-%d').date()
        except ValueError:
            pass

    items = []
    total_revenue_lunas = Decimal('0')
    total_tagihan_all = Decimal('0')
    active_count = 0

    for inv in qs:
        item = _prepare_invoice_dict(inv, today=today, start_date=sd, end_date=ed)
        items.append(item)
        if inv.paid_status == InvoiceMeta.PAID_LUNAS:
            total_revenue_lunas += inv.total_due
        total_tagihan_all += inv.total_due
        if item['is_active']:
            active_count += 1

    filters = {
        'start_date': start_date_str,
        'end_date': end_date_str,
        'q_name': request.GET.get('q_name', ''),
        'q_diklat_alamat': request.GET.get('q_diklat_alamat', ''),
        'guest_status': request.GET.get('guest_status', ''),
        'room_type': request.GET.get('room_type', ''),
    }

    return render(request, 'billing/rent_recap.html', {
        'items': items,
        'total_revenue': total_revenue_lunas,
        'total_tagihan': total_tagihan_all,
        'total_count': len(items),
        'active_count': active_count,
        'filters': filters,
    })


@login_required
def rent_recap_export_view(request):
    """
    Export Rekap Sewa Kamar ke Excel (.xlsx) atau PDF (A4 Landscape):
    - Memilih baris (selected_ids)
    - Memilih kolom (columns)
    - Full colour dengan Navy Header
    """
    if not can_view(request.user, 'rent_recap'):
        messages.error(request, 'Anda tidak memiliki hak akses untuk mengekspor Rekap Sewa.')
        return redirect('dashboard')

    export_format = (request.GET.get('format') or request.POST.get('format') or 'excel').lower()
    include_ttd = str(request.GET.get('include_ttd') or request.POST.get('include_ttd') or '').lower() in ('1', 'true', 'yes', 'on')

    # Ambil kolom yang dipilih
    columns_raw = request.GET.get('columns') or request.POST.get('columns')
    selected_columns = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None

    # Ambil baris yang dipilih (selected_ids)
    selected_ids_raw = request.GET.get('selected_ids') or request.POST.get('selected_ids')
    selected_ids = []
    if selected_ids_raw:
        try:
            selected_ids = [int(i.strip()) for i in selected_ids_raw.split(',') if i.strip()]
        except ValueError:
            selected_ids = []

    # Ambil data queryset terfilter
    qs = _get_filtered_invoices_queryset(request)
    if selected_ids:
        qs = qs.filter(id__in=selected_ids)

    today = timezone.localdate()
    start_date = request.GET.get('start_date') or request.POST.get('start_date') or ''
    end_date = request.GET.get('end_date') or request.POST.get('end_date') or ''
    sd = None
    ed = None
    if start_date:
        try:
            sd = datetime.strptime(start_date, '%Y-%m-%d').date()
        except ValueError:
            pass
    if end_date:
        try:
            ed = datetime.strptime(end_date, '%Y-%m-%d').date()
        except ValueError:
            pass

    invoices_data = []
    total_lunas = Decimal('0')

    for inv in qs:
        item = _prepare_invoice_dict(inv, today=today, start_date=sd, end_date=ed)
        invoices_data.append(item)
        if inv.paid_status == InvoiceMeta.PAID_LUNAS:
            total_lunas += inv.total_due

    if start_date and end_date:
        period_str = f"{start_date} s.d {end_date}"
    elif start_date:
        period_str = f"Mulai {start_date}"
    elif end_date:
        period_str = f"Sampai {end_date}"
    else:
        period_str = "Semua Periode"

    meta_info = {
        'period_str': period_str,
        'total_lunas': total_lunas,
    }

    timestamp = timezone.localtime().strftime('%Y%m%d_%H%M%S')
    filename = f"Rekap_Sewa_Kamar_{timestamp}"

    if export_format == 'pdf':
        pdf_bytes = generate_rent_recap_pdf(invoices_data, meta_info, selected_columns, include_ttd)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}.pdf"'
        return response
    else:
        excel_bytes = generate_rent_recap_excel(invoices_data, meta_info, selected_columns, include_ttd)
        response = HttpResponse(
            excel_bytes,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}.xlsx"'
        return response
