import io
import os
import re
from datetime import datetime
from django.conf import settings
from django.utils import timezone
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.drawing.image import Image as XLImage

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, Image as RLImage
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.pdfgen import canvas

MONTHS_ID = ['', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']


class RepairFooterNumberedCanvas(canvas.Canvas):
    """Canvas kustom untuk mencantumkan catatan kaki otomatis di bagian footer halaman dan nomor halaman."""
    footer_text = ""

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
            self.draw_page_footer(num_pages)
            super().showPage()
        super().save()

    def draw_page_footer(self, page_count):
        self.saveState()
        self.setFont("Helvetica-Oblique", 7.5)
        self.setFillColor(colors.HexColor('#64748B'))
        page_w = landscape(A4)[0]
        # Sebelah Kiri: Dicetak otomatis dari Sistem Administrasi dan Sewa Asrama (SADEWA) BP3 Curug pada {now_str}
        text = self.footer_text or "Dicetak otomatis dari Sistem Administrasi dan Sewa Asrama (SADEWA) BP3 Curug"
        self.drawString(20, 12, text)
        # Sebelah Kanan: Nomor Halaman
        self.drawRightString(page_w - 20, 12, f"Halaman {self._pageNumber} dari {page_count}")
        self.restoreState()


def clean_filename(name):
    """Membersihkan karakter khusus pada nama file."""
    cleaned = re.sub(r'[\\/*?:"<>|]', '_', name or 'Laporan_Perbaikan')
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


def prepare_damage_report_dict(report):
    """
    Mengubah objek DamageReport menjadi dictionary yang siap digunakan untuk Export Excel & PDF.
    """
    reporter = report.reporter
    rep_name = report.reporter_name or (reporter.full_name or reporter.username if reporter else 'Pelapor')
    rep_user = f"@{reporter.username}" if reporter else '-'

    officer = report.repair_officer
    off_name = report.repair_officer_name or (officer.full_name or officer.username if officer else '-')
    off_user = f"@{officer.username}" if officer else '-'

    if report.room:
        location_str = f"Kamar {report.room.key}"
    else:
        location_str = report.other_area or 'Area Umum'

    reported_at_str = timezone.localtime(report.reported_at).strftime('%d/%m/%Y %H:%M WIB') if report.reported_at else '-'
    completed_at_str = timezone.localtime(report.completed_at).strftime('%d/%m/%Y %H:%M WIB') if report.completed_at else '-'

    progress_display_map = {
        'menunggu': 'Menunggu Penanganan',
        'on_process': 'Sedang Dikerjakan',
        'selesai': 'Selesai Diperbaiki',
    }
    progress_str = progress_display_map.get(report.progress, report.get_progress_display())

    return {
        'id': report.id,
        'code': report.code or f"DMG-{report.id}",
        'location': location_str,
        'description': report.description or '-',
        'reporter_name': rep_name,
        'reporter_username': rep_user,
        'reported_at': reported_at_str,
        'progress': report.progress,
        'progress_display': progress_str,
        'repair_officer_name': off_name if report.progress == 'selesai' else '-',
        'repair_officer_username': off_user if report.progress == 'selesai' else '-',
        'completed_at': completed_at_str if report.progress == 'selesai' else '-',
        'action_taken': report.action_taken or ('Menunggu tindakan perbaikan' if report.progress != 'selesai' else '-'),
    }


def generate_repair_excel(damages_data, meta_info=None):
    """
    Menghasilkan file Excel (.xlsx) untuk Daftar Antrean & Laporan Status Perbaikan.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Status Perbaikan"
    ws.views.sheetView[0].showGridLines = True

    # Definisi Kolom: (key, Header Label, Default Width, Alignment)
    cols_def = [
        ('no', 'No', 6, 'center'),
        ('code', 'Kode Laporan', 16, 'center'),
        ('reported_at', 'Waktu Lapor', 18, 'center'),
        ('location', 'Lokasi Kerusakan', 20, 'left'),
        ('description', 'Uraian Kerusakan', 35, 'left'),
        ('reporter', 'Pelapor', 20, 'left'),
        ('progress', 'Status Penanganan', 20, 'center'),
        ('repair_officer', 'Petugas Perbaikan', 20, 'left'),
        ('completed_at', 'Waktu Selesai', 18, 'center'),
        ('action_taken', 'Tindakan / Solusi Perbaikan', 35, 'left'),
    ]

    num_cols = len(cols_def)

    # Styles
    font_title = Font(name="Calibri", size=15, bold=True, color="003366")
    font_sub = Font(name="Calibri", size=10, italic=True, color="555555")
    font_meta = Font(name="Calibri", size=9, bold=True, color="333333")
    font_header = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=9, color="000000")
    font_cell_bold = Font(name="Calibri", size=9, bold=True, color="000000")

    header_fill = PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid") # Teal / Institusi
    alt_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")

    thin_border_side = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=thin_border_side, right=thin_border_side, top=thin_border_side, bottom=thin_border_side)

    meta = meta_info or {}
    status_filter_info = meta.get('status_filter', 'Semua Status')
    date_filter_info = meta.get('date_filter', 'Semua Periode')
    reporter_name = meta.get('reporter_name', 'Pembuat Laporan')
    total_data = len(damages_data)
    now_local = timezone.localtime()
    now_str = now_local.strftime('%d/%m/%Y %H:%M WIB')
    date_id_str = f"{now_local.day} {MONTHS_ID[now_local.month]} {now_local.year}"

    # 1. Judul Dokumen
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    cell_t = ws.cell(row=1, column=1, value="DAFTAR ANTREAN & LAPORAN STATUS PERBAIKAN FASILITAS ASRAMA")
    cell_t.font = font_title
    cell_t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    # 2. Sub-judul Instansi
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    cell_s = ws.cell(row=2, column=1, value="BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)")
    cell_s.font = font_sub
    cell_s.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # 3. Keterangan Meta / Filter
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=num_cols)
    meta_text = f"Periode: {date_filter_info}  |  Filter Status: {status_filter_info}  |  Total: {total_data} Laporan  |  Dicetak: {now_str}"
    cell_m = ws.cell(row=3, column=1, value=meta_text)
    cell_m.font = font_meta
    cell_m.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 20

    ws.row_dimensions[4].height = 8

    # 4. Table Header (Baris 5)
    header_row_idx = 5
    ws.row_dimensions[header_row_idx].height = 26
    for col_idx, (col_key, label, default_w, align_type) in enumerate(cols_def, 1):
        c = ws.cell(row=header_row_idx, column=col_idx, value=label)
        c.font = font_header
        c.fill = header_fill
        c.border = cell_border
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        col_letter = get_column_letter(col_idx)
        ws.column_dimensions[col_letter].width = default_w

    # 5. Data Rows (Mulai Baris 6)
    start_data_row = 6
    for idx, d in enumerate(damages_data, 1):
        r_idx = start_data_row + idx - 1
        ws.row_dimensions[r_idx].height = 24
        row_fill = alt_fill if (idx % 2 == 0) else white_fill

        for c_idx, (col_key, _, _, align_type) in enumerate(cols_def, 1):
            cell_f = font_cell
            val = ""

            if col_key == 'no':
                val = idx
            elif col_key == 'code':
                val = d.get('code', '-')
                cell_f = font_cell_bold
            elif col_key == 'reported_at':
                val = d.get('reported_at', '-')
            elif col_key == 'location':
                val = d.get('location', '-')
                cell_f = font_cell_bold
            elif col_key == 'description':
                val = d.get('description', '-')
            elif col_key == 'reporter':
                val = d.get('reporter_name', '-')
            elif col_key == 'progress':
                val = d.get('progress_display', '-')
                cell_f = font_cell_bold
            elif col_key == 'repair_officer':
                val = d.get('repair_officer_name', '-')
            elif col_key == 'completed_at':
                val = d.get('completed_at', '-')
            elif col_key == 'action_taken':
                val = d.get('action_taken', '-')

            c = ws.cell(row=r_idx, column=c_idx, value=val)
            c.font = cell_f
            c.fill = row_fill
            c.border = cell_border

            align_h = align_type
            align_v = "center"
            wrap = col_key in ('description', 'action_taken')
            c.alignment = Alignment(horizontal=align_h, vertical=align_v, wrap_text=wrap)

    # 6. Baris Ringkasan Footer
    footer_row_idx = start_data_row + len(damages_data)
    ws.merge_cells(start_row=footer_row_idx, start_column=1, end_row=footer_row_idx, end_column=num_cols)
    c_foot = ws.cell(row=footer_row_idx, column=1, value=f"Total: {total_data} Laporan Perbaikan Terdata di SADEWA")
    c_foot.font = font_meta
    c_foot.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[footer_row_idx].height = 22

    # 7. Blok Tanda Tangan Pengesahan di Bawah Tabel
    #    Sebelah Kiri  : Mengetahui, Kepala Unit Asrama (ADE SUGANDI) + TTD
    #    Sebelah Kanan : Curug, Tanggal & Pembuat Laporan
    sign_start_row = footer_row_idx + 2
    ws.row_dimensions[sign_start_row].height = 18
    ws.row_dimensions[sign_start_row + 1].height = 18

    left_col = 2
    right_col = num_cols - 2 if num_cols >= 5 else num_cols

    # Sebelah Kiri: Mengetahui Kepala Unit Asrama
    ws.cell(row=sign_start_row, column=left_col, value="Mengetahui,").font = font_cell
    ws.cell(row=sign_start_row + 1, column=left_col, value="Kepala Unit Asrama,").font = font_cell_bold

    # Sebelah Kanan: Pembuat Laporan
    ws.cell(row=sign_start_row, column=right_col, value=f"Curug, {date_id_str}").font = font_cell
    ws.cell(row=sign_start_row + 1, column=right_col, value="Pembuat Laporan,").font = font_cell_bold

    # Sisipkan Gambar TTD Ade Sugandi
    kanit_path = get_kanit_signature_path()
    if kanit_path:
        try:
            xl_img = XLImage(kanit_path)
            xl_img.width = 110
            xl_img.height = 55
            ws.add_image(xl_img, f"{get_column_letter(left_col)}{sign_start_row + 2}")
        except Exception:
            pass

    # Nama Penandatangan
    sign_name_row = sign_start_row + 6
    font_sign_name = Font(name="Calibri", size=10, bold=True, underline="single", color="0F172A")

    cell_kanit = ws.cell(row=sign_name_row, column=left_col, value="ADE SUGANDI")
    cell_kanit.font = font_sign_name

    cell_reporter = ws.cell(row=sign_name_row, column=right_col, value=reporter_name)
    cell_reporter.font = font_sign_name

    # 8. Catatan Kaki Otomatis di Bagian Footer
    footer_print_row = sign_name_row + 2
    ws.merge_cells(start_row=footer_print_row, start_column=1, end_row=footer_print_row, end_column=num_cols)
    c_print_note = ws.cell(row=footer_print_row, column=1, value=f"Dicetak otomatis dari Sistem Administrasi dan Sewa Asrama (SADEWA) BP3 Curug pada {now_str}")
    c_print_note.font = font_sub
    c_print_note.alignment = Alignment(horizontal="left", vertical="center")

    try:
        ws.oddFooter.left.text = f"Dicetak otomatis dari Sistem Administrasi dan Sewa Asrama (SADEWA) BP3 Curug pada {now_str}"
        ws.oddFooter.right.text = "Halaman &P dari &N"
    except Exception:
        pass

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output


def generate_repair_pdf(damages_data, meta_info=None):
    """
    Menghasilkan file PDF A4 Landscape untuk Daftar Antrean & Laporan Status Perbaikan.
    """
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=20,
        bottomMargin=20
    )

    page_width, page_height = landscape(A4)
    usable_width = page_width - doc.leftMargin - doc.rightMargin

    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'RepairDocTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F766E'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'RepairDocSub',
        parent=styles['Normal'],
        fontName='Helvetica-Oblique',
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=3,
    )
    style_meta = ParagraphStyle(
        'RepairDocMeta',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
        spaceAfter=8,
    )

    meta = meta_info or {}
    status_filter_info = meta.get('status_filter', 'Semua Status')
    date_filter_info = meta.get('date_filter', 'Semua Periode')
    reporter_name = meta.get('reporter_name', 'Pembuat Laporan')
    total_data = len(damages_data)
    now_local = timezone.localtime()
    now_str = now_local.strftime('%d/%m/%Y %H:%M WIB')
    date_id_str = f"{now_local.day} {MONTHS_ID[now_local.month]} {now_local.year}"

    story = [
        Paragraph("DAFTAR ANTREAN &amp; LAPORAN STATUS PERBAIKAN FASILITAS ASRAMA", style_title),
        Paragraph("BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG (BP3 CURUG)", style_sub),
        Paragraph(f"Periode: {date_filter_info} &nbsp;&bull;&nbsp; Filter: {status_filter_info} &nbsp;&bull;&nbsp; Total: {total_data} Laporan &nbsp;&bull;&nbsp; Dicetak: {now_str}", style_meta),
    ]

    # Definisi kolom & proporsi lebar tabel
    # Total usable_width ~ 802 pt (A4 Landscape = 842 - 40)
    col_widths = [
        25,   # No
        75,   # Kode
        75,   # Lokasi
        140,  # Uraian Kerusakan
        85,   # Pelapor
        80,   # Status
        85,   # Petugas
        65,   # Waktu Lapor
        65,   # Waktu Selesai
        105,  # Tindakan
    ]
    # Normalisasi agar pas persis dengan usable_width
    sum_w = sum(col_widths)
    col_widths = [(w / sum_w) * usable_width for w in col_widths]

    table_data = []

    # 1. Header
    hdr_titles = [
        "NO", "KODE", "LOKASI", "URAIAN KERUSAKAN",
        "PELAPOR", "STATUS", "PETUGAS", "TGL LAPOR", "TGL SELESAI", "TINDAKAN PERBAIKAN"
    ]
    hdr_row = []
    for title in hdr_titles:
        p = Paragraph(
            f"<b>{title}</b>",
            ParagraphStyle(
                'TH_Repair_Style',
                alignment=TA_CENTER,
                fontName='Helvetica-Bold',
                fontSize=8,
                leading=10,
                textColor=colors.white
            )
        )
        hdr_row.append(p)
    table_data.append(hdr_row)

    # 2. Rows Data
    for idx, d in enumerate(damages_data, 1):
        # Format badge status
        prog = d.get('progress')
        if prog == 'selesai':
            prog_txt = f"<font color='#047857'><b>Selesai</b></font>"
        elif prog == 'on_process':
            prog_txt = f"<font color='#0369A1'><b>Dikerjakan</b></font>"
        else:
            prog_txt = f"<font color='#B45309'><b>Menunggu</b></font>"

        row_cells = [
            Paragraph(str(idx), ParagraphStyle('C_No', alignment=TA_CENTER, fontSize=7.5, leading=9)),
            Paragraph(f"<b>{d.get('code', '-')}</b>", ParagraphStyle('C_Code', alignment=TA_CENTER, fontSize=7.5, leading=9, fontName='Helvetica-Bold')),
            Paragraph(f"<b>{d.get('location', '-')}</b>", ParagraphStyle('C_Loc', fontSize=7.5, leading=9)),
            Paragraph(d.get('description', '-'), ParagraphStyle('C_Desc', fontSize=7, leading=8.5)),
            Paragraph(d.get('reporter_name', '-'), ParagraphStyle('C_Rep', fontSize=7.5, leading=9)),
            Paragraph(prog_txt, ParagraphStyle('C_Prog', alignment=TA_CENTER, fontSize=7.5, leading=9)),
            Paragraph(d.get('repair_officer_name', '-'), ParagraphStyle('C_Off', fontSize=7.5, leading=9)),
            Paragraph(d.get('reported_at', '-').replace(' WIB', ''), ParagraphStyle('C_RepAt', alignment=TA_CENTER, fontSize=7, leading=8.5)),
            Paragraph(d.get('completed_at', '-').replace(' WIB', ''), ParagraphStyle('C_CompAt', alignment=TA_CENTER, fontSize=7, leading=8.5)),
            Paragraph(d.get('action_taken', '-'), ParagraphStyle('C_Act', fontSize=7, leading=8.5)),
        ]
        table_data.append(row_cells)

    if not damages_data:
        table_data.append([
            Paragraph("<i>Tidak ada data laporan perbaikan yang sesuai filter.</i>",
                      ParagraphStyle('C_Empty', alignment=TA_CENTER, fontSize=8, leading=10)),
            "", "", "", "", "", "", "", "", ""
        ])

    t = Table(table_data, colWidths=col_widths, repeatRows=1)
    t_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F766E')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('ALIGN', (0, 0), (-1, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
    ]

    # Zebra striping
    for i in range(1, len(table_data)):
        if i % 2 == 0:
            t_style.append(('BACKGROUND', (0, i), (-1, i), colors.HexColor('#F8FAFC')))

    if not damages_data:
        t_style.append(('SPAN', (0, 1), (-1, 1)))

    t.setStyle(TableStyle(t_style))
    story.append(t)

    # 3. Blok Tanda Tangan
    #    Sebelah Kiri  : Mengetahui, Kepala Unit Asrama (ADE SUGANDI) + TTD
    #    Sebelah Kanan : Pembuat Laporan
    story.append(Spacer(1, 14))

    style_sign_center = ParagraphStyle(
        'RepairSignCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A')
    )

    kanit_flowable = None
    kanit_path = get_kanit_signature_path()
    if kanit_path:
        try:
            kanit_flowable = RLImage(kanit_path, width=105, height=50)
            kanit_flowable.hAlign = 'CENTER'
        except Exception:
            kanit_flowable = None
    if not kanit_flowable:
        kanit_flowable = Spacer(1, 50)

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
        Spacer(1, 50),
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

    # Membangun dokumen PDF dengan canvas kustom agar catatan kaki otomatis terletak di bagian footer halaman
    class CustomRepairCanvas(RepairFooterNumberedCanvas):
        footer_text = f"Dicetak otomatis dari Sistem Administrasi dan Sewa Asrama (SADEWA) BP3 Curug pada {now_str}"

    doc.build(story, canvasmaker=CustomRepairCanvas)
    buffer.seek(0)
    return buffer
