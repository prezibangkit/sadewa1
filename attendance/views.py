from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import AttendanceSession
from access.permissions import can_view


@login_required
def attendance_view(request):
    """
    Halaman Presensi Petugas (Check-In Masuk & Check-Out Pulang dengan foto).
    """
    today = timezone.localdate()
    current_session = AttendanceSession.objects.filter(officer=request.user, work_date=today).first()

    if request.method == 'POST':
        action_type = request.POST.get('action_type')
        shift = request.POST.get('shift', 'Pagi')
        gps = request.POST.get('gps', '')
        notes = request.POST.get('notes', '')
        photo = request.FILES.get('photo')

        if action_type == 'check_in':
            if current_session:
                messages.warning(request, 'Anda sudah melakukan presensi masuk untuk shift ini hari ini.')
            else:
                AttendanceSession.objects.create(
                    officer=request.user,
                    shift=shift,
                    work_date=today,
                    departure_at=timezone.now(),
                    departure_gps=gps,
                    departure_photo=photo,
                    notes=notes
                )
                messages.success(request, 'Presensi masuk berhasil dicatat!')
        elif action_type == 'check_out':
            if not current_session:
                messages.error(request, 'Belum ada data presensi masuk untuk hari ini.')
            else:
                current_session.return_at = timezone.now()
                current_session.return_gps = gps
                if photo:
                    current_session.return_photo = photo
                if notes:
                    current_session.notes = (current_session.notes + "\n" + notes).strip()
                current_session.save()
                messages.success(request, 'Presensi pulang berhasil dicatat!')

        return redirect('attendance')

    my_attendances = AttendanceSession.objects.filter(officer=request.user)[:10]
    return render(request, 'attendance/presensi.html', {
        'current_session': current_session,
        'my_attendances': my_attendances,
        'today': today,
    })


@login_required
def attendance_recap_view(request):
    """
    Halaman Rekap Kehadiran Seluruh Petugas (F-PR-2).
    """
    if not can_view(request.user, 'attendance_recap'):
        messages.error(request, 'Anda tidak memiliki hak akses melihat rekap presensi.')
        return redirect('dashboard')

    attendances = AttendanceSession.objects.select_related('officer').all()[:100]
    return render(request, 'attendance/recap.html', {'attendances': attendances})
