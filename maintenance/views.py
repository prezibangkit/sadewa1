import base64
import uuid
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework import status
from datetime import datetime
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.core.files.base import ContentFile
from django.http import HttpResponse
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
from .models import DamageReport
from rooms.models import Room
from display.models import ChangeStamp
from access.permissions import can_do


def _extract_uploaded_photo(request, file_field='damage_photo', camera_field='damage_photo_camera', data_field='damage_photo_data', prefix='damage'):
    """
    Mengambil foto unggahan dari file galeri, kamera native perangkat,
    atau hasil tangkapan kamera langsung (base64 data URL).
    Mendukung Django HttpRequest maupun DRF Request.
    """
    uploaded = request.FILES.get(file_field) or request.FILES.get(camera_field)
    if uploaded:
        return uploaded

    data_source = getattr(request, 'data', None)
    b64_data = ''
    if data_source is not None:
        b64_data = str(data_source.get(data_field) or '').strip()
    if not b64_data:
        b64_data = (request.POST.get(data_field) or '').strip()

    if b64_data:
        try:
            ext = 'jpg'
            if b64_data.startswith('data:image/'):
                header, raw_str = b64_data.split('base64,', 1)
                if 'png' in header.lower():
                    ext = 'png'
                elif 'webp' in header.lower():
                    ext = 'webp'
            else:
                raw_str = b64_data
            raw_bytes = base64.b64decode(raw_str.strip())
            if raw_bytes:
                fname = f"{prefix}_{timezone.localtime().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.{ext}"
                return ContentFile(raw_bytes, name=fname)
        except Exception:
            return None
    return None


