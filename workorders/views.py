import json
from datetime import datetime
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, HttpResponseForbidden, FileResponse, JsonResponse
from django.utils import timezone
from django.db.models import Max

from .models import LaporPAReport, WorkEntry, LaporPASetting, LaporPAOperationalItem
from .services import (
    get_or_create_daily_lapor_pa,
    get_active_operational_items,
    get_all_operational_items,
    get_report_operational_rows,
    set_operational_item_value,
    regenerate_today_lapor_pa_pdfs,
    ensure_default_operational_items,
)
from .pdf_generator import save_lapor_pa_pdf_file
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


def _serialize_item(item):
    return {
        'id': item.id,
        'title': item.title,
        'description': item.description,
        'input_type': item.input_type,
        'input_type_display': item.get_input_type_display(),
        'default_text': item.default_text,
        'is_required': item.is_required,
        'order': item.order,
        'is_active': item.is_active,
        'legacy_key': item.legacy_key,
    }


@login_required
def workorders_view(request):
    """
    LAPOR PA (Laporan Petugas Asrama):
    - Ceklist operasional dan kebersihan (dinamis dapat dikelola Admin)
    - Laporan kerusakan, perbaikan, dan catatan temuan
    - Evaluasi kondisi fasilitas (Area Asrama & Kamar, Ruang Makan, Ruang Kelas)
    - File PDF otomatis dibuat saat login / akses, 1 hari 1 file per akun
    - Perubahan data menimpa file di hari yang sedang berjalan
    - File hanya dapat dilihat oleh masing-masing pemilik akun
    """
    if not can_view(request.user, 'workorders'):
        messages.error(request, 'Anda tidak memiliki hak akses untuk melihat menu Lapor PA.')
        return redirect('dashboard')

    today = timezone.localdate()
    ensure_default_operational_items()

    # Ambil atau otomatis buat laporan hari ini untuk petugas yang login
    today_report = get_or_create_daily_lapor_pa(request.user, report_date=today)

    if request.method == 'POST':
        active_items = get_active_operational_items()
        is_dynamic_submit = request.POST.get('op_items_submitted') == '1'

        for item in active_items:
            field_name = item.field_name  # e.g. op_item_<id>
            legacy_key = item.legacy_key

            if item.input_type == LaporPAOperationalItem.INPUT_AUTO_CHECK:
                set_operational_item_value(today_report, item, True)
            elif item.input_type == LaporPAOperationalItem.INPUT_CHECKBOX:
                if is_dynamic_submit:
                    val = request.POST.get(field_name) in ['1', 'on', 'true', 'True']
                elif legacy_key and legacy_key in request.POST:
                    val = request.POST.get(legacy_key) in ['1', 'on', 'true', 'True']
                else:
                    val = False
                set_operational_item_value(today_report, item, val)
            elif item.input_type == LaporPAOperationalItem.INPUT_ROOM_CHECKLIST:
                if is_dynamic_submit or field_name in request.POST:
                    val = request.POST.getlist(field_name)
                elif legacy_key and legacy_key in request.POST:
                    val = request.POST.getlist(legacy_key)
                else:
                    val = []
                set_operational_item_value(today_report, item, val)
            else:
                if is_dynamic_submit or field_name in request.POST:
                    val = request.POST.get(field_name, '')
                elif legacy_key and legacy_key in request.POST:
                    val = request.POST.get(legacy_key, '')
                else:
                    val = ''
                set_operational_item_value(today_report, item, val)

        # Fallback sinkronisasi jika field legacy dikirim langsung tanpa item aktif terkait
        if not is_dynamic_submit and 'item8_kebersihan_lingkungan' in request.POST:
            today_report.item8_kebersihan_lingkungan = request.POST.get('item8_kebersihan_lingkungan', '').strip()

        # 9) Laporan kerusakan
        today_report.item9_laporan_kerusakan = request.POST.get('item9_laporan_kerusakan', '').strip()

        # 10) Laporan perbaikan
        today_report.item10_laporan_perbaikan = request.POST.get('item10_laporan_perbaikan', '').strip()

        # 11) Catatan temuan
        today_report.item11_catatan_temuan = request.POST.get('item11_catatan_temuan', '').strip()

        # Catatan masa lampau (laporan kerusakan belum terselesaikan)
        today_report.catatan_masa_lampau = request.POST.get('catatan_masa_lampau', '').strip()

        # 12) Evaluasi (Default 'Baik' jika tidak dipilih)
        # a. Area Ruang Asrama & Kamar
        today_report.eval_asrama_kebersihan = request.POST.get('eval_asrama_kebersihan') or 'Baik'
        today_report.eval_asrama_ketertiban = request.POST.get('eval_asrama_ketertiban') or 'Baik'
        today_report.eval_asrama_listrik_air = request.POST.get('eval_asrama_listrik_air') or 'Baik'
        today_report.eval_asrama_toilet = request.POST.get('eval_asrama_toilet') or 'Baik'

        # b. Area Ruang Makan
        today_report.eval_makan_kebersihan = request.POST.get('eval_makan_kebersihan') or 'Baik'
        today_report.eval_makan_keamanan = request.POST.get('eval_makan_keamanan') or 'Baik'
        today_report.eval_makan_ketertiban = request.POST.get('eval_makan_ketertiban') or 'Baik'
        today_report.eval_makan_listrik_air = request.POST.get('eval_makan_listrik_air') or 'Baik'
        today_report.eval_makan_toilet = request.POST.get('eval_makan_toilet') or 'Baik'

        # c. Area Ruang Kelas
        today_report.eval_kelas_kebersihan = request.POST.get('eval_kelas_kebersihan') or 'Baik'
        today_report.eval_kelas_keamanan = request.POST.get('eval_kelas_keamanan') or 'Baik'
        today_report.eval_kelas_ketertiban = request.POST.get('eval_kelas_ketertiban') or 'Baik'
        today_report.eval_kelas_listrik_air = request.POST.get('eval_kelas_listrik_air') or 'Baik'
        today_report.eval_kelas_toilet = request.POST.get('eval_kelas_toilet') or 'Baik'

        # Tanda tangan langsung petugas
        officer_sig = request.POST.get('officer_signature', '').strip()
        if officer_sig:
            today_report.officer_signature = officer_sig
        elif request.POST.get('clear_officer_signature') == '1':
            today_report.officer_signature = ''

        # Pengaturan TTD Kanit Asrama (Khusus Admin)
        if _is_admin(request.user):
            if 'show_kanit_signature_submitted' in request.POST:
                show_kanit = request.POST.get('show_kanit_signature') in ['1', 'true', 'True', 'on']
                today_report.show_kanit_signature = show_kanit
                setting = LaporPASetting.get_setting()
                setting.show_kanit_signature = show_kanit
                setting.updated_by = request.user
                setting.save()

        today_report.save()

        # Regenerate dan timpa file PDF di hari yang sedang berjalan
        save_lapor_pa_pdf_file(today_report)

        messages.success(request, 'Laporan LAPOR PA berhasil disimpan dan file PDF harian telah diperbarui!')
        return redirect('workorders')

    # Data Gedung dan Kamar untuk Ceklist Kamar (Hanya gedung aktif/visible)
    buildings = Building.objects.filter(visible=True).prefetch_related('rooms').order_by('name')

    # Riwayat Lapor PA milik petugas yang login (File hanya dapat dilihat oleh pemilik akun)
    reports_qs = LaporPAReport.objects.filter(officer=request.user)
    total_my_reports = reports_qs.count()

    # Filter periode rentang tanggal (start_date, end_date)
    start_date_str = request.GET.get('start_date', '').strip()
    end_date_str = request.GET.get('end_date', '').strip()

    start_date_obj = None
    end_date_obj = None

    if start_date_str:
        try:
            start_date_obj = datetime.strptime(start_date_str, '%Y-%m-%d').date()
        except ValueError:
            start_date_str = ''

    if end_date_str:
        try:
            end_date_obj = datetime.strptime(end_date_str, '%Y-%m-%d').date()
        except ValueError:
            end_date_str = ''

    # Otomatis rapikan jika input tanggal terbalik
    if start_date_obj and end_date_obj and start_date_obj > end_date_obj:
        start_date_obj, end_date_obj = end_date_obj, start_date_obj
        start_date_str, end_date_str = str(start_date_obj), str(end_date_obj)

    if start_date_obj:
        reports_qs = reports_qs.filter(report_date__gte=start_date_obj)
    if end_date_obj:
        reports_qs = reports_qs.filter(report_date__lte=end_date_obj)

    my_reports = reports_qs.order_by('-report_date')

    is_admin = _is_admin(request.user)
    kanit_setting = LaporPASetting.get_setting()
    operational_rows = get_report_operational_rows(today_report, include_inactive=False)
    all_operational_items = get_all_operational_items() if is_admin else []

    return render(request, 'workorders/list.html', {
        'today': today,
        'report': today_report,
        'buildings': buildings,
        'my_reports': my_reports,
        'total_my_reports': total_my_reports,
        'start_date': start_date_str,
        'end_date': end_date_str,
        'start_date_obj': start_date_obj,
        'end_date_obj': end_date_obj,
        'is_filtered': bool(start_date_str or end_date_str),
        'is_admin': is_admin,
        'kanit_setting': kanit_setting,
        'operational_rows': operational_rows,
        'all_operational_items': all_operational_items,
        'operational_input_types': LaporPAOperationalItem.INPUT_TYPE_CHOICES,
    })


