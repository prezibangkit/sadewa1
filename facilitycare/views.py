import json
from datetime import datetime, timedelta
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, HttpResponseForbidden, FileResponse, JsonResponse
from django.utils import timezone
from django.db.models import Max

from .models import (
    FacilityMaintenanceReport,
    CareTemplate,
    CareState,
    CareReport,
    CarePdf,
    FacilityCareActivityItem,
)
from .services import (
    ensure_default_facility_activities,
    get_active_facility_activities,
    get_category_form_activities,
    get_report_activity_badges,
    parse_sub_checklist_lines,
    format_sub_checklist_lines,
    regenerate_today_facility_care_pdfs,
)
from .pdf_generator import save_facility_care_pdf_file, generate_facility_care_pdf_bytes
from rooms.models import Building, Room
from access.permissions import can_view


def _is_admin(user):
    return bool(
        user and user.is_authenticated and (
            user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin'
        )
    )


def _wants_json(request):
    accept = request.headers.get('Accept', '')
    content_type = request.content_type or ''
    return (
        request.headers.get('X-Requested-With') == 'XMLHttpRequest'
        or 'application/json' in accept
        or 'application/json' in content_type
    )


def _extract_payload(request):
    if 'application/json' in (request.content_type or ''):
        try:
            data = json.loads(request.body.decode('utf-8') or '{}')
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return request.POST


def _category_to_tab(category):
    if category == FacilityMaintenanceReport.CATEGORY_POMPA:
        return 'pompa'
    if category == FacilityMaintenanceReport.CATEGORY_LISTRIK:
        return 'listrik'
    return 'ac'


def _serialize_activity_item(item):
    return {
        'id': item.id,
        'category': item.category,
        'title': item.title,
        'badge_text': item.badge_text,
        'activity_type': item.activity_type,
        'activity_type_display': item.get_activity_type_display(),
        'placeholder': item.placeholder,
        'sub_checklist_items': item.sub_checklist_items or [],
        'sub_checklist_lines': format_sub_checklist_lines(item.sub_checklist_items),
        'default_checked': item.default_checked,
        'order': item.order,
        'is_active': item.is_active,
        'legacy_key': item.legacy_key,
    }


