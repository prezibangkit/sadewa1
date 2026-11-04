import base64
import uuid
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.files.base import ContentFile
from django.utils import timezone
from django.db.models import Q
import json
from django.http import HttpResponse, JsonResponse
from django.db import transaction
from .models import AttendanceSession
from .export_utils import prepare_attendance_dict, generate_attendance_excel, generate_attendance_pdf
from access.permissions import can_view, can_do


def _process_attendance_photo(photo_file, photo_data_base64, username, prefix):
    """
    Memproses foto presensi baik dari upload file biasa maupun dari data capture kamera live (Base64).
    """
    if photo_file:
        return photo_file
    if photo_data_base64 and ';base64,' in photo_data_base64:
        try:
            format_part, imgstr = photo_data_base64.split(';base64,')
            ext = 'jpg'
            if 'png' in format_part.lower():
                ext = 'png'
            elif 'jpeg' in format_part.lower():
                ext = 'jpg'
            file_name = f"{username}_{prefix}_{uuid.uuid4().hex[:8]}.{ext}"
            return ContentFile(base64.b64decode(imgstr), name=file_name)
        except Exception:
            return None
    return None


@login_required
def attendance_view(request):
    """
    Halaman Presensi Petugas (Check-In Masuk & Check-Out Pulang dengan Kamera Langsung & GPS Area).
    """
    today = timezone.localdate()
    current_session = AttendanceSession.objects.filter(officer=request.user, work_date=today).first()

    if request.method == 'POST':
        action_type = request.POST.get('action_type')
        shift = request.POST.get('shift', 'Pagi')
        gps = request.POST.get('gps', '').strip()
        location_area = request.POST.get('location_area', '').strip()
        notes = request.POST.get('notes', '').strip()
        photo_file = request.FILES.get('photo') or request.FILES.get('native_photo')
        photo_data = request.POST.get('photo_data', '').strip()

        photo = _process_attendance_photo(photo_file, photo_data, request.user.username, action_type)

        if action_type == 'check_in':
            if current_session:
                messages.warning(request, 'Anda sudah melakukan presensi masuk untuk shift ini hari ini.')
            else:
                if not photo:
                    messages.error(request, 'Gagal: Foto bukti kehadiran wajib diambil langsung melalui kamera perangkat.')
                    return redirect('attendance')

                AttendanceSession.objects.create(
                    officer=request.user,
                    shift=shift,
                    work_date=today,
                    departure_at=timezone.now(),
                    departure_gps=gps,
                    departure_location=location_area,
                    departure_photo=photo,
                    notes=notes
                )
                messages.success(request, 'Presensi masuk berhasil dicatat dengan foto kamera langsung dan titik lokasi GPS akurat!')

        elif action_type == 'check_out':
            if not current_session:
                messages.error(request, 'Belum ada data presensi masuk untuk hari ini.')
            else:
                if not photo and not current_session.return_photo:
                    messages.error(request, 'Gagal: Foto bukti selesai tugas wajib diambil langsung melalui kamera perangkat.')
                    return redirect('attendance')

                current_session.return_at = timezone.now()
                current_session.return_gps = gps
                current_session.return_location = location_area
                if photo:
                    current_session.return_photo = photo
                if notes:
                    current_session.notes = (current_session.notes + "\n" + notes).strip()
                current_session.save()
                messages.success(request, 'Presensi pulang berhasil dicatat dengan foto kamera langsung dan titik lokasi GPS akurat!')

        return redirect('attendance')

    my_attendances = AttendanceSession.objects.filter(officer=request.user).order_by('-work_date', '-departure_at')[:15]
    response = render(request, 'attendance/presensi.html', {
        'current_session': current_session,
        'my_attendances': my_attendances,
        'today': today,
    })
    response['Permissions-Policy'] = 'camera=(self), geolocation=(self)'
    return response