@login_required
def lapor_pa_item_create_view(request):
    """Admin menambahkan item Kegiatan & Operasional Harian Asrama baru pada Lapor PA."""
    if not _is_admin(request.user):
        msg = 'Akses Ditolak: Hanya Admin yang dapat menambahkan Kegiatan & Operasional Harian Asrama.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    ensure_default_operational_items()
    data = _extract_payload(request)

    title = str(data.get('title', '')).strip()
    if not title:
        msg = 'Uraian kegiatan / tugas tidak boleh kosong.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('workorders')

    description = str(data.get('description', '')).strip()[:255]
    input_type = str(data.get('input_type', LaporPAOperationalItem.INPUT_ROOM_CHECKLIST)).strip()
    valid_types = {c[0] for c in LaporPAOperationalItem.INPUT_TYPE_CHOICES}
    if input_type not in valid_types:
        msg = 'Jenis input kegiatan tidak valid.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('workorders')

    default_text = str(data.get('default_text', '')).strip()
    raw_req = data.get('is_required', False)
    is_required = raw_req in (True, '1', 'true', 'True', 'on', 'yes')
    raw_active = data.get('is_active', True)
    is_active = raw_active in (True, '1', 'true', 'True', 'on', 'yes')

    max_order = LaporPAOperationalItem.objects.aggregate(m=Max('order'))['m'] or 0
    raw_order = data.get('order')
    try:
        order_val = max(1, int(raw_order)) if raw_order not in (None, '') else (max_order + 1)
    except (ValueError, TypeError):
        order_val = max_order + 1

    item = LaporPAOperationalItem.objects.create(
        title=title[:255],
        description=description,
        input_type=input_type,
        default_text=default_text,
        is_required=is_required,
        order=order_val,
        is_active=is_active,
    )

    regenerate_today_lapor_pa_pdfs()

    if _wants_json(request):
        return JsonResponse({
            'status': 'success',
            'message': f'Kegiatan "{item.title}" berhasil ditambahkan.',
            'item': _serialize_item(item),
        })

    messages.success(request, f'Kegiatan "{item.title}" berhasil ditambahkan ke Lapor PA.')
    return redirect('workorders')


