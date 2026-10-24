from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import RoomTariff, InvoiceMeta, InvoiceDocument
from bookings.models import Reservation
from access.permissions import can_view, can_do
from display.models import ChangeStamp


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
        if not (request.user.is_superuser or request.user.role == 'Admin'):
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
    Update metadata invoice (deposit, extra bed, status lunas) (F-IV-1, F-IV-2).
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        invoice = get_object_or_404(InvoiceMeta, pk=pk)

        deposit = request.data.get('deposit')
        paid_status = request.data.get('paid_status')
        notes = request.data.get('notes')
        extra_bed_count = request.data.get('extra_bed_count')

        if deposit is not None:
            invoice.deposit = float(deposit)
        if paid_status is not None and paid_status in dict(InvoiceMeta.PAID_CHOICES):
            invoice.paid_status = paid_status
            if paid_status == InvoiceMeta.PAID_LUNAS and not invoice.paid_at:
                invoice.paid_at = timezone.now()
        if notes is not None:
            invoice.notes = notes
        if extra_bed_count is not None:
            invoice.extra_bed_count = int(extra_bed_count)

        invoice.save()
        ChangeStamp.bump('analytics')
        return Response({'message': 'Invoice berhasil diperbarui.', 'total_due': float(invoice.total_due), 'status': invoice.paid_status})


@login_required
def invoice_list_view(request):
    """
    Daftar Invoice dan kelola pembayaran.
    """
    if not can_view(request.user, 'invoices'):
        messages.error(request, 'Anda tidak memiliki hak akses untuk melihat menu Invoice.')
        return redirect('dashboard')

    invoices = InvoiceMeta.objects.filter(deleted_at__isnull=True).select_related('reservation', 'reservation__room')
    return render(request, 'billing/invoices.html', {'invoices': invoices})


@login_required
def invoice_detail_print_view(request, pk):
    """
    Tampilan cetak / PDF dokumen Invoice (F-IV-2).
    """
    invoice = get_object_or_404(InvoiceMeta, pk=pk)
    return render(request, 'billing/invoice_print.html', {'invoice': invoice})


@login_required
def rent_recap_view(request):
    """
    Laporan Rekap Sewa Kamar Asrama (F-IV-3).
    """
    invoices = InvoiceMeta.objects.filter(deleted_at__isnull=True).select_related('reservation')
    total_revenue = sum(inv.total_due for inv in invoices if inv.paid_status == InvoiceMeta.PAID_LUNAS)
    return render(request, 'billing/rent_recap.html', {
        'invoices': invoices,
        'total_revenue': total_revenue,
    })
