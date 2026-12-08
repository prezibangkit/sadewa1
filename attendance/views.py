import base64
import datetime
import uuid
from django.shortcuts import render, redirect
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.files.base import ContentFile
from django.utils import timezone
from django.db.models import Q
import json
from django.http import HttpResponse, JsonResponse
from django.db import transaction
from types import SimpleNamespace
from .models import (
    AttendanceSession,
    AttendanceGeofenceSetting,
    AttendanceRecapSetting,
    DutySchedulePlan,
    DutySchedulePersonnel,
    DutyScheduleEntry,
    DutyHoliday,
    SCHEME_PRESETS,
    WORK_SHIFT_CODES,
    SHIFT_CODE_TO_ATTENDANCE_SHIFT,
    default_shift_definitions,
    evaluate_attendance_status,
    normalize_allowed_shifts,
)
from .export_utils import prepare_attendance_dict, generate_attendance_excel, generate_attendance_pdf
from .schedule_services import (
    build_default_title,
    build_personnel_effective_pattern,
    build_scheme_description,
    build_schedule_matrix_context,
    compute_balanced_offsets,
    copy_plan_from_previous_month,
    distribute_schedule_entries,
    get_next_month,
    get_officer_schedule_for_date,
    get_officer_upcoming_schedule,
    get_prev_month,
    sync_personnel_schedule,
    SHIFT_BADGE_STYLES,
)
from .schedule_export import generate_schedule_excel, generate_schedule_pdf
from .holidays_id import INDONESIAN_MONTHS, get_month_name_id
from .drive_recall import (
    list_drive_backup_points,
    preview_attendance_from_drive,
    recall_attendance_from_drive,
)
import backup_database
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
    Terintegrasi otomatis dengan Jadwal Piket Asrama terdistribusi berdasarkan akun login.
    """
    today = timezone.localdate()
    now_local = timezone.localtime()
    current_session = AttendanceSession.objects.filter(officer=request.user, work_date=today).first()

    # Dukung check-out untuk Shift Malam / Full time 2 dari kemarin yang masih berjalan hingga pagi ini (< 11:00 WIB)
    if not current_session and now_local.hour < 11:
        yesterday = today - datetime.timedelta(days=1)
        overnight_session = AttendanceSession.objects.filter(
            officer=request.user,
            work_date=yesterday,
            shift__in=(AttendanceSession.SHIFT_MALAM, AttendanceSession.SHIFT_FULL_2),
            departure_at__isnull=False,
            return_at__isnull=True,
        ).first()
        if overnight_session:
            current_session = overnight_session

    today_schedule = get_officer_schedule_for_date(request.user, today)
    upcoming_schedule = get_officer_upcoming_schedule(request.user, today, days=7)
    is_attendance_admin = bool(
        request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
    )
    geofence = AttendanceGeofenceSetting.get_solo()

    if request.method == 'POST':
        action_type = request.POST.get('action_type')

        # Pengaturan Titik Lokasi & Radius Area Presensi (Khusus Admin)
        if action_type == 'update_geofence':
            if not is_attendance_admin:
                messages.error(request, 'Akses ditolak: Hanya Admin yang dapat mengatur titik lokasi & radius presensi.')
                return redirect('attendance')

            is_active = str(request.POST.get('is_active', '')).lower() in ('1', 'true', 'yes', 'on')
            location_name = (request.POST.get('location_name') or '').strip() or 'Asrama BP3 Curug'
            raw_lat = (request.POST.get('latitude') or '').strip().replace(',', '.')
            raw_lon = (request.POST.get('longitude') or '').strip().replace(',', '.')
            raw_coords = (request.POST.get('coords_paste') or '').strip()
            raw_radius = (request.POST.get('radius_meters') or '').strip()

            lat_val = None
            lon_val = None
            if raw_lat and raw_lon:
                try:
                    lat_val = float(raw_lat)
                    lon_val = float(raw_lon)
                except (TypeError, ValueError):
                    messages.error(request, 'Format Latitude / Longitude tidak valid. Gunakan angka desimal, contoh: -6.265432 dan 106.567890.')
                    return redirect('attendance')
            elif raw_coords:
                lat_val, lon_val = AttendanceGeofenceSetting.parse_gps_coords(raw_coords)
                if lat_val is None or lon_val is None:
                    messages.error(request, 'Koordinat / tautan Google Maps tidak dikenali. Contoh: -6.265432, 106.567890')
                    return redirect('attendance')
            elif raw_lat or raw_lon:
                messages.error(request, 'Latitude dan Longitude harus diisi keduanya secara lengkap.')
                return redirect('attendance')

            if lat_val is not None and lon_val is not None:
                if not (-90.0 <= lat_val <= 90.0 and -180.0 <= lon_val <= 180.0):
                    messages.error(request, 'Nilai koordinat di luar jangkauan valid (Latitude -90..90, Longitude -180..180).')
                    return redirect('attendance')

            if is_active and (lat_val is None or lon_val is None):
                messages.error(request, 'Tentukan titik koordinat lokasi (Latitude & Longitude) terlebih dahulu sebelum mengaktifkan pembatasan radius presensi.')
                return redirect('attendance')

            try:
                radius_val = int(raw_radius) if raw_radius else 100
            except (TypeError, ValueError):
                messages.error(request, 'Radius area presensi harus berupa angka bulat (dalam satuan meter).')
                return redirect('attendance')

            if radius_val < 10 or radius_val > 50000:
                messages.error(request, 'Radius area presensi harus antara 10 meter hingga 50.000 meter (50 km).')
                return redirect('attendance')

            geofence.is_active = is_active
            geofence.location_name = location_name
            geofence.latitude = round(lat_val, 6) if lat_val is not None else None
            geofence.longitude = round(lon_val, 6) if lon_val is not None else None
            geofence.radius_meters = radius_val
            geofence.updated_by = request.user
            geofence.save()

            if geofence.is_enforced():
                messages.success(
                    request,
                    f"Pengaturan lokasi presensi disimpan & AKTIF: {geofence.location_name} "
                    f"({geofence.latitude:.6f}, {geofence.longitude:.6f}) dengan radius {geofence.radius_meters} meter."
                )
            else:
                messages.success(
                    request,
                    f"Pengaturan lokasi presensi ({geofence.location_name}) disimpan (status pembatasan radius: Nonaktif)."
                )
            return redirect('attendance')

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
                # Sinkronisasi dan validasi terhadap Jadwal Piket Asrama terdistribusi
                if today_schedule and today_schedule['enforce_attendance']:
                    if today_schedule['is_off_duty']:
                        messages.error(
                            request,
                            'Sesuai Jadwal Piket Asrama, hari ini Anda dijadwalkan Libur / Off Duty (L). '
                            'Hubungi Admin apabila terdapat penyesuaian atau tukar jadwal piket.'
                        )
                        return redirect('attendance')
                    if today_schedule['attendance_shift']:
                        shift = today_schedule['attendance_shift']

                # Validasi Radius Area & Titik Lokasi Presensi (Server-side Geofence)
                geo_ok, geo_dist, geo_err = geofence.check_gps_within_radius(gps)
                if not geo_ok:
                    messages.error(request, geo_err)
                    return redirect('attendance')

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
                messages.success(request, f'Presensi masuk (Shift {shift}) berhasil dicatat dengan foto kamera langsung dan titik lokasi GPS akurat!')

        elif action_type == 'check_out':
            if not current_session:
                messages.error(request, 'Belum ada data presensi masuk untuk hari ini.')
            else:
                # Validasi Radius Area & Titik Lokasi Presensi (Server-side Geofence)
                geo_ok, geo_dist, geo_err = geofence.check_gps_within_radius(gps)
                if not geo_ok:
                    messages.error(request, geo_err)
                    return redirect('attendance')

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
    geofence_config_json = json.dumps({
        'is_active': bool(geofence.is_active),
        'is_enforced': bool(geofence.is_enforced()),
        'location_name': geofence.location_name or 'Asrama BP3 Curug',
        'latitude': geofence.latitude,
        'longitude': geofence.longitude,
        'radius_meters': int(geofence.radius_meters or 100),
    })
    response = render(request, 'attendance/presensi.html', {
        'current_session': current_session,
        'my_attendances': my_attendances,
        'today': today,
        'today_schedule': today_schedule,
        'upcoming_schedule': upcoming_schedule,
        'geofence': geofence,
        'geofence_config_json': geofence_config_json,
        'is_attendance_admin': is_attendance_admin,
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







def _build_recap_rows(
    start_date='',
    end_date='',
    date_filter='',
    shift_filter='',
    officer_filter='',
    tolerance_minutes=15,
    selected_ids=None,
    limit=None,
    now=None,
):
    """
    Menyusun daftar baris Rekap Kehadiran yang menggabungkan:
    1. Sesi presensi tercatat (AttendanceSession) beserta evaluasi keterlambatan / tidak presensi pulang.
    2. Jadwal piket (DutyScheduleEntry) yang masa shift-nya sudah habis namun petugas sama sekali
       belum melakukan presensi berangkat maupun pulang ('Tidak Melakukan Presensi').
    """
    now_local = timezone.localtime(now) if now is not None else timezone.localtime()

    qs = AttendanceSession.objects.select_related('officer').all().order_by('-work_date', '-departure_at')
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

    sessions = list(qs[:limit] if limit else qs)
    existing_keys = set()
    rows = []

    for att in sessions:
        att.status_info = evaluate_attendance_status(
            att.work_date,
            att.shift,
            att.departure_at,
            att.return_at,
            tolerance_minutes=tolerance_minutes,
            now=now_local,
        )
        att.is_absent_schedule = False
        existing_keys.add((att.officer_id, att.work_date))
        rows.append(att)

    # Tambahkan jadwal piket kerja yang masa shift-nya sudah habis tanpa ada catatan presensi
    if not selected_ids:
        sched_qs = DutyScheduleEntry.objects.select_related('officer').filter(
            shift_code__in=WORK_SHIFT_CODES,
            work_date__lte=now_local.date(),
        )
        if start_date and end_date:
            sched_qs = sched_qs.filter(work_date__gte=start_date, work_date__lte=end_date)
        elif start_date:
            sched_qs = sched_qs.filter(work_date__gte=start_date)
        elif end_date:
            sched_qs = sched_qs.filter(work_date__lte=end_date)
        elif date_filter:
            sched_qs = sched_qs.filter(work_date=date_filter)

        if shift_filter:
            matching_codes = [c for c, sname in SHIFT_CODE_TO_ATTENDANCE_SHIFT.items() if sname == shift_filter]
            if matching_codes:
                sched_qs = sched_qs.filter(shift_code__in=matching_codes)
            else:
                sched_qs = sched_qs.none()

        if officer_filter:
            sched_qs = sched_qs.filter(
                Q(officer__username__icontains=officer_filter) | Q(officer__full_name__icontains=officer_filter)
            )

        # Pastikan juga cek AttendanceSession di luar limit jika limit dipakai
        if limit and sessions:
            existing_all_qs = AttendanceSession.objects.all()
            if start_date and end_date:
                existing_all_qs = existing_all_qs.filter(work_date__gte=start_date, work_date__lte=end_date)
            elif start_date:
                existing_all_qs = existing_all_qs.filter(work_date__gte=start_date)
            elif end_date:
                existing_all_qs = existing_all_qs.filter(work_date__lte=end_date)
            elif date_filter:
                existing_all_qs = existing_all_qs.filter(work_date=date_filter)
            existing_keys.update(existing_all_qs.values_list('officer_id', 'work_date'))

        sched_entries = list(sched_qs.order_by('-work_date', 'officer__full_name')[:limit] if limit else sched_qs.order_by('-work_date', 'officer__full_name'))
        seen_absent = set()
        for entry in sched_entries:
            key = (entry.officer_id, entry.work_date)
            if key in existing_keys or key in seen_absent:
                continue
            shift_name = SHIFT_CODE_TO_ATTENDANCE_SHIFT.get(entry.shift_code)
            if not shift_name:
                continue
            st = evaluate_attendance_status(
                entry.work_date,
                shift_name,
                departure_at=None,
                return_at=None,
                tolerance_minutes=tolerance_minutes,
                now=now_local,
            )
            if not st['shift_ended']:
                continue
            seen_absent.add(key)
            absent_row = SimpleNamespace(
                id=None,
                officer=entry.officer,
                officer_id=entry.officer_id,
                work_date=entry.work_date,
                shift=shift_name,
                departure_at=None,
                return_at=None,
                departure_photo=None,
                return_photo=None,
                departure_location='',
                return_location='',
                departure_gps='',
                return_gps='',
                notes='Sesuai jadwal piket, tidak melakukan presensi',
                status_info=st,
                is_absent_schedule=True,
            )
            rows.append(absent_row)

    rows.sort(
        key=lambda r: (
            r.work_date or datetime.date.min,
            timezone.localtime(r.departure_at) if r.departure_at else r.status_info['shift_start'],
        ),
        reverse=True,
    )

    total_count = len(rows)
    if limit:
        rows = rows[:limit]
    return rows, total_count


@login_required
def attendance_recap_view(request):
    """
    Halaman Rekap Kehadiran Seluruh Petugas (F-PR-2).
    Mendukung filter periode rentang tanggal (start_date, end_date), shift, dan petugas,
    pengaturan toleransi keterlambatan oleh Admin, serta deteksi keterlambatan & tidak melakukan presensi.
    """
    if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin' or can_view(request.user, 'attendance_recap')):
        messages.error(request, 'Anda tidak memiliki hak akses melihat rekap presensi.')
        return redirect('dashboard')

    is_recap_admin = bool(
        request.user.is_superuser
        or str(getattr(request.user, 'role', '')).lower() == 'admin'
        or getattr(request.user, 'is_admin', False)
    )
    recap_setting = AttendanceRecapSetting.get_solo()

    if request.method == 'POST' and request.POST.get('action') == 'update_tolerance':
        if not is_recap_admin:
            messages.error(request, 'Akses ditolak: Hanya Admin yang dapat mengatur toleransi keterlambatan presensi.')
            return redirect('attendance_recap')

        raw_tol = (request.POST.get('late_tolerance_minutes') or '').strip()
        try:
            tol_val = int(raw_tol)
        except (TypeError, ValueError):
            messages.error(request, 'Toleransi keterlambatan harus berupa angka bulat (dalam satuan menit).')
            return redirect(request.get_full_path())

        if tol_val < 0 or tol_val > 480:
            messages.error(request, 'Toleransi keterlambatan harus antara 0 hingga 480 menit (8 jam).')
            return redirect(request.get_full_path())

        recap_setting.late_tolerance_minutes = tol_val
        recap_setting.updated_by = request.user
        recap_setting.save()
        messages.success(
            request,
            f'Toleransi keterlambatan presensi berhasil diperbarui menjadi {tol_val} menit.'
        )
        return redirect(request.get_full_path())

    # Filter parameters
    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()
    date_filter = request.GET.get('date', '').strip()  # backward compatibility
    shift_filter = request.GET.get('shift', '').strip()
    officer_filter = request.GET.get('officer', '').strip()

    attendances, total_count = _build_recap_rows(
        start_date=start_date,
        end_date=end_date,
        date_filter=date_filter,
        shift_filter=shift_filter,
        officer_filter=officer_filter,
        tolerance_minutes=recap_setting.late_tolerance_minutes,
        limit=300,
    )

    late_count = sum(1 for a in attendances if a.status_info.get('is_late'))
    missing_count = sum(
        1 for a in attendances
        if a.status_info.get('departure_missing') or a.status_info.get('return_missing')
    )

    can_delete = bool(
        is_recap_admin or
        can_do(request.user, 'tbl_attendance_recap', 'delete')
    )
    can_recall_drive = _can_recall_attendance_drive(request.user)

    return render(request, 'attendance/recap.html', {
        'attendances': attendances,
        'total_count': total_count,
        'late_count': late_count,
        'missing_count': missing_count,
        'recap_setting': recap_setting,
        'is_recap_admin': is_recap_admin,
        'start_date': start_date,
        'end_date': end_date,
        'date_filter': date_filter,
        'shift_filter': shift_filter,
        'officer_filter': officer_filter,
        'can_delete': can_delete,
        'can_recall_drive': can_recall_drive,
        'gdrive_folder_url': f'https://drive.google.com/drive/folders/{backup_database.GDRIVE_FOLDER_ID}',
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

    # Ambil parameter filter baik dari GET maupun POST
    start_date = (request.GET.get('start_date') or request.POST.get('start_date') or '').strip()
    end_date = (request.GET.get('end_date') or request.POST.get('end_date') or '').strip()
    date_filter = (request.GET.get('date') or request.POST.get('date') or '').strip()
    shift_filter = (request.GET.get('shift') or request.POST.get('shift') or '').strip()
    officer_filter = (request.GET.get('officer') or request.POST.get('officer') or '').strip()

    recap_setting = AttendanceRecapSetting.get_solo()
    recap_rows, _ = _build_recap_rows(
        start_date=start_date,
        end_date=end_date,
        date_filter=date_filter,
        shift_filter=shift_filter,
        officer_filter=officer_filter,
        tolerance_minutes=recap_setting.late_tolerance_minutes,
        selected_ids=selected_ids or None,
    )
    attendances_data = [
        prepare_attendance_dict(s, tolerance_minutes=recap_setting.late_tolerance_minutes)
        for s in recap_rows
    ]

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


# =============================================================================
# RECALL REKAP PRESENSI DARI DATABASE GOOGLE DRIVE
# =============================================================================

def _can_recall_attendance_drive(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return bool(
        user.is_superuser
        or str(getattr(user, 'role', '')).lower() == 'admin'
        or getattr(user, 'is_admin', False)
        or can_do(user, 'tbl_attendance_recap', 'add')
        or can_do(user, 'tbl_attendance_recap', 'edit')
    )


@login_required
def attendance_drive_catalog_api(request):
    """Mengambil daftar titik backup Database di Google Drive untuk Recall Rekap Presensi."""
    if not _can_recall_attendance_drive(request.user):
        return JsonResponse({'success': False, 'error': 'Anda tidak memiliki izin untuk melakukan Recall dari Google Drive.'}, status=403)

    deep = str(request.GET.get('deep', '1')).lower() not in ('0', 'false', 'no')
    try:
        data = list_drive_backup_points(include_deep_metadata=deep, max_inspect=15)
        return JsonResponse({
            'success': True,
            'folder_id': data['folder_id'],
            'folder_url': data['folder_url'],
            'local_hostname': data['local_hostname'],
            'db_backups': data['db_backups'],
        })
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=500)


@login_required
def attendance_drive_preview_api(request):
    """Pratinjau isi tabel Rekap Presensi dari satu arsip backup Database di Google Drive."""
    if not _can_recall_attendance_drive(request.user):
        return JsonResponse({'success': False, 'error': 'Anda tidak memiliki izin untuk melihat pratinjau Recall Drive.'}, status=403)

    file_id = (request.GET.get('file_id') or '').strip() or None
    backup_name = (request.GET.get('backup_name') or '').strip() or None
    start_date = (request.GET.get('start_date') or '').strip()
    end_date = (request.GET.get('end_date') or '').strip()
    shift_filter = (request.GET.get('shift') or '').strip()
    officer_filter = (request.GET.get('officer') or '').strip()

    try:
        preview = preview_attendance_from_drive(
            file_id=file_id,
            backup_name=backup_name,
            start_date=start_date,
            end_date=end_date,
            shift=shift_filter,
            officer=officer_filter,
        )
        return JsonResponse({
            'success': True,
            'backup_info': preview['backup_info'],
            'summary': preview['summary'],
            'records': preview['records'],
        })
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=500)


@login_required
def attendance_drive_recall_execute_api(request):
    """
    Mengeksekusi Recall Rekap Presensi (AttendanceSession + Foto Presensi)
    dari arsip backup Database & Media Google Drive tanpa menimpa tabel lain.
    """
    if not _can_recall_attendance_drive(request.user):
        return JsonResponse({'success': False, 'error': 'Anda tidak memiliki izin untuk melakukan Recall Rekap Presensi.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Metode HTTP harus POST.'}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else request.POST
    except Exception:
        payload = request.POST

    file_id = (payload.get('file_id') or '').strip() or None
    backup_name = (payload.get('backup_name') or '').strip() or None
    mode = (payload.get('mode') or 'merge').strip().lower()
    start_date = (payload.get('start_date') or '').strip()
    end_date = (payload.get('end_date') or '').strip()
    shift_filter = (payload.get('shift') or '').strip()
    officer_filter = (payload.get('officer') or '').strip()
    include_photos = str(payload.get('include_photos', '1')).lower() not in ('0', 'false', 'no')

    raw_keys = payload.get('selected_keys')
    if isinstance(raw_keys, str):
        selected_keys = [k.strip() for k in raw_keys.split(',') if k.strip()]
    elif isinstance(raw_keys, (list, tuple)):
        selected_keys = [str(k).strip() for k in raw_keys if str(k).strip()]
    else:
        selected_keys = None

    try:
        result = recall_attendance_from_drive(
            file_id=file_id,
            backup_name=backup_name,
            selected_keys=selected_keys,
            mode=mode,
            start_date=start_date,
            end_date=end_date,
            shift=shift_filter,
            officer=officer_filter,
            include_photos=include_photos,
        )
        if result.get('success'):
            messages.success(request, result.get('message', 'Recall Rekap Presensi dari Google Drive berhasil!'))
        return JsonResponse(result)
    except Exception as exc:
        return JsonResponse({'success': False, 'error': str(exc)}, status=500)


# =============================================================================
# MENU: JADWAL PIKET ASRAMA
# =============================================================================

def _is_schedule_admin(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return bool(
        user.is_superuser
        or str(getattr(user, 'role', '')).lower() == 'admin'
        or getattr(user, 'is_admin', False)
    )


def _parse_year_month(request):
    today = timezone.localdate()
    try:
        year = int(request.GET.get('year') or request.POST.get('year') or today.year)
    except (TypeError, ValueError):
        year = today.year
    try:
        month = int(request.GET.get('month') or request.POST.get('month') or today.month)
    except (TypeError, ValueError):
        month = today.month
    year = max(2020, min(2100, year))
    month = max(1, min(12, month))
    return year, month


def _get_or_create_plan(year, month, user=None):
    plan, created = DutySchedulePlan.objects.get_or_create(
        year=year,
        month=month,
        defaults={
            'title': build_default_title(year, month),
            'scheme_preset': '3_shift_6_2',
            'scheme_description': build_scheme_description('3_shift_6_2', 0),
            'rotation_pattern': SCHEME_PRESETS['3_shift_6_2']['pattern'],
            'shift_definitions': default_shift_definitions(),
            'enforce_attendance': True,
            'updated_by': user,
        },
    )
    return plan, created


def _refresh_plan_description_if_preset(plan):
    if plan.scheme_preset != 'custom':
        count = plan.personnel.count()
        plan.scheme_description = build_scheme_description(plan.scheme_preset, count, plan.rotation_pattern)
        plan.save(update_fields=['scheme_description', 'updated_at'])


@login_required
def duty_schedule_view(request):
    """
    Halaman Utama Menu 'Jadwal Piket Asrama':
    - Menampilkan matriks jadwal bulanan lengkap dengan Cek Shift, Tanggal Merah/Hari Libur Nasional otomatis,
      Footer total per personel, Keterangan kode & jam kerja, serta Rekapitulasi Beban Kerja Personil.
    - Admin dapat mengubah skema jadwal & pola rotasi, menambah/mengubah/mengganti/menghapus personel berdasarkan akun,
      mengelola tanggal merah kustom, dan mengedit sel shift langsung.
    - Jadwal terdistribusi otomatis ke setiap akun yang dipilih dan langsung terhubung dengan Presensi Petugas.
    """
    is_admin = _is_schedule_admin(request.user)
    if not (is_admin or can_view(request.user, 'duty_schedule')):
        messages.error(request, 'Anda tidak memiliki hak akses untuk melihat Jadwal Piket Asrama.')
        return redirect('dashboard')

    year, month = _parse_year_month(request)
    allowed_modals = {'personnelModal', 'schemeModal', 'holidayModal', 'generateModal'}
    keep_modal = (request.POST.get('keep_modal') or '').strip() if request.method == 'POST' else ''
    if keep_modal not in allowed_modals:
        keep_modal = ''
    schedule_url = f"{request.path}?year={year}&month={month}"
    if keep_modal:
        schedule_url += f"&open_modal={keep_modal}"
    UserModel = get_user_model()

    # =========================================================================
    # PENANGANAN AKSI ADMIN (POST)
    # =========================================================================
    if request.method == 'POST':
        if not is_admin:
            messages.error(request, 'Hanya Admin yang berwenang mengubah skema, personel, atau jadwal piket asrama.')
            return redirect(schedule_url)

        action = (request.POST.get('action') or '').strip()

        # 1. Simpan / Ubah Skema Jadwal & Pola Rotasi
        if action == 'save_scheme':
            plan, _ = _get_or_create_plan(year, month, user=request.user)
            preset = (request.POST.get('scheme_preset') or '3_shift_6_2').strip()
            if preset not in SCHEME_PRESETS:
                preset = 'custom'

            title = (request.POST.get('title') or '').strip() or build_default_title(year, month)
            raw_pattern = (request.POST.get('rotation_pattern') or '').strip().upper()
            if not raw_pattern:
                raw_pattern = SCHEME_PRESETS[preset]['pattern']

            # Perbarui definisi jam kerja shift jika diubah Admin
            defs = plan.get_shift_definitions()
            for code in ('P', 'S', 'M', 'F1', 'F2', 'L'):
                t_val = request.POST.get(f'time_{code}')
                h_val = request.POST.get(f'hours_{code}')
                if t_val is not None and t_val.strip():
                    defs[code]['time'] = t_val.strip()
                if h_val is not None and h_val.strip() != '':
                    try:
                        defs[code]['hours'] = max(0, min(24, int(h_val)))
                    except ValueError:
                        pass

            # Validasi kode pola terhadap shift_definitions
            valid_codes = set(defs.keys())
            cleaned_tokens = [c.strip().upper() for c in raw_pattern.replace(' ', ',').split(',') if c.strip()]
            cleaned_tokens = [c for c in cleaned_tokens if c in valid_codes]
            if not cleaned_tokens:
                messages.error(request, 'Pola rotasi tidak valid. Gunakan kode shift yang tersedia (contoh: P,P,S,S,M,M,L,L).')
                return redirect(schedule_url)

            pattern_str = ','.join(cleaned_tokens)
            custom_desc = (request.POST.get('scheme_description') or '').strip()
            p_count = plan.personnel.count()
            if preset != 'custom' and not custom_desc:
                desc = build_scheme_description(preset, p_count, pattern_str)
            else:
                desc = custom_desc or build_scheme_description(preset, p_count, pattern_str)

            plan.title = title
            plan.scheme_preset = preset
            plan.scheme_description = desc
            plan.rotation_pattern = pattern_str
            plan.shift_definitions = defs
            plan.enforce_attendance = request.POST.get('enforce_attendance') in ('on', '1', 'true', 'True')
            plan.avoid_morning_on_weekdays = request.POST.get('avoid_morning_on_weekdays') in ('on', '1', 'true', 'True')

            if 'has_shift_quotas_field' in request.POST or any(f'quota_{c}' in request.POST for c in WORK_SHIFT_CODES):
                new_quotas = {}
                for code in WORK_SHIFT_CODES:
                    q_raw = (request.POST.get(f'quota_{code}') or '').strip()
                    if q_raw != '':
                        try:
                            new_quotas[code] = max(0, min(100, int(q_raw)))
                        except ValueError:
                            pass
                plan.shift_quotas = new_quotas

            plan.notes = (request.POST.get('notes') or '').strip()
            plan.updated_by = request.user
            plan.save()

            apply_now = request.POST.get('apply_now', '1') in ('on', '1', 'true', 'True')
            rebalance = request.POST.get('rebalance_offsets') in ('on', '1', 'true', 'True')
            overwrite_manual = request.POST.get('overwrite_manual', '1') in ('on', '1', 'true', 'True')
            if apply_now and plan.personnel.exists():
                distribute_schedule_entries(
                    plan,
                    overwrite_manual=overwrite_manual,
                    rebalance_offsets=rebalance,
                )
                messages.success(request, f'Skema jadwal bulan {get_month_name_id(month)} {year} berhasil diperbarui dan langsung didistribusikan ke seluruh akun personel!')
            else:
                messages.success(request, f'Pengaturan skema jadwal bulan {get_month_name_id(month)} {year} berhasil disimpan.')
            return redirect(schedule_url)

        # 2. Tambah Personel (satu atau banyak akun sekaligus)
        elif action == 'add_personnel':
            officer_ids = request.POST.getlist('officer_ids')
            single_id = request.POST.get('officer_id')
            if single_id and single_id not in officer_ids:
                officer_ids.append(single_id)

            clean_ids = []
            for oid in officer_ids:
                try:
                    clean_ids.append(int(oid))
                except (TypeError, ValueError):
                    continue

            if not clean_ids:
                messages.error(request, 'Silakan pilih minimal satu akun personel yang akan ditambahkan.')
                return redirect(schedule_url)

            plan, _ = _get_or_create_plan(year, month, user=request.user)
            pattern = plan.get_pattern_list()
            cycle_len = len(pattern)
            existing_ids = set(plan.personnel.values_list('officer_id', flat=True))
            next_order = plan.personnel.count()
            display_name_override = (request.POST.get('display_name') or '').strip() if len(clean_ids) == 1 else ''
            rebalance_after = request.POST.get('rebalance_after') in ('on', '1', 'true', 'True')

            added = 0
            users_to_add = list(UserModel.objects.filter(id__in=clean_ids, status='active'))
            # Pertahankan urutan pilihan
            user_by_id = {u.id: u for u in users_to_add}
            with transaction.atomic():
                for oid in clean_ids:
                    u = user_by_id.get(oid)
                    if not u or u.id in existing_ids:
                        continue

                    raw_shifts = request.POST.getlist(f'allowed_shifts_{oid}')
                    if not raw_shifts and len(clean_ids) == 1:
                        raw_shifts = request.POST.getlist('allowed_shifts')
                    if len(raw_shifts) == 1 and ',' in raw_shifts[0]:
                        raw_shifts = raw_shifts[0]
                    allowed_shifts_str = normalize_allowed_shifts(raw_shifts)
                    eff_len = len(build_personnel_effective_pattern(pattern, allowed_shifts_str))

                    custom_offset = request.POST.get('rotation_offset')
                    if len(clean_ids) == 1 and custom_offset is not None and custom_offset.strip() != '':
                        try:
                            off_val = int(custom_offset) % eff_len
                        except ValueError:
                            off_val = next_order % eff_len
                    else:
                        off_val = next_order % eff_len

                    p_obj = DutySchedulePersonnel.objects.create(
                        plan=plan,
                        officer=u,
                        display_name=display_name_override,
                        order=next_order,
                        rotation_offset=off_val,
                        allowed_shifts=allowed_shifts_str,
                    )
                    if not rebalance_after:
                        sync_personnel_schedule(plan, p_obj)
                    existing_ids.add(u.id)
                    next_order += 1
                    added += 1

                if added > 0:
                    _refresh_plan_description_if_preset(plan)
                    if rebalance_after:
                        distribute_schedule_entries(plan, overwrite_manual=True, rebalance_offsets=True)

            if added > 0:
                messages.success(request, f'Berhasil menambahkan {added} akun personel dan mendistribusikan jadwal piket otomatis ke akun tersebut.')
            else:
                messages.warning(request, 'Akun yang dipilih sudah terdaftar pada jadwal bulan ini.')
            return redirect(schedule_url)

        # 3. Ubah / Ganti Akun / Ubah Offset / Ubah Shift / Ubah Urutan Personel
        elif action == 'update_personnel':
            personnel_id = request.POST.get('personnel_id')
            p_obj = DutySchedulePersonnel.objects.select_related('plan', 'officer').filter(id=personnel_id).first()
            if not p_obj:
                messages.error(request, 'Data personel jadwal tidak ditemukan.')
                return redirect(schedule_url)

            plan = p_obj.plan
            pattern = plan.get_pattern_list()
            new_officer_id = request.POST.get('officer_id')
            new_display_name = (request.POST.get('display_name') or '').strip()
            new_offset_raw = request.POST.get('rotation_offset')
            move_dir = (request.POST.get('move_dir') or '').strip()

            with transaction.atomic():
                if move_dir in ('up', 'down'):
                    ordered = list(plan.personnel.order_by('order', 'id'))
                    idx = next((i for i, item in enumerate(ordered) if item.id == p_obj.id), None)
                    if idx is not None:
                        swap_idx = idx - 1 if move_dir == 'up' else idx + 1
                        if 0 <= swap_idx < len(ordered):
                            ordered[idx], ordered[swap_idx] = ordered[swap_idx], ordered[idx]
                            for new_ord, item in enumerate(ordered):
                                if item.order != new_ord:
                                    item.order = new_ord
                                    item.save(update_fields=['order'])
                    messages.success(request, f'Urutan kolom personel {p_obj.label_name} berhasil diperbarui.')
                    return redirect(schedule_url)

                old_officer_id = p_obj.officer_id
                officer_changed = False
                if new_officer_id:
                    try:
                        new_oid = int(new_officer_id)
                        if new_oid != old_officer_id:
                            if plan.personnel.filter(officer_id=new_oid).exclude(id=p_obj.id).exists():
                                messages.error(request, 'Gagal: Akun pengganti sudah terdaftar pada jadwal bulan ini.')
                                return redirect(schedule_url)
                            new_user = UserModel.objects.filter(id=new_oid, status='active').first()
                            if not new_user:
                                messages.error(request, 'Akun pengganti tidak ditemukan atau tidak aktif.')
                                return redirect(schedule_url)
                            p_obj.officer = new_user
                            officer_changed = True
                    except ValueError:
                        pass

                p_obj.display_name = new_display_name

                shifts_changed = False
                if 'has_allowed_shifts_field' in request.POST or 'allowed_shifts' in request.POST:
                    raw_shifts = request.POST.getlist('allowed_shifts')
                    if len(raw_shifts) == 1 and ',' in raw_shifts[0]:
                        raw_shifts = raw_shifts[0]
                    new_allowed = normalize_allowed_shifts(raw_shifts)
                    if new_allowed != (p_obj.allowed_shifts or ''):
                        p_obj.allowed_shifts = new_allowed
                        shifts_changed = True

                eff_len = len(build_personnel_effective_pattern(pattern, p_obj.get_allowed_shifts_list()))
                offset_changed = False
                if new_offset_raw is not None and new_offset_raw.strip() != '':
                    try:
                        new_off = int(new_offset_raw) % eff_len
                        if new_off != p_obj.rotation_offset:
                            p_obj.rotation_offset = new_off
                            offset_changed = True
                    except ValueError:
                        pass
                elif shifts_changed and p_obj.rotation_offset >= eff_len:
                    p_obj.rotation_offset = p_obj.rotation_offset % eff_len

                p_obj.save()

                if officer_changed:
                    # Pindahkan seluruh entri jadwal dari akun lama ke akun baru sehingga langsung terdistribusi ke akun pengganti
                    DutyScheduleEntry.objects.filter(plan=plan, personnel=p_obj).update(officer=p_obj.officer)
                if shifts_changed or offset_changed or not DutyScheduleEntry.objects.filter(plan=plan, personnel=p_obj).exists():
                    sync_personnel_schedule(plan, p_obj)

            messages.success(
                request,
                f'Data personel "{p_obj.label_name}" (Shift: {p_obj.allowed_shifts_display}) berhasil diperbarui dan disinkronkan ke akun.'
            )
            return redirect(schedule_url)

        # 4. Hapus Personel dari Jadwal Bulan Ini
        elif action == 'remove_personnel':
            personnel_id = request.POST.get('personnel_id')
            p_obj = DutySchedulePersonnel.objects.select_related('plan', 'officer').filter(id=personnel_id).first()
            if p_obj:
                plan = p_obj.plan
                name = p_obj.label_name
                with transaction.atomic():
                    p_obj.delete()
                    # Rapikan ulang urutan
                    for idx, item in enumerate(plan.personnel.order_by('order', 'id')):
                        if item.order != idx:
                            item.order = idx
                            item.save(update_fields=['order'])
                    _refresh_plan_description_if_preset(plan)
                    if plan.has_shift_quotas() and plan.personnel.exists():
                        distribute_schedule_entries(plan, overwrite_manual=False)
                messages.success(request, f'Personel "{name}" berhasil dihapus dari jadwal bulan {get_month_name_id(month)} {year}.')
            return redirect(schedule_url)

        # 5. Generate & Distribusikan Ulang Jadwal Otomatis
        elif action == 'auto_generate':
            plan = DutySchedulePlan.objects.filter(year=year, month=month).first()
            if not plan or not plan.personnel.exists():
                messages.warning(request, 'Tambahkan minimal satu personel terlebih dahulu sebelum mendistribusikan jadwal.')
                return redirect(schedule_url)
            rebalance = request.POST.get('rebalance_offsets') in ('on', '1', 'true', 'True')
            continue_prev = request.POST.get('continue_from_prev') in ('on', '1', 'true', 'True')
            overwrite_manual = request.POST.get('overwrite_manual', '1') in ('on', '1', 'true', 'True')
            total_cells = distribute_schedule_entries(
                plan,
                overwrite_manual=overwrite_manual,
                rebalance_offsets=rebalance,
                continue_from_prev=continue_prev,
            )
            plan.updated_by = request.user
            plan.save(update_fields=['updated_by', 'updated_at'])
            messages.success(
                request,
                f'Jadwal piket bulan {get_month_name_id(month)} {year} ({total_cells} entri shift) berhasil didistribusikan otomatis ke seluruh akun personel!'
            )
            return redirect(schedule_url)

        # 6. Salin Skema & Personel dari Bulan Sebelumnya
        elif action == 'copy_prev_month':
            continue_rot = request.POST.get('continue_rotation', '1') in ('on', '1', 'true', 'True')
            plan, err = copy_plan_from_previous_month(year, month, user=request.user, continue_rotation=continue_rot)
            if err:
                messages.warning(request, err)
            else:
                messages.success(
                    request,
                    f'Skema dan personel dari bulan sebelumnya berhasil disalin & didistribusikan otomatis ke bulan {get_month_name_id(month)} {year}!'
                )
            return redirect(schedule_url)

        # 7. Muat Cepat Personel Petugas & CS Aktif (Inisialisasi 1 Klik)
        elif action == 'quick_seed_officers':
            plan, _ = _get_or_create_plan(year, month, user=request.user)
            candidates = list(
                UserModel.objects.filter(status='active', role__in=['Petugas', 'CS'])
                .exclude(username__icontains='test')
                .order_by('role', 'full_name', 'username')[:8]
            )
            if not candidates:
                messages.warning(request, 'Tidak ditemukan akun aktif dengan peran Petugas atau CS.')
                return redirect(schedule_url)
            existing_ids = set(plan.personnel.values_list('officer_id', flat=True))
            next_ord = plan.personnel.count()
            added = 0
            with transaction.atomic():
                for u in candidates:
                    if u.id in existing_ids:
                        continue
                    DutySchedulePersonnel.objects.create(
                        plan=plan,
                        officer=u,
                        display_name='',
                        order=next_ord,
                        rotation_offset=next_ord,
                    )
                    next_ord += 1
                    added += 1
                _refresh_plan_description_if_preset(plan)
                distribute_schedule_entries(plan, overwrite_manual=True, rebalance_offsets=True)
            messages.success(request, f'Berhasil memuat {added} akun personel aktif dan mendistribusikan jadwal shift otomatis!')
            return redirect(schedule_url)

        # 8. Tambah / Ubah Tanggal Merah / Hari Libur Kustom
        elif action == 'save_holiday':
            h_date_str = (request.POST.get('holiday_date') or '').strip()
            h_name = (request.POST.get('holiday_name') or '').strip()
            h_cat = (request.POST.get('holiday_category') or DutyHoliday.CATEGORY_NASIONAL).strip()
            if not h_date_str or not h_name:
                messages.error(request, 'Tanggal dan nama hari libur wajib diisi.')
                return redirect(schedule_url)
            try:
                h_date = datetime.date.fromisoformat(h_date_str)
            except ValueError:
                messages.error(request, 'Format tanggal hari libur tidak valid.')
                return redirect(schedule_url)

            if h_cat not in (DutyHoliday.CATEGORY_NASIONAL, DutyHoliday.CATEGORY_CUTI, DutyHoliday.CATEGORY_LOKAL):
                h_cat = DutyHoliday.CATEGORY_NASIONAL

            DutyHoliday.objects.update_or_create(
                holiday_date=h_date,
                defaults={
                    'name': h_name,
                    'category': h_cat,
                    'is_active': True,
                    'created_by': request.user,
                },
            )
            # Jika aturan "Hindari Shift Pagi selain Sabtu, Minggu & Tanggal Merah" aktif, sinkronkan ulang otomatis
            affected_plan = DutySchedulePlan.objects.filter(year=h_date.year, month=h_date.month, avoid_morning_on_weekdays=True).first()
            if affected_plan and affected_plan.personnel.exists():
                distribute_schedule_entries(affected_plan, overwrite_manual=False)
            messages.success(request, f'Tanggal merah "{h_name}" ({h_date.strftime("%d/%m/%Y")}) berhasil disimpan.')
            return redirect(f"{request.path}?year={h_date.year}&month={h_date.month}")

        # 9. Hapus / Nonaktifkan Tanggal Merah pada Tanggal Tertentu
        elif action == 'delete_holiday':
            h_date_str = (request.POST.get('holiday_date') or '').strip()
            h_source = (request.POST.get('holiday_source') or 'custom').strip()
            try:
                h_date = datetime.date.fromisoformat(h_date_str)
            except ValueError:
                messages.error(request, 'Tanggal tidak valid.')
                return redirect(schedule_url)

            if h_source == 'auto':
                # Tandai libur bawaan sebagai nonaktif di DB agar tidak tampil
                DutyHoliday.objects.update_or_create(
                    holiday_date=h_date,
                    defaults={
                        'name': 'Dinonaktifkan',
                        'category': DutyHoliday.CATEGORY_NASIONAL,
                        'is_active': False,
                        'created_by': request.user,
                    },
                )
                msg_del = f'Tanggal merah otomatis pada {h_date.strftime("%d/%m/%Y")} telah disembunyikan.'
            else:
                DutyHoliday.objects.filter(holiday_date=h_date).delete()
                msg_del = f'Tanggal merah kustom pada {h_date.strftime("%d/%m/%Y")} berhasil dihapus.'

            affected_plan = DutySchedulePlan.objects.filter(year=h_date.year, month=h_date.month, avoid_morning_on_weekdays=True).first()
            if affected_plan and affected_plan.personnel.exists():
                distribute_schedule_entries(affected_plan, overwrite_manual=False)
            messages.success(request, msg_del)
            return redirect(schedule_url)

    # =========================================================================
    # PERSIAPAN DATA TAMPILAN (GET)
    # =========================================================================
    plan = DutySchedulePlan.objects.filter(year=year, month=month).first()
    ctx = build_schedule_matrix_context(plan, year, month, current_user=request.user)

    prev_y, prev_m = get_prev_month(year, month)
    next_y, next_m = get_next_month(year, month)
    has_prev_plan = DutySchedulePlan.objects.filter(year=prev_y, month=prev_m).exists()

    # Daftar akun aktif yang bisa dipilih Admin sebagai personel jadwal piket
    all_active_users = list(
        UserModel.objects.filter(status='active')
        .exclude(role__in=['Viewer'])
        .order_by('role', 'full_name', 'username')
    )
    assigned_ids = {p.officer_id for p in ctx['personnel_list']}
    available_users = [u for u in all_active_users if u.id not in assigned_ids]

    # Jadwal 7 hari ke depan milik user yang login (untuk kartu personal)
    today = timezone.localdate()
    my_upcoming = get_officer_upcoming_schedule(request.user, today, days=7)
    my_today_schedule = get_officer_schedule_for_date(request.user, today)

    # Daftar pilihan tahun & bulan
    base_year = today.year
    year_choices = list(range(min(2024, base_year - 2), max(2031, base_year + 5)))
    month_choices = [(m, INDONESIAN_MONTHS[m]) for m in range(1, 13)]

    view_mode = (request.GET.get('view') or 'all').strip()
    if view_mode not in ('all', 'mine'):
        view_mode = 'all'

    open_modal = (request.GET.get('open_modal') or '').strip() if is_admin else ''
    if open_modal not in allowed_modals:
        open_modal = ''

    presets_json = json.dumps(SCHEME_PRESETS)

    ctx.update({
        'is_admin': is_admin,
        'open_modal': open_modal,
        'prev_year': prev_y,
        'prev_month': prev_m,
        'next_year': next_y,
        'next_month': next_m,
        'has_prev_plan': has_prev_plan,
        'year_choices': year_choices,
        'month_choices': month_choices,
        'all_active_users': all_active_users,
        'available_users': available_users,
        'scheme_presets': SCHEME_PRESETS,
        'presets_json': presets_json,
        'my_upcoming': my_upcoming,
        'my_today_schedule': my_today_schedule,
        'view_mode': view_mode,
        'shift_badge_styles': SHIFT_BADGE_STYLES,
        'shift_codes_all': ['P', 'S', 'M', 'F1', 'F2', 'L'],
    })
    return render(request, 'attendance/duty_schedule.html', ctx)


@login_required
def duty_schedule_update_cell_view(request):
    """
    Endpoint AJAX bagi Admin untuk mengubah shift satu sel (1 personel pada 1 tanggal)
    secara instan di matriks Jadwal Piket Asrama.
    """
    if not _is_schedule_admin(request.user):
        return JsonResponse({'error': 'Hanya Admin yang dapat mengubah sel jadwal piket.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Metode HTTP harus POST.'}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else request.POST
    except Exception:
        payload = request.POST

    try:
        year = int(payload.get('year'))
        month = int(payload.get('month'))
        officer_id = int(payload.get('officer_id'))
        work_date = datetime.date.fromisoformat(str(payload.get('work_date')))
    except Exception:
        return JsonResponse({'error': 'Parameter tanggal atau personel tidak valid.'}, status=400)

    shift_code = str(payload.get('shift_code') or '').strip().upper()
    valid_codes = {'P', 'S', 'M', 'F1', 'F2', 'L'}
    if shift_code not in valid_codes:
        return JsonResponse({'error': f'Kode shift "{shift_code}" tidak dikenali.'}, status=400)

    plan = DutySchedulePlan.objects.filter(year=year, month=month).first()
    if not plan:
        return JsonResponse({'error': 'Rencana jadwal bulan tersebut tidak ditemukan.'}, status=404)

    personnel = DutySchedulePersonnel.objects.filter(plan=plan, officer_id=officer_id).first()
    if not personnel:
        return JsonResponse({'error': 'Personel tidak terdaftar pada jadwal bulan tersebut.'}, status=404)

    entry, _ = DutyScheduleEntry.objects.update_or_create(
        plan=plan,
        officer_id=officer_id,
        work_date=work_date,
        defaults={
            'personnel': personnel,
            'shift_code': shift_code,
            'is_manual_override': True,
        },
    )

    # Hitung ulang ringkasan baris tanggal tersebut & total kolom personel tersebut
    ctx = build_schedule_matrix_context(plan, year, month, current_user=request.user)
    target_row = next((r for r in ctx['rows'] if r['date'] == work_date), None)
    target_workload = next((w for w in ctx['workload_rows'] if w['officer'].id == officer_id), None)

    return JsonResponse({
        'success': True,
        'work_date': work_date.isoformat(),
        'officer_id': officer_id,
        'shift_code': entry.shift_code,
        'badge': SHIFT_BADGE_STYLES.get(entry.shift_code, SHIFT_BADGE_STYLES['L']),
        'row_counts': target_row['counts'] if target_row else {},
        'active_all_codes': ctx['active_all_codes'],
        'workload': {
            'counts': target_workload['counts'],
            'total_work_days': target_workload['total_work_days'],
            'total_off_days': target_workload['total_off_days'],
            'estimated_hours': target_workload['estimated_hours'],
        } if target_workload else {},
    })


@login_required
def duty_schedule_export_view(request):
    """
    Export Jadwal Piket Asrama bulan terpilih ke Excel (.xlsx) atau PDF (A4 Landscape).
    """
    is_admin = _is_schedule_admin(request.user)
    if not (is_admin or can_view(request.user, 'duty_schedule')):
        messages.error(request, 'Anda tidak memiliki hak akses untuk mengekspor Jadwal Piket Asrama.')
        return redirect('dashboard')

    year, month = _parse_year_month(request)
    export_format = (request.GET.get('format') or 'excel').lower().strip()
    plan = DutySchedulePlan.objects.filter(year=year, month=month).first()
    ctx = build_schedule_matrix_context(plan, year, month, current_user=request.user)

    month_slug = get_month_name_id(month)
    if export_format == 'pdf':
        pdf_bytes = generate_schedule_pdf(ctx)
        filename = f"Jadwal_Piket_Asrama_{month_slug}_{year}.pdf"
        resp = HttpResponse(pdf_bytes, content_type='application/pdf')
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp
    else:
        excel_bytes = generate_schedule_excel(ctx)
        filename = f"Jadwal_Piket_Asrama_{month_slug}_{year}.xlsx"
        resp = HttpResponse(
            excel_bytes,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp

