import io
import re
from datetime import datetime
from django.utils import timezone
from decimal import Decimal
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
    cleaned = re.sub(r'[\\/*?:"<>|]', '_', name or 'Rekap_Sewa')
    cleaned = re.sub(r'\s+', '_', cleaned).strip('_')
    return cleaned[:60]


def format_currency(amount):
    """Format angka ke format mata uang Rupiah standar."""
    try:
        val = int(round(float(amount or 0)))
        return f"Rp {val:,.0f}".replace(",", ".")
    except Exception:
        return "Rp 0"


def format_room_bed_from_rsv(rsv):
    """
    Format gedung & kamar yang disederhanakan.
    Contoh: 'Arjuna-101 Bed A'
    """
    if not rsv or not getattr(rsv, 'room', None):
        return '-'

    room = rsv.room
    bldg = (room.building.name if (room.building_id and hasattr(room, 'building')) else '').strip()
    rm = (room.number or room.key or '').strip()
    bed = (rsv.bed.code if (getattr(rsv, 'bed_id', None) and hasattr(rsv, 'bed')) else '').strip()

    # Normalisasi kode bed agar konsisten 'Bed X'
    if bed.lower().startswith('bed'):
        bed = re.sub(r'(?i)^bed\s*', '', bed).strip()

    if bldg and rm.startswith(bldg + '-'):
        room_label = rm
    elif bldg and rm:
        room_label = f"{bldg}-{rm}"
    else:
        room_label = rm or bldg or '-'

    if bed:
        return f"{room_label} Bed {bed}"
    return room_label


def get_column_definitions(selected_columns=None, include_ttd=False):
    """
    Definisi kolom rekap sewa yang dapat dipilih (checklist) saat export.
    Format: (col_key, label, default_width, align)
    """
    all_cols = [
        ('no', 'NO', 6, 'center'),
        ('invoice_number', 'NO. INVOICE', 16, 'center'),
        ('guest_name', 'NAMA PENGHUNI', 25, 'left'),
        ('training_name', 'NAMA DIKLAT', 22, 'center'),
        ('institution', 'ALAMAT / UNIT KERJA', 22, 'center'),
        ('check_in', 'CHECK IN', 14, 'center'),
        ('check_out', 'CHECK OUT', 14, 'center'),
        ('room', 'GEDUNG & KAMAR', 22, 'center'),
        ('room_type', 'TYPE KAMAR', 15, 'center'),
        ('night_count', 'DURASI', 11, 'center'),
        ('subtotal', 'SUBTOTAL', 18, 'right'),
        ('total_due', 'TOTAL TAGIHAN', 18, 'right'),
        ('paid_status', 'STATUS BAYAR', 15, 'center'),
        ('guest_status', 'STATUS PENGHUNI', 16, 'center'),
        ('paid_at', 'WAKTU LUNAS', 16, 'center'),
    ]

    if selected_columns:
        cols = [c for c in all_cols if c[0] in selected_columns]
    else:
        cols = list(all_cols)

    # Pastikan kolom No selalu ada di awal jika ada kolom lain
    if cols and not any(c[0] == 'no' for c in cols):
        cols.insert(0, ('no', 'NO', 6, 'center'))

    # Tambahkan kolom TTD di akhir jika diminta
    if include_ttd or (selected_columns and 'ttd' in selected_columns):
        if not any(c[0] == 'ttd' for c in cols):
            cols.append(('ttd', 'TANDA TANGAN (TTD)', 24, 'center'))

    return cols


