from datetime import datetime, time
from django.utils import timezone
from django.db.models import Q
from .models import LaporPAReport, LaporPASetting, LaporPAOperationalItem
from .pdf_generator import save_lapor_pa_pdf_file
from maintenance.models import DamageReport


DEFAULT_OPERATIONAL_ITEMS = [
    {
        'legacy_key': 'item1_kebersihan_kamar',
        'title': 'Melakukan kegiatan kebersihan kamar asrama',
        'description': 'Tugas kebersihan kamar rutin tercatat aktif secara otomatis untuk jadwal hari ini.',
        'input_type': LaporPAOperationalItem.INPUT_AUTO_CHECK,
        'default_text': '',
        'is_required': False,
        'order': 1,
    },
    {
        'legacy_key': 'item2_air_mineral',
        'title': 'Menyiapkan air mineral di kamar asrama',
        'description': 'Ceklist nama Gedung & nomor kamar',
        'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
        'default_text': '',
        'is_required': False,
        'order': 2,
    },
    {
        'legacy_key': 'item3_handuk_bersih',
        'title': 'Mengganti handuk kotor penghuni asrama dengan handuk bersih',
        'description': 'Ceklist nama Gedung & nomor kamar',
        'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
        'default_text': '',
        'is_required': False,
        'order': 3,
    },
    {
        'legacy_key': 'item4_sprei_bersih',
        'title': 'Mengganti sprei kotor penghuni asrama dengan sprei bersih',
        'description': 'Ceklist nama Gedung & nomor kamar',
        'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
        'default_text': '',
        'is_required': False,
        'order': 4,
    },
    {
        'legacy_key': 'item5_kunci_kamar',
        'title': 'Mengatur dan Menyiapkan kunci-kunci ruangan dan kamar asrama',
        'description': 'Ceklist nama Gedung & nomor kamar',
        'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
        'default_text': '',
        'is_required': False,
        'order': 5,
    },
    {
        'legacy_key': 'item6_laundry_kotor',
        'title': 'Mengambil pakaian kotor penghuni asrama untuk diserahkan ke Laundry',
        'description': 'Ceklist nama Gedung & nomor kamar',
        'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
        'default_text': '',
        'is_required': False,
        'order': 6,
    },
    {
        'legacy_key': 'item7_laundry_bersih',
        'title': 'Menyerahkan pakaian bersih dari Laundry kepada penghuni asrama',
        'description': 'Ceklist nama Gedung & nomor kamar',
        'input_type': LaporPAOperationalItem.INPUT_ROOM_CHECKLIST,
        'default_text': '',
        'is_required': False,
        'order': 7,
    },
    {
        'legacy_key': 'item8_kebersihan_lingkungan',
        'title': 'Melakukan Kebersihan di Lingkungan Asrama',
        'description': 'Isi manual rincian kegiatan lingkungan',
        'input_type': LaporPAOperationalItem.INPUT_MANUAL_TEXT,
        'default_text': 'Pembersihan rutin selasar gedung asrama, taman depan, dan pengosongan tempat sampah luar.',
        'is_required': True,
        'order': 8,
    },
]


def ensure_default_operational_items():
    """
    Memastikan daftar item Kegiatan & Operasional Harian Asrama bawaan (8 item standar)
    terinisialisasi satu kali. Jika Admin mengubah atau menghapus item, perubahan tersebut dihormati.
    """
    setting = LaporPASetting.get_setting()
    if not setting.operational_items_initialized:
        if not LaporPAOperationalItem.objects.exists():
            LaporPAOperationalItem.objects.bulk_create([
                LaporPAOperationalItem(**item_data, is_active=True)
                for item_data in DEFAULT_OPERATIONAL_ITEMS
            ])
        setting.operational_items_initialized = True
        setting.save(update_fields=['operational_items_initialized', 'updated_at'])


def get_active_operational_items():
    ensure_default_operational_items()
    return list(LaporPAOperationalItem.objects.filter(is_active=True).order_by('order', 'id'))


def get_all_operational_items():
    ensure_default_operational_items()
    return list(LaporPAOperationalItem.objects.all().order_by('order', 'id'))


