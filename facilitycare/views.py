from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import CareTemplate, CareState, CareReport, CarePdf
from rooms.models import Building, Room


@login_required
def facilitycare_view(request):
    """
    Perawatan Fasilitas Asrama (F-KR-3).
    """
    today = timezone.localdate()
    if request.method == 'POST':
        state_id = request.POST.get('state_id')
        item_status = request.POST.get('status', 'Baik')
        notes = request.POST.get('notes', '')
        photo = request.FILES.get('photo')

        state = CareState.objects.filter(id=state_id).first()
        if state:
            CareReport.objects.create(
                care_state=state,
                officer=request.user,
                check_date=today,
                status=item_status,
                notes=notes,
                photo=photo
            )
            messages.success(request, 'Laporan perawatan titik fasilitas berhasil dicatat!')

        return redirect('facility_care')

    states = CareState.objects.select_related('template', 'building', 'room').all()
    reports = CareReport.objects.filter(check_date=today).select_related('care_state', 'officer')

    return render(request, 'facilitycare/list.html', {
        'states': states,
        'reports': reports,
        'today': today,
    })
