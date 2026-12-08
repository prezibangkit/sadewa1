import base64
import io
import os
import re
from datetime import datetime
from django.conf import settings
from django.utils import timezone
import openpyxl
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image as RLImage
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT


def clean_filename(name):
    """Membersihkan karakter khusus pada nama file."""
    cleaned = re.sub(r'[\\/*?:"<>|]', '_', name or 'Rekap_Presensi')
    cleaned = re.sub(r'\s+', '_', cleaned).strip('_')
    return cleaned[:60]


def get_kanit_signature_path():
    """Mencari path absolut file gambar tanda tangan Kepala Unit Asrama (Ade Sugandi)."""
    candidates = [
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def decode_base64_signature(sig_data):
    """Mendekode data URL base64 tanda tangan menjadi bytes gambar."""
    if not sig_data or not isinstance(sig_data, str):
        return None
    raw = sig_data.strip()
    if not raw:
        return None
    try:
        if 'base64,' in raw:
            raw = raw.split('base64,', 1)[1]
        return base64.b64decode(raw.strip())
    except Exception:
        return None


def format_duration(departure_at, return_at, shift_ended=False):
    """Menghitung dan memformat durasi jam kerja dari waktu masuk dan pulang."""
    if not departure_at:
        return 'Tidak Melakukan Presensi' if shift_ended else '-'
    if not return_at:
        return 'Tidak Melakukan Presensi' if shift_ended else 'Sedang Bertugas'
    diff = return_at - departure_at
    total_seconds = int(diff.total_seconds())
    if total_seconds < 0:
        return '-'
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours} Jam {minutes} Menit"
    return f"{minutes} Menit"


def prepare_attendance_dict(session, tolerance_minutes=None, now=None):
    """
    Format data sesi kehadiran menjadi dictionary siap pakai untuk export.
    Mendukung objek AttendanceSession maupun objek jadwal piket tanpa presensi.
    """
    from .models import AttendanceRecapSetting, evaluate_attendance_status

    if tolerance_minutes is None:
        try:
            tolerance_minutes = AttendanceRecapSetting.get_solo().late_tolerance_minutes
        except Exception:
            tolerance_minutes = 15

    officer = getattr(session, 'officer', None)
    officer_name = (officer.full_name or officer.username) if officer else 'Petugas'
    username = officer.username if officer else '-'

    work_date_str = session.work_date.strftime('%d/%m/%Y') if session.work_date else '-'

    status_info = getattr(session, 'status_info', None)
    if not status_info and session.work_date:
        status_info = evaluate_attendance_status(
            session.work_date,
            session.shift,
            session.departure_at,
            session.return_at,
            tolerance_minutes=tolerance_minutes,
            now=now,
        )
    status_info = status_info or {}
    shift_ended = bool(status_info.get('shift_ended'))

    if session.departure_at:
        dep_time = timezone.localtime(session.departure_at).strftime('%H:%M:%S WIB')
    elif shift_ended:
        dep_time = 'Tidak Melakukan Presensi'
    else:
        dep_time = '-'

    dep_status = status_info.get('departure_status') or ('Tepat Waktu' if session.departure_at else 'Belum Presensi')
    dep_loc = (getattr(session, 'departure_location', '') or '').strip() or '-'
    dep_gps = (getattr(session, 'departure_gps', '') or '').strip() or '-'

    if session.return_at:
        ret_time = timezone.localtime(session.return_at).strftime('%H:%M:%S WIB')
    elif shift_ended:
        ret_time = 'Tidak Melakukan Presensi'
    elif session.departure_at:
        ret_time = 'Sedang Bertugas'
    else:
        ret_time = '-'

    ret_status = status_info.get('return_status') or ('Selesai' if session.return_at else ('Sedang Bertugas' if session.departure_at else 'Belum Presensi'))

    ret_loc = (getattr(session, 'return_location', '') or '').strip() or '-'
    ret_gps = (getattr(session, 'return_gps', '') or '').strip() or '-'

    duration_str = format_duration(session.departure_at, session.return_at, shift_ended=shift_ended)
    notes_str = (getattr(session, 'notes', '') or '').strip() or '-'

    return {
        'id': getattr(session, 'id', None),
        'officer_name': officer_name,
        'officer_username': f"@{username}" if username != '-' else '-',
        'work_date': work_date_str,
        'shift': f"Shift {session.shift}" if session.shift and not str(session.shift).lower().startswith(('shift', 'full')) else (session.shift or '-'),
        'departure_time': dep_time,
        'departure_status': dep_status,
        'departure_location': dep_loc,
        'departure_gps': dep_gps,
        'return_time': ret_time,
        'return_status': ret_status,
        'return_location': ret_loc,
        'return_gps': ret_gps,
        'work_duration': duration_str,
        'notes': notes_str,
    }


