"""
Utilitas Ekspor Jadwal Piket Asrama ke Excel (.xlsx) dan PDF (A4 Landscape).
Mengikuti skema tabel Matriks Shift Bulanan + Rekapitulasi Beban Kerja Personil.
"""

import io
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from django.utils import timezone

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT

from .schedule_services import SHIFT_BADGE_STYLES


def generate_schedule_excel(ctx):
    """
    Membuat file Excel (.xlsx) Jadwal Piket Asrama 2 Sheet:
    - Sheet 1: Jadwal Shift (Matriks Harian + Cek Shift + Keterangan Tanggal Merah + Total + Legenda)
    - Sheet 2: Rekap Beban Kerja (Rekapitulasi Beban Kerja Personil + Status Hari Libur Nasional)
    """
    wb = openpyxl.Workbook()

    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    sub_fill = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
    weekend_fill = PatternFill(start_color="FEF9C3", end_color="FEF9C3", fill_type="solid")
    holiday_fill = PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid")
    footer_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    total_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")

    font_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=10, italic=True, color="334155")
    font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=10, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=10, bold=True, color="0F172A")
    font_holiday = Font(name="Calibri", size=10, bold=True, color="BE123C")
    font_weekend = Font(name="Calibri", size=10, bold=True, color="B45309")

    thin = Side(border_style="thin", color="CBD5E1")
    border_all = Border(left=thin, right=thin, top=thin, bottom=thin)

    shift_fills = {}
    shift_fonts = {}
    for code, st in SHIFT_BADGE_STYLES.items():
        shift_fills[code] = PatternFill(start_color=st['hex_bg'], end_color=st['hex_bg'], fill_type="solid")
        shift_fonts[code] = Font(name="Calibri", size=10, bold=True, color=st['hex_fg'])

    personnel = ctx['personnel_list']
    active_all_codes = ctx['active_all_codes']
    active_work_codes = ctx['active_work_codes']

    # =========================================================================
    # SHEET 1: MATRIKS JADWAL SHIFT HARIAN
    # =========================================================================
    ws = wb.active
    ws.title = "Jadwal Shift"

    headers = ['Tanggal', 'Hari'] + [p.label_name for p in personnel] + [f'Cek {c}' for c in active_all_codes] + ['Keterangan']
    num_cols = len(headers)

    # Baris 1: Judul
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    c1 = ws.cell(row=1, column=1, value=ctx['plan_title'])
    c1.font = font_title
    c1.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 26

    # Baris 2: Subjudul Skema
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    c2 = ws.cell(row=2, column=1, value=ctx['plan_subtitle'])
    c2.font = font_sub
    c2.fill = sub_fill
    c2.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    ws.row_dimensions[3].height = 8

    # Baris 4: Header Tabel
    header_row = 4
    ws.row_dimensions[header_row].height = 26
    for col_idx, h_label in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col_idx, value=h_label)
        cell.font = font_header
        cell.fill = navy_fill
        cell.border = border_all
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    # Baris Data Harian
    cur_row = header_row + 1
    for r in ctx['rows']:
        ws.row_dimensions[cur_row].height = 21
        row_bg = holiday_fill if r['is_holiday'] else (weekend_fill if r['is_weekend'] else None)
        date_font = font_holiday if r['is_holiday'] else (font_weekend if r['is_weekend'] else font_cell)

        # Tanggal
        cd = ws.cell(row=cur_row, column=1, value=r['date_iso'])
        cd.font = date_font
        cd.alignment = Alignment(horizontal="center", vertical="center")
        cd.border = border_all
        if row_bg:
            cd.fill = row_bg

        # Hari
        ch = ws.cell(row=cur_row, column=2, value=r['day_name'])
        ch.font = date_font
        ch.alignment = Alignment(horizontal="center", vertical="center")
        ch.border = border_all
        if row_bg:
            ch.fill = row_bg

        # Sel Personel
        col_ptr = 3
        for cell_data in r['cells']:
            code = cell_data['shift_code']
            cc = ws.cell(row=cur_row, column=col_ptr, value=code)
            cc.font = shift_fonts.get(code, font_cell_bold)
            cc.fill = shift_fills.get(code, footer_fill)
            cc.alignment = Alignment(horizontal="center", vertical="center")
            cc.border = border_all
            col_ptr += 1

        # Kolom Cek P/S/M/L
        for cnt in r['count_list']:
            ck = ws.cell(row=cur_row, column=col_ptr, value=cnt)
            ck.font = font_cell_bold
            ck.alignment = Alignment(horizontal="center", vertical="center")
            ck.border = border_all
            if row_bg:
                ck.fill = row_bg
            col_ptr += 1

        # Keterangan
        cket = ws.cell(row=cur_row, column=col_ptr, value=r['keterangan'])
        cket.font = font_holiday if r['is_holiday'] else (font_weekend if r['is_weekend'] else font_cell)
        cket.alignment = Alignment(horizontal="left", vertical="center")
        cket.border = border_all
        if row_bg:
            cket.fill = row_bg

        cur_row += 1

    # Baris Kosong
    cur_row += 1

    # Baris Ringkasan Footer per Kolom
    for f_row in ctx['footer_rows']:
        ws.row_dimensions[cur_row].height = 20
        ws.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=2)
        fl = ws.cell(row=cur_row, column=1, value=f_row['label'])
        is_work = f_row['key'] == 'total_work'
        fl.font = font_cell_bold
        fl.fill = total_fill if is_work else footer_fill
        fl.alignment = Alignment(horizontal="left", vertical="center")
        fl.border = border_all
        ws.cell(row=cur_row, column=2).border = border_all
        ws.cell(row=cur_row, column=2).fill = total_fill if is_work else footer_fill

        for idx, val in enumerate(f_row['values']):
            vc = ws.cell(row=cur_row, column=3 + idx, value=val)
            vc.font = font_cell_bold
            vc.fill = total_fill if is_work else footer_fill
            vc.alignment = Alignment(horizontal="center", vertical="center")
            vc.border = border_all
        cur_row += 1

    # Legenda Kode & Jam Kerja
    cur_row += 1
    leg_head = ws.cell(row=cur_row, column=1, value="Keterangan Kode & Jam Kerja:")
    leg_head.font = font_cell_bold
    cur_row += 1
    for leg in ctx['shift_legend']:
        lc = ws.cell(row=cur_row, column=1, value=leg['code'])
        lc.font = shift_fonts.get(leg['code'], font_cell_bold)
        lc.fill = shift_fills.get(leg['code'], footer_fill)
        lc.alignment = Alignment(horizontal="center", vertical="center")
        lc.border = border_all

        desc_txt = f"{leg['name']} ({leg['time']})" if leg['time'] and leg['time'] != '-' else leg['name']
        ws.merge_cells(start_row=cur_row, start_column=2, end_row=cur_row, end_column=min(5, num_cols))
        ld = ws.cell(row=cur_row, column=2, value=desc_txt)
        ld.font = font_cell
        ld.alignment = Alignment(horizontal="left", vertical="center")
        cur_row += 1

    # Lebar kolom Sheet 1
    ws.column_dimensions['A'].width = 13
    ws.column_dimensions['B'].width = 11
    for i in range(len(personnel)):
        ws.column_dimensions[get_column_letter(3 + i)].width = 14
    for i in range(len(active_all_codes)):
        ws.column_dimensions[get_column_letter(3 + len(personnel) + i)].width = 7.5
    ws.column_dimensions[get_column_letter(num_cols)].width = 30
    ws.freeze_panes = 'C5'

    # =========================================================================
    # SHEET 2: REKAPITULASI BEBAN KERJA PERSONIL
    # =========================================================================
    ws2 = wb.create_sheet(title="Rekap Beban Kerja")
    holidays = ctx['holiday_list']
    shift_label_map = {
        'P': 'Shift Pagi (P)',
        'S': 'Shift Siang (S)',
        'M': 'Shift Malam (M)',
        'F1': 'Full time 1 (F1)',
        'F2': 'Full time 2 (F2)',
    }
    recap_headers = (
        ['No', 'Nama Personil']
        + [shift_label_map.get(c, c) for c in active_work_codes]
        + ['Total Hari Masuk', 'Total Libur (L)', 'Estimasi Jam Kerja']
        + [f"Status {h['short_label']} ({h['name'][:18]})" for h in holidays]
    )
    r_num_cols = len(recap_headers)

    ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=r_num_cols)
    rt = ws2.cell(row=1, column=1, value=f"REKAPITULASI BEBAN KERJA PERSONIL – {ctx['month_name'].upper()} {ctx['year']}")
    rt.font = font_title
    rt.alignment = Alignment(horizontal="center", vertical="center")
    ws2.row_dimensions[1].height = 26

    ws2.row_dimensions[2].height = 8

    # Header Sheet 2
    ws2.row_dimensions[3].height = 28
    for idx, h_lbl in enumerate(recap_headers, 1):
        hc = ws2.cell(row=3, column=idx, value=h_lbl)
        hc.font = font_header
        hc.fill = navy_fill
        hc.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        hc.border = border_all

    r_ptr = 4
    for wr in ctx['workload_rows']:
        ws2.row_dimensions[r_ptr].height = 22
        vals = (
            [wr['no'], wr['name']]
            + wr['work_counts_list']
            + [wr['total_work_days'], wr['total_off_days'], wr['estimated_hours']]
            + [hs['status_text'] for hs in wr['holiday_statuses']]
        )
        for c_idx, val in enumerate(vals, 1):
            cell = ws2.cell(row=r_ptr, column=c_idx, value=val)
            cell.font = font_cell_bold if c_idx in (2, 2 + len(active_work_codes) + 1) else font_cell
            cell.alignment = Alignment(horizontal="left" if c_idx == 2 else "center", vertical="center")
            cell.border = border_all
        r_ptr += 1

    # Baris TOTAL KESELURUHAN
    gt = ctx['grand_totals']
    ws2.row_dimensions[r_ptr].height = 24
    ws2.merge_cells(start_row=r_ptr, start_column=1, end_row=r_ptr, end_column=2)
    gt_lbl = ws2.cell(row=r_ptr, column=1, value="TOTAL KESELURUHAN")
    gt_lbl.font = font_cell_bold
    gt_lbl.fill = total_fill
    gt_lbl.alignment = Alignment(horizontal="center", vertical="center")
    gt_lbl.border = border_all
    ws2.cell(row=r_ptr, column=2).border = border_all
    ws2.cell(row=r_ptr, column=2).fill = total_fill

    gt_vals = (
        gt['work_counts_list']
        + [gt['total_work_days'], gt['total_off_days'], gt['estimated_hours']]
        + ['-' for _ in holidays]
    )
    for idx, val in enumerate(gt_vals, 3):
        gc = ws2.cell(row=r_ptr, column=idx, value=val)
        gc.font = font_cell_bold
        gc.fill = total_fill
        gc.alignment = Alignment(horizontal="center", vertical="center")
        gc.border = border_all

    # Lebar kolom Sheet 2
    ws2.column_dimensions['A'].width = 6
    ws2.column_dimensions['B'].width = 24
    for idx in range(3, r_num_cols + 1):
        ws2.column_dimensions[get_column_letter(idx)].width = 16

    # Pengaturan Halaman Cetak & Footer Margin Bawah pada kedua sheet
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M WIB')
    footer_text = f"Dicetak melalui Sistem SADEWA Asrama BP3 Curug pada {now_str}"
    for sheet in (ws, ws2):
        sheet.page_setup.orientation = sheet.ORIENTATION_LANDSCAPE
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_margins.bottom = 0.65
        sheet.page_margins.footer = 0.25
        sheet.oddFooter.left.text = footer_text
        sheet.oddFooter.left.size = 8
        sheet.oddFooter.left.color = "64748B"
        sheet.oddFooter.right.text = "Halaman &P dari &N"
        sheet.oddFooter.right.size = 8
        sheet.oddFooter.right.color = "64748B"

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output.getvalue()


