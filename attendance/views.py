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
        phone_wa = request.POST.get('phone_wa', '').strip()
        if phone_wa and getattr(request.user, 'phone_wa', '') != phone_wa:
            request.user.phone_wa = phone_wa
            request.user.save(update_fields=['phone_wa'])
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
                # Jika profil pengguna belum memiliki foto profil, gunakan foto presensi masuk ini sebagai foto profil
                if not request.user.profile_photo and photo:
                    try:
                        request.user.profile_photo = photo
                        request.user.save(update_fields=['profile_photo'])
                    except Exception:
                        pass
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



def _format_wa_number(phone):
    """
    Mengubah nomor telepon lokal (08xxx) menjadi format internasional (628xxx) untuk tautan wa.me.
    """
    if not phone:
        return ''
    import re
    digits = re.sub(r'[^0-9]', '', str(phone))
    if not digits:
        return ''
    if digits.startswith('0'):
        return '62' + digits[1:]
    if digits.startswith('8'):
        return '62' + digits
    return digits


@login_required
def today_officers_view(request):

    """
    Halaman Menubar 'Petugas Hari Ini':
    Menampilkan daftar petugas jaga hari ini yang diambil dari data presensi:
    - Nama Petugas
    - Shift Jaga
    - No WA / Telepon
    - Foto Bukti Kehadiran
    """
    if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin' or can_view(request.user, 'today_officers')):
        messages.error(request, 'Anda tidak memiliki hak akses untuk melihat daftar Petugas Hari Ini.')
        return redirect('dashboard')

    if request.method == 'POST' and request.POST.get('action') == 'update_phone_wa':
        officer_id = request.POST.get('officer_id')
        new_phone = request.POST.get('phone_wa', '').strip()
        from django.contrib.auth import get_user_model
        UserModel = get_user_model()
        target_user = UserModel.objects.filter(pk=officer_id).first() if officer_id else None
        is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
        if target_user and (is_admin or target_user.id == request.user.id):
            target_user.phone_wa = new_phone
            target_user.save(update_fields=['phone_wa'])
            messages.success(request, f"Nomor WA/Telepon untuk petugas {target_user.full_name or target_user.username} berhasil diperbarui.")
        else:
            messages.error(request, 'Anda tidak memiliki izin untuk mengubah nomor WA/Telepon petugas tersebut.')
        return redirect(request.get_full_path())

    if request.method == 'POST' and request.POST.get('action') == 'update_profile_photo':
        officer_id = request.POST.get('officer_id')
        from django.contrib.auth import get_user_model
        UserModel = get_user_model()
        target_user = UserModel.objects.filter(pk=officer_id).first() if officer_id else None
        is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
        if target_user and (is_admin or target_user.id == request.user.id):
            photo_file = request.FILES.get('profile_photo')
            photo_data = request.POST.get('photo_data', '').strip()
            from accounts.views import _process_profile_photo
            new_photo = _process_profile_photo(photo_file, photo_data, target_user.username)
            if new_photo:
                target_user.profile_photo = new_photo
                target_user.save(update_fields=['profile_photo'])
                messages.success(request, f"Foto profil ID Card petugas {target_user.full_name or target_user.username} berhasil diperbarui.")
            else:
                messages.error(request, 'Gagal mengunggah foto. Pastikan berkas foto valid.')
        else:
            messages.error(request, 'Anda tidak memiliki izin untuk mengubah foto petugas tersebut.')
        return redirect(request.get_full_path())

    import datetime
    today = timezone.localdate()
    date_str = request.GET.get('date', '').strip()
    selected_date = today
    if date_str:
        try:
            selected_date = datetime.date.fromisoformat(date_str)
        except ValueError:
            selected_date = today

    shift_filter = request.GET.get('shift', '').strip()
    status_filter = request.GET.get('status', '').strip()
    search_q = request.GET.get('q', '').strip()

    base_qs = AttendanceSession.objects.select_related('officer').filter(work_date=selected_date).order_by('-departure_at', '-id')

    total_officers = base_qs.count()
    active_officers_count = base_qs.filter(departure_at__isnull=False, return_at__isnull=True).count()
    completed_officers_count = base_qs.filter(return_at__isnull=False).count()

    shift_counts = {
        'Pagi': base_qs.filter(shift='Pagi').count(),
        'Siang': base_qs.filter(shift='Siang').count(),
        'Malam': base_qs.filter(shift='Malam').count(),
        'Full_1': base_qs.filter(shift='Full time 1').count(),
        'Full_2': base_qs.filter(shift='Full time 2').count(),
    }

    qs = base_qs
    if shift_filter:
        qs = qs.filter(shift=shift_filter)
    if status_filter == 'active':
        qs = qs.filter(departure_at__isnull=False, return_at__isnull=True)
    elif status_filter == 'completed':
        qs = qs.filter(return_at__isnull=False)
    if search_q:
        qs = qs.filter(
            Q(officer__full_name__icontains=search_q)
            | Q(officer__username__icontains=search_q)
            | Q(officer__phone_wa__icontains=search_q)
            | Q(shift__icontains=search_q)
        )

    officers_list = list(qs)
    officers_list.sort(key=lambda s: (0 if (s.departure_at and not s.return_at) else 1))

    for s in officers_list:
        s.officer_name = s.officer.full_name or s.officer.username
        s.officer_phone = (s.officer.phone_wa or '').strip()
        s.wa_number = _format_wa_number(s.officer_phone)
        s.is_on_duty = bool(s.departure_at and not s.return_at)
        # 1. Foto Profil Resmi Pengguna (prioritas utama ID CARD)
        s.profile_photo_url = ''
        s.has_profile_photo = False
        if s.officer and getattr(s.officer, 'profile_photo', None):
            try:
                if bool(s.officer.profile_photo):
                    s.profile_photo_url = s.officer.profile_photo.url
                    s.has_profile_photo = True
            except Exception:
                s.profile_photo_url = ''
                s.has_profile_photo = False

        # 2. Foto Presensi Masuk / Pulang
        s.attendance_photo_url = ''
        if s.departure_photo:
            try:
                s.attendance_photo_url = s.departure_photo.url
            except Exception:
                pass
        elif s.return_photo:
            try:
                s.attendance_photo_url = s.return_photo.url
            except Exception:
                pass

        # 3. Foto utama untuk ID Card: diambil dari Foto Profil (fallback ke foto presensi)
        s.photo_url = s.profile_photo_url or s.attendance_photo_url

    resp = render(request, 'attendance/today_officers.html', {
        'today_officers': officers_list,
        'today': today,
        'selected_date': selected_date,
        'is_today': selected_date == today,
        'shift_filter': shift_filter,
        'status_filter': status_filter,
        'search_q': search_q,
        'total_officers': total_officers,
        'active_officers_count': active_officers_count,
        'completed_officers_count': completed_officers_count,
        'shift_counts': shift_counts,
        'shift_choices': AttendanceSession.SHIFT_CHOICES,
        'can_view_table': can_view(request.user, 'tbl_today_officers'),
    })
    return resp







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

    # Ambil parameter filter baik dari GET maupun POST
    start_date = (request.GET.get('start_date') or request.POST.get('start_date') or '').strip()
    end_date = (request.GET.get('end_date') or request.POST.get('end_date') or '').strip()
    date_filter = (request.GET.get('date') or request.POST.get('date') or '').strip()
    shift_filter = (request.GET.get('shift') or request.POST.get('shift') or '').strip()
    officer_filter = (request.GET.get('officer') or request.POST.get('officer') or '').strip()

    # Jika pengguna memilih baris secara spesifik lewat checkbox
    if selected_ids:
        qs = qs.filter(id__in=selected_ids)
    else:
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

    default_reporter_name = (request.user.full_name or request.user.username or 'Petugas').strip()
    reporter_name = (request.POST.get('reporter_name') or request.GET.get('reporter_name') or default_reporter_name).strip()
    reporter_signature = (request.POST.get('reporter_signature') or request.GET.get('reporter_signature') or '').strip()
    kanit_signature = (request.POST.get('kanit_signature') or request.GET.get('kanit_signature') or '').strip()
    show_kanit_raw = request.POST.get('show_kanit_ttd') if 'show_kanit_ttd' in request.POST else request.GET.get('show_kanit_ttd', '1')
    show_kanit_ttd = str(show_kanit_raw).lower() not in ('0', 'false', 'no', 'off')

    meta_info = {
        'period_str': period_str,
        'shift_filter': shift_filter or 'Semua Shift',
        'officer_filter': officer_filter or 'Semua Petugas',
        'total_records': len(attendances_data),
        'reporter_name': reporter_name,
        'reporter_signature': reporter_signature,
        'kanit_signature': kanit_signature,
        'show_kanit_ttd': show_kanit_ttd,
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