@login_required
def facilitycare_view(request):
    """
    Pemeriksaan & Perawatan Fasilitas Asrama:
    - Sub Menu: AC, Pompa Air (lokasi manual), Listrik (pilih gedung & ceklist no kamar, bagian lain manual)
    - Pilihan kegiatan dinamis (dapat ditambah, diubah, dihapus, dan diurutkan oleh Admin)
    - Kolom 'Bagian Lain' untuk fasilitas tambahan
    - Penerbitan laporan resmi PDF bergaya 'Lapor PA'
    """
    if not (can_view(request.user, 'facility_care') or _is_admin(request.user)):
        messages.error(request, 'Anda tidak memiliki hak akses untuk membuka Pemeriksaan & Perawatan Fasilitas.')
        return redirect('dashboard')

    today = timezone.localdate()
    ensure_default_facility_activities()

    if request.method == 'POST':
        category = request.POST.get('category', 'AC').strip()
        if category not in (
            FacilityMaintenanceReport.CATEGORY_AC,
            FacilityMaintenanceReport.CATEGORY_POMPA,
            FacilityMaintenanceReport.CATEGORY_LISTRIK,
        ):
            category = FacilityMaintenanceReport.CATEGORY_AC

        building_id = request.POST.get('building_id')
        rooms = request.POST.getlist('rooms')
        location_manual = request.POST.get('location_manual', '').strip()
        bagian_lain = request.POST.get('bagian_lain', '').strip()

        # Tanggal Pemeriksaan
        check_date_str = request.POST.get('check_date', '').strip()
        if check_date_str:
            try:
                check_date = datetime.strptime(check_date_str, '%Y-%m-%d').date()
            except ValueError:
                check_date = today
        else:
            check_date = today

        # Ambil daftar kegiatan aktif untuk kategori ini
        category_activities = get_active_facility_activities(category)
        is_dynamic_submit = request.POST.get('fc_activities_submitted') == '1'

        activities_data = {}
        is_routine_maintenance = False
        routine_checklist = []
        next_maintenance_date = None
        is_repair_replace = False
        repair_detail = ''
        is_uninstall = False
        uninstall_detail = ''
        is_install = False
        install_detail = ''

        if is_dynamic_submit:
            for item in category_activities:
                checked = request.POST.get(f'act_checked_{item.id}') in ['1', 'true', 'on']
                detail_val = request.POST.get(f'act_detail_{item.id}', '').strip()
                sub_vals = request.POST.getlist(f'act_sub_{item.id}')
                next_d_str = request.POST.get(f'act_next_date_{item.id}', '').strip()

                parsed_next_d = None
                if next_d_str:
                    try:
                        parsed_next_d = datetime.strptime(next_d_str, '%Y-%m-%d').date()
                    except ValueError:
                        parsed_next_d = None

                if item.activity_type == FacilityCareActivityItem.TYPE_ROUTINE and checked and not parsed_next_d:
                    days = 30 if category == FacilityMaintenanceReport.CATEGORY_POMPA else 90
                    parsed_next_d = check_date + timedelta(days=days)

                activities_data[str(item.id)] = {
                    'checked': checked,
                    'detail': detail_val if checked else '',
                    'sub_checklist': sub_vals if checked else [],
                    'next_date': parsed_next_d.strftime('%Y-%m-%d') if (checked and parsed_next_d) else None,
                    'title': item.title,
                    'activity_type': item.activity_type,
                }

                # Sinkronisasi ke kolom legacy agar statistik, jadwal mendatang, dan filter tetap bekerja
                if item.legacy_key == 'routine' or (
                    item.activity_type == FacilityCareActivityItem.TYPE_ROUTINE and not is_routine_maintenance and checked
                ):
                    if item.legacy_key == 'routine':
                        is_routine_maintenance = checked
                        routine_checklist = sub_vals if checked else []
                        next_maintenance_date = parsed_next_d if checked else None
                    elif checked:
                        is_routine_maintenance = True
                        if not routine_checklist:
                            routine_checklist = sub_vals
                        if not next_maintenance_date:
                            next_maintenance_date = parsed_next_d
                elif item.legacy_key == 'repair':
                    is_repair_replace = checked
                    repair_detail = detail_val if checked else ''
                elif item.legacy_key == 'uninstall':
                    is_uninstall = checked
                    uninstall_detail = detail_val if checked else ''
                elif item.legacy_key == 'install':
                    is_install = checked
                    install_detail = detail_val if checked else ''
        else:
            # Mode kompatibilitas payload legacy (e.g. direct API/test posts)
            is_routine_maintenance = request.POST.get('is_routine_maintenance') in ['1', 'true', 'on']
            routine_checklist = request.POST.getlist('routine_checklist')
            next_maintenance_date_str = request.POST.get('next_maintenance_date', '').strip()
            if next_maintenance_date_str:
                try:
                    next_maintenance_date = datetime.strptime(next_maintenance_date_str, '%Y-%m-%d').date()
                except ValueError:
                    next_maintenance_date = None
            if is_routine_maintenance and not next_maintenance_date:
                days = 30 if category == FacilityMaintenanceReport.CATEGORY_POMPA else 90
                next_maintenance_date = check_date + timedelta(days=days)

            is_repair_replace = request.POST.get('is_repair_replace') in ['1', 'true', 'on']
            repair_detail = request.POST.get('repair_detail', '').strip()
            is_uninstall = request.POST.get('is_uninstall') in ['1', 'true', 'on']
            uninstall_detail = request.POST.get('uninstall_detail', '').strip()
            is_install = request.POST.get('is_install') in ['1', 'true', 'on']
            install_detail = request.POST.get('install_detail', '').strip()

            for item in category_activities:
                if item.legacy_key == 'routine':
                    activities_data[str(item.id)] = {
                        'checked': is_routine_maintenance,
                        'detail': '',
                        'sub_checklist': routine_checklist if is_routine_maintenance else [],
                        'next_date': next_maintenance_date.strftime('%Y-%m-%d') if (is_routine_maintenance and next_maintenance_date) else None,
                        'title': item.title,
                        'activity_type': item.activity_type,
                    }
                elif item.legacy_key == 'repair':
                    activities_data[str(item.id)] = {
                        'checked': is_repair_replace,
                        'detail': repair_detail if is_repair_replace else '',
                        'sub_checklist': [],
                        'next_date': None,
                        'title': item.title,
                        'activity_type': item.activity_type,
                    }
                elif item.legacy_key == 'uninstall':
                    activities_data[str(item.id)] = {
                        'checked': is_uninstall,
                        'detail': uninstall_detail if is_uninstall else '',
                        'sub_checklist': [],
                        'next_date': None,
                        'title': item.title,
                        'activity_type': item.activity_type,
                    }
                elif item.legacy_key == 'install':
                    activities_data[str(item.id)] = {
                        'checked': is_install,
                        'detail': install_detail if is_install else '',
                        'sub_checklist': [],
                        'next_date': None,
                        'title': item.title,
                        'activity_type': item.activity_type,
                    }

        # Kondisi, Catatan & Foto
        status = request.POST.get('status', 'Baik')
        notes = request.POST.get('notes', '').strip()
        photo = request.FILES.get('photo')

        # Tanda Tangan Digital Teknisi
        officer_signature = request.POST.get('officer_signature', '').strip()

        building = None
        if building_id:
            building = Building.objects.filter(id=building_id).first()

        # Cek apakah sudah ada data laporan tersimpan untuk akun petugas ini pada hari dan submenu yang sama
        existing_report = FacilityMaintenanceReport.objects.filter(
            officer=request.user,
            category=category,
            check_date=check_date
        ).first()

        if existing_report:
            report = existing_report
            report.officer = request.user
            if building:
                report.building = building
            elif building_id == '':
                report.building = None

            report.rooms = rooms
            if location_manual:
                report.location_manual = location_manual
            report.bagian_lain = bagian_lain

            report.is_routine_maintenance = is_routine_maintenance
            report.routine_checklist = routine_checklist
            report.next_maintenance_date = next_maintenance_date

            report.is_repair_replace = is_repair_replace
            report.repair_detail = repair_detail

            report.is_uninstall = is_uninstall
            report.uninstall_detail = uninstall_detail

            report.is_install = is_install
            report.install_detail = install_detail

            report.activities_data = activities_data

            report.status = status
            report.notes = notes

            if photo:
                report.photo = photo
            if officer_signature:
                report.officer_signature = officer_signature

            report.save()
            is_updated = True
        else:
            report = FacilityMaintenanceReport.objects.create(
                officer=request.user,
                category=category,
                check_date=check_date,
                building=building,
                rooms=rooms,
                location_manual=location_manual,
                bagian_lain=bagian_lain,
                is_routine_maintenance=is_routine_maintenance,
                routine_checklist=routine_checklist,
                next_maintenance_date=next_maintenance_date,
                is_repair_replace=is_repair_replace,
                repair_detail=repair_detail,
                is_uninstall=is_uninstall,
                uninstall_detail=uninstall_detail,
                is_install=is_install,
                install_detail=install_detail,
                activities_data=activities_data,
                status=status,
                notes=notes,
                photo=photo,
                officer_signature=officer_signature,
            )
            is_updated = False

        # Otomatis buat / timpa (overwrite) berkas PDF resmi
        try:
            save_facility_care_pdf_file(report)
        except Exception as e:
            print("Gagal generate/overwrite PDF Perawatan Fasilitas:", e)

        # Sinkronkan ke CareReport (untuk kompatibilitas Live Display)
        try:
            if building:
                tmpl, _ = CareTemplate.objects.get_or_create(
                    category=category,
                    title=f"Perawatan {category}",
                    defaults={'description': f'Pemeriksaan rutin & perawatan fasilitas {category}'}
                )
                state, _ = CareState.objects.get_or_create(
                    template=tmpl,
                    building=building,
                    defaults={'action_default': f'Perawatan {category}'}
                )
                CareReport.objects.create(
                    care_state=state,
                    officer=request.user,
                    check_date=check_date,
                    status=status,
                    notes=notes or f"Perawatan {category} di {report.location_summary}",
                    photo=(report.photo.name if report.photo else None),
                )
        except Exception as e:
            print("Notice: sinkronisasi CareReport display:", e)

        cat_slug = _category_to_tab(category)
        if is_updated:
            messages.success(
                request,
                f"Laporan {category} hari ini berhasil diperbarui! Seluruh data kegiatan tersimpan dan berkas PDF resmi telah ditimpa (overwritten)."
            )
        else:
            messages.success(
                request,
                f"Laporan Pemeriksaan & Perawatan {category} berhasil disimpan! Berkas laporan PDF resmi telah diterbitkan."
            )
        return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={cat_slug}&highlight={report.id}")

    # =========================================================================
    # GET REQUEST: Persiapan Data & Filter
    # =========================================================================
    active_tab = request.GET.get('tab', 'ac').lower()
    if active_tab not in ['ac', 'pompa', 'listrik', 'riwayat']:
        active_tab = 'ac'

    buildings = Building.objects.filter(visible=True).prefetch_related('rooms').order_by('order', 'name')

    ID_MONTHS_SHORT = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des']
    reports_with_schedule = FacilityMaintenanceReport.objects.filter(
        next_maintenance_date__isnull=False
    ).order_by('check_date', 'created_at')

    sched_map = {}
    for rep in reports_with_schedule:
        cat_key = rep.category.lower().replace(' ', '_')
        bldg_id = rep.building_id
        for rm in rep.rooms:
            rm_str = str(rm).strip()
            if bldg_id:
                sched_map[(cat_key, bldg_id, rm_str)] = rep.next_maintenance_date
            sched_map[(cat_key, rm_str)] = rep.next_maintenance_date

    for b in buildings:
        for r in b.rooms.all():
            ac_date = sched_map.get(('ac', b.id, r.key)) or sched_map.get(('ac', b.id, r.number)) or sched_map.get(('ac', r.key))
            if ac_date:
                r.ac_next_date = ac_date.strftime('%Y-%m-%d')
                try:
                    r.ac_next_formatted = f"{ac_date.day} {ID_MONTHS_SHORT[ac_date.month]} {ac_date.year}"
                except Exception:
                    r.ac_next_formatted = str(ac_date)
                r.is_ac_early = today < ac_date
            else:
                r.ac_next_date = None
                r.ac_next_formatted = None
                r.is_ac_early = False

            listrik_date = sched_map.get(('listrik', b.id, r.key)) or sched_map.get(('listrik', b.id, r.number)) or sched_map.get(('listrik', r.key))
            if listrik_date:
                r.listrik_next_date = listrik_date.strftime('%Y-%m-%d')
                try:
                    r.listrik_next_formatted = f"{listrik_date.day} {ID_MONTHS_SHORT[listrik_date.month]} {listrik_date.year}"
                except Exception:
                    r.listrik_next_formatted = str(listrik_date)
                r.is_listrik_early = today < listrik_date
            else:
                r.listrik_next_date = None
                r.listrik_next_formatted = None
                r.is_listrik_early = False

    default_ac_next_date = (today + timedelta(days=90)).strftime('%Y-%m-%d')
    default_pompa_next_date = (today + timedelta(days=30)).strftime('%Y-%m-%d')
    default_listrik_next_date = (today + timedelta(days=90)).strftime('%Y-%m-%d')

    is_admin = _is_admin(request.user)

    if is_admin:
        reports_qs = FacilityMaintenanceReport.objects.select_related('building', 'officer').all()
    else:
        reports_qs = FacilityMaintenanceReport.objects.select_related('building', 'officer').filter(officer=request.user)

    filter_category = request.GET.get('filter_category', '').strip()
    if filter_category:
        reports_qs = reports_qs.filter(category=filter_category)

    filter_officer = request.GET.get('filter_officer', '').strip()
    if is_admin and filter_officer:
        if filter_officer == 'me':
            reports_qs = reports_qs.filter(officer=request.user)
        else:
            try:
                reports_qs = reports_qs.filter(officer_id=int(filter_officer))
            except ValueError:
                pass

    filter_status = request.GET.get('filter_status', '').strip()
    if filter_status:
        reports_qs = reports_qs.filter(status=filter_status)

    start_date_str = request.GET.get('start_date', '').strip()
    end_date_str = request.GET.get('end_date', '').strip()
    if start_date_str:
        try:
            start_date_obj = datetime.strptime(start_date_str, '%Y-%m-%d').date()
            reports_qs = reports_qs.filter(check_date__gte=start_date_obj)
        except ValueError:
            start_date_str = ''
    if end_date_str:
        try:
            end_date_obj = datetime.strptime(end_date_str, '%Y-%m-%d').date()
            reports_qs = reports_qs.filter(check_date__lte=end_date_obj)
        except ValueError:
            end_date_str = ''

    q = request.GET.get('q', '').strip()
    if q:
        from django.db.models import Q
        reports_qs = reports_qs.filter(
            Q(building__name__icontains=q) |
            Q(location_manual__icontains=q) |
            Q(bagian_lain__icontains=q) |
            Q(notes__icontains=q) |
            Q(officer__username__icontains=q) |
            Q(officer__full_name__icontains=q) |
            Q(repair_detail__icontains=q) |
            Q(install_detail__icontains=q)
        )

    all_reports = list(reports_qs.order_by('-check_date', '-created_at'))
    for rep in all_reports:
        rep.activity_badges = get_report_activity_badges(rep)

    if is_admin:
        total_all = FacilityMaintenanceReport.objects.count()
        total_ac = FacilityMaintenanceReport.objects.filter(category='AC').count()
        total_pompa = FacilityMaintenanceReport.objects.filter(category='Pompa Air').count()
        total_listrik = FacilityMaintenanceReport.objects.filter(category='Listrik').count()
    else:
        total_all = FacilityMaintenanceReport.objects.filter(officer=request.user).count()
        total_ac = FacilityMaintenanceReport.objects.filter(officer=request.user, category='AC').count()
        total_pompa = FacilityMaintenanceReport.objects.filter(officer=request.user, category='Pompa Air').count()
        total_listrik = FacilityMaintenanceReport.objects.filter(officer=request.user, category='Listrik').count()

    if is_admin:
        upcoming_schedules = FacilityMaintenanceReport.objects.filter(
            next_maintenance_date__isnull=False,
            is_routine_maintenance=True
        ).select_related('building', 'officer').order_by('next_maintenance_date')[:10]
    else:
        upcoming_schedules = FacilityMaintenanceReport.objects.filter(
            officer=request.user,
            next_maintenance_date__isnull=False,
            is_routine_maintenance=True
        ).select_related('building', 'officer').order_by('next_maintenance_date')[:10]

    highlight_id = request.GET.get('highlight')
    if highlight_id:
        try:
            highlight_id = int(highlight_id)
        except ValueError:
            highlight_id = None

    today_ac = FacilityMaintenanceReport.objects.filter(officer=request.user, category='AC', check_date=today).first()
    today_pompa = FacilityMaintenanceReport.objects.filter(officer=request.user, category='Pompa Air', check_date=today).first()
    today_listrik = FacilityMaintenanceReport.objects.filter(officer=request.user, category='Listrik', check_date=today).first()

    ac_activities = get_category_form_activities(FacilityMaintenanceReport.CATEGORY_AC, report=today_ac, base_date=today)
    pompa_activities = get_category_form_activities(FacilityMaintenanceReport.CATEGORY_POMPA, report=today_pompa, base_date=today)
    listrik_activities = get_category_form_activities(FacilityMaintenanceReport.CATEGORY_LISTRIK, report=today_listrik, base_date=today)

    from django.contrib.auth import get_user_model
    UserModel = get_user_model()
    officer_ids = FacilityMaintenanceReport.objects.values_list('officer_id', flat=True).distinct()
    available_officers = UserModel.objects.filter(id__in=officer_ids).order_by('full_name', 'username')

    return render(request, 'facilitycare/list.html', {
        'today': today,
        'active_tab': active_tab,
        'buildings': buildings,
        'today_ac': today_ac,
        'today_pompa': today_pompa,
        'today_listrik': today_listrik,
        'ac_activities': ac_activities,
        'pompa_activities': pompa_activities,
        'listrik_activities': listrik_activities,
        'activity_type_choices': FacilityCareActivityItem.ACTIVITY_TYPE_CHOICES,
        'category_choices': FacilityMaintenanceReport.CATEGORY_CHOICES,
        'reports': all_reports,
        'upcoming_schedules': upcoming_schedules,
        'default_ac_next_date': default_ac_next_date,
        'default_pompa_next_date': default_pompa_next_date,
        'default_listrik_next_date': default_listrik_next_date,
        'total_all': total_all,
        'total_ac': total_ac,
        'total_pompa': total_pompa,
        'total_listrik': total_listrik,
        'filter_category': filter_category,
        'filter_status': filter_status,
        'filter_officer': filter_officer,
        'available_officers': available_officers,
        'start_date': start_date_str,
        'end_date': end_date_str,
        'q': q,
        'highlight_id': highlight_id,
        'is_admin': is_admin,
    })