def get_operational_item_value(report, item):
    responses = report.operational_responses if isinstance(report.operational_responses, dict) else {}
    key_id = str(item.id)

    if key_id in responses:
        raw_val = responses[key_id]
    elif item.legacy_key and hasattr(report, item.legacy_key):
        raw_val = getattr(report, item.legacy_key)
    else:
        if item.input_type == LaporPAOperationalItem.INPUT_AUTO_CHECK:
            raw_val = True
        elif item.input_type == LaporPAOperationalItem.INPUT_CHECKBOX:
            raw_val = False
        elif item.input_type == LaporPAOperationalItem.INPUT_ROOM_CHECKLIST:
            raw_val = []
        else:
            raw_val = item.default_text or ''

    if item.input_type == LaporPAOperationalItem.INPUT_AUTO_CHECK:
        return True if raw_val is None else bool(raw_val)
    if item.input_type == LaporPAOperationalItem.INPUT_CHECKBOX:
        return bool(raw_val)
    if item.input_type == LaporPAOperationalItem.INPUT_ROOM_CHECKLIST:
        return list(raw_val) if isinstance(raw_val, list) else []
    return '' if raw_val is None else str(raw_val)


def set_operational_item_value(report, item, value):
    if not isinstance(report.operational_responses, dict):
        report.operational_responses = {}

    if item.input_type == LaporPAOperationalItem.INPUT_AUTO_CHECK:
        norm = True if value is None else bool(value)
    elif item.input_type == LaporPAOperationalItem.INPUT_CHECKBOX:
        norm = bool(value)
    elif item.input_type == LaporPAOperationalItem.INPUT_ROOM_CHECKLIST:
        norm = [str(v).strip() for v in value if str(v).strip()] if isinstance(value, (list, tuple)) else []
    else:
        norm = '' if value is None else str(value).strip()

    report.operational_responses[str(item.id)] = norm

    if item.legacy_key and hasattr(report, item.legacy_key):
        setattr(report, item.legacy_key, norm)


def get_report_operational_rows(report, include_inactive=False):
    items = get_all_operational_items() if include_inactive else get_active_operational_items()
    rows = []
    for idx, item in enumerate(items, 1):
        val = get_operational_item_value(report, item)
        rows.append({
            'index': idx,
            'item': item,
            'value': val,
            'dom_prefix': item.dom_prefix,
            'field_name': item.field_name,
        })
    return rows


def regenerate_today_lapor_pa_pdfs():
    """Memperbarui file PDF laporan Lapor PA hari berjalan agar mengikuti susunan kegiatan terbaru."""
    today = timezone.localdate()
    today_reports = LaporPAReport.objects.filter(report_date=today).select_related('officer')
    for rep in today_reports:
        try:
            save_lapor_pa_pdf_file(rep)
        except Exception as e:
            print("Gagal regenerate PDF Lapor PA:", e)