def generate_rent_recap_excel(invoices_data, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat file Excel (.xlsx) Rekap Sewa Kamar:
    - Full colour dengan Navy Header (#1E3A8A)
    - Ukuran huruf 13-14pt, spasi antar baris 1.8 (row height ~30pt)
    - Filter baris & kolom dinamis
    - Kolom Alamat, Nama Diklat, Check-In & Check-Out rata tengah
    - Total tagihan & subtotal terakumulasi di baris ringkasan
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Sewa Kamar"

    cols_def = get_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def) or 1
    col_keys = {c[0] for c in cols_def}
    show_financial_summary = ('subtotal' in col_keys) and ('paid_status' in col_keys)

    # Palet Warna Full Colour SADEWA
    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    alt_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    summary_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    ttd_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    font_title = Font(name="Calibri", size=16, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=11, italic=True, color="475569")
    font_header = Font(name="Calibri", size=13, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=13, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=13, bold=True, color="0F172A")
    font_summary = Font(name="Calibri", size=13, bold=True, color="FFFFFF")

    border_thin = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    meta = meta_info or {}
    period_str = meta.get('period_str', 'Semua Periode')
    total_lunas = meta.get('total_lunas', 0)
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')

    # 1. Judul Dokumen
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    cell_t = ws.cell(row=1, column=1, value="LAPORAN REKAPITULASI SEWA KAMAR ASRAMA BP3 CURUG")
    cell_t.font = font_title
    cell_t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 32

    # 2. Sub-judul: Periode & Waktu Cetak (Keterangan Lokasi dihilangkan)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    cell_s = ws.cell(
        row=2, column=1,
        value=f"Periode Data: {period_str} | Dicetak: {now_str} WIB"
    )
    cell_s.font = font_sub
    cell_s.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    # 3. Baris Ringkasan Info (di luar tabel, tanpa border/shading)
    count_data = len(invoices_data)
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=num_cols)
    info_text = f"Total Transaksi: {count_data} Data"
    if show_financial_summary:
        info_text += f" | Total Terbayar (Lunas): {format_currency(total_lunas)}"
    cell_info = ws.cell(
        row=3, column=1,
        value=info_text
    )
    cell_info.font = Font(name="Calibri", size=11, bold=True, color="0F172A")
    cell_info.alignment = Alignment(horizontal="right", vertical="center")
    ws.row_dimensions[3].height = 24

    # 4. Header Tabel (Center, Huruf Kapital, Navy Full Colour)
    ws.row_dimensions[4].height = 36
    for c_idx, (_, label, width, _) in enumerate(cols_def, 1):
        c = ws.cell(row=4, column=c_idx, value=label.upper())
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(
            left=Side(border_style="thin", color="0F172A"),
            right=Side(border_style="thin", color="0F172A"),
            top=Side(border_style="medium", color="0F172A"),
            bottom=Side(border_style="medium", color="0F172A")
        )
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = max(width, 10)

    # 5. Data Baris
    sum_subtotal = Decimal('0')
    sum_total_due = Decimal('0')

    for r_idx, inv in enumerate(invoices_data, 5):
        ws.row_dimensions[r_idx].height = 30 # Spasi 1.8 untuk font 13pt
        row_fill = alt_fill if (r_idx % 2 == 1) else white_fill
        seq_num = r_idx - 4

        subtotal_val = inv.get('subtotal', 0)
        total_due_val = inv.get('total_due', 0)
        sum_subtotal += Decimal(str(subtotal_val or 0))
        sum_total_due += Decimal(str(total_due_val or 0))

        for c_idx, (col_key, _, _, align_type) in enumerate(cols_def, 1):
            val = ""
            cell_f = font_cell

            if col_key == 'no':
                val = seq_num
            elif col_key == 'invoice_number':
                val = inv.get('invoice_number', '-')
                cell_f = font_cell_bold
            elif col_key == 'guest_name':
                val = inv.get('guest_name', '-')
                cell_f = font_cell_bold
            elif col_key == 'training_name':
                val = inv.get('training_name', '-')
            elif col_key == 'institution':
                val = inv.get('institution', '-')
            elif col_key == 'check_in':
                val = inv.get('check_in', '-')
            elif col_key == 'check_out':
                val = inv.get('check_out', '-')
            elif col_key == 'room':
                val = inv.get('room_label', '-')
            elif col_key == 'room_type':
                val = inv.get('room_type', '-')
            elif col_key == 'night_count':
                nights = inv.get('night_count', 1)
                val = f"{nights} Malam"
            elif col_key == 'subtotal':
                val = format_currency(subtotal_val)
            elif col_key == 'total_due':
                val = format_currency(total_due_val)
                cell_f = font_cell_bold
            elif col_key == 'paid_status':
                val = inv.get('paid_status', '-')
            elif col_key == 'guest_status':
                val = inv.get('guest_status', '-')
            elif col_key == 'paid_at':
                val = inv.get('paid_at', '-')
            elif col_key == 'ttd':
                if seq_num % 2 == 1:
                    val = f"{seq_num}. ........................"
                else:
                    val = f"        {seq_num}. ........................"

            c = ws.cell(row=r_idx, column=c_idx, value=val)
            c.font = cell_f
            c.fill = ttd_fill if col_key == 'ttd' else row_fill
            c.border = cell_border
            c.alignment = Alignment(horizontal=align_type, vertical="center", wrap_text=True)

    # 6. Baris Ringkasan Total (Summary Row Proporsional)
    if invoices_data and show_financial_summary:
        summary_row_idx = len(invoices_data) + 5
        ws.row_dimensions[summary_row_idx].height = 32

        # Beri background dan border ke seluruh sel pada baris ringkasan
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

        # Cari indeks kolom nominal (subtotal / total_due)
        amt_col_indices = [idx for idx, (col_key, _, _, _) in enumerate(cols_def, 1) if col_key in ('subtotal', 'total_due')]

        if amt_col_indices:
            first_amt_idx = amt_col_indices[0]
            last_amt_idx = amt_col_indices[-1]

            # Merge kolom dari 1 sampai sebelum first_amt_idx agar TOTAL KESELURUHAN proporsional
            if first_amt_idx > 1:
                ws.merge_cells(start_row=summary_row_idx, start_column=1, end_row=summary_row_idx, end_column=first_amt_idx - 1)
                lbl_cell = ws.cell(row=summary_row_idx, column=1)
                lbl_cell.value = "TOTAL KESELURUHAN"
                lbl_cell.alignment = Alignment(horizontal="right", vertical="center")
            else:
                lbl_cell = ws.cell(row=summary_row_idx, column=1)
                lbl_cell.value = "TOTAL"
                lbl_cell.alignment = Alignment(horizontal="center", vertical="center")

            # Isi nilai nominal pada kolom yang tepat
            for idx, (col_key, _, _, _) in enumerate(cols_def, 1):
                if col_key == 'subtotal':
                    c = ws.cell(row=summary_row_idx, column=idx)
                    c.value = format_currency(sum_subtotal)
                    c.alignment = Alignment(horizontal="right", vertical="center")
                elif col_key == 'total_due':
                    c = ws.cell(row=summary_row_idx, column=idx)
                    c.value = format_currency(sum_total_due)
                    c.alignment = Alignment(horizontal="right", vertical="center")

            # Merge kolom sisa setelah kolom nominal terakhir jika ada
            if last_amt_idx < num_cols:
                ws.merge_cells(start_row=summary_row_idx, start_column=last_amt_idx + 1, end_row=summary_row_idx, end_column=num_cols)
        else:
            # Jika tidak ada kolom subtotal maupun total_due
            ws.merge_cells(start_row=summary_row_idx, start_column=1, end_row=summary_row_idx, end_column=num_cols)
            lbl_cell = ws.cell(row=summary_row_idx, column=1)
            lbl_cell.value = f"TOTAL KESELURUHAN ({count_data} DATA TRANSAKSI)"
            lbl_cell.alignment = Alignment(horizontal="center", vertical="center")

    ws.views.sheetView[0].showGridLines = True

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_rent_recap_pdf(invoices_data, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat dokumen PDF (A4 Landscape) Rekap Sewa Kamar:
    - Full colour dengan Header Navy (#1E3A8A)
    - Ukuran font tabel 11-13pt dengan spasi antar baris 1.8
    - Filter baris & kolom dinamis
    - Nama Diklat, Alamat, Check-In & Check-Out rata tengah
    - Indikator status bayar & penghuni dengan badge warna kontras
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=18,
        rightMargin=18,
        topMargin=18,
        bottomMargin=18
    )
    styles = getSampleStyleSheet()

    cols_def = get_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def) or 1
    col_keys = {c[0] for c in cols_def}
    show_financial_summary = ('subtotal' in col_keys) and ('paid_status' in col_keys)

    total_requested_width = sum(w for _, _, w, _ in cols_def)
    available_width = 805.0
    col_widths = [(w / total_requested_width) * available_width for _, _, w, _ in cols_def]

    meta = meta_info or {}
    period_str = meta.get('period_str', 'Semua Periode')
    total_lunas = meta.get('total_lunas', 0)
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')

    style_title = ParagraphStyle(
        'RentDocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=15,
        leading=20,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'RentDocSub',
        parent=styles['Normal'],
        fontName='Helvetica-Oblique',
        fontSize=10,
        leading=13,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=4,
    )
    style_info_right = ParagraphStyle(
        'RentDocInfoRight',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10,
        leading=14,
        alignment=TA_RIGHT,
        textColor=colors.HexColor('#0F172A'),
        spaceAfter=6,
    )

    count_data = len(invoices_data)
    info_html = f"<b>Total Transaksi:</b> {count_data} Data"
    if show_financial_summary:
        info_html += f" &nbsp;&bull;&nbsp; <b>Total Terbayar (Lunas):</b> {format_currency(total_lunas)}"
    info_paragraph = Paragraph(
        info_html,
        style_info_right
    )

    story = [
        Paragraph("LAPORAN REKAPITULASI SEWA KAMAR ASRAMA BP3 CURUG", style_title),
        Paragraph(f"Periode Data: {period_str} &bull; Dicetak: {now_str} WIB", style_sub),
        info_paragraph,
    ]

    table_data = []

    # Penentuan font size berdasarkan kepadatan kolom
    if num_cols >= 12:
        table_font_size = 8.5
    elif num_cols >= 9:
        table_font_size = 9.5
    else:
        table_font_size = 11.0

    table_leading = round(table_font_size * 1.5, 1)

    # 1. Row Header
    hdr_row = []
    for _, label, _, _ in cols_def:
        hdr_p = Paragraph(
            f"<b>{label.upper()}</b>",
            ParagraphStyle(
                'TH_Style_Rent',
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
    sum_subtotal = Decimal('0')
    sum_total_due = Decimal('0')

    for idx, inv in enumerate(invoices_data, 1):
        row_cells = []
        subtotal_val = inv.get('subtotal', 0)
        total_due_val = inv.get('total_due', 0)
        sum_subtotal += Decimal(str(subtotal_val or 0))
        sum_total_due += Decimal(str(total_due_val or 0))

        for col_key, _, _, align_type in cols_def:
            p_align = TA_CENTER if align_type == 'center' else (TA_RIGHT if align_type == 'right' else TA_LEFT)
            cell_txt = ""

            if col_key == 'no':
                cell_txt = str(idx)
            elif col_key == 'invoice_number':
                cell_txt = f"<b>{inv.get('invoice_number', '-')}</b>"
            elif col_key == 'guest_name':
                cell_txt = f"<b>{inv.get('guest_name', '-')}</b>"
            elif col_key == 'training_name':
                cell_txt = inv.get('training_name', '-')
            elif col_key == 'institution':
                cell_txt = inv.get('institution', '-')
            elif col_key == 'check_in':
                cell_txt = inv.get('check_in', '-')
            elif col_key == 'check_out':
                cell_txt = inv.get('check_out', '-')
            elif col_key == 'room':
                cell_txt = f"<font color='#059669'><b>{inv.get('room_label', '-')}</b></font>"
            elif col_key == 'room_type':
                rtype = inv.get('room_type', '-')
                color_type = "#4338CA" if rtype == 'Executive' else "#0F172A"
                cell_txt = f"<font color='{color_type}'><b>{rtype}</b></font>"
            elif col_key == 'night_count':
                cell_txt = f"{inv.get('night_count', 1)} Malam"
            elif col_key == 'subtotal':
                cell_txt = format_currency(subtotal_val)
            elif col_key == 'total_due':
                cell_txt = f"<b>{format_currency(total_due_val)}</b>"
            elif col_key == 'paid_status':
                st = inv.get('paid_status', '-')
                color_st = "#059669" if st == 'Lunas' else "#E11D48"
                cell_txt = f"<font color='{color_st}'><b>{st}</b></font>"
            elif col_key == 'guest_status':
                gst = inv.get('guest_status', '-')
                color_gst = "#0284C7" if gst == 'Aktif' else "#64748B"
                cell_txt = f"<font color='{color_gst}'><b>{gst}</b></font>"
            elif col_key == 'paid_at':
                cell_txt = inv.get('paid_at', '-')
            elif col_key == 'ttd':
                if idx % 2 == 1:
                    cell_txt = f"<font color='#64748B'>{idx}. ....................</font>"
                    p_align = TA_LEFT
                else:
                    cell_txt = f"<font color='#64748B'>&nbsp;&nbsp;&nbsp;&nbsp;{idx}. ....................</font>"
                    p_align = TA_LEFT

            cell_p = Paragraph(
                cell_txt,
                ParagraphStyle(
                    f'Cell_{col_key}_{idx}',
                    alignment=p_align,
                    fontName='Helvetica',
                    fontSize=table_font_size,
                    leading=table_leading,
                    textColor=colors.HexColor('#0F172A')
                )
            )
            row_cells.append(cell_p)
        table_data.append(row_cells)

    # 3. Baris Ringkasan Total (Summary Row Proporsional)
    has_summary_row = bool(invoices_data) and show_financial_summary
    if has_summary_row:
        summary_cells = []
        amt_col_indices_0 = [i for i, (col_key, _, _, _) in enumerate(cols_def) if col_key in ('subtotal', 'total_due')]

        style_sum_label = ParagraphStyle(
            'SumLabelStyle',
            alignment=TA_RIGHT,
            fontName='Helvetica-Bold',
            fontSize=table_font_size,
            leading=table_leading,
            textColor=colors.white
        )
        style_sum_amt = ParagraphStyle(
            'SumAmtStyle',
            alignment=TA_RIGHT,
            fontName='Helvetica-Bold',
            fontSize=table_font_size,
            leading=table_leading,
            textColor=colors.white
        )

        for col_idx, (col_key, _, _, _) in enumerate(cols_def):
            sum_txt = ""
            p_style = style_sum_label

            if col_idx == 0:
                sum_txt = "<b>TOTAL KESELURUHAN</b>"
                p_style = style_sum_label
            elif col_key == 'subtotal':
                sum_txt = f"<b>{format_currency(sum_subtotal)}</b>"
                p_style = style_sum_amt
            elif col_key == 'total_due':
                sum_txt = f"<b>{format_currency(sum_total_due)}</b>"
                p_style = style_sum_amt

            summary_cells.append(Paragraph(sum_txt, p_style))

        table_data.append(summary_cells)

    total_rows = len(table_data)
    t = Table(table_data, colWidths=col_widths, repeatRows=1)

    table_style_list = [
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        # Header Row
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, 0), 1.5, colors.HexColor('#0F172A')),
        ('TOPPADDING', (0, 0), (-1, 0), 6),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 6),
        # Data Rows
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('TOPPADDING', (0, 1), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 1), (-1, -1), 5),
    ]
    if invoices_data:
        table_style_list.append(
            ('ROWBACKGROUNDS', (0, 1), (-1, -2 if has_summary_row else -1), [colors.white, colors.HexColor('#F8FAFC')])
        )

    # Style untuk baris total di paling bawah jika ditampilkan
    if has_summary_row:
        summary_row_0 = total_rows - 1
        table_style_list.extend([
            ('BACKGROUND', (0, summary_row_0), (-1, summary_row_0), colors.HexColor('#0F172A')),
            ('BOX', (0, summary_row_0), (-1, summary_row_0), 1.5, colors.HexColor('#0F172A')),
            ('TOPPADDING', (0, summary_row_0), (-1, summary_row_0), 6),
            ('BOTTOMPADDING', (0, summary_row_0), (-1, summary_row_0), 6),
        ])

        amt_col_indices_0 = [i for i, (col_key, _, _, _) in enumerate(cols_def) if col_key in ('subtotal', 'total_due')]
        if amt_col_indices_0:
            first_amt_col = amt_col_indices_0[0]
            last_amt_col = amt_col_indices_0[-1]

            # Span kolom sebelum nominal agar TOTAL KESELURUHAN proporsional dan rata kanan di samping kolom nominal
            if first_amt_col > 0:
                table_style_list.append(('SPAN', (0, summary_row_0), (first_amt_col - 1, summary_row_0)))
                table_style_list.append(('ALIGN', (0, summary_row_0), (first_amt_col - 1, summary_row_0), 'RIGHT'))

            # Span sisa kolom setelah nominal (jika ada kolom sisa)
            if last_amt_col < num_cols - 1:
                table_style_list.append(('SPAN', (last_amt_col + 1, summary_row_0), (num_cols - 1, summary_row_0)))
        else:
            table_style_list.append(('SPAN', (0, summary_row_0), (num_cols - 1, summary_row_0)))
            table_style_list.append(('ALIGN', (0, summary_row_0), (num_cols - 1, summary_row_0), 'CENTER'))

    t.setStyle(TableStyle(table_style_list))
    story.append(t)
    doc.build(story)
    return buf.getvalue()
