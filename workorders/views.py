from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import WorkTemplate, WorkEntry, WorkPdf
from rooms.models import Building, Room


@login_required
def workorders_view(request):
    """
    Lembar Kerja Harian Petugas (F-KR-4).
    """
    today = timezone.localdate()
    if request.method == 'POST':
        shift = request.POST.get('shift', 'Pagi')
        building_id = request.POST.get('building_id')
        room_id = request.POST.get('room_id')
        notes = request.POST.get('notes', '')

        building = Building.objects.filter(id=building_id).first() if building_id else None
        room = Room.objects.filter(id=room_id).first() if room_id else None

        WorkEntry.objects.create(
            officer=request.user,
            work_date=today,
            shift=shift,
            building=building,
            room=room,
            notes=notes
        )
        messages.success(request, 'Isian Lembar Kerja berhasil disimpan!')
        return redirect('workorders')

    entries = WorkEntry.objects.filter(work_date=today).select_related('officer', 'building', 'room')
    buildings = Building.objects.all()
    rooms = Room.objects.all()

    return render(request, 'workorders/list.html', {
        'entries': entries,
        'buildings': buildings,
        'rooms': rooms,
        'today': today,
    })