def build_damage_report_texts(report_date):
    """
    Menghasilkan rangkuman teks kerusakan, perbaikan, catatan temuan,
    dan catatan masa lampau (kerusakan yang belum terselesaikan) berdasarkan tanggal laporan:
    - Setiap ada laporan kerusakan hari ini -> menjadi Catatan Temuan & Laporan Kerusakan
    - Laporan kerusakan yang belum terselesaikan dari hari-hari sebelumnya -> menjadi Catatan Masa Lampau
    """
    start_of_day = timezone.make_aware(datetime.combine(report_date, time.min))
    end_of_day = timezone.make_aware(datetime.combine(report_date, time.max))

    # 1. Laporan Kerusakan Hari Ini (Hanya dari gedung aktif atau area umum)
    today_damages = DamageReport.objects.filter(
        reported_at__range=(start_of_day, end_of_day)
    ).filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    ).select_related('room', 'reporter', 'repair_officer').order_by('reported_at')

    kerusakan_lines = []
    temuan_lines = []
    for d in today_damages:
        loc = d.location_name
        pelapor = d.reporter_name or (d.reporter.full_name if d.reporter else 'Penghuni/Petugas')
        prog_display = d.get_progress_display()
        kerusakan_lines.append(f"• [{d.code}] {loc}: {d.description} (Pelapor: {pelapor}, Status: {prog_display})")
        # Setiap laporan kerusakan otomatis menjadi catatan temuan
        temuan_lines.append(f"• [Temuan Kerusakan] [{d.code}] {loc}: {d.description} (Pelapor: {pelapor}, Status: {prog_display})")

    # 2. Laporan Perbaikan Hari Ini (Hanya dari gedung aktif atau area umum)
    today_repairs = DamageReport.objects.filter(
        Q(reported_at__range=(start_of_day, end_of_day), progress__in=[DamageReport.PROGRESS_ON_PROCESS, DamageReport.PROGRESS_SELESAI]) |
        Q(completed_at__range=(start_of_day, end_of_day))
    ).filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    ).distinct().select_related('room', 'reporter', 'repair_officer').order_by('-completed_at', '-reported_at')

    perbaikan_lines = []
    for d in today_repairs:
        loc = d.location_name
        act = d.action_taken or "Sedang dalam proses perbaikan"
        teknisi = d.repair_officer.full_name if d.repair_officer else 'Petugas/Teknisi'
        perbaikan_lines.append(f"• [{d.code}] {loc}: {act} (Teknisi: {teknisi}, Status: {d.get_progress_display()})")

    # 3. Laporan Kerusakan yang Belum Terselesaikan (Catatan Masa Lampau)
    # Kerusakan yang dilaporkan sebelum hari laporan ini dan statusnya belum selesai (Gedung aktif atau area umum)
    unresolved_past_damages = DamageReport.objects.filter(
        reported_at__lt=start_of_day
    ).exclude(
        progress=DamageReport.PROGRESS_SELESAI
    ).filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    ).select_related('room', 'reporter', 'repair_officer').order_by('reported_at')

    masa_lampau_lines = []
    for d in unresolved_past_damages:
        loc = d.location_name
        pelapor = d.reporter_name or (d.reporter.full_name if d.reporter else 'Penghuni/Petugas')
        date_str = d.reported_at.strftime('%d/%m/%Y')
        masa_lampau_lines.append(f"• [{d.code}] {loc}: {d.description} (Dilaporkan: {date_str}, Pelapor: {pelapor}, Status: {d.get_progress_display()})")

    kerusakan_text = "\n".join(kerusakan_lines) if kerusakan_lines else "Tidak ada laporan kerusakan baru pada hari ini."
    perbaikan_text = "\n".join(perbaikan_lines) if perbaikan_lines else "Tidak ada catatan perbaikan kerusakan pada hari ini."
    temuan_text = "\n".join(temuan_lines) if temuan_lines else "Tidak ada catatan temuan kerusakan baru pada hari ini."
    masa_lampau_text = "\n".join(masa_lampau_lines) if masa_lampau_lines else "Tidak ada catatan masa lampau (seluruh laporan kerusakan masa lampau telah terselesaikan)."

    return {
        'kerusakan_text': kerusakan_text,
        'perbaikan_text': perbaikan_text,
        'temuan_text': temuan_text,
        'masa_lampau_text': masa_lampau_text,
    }


def sync_damage_reports_to_lapor_pa(report, save=True):
    """
    Menyelaraskan data kerusakan, perbaikan, catatan temuan,
    dan catatan masa lampau pada laporan LaporPA:
    - Menjaga catatan manual tambahan yang mungkin dimasukkan oleh petugas
    - Menjamin temuan dari DamageReport dan kerusakan masa lampau selalu terkini
    """
    texts = build_damage_report_texts(report.report_date)

    # Pertahankan catatan manual jika ada
    def merge_text(new_text, existing_text, prefix_bullet="• ["):
        if not existing_text or not str(existing_text).strip():
            return new_text
        if existing_text.strip().startswith("Tidak ada "):
            return new_text
        # Cari baris-baris manual yang tidak diawali oleh bullet sistem
        manual_lines = [
            line for line in existing_text.splitlines()
            if line.strip() and not line.strip().startswith(prefix_bullet) and not line.strip().startswith("• [") and not line.strip().startswith("Tidak ada ")
        ]
        if manual_lines:
            if new_text.startswith("Tidak ada "):
                return "\n".join(manual_lines)
            return new_text + "\n" + "\n".join(manual_lines)
        return new_text

    new_item9 = merge_text(texts['kerusakan_text'], report.item9_laporan_kerusakan)
    new_item10 = merge_text(texts['perbaikan_text'], report.item10_laporan_perbaikan)
    new_item11 = merge_text(texts['temuan_text'], report.item11_catatan_temuan, prefix_bullet="• [Temuan Kerusakan]")
    new_lampau = merge_text(texts['masa_lampau_text'], report.catatan_masa_lampau)

    has_changed = (
        new_item9 != report.item9_laporan_kerusakan
        or new_item10 != report.item10_laporan_perbaikan
        or new_item11 != report.item11_catatan_temuan
        or new_lampau != report.catatan_masa_lampau
    )

    report.item9_laporan_kerusakan = new_item9
    report.item10_laporan_perbaikan = new_item10
    report.item11_catatan_temuan = new_item11
    report.catatan_masa_lampau = new_lampau

    if save and (has_changed or not report.pdf_file):
        if has_changed:
            report.save(update_fields=[
                'item9_laporan_kerusakan',
                'item10_laporan_perbaikan',
                'item11_catatan_temuan',
                'catatan_masa_lampau',
                'updated_at'
            ])
        try:
            save_lapor_pa_pdf_file(report)
        except Exception as e:
            print("Gagal generate PDF saat sync Lapor PA:", e)

    return report