def get_attendance_column_definitions(selected_columns=None, include_ttd=False):
    """
    Definisi kolom rekap presensi yang dapat dipilih (checklist) saat export.
    Format: (col_key, label, default_width, align)
    """
    all_cols = [
        ('no', 'NO', 5, 'center'),
        ('officer_name', 'NAMA PETUGAS', 22, 'left'),
        ('officer_username', 'USERNAME / ID', 14, 'center'),
        ('work_date', 'TANGGAL TUGAS', 14, 'center'),
        ('shift', 'SHIFT JAGA', 12, 'center'),
        ('departure_time', 'JAM MASUK', 14, 'center'),
        ('departure_status', 'STATUS MASUK', 14, 'center'),
        ('departure_location', 'LOKASI MASUK', 22, 'left'),
        ('departure_gps', 'GPS MASUK', 18, 'center'),
        ('return_time', 'JAM PULANG', 14, 'center'),
        ('return_status', 'STATUS PULANG', 14, 'center'),
        ('return_location', 'LOKASI PULANG', 22, 'left'),
        ('return_gps', 'GPS PULANG', 18, 'center'),
        ('work_duration', 'DURASI KERJA', 16, 'center'),
        ('notes', 'CATATAN', 20, 'left'),
    ]

    if selected_columns:
        cols = [c for c in all_cols if c[0] in selected_columns]
    else:
        # Default pilihan kolom standar jika tidak ditentukan
        default_keys = {
            'no', 'officer_name', 'work_date', 'shift',
            'departure_time', 'departure_status', 'departure_location',
            'return_time', 'return_status', 'return_location', 'work_duration', 'notes'
        }
        cols = [c for c in all_cols if c[0] in default_keys]

    # Pastikan kolom No selalu ada di awal jika ada kolom lain
    if cols and not any(c[0] == 'no' for c in cols):
        cols.insert(0, ('no', 'NO', 5, 'center'))

    # Tambahkan kolom TTD di akhir jika diminta
    if include_ttd or (selected_columns and 'ttd' in selected_columns):
        if not any(c[0] == 'ttd' for c in cols):
            cols.append(('ttd', 'TANDA TANGAN (TTD)', 20, 'center'))

    return cols


