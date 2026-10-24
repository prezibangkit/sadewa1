from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework import status
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from .models import DamageReport
from rooms.models import Room
from display.models import ChangeStamp


class CompleteDamageReportAPIView(APIView):
    """
    Menyelesaikan laporan kerusakan dengan tindakan dan foto hasil (F-KR-2).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        report = get_object_or_404(DamageReport, pk=pk)
        action_taken = request.data.get('action_taken', '')
        repair_photo = request.FILES.get('repair_photo')

        report.progress = DamageReport.PROGRESS_SELESAI
        report.completed_at = timezone.now()
        report.action_taken = action_taken
        report.repair_officer = request.user
        if repair_photo:
            report.repair_photo = repair_photo
        report.save()

        # Jika kerusakan terjadi di kamar dan status kamar rusak, kembalikan ke tersedia jika tidak ada kerusakan lain
        if report.room and report.room.status == Room.STATUS_RUSAK:
            has_other_damage = DamageReport.objects.filter(
                room=report.room,
                progress__in=[DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]
            ).exists()
            if not has_other_damage:
                report.room.status = Room.STATUS_TERSEDIA
                report.room.save()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        return Response({'message': f"Laporan {report.code} berhasil diselesaikan."})


@login_required
def damage_report_view(request):
    """
    Formulir Lapor Kerusakan Baru (F-KR-1).
    """
    if request.method == 'POST':
        room_id = request.POST.get('room_id')
        other_area = request.POST.get('other_area', '')
        desc = request.POST.get('description', '')
        photo = request.FILES.get('damage_photo')

        room = None
        if room_id:
            room = Room.objects.filter(id=room_id).first()
            if room:
                room.status = Room.STATUS_RUSAK
                room.save()

        report = DamageReport.objects.create(
            room=room,
            other_area=other_area,
            reporter=request.user,
            reporter_name=request.user.full_name or request.user.username,
            description=desc,
            damage_photo=photo
        )

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        messages.success(request, f"Laporan kerusakan #{report.code} berhasil dikirim!")
        return redirect('repair_status')

    rooms = Room.objects.all().order_by('key')
    return render(request, 'maintenance/report_form.html', {'rooms': rooms})


@login_required
def repair_status_view(request):
    """
    Daftar status penanganan perbaikan kerusakan (F-KR-2).
    """
    damages = DamageReport.objects.select_related('room', 'reporter', 'repair_officer').all()
    return render(request, 'maintenance/repair_status.html', {'damages': damages})