@login_required
def attendance_recap_view(request):
    """
    Halaman Rekap Kehadiran Seluruh Petugas (F-PR-2).
    Mendukung filter periode rentang tanggal (start_date, end_date), shift, dan petugas.
    """
    if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin' or can_view(request.user, 'attendance_recap')):
        messages.error(request, 'Anda tidak memiliki hak akses melihat rekap presensi.')
        return redirect('dashboard')

    # Filter parameters
    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()
    date_filter = request.GET.get('date', '').strip()  # backward compatibility
    shift_filter = request.GET.get('shift', '').strip()
    officer_filter = request.GET.get('officer', '').strip()

    qs = AttendanceSession.objects.select_related('officer').all().order_by('-work_date', '-departure_at')

    # Filter periode tanggal
    if start_date and end_date:
        qs = qs.filter(work_date__gte=start_date, work_date__lte=end_date)
    elif start_date:
        qs = qs.filter(work_date__gte=start_date)
    elif end_date:
        qs = qs.filter(work_date__lte=end_date)
    elif date_filter:
        qs = qs.filter(work_date=date_filter)

    # Filter shift
    if shift_filter:
        qs = qs.filter(shift=shift_filter)

    # Filter petugas
    if officer_filter:
        qs = qs.filter(
            Q(officer__username__icontains=officer_filter) | Q(officer__full_name__icontains=officer_filter)
        )

    total_count = qs.count()
    attendances = qs[:300]

    can_delete = bool(
        request.user.is_superuser or
        str(getattr(request.user, 'role', '')).lower() == 'admin' or
        getattr(request.user, 'is_admin', False) or
        can_do(request.user, 'tbl_attendance_recap', 'delete')
    )

    return render(request, 'attendance/recap.html', {
        'attendances': attendances,
        'total_count': total_count,
        'start_date': start_date,
        'end_date': end_date,
        'date_filter': date_filter,
        'shift_filter': shift_filter,
        'officer_filter': officer_filter,
        'can_delete': can_delete,
    })