@login_required
def lapor_pa_item_update_view(request, pk):
    """Admin mengubah item Kegiatan & Operasional Harian Asrama pada Lapor PA."""
    if not _is_admin(request.user):
        msg = 'Akses Ditolak: Hanya Admin yang dapat mengubah Kegiatan & Operasional Harian Asrama.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    item = get_object_or_404(LaporPAOperationalItem, pk=pk)
    data = _extract_payload(request)

    title = str(data.get('title', item.title)).strip()
    if not title:
        msg = 'Uraian kegiatan / tugas tidak boleh kosong.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('workorders')

    input_type = str(data.get('input_type', item.input_type)).strip()
    valid_types = {c[0] for c in LaporPAOperationalItem.INPUT_TYPE_CHOICES}
    if input_type not in valid_types:
        msg = 'Jenis input kegiatan tidak valid.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=400)
        messages.error(request, msg)
        return redirect('workorders')

    item.title = title[:255]
    item.description = str(data.get('description', item.description)).strip()[:255]
    item.input_type = input_type
    item.default_text = str(data.get('default_text', item.default_text)).strip()

    if 'is_required' in data:
        raw_req = data.get('is_required')
        item.is_required = raw_req in (True, '1', 'true', 'True', 'on', 'yes')
    elif not ('application/json' in (request.content_type or '')):
        item.is_required = False

    if 'is_active' in data:
        raw_active = data.get('is_active')
        item.is_active = raw_active in (True, '1', 'true', 'True', 'on', 'yes')

    raw_order = data.get('order')
    if raw_order not in (None, ''):
        try:
            item.order = max(1, int(raw_order))
        except (ValueError, TypeError):
            pass

    item.save()
    regenerate_today_lapor_pa_pdfs()

    if _wants_json(request):
        return JsonResponse({
            'status': 'success',
            'message': f'Kegiatan "{item.title}" berhasil diperbarui.',
            'item': _serialize_item(item),
        })

    messages.success(request, f'Kegiatan "{item.title}" berhasil diperbarui.')
    return redirect('workorders')


@login_required
def lapor_pa_item_delete_view(request, pk):
    """Admin menghapus item Kegiatan & Operasional Harian Asrama pada Lapor PA."""
    if not _is_admin(request.user):
        msg = 'Akses Ditolak: Hanya Admin yang dapat menghapus Kegiatan & Operasional Harian Asrama.'
        if _wants_json(request):
            return JsonResponse({'status': 'error', 'message': msg}, status=403)
        return HttpResponseForbidden(msg)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    item = get_object_or_404(LaporPAOperationalItem, pk=pk)
    deleted_title = item.title
    item.delete()

    regenerate_today_lapor_pa_pdfs()

    if _wants_json(request):
        return JsonResponse({
            'status': 'success',
            'message': f'Kegiatan "{deleted_title}" berhasil dihapus.',
        })

    messages.success(request, f'Kegiatan "{deleted_title}" berhasil dihapus dari Lapor PA.')
    return redirect('workorders')


