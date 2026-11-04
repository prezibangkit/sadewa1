import io
import re
from datetime import datetime
from django.utils import timezone
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT


def clean_filename(name):
    """Membersihkan karakter khusus pada nama file."""
    cleaned = re.sub(r'[\\/*?:"<>|]', '_', name or 'Rekap_Presensi')
    cleaned = re.sub(r'\s+', '_', cleaned).strip('_')
    return cleaned[:60]


def format_duration(departure_at, return_at):
    """Menghitung dan memformat durasi jam kerja dari waktu masuk dan pulang."""
    if not departure_at:
        return '-'
    if not return_at:
        return 'Sedang Bertugas'
    diff = return_at - departure_at
    total_seconds = int(diff.total_seconds())
    if total_seconds < 0:
        return '-'
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    if hours > 0:
        return f"{hours} Jam {minutes} Menit"
    return f"{minutes} Menit"


def prepare_attendance_dict(session):
    """
    Format data sesi kehadiran menjadi dictionary siap pakai untuk export.
    """
    officer = session.officer
    officer_name = (officer.full_name or officer.username) if officer else 'Petugas'
    username = officer.username if officer else '-'

    work_date_str = session.work_date.strftime('%d/%m/%Y') if session.work_date else '-'

    dep_time = timezone.localtime(session.departure_at).strftime('%H:%M:%S WIB') if session.departure_at else '-'
    dep_status = 'Hadir' if session.departure_at else 'Belum Presensi'
    dep_loc = (session.departure_location or '').strip() or '-'
    dep_gps = (session.departure_gps or '').strip() or '-'

    if session.return_at:
        ret_time = timezone.localtime(session.return_at).strftime('%H:%M:%S WIB')
        ret_status = 'Selesai'
    elif session.departure_at:
        ret_time = 'Sedang Bertugas'
        ret_status = 'Sedang Bertugas'
    else:
        ret_time = '-'
        ret_status = 'Belum Masuk'

    ret_loc = (session.return_location or '').strip() or '-'
    ret_gps = (session.return_gps or '').strip() or '-'

    duration_str = format_duration(session.departure_at, session.return_at)
    notes_str = (session.notes or '').strip() or '-'

    return {
        'id': session.id,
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
            'departure_time', 'departure_location',
            'return_time', 'return_location', 'work_duration', 'notes'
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
    - Font Calibri yang rapi, zebra striping
    - Filter baris & kolom dinamis
    - Total rekapitulasi sesi kerja di baris ringkasan
    - Blok tanda tangan pengesahan Kanit Asrama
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
    summary_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    ttd_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")

    font_title = Font(name="Calibri", size=15, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=10, italic=True, color="475569")
    font_meta = Font(name="Calibri", size=10, bold=True, color="0F172A")
    font_header = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=11, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=11, bold=True, color="0F172A")
    font_summary = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

    border_thin = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    meta = meta_info or {}
    period_str = meta.get('period_str', 'Semua Periode')
    shift_info = meta.get('shift_filter', 'Semua Shift')
    officer_info = meta.get('officer_filter', 'Semua Petugas')
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')

    # 1. Judul Dokumen
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    cell_t = ws.cell(row=1, column=1, value="LAPORAN REKAPITULASI PRESENSI PETUGAS JAGA ASRAMA BP3 CURUG")
    cell_t.font = font_title
    cell_t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # 2. Sub-judul Instansi
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    cell_s = ws.cell(row=2, column=1, value="BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)")
    cell_s.font = font_sub
    cell_s.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # 3. Keterangan Filter & Waktu Cetak
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=num_cols)
    meta_text = f"Periode: {period_str}  |  Shift: {shift_info}  |  Petugas: {officer_info}  |  Total: {len(attendances_data)} Data  |  Dicetak: {now_str} WIB"
    cell_m = ws.cell(row=3, column=1, value=meta_text)
    cell_m.font = font_meta
    cell_m.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 20

    ws.row_dimensions[4].height = 8

    # 4. Table Header (Baris 5)
    header_row_idx = 5
    ws.row_dimensions[header_row_idx].height = 28
    for col_idx, (col_key, label, default_w, align_type) in enumerate(cols_def, 1):
        c = ws.cell(row=header_row_idx, column=col_idx, value=label)
        c.font = font_header
        c.fill = navy_fill
        c.border = cell_border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = max(default_w, 10)

    # 5. Data Rows (Mulai Baris 6)
    start_data_row = 6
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

    # 6. Baris Ringkasan Total (Summary Row)
    last_row_idx = start_data_row + len(attendances_data) - 1
    summary_row_idx = last_row_idx + 1
    ws.row_dimensions[summary_row_idx].height = 26

    for c_idx in range(1, num_cols + 1):
        c = ws.cell(row=summary_row_idx, column=c_idx)
        c.font = font_summary
        c.fill = summary_fill
        c.border = Border(
            top=Side(border_style="medium", color="0F172A"),
            bottom=Side(border_style="double", color="0F172A"),
            left=Side(border_style="thin", color="0F172A"),
            right=Side(border_style="thin", color="0F172A"),
        )

    ws.merge_cells(start_row=summary_row_idx, start_column=1, end_row=summary_row_idx, end_column=num_cols)
    sum_cell = ws.cell(row=summary_row_idx, column=1)
    sum_cell.value = f"TOTAL KESELURUHAN: {len(attendances_data)} SESI PRESENSI TERCATAT"
    sum_cell.alignment = Alignment(horizontal="center", vertical="center")

    # 7. Blok Tanda Tangan Pengesahan di Bawah Tabel
    sign_start_row = summary_row_idx + 2
    ws.row_dimensions[sign_start_row].height = 18

    # Tentukan kolom tanda tangan (kiri & kanan)
    mid_col = max(1, num_cols // 2)
    right_col = max(mid_col + 1, num_cols - 2)

    now_local = timezone.localtime()
    MONTHS_ID = ['', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
    date_id_str = f"{now_local.day} {MONTHS_ID[now_local.month]} {now_local.year}"

    # Tanggal dan Jabatan
    ws.cell(row=sign_start_row, column=2, value="Petugas Pembuat Rekap,").font = font_cell_bold
    ws.cell(row=sign_start_row, column=right_col, value=f"Curug, {date_id_str}").font = font_cell
    ws.cell(row=sign_start_row + 1, column=right_col, value="Mengetahui,").font = font_cell
    ws.cell(row=sign_start_row + 2, column=right_col, value="Kanit Asrama BP3 Curug,").font = font_cell_bold

    # Nama Penandatangan
    sign_name_row = sign_start_row + 6
    ws.cell(row=sign_name_row, column=2, value="( .............................................. )").font = font_cell
    cell_kanit = ws.cell(row=sign_name_row, column=right_col, value="ADE SUGANDI")
    cell_kanit.font = Font(name="Calibri", size=11, bold=True, underline="single", color="0F172A")

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_attendance_pdf(attendances_data, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat file PDF Rekap Kehadiran Petugas:
    - Format A4 Landscape, margin 20pt
    - Kop dokumen resmi dan rapi
    - Kolom proporsional dan teks auto-wrap
    - Blok tanda tangan Kanit Asrama di bagian akhir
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
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'AttDocSub',
        parent=styles['Normal'],
        fontName='Helvetica-Oblique',
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=3,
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
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')

    story = [
        Paragraph("LAPORAN REKAPITULASI PRESENSI PETUGAS JAGA ASRAMA BP3 CURUG", style_title),
        Paragraph("BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)", style_sub),
        Paragraph(f"Periode: {period_str} &nbsp;&bull;&nbsp; Shift: {shift_info} &nbsp;&bull;&nbsp; Petugas: {officer_info} &nbsp;&bull;&nbsp; Total: {len(attendances_data)} Data &nbsp;&bull;&nbsp; Dicetak: {now_str} WIB", style_meta),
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

    # 2. Data Rows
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

    # 3. Baris Ringkasan
    if attendances_data:
        summary_cells = []
        for col_idx in range(num_cols):
            sum_txt = f"<b>TOTAL: {len(attendances_data)} SESI PRESENSI</b>" if col_idx == 0 else ""
            summary_cells.append(
                Paragraph(
                    sum_txt,
                    ParagraphStyle(
                        'SumAttStyle',
                        alignment=TA_CENTER,
                        fontName='Helvetica-Bold',
                        fontSize=table_font_size,
                        leading=table_leading,
                        textColor=colors.white
                    )
                )
            )
        table_data.append(summary_cells)

    total_rows = len(table_data)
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
        ('ROWBACKGROUNDS', (0, 1), (-1, -2 if len(attendances_data) else -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('TOPPADDING', (0, 1), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 4),
    ]

    # Baris total di paling bawah
    if attendances_data:
        summary_row_0 = total_rows - 1
        table_style_list.extend([
            ('BACKGROUND', (0, summary_row_0), (-1, summary_row_0), colors.HexColor('#0F172A')),
            ('BOX', (0, summary_row_0), (-1, summary_row_0), 1.2, colors.HexColor('#0F172A')),
            ('SPAN', (0, summary_row_0), (num_cols - 1, summary_row_0)),
            ('TOPPADDING', (0, summary_row_0), (-1, summary_row_0), 5),
            ('BOTTOMPADDING', (0, summary_row_0), (-1, summary_row_0), 5),
        ])

    t.setStyle(TableStyle(table_style_list))
    story.append(t)

    # 4. Blok Tanda Tangan
    story.append(Spacer(1, 14))
    now_local = timezone.localtime()
    MONTHS_ID = ['', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
    date_id_str = f"{now_local.day} {MONTHS_ID[now_local.month]} {now_local.year}"

    style_sign_left = ParagraphStyle('SignLeft', parent=styles['Normal'], fontSize=8.5, leading=11, alignment=TA_CENTER)
    style_sign_right = ParagraphStyle('SignRight', parent=styles['Normal'], fontSize=8.5, leading=11, alignment=TA_CENTER)

    sign_data = [
        [
            Paragraph("Petugas Pembuat Rekap,<br/><br/><br/><br/><b>( ......................................... )</b>", style_sign_left),
            Paragraph(f"Curug, {date_id_str}<br/>Mengetahui,<br/><b>Kanit Asrama BP3 Curug</b><br/><br/><br/><br/><b><u>ADE SUGANDI</u></b>", style_sign_right)
        ]
    ]
    sign_table = Table(sign_data, colWidths=[usable_width * 0.5, usable_width * 0.5])
    sign_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(sign_table)

    doc.build(story)
    return buf.getvalue()