@login_required
def facility_care_activity_create_view(request):
    """Admin menambahkan item 'Kegiatan yang Dilakukan' baru pada sub-menu AC / Pompa Air / Listrik."""
    if not _is_admin(request.user):
        msg = 'Akses Ditolak: Hanya Admin yang dapat menambahkan Kegiatan yang Dilakukan.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    data = _extract_payload(request)
    category = str(data.get('category', FacilityMaintenanceReport.CATEGORY_AC)).strip()
    valid_cats = {c[0] for c in FacilityMaintenanceReport.CATEGORY_CHOICES}
    if category not in valid_cats:
        msg = 'Kategori sub menu tidak valid.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('facility_care')

    ensure_default_facility_activities(category)

    title = str(data.get('title', '')).strip()
    if not title:
        msg = 'Judul kegiatan tidak boleh kosong.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(category)}")

    activity_type = str(data.get('activity_type', FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA)).strip()
    valid_types = {c[0] for c in FacilityCareActivityItem.ACTIVITY_TYPE_CHOICES}
    if activity_type not in valid_types:
        msg = 'Jenis kegiatan tidak valid.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(category)}")

    badge_text = str(data.get('badge_text', '')).strip()[:100]
    placeholder = str(data.get('placeholder', '')).strip()[:255]
    raw_default = data.get('default_checked', False)
    default_checked = raw_default in (True, '1', 'true', 'True', 'on', 'yes')
    sub_items = parse_sub_checklist_lines(data.get('sub_checklist_lines') or data.get('sub_checklist_items'))

    max_order = FacilityCareActivityItem.objects.filter(category=category).aggregate(m=Max('order'))['m'] or 0
    raw_order = data.get('order')
    try:
        order_val = max(1, int(raw_order)) if raw_order not in (None, '') else (max_order + 1)
    except (ValueError, TypeError):
        order_val = max_order + 1

    item = FacilityCareActivityItem.objects.create(
        category=category,
        title=title[:255],
        badge_text=badge_text,
        activity_type=activity_type,
        placeholder=placeholder,
        sub_checklist_items=sub_items if activity_type == FacilityCareActivityItem.TYPE_ROUTINE else [],
        default_checked=default_checked,
        order=order_val,
        is_active=True,
    )

    regenerate_today_facility_care_pdfs(category=category)

    if _wants_json(request):
        return JsonResponse({
            'status': 'success',
            'message': f'Kegiatan "{item.title}" berhasil ditambahkan pada sub menu {category}.',
            'item': _serialize_activity_item(item),
        })

    messages.success(request, f'Kegiatan "{item.title}" berhasil ditambahkan pada sub menu {category}.')
    return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(category)}")


