from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponse, HttpResponseForbidden, FileResponse, JsonResponse
from django.utils import timezone
from datetime import datetime
from .models import LaporPAReport, WorkEntry, LaporPASetting
from .services import get_or_create_daily_lapor_pa
from .pdf_generator import save_lapor_pa_pdf_file
from rooms.models import Building, Room
from access.permissions import can_view


@login_required
def workorders_view(request):
    """
    LAPOR PA (Laporan Petugas Asrama):
    - Ceklist operasional dan kebersihan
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

    # Ambil atau otomatis buat laporan hari ini untuk petugas yang login
    today_report = get_or_create_daily_lapor_pa(request.user, report_date=today)

    if request.method == 'POST':
        # 1) Kegiatan kebersihan kamar asrama (otomatis terceklist, tetap true)
        item1_kebersihan = request.POST.get('item1_kebersihan_kamar') == 'on' or True
        today_report.item1_kebersihan_kamar = item1_kebersihan

        # 2) Air mineral di kamar (Ceklist nama Gedung, nomor kamar)
        today_report.item2_air_mineral = request.POST.getlist('item2_air_mineral')

        # 3) Handuk bersih
        today_report.item3_handuk_bersih = request.POST.getlist('item3_handuk_bersih')

        # 4) Sprei bersih
        today_report.item4_sprei_bersih = request.POST.getlist('item4_sprei_bersih')

        # 5) Kunci-kunci ruangan dan kamar
        today_report.item5_kunci_kamar = request.POST.getlist('item5_kunci_kamar')

        # 6) Ambil pakaian kotor ke Laundry
        today_report.item6_laundry_kotor = request.POST.getlist('item6_laundry_kotor')

        # 7) Serahkan pakaian bersih dari Laundry
        today_report.item7_laundry_bersih = request.POST.getlist('item7_laundry_bersih')

        # 8) Kebersihan lingkungan (isi manual)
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
        if request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin':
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

    is_admin = request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'
    kanit_setting = LaporPASetting.get_setting()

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
    })


@login_required
def toggle_kanit_signature_view(request, pk):
    """
    Toggle visibilitas tanda tangan Kanit Asrama (ADE SUGANDI):
    - HANYA dapat diakses dan dikontrol oleh Admin / Superuser
    - Dapat dipanggil via AJAX untuk respon instan tanpa reload halaman
    """
    if not (request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'):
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
    if report.officer != request.user and not (request.user.is_superuser or request.user.role == 'Admin'):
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
