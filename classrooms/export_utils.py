import io
import os
import re
from xml.sax.saxutils import escape as xml_escape
from django.utils import timezone

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from bookings.export_utils import clean_text_for_export

PDF_FONT_REGULAR = 'Helvetica'
PDF_FONT_BOLD = 'Helvetica-Bold'
OFFICIAL_FOOTER_TEXT = "Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug"


def _init_pdf_fonts():
    global PDF_FONT_REGULAR, PDF_FONT_BOLD
    candidates = [
        ('DejaVuSans', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'),
        ('Arial', 'C:/Windows/Fonts/arial.ttf', 'C:/Windows/Fonts/arialbd.ttf'),
    ]
    for family, reg_path, bold_path in candidates:
        if os.path.exists(reg_path) and os.path.exists(bold_path):
            try:
                reg_name = f"Classroom-{family}-Reg"
                bold_name = f"Classroom-{family}-Bold"
                registered = pdfmetrics.getRegisteredFontNames()
                if reg_name not in registered:
                    pdfmetrics.registerFont(TTFont(reg_name, reg_path))
                if bold_name not in registered:
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                PDF_FONT_REGULAR = reg_name
                PDF_FONT_BOLD = bold_name
                return
            except Exception:
                pass


_init_pdf_fonts()


def _safe_text(val):
    return clean_text_for_export(val)


def _safe_xml(val):
    return xml_escape(_safe_text(val))


def build_classroom_export_filename(report_data, ext):
    start_s = report_data.get('start_date') or timezone.localdate().isoformat()
    end_s = report_data.get('end_date') or start_s
    date_part = start_s if start_s == end_s else f"{start_s}_sd_{end_s}"

    extras = []
    if report_data.get('classroom_id') and report_data.get('classroom_name'):
        extras.append(re.sub(r'[^A-Za-z0-9_-]+', '_', str(report_data['classroom_name'])).strip('_'))
    if report_data.get('training_name_filter'):
        extras.append(re.sub(r'[^A-Za-z0-9_-]+', '_', str(report_data['training_name_filter'])[:30]).strip('_'))

    suffix = f"_{'_'.join(extras)}" if extras else ""
    return f"Analitik_Penggunaan_Ruang_Kelas_{date_part}{suffix}.{ext}"


def generate_classroom_analytics_excel(report_data, generated_by=''):
    """
    Menghasilkan file Excel (.xlsx) analitik & okupansi penggunaan ruang kelas
    terdiri dari 3 lembar:
    1. Ringkasan & Okupansi Kelas
    2. Rekap per Nama Diklat
    3. Rincian Jadwal Penggunaan
    """
    wb = openpyxl.Workbook()

    title_font = Font(name='Calibri', size=14, bold=True, color='FFFFFF')
    subtitle_font = Font(name='Calibri', size=10, italic=True, color='E2E8F0')
    sec_font = Font(name='Calibri', size=11, bold=True, color='1E3A8A')
    th_font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
    td_font = Font(name='Calibri', size=10, color='0F172A')
    td_bold = Font(name='Calibri', size=10, bold=True, color='0F172A')

    navy_fill = PatternFill('solid', fgColor='0F172A')
    blue_fill = PatternFill('solid', fgColor='1E3A8A')
    sub_fill = PatternFill('solid', fgColor='EFF6FF')
    zebra_fill = PatternFill('solid', fgColor='F8FAFC')
    thin_side = Side(border_style='thin', color='CBD5E1')
    border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    summary = report_data['summary']
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M WIB')

    def _setup_page(ws, title_rows=None):
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        if title_rows:
            ws.print_title_rows = title_rows
        ws.oddFooter.left.text = OFFICIAL_FOOTER_TEXT
        ws.oddFooter.left.size = 8
        ws.oddFooter.right.text = "Halaman &P dari &N"
        ws.oddFooter.right.size = 8

    # =========================================================================
    # SHEET 1: RINGKASAN & OKUPANSI RUANG KELAS
    # =========================================================================
    ws1 = wb.active
    ws1.title = 'Okupansi Ruang Kelas'
    _setup_page(ws1)

    ws1.merge_cells('A1:I1')
    ws1['A1'] = 'LAPORAN ANALITIK & OKUPANSI PENGGUNAAN RUANG KELAS (CLASSROOM)'
    ws1['A1'].font = title_font
    ws1['A1'].fill = navy_fill
    ws1['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws1.row_dimensions[1].height = 28

    filter_desc = (
        f"Periode: {report_data['start_date_fmt']} s.d. {report_data['end_date_fmt']} ({summary['total_days']} hari)  |  "
        f"Ruang Kelas: {report_data['classroom_name']}  |  "
        f"Filter Diklat: {report_data['training_name_filter'] or 'Semua Diklat'}  |  "
        f"Dicetak: {now_str}"
    )
    if generated_by:
        filter_desc += f" oleh {generated_by}"

    ws1.merge_cells('A2:I2')
    ws1['A2'] = _safe_text(filter_desc)
    ws1['A2'].font = subtitle_font
    ws1['A2'].fill = blue_fill
    ws1['A2'].alignment = Alignment(horizontal='center', vertical='center')
    ws1.row_dimensions[2].height = 20

    # Blok KPI Ringkasan
    ws1['A4'] = 'RINGKASAN KPI OKUPANSI RUANG KELAS'
    ws1['A4'].font = sec_font

    kpi_rows = [
        ('Total Ruang Kelas', f"{summary['total_classrooms']} kelas", 'Total Kapasitas Kursi', f"{summary['total_capacity']} kursi"),
        ('Rata-rata Okupansi Kelas', f"{summary['avg_occupancy_pct']}%", 'Hari-Kelas Terpakai', f"{summary['total_used_class_days']} / {summary['total_possible_class_days']} hari-kelas"),
        ('Total Jadwal Penggunaan', f"{summary['total_usages']} jadwal", 'Diklat Unik Terjadwal', f"{summary['unique_trainings_count']} diklat"),
        ('Total Peserta Tercatat', f"{summary['total_participants']} peserta", 'Hari Puncak Okupansi', f"{summary['peak_day']['date_label']} ({summary['peak_day']['occupied']} kelas / {summary['peak_day']['occupancy_pct']}%)"),
        ('Mode Periode Diklat vs Custom', f"{summary['mode_diklat_count']} Periode Diklat / {summary['mode_custom_count']} Custom", 'Rata-rata Keterisian Kursi', f"{summary['avg_seat_fill_pct']}%"),
    ]
    r_idx = 5
    for k1, v1, k2, v2 in kpi_rows:
        ws1.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=2)
        ws1.merge_cells(start_row=r_idx, start_column=3, end_row=r_idx, end_column=4)
        ws1.merge_cells(start_row=r_idx, start_column=5, end_row=r_idx, end_column=6)
        ws1.merge_cells(start_row=r_idx, start_column=7, end_row=r_idx, end_column=9)
        ws1.cell(r_idx, 1, k1).font = td_bold
        ws1.cell(r_idx, 3, v1).font = td_font
        ws1.cell(r_idx, 5, k2).font = td_bold
        ws1.cell(r_idx, 7, v2).font = td_font
        for col in range(1, 10):
            cell = ws1.cell(r_idx, col)
            cell.border = border
            cell.fill = sub_fill if col in (1, 2, 5, 6) else PatternFill('solid', fgColor='FFFFFF')
            cell.alignment = Alignment(vertical='center', horizontal='left')
        ws1.row_dimensions[r_idx].height = 19
        r_idx += 1

    # Tabel Rekap per Ruang Kelas
    r_idx += 1
    ws1.cell(r_idx, 1, 'REKAP OKUPANSI PER RUANG KELAS').font = sec_font
    r_idx += 1

    headers_cls = [
        'No', 'Nama Kelas', 'Lokasi', 'Kapasitas', 'Tata Letak Default',
        'Jumlah Jadwal', 'Hari Terpakai', 'Okupansi (%)', 'Total Peserta',
    ]
    for col, h in enumerate(headers_cls, start=1):
        c = ws1.cell(r_idx, col, h)
        c.font = th_font
        c.fill = blue_fill
        c.border = border
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
    ws1.row_dimensions[r_idx].height = 24
    r_idx += 1

    for idx, row in enumerate(report_data['classroom_breakdown'], start=1):
        vals = [
            idx,
            _safe_text(row['name']),
            _safe_text(row['location']),
            row['capacity'],
            _safe_text(row['layout_type_label']),
            row['sessions_count'],
            f"{row['used_days']} / {row['total_days']}",
            f"{row['occupancy_pct']}%",
            row['total_participants'],
        ]
        fill = zebra_fill if idx % 2 == 0 else PatternFill('solid', fgColor='FFFFFF')
        for col, v in enumerate(vals, start=1):
            c = ws1.cell(r_idx, col, v)
            c.font = td_bold if col in (2, 8) else td_font
            c.fill = fill
            c.border = border
            c.alignment = Alignment(
                horizontal='center' if col in (1, 4, 6, 7, 8, 9) else 'left',
                vertical='center',
                wrap_text=True,
            )
        ws1.row_dimensions[r_idx].height = 20
        r_idx += 1

    widths_1 = [6, 26, 22, 12, 24, 14, 15, 14, 14]
    for i, w in enumerate(widths_1, start=1):
        ws1.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # SHEET 2: REKAP PER NAMA DIKLAT
    # =========================================================================
    ws2 = wb.create_sheet('Rekap per Diklat')
    _setup_page(ws2, title_rows='1:3')

    ws2.merge_cells('A1:G1')
    ws2['A1'] = 'REKAP PENGGUNAAN RUANG KELAS PER NAMA DIKLAT'
    ws2['A1'].font = title_font
    ws2['A1'].fill = navy_fill
    ws2['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws2.row_dimensions[1].height = 26

    headers_t = ['No', 'Nama Diklat / Kegiatan', 'Ruang Kelas Digunakan', 'Jumlah Sesi', 'Total Hari-Kelas', 'Total Peserta', 'Rentang Tanggal']
    for col, h in enumerate(headers_t, start=1):
        c = ws2.cell(3, col, h)
        c.font = th_font
        c.fill = blue_fill
        c.border = border
        c.alignment = Alignment(horizontal='center', vertical='center')
    ws2.row_dimensions[3].height = 22

    r2 = 4
    for idx, t in enumerate(report_data['training_breakdown'], start=1):
        vals = [
            idx,
            _safe_text(t['training_name']),
            _safe_text(t['classrooms_list']),
            t['sessions_count'],
            t['class_days'],
            t['total_participants'],
            f"{t['first_date']} s.d. {t['last_date']}",
        ]
        fill = zebra_fill if idx % 2 == 0 else PatternFill('solid', fgColor='FFFFFF')
        for col, v in enumerate(vals, start=1):
            c = ws2.cell(r2, col, v)
            c.font = td_bold if col == 2 else td_font
            c.fill = fill
            c.border = border
            c.alignment = Alignment(horizontal='center' if col in (1, 4, 5, 6, 7) else 'left', vertical='center', wrap_text=True)
        ws2.row_dimensions[r2].height = 20
        r2 += 1

    for i, w in enumerate([6, 36, 28, 13, 16, 14, 24], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w

    # =========================================================================
    # SHEET 3: RINCIAN JADWAL PENGGUNAAN RUANG KELAS
    # =========================================================================
    ws3 = wb.create_sheet('Rincian Jadwal')
    _setup_page(ws3, title_rows='1:3')

    ws3.merge_cells('A1:K1')
    ws3['A1'] = 'RINCIAN JADWAL PENGGUNAAN RUANG KELAS'
    ws3['A1'].font = title_font
    ws3['A1'].fill = navy_fill
    ws3['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws3.row_dimensions[1].height = 26

    headers_d = [
        'No', 'Ruang Kelas', 'Nama Diklat / Kegiatan', 'Mode', 'Mulai', 'Selesai',
        'Hari', 'Jam', 'PIC / Pengajar', 'Peserta / Kapasitas', 'Tata Letak',
    ]
    for col, h in enumerate(headers_d, start=1):
        c = ws3.cell(3, col, h)
        c.font = th_font
        c.fill = blue_fill
        c.border = border
        c.alignment = Alignment(horizontal='center', vertical='center')
    ws3.row_dimensions[3].height = 22

    r3 = 4
    for idx, row in enumerate(report_data['detail_rows'], start=1):
        jam_str = f"{row['start_time']}-{row['end_time']}" if (row['start_time'] and row['end_time']) else 'Seharian'
        vals = [
            idx,
            _safe_text(row['classroom_name']),
            _safe_text(row['training_name']),
            _safe_text(row['usage_mode_label']),
            row['start_date_fmt'],
            row['end_date_fmt'],
            row['days_in_period'],
            jam_str,
            _safe_text(row['pic_name'] or '-'),
            f"{row['participants_count']} / {row['classroom_capacity']}",
            _safe_text(row['effective_layout_label']),
        ]
        fill = zebra_fill if idx % 2 == 0 else PatternFill('solid', fgColor='FFFFFF')
        for col, v in enumerate(vals, start=1):
            c = ws3.cell(r3, col, v)
            c.font = td_bold if col in (2, 3) else td_font
            c.fill = fill
            c.border = border
            c.alignment = Alignment(
                horizontal='center' if col in (1, 4, 5, 6, 7, 8, 10) else 'left',
                vertical='center',
                wrap_text=True,
            )
        ws3.row_dimensions[r3].height = 20
        r3 += 1

    for i, w in enumerate([5, 22, 32, 18, 12, 12, 8, 13, 18, 18, 22], start=1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return out


class ClassroomNumberedCanvas(canvas.Canvas):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_page_states = []

    def showPage(self):
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self.draw_footer(num_pages)
            super().showPage()
        super().save()

    def draw_footer(self, page_count):
        self.saveState()
        page_w = landscape(A4)[0]
        self.setStrokeColor(colors.HexColor('#CBD5E1'))
        self.setLineWidth(0.5)
        self.line(20, 24, page_w - 20, 24)
        self.setFont(PDF_FONT_REGULAR, 8)
        self.setFillColor(colors.HexColor('#64748B'))
        self.drawString(20, 12, OFFICIAL_FOOTER_TEXT)
        self.drawRightString(page_w - 20, 12, f"Halaman {self._pageNumber} dari {page_count}")
        self.restoreState()


def generate_classroom_analytics_pdf(report_data, generated_by=''):
    """
    Menghasilkan file PDF (A4 Landscape) laporan analitik & okupansi penggunaan ruang kelas.
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=1.0 * cm,
        rightMargin=1.0 * cm,
        topMargin=1.0 * cm,
        bottomMargin=1.3 * cm,
        title='Laporan Analitik Penggunaan Ruang Kelas - SADEWA',
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        'ClsTitle', parent=styles['Normal'], fontName=PDF_FONT_BOLD, fontSize=14,
        textColor=colors.white, alignment=TA_CENTER, leading=18,
    )
    sub_style = ParagraphStyle(
        'ClsSub', parent=styles['Normal'], fontName=PDF_FONT_REGULAR, fontSize=8.5,
        textColor=colors.HexColor('#E2E8F0'), alignment=TA_CENTER, leading=12,
    )
    sec_style = ParagraphStyle(
        'ClsSec', parent=styles['Normal'], fontName=PDF_FONT_BOLD, fontSize=10,
        textColor=colors.HexColor('#1E3A8A'), spaceBefore=8, spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        'ClsCell', parent=styles['Normal'], fontName=PDF_FONT_REGULAR, fontSize=8,
        textColor=colors.HexColor('#0F172A'), leading=10,
    )
    cell_bold = ParagraphStyle(
        'ClsCellBold', parent=cell_style, fontName=PDF_FONT_BOLD,
    )
    cell_center = ParagraphStyle(
        'ClsCellCenter', parent=cell_style, alignment=TA_CENTER,
    )
    th_style = ParagraphStyle(
        'ClsTh', parent=styles['Normal'], fontName=PDF_FONT_BOLD, fontSize=8,
        textColor=colors.white, alignment=TA_CENTER, leading=10,
    )

    summary = report_data['summary']
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M WIB')
    story = []

    # Banner Header
    filter_line = (
        f"Periode: {report_data['start_date_fmt']} s.d. {report_data['end_date_fmt']} ({summary['total_days']} hari)  |  "
        f"Kelas: {report_data['classroom_name']}  |  "
        f"Diklat: {report_data['training_name_filter'] or 'Semua Diklat'}  |  Dicetak: {now_str}"
    )
    if generated_by:
        filter_line += f" ({generated_by})"

    banner = Table(
        [
            [Paragraph('LAPORAN ANALITIK &amp; OKUPANSI PENGGUNAAN RUANG KELAS (CLASSROOM)', title_style)],
            [Paragraph(_safe_xml(filter_line), sub_style)],
        ],
        colWidths=[27.7 * cm],
    )
    banner.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F172A')),
        ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor('#1E3A8A')),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(banner)
    story.append(Spacer(1, 0.3 * cm))

    # Ringkasan KPI
    kpi_data = [
        [
            Paragraph('<b>Rata-rata Okupansi</b><br/>' + f"{summary['avg_occupancy_pct']}%", cell_center),
            Paragraph('<b>Hari-Kelas Terpakai</b><br/>' + f"{summary['total_used_class_days']} / {summary['total_possible_class_days']}", cell_center),
            Paragraph('<b>Ruang Kelas / Kapasitas</b><br/>' + f"{summary['total_classrooms']} kelas / {summary['total_capacity']} kursi", cell_center),
            Paragraph('<b>Total Jadwal / Diklat</b><br/>' + f"{summary['total_usages']} jadwal / {summary['unique_trainings_count']} diklat", cell_center),
            Paragraph('<b>Total Peserta / Puncak</b><br/>' + f"{summary['total_participants']} org ({summary['peak_day']['date_label']})", cell_center),
        ]
    ]
    kpi_tbl = Table(kpi_data, colWidths=[5.54 * cm] * 5)
    kpi_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#EFF6FF')),
        ('BOX', (0, 0), (-1, -1), 0.75, colors.HexColor('#93C5FD')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#BFDBFE')),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(kpi_tbl)
    story.append(Spacer(1, 0.25 * cm))

    # Tabel 1: Okupansi per Ruang Kelas
    story.append(Paragraph('1. Rekap Okupansi per Ruang Kelas', sec_style))
    cls_table_data = [[
        Paragraph('No', th_style),
        Paragraph('Nama Ruang Kelas', th_style),
        Paragraph('Lokasi', th_style),
        Paragraph('Kapasitas', th_style),
        Paragraph('Tata Letak Default', th_style),
        Paragraph('Jadwal', th_style),
        Paragraph('Hari Terpakai', th_style),
        Paragraph('Okupansi', th_style),
        Paragraph('Total Peserta', th_style),
    ]]
    for idx, row in enumerate(report_data['classroom_breakdown'], start=1):
        cls_table_data.append([
            Paragraph(str(idx), cell_center),
            Paragraph(_safe_xml(row['name']), cell_bold),
            Paragraph(_safe_xml(row['location']), cell_style),
            Paragraph(f"{row['capacity']} kursi", cell_center),
            Paragraph(_safe_xml(row['layout_type_label']), cell_style),
            Paragraph(str(row['sessions_count']), cell_center),
            Paragraph(f"{row['used_days']} / {row['total_days']} hr", cell_center),
            Paragraph(f"<b>{row['occupancy_pct']}%</b>", cell_center),
            Paragraph(str(row['total_participants']), cell_center),
        ])
    if len(cls_table_data) == 1:
        cls_table_data.append([Paragraph('Tidak ada ruang kelas pada filter ini.', cell_center)] + [''] * 8)

    cls_tbl = Table(
        cls_table_data,
        colWidths=[1.0 * cm, 5.2 * cm, 4.0 * cm, 2.2 * cm, 4.5 * cm, 2.0 * cm, 3.0 * cm, 2.6 * cm, 3.2 * cm],
        repeatRows=1,
    )
    cls_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(cls_tbl)
    story.append(Spacer(1, 0.3 * cm))

    # Tabel 2: Rincian Jadwal Penggunaan
    story.append(Paragraph('2. Rincian Jadwal Penggunaan Ruang Kelas', sec_style))
    det_data = [[
        Paragraph('No', th_style),
        Paragraph('Ruang Kelas', th_style),
        Paragraph('Nama Diklat / Kegiatan', th_style),
        Paragraph('Mode', th_style),
        Paragraph('Periode', th_style),
        Paragraph('Hari', th_style),
        Paragraph('PIC / Pengajar', th_style),
        Paragraph('Peserta', th_style),
        Paragraph('Tata Letak', th_style),
    ]]
    for idx, row in enumerate(report_data['detail_rows'], start=1):
        jam = f"<br/>({row['start_time']}-{row['end_time']})" if (row['start_time'] and row['end_time']) else ''
        det_data.append([
            Paragraph(str(idx), cell_center),
            Paragraph(_safe_xml(row['classroom_name']), cell_bold),
            Paragraph(_safe_xml(row['training_name']), cell_style),
            Paragraph(_safe_xml('Periode Diklat' if row['usage_mode'] == 'diklat' else 'Custom'), cell_center),
            Paragraph(f"{row['start_date_fmt']} - {row['end_date_fmt']}{jam}", cell_center),
            Paragraph(str(row['days_in_period']), cell_center),
            Paragraph(_safe_xml(row['pic_name'] or '-'), cell_style),
            Paragraph(f"{row['participants_count']}/{row['classroom_capacity']}", cell_center),
            Paragraph(_safe_xml(row['effective_layout_label']), cell_style),
        ])
    if len(det_data) == 1:
        det_data.append([Paragraph('Belum ada jadwal penggunaan ruang kelas pada filter ini.', cell_center)] + [''] * 8)

    det_tbl = Table(
        det_data,
        colWidths=[1.0 * cm, 3.8 * cm, 6.4 * cm, 2.4 * cm, 4.1 * cm, 1.3 * cm, 3.2 * cm, 2.0 * cm, 3.5 * cm],
        repeatRows=1,
    )
    det_tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F172A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(det_tbl)

    doc.build(story, canvasmaker=ClassroomNumberedCanvas)
    buf.seek(0)
    return buf
