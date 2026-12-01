import io
import os
import re
from xml.sax.saxutils import escape as xml_escape
from django.utils import timezone

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from bookings.export_utils import clean_text_for_export


PDF_FONT_REGULAR = 'Helvetica'
PDF_FONT_BOLD = 'Helvetica-Bold'
PDF_FONT_OBLIQUE = 'Helvetica-Oblique'


def _init_pdf_fonts():
    global PDF_FONT_REGULAR, PDF_FONT_BOLD, PDF_FONT_OBLIQUE
    font_candidates = [
        ('Arial', 'C:/Windows/Fonts/arial.ttf', 'C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/ariali.ttf'),
        ('Calibri', 'C:/Windows/Fonts/calibri.ttf', 'C:/Windows/Fonts/calibrib.ttf', 'C:/Windows/Fonts/calibrii.ttf'),
        ('DejaVuSans', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf'),
    ]
    for family, reg_path, bold_path, ital_path in font_candidates:
        if os.path.exists(reg_path) and os.path.exists(bold_path):
            try:
                reg_name = f"Analytics-{family}-Reg"
                bold_name = f"Analytics-{family}-Bold"
                ital_name = f"Analytics-{family}-Ital" if (ital_path and os.path.exists(ital_path)) else reg_name

                registered = pdfmetrics.getRegisteredFontNames()
                if reg_name not in registered:
                    pdfmetrics.registerFont(TTFont(reg_name, reg_path))
                if bold_name not in registered:
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                if ital_path and os.path.exists(ital_path) and ital_name not in registered:
                    pdfmetrics.registerFont(TTFont(ital_name, ital_path))

                PDF_FONT_REGULAR = reg_name
                PDF_FONT_BOLD = bold_name
                PDF_FONT_OBLIQUE = ital_name
                return
            except Exception:
                pass


_init_pdf_fonts()


def _safe_text(val):
    return clean_text_for_export(val)


def _safe_xml(val):
    return xml_escape(_safe_text(val))


def _fmt_int(val):
    try:
        return f"{int(val):,}".replace(",", ".")
    except Exception:
        return "0"


def _fmt_num(val):
    try:
        f = float(val)
        if f.is_integer():
            return f"{int(f):,}".replace(",", ".")
        return f"{f:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except Exception:
        return "0"


def build_occupancy_export_filename(report_data, ext):
    start_s = report_data.get('start_date') or timezone.localdate().isoformat()
    end_s = report_data.get('end_date') or start_s
    if start_s == end_s:
        date_part = start_s
    else:
        date_part = f"{start_s}_sd_{end_s}"

    extra_parts = []
    if report_data.get('building_id') and report_data.get('building_name'):
        extra_parts.append(re.sub(r'[^A-Za-z0-9_-]+', '_', str(report_data['building_name'])).strip('_'))
    if report_data.get('room_type_value'):
        extra_parts.append(re.sub(r'[^A-Za-z0-9_-]+', '_', str(report_data['room_type_value'])).strip('_'))

    suffix = f"_{'_'.join(extra_parts)}" if extra_parts else ""
    return f"Laporan_Okupansi_Asrama_{date_part}{suffix}.{ext}"


OFFICIAL_FOOTER_TEXT = "Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug"


def _setup_sheet_page(ws, print_title_rows=None):
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    ws.page_margins.left = 0.4
    ws.page_margins.right = 0.4
    ws.page_margins.top = 0.5
    ws.page_margins.bottom = round(1.5 / 2.54, 3)
    ws.page_margins.header = 0.3
    ws.page_margins.footer = 0.3

    if print_title_rows:
        ws.print_title_rows = print_title_rows

    ws.oddFooter.left.text = OFFICIAL_FOOTER_TEXT
    ws.oddFooter.left.size = 8
    ws.oddFooter.left.color = "64748B"
    ws.oddFooter.right.text = "Halaman &P dari &N"
    ws.oddFooter.right.size = 8
    ws.oddFooter.right.color = "64748B"

    ws.views.sheetView[0].showGridLines = True


class OccupancyNumberedCanvas(canvas.Canvas):
    """Canvas dua tahap untuk menambahkan nomor halaman 'Halaman X dari Y' dan footer resmi."""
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
            self.draw_page_decorations(num_pages)
            super().showPage()
        super().save()

    def draw_page_decorations(self, page_count):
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


def generate_occupancy_excel(report_data):
    """
    Menghasilkan file Excel (.xlsx) Laporan Analytics Okupansi Asrama dengan 3 sheet:
    1. Ringkasan Okupansi (KPI, Per Gedung, Per Tipe Kamar)
    2. Okupansi Harian (Tren per tanggal dalam periode filter)
    3. Detail Penghuni (Daftar reservasi/penghuni aktif dalam periode filter)
    """
    wb = openpyxl.Workbook()

    # Palet warna standar SADEWA
    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    sub_navy_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    summary_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    alt_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    ok_fill = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
    warn_fill = PatternFill(start_color="FFE4E6", end_color="FFE4E6", fill_type="solid")

    font_title = Font(name="Calibri", size=15, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=10, italic=True, color="475569")
    font_section = Font(name="Calibri", size=11, bold=True, color="1E3A8A")
    font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=10, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=10, bold=True, color="0F172A")
    font_summary = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_ok = Font(name="Calibri", size=10, bold=True, color="166534")
    font_warn = Font(name="Calibri", size=10, bold=True, color="9F1239")

    thin_side = Side(border_style="thin", color="CBD5E1")
    dark_side = Side(border_style="thin", color="0F172A")
    med_dark = Side(border_style="medium", color="0F172A")
    dbl_dark = Side(border_style="double", color="0F172A")

    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    hdr_border = Border(left=dark_side, right=dark_side, top=med_dark, bottom=med_dark)
    sum_border = Border(left=dark_side, right=dark_side, top=med_dark, bottom=dbl_dark)

    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')
    period_label = _safe_text(report_data.get('period_label', '-'))
    bldg_label = _safe_text(report_data.get('building_name', 'Semua Gedung'))
    rtype_label = _safe_text(report_data.get('room_type', 'Semua Tipe'))
    target_occ = report_data.get('target_occupancy', 80)
    summary = report_data.get('summary', {})
    bldg_rows = report_data.get('building_occupancy', [])
    rtype_rows = report_data.get('room_type_occupancy', [])
    daily_rows = report_data.get('daily_trend', [])
    detail_rows = report_data.get('details', [])

    subtitle_text = (
        f"Periode: {period_label} | Gedung: {bldg_label} | Tipe Kamar: {rtype_label} | "
        f"Target Okupansi: {target_occ}% | Dicetak: {now_str} WIB"
    )

    # =========================================================================
    # SHEET 1: RINGKASAN OKUPANSI
    # =========================================================================
    ws1 = wb.active
    ws1.title = "Ringkasan Okupansi"
    num_cols_s1 = 11

    ws1.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols_s1)
    c_t1 = ws1.cell(row=1, column=1, value="LAPORAN ANALYTICS OKUPANSI ASRAMA BP3 CURUG")
    c_t1.font = font_title
    c_t1.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[1].height = 28

    ws1.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols_s1)
    c_s1 = ws1.cell(row=2, column=1, value=subtitle_text)
    c_s1.font = font_sub
    c_s1.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[2].height = 20

    # Bagian A: Ringkasan KPI
    ws1.merge_cells(start_row=4, start_column=1, end_row=4, end_column=num_cols_s1)
    c_sec_a = ws1.cell(row=4, column=1, value="A. RINGKASAN CAPAIAN OKUPANSI PERIODE FILTER")
    c_sec_a.font = font_section
    c_sec_a.fill = sub_navy_fill
    c_sec_a.alignment = Alignment(horizontal="left", vertical="center")
    ws1.row_dimensions[4].height = 22

    peak_day = summary.get('peak_day') or {}
    min_day = summary.get('min_day') or {}
    kpi_pairs = [
        ("Okupansi Bed Rata-Rata", f"{summary.get('occupancy_pct', 0)}%", "Target Okupansi", f"{target_occ}%"),
        (
            "Status Capaian Target",
            "Tercapai" if summary.get('target_reached') else "Belum Tercapai",
            "Jumlah Hari Periode",
            f"{report_data.get('num_days', 1)} Hari",
        ),
        (
            "Total Kapasitas Kamar / Bed",
            f"{_fmt_int(summary.get('total_rooms', 0))} Kamar / {_fmt_int(summary.get('total_beds', 0))} Bed",
            "Rata-Rata Bed Terisi / Hari",
            f"{_fmt_num(summary.get('avg_occupied_beds', 0))} Bed/Hari",
        ),
        (
            "Total Bed-Malam Terisi",
            f"{_fmt_int(summary.get('occupied_bed_nights', 0))} dari {_fmt_int(summary.get('capacity_bed_nights', 0))} Bed-Malam",
            "Total Data Hunian / Reservasi",
            f"{_fmt_int(summary.get('total_stays', 0))} Data",
        ),
        (
            "Okupansi Tertinggi (Peak)",
            f"{peak_day.get('occupancy_pct', 0)}% ({peak_day.get('date_display', '-')})" if peak_day else "-",
            "Okupansi Terendah",
            f"{min_day.get('occupancy_pct', 0)}% ({min_day.get('date_display', '-')})" if min_day else "-",
        ),
    ]

    cur_row = 5
    for k1, v1, k2, v2 in kpi_pairs:
        ws1.row_dimensions[cur_row].height = 21
        ws1.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=2)
        ws1.merge_cells(start_row=cur_row, start_column=3, end_row=cur_row, end_column=5)
        ws1.merge_cells(start_row=cur_row, start_column=6, end_row=cur_row, end_column=8)
        ws1.merge_cells(start_row=cur_row, start_column=9, end_row=cur_row, end_column=11)

        c1 = ws1.cell(row=cur_row, column=1, value=k1)
        c1.font = font_cell_bold
        c1.fill = alt_fill
        c1.alignment = Alignment(horizontal="left", vertical="center")

        c2 = ws1.cell(row=cur_row, column=3, value=v1)
        c2.font = font_ok if v1 == "Tercapai" else (font_warn if v1 == "Belum Tercapai" else font_cell_bold)
        c2.fill = ok_fill if v1 == "Tercapai" else (warn_fill if v1 == "Belum Tercapai" else white_fill)
        c2.alignment = Alignment(horizontal="left", vertical="center")

        c3 = ws1.cell(row=cur_row, column=6, value=k2)
        c3.font = font_cell_bold
        c3.fill = alt_fill
        c3.alignment = Alignment(horizontal="left", vertical="center")

        c4 = ws1.cell(row=cur_row, column=9, value=v2)
        c4.font = font_cell_bold
        c4.fill = white_fill
        c4.alignment = Alignment(horizontal="left", vertical="center")

        for col_i in range(1, num_cols_s1 + 1):
            ws1.cell(row=cur_row, column=col_i).border = cell_border
        cur_row += 1

    # Bagian B: Rekapitulasi Okupansi per Gedung
    cur_row += 1
    ws1.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=num_cols_s1)
    c_sec_b = ws1.cell(row=cur_row, column=1, value="B. REKAPITULASI OKUPANSI PER GEDUNG")
    c_sec_b.font = font_section
    c_sec_b.fill = sub_navy_fill
    c_sec_b.alignment = Alignment(horizontal="left", vertical="center")
    ws1.row_dimensions[cur_row].height = 22
    cur_row += 1

    bldg_headers = [
        ("NO", 6, "center"),
        ("NAMA GEDUNG", 18, "left"),
        ("TIPE KAMAR", 13, "center"),
        ("JML KAMAR", 11, "center"),
        ("JML BED", 10, "center"),
        ("KAPASITAS BED-MALAM", 15, "center"),
        ("TERISI BED-MALAM", 14, "center"),
        ("RATA-RATA BED/HARI", 15, "center"),
        ("OKUPANSI (%)", 13, "center"),
        ("TARGET (%)", 11, "center"),
        ("STATUS TARGET", 16, "center"),
    ]
    ws1.row_dimensions[cur_row].height = 28
    for idx, (label, width, _) in enumerate(bldg_headers, 1):
        c = ws1.cell(row=cur_row, column=idx, value=label)
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = hdr_border
        ws1.column_dimensions[get_column_letter(idx)].width = width
    cur_row += 1

    for idx, b in enumerate(bldg_rows, 1):
        ws1.row_dimensions[cur_row].height = 22
        row_fill = alt_fill if idx % 2 == 0 else white_fill
        reached = bool(b.get('target_reached'))
        vals = [
            idx,
            _safe_text(b.get('building', '-')),
            _safe_text(b.get('room_type', '-')),
            b.get('total_rooms', 0),
            b.get('total_beds', 0),
            b.get('capacity_bed_nights', 0),
            b.get('occupied_bed_nights', 0),
            b.get('avg_occupied_beds', 0),
            f"{b.get('occupancy_pct', 0)}%",
            f"{target_occ}%",
            "Tercapai" if reached else "Belum Tercapai",
        ]
        for c_idx, val in enumerate(vals, 1):
            c = ws1.cell(row=cur_row, column=c_idx, value=val)
            c.border = cell_border
            align_h = bldg_headers[c_idx - 1][2]
            c.alignment = Alignment(horizontal=align_h, vertical="center")
            if c_idx == 11:
                c.fill = ok_fill if reached else warn_fill
                c.font = font_ok if reached else font_warn
            elif c_idx in (2, 9):
                c.fill = row_fill
                c.font = font_cell_bold
            else:
                c.fill = row_fill
                c.font = font_cell
        cur_row += 1

    # Baris Total Gedung
    ws1.row_dimensions[cur_row].height = 24
    tot_vals = [
        "",
        "TOTAL / RATA-RATA KESELURUHAN",
        "-",
        summary.get('total_rooms', 0),
        summary.get('total_beds', 0),
        summary.get('capacity_bed_nights', 0),
        summary.get('occupied_bed_nights', 0),
        summary.get('avg_occupied_beds', 0),
        f"{summary.get('occupancy_pct', 0)}%",
        f"{target_occ}%",
        "Tercapai" if summary.get('target_reached') else "Belum Tercapai",
    ]
    for c_idx, val in enumerate(tot_vals, 1):
        c = ws1.cell(row=cur_row, column=c_idx, value=val)
        c.font = font_summary
        c.fill = summary_fill
        c.border = sum_border
        align_h = bldg_headers[c_idx - 1][2]
        c.alignment = Alignment(horizontal=align_h, vertical="center")
    cur_row += 2

    # Bagian C: Rekapitulasi Okupansi per Tipe Kamar
    ws1.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=num_cols_s1)
    c_sec_c = ws1.cell(row=cur_row, column=1, value="C. REKAPITULASI OKUPANSI PER TIPE KAMAR")
    c_sec_c.font = font_section
    c_sec_c.fill = sub_navy_fill
    c_sec_c.alignment = Alignment(horizontal="left", vertical="center")
    ws1.row_dimensions[cur_row].height = 22
    cur_row += 1

    rtype_headers = [
        ("NO", "center"),
        ("TIPE KAMAR", "left"),
        ("JML KAMAR", "center"),
        ("JML BED", "center"),
        ("KAPASITAS BED-MALAM", "center"),
        ("TERISI BED-MALAM", "center"),
        ("RATA-RATA BED/HARI", "center"),
        ("OKUPANSI (%)", "center"),
    ]
    ws1.row_dimensions[cur_row].height = 26
    for idx, (label, _) in enumerate(rtype_headers, 1):
        c = ws1.cell(row=cur_row, column=idx, value=label)
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = hdr_border
    cur_row += 1

    for idx, rt in enumerate(rtype_rows, 1):
        ws1.row_dimensions[cur_row].height = 21
        row_fill = alt_fill if idx % 2 == 0 else white_fill
        vals = [
            idx,
            _safe_text(rt.get('room_type', '-')),
            rt.get('total_rooms', 0),
            rt.get('total_beds', 0),
            rt.get('capacity_bed_nights', 0),
            rt.get('occupied_bed_nights', 0),
            rt.get('avg_occupied_beds', 0),
            f"{rt.get('occupancy_pct', 0)}%",
        ]
        for c_idx, val in enumerate(vals, 1):
            c = ws1.cell(row=cur_row, column=c_idx, value=val)
            c.border = cell_border
            c.fill = row_fill
            c.font = font_cell_bold if c_idx in (2, 8) else font_cell
            c.alignment = Alignment(horizontal=rtype_headers[c_idx - 1][1], vertical="center")
        cur_row += 1

    _setup_sheet_page(ws1)

    # =========================================================================
    # SHEET 2: OKUPANSI HARIAN
    # =========================================================================
    ws2 = wb.create_sheet(title="Okupansi Harian")
    daily_headers = [
        ("NO", 6, "center"),
        ("TANGGAL", 14, "center"),
        ("HARI", 12, "center"),
        ("BED TERISI", 12, "center"),
        ("BED TERSEDIA", 13, "center"),
        ("TOTAL BED", 11, "center"),
        ("KAMAR TERISI", 13, "center"),
        ("TOTAL KAMAR", 13, "center"),
        ("OKUPANSI (%)", 14, "center"),
        ("EXECUTIVE (%)", 14, "center"),
        ("STANDARD (%)", 14, "center"),
        ("STATUS TARGET", 16, "center"),
    ]
    num_cols_s2 = len(daily_headers)

    ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols_s2)
    c_t2 = ws2.cell(row=1, column=1, value="TREN OKUPANSI HARIAN ASRAMA BP3 CURUG")
    c_t2.font = font_title
    c_t2.alignment = Alignment(horizontal="center", vertical="center")
    ws2.row_dimensions[1].height = 28

    ws2.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols_s2)
    c_s2 = ws2.cell(row=2, column=1, value=subtitle_text)
    c_s2.font = font_sub
    c_s2.alignment = Alignment(horizontal="center", vertical="center")
    ws2.row_dimensions[2].height = 20

    ws2.row_dimensions[4].height = 28
    for idx, (label, width, _) in enumerate(daily_headers, 1):
        c = ws2.cell(row=4, column=idx, value=label)
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = hdr_border
        ws2.column_dimensions[get_column_letter(idx)].width = width

    r_idx = 5
    for idx, d in enumerate(daily_rows, 1):
        ws2.row_dimensions[r_idx].height = 21
        row_fill = alt_fill if idx % 2 == 0 else white_fill
        reached = bool(d.get('target_reached'))
        vals = [
            idx,
            d.get('date_display', '-'),
            d.get('day_name', '-'),
            d.get('occupied_beds', 0),
            d.get('available_beds', 0),
            d.get('total_beds', 0),
            d.get('occupied_rooms', 0),
            d.get('total_rooms', 0),
            f"{d.get('occupancy_pct', 0)}%",
            f"{d.get('exec_occupancy_pct', 0)}%",
            f"{d.get('std_occupancy_pct', 0)}%",
            "Tercapai" if reached else "Belum Tercapai",
        ]
        for c_idx, val in enumerate(vals, 1):
            c = ws2.cell(row=r_idx, column=c_idx, value=val)
            c.border = cell_border
            c.alignment = Alignment(horizontal=daily_headers[c_idx - 1][2], vertical="center")
            if c_idx == 12:
                c.fill = ok_fill if reached else warn_fill
                c.font = font_ok if reached else font_warn
            elif c_idx in (2, 9):
                c.fill = row_fill
                c.font = font_cell_bold
            else:
                c.fill = row_fill
                c.font = font_cell
        r_idx += 1

    # Baris Ringkasan Harian
    ws2.row_dimensions[r_idx].height = 24
    avg_exec_pct = rtype_rows[0]['occupancy_pct'] if len(rtype_rows) > 0 else 0
    avg_std_pct = rtype_rows[1]['occupancy_pct'] if len(rtype_rows) > 1 else 0
    avg_daily_vals = [
        "",
        "RATA-RATA / TOTAL",
        f"{len(daily_rows)} Hari",
        summary.get('avg_occupied_beds', 0),
        max(0, round(summary.get('total_beds', 0) - float(summary.get('avg_occupied_beds', 0) or 0), 1)),
        summary.get('total_beds', 0),
        summary.get('avg_occupied_rooms', 0),
        summary.get('total_rooms', 0),
        f"{summary.get('occupancy_pct', 0)}%",
        f"{avg_exec_pct}%",
        f"{avg_std_pct}%",
        "Tercapai" if summary.get('target_reached') else "Belum Tercapai",
    ]
    for c_idx, val in enumerate(avg_daily_vals, 1):
        c = ws2.cell(row=r_idx, column=c_idx, value=val)
        c.font = font_summary
        c.fill = summary_fill
        c.border = sum_border
        c.alignment = Alignment(horizontal="center", vertical="center")

    _setup_sheet_page(ws2, print_title_rows='1:4')

    # =========================================================================
    # SHEET 3: DETAIL PENGHUNI PADA PERIODE FILTER
    # =========================================================================
    ws3 = wb.create_sheet(title="Detail Penghuni")
    detail_headers = [
        ("NO", 6, "center"),
        ("KODE", 15, "center"),
        ("NAMA PENGHUNI", 24, "left"),
        ("INSTANSI / UNIT KERJA", 22, "left"),
        ("NAMA DIKLAT / KEGIATAN", 22, "left"),
        ("GEDUNG", 14, "center"),
        ("KAMAR & BED", 18, "center"),
        ("TIPE KAMAR", 12, "center"),
        ("CHECK-IN", 13, "center"),
        ("CHECK-OUT", 13, "center"),
        ("MALAM (PERIODE)", 15, "center"),
        ("STATUS", 18, "center"),
    ]
    num_cols_s3 = len(detail_headers)

    ws3.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols_s3)
    c_t3 = ws3.cell(row=1, column=1, value="DAFTAR DETAIL PENGHUNI ASRAMA PERIODE FILTER")
    c_t3.font = font_title
    c_t3.alignment = Alignment(horizontal="center", vertical="center")
    ws3.row_dimensions[1].height = 28

    ws3.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols_s3)
    c_s3 = ws3.cell(row=2, column=1, value=subtitle_text)
    c_s3.font = font_sub
    c_s3.alignment = Alignment(horizontal="center", vertical="center")
    ws3.row_dimensions[2].height = 20

    ws3.row_dimensions[4].height = 28
    for idx, (label, width, _) in enumerate(detail_headers, 1):
        c = ws3.cell(row=4, column=idx, value=label)
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = hdr_border
        ws3.column_dimensions[get_column_letter(idx)].width = width

    r_idx = 5
    total_detail_nights = 0
    if detail_rows:
        for idx, item in enumerate(detail_rows, 1):
            ws3.row_dimensions[r_idx].height = 22
            row_fill = alt_fill if idx % 2 == 0 else white_fill
            nights_p = int(item.get('nights_in_period', 0) or 0)
            total_detail_nights += nights_p
            vals = [
                idx,
                _safe_text(item.get('code', '-')),
                _safe_text(item.get('guest_name', '-')),
                _safe_text(item.get('institution', '-')),
                _safe_text(item.get('training_name', '-')),
                _safe_text(item.get('building', '-')),
                _safe_text(item.get('room_bed', '-')),
                _safe_text(item.get('room_type', '-')),
                _safe_text(item.get('check_in', '-')),
                _safe_text(item.get('check_out', '-')),
                nights_p,
                _safe_text(item.get('status', '-')),
            ]
            for c_idx, val in enumerate(vals, 1):
                c = ws3.cell(row=r_idx, column=c_idx, value=val)
                c.border = cell_border
                c.fill = row_fill
                c.font = font_cell_bold if c_idx == 3 else font_cell
                c.alignment = Alignment(horizontal=detail_headers[c_idx - 1][2], vertical="center", wrap_text=True)
            r_idx += 1

        ws3.row_dimensions[r_idx].height = 24
        ws3.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=10)
        for c_i in range(1, num_cols_s3 + 1):
            cell_sum = ws3.cell(row=r_idx, column=c_i)
            cell_sum.font = font_summary
            cell_sum.fill = summary_fill
            cell_sum.border = sum_border
        c_lbl = ws3.cell(row=r_idx, column=1, value=f"TOTAL DATA HUNIAN: {len(detail_rows)} DATA")
        c_lbl.alignment = Alignment(horizontal="right", vertical="center")
        c_tot_n = ws3.cell(row=r_idx, column=11, value=total_detail_nights)
        c_tot_n.alignment = Alignment(horizontal="center", vertical="center")
        c_unit = ws3.cell(row=r_idx, column=12, value="Bed-Malam")
        c_unit.alignment = Alignment(horizontal="center", vertical="center")
    else:
        ws3.merge_cells(start_row=r_idx, start_column=1, end_row=r_idx, end_column=num_cols_s3)
        c_empty = ws3.cell(row=r_idx, column=1, value="Tidak ada data penghuni pada periode dan filter yang dipilih.")
        c_empty.font = font_sub
        c_empty.alignment = Alignment(horizontal="center", vertical="center")
        ws3.row_dimensions[r_idx].height = 26

    _setup_sheet_page(ws3, print_title_rows='1:4')

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_occupancy_pdf(report_data):
    """
    Menghasilkan dokumen PDF (A4 Landscape) Laporan Analytics Okupansi Asrama:
    - Header resmi Navy SADEWA (#1E3A8A)
    - Ringkasan KPI Okupansi periode filter
    - Tabel Rekapitulasi Okupansi per Gedung & per Tipe Kamar
    - Tabel Tren Okupansi Harian sesuai periode filter
    - Lampiran Daftar Detail Penghuni pada periode filter
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=20,
        bottomMargin=1.3 * cm,
    )
    styles = getSampleStyleSheet()
    available_width = 801.0  # A4 landscape (~842pt) - 40pt margins

    style_title = ParagraphStyle(
        'OccPdfTitle',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=14,
        leading=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'OccPdfSub',
        parent=styles['Normal'],
        fontName=PDF_FONT_OBLIQUE,
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=10,
    )
    style_sec = ParagraphStyle(
        'OccPdfSec',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=10.5,
        leading=14,
        alignment=TA_LEFT,
        textColor=colors.HexColor('#1E3A8A'),
        spaceBefore=8,
        spaceAfter=4,
    )
    style_th = ParagraphStyle(
        'OccPdfTH',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_td_c = ParagraphStyle(
        'OccPdfTDC',
        parent=styles['Normal'],
        fontName=PDF_FONT_REGULAR,
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_td_l = ParagraphStyle(
        'OccPdfTDL',
        parent=styles['Normal'],
        fontName=PDF_FONT_REGULAR,
        fontSize=8.5,
        leading=11,
        alignment=TA_LEFT,
        textColor=colors.HexColor('#0F172A'),
    )
    style_td_b_c = ParagraphStyle(
        'OccPdfTDBC',
        parent=style_td_c,
        fontName=PDF_FONT_BOLD,
    )
    style_td_b_l = ParagraphStyle(
        'OccPdfTDBL',
        parent=style_td_l,
        fontName=PDF_FONT_BOLD,
    )
    style_sum = ParagraphStyle(
        'OccPdfSum',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_ok = ParagraphStyle(
        'OccPdfOk',
        parent=style_td_b_c,
        textColor=colors.HexColor('#166534'),
    )
    style_warn = ParagraphStyle(
        'OccPdfWarn',
        parent=style_td_b_c,
        textColor=colors.HexColor('#9F1239'),
    )

    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')
    period_label = _safe_xml(report_data.get('period_label', '-'))
    bldg_label = _safe_xml(report_data.get('building_name', 'Semua Gedung'))
    rtype_label = _safe_xml(report_data.get('room_type', 'Semua Tipe'))
    target_occ = report_data.get('target_occupancy', 80)
    summary = report_data.get('summary', {})
    bldg_rows = report_data.get('building_occupancy', [])
    rtype_rows = report_data.get('room_type_occupancy', [])
    daily_rows = report_data.get('daily_trend', [])
    detail_rows = report_data.get('details', [])

    story = [
        Paragraph("LAPORAN ANALYTICS OKUPANSI ASRAMA BP3 CURUG", style_title),
        Paragraph(
            f"Periode: <b>{period_label}</b> &bull; Gedung: <b>{bldg_label}</b> &bull; "
            f"Tipe Kamar: <b>{rtype_label}</b> &bull; Target Okupansi: <b>{target_occ}%</b> &bull; "
            f"Dicetak: {now_str} WIB",
            style_sub,
        ),
    ]

    # KPI Summary Cards (4 kolom)
    peak_day = summary.get('peak_day') or {}
    min_day = summary.get('min_day') or {}
    occ_reached = bool(summary.get('target_reached'))
    status_color = '#166534' if occ_reached else '#9F1239'
    status_lbl = 'Tercapai' if occ_reached else 'Belum Tercapai'

    kpi_style_lbl = ParagraphStyle('KpiLbl', parent=styles['Normal'], fontName=PDF_FONT_BOLD, fontSize=7.5, leading=10, alignment=TA_CENTER, textColor=colors.HexColor('#64748B'))
    kpi_style_val = ParagraphStyle('KpiVal', parent=styles['Normal'], fontName=PDF_FONT_BOLD, fontSize=13, leading=16, alignment=TA_CENTER, textColor=colors.HexColor('#1E3A8A'))
    kpi_style_sub = ParagraphStyle('KpiSub', parent=styles['Normal'], fontName=PDF_FONT_REGULAR, fontSize=7.5, leading=10, alignment=TA_CENTER, textColor=colors.HexColor('#475569'))

    kpi_data = [[
        [
            Paragraph("OKUPANSI BED RATA-RATA", kpi_style_lbl),
            Paragraph(f"{summary.get('occupancy_pct', 0)}%", kpi_style_val),
            Paragraph(f"Target {target_occ}% (<font color='{status_color}'><b>{status_lbl}</b></font>)", kpi_style_sub),
        ],
        [
            Paragraph("BED-MALAM TERISI / KAPASITAS", kpi_style_lbl),
            Paragraph(f"{_fmt_int(summary.get('occupied_bed_nights', 0))} / {_fmt_int(summary.get('capacity_bed_nights', 0))}", kpi_style_val),
            Paragraph(f"Rata-rata {_fmt_num(summary.get('avg_occupied_beds', 0))} bed/hari ({_fmt_int(summary.get('total_beds', 0))} bed)", kpi_style_sub),
        ],
        [
            Paragraph("OKUPANSI TERTINGGI / TERENDAH", kpi_style_lbl),
            Paragraph(f"{peak_day.get('occupancy_pct', 0)}% / {min_day.get('occupancy_pct', 0)}%", kpi_style_val),
            Paragraph(
                f"Peak: {_safe_xml(peak_day.get('date_display', '-'))} &bull; Min: {_safe_xml(min_day.get('date_display', '-'))}",
                kpi_style_sub,
            ),
        ],
        [
            Paragraph("TOTAL DATA HUNIAN (PERIODE)", kpi_style_lbl),
            Paragraph(f"{_fmt_int(summary.get('total_stays', 0))} Data", kpi_style_val),
            Paragraph(f"{_fmt_int(summary.get('total_rooms', 0))} Kamar &bull; {report_data.get('num_days', 1)} Hari Periode", kpi_style_sub),
        ],
    ]]
    kpi_table = Table(kpi_data, colWidths=[available_width / 4.0] * 4)
    kpi_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.75, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.75, colors.HexColor('#CBD5E1')),
        ('TOPPADDING', (0, 0), (-1, -1), 7),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 7),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    story.append(kpi_table)
    story.append(Spacer(1, 6))

    # 1. Tabel Okupansi per Gedung
    story.append(Paragraph("1. Rekapitulasi Okupansi per Gedung", style_sec))
    bldg_cols = [
        ("NO", 5), ("NAMA GEDUNG", 16), ("TIPE KAMAR", 10), ("KAMAR", 7), ("BED", 7),
        ("KAP. BED-MLM", 11), ("TERISI BED-MLM", 11), ("RATA2 BED/HR", 10),
        ("OKUPANSI", 9), ("TARGET", 7), ("STATUS TARGET", 12),
    ]
    bldg_widths = [(w / sum(x[1] for x in bldg_cols)) * available_width for _, w in bldg_cols]
    bldg_tbl_data = [[Paragraph(lbl, style_th) for lbl, _ in bldg_cols]]

    for idx, b in enumerate(bldg_rows, 1):
        reached = bool(b.get('target_reached'))
        bldg_tbl_data.append([
            Paragraph(str(idx), style_td_c),
            Paragraph(_safe_xml(b.get('building', '-')), style_td_b_l),
            Paragraph(_safe_xml(b.get('room_type', '-')), style_td_c),
            Paragraph(_fmt_int(b.get('total_rooms', 0)), style_td_c),
            Paragraph(_fmt_int(b.get('total_beds', 0)), style_td_c),
            Paragraph(_fmt_int(b.get('capacity_bed_nights', 0)), style_td_c),
            Paragraph(_fmt_int(b.get('occupied_bed_nights', 0)), style_td_c),
            Paragraph(_fmt_num(b.get('avg_occupied_beds', 0)), style_td_c),
            Paragraph(f"{b.get('occupancy_pct', 0)}%", style_td_b_c),
            Paragraph(f"{target_occ}%", style_td_c),
            Paragraph("Tercapai" if reached else "Belum Tercapai", style_ok if reached else style_warn),
        ])

    # Baris Total Gedung
    bldg_tbl_data.append([
        Paragraph("", style_sum),
        Paragraph("TOTAL / RATA-RATA", style_sum),
        Paragraph("-", style_sum),
        Paragraph(_fmt_int(summary.get('total_rooms', 0)), style_sum),
        Paragraph(_fmt_int(summary.get('total_beds', 0)), style_sum),
        Paragraph(_fmt_int(summary.get('capacity_bed_nights', 0)), style_sum),
        Paragraph(_fmt_int(summary.get('occupied_bed_nights', 0)), style_sum),
        Paragraph(_fmt_num(summary.get('avg_occupied_beds', 0)), style_sum),
        Paragraph(f"{summary.get('occupancy_pct', 0)}%", style_sum),
        Paragraph(f"{target_occ}%", style_sum),
        Paragraph(status_lbl, style_sum),
    ])

    bldg_style_cmds = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#0F172A')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]
    for r_i in range(1, len(bldg_tbl_data) - 1):
        if r_i % 2 == 0:
            bldg_style_cmds.append(('BACKGROUND', (0, r_i), (-1, r_i), colors.HexColor('#F1F5F9')))
        b_item = bldg_rows[r_i - 1]
        bg_status = '#DCFCE7' if b_item.get('target_reached') else '#FFE4E6'
        bldg_style_cmds.append(('BACKGROUND', (10, r_i), (10, r_i), colors.HexColor(bg_status)))

    t_bldg = Table(bldg_tbl_data, colWidths=bldg_widths, repeatRows=1)
    t_bldg.setStyle(TableStyle(bldg_style_cmds))
    story.append(t_bldg)

    # 2. Tabel Okupansi per Tipe Kamar
    story.append(Paragraph("2. Rekapitulasi Okupansi per Tipe Kamar", style_sec))
    rt_cols = [
        ("NO", 6), ("TIPE KAMAR", 18), ("JML KAMAR", 12), ("JML BED", 12),
        ("KAPASITAS BED-MALAM", 15), ("TERISI BED-MALAM", 15), ("RATA-RATA BED/HARI", 12), ("OKUPANSI (%)", 10),
    ]
    rt_widths = [(w / sum(x[1] for x in rt_cols)) * available_width for _, w in rt_cols]
    rt_tbl_data = [[Paragraph(lbl, style_th) for lbl, _ in rt_cols]]
    for idx, rt in enumerate(rtype_rows, 1):
        rt_tbl_data.append([
            Paragraph(str(idx), style_td_c),
            Paragraph(_safe_xml(rt.get('room_type', '-')), style_td_b_l),
            Paragraph(_fmt_int(rt.get('total_rooms', 0)), style_td_c),
            Paragraph(_fmt_int(rt.get('total_beds', 0)), style_td_c),
            Paragraph(_fmt_int(rt.get('capacity_bed_nights', 0)), style_td_c),
            Paragraph(_fmt_int(rt.get('occupied_bed_nights', 0)), style_td_c),
            Paragraph(_fmt_num(rt.get('avg_occupied_beds', 0)), style_td_c),
            Paragraph(f"{rt.get('occupancy_pct', 0)}%", style_td_b_c),
        ])
    t_rt = Table(rt_tbl_data, colWidths=rt_widths, repeatRows=1)
    rt_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 4.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4.5),
    ]
    for r_i in range(1, len(rt_tbl_data)):
        if r_i % 2 == 0:
            rt_style.append(('BACKGROUND', (0, r_i), (-1, r_i), colors.HexColor('#F1F5F9')))
    t_rt.setStyle(TableStyle(rt_style))
    story.append(t_rt)

    # 3. Tabel Tren Okupansi Harian
    story.append(Paragraph(f"3. Tren Okupansi Harian ({len(daily_rows)} Hari)", style_sec))
    d_cols = [
        ("NO", 5), ("TANGGAL", 10), ("HARI", 9), ("BED TERISI", 9), ("BED TERSEDIA", 9),
        ("TOTAL BED", 8), ("KMR TERISI", 9), ("TOTAL KMR", 8), ("OKUPANSI", 9),
        ("EXEC (%)", 8), ("STD (%)", 8), ("STATUS", 11),
    ]
    d_widths = [(w / sum(x[1] for x in d_cols)) * available_width for _, w in d_cols]
    d_tbl_data = [[Paragraph(lbl, style_th) for lbl, _ in d_cols]]
    for idx, d in enumerate(daily_rows, 1):
        reached = bool(d.get('target_reached'))
        d_tbl_data.append([
            Paragraph(str(idx), style_td_c),
            Paragraph(_safe_xml(d.get('date_display', '-')), style_td_b_c),
            Paragraph(_safe_xml(d.get('day_name', '-')), style_td_c),
            Paragraph(_fmt_int(d.get('occupied_beds', 0)), style_td_c),
            Paragraph(_fmt_int(d.get('available_beds', 0)), style_td_c),
            Paragraph(_fmt_int(d.get('total_beds', 0)), style_td_c),
            Paragraph(_fmt_int(d.get('occupied_rooms', 0)), style_td_c),
            Paragraph(_fmt_int(d.get('total_rooms', 0)), style_td_c),
            Paragraph(f"{d.get('occupancy_pct', 0)}%", style_td_b_c),
            Paragraph(f"{d.get('exec_occupancy_pct', 0)}%", style_td_c),
            Paragraph(f"{d.get('std_occupancy_pct', 0)}%", style_td_c),
            Paragraph("Tercapai" if reached else "Belum Tercapai", style_ok if reached else style_warn),
        ])

    d_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
    ]
    for r_i in range(1, len(d_tbl_data)):
        if r_i % 2 == 0:
            d_style.append(('BACKGROUND', (0, r_i), (-1, r_i), colors.HexColor('#F1F5F9')))
        d_item = daily_rows[r_i - 1]
        bg_status = '#DCFCE7' if d_item.get('target_reached') else '#FFE4E6'
        d_style.append(('BACKGROUND', (11, r_i), (11, r_i), colors.HexColor(bg_status)))

    t_daily = Table(d_tbl_data, colWidths=d_widths, repeatRows=1)
    t_daily.setStyle(TableStyle(d_style))
    story.append(t_daily)

    # 4. Lampiran Detail Penghuni pada Periode Filter
    story.append(PageBreak())
    story.append(Paragraph(f"4. Daftar Detail Penghuni pada Periode Filter ({len(detail_rows)} Data)", style_sec))

    if detail_rows:
        det_cols = [
            ("NO", 4), ("KODE", 9), ("NAMA PENGHUNI", 16), ("INSTANSI / UNIT KERJA", 14),
            ("NAMA DIKLAT / KEGIATAN", 14), ("KAMAR & BED", 12), ("TIPE", 7),
            ("CHECK-IN", 8), ("CHECK-OUT", 8), ("MLM", 5), ("STATUS", 10),
        ]
        det_widths = [(w / sum(x[1] for x in det_cols)) * available_width for _, w in det_cols]

        style_det_th = ParagraphStyle('DetTH', parent=style_th, fontSize=7.5, leading=10)
        style_det_c = ParagraphStyle('DetC', parent=style_td_c, fontSize=7.5, leading=10)
        style_det_l = ParagraphStyle('DetL', parent=style_td_l, fontSize=7.5, leading=10)
        style_det_bl = ParagraphStyle('DetBL', parent=style_td_b_l, fontSize=7.5, leading=10)

        det_tbl_data = [[Paragraph(lbl, style_det_th) for lbl, _ in det_cols]]
        total_nights_det = 0
        for idx, item in enumerate(detail_rows, 1):
            n_p = int(item.get('nights_in_period', 0) or 0)
            total_nights_det += n_p
            det_tbl_data.append([
                Paragraph(str(idx), style_det_c),
                Paragraph(_safe_xml(item.get('code', '-')), style_det_c),
                Paragraph(_safe_xml(item.get('guest_name', '-')), style_det_bl),
                Paragraph(_safe_xml(item.get('institution', '-')), style_det_l),
                Paragraph(_safe_xml(item.get('training_name', '-')), style_det_l),
                Paragraph(_safe_xml(item.get('room_bed', '-')), style_det_c),
                Paragraph(_safe_xml(item.get('room_type', '-')), style_det_c),
                Paragraph(_safe_xml(item.get('check_in', '-')), style_det_c),
                Paragraph(_safe_xml(item.get('check_out', '-')), style_det_c),
                Paragraph(str(n_p), style_det_c),
                Paragraph(_safe_xml(item.get('status', '-')), style_det_c),
            ])

        det_tbl_data.append([
            Paragraph(f"TOTAL: {len(detail_rows)} DATA HUNIAN", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph("", style_sum),
            Paragraph(_fmt_int(total_nights_det), style_sum),
            Paragraph("Bed-Malam", style_sum),
        ])

        det_style = [
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#0F172A')),
            ('SPAN', (0, -1), (8, -1)),
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 4),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
            ('LEFTPADDING', (0, 0), (-1, -1), 3),
            ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ]
        for r_i in range(1, len(det_tbl_data) - 1):
            if r_i % 2 == 0:
                det_style.append(('BACKGROUND', (0, r_i), (-1, r_i), colors.HexColor('#F1F5F9')))

        t_det = Table(det_tbl_data, colWidths=det_widths, repeatRows=1)
        t_det.setStyle(TableStyle(det_style))
        story.append(t_det)
    else:
        story.append(Paragraph("Tidak ada data penghuni pada periode dan filter yang dipilih.", style_sub))

    doc.build(story, canvasmaker=OccupancyNumberedCanvas)
    return buf.getvalue()