@login_required
def facility_care_activity_update_view(request, pk):
    """Admin mengubah item 'Kegiatan yang Dilakukan' pada Pemeriksaan & Perawatan Fasilitas."""
    if not _is_admin(request.user):
        msg = 'Akses Ditolak: Hanya Admin yang dapat mengubah Kegiatan yang Dilakukan.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    item = get_object_or_404(FacilityCareActivityItem, pk=pk)
    data = _extract_payload(request)

    title = str(data.get('title', item.title)).strip()
    if not title:
        msg = 'Judul kegiatan tidak boleh kosong.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(item.category)}")

    activity_type = str(data.get('activity_type', item.activity_type)).strip()
    valid_types = {c[0] for c in FacilityCareActivityItem.ACTIVITY_TYPE_CHOICES}
    if activity_type not in valid_types:
        msg = 'Jenis kegiatan tidak valid.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(item.category)}")

    item.title = title[:255]
    item.badge_text = str(data.get('badge_text', item.badge_text)).strip()[:100]
    item.activity_type = activity_type
    item.placeholder = str(data.get('placeholder', item.placeholder)).strip()[:255]

    if 'default_checked' in data:
        raw_default = data.get('default_checked')
        item.default_checked = raw_default in (True, '1', 'true', 'True', 'on', 'yes')
    elif not ('application/json' in (request.content_type or '')):
        item.default_checked = False

    if activity_type == FacilityCareActivityItem.TYPE_ROUTINE:
        if 'sub_checklist_lines' in data or 'sub_checklist_items' in data:
            item.sub_checklist_items = parse_sub_checklist_lines(
                data.get('sub_checklist_lines') if 'sub_checklist_lines' in data else data.get('sub_checklist_items')
            )
    else:
        item.sub_checklist_items = []

    raw_order = data.get('order')
    if raw_order not in (None, ''):
        try:
            item.order = max(1, int(raw_order))
        except (ValueError, TypeError):
            pass

    item.save()
    regenerate_today_facility_care_pdfs(category=item.category)

    if _wants_json(request):
        return JsonResponse({
            'status': 'success',
            'message': f'Kegiatan "{item.title}" berhasil diperbarui.',
            'item': _serialize_activity_item(item),
        })

    messages.success(request, f'Kegiatan "{item.title}" berhasil diperbarui.')
    return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(item.category)}")