@login_required
def lapor_pa_item_reorder_view(request, pk):
    """Admin memindahkan urutan item Kegiatan & Operasional Harian Asrama (naik/turun)."""
    if not _is_admin(request.user):
        return JsonResponse({'status': 'error', 'message': 'Hanya Admin yang dapat mengatur urutan kegiatan.'}, status=403)

    if request.method != 'POST':
        return JsonResponse({'status': 'error', 'message': 'Metode tidak diizinkan.'}, status=405)

    data = _extract_payload(request)
    direction = str(data.get('direction', '')).strip().lower()
    if direction not in ('up', 'down'):
        return JsonResponse({'status': 'error', 'message': 'Arah urutan harus "up" atau "down".'}, status=400)

    items = list(LaporPAOperationalItem.objects.all().order_by('order', 'id'))
    # Normalisasi urutan 1..N agar swap selalu konsisten
    for idx, obj in enumerate(items, 1):
        if obj.order != idx:
            obj.order = idx
            obj.save(update_fields=['order'])

    pos = next((i for i, obj in enumerate(items) if obj.pk == pk), None)
    if pos is None:
        return JsonResponse({'status': 'error', 'message': 'Item kegiatan tidak ditemukan.'}, status=404)

    target_pos = pos - 1 if direction == 'up' else pos + 1
    if 0 <= target_pos < len(items):
        cur_item = items[pos]
        swap_item = items[target_pos]
        cur_item.order, swap_item.order = swap_item.order, cur_item.order
        cur_item.save(update_fields=['order'])
        swap_item.save(update_fields=['order'])
        regenerate_today_lapor_pa_pdfs()

    return JsonResponse({
        'status': 'success',
        'message': 'Urutan kegiatan berhasil diperbarui.',
    })


@login_required
def toggle_kanit_signature_view(request, pk):
    """
    Toggle visibilitas tanda tangan Kanit Asrama (ADE SUGANDI):
    - HANYA dapat diakses dan dikontrol oleh Admin / Superuser
    - Dapat dipanggil via AJAX untuk respon instan tanpa reload halaman
    """
    if not _is_admin(request.user):
        return JsonResponse({'status': 'error', 'message': 'Hanya Admin yang berhak mengubah tampilan tanda tangan Kanit Asrama.'}, status=403)

    report = get_object_or_404(LaporPAReport, pk=pk)

    # Toggle status
    report.show_kanit_signature = not report.show_kanit_signature
    report.save(update_fields=['show_kanit_signature', 'updated_at'])

    # Sinkronkan ke pengaturan global agar laporan baru berikutnya mengikuti pilihan admin
    setting = LaporPASetting.get_setting()
    setting.show_kanit_signature = report.show_kanit_signature
    setting.updated_by = request.user
    setting.save()

    # Regenerate berkas PDF dengan status tanda tangan baru
    try:
        save_lapor_pa_pdf_file(report)
    except Exception as e:
        print("Gagal regenerate PDF saat toggle tanda tangan:", e)

    return JsonResponse({
        'status': 'success',
        'show_kanit_signature': report.show_kanit_signature,
        'message': f"Tanda tangan Kanit Asrama berhasil {'ditampilkan' if report.show_kanit_signature else 'disembunyikan'}."
    })


@login_required
def lapor_pa_pdf_download_view(request, pk):
    """
    Unduh / Lihat PDF LAPOR PA:
    - Hanya dapat dilihat oleh masing-masing pemilik akun (atau superuser)
    """
    report = get_object_or_404(LaporPAReport, pk=pk)

    # Validasi kepemilikan akun
    if report.officer != request.user and not _is_admin(request.user):
        return HttpResponseForbidden("Anda tidak berhak melihat file LAPOR PA milik petugas lain.")

    # Selalu pastikan file PDF diperbarui dengan data dan tanda tangan terbaru
    save_lapor_pa_pdf_file(report)

    try:
        report.pdf_file.open('rb')
        response = FileResponse(report.pdf_file, content_type='application/pdf')
        filename = f"LAPOR_PA_{report.officer.username}_{report.report_date.strftime('%Y%m%d')}.pdf"
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response
    except Exception:
        # Generate ulang on the fly jika berkas fisik sempat hilang
        from .pdf_generator import generate_lapor_pa_pdf_bytes
        pdf_bytes = generate_lapor_pa_pdf_bytes(report)
        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        filename = f"LAPOR_PA_{report.officer.username}_{report.report_date.strftime('%Y%m%d')}.pdf"
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response