class CompleteDamageReportAPIView(APIView):
    """
    Menyelesaikan laporan kerusakan dengan tindakan dan foto hasil (F-KR-2).
    Mencatat tindakan perbaikan, bukti foto hasil perbaikan, dan petugas perbaikan sesuai nama akun login.
    """
    permission_classes = [IsAuthenticated]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def post(self, request, pk=None):
        report_id = pk or request.data.get('report_id') or request.POST.get('report_id')
        if not report_id:
            return Response(
                {'error': 'Silakan pilih laporan kerusakan yang akan dilaporkan/diperbaiki.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        report = get_object_or_404(DamageReport, pk=report_id)
        action_taken = (request.data.get('action_taken') or request.POST.get('action_taken') or '').strip()
        repair_photo = _extract_uploaded_photo(
            request,
            file_field='repair_photo',
            camera_field='repair_photo_camera',
            data_field='repair_photo_data',
            prefix='repair',
        )

        if not action_taken:
            return Response(
                {'error': 'Keterangan tindakan perbaikan wajib diisi.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        report.progress = DamageReport.PROGRESS_SELESAI
        report.completed_at = timezone.now()
        report.action_taken = action_taken
        report.repair_officer = request.user
        if repair_photo:
            report.repair_photo = repair_photo
        report.save()

        # Jika kerusakan terjadi di kamar dan status kamar rusak, kembalikan ke tersedia jika tidak ada kerusakan lain yang aktif
        if report.room and report.room.status == Room.STATUS_RUSAK:
            has_other_damage = DamageReport.objects.filter(
                room=report.room,
                progress__in=[DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]
            ).exclude(pk=report.pk).exists()
            if not has_other_damage:
                report.room.status = Room.STATUS_TERSEDIA
                report.room.save()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        officer_display = request.user.full_name or request.user.username
        return Response({
            'success': True,
            'message': f"Laporan perbaikan {report.code} berhasil dilaporkan dan diselesaikan.",
            'code': report.code,
            'repair_officer': officer_display,
            'repair_officer_username': request.user.username,
        }, status=status.HTTP_200_OK)


class DamageReportStatusUpdateAPIView(APIView):
    """
    Mengubah status laporan kerusakan menjadi 'menunggu' (Menunggu Penanganan)
    atau 'on_process' (Sedang Dikerjakan).
    Jika laporan sudah memiliki laporan/tindakan perbaikan dan berstatus 'selesai',
    status otomatis tetap 'selesai' dan tidak dapat diubah kembali secara sembarangan.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):
        report_id = pk or request.data.get('report_id') or request.POST.get('report_id')
        new_status = (request.data.get('status') or request.POST.get('status') or '').strip().lower()

        if not report_id:
            return Response({'error': 'ID laporan kerusakan tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)

        report = get_object_or_404(DamageReport, pk=report_id)

        # Jika sudah ada laporan perbaikan dan berstatus selesai, status otomatis selesai
        if report.action_taken and report.progress == DamageReport.PROGRESS_SELESAI:
            return Response({
                'error': f'Laporan {report.code} telah memiliki laporan tindakan perbaikan sehingga berstatus otomatis Selesai Diperbaiki.'
            }, status=status.HTTP_400_BAD_REQUEST)

        if new_status not in [DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]:
            return Response({
                'error': f"Status '{new_status}' tidak valid. Pilihan: 'menunggu' (Menunggu Penanganan) atau 'on_process' (Sedang Dikerjakan)."
            }, status=status.HTTP_400_BAD_REQUEST)

        report.progress = new_status
        if new_status == DamageReport.PROGRESS_ON_PROCESS and not report.repair_officer:
            report.repair_officer = request.user
        report.save()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'success': True,
            'message': f"Status kerusakan {report.code} berhasil diubah menjadi '{report.get_progress_display()}'.",
            'code': report.code,
            'progress': report.progress,
            'progress_display': report.get_progress_display(),
            'officer_name': report.repair_officer_name,
        }, status=status.HTTP_200_OK)


class DamageReportDeleteAPIView(APIView):
    """
    API bagi Admin untuk menghapus satu atau beberapa laporan kerusakan fasilitas.
    Mendukung penghapusan massal (bulk) berdasarkan checklist ID yang dipilih.
    Memeriksa dan memulihkan status kamar jika kamar tidak lagi memiliki kerusakan aktif.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk=None):
        return self.delete(request, pk=pk)

    def delete(self, request, pk=None):
        is_admin_allowed = bool(
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin',) or (str(getattr(request.user, 'role', '')).lower() == 'cs' and can_do(request.user, 'tbl_repair_status', 'delete'))
        )
        if not is_admin_allowed:
            return Response(
                {'error': 'Hanya Admin yang berwenang menghapus data laporan kerusakan.'},
                status=status.HTTP_403_FORBIDDEN
            )

        ids = request.data.get('ids') if isinstance(request.data, dict) else None
        if not ids and pk:
            ids = [pk]
        if not ids and isinstance(request.data, dict) and request.data.get('id'):
            ids = [request.data.get('id')]

        if not ids or not isinstance(ids, list):
            return Response(
                {'error': 'Silakan pilih atau checklist minimal satu baris laporan kerusakan yang ingin dihapus.'},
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
                {'error': 'ID laporan kerusakan tidak valid.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        with transaction.atomic():
            reports = list(DamageReport.objects.filter(id__in=clean_ids).select_related('room'))
            if not reports:
                return Response(
                    {'error': 'Tidak ada laporan kerusakan yang ditemukan untuk dihapus.'},
                    status=status.HTTP_404_NOT_FOUND
                )

            rooms_to_check = set()
            deleted_codes = []
            for rep in reports:
                deleted_codes.append(rep.code)
                if rep.room:
                    rooms_to_check.add(rep.room)
                rep.delete()

            # Pulihkan status kamar jika tidak ada lagi laporan kerusakan aktif
            for room in rooms_to_check:
                if room.status == Room.STATUS_RUSAK:
                    has_other_damage = DamageReport.objects.filter(
                        room=room,
                        progress__in=[DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]
                    ).exists()
                    if not has_other_damage:
                        room.status = Room.STATUS_TERSEDIA
                        room.save()

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

        code_preview = ', '.join(deleted_codes[:3])
        if len(deleted_codes) > 3:
            code_preview += f' dan {len(deleted_codes) - 3} lainnya'

        return Response({
            'success': True,
            'message': f"Berhasil menghapus {len(deleted_codes)} laporan kerusakan ({code_preview}).",
            'deleted_count': len(deleted_codes),
            'deleted_ids': clean_ids,
        }, status=status.HTTP_200_OK)


@login_required
def damage_report_view(request):
    """
    Formulir Lapor Kerusakan Baru (F-KR-1).
    Mendukung ambil foto langsung dari kamera perangkat/browser maupun pilih dari galeri.
    """
    if request.method == 'POST':
        room_id = request.POST.get('room_id')
        other_area = request.POST.get('other_area', '')
        desc = request.POST.get('description', '')
        photo = _extract_uploaded_photo(
            request,
            file_field='damage_photo',
            camera_field='damage_photo_camera',
            data_field='damage_photo_data',
            prefix='damage',
        )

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

    # Hanya tampilkan kamar dari gedung yang aktif/visible
    rooms = Room.objects.filter(building__visible=True).select_related('building').order_by('key')
    return render(request, 'maintenance/report_form.html', {'rooms': rooms})


@login_required
@ensure_csrf_cookie
def repair_status_view(request):
    """
    Daftar status penanganan perbaikan kerusakan (F-KR-2).
    Mendukung pelaporan perbaikan berdasarkan laporan kerusakan yang masuk,
    penghapusan baris (single/bulk delete) oleh Admin,
    serta pengaturan halaman (paginasi).
    """
    if request.method == 'POST':
        action = request.POST.get('action')

        # 1. Hapus Laporan Kerusakan oleh Admin
        if action == 'delete':
            is_admin_allowed = bool(
                request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin',) or (str(getattr(request.user, 'role', '')).lower() == 'cs' and can_do(request.user, 'tbl_repair_status', 'delete'))
            )
            if not is_admin_allowed:
                messages.error(request, "Hanya Admin yang berwenang menghapus data laporan kerusakan.")
                return redirect('repair_status')

            ids = request.POST.getlist('selected_ids') or request.POST.getlist('ids')
            if not ids and request.POST.get('report_id'):
                ids = [request.POST.get('report_id')]

            clean_ids = []
            for i in ids:
                try:
                    clean_ids.append(int(i))
                except (ValueError, TypeError):
                    continue

            if not clean_ids:
                messages.error(request, "Silakan pilih minimal satu baris yang ingin dihapus.")
                return redirect('repair_status')

            with transaction.atomic():
                reports = list(DamageReport.objects.filter(id__in=clean_ids).select_related('room'))
                rooms_to_check = set()
                deleted_count = 0
                for rep in reports:
                    if rep.room:
                        rooms_to_check.add(rep.room)
                    rep.delete()
                    deleted_count += 1

                for room in rooms_to_check:
                    if room.status == Room.STATUS_RUSAK:
                        has_active = DamageReport.objects.filter(
                            room=room,
                            progress__in=[DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]
                        ).exists()
                        if not has_active:
                            room.status = Room.STATUS_TERSEDIA
                            room.save()

                ChangeStamp.bump('sync')
                ChangeStamp.bump('analytics')

            messages.success(request, f"Berhasil menghapus {deleted_count} data laporan kerusakan.")
            return redirect('repair_status')

        # 3. Form Submit Update Status Pengerjaan (Fallback)
        if action == 'update_status':
            report_id = request.POST.get('report_id')
            new_status = (request.POST.get('status') or '').strip().lower()
            if report_id and new_status in [DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]:
                report = get_object_or_404(DamageReport, pk=report_id)
                if not (report.action_taken and report.progress == DamageReport.PROGRESS_SELESAI):
                    report.progress = new_status
                    if new_status == DamageReport.PROGRESS_ON_PROCESS and not report.repair_officer:
                        report.repair_officer = request.user
                    report.save()
                    ChangeStamp.bump('sync')
                    ChangeStamp.bump('analytics')
                    messages.success(request, f"Status laporan {report.code} berhasil diubah menjadi '{report.get_progress_display()}'.")
            return redirect('repair_status')

        # 2. Form Submit Pelaporan Perbaikan (Fallback)
        report_id = request.POST.get('report_id')
        action_taken = (request.POST.get('action_taken') or '').strip()
        repair_photo = _extract_uploaded_photo(
            request,
            file_field='repair_photo',
            camera_field='repair_photo_camera',
            data_field='repair_photo_data',
            prefix='repair',
        )

        if not report_id:
            messages.error(request, "Silakan pilih laporan kerusakan yang akan dilaporkan/diperbaiki.")
            return redirect('repair_status')

        if not action_taken:
            messages.error(request, "Keterangan tindakan perbaikan wajib diisi.")
            return redirect('repair_status')

        report = get_object_or_404(DamageReport, pk=report_id)
        report.progress = DamageReport.PROGRESS_SELESAI
        report.completed_at = timezone.now()
        report.action_taken = action_taken
        report.repair_officer = request.user
        if repair_photo:
            report.repair_photo = repair_photo
        report.save()

        if report.room and report.room.status == Room.STATUS_RUSAK:
            has_other_damage = DamageReport.objects.filter(
                room=report.room,
                progress__in=[DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]
            ).exclude(pk=report.pk).exists()
            if not has_other_damage:
                report.room.status = Room.STATUS_TERSEDIA
                report.room.save()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')
        officer_name = request.user.full_name or request.user.username
        messages.success(request, f"Laporan perbaikan {report.code} berhasil disimpan oleh {officer_name}!")
        return redirect('repair_status')

    is_admin_allowed = bool(
        request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ('admin',) or (str(getattr(request.user, 'role', '')).lower() == 'cs' and can_do(request.user, 'tbl_repair_status', 'delete'))
    )

    start_date_str = (request.GET.get('start_date') or '').strip()
    end_date_str = (request.GET.get('end_date') or '').strip()

    damages = DamageReport.objects.select_related('room', 'reporter', 'repair_officer').filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    )

    pending_damages = damages.filter(
        progress__in=[DamageReport.PROGRESS_MENUNGGU, DamageReport.PROGRESS_ON_PROCESS]
    )

    stats = {
        'total': damages.count(),
        'menunggu': damages.filter(progress=DamageReport.PROGRESS_MENUNGGU).count(),
        'process': damages.filter(progress=DamageReport.PROGRESS_ON_PROCESS).count(),
        'selesai': damages.filter(progress=DamageReport.PROGRESS_SELESAI).count(),
    }

    now_local = timezone.localtime()
    months_id = ['', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
    today_indo = f"{now_local.day} {months_id[now_local.month]} {now_local.year}"

    return render(request, 'maintenance/repair_status.html', {
        'damages': damages,
        'pending_damages': pending_damages,
        'stats': stats,
        'is_admin_allowed': is_admin_allowed,
        'today_indo': today_indo,
        'start_date': start_date_str,
        'end_date': end_date_str,
    })


@login_required
def repair_status_export_view(request):
    """
    Export Daftar Antrean & Laporan Status Perbaikan ke Excel (.xlsx) atau PDF (A4 Landscape).
    Mendukung filter periode tanggal, status, kata kunci pencarian, atau baris checklist tertentu (selected_ids).
    Dilengkapi kolom tanda tangan Kepala Unit Asrama (Ade Sugandi) dan Pembuat Laporan.
    """
    export_format = (request.GET.get('format') or request.POST.get('format') or 'excel').lower()
    status_filter = (request.GET.get('status') or '').strip().lower()
    search_q = (request.GET.get('q') or '').strip()
    selected_ids_str = (request.GET.get('selected_ids') or '').strip()
    start_date_str = (request.GET.get('start_date') or '').strip()
    end_date_str = (request.GET.get('end_date') or '').strip()

    qs = DamageReport.objects.select_related('room', 'reporter', 'repair_officer').filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    )

    if selected_ids_str:
        try:
            ids = [int(i.strip()) for i in selected_ids_str.split(',') if i.strip().isdigit()]
            if ids:
                qs = qs.filter(id__in=ids)
        except Exception:
            pass
    else:
        if status_filter and status_filter != 'all':
            qs = qs.filter(progress=status_filter)

        s_date = None
        e_date = None
        if start_date_str:
            try:
                s_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
                qs = qs.filter(reported_at__date__gte=s_date)
            except ValueError:
                pass

        if end_date_str:
            try:
                e_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
                qs = qs.filter(reported_at__date__lte=e_date)
            except ValueError:
                pass

        if search_q:
            qs = qs.filter(
                Q(code__icontains=search_q) |
                Q(description__icontains=search_q) |
                Q(room__key__icontains=search_q) |
                Q(other_area__icontains=search_q) |
                Q(reporter_name__icontains=search_q) |
                Q(reporter__username__icontains=search_q) |
                Q(repair_officer_name__icontains=search_q) |
                Q(repair_officer__username__icontains=search_q)
            )

    qs = qs.order_by('-reported_at')

    from .export_utils import prepare_damage_report_dict, generate_repair_excel, generate_repair_pdf

    damages_data = [prepare_damage_report_dict(d) for d in qs]

    status_labels = {
        'all': 'Semua Status',
        'menunggu': 'Menunggu Penanganan',
        'on_process': 'Sedang Dikerjakan',
        'selesai': 'Selesai Diperbaiki',
    }

    date_filter_label = "Semua Periode"
    if start_date_str and end_date_str:
        try:
            sd_obj = datetime.strptime(start_date_str, '%Y-%m-%d')
            ed_obj = datetime.strptime(end_date_str, '%Y-%m-%d')
            date_filter_label = f"{sd_obj.strftime('%d/%m/%Y')} s/d {ed_obj.strftime('%d/%m/%Y')}"
        except Exception:
            date_filter_label = f"{start_date_str} s/d {end_date_str}"
    elif start_date_str:
        try:
            sd_obj = datetime.strptime(start_date_str, '%Y-%m-%d')
            date_filter_label = f"Mulai {sd_obj.strftime('%d/%m/%Y')}"
        except Exception:
            date_filter_label = f"Mulai {start_date_str}"
    elif end_date_str:
        try:
            ed_obj = datetime.strptime(end_date_str, '%Y-%m-%d')
            date_filter_label = f"Hingga {ed_obj.strftime('%d/%m/%Y')}"
        except Exception:
            date_filter_label = f"Hingga {end_date_str}"

    reporter_name = request.user.full_name or request.user.username

    meta_info = {
        'status_filter': f"Terpilih ({len(damages_data)} baris)" if selected_ids_str else status_labels.get(status_filter, 'Semua Status'),
        'date_filter': date_filter_label,
        'reporter_name': reporter_name,
    }

    timestamp_str = timezone.localtime().strftime('%Y%m%d_%H%M')

    if export_format == 'pdf':
        buffer = generate_repair_pdf(damages_data, meta_info)
        filename = f"Laporan_Status_Perbaikan_{timestamp_str}.pdf"
        response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    else:
        output = generate_repair_excel(damages_data, meta_info)
        filename = f"Laporan_Status_Perbaikan_{timestamp_str}.xlsx"
        response = HttpResponse(
            output.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
