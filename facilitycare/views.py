from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, HttpResponseForbidden, FileResponse, JsonResponse
from django.utils import timezone
from datetime import datetime, timedelta

from .models import (
    FacilityMaintenanceReport,
    CareTemplate,
    CareState,
    CareReport,
    CarePdf
)
from .pdf_generator import save_facility_care_pdf_file, generate_facility_care_pdf_bytes
from rooms.models import Building, Room
from access.permissions import can_view


@login_required
def facilitycare_view(request):
    """
    Pemeriksaan & Perawatan Fasilitas Asrama:
    - Sub Menu: AC, Pompa Air (lokasi manual), Listrik (pilih gedung & ceklist no kamar, bagian lain manual)
    - Pilihan kegiatan:
      1. Perawatan Rutin (dengan checklist tindakan & langsung menjadwalkan tanggal perawatan berikutnya)
      2. Perbaikan / Penggantian Sparepart / Pengisian Freon
      3. Melepas Unit Lama
      4. Pemasangan Unit Baru
    - Kolom 'Bagian Lain' untuk fasilitas tambahan
    - Penerbitan laporan resmi PDF bergaya 'Lapor PA'
    """
    if not (can_view(request.user, 'facility_care') or request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'):
        messages.error(request, 'Anda tidak memiliki hak akses untuk membuka Pemeriksaan & Perawatan Fasilitas.')
        return redirect('dashboard')

    today = timezone.localdate()

    if request.method == 'POST':
        category = request.POST.get('category', 'AC').strip()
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

        # 1. Perawatan Rutin
        is_routine_maintenance = request.POST.get('is_routine_maintenance') in ['1', 'true', 'on']
        routine_checklist = request.POST.getlist('routine_checklist')
        next_maintenance_date_str = request.POST.get('next_maintenance_date', '').strip()

        next_maintenance_date = None
        if next_maintenance_date_str:
            try:
                next_maintenance_date = datetime.strptime(next_maintenance_date_str, '%Y-%m-%d').date()
            except ValueError:
                next_maintenance_date = None

        # Jika Perawatan Rutin dipilih tetapi tanggal berikutnya kosong, otomatis jadwalkan (3 bulan untuk AC/Listrik, 1 bulan untuk Pompa)
        if is_routine_maintenance and not next_maintenance_date:
            if category == 'Pompa Air':
                next_maintenance_date = check_date + timedelta(days=30)
            else:
                next_maintenance_date = check_date + timedelta(days=90)

        # 2. Perbaikan / Sparepart / Freon
        is_repair_replace = request.POST.get('is_repair_replace') in ['1', 'true', 'on']
        repair_detail = request.POST.get('repair_detail', '').strip()

        # 3. Melepas Unit Lama
        is_uninstall = request.POST.get('is_uninstall') in ['1', 'true', 'on']
        uninstall_detail = request.POST.get('uninstall_detail', '').strip()

        # 4. Pemasangan Unit Baru
        is_install = request.POST.get('is_install') in ['1', 'true', 'on']
        install_detail = request.POST.get('install_detail', '').strip()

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

            # Kamar yang diceklist
            report.rooms = rooms

            if location_manual:
                report.location_manual = location_manual
            report.bagian_lain = bagian_lain

            # Kegiatan 1: Perawatan Rutin
            report.is_routine_maintenance = is_routine_maintenance
            report.routine_checklist = routine_checklist
            report.next_maintenance_date = next_maintenance_date

            # Kegiatan 2: Perbaikan / Sparepart
            report.is_repair_replace = is_repair_replace
            report.repair_detail = repair_detail

            # Kegiatan 3: Melepas Unit
            report.is_uninstall = is_uninstall
            report.uninstall_detail = uninstall_detail

            # Kegiatan 4: Pemasangan Baru
            report.is_install = is_install
            report.install_detail = install_detail

            report.status = status
            report.notes = notes

            # Hanya timpa foto bila ada unggahan foto baru
            if photo:
                report.photo = photo

            # Hanya timpa tanda tangan bila ada tanda tangan baru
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
                    photo=photo
                )
        except Exception as e:
            print("Notice: sinkronisasi CareReport display:", e)

        # Pesan Sukses
        cat_slug = 'ac'
        if category == 'Pompa Air':
            cat_slug = 'pompa'
        elif category == 'Listrik':
            cat_slug = 'listrik'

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

    # Pemetaan riwayat tanggal perawatan berikutnya per kamar untuk sub menu AC dan Listrik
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
            # Jadwal Perawatan AC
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

            # Jadwal Perawatan Listrik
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

    # Default auto-schedule dates untuk kalkulator di UI
    default_ac_next_date = (today + timedelta(days=90)).strftime('%Y-%m-%d')
    default_pompa_next_date = (today + timedelta(days=30)).strftime('%Y-%m-%d')
    default_listrik_next_date = (today + timedelta(days=90)).strftime('%Y-%m-%d')

    is_admin = request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'

    # Query Riwayat Laporan:
    # Pengguna biasa hanya dapat melihat daftar laporan & file PDF milik akun mereka sendiri.
    # Admin dapat melihat seluruh laporan dan memfilter berdasarkan petugas.
    if is_admin:
        reports_qs = FacilityMaintenanceReport.objects.select_related('building', 'officer').all()
    else:
        reports_qs = FacilityMaintenanceReport.objects.select_related('building', 'officer').filter(officer=request.user)

    # Filter Kategori
    filter_category = request.GET.get('filter_category', '').strip()
    if filter_category:
        reports_qs = reports_qs.filter(category=filter_category)

    # Filter Petugas / Pemilik Akun (khusus Admin)
    filter_officer = request.GET.get('filter_officer', '').strip()
    if is_admin and filter_officer:
        if filter_officer == 'me':
            reports_qs = reports_qs.filter(officer=request.user)
        else:
            try:
                reports_qs = reports_qs.filter(officer_id=int(filter_officer))
            except ValueError:
                pass

    # Filter Status
    filter_status = request.GET.get('filter_status', '').strip()
    if filter_status:
        reports_qs = reports_qs.filter(status=filter_status)

    # Filter Rentang Tanggal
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

    # Filter Pencarian Kata Kunci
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

    all_reports = reports_qs.order_by('-check_date', '-created_at')

    # Statistik Ringkas: Sesuai hak akses (admin melihat global, teknisi melihat milik sendiri)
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

    # Jadwal Perawatan Mendatang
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

    # Ambil data tersimpan hari ini untuk masing-masing submenu milik akun pengguna yang login
    today_ac = FacilityMaintenanceReport.objects.filter(officer=request.user, category='AC', check_date=today).first()
    today_pompa = FacilityMaintenanceReport.objects.filter(officer=request.user, category='Pompa Air', check_date=today).first()
    today_listrik = FacilityMaintenanceReport.objects.filter(officer=request.user, category='Listrik', check_date=today).first()

    # Daftar petugas yang memiliki laporan untuk dropdown filter (khusus admin)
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
def facility_care_pdf_view(request, pk):
    """
    Unduh / Lihat Berkas PDF Laporan Pemeriksaan & Perawatan Fasilitas Asrama.
    - Format output resmi standar LAPOR PA
    - Terbuka inline langsung di peramban
    - Validasi hak akses: Hanya dapat melihat file PDF sesuai nama akun masing-masing (atau Admin)
    """
    report = get_object_or_404(FacilityMaintenanceReport, pk=pk)

    # Validasi hak akses kepemilikan akun:
    # Hanya dapat melihat file PDF sesuai nama akun masing-masing (atau Admin / Superuser)
    if report.officer != request.user and not (request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'):
        return HttpResponseForbidden("Anda tidak berhak melihat file PDF milik akun lain. Setiap pengguna hanya dapat melihat file PDF sesuai akun masing-masing.")

    # Pastikan file PDF tersedia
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

    if not (request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin' or report.officer == request.user):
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
    if not (request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'):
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