@login_required
def facility_care_activity_delete_view(request, pk):
    """Admin menghapus item 'Kegiatan yang Dilakukan' pada Pemeriksaan & Perawatan Fasilitas."""
    if not _is_admin(request.user):
        msg = 'Akses Ditolak: Hanya Admin yang dapat menghapus Kegiatan yang Dilakukan.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    item = get_object_or_404(FacilityCareActivityItem, pk=pk)
    cat = item.category
    deleted_title = item.title
    item.delete()

    regenerate_today_facility_care_pdfs(category=cat)

    if _wants_json(request):
        return JsonResponse({
            'status': 'success',
            'message': f'Kegiatan "{deleted_title}" berhasil dihapus.',
        })

    messages.success(request, f'Kegiatan "{deleted_title}" berhasil dihapus dari sub menu {cat}.')
    return redirect(f"/pemeliharaan/perawatan-fasilitas/?tab={_category_to_tab(cat)}")


@login_required
def facility_care_activity_reorder_view(request, pk):
    """Admin mengubah urutan item 'Kegiatan yang Dilakukan' (naik/turun) per kategori."""
    if not _is_admin(request.user):
        return JsonResponse({'status': 'error', 'message': 'Hanya Admin yang dapat mengatur urutan kegiatan.'}, status=403)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    item = get_object_or_404(FacilityCareActivityItem, pk=pk)
    data = _extract_payload(request)
    direction = str(data.get('direction', '')).strip().lower()
    if direction not in ('up', 'down'):
        return JsonResponse({'status': 'error', 'message': 'Arah urutan harus "up" atau "down".'}, status=400)

    items = list(FacilityCareActivityItem.objects.filter(category=item.category).order_by('order', 'id'))
    for idx, obj in enumerate(items, 1):
        if obj.order != idx:
            obj.order = idx
            obj.save(update_fields=['order'])

    pos = next((i for i, obj in enumerate(items) if obj.pk == pk), None)
    if pos is not None:
        target_pos = pos - 1 if direction == 'up' else pos + 1
        if 0 <= target_pos < len(items):
            cur_item = items[pos]
            swap_item = items[target_pos]
            cur_item.order, swap_item.order = swap_item.order, cur_item.order
            cur_item.save(update_fields=['order'])
            swap_item.save(update_fields=['order'])
            regenerate_today_facility_care_pdfs(category=item.category)

    return JsonResponse({
        'status': 'success',
        'message': 'Urutan kegiatan berhasil diperbarui.',
    })