def generate_attendance_excel(attendances_data, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat file Excel (.xlsx) Rekap Kehadiran Petugas:
    - Full colour dengan Navy Header (#1E3A8A)
    - Tanpa sub-judul BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)
    - Tanpa baris jumlah total data di bawah tabel
    - Blok tanda tangan:
      * Sebelah Kiri: Mengetahui, Kepala Unit Asrama (ADE SUGANDI) + TTD
      * Sebelah Kanan: Pembuat Laporan (sesuai nama akun) + TTD
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Presensi"

    cols_def = get_attendance_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def) or 1

    # Palet Warna SADEWA
    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    alt_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    ttd_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    font_title = Font(name="Calibri", size=15, bold=True, color="1E3A8A")
    font_meta = Font(name="Calibri", size=10, bold=True, color="0F172A")
    font_header = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=11, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=11, bold=True, color="0F172A")

    border_thin = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    meta = meta_info or {}
    period_str = meta.get('period_str', 'Semua Periode')
    shift_info = meta.get('shift_filter', 'Semua Shift')
    officer_info = meta.get('officer_filter', 'Semua Petugas')
    reporter_name = (meta.get('reporter_name') or 'Petugas Pembuat Laporan').strip()
    show_kanit_ttd = meta.get('show_kanit_ttd', True)
    kanit_sig_b64 = meta.get('kanit_signature', '')
    reporter_sig_b64 = meta.get('reporter_signature', '')
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')

    # 1. Judul Dokumen (tanpa sub-judul BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    cell_t = ws.cell(row=1, column=1, value="LAPORAN REKAPITULASI PRESENSI PETUGAS JAGA ASRAMA BP3 CURUG")
    cell_t.font = font_title
    cell_t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # 2. Keterangan Filter & Waktu Cetak (tanpa total data)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    meta_text = f"Periode: {period_str}  |  Shift: {shift_info}  |  Petugas: {officer_info}  |  Dicetak: {now_str} WIB"
    cell_m = ws.cell(row=2, column=1, value=meta_text)
    cell_m.font = font_meta
    cell_m.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    ws.row_dimensions[3].height = 8

    # 3. Table Header (Baris 4)
    header_row_idx = 4
    ws.row_dimensions[header_row_idx].height = 28
    for col_idx, (col_key, label, default_w, align_type) in enumerate(cols_def, 1):
        c = ws.cell(row=header_row_idx, column=col_idx, value=label)
        c.font = font_header
        c.fill = navy_fill
        c.border = cell_border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max(default_w, 10)

    # 4. Data Rows (Mulai Baris 5, tanpa baris ringkasan total di bawah tabel)
    start_data_row = 5
    for idx, att in enumerate(attendances_data, 1):
        r_idx = start_data_row + idx - 1
        ws.row_dimensions[r_idx].height = 24
        row_fill = alt_fill if (idx % 2 == 0) else white_fill

        for c_idx, (col_key, _, _, align_type) in enumerate(cols_def, 1):
            cell_f = font_cell
            val = ""

            if col_key == 'no':
                val = idx
            elif col_key == 'officer_name':
                val = att.get('officer_name', '-')
                cell_f = font_cell_bold
            elif col_key == 'officer_username':
                val = att.get('officer_username', '-')
            elif col_key == 'work_date':
                val = att.get('work_date', '-')
            elif col_key == 'shift':
                val = att.get('shift', '-')
                cell_f = font_cell_bold
            elif col_key == 'departure_time':
                val = att.get('departure_time', '-')
            elif col_key == 'departure_status':
                val = att.get('departure_status', '-')
            elif col_key == 'departure_location':
                val = att.get('departure_location', '-')
            elif col_key == 'departure_gps':
                val = att.get('departure_gps', '-')
            elif col_key == 'return_time':
                val = att.get('return_time', '-')
            elif col_key == 'return_status':
                val = att.get('return_status', '-')
            elif col_key == 'return_location':
                val = att.get('return_location', '-')
            elif col_key == 'return_gps':
                val = att.get('return_gps', '-')
            elif col_key == 'work_duration':
                val = att.get('work_duration', '-')
                cell_f = font_cell_bold
            elif col_key == 'notes':
                val = att.get('notes', '-')
            elif col_key == 'ttd':
                val = f"{idx}. ....................."

            c = ws.cell(row=r_idx, column=c_idx, value=val)
            c.font = cell_f
            c.fill = ttd_fill if col_key == 'ttd' else row_fill
            c.border = cell_border
            c.alignment = Alignment(horizontal=align_type, vertical="center", wrap_text=True)

    # 5. Blok Tanda Tangan Pengesahan di Bawah Tabel
    #    Sebelah Kiri  : Mengetahui, Kepala Unit Asrama (ADE SUGANDI)
    #    Sebelah Kanan : Pembuat Laporan (Nama sesuai akun)
    last_row_idx = max(header_row_idx, start_data_row + len(attendances_data) - 1)
    sign_start_row = last_row_idx + 2
    ws.row_dimensions[sign_start_row].height = 18
    ws.row_dimensions[sign_start_row + 1].height = 18

    left_col = 2 if num_cols >= 3 else 1
    mid_col = max(1, num_cols // 2)
    right_col = max(mid_col + 1, num_cols - 2) if num_cols >= 4 else num_cols

    now_local = timezone.localtime()
    MONTHS_ID = ['', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
    date_id_str = f"{now_local.day} {MONTHS_ID[now_local.month]} {now_local.year}"

    # Sebelah Kiri: Mengetahui Kepala Unit Asrama
    ws.cell(row=sign_start_row, column=left_col, value="Mengetahui,").font = font_cell
    ws.cell(row=sign_start_row + 1, column=left_col, value="Kepala Unit Asrama,").font = font_cell_bold

    # Sebelah Kanan: Pembuat Laporan
    ws.cell(row=sign_start_row, column=right_col, value=f"Curug, {date_id_str}").font = font_cell
    ws.cell(row=sign_start_row + 1, column=right_col, value="Pembuat Laporan,").font = font_cell_bold

    # Sisipkan gambar tanda tangan (jika ada) pada area baris tanda tangan
    open_streams = []
    img_anchor_row = sign_start_row + 2

    if show_kanit_ttd:
        kanit_bytes = decode_base64_signature(kanit_sig_b64)
        if kanit_bytes:
            try:
                bio = io.BytesIO(kanit_bytes)
                open_streams.append(bio)
                xl_img = XLImage(bio)
                xl_img.width = 110
                xl_img.height = 55
                ws.add_image(xl_img, f"{get_column_letter(left_col)}{img_anchor_row}")
            except Exception:
                pass
        else:
            kanit_path = get_kanit_signature_path()
            if kanit_path:
                try:
                    xl_img = XLImage(kanit_path)
                    xl_img.width = 110
                    xl_img.height = 55
                    ws.add_image(xl_img, f"{get_column_letter(left_col)}{img_anchor_row}")
                except Exception:
                    pass

    rep_bytes = decode_base64_signature(reporter_sig_b64)
    if rep_bytes:
        try:
            bio_rep = io.BytesIO(rep_bytes)
            open_streams.append(bio_rep)
            xl_rep_img = XLImage(bio_rep)
            xl_rep_img.width = 110
            xl_rep_img.height = 55
            ws.add_image(xl_rep_img, f"{get_column_letter(right_col)}{img_anchor_row}")
        except Exception:
            pass

    # Nama Penandatangan
    sign_name_row = sign_start_row + 6
    font_sign_name = Font(name="Calibri", size=11, bold=True, underline="single", color="0F172A")

    cell_kanit = ws.cell(row=sign_name_row, column=left_col, value="ADE SUGANDI")
    cell_kanit.font = font_sign_name

    cell_reporter = ws.cell(row=sign_name_row, column=right_col, value=reporter_name)
    cell_reporter.font = font_sign_name

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_attendance_pdf(attendances_data, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat file PDF Rekap Kehadiran Petugas:
    - Format A4 Landscape, margin 20pt
    - Tanpa sub-judul BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)
    - Tanpa baris jumlah total data pada tabel
    - Blok tanda tangan:
      * Sebelah Kiri: Mengetahui, Kepala Unit Asrama (ADE SUGANDI) + TTD
      * Sebelah Kanan: Pembuat Laporan (sesuai nama akun) + TTD
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=20,
        bottomMargin=20
    )

    page_width, page_height = landscape(A4)
    usable_width = page_width - doc.leftMargin - doc.rightMargin

    cols_def = get_attendance_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def) or 1

    # Hitung lebar kolom proporsional
    total_default_w = sum(w for _, _, w, _ in cols_def) or 1
    col_widths = [(w / total_default_w) * usable_width for _, _, w, _ in cols_def]

    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'AttDocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=4,
    )
    style_meta = ParagraphStyle(
        'AttDocMeta',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
        spaceAfter=8,
    )

    meta = meta_info or {}
    period_str = meta.get('period_str', 'Semua Periode')
    shift_info = meta.get('shift_filter', 'Semua Shift')
    officer_info = meta.get('officer_filter', 'Semua Petugas')
    reporter_name = (meta.get('reporter_name') or 'Petugas Pembuat Laporan').strip()
    show_kanit_ttd = meta.get('show_kanit_ttd', True)
    kanit_sig_b64 = meta.get('kanit_signature', '')
    reporter_sig_b64 = meta.get('reporter_signature', '')
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')

    story = [
        Paragraph("LAPORAN REKAPITULASI PRESENSI PETUGAS JAGA ASRAMA BP3 CURUG", style_title),
        Paragraph(
            f"Periode: {period_str} &nbsp;&bull;&nbsp; Shift: {shift_info} &nbsp;&bull;&nbsp; Petugas: {officer_info} &nbsp;&bull;&nbsp; Dicetak: {now_str} WIB",
            style_meta
        ),
    ]

    # Penentuan ukuran huruf tabel berdasarkan jumlah kolom
    if num_cols >= 12:
        table_font_size = 7.5
        table_leading = 9.5
    elif num_cols >= 9:
        table_font_size = 8.5
        table_leading = 11.0
    else:
        table_font_size = 9.5
        table_leading = 12.5

    table_data = []

    # 1. Header Tabel
    hdr_row = []
    for _, label, _, _ in cols_def:
        hdr_p = Paragraph(
            f"<b>{label.upper()}</b>",
            ParagraphStyle(
                'TH_Att_Style',
                alignment=TA_CENTER,
                fontName='Helvetica-Bold',
                fontSize=table_font_size,
                leading=table_leading,
                textColor=colors.white
            )
        )
        hdr_row.append(hdr_p)
    table_data.append(hdr_row)

    # 2. Data Rows (tanpa baris ringkasan jumlah total data)
    for idx, att in enumerate(attendances_data, 1):
        row_cells = []
        for col_key, _, _, align_type in cols_def:
            p_align = TA_CENTER if align_type == 'center' else (TA_RIGHT if align_type == 'right' else TA_LEFT)
            cell_txt = ""

            if col_key == 'no':
                cell_txt = str(idx)
            elif col_key == 'officer_name':
                cell_txt = f"<b>{att.get('officer_name', '-')}</b>"
            elif col_key == 'officer_username':
                cell_txt = att.get('officer_username', '-')
            elif col_key == 'work_date':
                cell_txt = att.get('work_date', '-')
            elif col_key == 'shift':
                cell_txt = f"<b>{att.get('shift', '-')}</b>"
            elif col_key == 'departure_time':
                cell_txt = f"<font color='#047857'><b>{att.get('departure_time', '-')}</b></font>"
            elif col_key == 'departure_status':
                cell_txt = att.get('departure_status', '-')
            elif col_key == 'departure_location':
                cell_txt = att.get('departure_location', '-')
            elif col_key == 'departure_gps':
                cell_txt = att.get('departure_gps', '-')
            elif col_key == 'return_time':
                ret_val = att.get('return_time', '-')
                color_ret = '#B91C1C' if ret_val != 'Sedang Bertugas' else '#D97706'
                cell_txt = f"<font color='{color_ret}'><b>{ret_val}</b></font>"
            elif col_key == 'return_status':
                cell_txt = att.get('return_status', '-')
            elif col_key == 'return_location':
                cell_txt = att.get('return_location', '-')
            elif col_key == 'return_gps':
                cell_txt = att.get('return_gps', '-')
            elif col_key == 'work_duration':
                cell_txt = f"<b>{att.get('work_duration', '-')}</b>"
            elif col_key == 'notes':
                cell_txt = att.get('notes', '-')
            elif col_key == 'ttd':
                cell_txt = f"&nbsp;&nbsp;{idx}. .........."

            cell_p = Paragraph(
                cell_txt,
                ParagraphStyle(
                    f'Cell_Att_{col_key}_{idx}',
                    alignment=p_align,
                    fontName='Helvetica',
                    fontSize=table_font_size,
                    leading=table_leading,
                    textColor=colors.HexColor('#0F172A')
                )
            )
            row_cells.append(cell_p)
        table_data.append(row_cells)

    t = Table(table_data, colWidths=col_widths, repeatRows=1)

    table_style_list = [
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        # Header Row
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, 0), 1.2, colors.HexColor('#0F172A')),
        ('TOPPADDING', (0, 0), (-1, 0), 5),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 5),
        # Data Rows
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('TOPPADDING', (0, 1), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 4),
    ]
    if len(attendances_data) > 0:
        table_style_list.append(
            ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')])
        )

    t.setStyle(TableStyle(table_style_list))
    story.append(t)

    # 3. Blok Tanda Tangan
    #    Sebelah Kiri  : Mengetahui, Kepala Unit Asrama (ADE SUGANDI)
    #    Sebelah Kanan : Pembuat Laporan (Nama sesuai akun)
    story.append(Spacer(1, 14))
    now_local = timezone.localtime()
    MONTHS_ID = ['', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
    date_id_str = f"{now_local.day} {MONTHS_ID[now_local.month]} {now_local.year}"

    style_sign_center = ParagraphStyle(
        'SignCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A')
    )

    # Flowable TTD Kepala Unit Asrama (Kiri)
    kanit_flowable = None
    if show_kanit_ttd:
        kanit_bytes = decode_base64_signature(kanit_sig_b64)
        if kanit_bytes:
            try:
                kanit_flowable = RLImage(io.BytesIO(kanit_bytes), width=105, height=50)
                kanit_flowable.hAlign = 'CENTER'
            except Exception:
                kanit_flowable = None
        else:
            kanit_path = get_kanit_signature_path()
            if kanit_path:
                try:
                    kanit_flowable = RLImage(kanit_path, width=105, height=50)
                    kanit_flowable.hAlign = 'CENTER'
                except Exception:
                    kanit_flowable = None
    if not kanit_flowable:
        kanit_flowable = Spacer(1, 50)

    # Flowable TTD Pembuat Laporan (Kanan)
    reporter_flowable = None
    rep_bytes = decode_base64_signature(reporter_sig_b64)
    if rep_bytes:
        try:
            reporter_flowable = RLImage(io.BytesIO(rep_bytes), width=105, height=50)
            reporter_flowable.hAlign = 'CENTER'
        except Exception:
            reporter_flowable = None
    if not reporter_flowable:
        reporter_flowable = Spacer(1, 50)

    left_sign = [
        Paragraph("Mengetahui,<br/><b>Kepala Unit Asrama</b>", style_sign_center),
        Spacer(1, 2),
        kanit_flowable,
        Spacer(1, 2),
        Paragraph("<b><u>ADE SUGANDI</u></b>", style_sign_center),
    ]

    right_sign = [
        Paragraph(f"Curug, {date_id_str}<br/><b>Pembuat Laporan,</b>", style_sign_center),
        Spacer(1, 2),
        reporter_flowable,
        Spacer(1, 2),
        Paragraph(f"<b><u>{reporter_name}</u></b>", style_sign_center),
    ]

    sign_data = [[left_sign, right_sign]]
    sign_table = Table(sign_data, colWidths=[usable_width * 0.5, usable_width * 0.5])
    sign_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(sign_table)

    doc.build(story)
    return buf.getvalue()