def generate_schedule_pdf(ctx):
    """
    Membuat file PDF (A4 Landscape) Jadwal Piket Asrama lengkap dengan
    Matriks Bulanan, Tanggal Merah, Footer Total, dan Rekapitulasi Beban Kerja.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=22,
        rightMargin=22,
        topMargin=22,
        bottomMargin=32,
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'SchedTitle',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=3,
    )
    sub_style = ParagraphStyle(
        'SchedSub',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#334155'),
        spaceAfter=8,
    )
    sec_style = ParagraphStyle(
        'SchedSec',
        parent=styles['Heading2'],
        fontName='Helvetica-Bold',
        fontSize=9.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor('#1E3A8A'),
        spaceBefore=10,
        spaceAfter=4,
    )
    small_style = ParagraphStyle(
        'SchedSmall',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7,
        textColor=colors.HexColor('#475569'),
    )

    elements = []
    elements.append(Paragraph(ctx['plan_title'], title_style))
    elements.append(Paragraph(ctx['plan_subtitle'], sub_style))

    personnel = ctx['personnel_list']
    active_all_codes = ctx['active_all_codes']
    active_work_codes = ctx['active_work_codes']

    # Tabel Matriks Jadwal
    headers = ['Tanggal', 'Hari'] + [p.label_name[:12] for p in personnel] + [f'{c}' for c in active_all_codes] + ['Keterangan']
    table_data = [headers]

    style_cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('FONTSIZE', (0, 0), (-1, -1), 6.5),
        ('ALIGN', (0, 0), (-2, -1), 'CENTER'),
        ('ALIGN', (-1, 1), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#CBD5E1')),
        ('TOPPADDING', (0, 0), (-1, -1), 2.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 2.5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2.5),
    ]

    for row_idx, r in enumerate(ctx['rows'], 1):
        row_vals = [r['date_iso'], r['day_name']]
        for cell_idx, cell_data in enumerate(r['cells']):
            code = cell_data['shift_code']
            row_vals.append(code)
            st = SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L'])
            style_cmds.append(('BACKGROUND', (2 + cell_idx, row_idx), (2 + cell_idx, row_idx), colors.HexColor(f"#{st['hex_bg']}")))
            style_cmds.append(('TEXTCOLOR', (2 + cell_idx, row_idx), (2 + cell_idx, row_idx), colors.HexColor(f"#{st['hex_fg']}")))
            style_cmds.append(('FONTNAME', (2 + cell_idx, row_idx), (2 + cell_idx, row_idx), 'Helvetica-Bold'))

        row_vals += [str(c) for c in r['count_list']]
        row_vals.append(r['keterangan'][:32])
        table_data.append(row_vals)

        if r['is_holiday']:
            style_cmds.append(('BACKGROUND', (0, row_idx), (1, row_idx), colors.HexColor('#FFE4E6')))
            style_cmds.append(('TEXTCOLOR', (0, row_idx), (1, row_idx), colors.HexColor('#BE123C')))
            style_cmds.append(('FONTNAME', (0, row_idx), (1, row_idx), 'Helvetica-Bold'))
            style_cmds.append(('BACKGROUND', (-1, row_idx), (-1, row_idx), colors.HexColor('#FFE4E6')))
            style_cmds.append(('TEXTCOLOR', (-1, row_idx), (-1, row_idx), colors.HexColor('#BE123C')))
        elif r['is_weekend']:
            style_cmds.append(('BACKGROUND', (0, row_idx), (1, row_idx), colors.HexColor('#FEF9C3')))
            style_cmds.append(('BACKGROUND', (-1, row_idx), (-1, row_idx), colors.HexColor('#FEF9C3')))

    # Footer totals inside matrix table
    base_footer_idx = len(table_data)
    for idx, fr in enumerate(ctx['footer_rows']):
        r_i = base_footer_idx + idx
        row_vals = [fr['label'], ''] + [str(v) for v in fr['values']] + [''] * (len(active_all_codes) + 1)
        table_data.append(row_vals)
        bg = '#DBEAFE' if fr['key'] == 'total_work' else '#F1F5F9'
        style_cmds.append(('SPAN', (0, r_i), (1, r_i)))
        style_cmds.append(('BACKGROUND', (0, r_i), (-1, r_i), colors.HexColor(bg)))
        style_cmds.append(('FONTNAME', (0, r_i), (-1, r_i), 'Helvetica-Bold'))
        style_cmds.append(('ALIGN', (0, r_i), (1, r_i), 'LEFT'))

    # Hitung lebar proporsional (total A4 landscape printable width ~ 798 pt)
    avail_w = landscape(A4)[0] - 44
    fixed_w = 52 + 38 + (len(active_all_codes) * 20) + 115
    p_w = max(28, (avail_w - fixed_w) / max(len(personnel), 1))
    col_widths = [52, 38] + [p_w] * len(personnel) + [20] * len(active_all_codes) + [115]

    t = Table(table_data, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle(style_cmds))
    elements.append(t)

    # Legend
    legend_parts = [f"<b>{l['code']}</b>: {l['name']} ({l['time']})" if l['time'] != '-' else f"<b>{l['code']}</b>: {l['name']}" for l in ctx['shift_legend']]
    elements.append(Spacer(1, 6))
    elements.append(Paragraph("Keterangan Kode Shift: " + " &nbsp;|&nbsp; ".join(legend_parts), small_style))

    # Rekapitulasi Beban Kerja
    if ctx['workload_rows']:
        elements.append(Paragraph(f"REKAPITULASI BEBAN KERJA PERSONIL – {ctx['month_name'].upper()} {ctx['year']}", sec_style))
        holidays = ctx['holiday_list'][:3]  # maksimal 3 kolom libur di PDF agar tetap muat rapi
        r_headers = (
            ['No', 'Nama Personil']
            + [f'Shift {c}' for c in active_work_codes]
            + ['Masuk', 'Libur', 'Est. Jam']
            + [f"{h['short_label']}" for h in holidays]
        )
        r_data = [r_headers]
        for wr in ctx['workload_rows']:
            row_v = (
                [str(wr['no']), wr['name']]
                + [str(v) for v in wr['work_counts_list']]
                + [str(wr['total_work_days']), str(wr['total_off_days']), f"{wr['estimated_hours']} jam"]
                + [hs['status_text'] for hs in wr['holiday_statuses'][:3]]
            )
            r_data.append(row_v)

        gt = ctx['grand_totals']
        gt_row = (
            ['', 'TOTAL KESELURUHAN']
            + [str(v) for v in gt['work_counts_list']]
            + [str(gt['total_work_days']), str(gt['total_off_days']), f"{gt['estimated_hours']} jam"]
            + ['-'] * len(holidays)
        )
        r_data.append(gt_row)

        rt = Table(r_data, repeatRows=1)
        rt.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
            ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
            ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
            ('FONTSIZE', (0, 0), (-1, -1), 7),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('ALIGN', (1, 1), (1, -1), 'LEFT'),
            ('GRID', (0, 0), (-1, -1), 0.35, colors.HexColor('#CBD5E1')),
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#DBEAFE')),
            ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
            ('TOPPADDING', (0, 0), (-1, -1), 3),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ]))
        elements.append(rt)

    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M WIB')
    footer_text = f"Dicetak melalui Sistem SADEWA Asrama BP3 Curug pada {now_str}"

    def draw_page_footer(canvas, doc_obj):
        canvas.saveState()
        page_w, _ = landscape(A4)
        canvas.setStrokeColor(colors.HexColor('#CBD5E1'))
        canvas.setLineWidth(0.5)
        canvas.line(doc_obj.leftMargin, 22, page_w - doc_obj.rightMargin, 22)
        canvas.setFont('Helvetica', 7)
        canvas.setFillColor(colors.HexColor('#64748B'))
        canvas.drawString(doc_obj.leftMargin, 12, footer_text)
        canvas.drawRightString(page_w - doc_obj.rightMargin, 12, f"Halaman {doc_obj.page}")
        canvas.restoreState()

    doc.build(elements, onFirstPage=draw_page_footer, onLaterPages=draw_page_footer)
    buffer.seek(0)
    return buffer.getvalue()