@login_required
def facility_care_pdf_view(request, pk):
    """
    Unduh / Lihat Berkas PDF Laporan Pemeriksaan & Perawatan Fasilitas Asrama.
    - Format output resmi standar LAPOR PA
    - Terbuka inline langsung di peramban
    - Validasi hak akses: Hanya dapat melihat file PDF sesuai nama akun masing-masing (atau Admin)
    """
    report = get_object_or_404(FacilityMaintenanceReport, pk=pk)

    if report.officer != request.user and not _is_admin(request.user):
        return HttpResponseForbidden("Anda tidak berhak melihat file PDF milik akun lain. Setiap pengguna hanya dapat melihat file PDF sesuai akun masing-masing.")

    if not report.pdf_file:
        save_facility_care_pdf_file(report)

    user_tag = "".join(c for c in report.officer.username if c.isalnum() or c in ['_', '-']).upper() if report.officer else f"USER_{report.officer_id}"
    cat_tag = report.category.replace(' ', '_').upper()
    date_tag = report.check_date.strftime('%Y%m%d')
    filename = f"PERAWATAN_{cat_tag}_{user_tag}_{date_tag}.pdf"

    try:
        report.pdf_file.open('rb')
        response = FileResponse(report.pdf_file, content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response
    except Exception:
        pdf_bytes = generate_facility_care_pdf_bytes(report)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response


@login_required
def facility_care_delete_view(request, pk):
    """
    Hapus Laporan Pemeriksaan & Perawatan:
    - Diperbolehkan bagi teknisi pembuat atau admin
    """
    report = get_object_or_404(FacilityMaintenanceReport, pk=pk)

    if not (_is_admin(request.user) or report.officer == request.user):
        return HttpResponseForbidden("Anda tidak berhak menghapus laporan ini.")

    if request.method == 'POST':
        category = report.category
        if report.pdf_file:
            try:
                report.pdf_file.delete(save=False)
            except Exception:
                pass
        report.delete()
        messages.success(request, f"Laporan perawatan {category} berhasil dihapus.")
        return redirect('/pemeliharaan/perawatan-fasilitas/?tab=riwayat')

    return redirect('/pemeliharaan/perawatan-fasilitas/?tab=riwayat')


@login_required
def facility_care_toggle_kanit_view(request, pk):
    """
    Toggle visibilitas tanda tangan Kanit Asrama pada laporan:
    - Khusus Admin / Superuser
    """
    if not _is_admin(request.user):
        return JsonResponse({'status': 'error', 'message': 'Hanya Admin yang berhak mengubah tampilan tanda tangan.'}, status=403)

    report = get_object_or_404(FacilityMaintenanceReport, pk=pk)
    report.show_kanit_signature = not report.show_kanit_signature
    report.save(update_fields=['show_kanit_signature', 'updated_at'])

    try:
        save_facility_care_pdf_file(report)
    except Exception as e:
        print("Gagal regenerate PDF:", e)

    return JsonResponse({
        'status': 'success',
        'show_kanit_signature': report.show_kanit_signature,
        'message': f"Tanda tangan Kanit berhasil {'ditampilkan' if report.show_kanit_signature else 'disembunyikan'}."
    })