def get_or_create_daily_lapor_pa(officer, report_date=None):
    """
    Mengambil atau membuat entri LaporPAReport harian untuk petugas:
    - Otomatis dibuat jika petugas login atau mengakses halaman
    - Otomatis mengambil laporan kerusakan & perbaikan hari ini
    - Otomatis mengambil catatan temuan dari laporan kerusakan
    - Otomatis mencatat kerusakan belum terselesaikan ke Catatan Masa Lampau
    - Otomatis menghasilkan dan menyimpan file PDF awal
    """
    if not officer or not officer.is_authenticated:
        return None

    if report_date is None:
        report_date = timezone.localdate()

    report = LaporPAReport.objects.filter(officer=officer, report_date=report_date).first()
    if not report:
        ensure_default_operational_items()
        texts = build_damage_report_texts(report_date)
        kanit_setting = LaporPASetting.get_setting()

        # Ambil tanda tangan petugas terdahulu jika ada agar petugas tidak harus tanda tangan ulang tiap hari
        last_sig_report = LaporPAReport.objects.filter(officer=officer).exclude(officer_signature='').order_by('-report_date').first()
        initial_officer_sig = last_sig_report.officer_signature if last_sig_report else ''

        # Siapkan default text untuk item manual
        active_items = get_active_operational_items()
        initial_responses = {}
        item8_default = "Pembersihan rutin selasar gedung asrama, taman depan, dan pengosongan tempat sampah luar."
        for it in active_items:
            if it.input_type == LaporPAOperationalItem.INPUT_AUTO_CHECK:
                initial_responses[str(it.id)] = True
            elif it.input_type == LaporPAOperationalItem.INPUT_CHECKBOX:
                initial_responses[str(it.id)] = False
            elif it.input_type == LaporPAOperationalItem.INPUT_ROOM_CHECKLIST:
                initial_responses[str(it.id)] = []
            else:
                initial_responses[str(it.id)] = it.default_text or ''
                if it.legacy_key == 'item8_kebersihan_lingkungan' and it.default_text:
                    item8_default = it.default_text

        report = LaporPAReport.objects.create(
            officer=officer,
            report_date=report_date,
            item1_kebersihan_kamar=True,  # Otomatis terceklist
            item8_kebersihan_lingkungan=item8_default,
            item9_laporan_kerusakan=texts['kerusakan_text'],
            item10_laporan_perbaikan=texts['perbaikan_text'],
            item11_catatan_temuan=texts['temuan_text'],
            catatan_masa_lampau=texts['masa_lampau_text'],
            show_kanit_signature=kanit_setting.show_kanit_signature,
            officer_signature=initial_officer_sig,
            operational_responses=initial_responses,
        )

        try:
            save_lapor_pa_pdf_file(report)
        except Exception as e:
            print("Gagal generate PDF Lapor PA awal:", e)
    else:
        # Selaraskan jika ada laporan kerusakan baru atau perubahan status perbaikan
        sync_damage_reports_to_lapor_pa(report, save=True)

    return report
