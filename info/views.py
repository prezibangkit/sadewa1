from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from .models import Facility, Documentation, Document, InventoryItem, OvertimeReport, NeedReport
from display.models import ChangeStamp


@login_required
def facilities_view(request):
    """
    Katalog Fasilitas Asrama (F-IN-1).
    """
    facilities = Facility.objects.all()
    return render(request, 'info/facilities.html', {'facilities': facilities})


@login_required
def documentation_view(request):
    """
    Dokumentasi Kegiatan Asrama BP3 Curug (F-IN-1).
    """
    docs = Documentation.objects.all()
    return render(request, 'info/documentation.html', {'docs': docs})


@login_required
def documents_view(request):
    """
    Dokumen Asrama & SOP (F-IN-1).
    """
    documents = Document.objects.all()
    return render(request, 'info/documents.html', {'documents': documents})


@login_required
def inventory_view(request):
    """
    Inventaris Barang Asrama (F-IN-1).
    """
    items = InventoryItem.objects.select_related('room').all()
    return render(request, 'info/inventory.html', {'items': items})


@login_required
def overtime_view(request):
    """
    Laporan Lembur Petugas.
    """
    if request.method == 'POST':
        date = request.POST.get('date')
        hours = request.POST.get('hours')
        reason = request.POST.get('reason')

        OvertimeReport.objects.create(
            officer=request.user,
            date=date,
            hours=hours,
            reason=reason
        )
        messages.success(request, 'Laporan lembur berhasil disimpan!')
        return redirect('overtime_reports')

    reports = OvertimeReport.objects.filter(officer=request.user) if request.user.role != 'Admin' else OvertimeReport.objects.all()
    return render(request, 'info/overtime.html', {'reports': reports})


@login_required
def need_report_view(request):
    """
    Laporan Kebutuhan Pengadaan Sarana & Prasarana.
    """
    if request.method == 'POST':
        name = request.POST.get('item_name')
        qty = request.POST.get('quantity', 1)
        urgency = request.POST.get('urgency', 'Biasa')
        reason = request.POST.get('reason')

        NeedReport.objects.create(
            officer=request.user,
            item_name=name,
            quantity=qty,
            urgency=urgency,
            reason=reason
        )
        messages.success(request, 'Laporan kebutuhan berhasil dikirim!')
        return redirect('need_reports')

    reports = NeedReport.objects.all()
    return render(request, 'info/needs.html', {'reports': reports})