@login_required
def attendance_export_view(request):
    """
    Export Rekap Presensi Petugas ke Excel (.xlsx) atau PDF (A4 Landscape):
    - Mendukung pemilihan baris data (selected_ids)
    - Mendukung pemilihan kolom dinamis (columns)
    - Mendukung filter periode tanggal (start_date, end_date), shift, dan nama petugas
    """
    if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin' or can_view(request.user, 'attendance_recap')):
        messages.error(request, 'Anda tidak memiliki hak akses untuk mengekspor rekap presensi.')
        return redirect('dashboard')

    export_format = (request.GET.get('format') or request.POST.get('format') or 'excel').lower()
    include_ttd = str(request.GET.get('include_ttd') or request.POST.get('include_ttd') or '').lower() in ('1', 'true', 'yes', 'on')

    # Kolom yang dipilih
    columns_raw = request.GET.get('columns') or request.POST.get('columns')
    selected_columns = [c.strip() for c in columns_raw.split(',') if c.strip()] if columns_raw else None

    # Baris yang dipilih (selected_ids)
    selected_ids_raw = request.GET.get('selected_ids') or request.POST.get('selected_ids')
    selected_ids = []
    if selected_ids_raw:
        try:
            selected_ids = [int(i.strip()) for i in selected_ids_raw.split(',') if i.strip()]
        except ValueError:
            selected_ids = []

    qs = AttendanceSession.objects.select_related('officer').all().order_by('-work_date', '-departure_at')

    # Jika pengguna memilih baris secara spesifik lewat checkbox
    if selected_ids:
        qs = qs.filter(id__in=selected_ids)
    else:
        # Jika tidak, terapkan filter pencarian yang sedang aktif
        start_date = request.GET.get('start_date', '').strip()
        end_date = request.GET.get('end_date', '').strip()
        date_filter = request.GET.get('date', '').strip()
        shift_filter = request.GET.get('shift', '').strip()
        officer_filter = request.GET.get('officer', '').strip()

        if start_date and end_date:
            qs = qs.filter(work_date__gte=start_date, work_date__lte=end_date)
        elif start_date:
            qs = qs.filter(work_date__gte=start_date)
        elif end_date:
            qs = qs.filter(work_date__lte=end_date)
        elif date_filter:
            qs = qs.filter(work_date=date_filter)

        if shift_filter:
            qs = qs.filter(shift=shift_filter)

        if officer_filter:
            qs = qs.filter(
                Q(officer__username__icontains=officer_filter) | Q(officer__full_name__icontains=officer_filter)
            )

    attendances_data = [prepare_attendance_dict(s) for s in qs]

    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()
    date_filter = request.GET.get('date', '').strip()
    shift_filter = request.GET.get('shift', '').strip()
    officer_filter = request.GET.get('officer', '').strip()

    if start_date and end_date:
        period_str = f"{start_date} s.d {end_date}"
    elif start_date:
        period_str = f"Mulai {start_date}"
    elif end_date:
        period_str = f"Sampai {end_date}"
    elif date_filter:
        period_str = f"Tanggal {date_filter}"
    else:
        period_str = "Semua Periode"

    meta_info = {
        'period_str': period_str,
        'shift_filter': shift_filter or 'Semua Shift',
        'officer_filter': officer_filter or 'Semua Petugas',
        'total_records': len(attendances_data),
    }

    timestamp = timezone.localtime().strftime('%Y%m%d_%H%M%S')

    if export_format == 'pdf':
        pdf_bytes = generate_attendance_pdf(attendances_data, meta_info=meta_info, selected_columns=selected_columns, include_ttd=include_ttd)
        filename = f"Rekap_Presensi_{timestamp}.pdf"
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response
    else:
        excel_bytes = generate_attendance_excel(attendances_data, meta_info=meta_info, selected_columns=selected_columns, include_ttd=include_ttd)
        filename = f"Rekap_Presensi_{timestamp}.xlsx"
        response = HttpResponse(
            excel_bytes,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response


@login_required
def attendance_bulk_delete_view(request):
    """
    Menghapus satu atau beberapa riwayat presensi petugas jaga asrama (bulk delete)
    berdasarkan checklist baris yang dipilih oleh Admin.
    """
    can_delete = bool(
        request.user.is_superuser or
        str(getattr(request.user, 'role', '')).lower() == 'admin' or
        getattr(request.user, 'is_admin', False) or
        can_do(request.user, 'tbl_attendance_recap', 'delete')
    )
    if not can_delete:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'error': 'Hanya Admin yang berwenang menghapus riwayat presensi.'}, status=403)
        messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus riwayat presensi.')
        return redirect('attendance_recap')

    if request.method != 'POST':
        return JsonResponse({'error': 'Metode HTTP tidak diizinkan.'}, status=405)

    # Parse IDs dari JSON body atau form POST data
    ids = []
    if request.content_type == 'application/json' or request.body:
        try:
            body_data = json.loads(request.body.decode('utf-8'))
            if isinstance(body_data, dict):
                ids = body_data.get('ids', [])
        except Exception:
            ids = []

    if not ids:
        ids = request.POST.getlist('ids')
    if not ids and request.POST.get('ids'):
        raw_ids = request.POST.get('ids')
        if isinstance(raw_ids, str):
            ids = [x.strip() for x in raw_ids.split(',') if x.strip()]
        elif isinstance(raw_ids, (list, tuple)):
            ids = raw_ids

    clean_ids = []
    if isinstance(ids, (list, tuple)):
        for item in ids:
            try:
                clean_ids.append(int(item))
            except (ValueError, TypeError):
                continue
    elif isinstance(ids, int):
        clean_ids = [ids]

    if not clean_ids:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
            return JsonResponse({'error': 'Silakan pilih atau checklist minimal satu baris riwayat presensi yang ingin dihapus.'}, status=400)
        messages.error(request, 'Silakan pilih minimal satu baris riwayat presensi yang ingin dihapus.')
        return redirect('attendance_recap')

    with transaction.atomic():
        records = list(AttendanceSession.objects.filter(id__in=clean_ids))
        if not records:
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                return JsonResponse({'error': 'Data riwayat presensi tidak ditemukan atau sudah dihapus.'}, status=404)
            messages.warning(request, 'Tidak ada data presensi yang ditemukan untuk dihapus.')
            return redirect('attendance_recap')

        deleted_count = len(records)
        for rec in records:
            if rec.departure_photo:
                try:
                    rec.departure_photo.delete(save=False)
                except Exception:
                    pass
            if rec.return_photo:
                try:
                    rec.return_photo.delete(save=False)
                except Exception:
                    pass
            rec.delete()

    msg = f"Berhasil menghapus {deleted_count} data riwayat presensi petugas jaga."
    messages.success(request, msg)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
        return JsonResponse({'success': True, 'deleted_count': deleted_count, 'message': msg})

    return redirect('attendance_recap')
