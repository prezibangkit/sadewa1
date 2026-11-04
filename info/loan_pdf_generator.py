import base64
import io
import os
from xml.sax.saxutils import escape
from django.conf import settings
from django.utils import timezone

from reportlab.lib.pagesizes import A4, landscape
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, KeepTogether, Image
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT, TA_JUSTIFY
from reportlab.pdfgen import canvas


INDONESIAN_MONTHS = {
    1: 'Januari', 2: 'Februari', 3: 'Maret', 4: 'April',
    5: 'Mei', 6: 'Juni', 7: 'Juli', 8: 'Agustus',
    9: 'September', 10: 'Oktober', 11: 'November', 12: 'Desember'
}


def format_indo_date(d):
    if not d:
        return '-'
    if hasattr(d, 'day') and hasattr(d, 'month') and hasattr(d, 'year'):
        return f"{d.day:02d} {INDONESIAN_MONTHS.get(d.month, '')} {d.year}"
    return str(d)


def format_time_str(t):
    if not t:
        return '-'
    if hasattr(t, 'strftime'):
        return f"{t.strftime('%H:%M')} WIB"
    s = str(t)
    if len(s) >= 5:
        return f"{s[:5]} WIB"
    return s


def get_logo_path():
    candidates = [
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'logo1.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'logo1.png'),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def get_logo2_path():
    candidates = [
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'logo2.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'logo2.png'),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def get_default_kanit_signature_path():
    candidates = [
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def decode_signature_flowable(b64_data, fallback_path=None, width=110, height=52):
    if b64_data and str(b64_data).strip():
        try:
            raw_b64 = str(b64_data).strip()
            if 'base64,' in raw_b64:
                raw_b64 = raw_b64.split('base64,', 1)[1]
            raw_bytes = base64.b64decode(raw_b64.strip())
            img = Image(io.BytesIO(raw_bytes), width=width, height=height)
            img.hAlign = 'CENTER'
            return img
        except Exception:
            pass

    if fallback_path and os.path.exists(fallback_path):
        try:
            img = Image(fallback_path, width=width, height=height)
            img.hAlign = 'CENTER'
            return img
        except Exception:
            pass

    return Spacer(1, height)


class LoanFooterCanvas(canvas.Canvas):
    """Canvas kustom dengan catatan kaki resmi SADEWA BP3 Curug."""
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
        page_w = self._pagesize[0]
        self.setFont("Helvetica", 7.5)
        self.setFillColor(colors.HexColor('#64748B'))
        self.drawString(28, 14, "SADEWA - Formulir Peminjaman Barang Asrama BP3 Curug")
        self.drawRightString(page_w - 28, 14, f"Halaman {self._pageNumber} dari {page_count}")
        self.restoreState()


def generate_item_loan_pdf_bytes(loan):
    """
    Membuat dokumen PDF Formulir & Berita Acara Peminjaman Barang Asrama (Halaman A4):
    - Identitas Peminjam (Nama Peminjam, NIK, Unit Kerja, No HP/WA)
    - Data Barang (Mendukung Banyak Barang / Multi-Item: Nama Barang, Jumlah Barang, Serial Number)
    - Rincian Peminjaman (Tanggal Pinjam, Tanggal Kembali, Waktu Pinjam, Waktu Kembali, Tujuan Peminjaman)
    - Agreement, Ketentuan dan Persyaratan Peminjaman (4 poin resmi)
    - Kolom Tanda Tangan Mengetahui Kepala Unit Asrama (ADE SUGANDI) & Tanda Tangan Peminjam
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=28,
        rightMargin=28,
        topMargin=24,
        bottomMargin=28,
    )
    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'LoanTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13.5,
        leading=17,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_sub = ParagraphStyle(
        'LoanSub',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
    )
    style_doc_no = ParagraphStyle(
        'LoanDocNo',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#334155'),
    )
    style_section = ParagraphStyle(
        'LoanSection',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=13,
        textColor=colors.HexColor('#1E3A8A'),
        spaceBefore=8,
        spaceAfter=4,
    )
    style_cell = ParagraphStyle(
        'LoanCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.8,
        leading=12,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_bold = ParagraphStyle(
        'LoanCellBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.8,
        leading=12,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_header = ParagraphStyle(
        'LoanCellHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11.5,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_cell_center = ParagraphStyle(
        'LoanCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.8,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_clause = ParagraphStyle(
        'LoanClause',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.4,
        leading=12,
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor('#1E293B'),
    )
    style_sign = ParagraphStyle(
        'LoanSign',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.8,
        leading=12.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []

    # 1. Header Dokumen dengan Logo
    logo_path = get_logo_path()
    eff_status = loan.effective_status
    if eff_status == 'Dikembalikan':
        status_badge = "<font color='#059669'><b>[DIKEMBALIKAN]</b></font>"
    elif eff_status == 'Terlambat':
        status_badge = "<font color='#DC2626'><b>[TERLAMBAT]</b></font>"
    else:
        status_badge = "<font color='#2563EB'><b>[DIPINJAM]</b></font>"

    header_center = [
        Paragraph("FORMULIR PEMINJAMAN BARANG ASRAMA", style_title),
        Paragraph("ASRAMA BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN (BP3) CURUG", style_sub),
        Spacer(1, 2),
        Paragraph(f"Nomor Formulir: <b>{escape(loan.loan_code)}</b> &nbsp;|&nbsp; Status: {status_badge}", style_doc_no),
    ]

    if logo_path:
        try:
            logo_img = Image(logo_path, width=44, height=44)
            logo_img.hAlign = 'CENTER'
            logo2_path = get_logo2_path()
            if logo2_path:
                logo2_img = Image(logo2_path, width=36, height=46)
                logo2_img.hAlign = 'CENTER'
            else:
                logo2_img = Spacer(44, 44)
            header_table = Table(
                [[logo_img, header_center, logo2_img]],
                colWidths=[54, 431, 54]
            )
            header_table.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('ALIGN', (0, 0), (0, 0), 'CENTER'),
                ('ALIGN', (1, 0), (1, 0), 'CENTER'),
                ('ALIGN', (2, 0), (2, 0), 'CENTER'),
                ('LEFTPADDING', (0, 0), (-1, -1), 0),
                ('RIGHTPADDING', (0, 0), (-1, -1), 0),
                ('TOPPADDING', (0, 0), (-1, -1), 0),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
            ]))
            story.append(header_table)
        except Exception:
            for el in header_center:
                story.append(el)
    else:
        for el in header_center:
            story.append(el)

    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1E3A8A'), spaceBefore=4, spaceAfter=6))

    # 2. Bagian I: Data Peminjam
    story.append(Paragraph("I. DATA PEMINJAM BARANG", style_section))

    borrower_table_data = [
        [
            Paragraph("<b>Nama Peminjam</b>", style_cell_bold),
            Paragraph(f": {escape(loan.borrower_name or '-')}", style_cell),
            Paragraph("<b>Unit Kerja</b>", style_cell_bold),
            Paragraph(f": {escape(loan.work_unit or '-')}", style_cell),
        ],
        [
            Paragraph("<b>NIK</b>", style_cell_bold),
            Paragraph(f": {escape(loan.nik or '-')}", style_cell),
            Paragraph("<b>No. HP / WhatsApp</b>", style_cell_bold),
            Paragraph(f": {escape(loan.phone_wa or '-')}", style_cell),
        ],
    ]
    borrower_table = Table(borrower_table_data, colWidths=[95, 174, 95, 175])
    borrower_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#E2E8F0')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]))
    story.append(borrower_table)

    # 3. Bagian II: Data Barang Asrama yang Dipinjam (Mendukung Multi-Barang)
    story.append(Paragraph("II. DATA BARANG ASRAMA YANG DIPINJAM", style_section))

    items_list = loan.items_list
    item_table_data = [
        [
            Paragraph("NO", style_cell_header),
            Paragraph("NAMA BARANG ASRAMA", style_cell_header),
            Paragraph("JUMLAH BARANG", style_cell_header),
            Paragraph("SERIAL NUMBER (OPSIONAL)", style_cell_header),
        ]
    ]

    total_qty = 0
    for idx, it in enumerate(items_list, start=1):
        nm = escape(it.get('item_name') or '-')
        qty = int(it.get('quantity', 1) or 1)
        total_qty += qty
        sn_raw = (it.get('serial_number') or '').strip()
        sn_display = escape(sn_raw) if sn_raw else "<font color='#64748B'><i>- (Opsional)</i></font>"
        is_ret = bool(it.get('returned', loan.status == 'Dikembalikan'))
        ret_badge = " <font size='7.5' color='#059669'><b>[Sudah Dikembalikan]</b></font>" if is_ret else ""

        item_table_data.append([
            Paragraph(str(idx), style_cell_center),
            Paragraph(f"<b>{nm}</b>{ret_badge}", style_cell),
            Paragraph(f"<b>{qty} Unit</b>", style_cell_center),
            Paragraph(sn_display, style_cell_center),
        ])

    if len(items_list) > 1:
        item_table_data.append([
            Paragraph("", style_cell_center),
            Paragraph("<b>TOTAL BARANG DIPINJAM</b>", style_cell_bold),
            Paragraph(f"<b>{total_qty} Unit ({len(items_list)} Jenis)</b>", style_cell_center),
            Paragraph("", style_cell_center),
        ])

    item_table = Table(item_table_data, colWidths=[35, 244, 110, 150])
    item_table_styles = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]
    if len(items_list) > 1:
        item_table_styles.append(('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EFF6FF')))
    item_table.setStyle(TableStyle(item_table_styles))
    story.append(item_table)

    # 4. Bagian III: Rincian Peminjaman & Tujuan Peminjaman
    story.append(Paragraph("III. RINCIAN WAKTU &amp; TUJUAN PEMINJAMAN", style_section))

    purpose_html = escape(loan.purpose or '-').replace('\n', '<br/>')
    schedule_table_data = [
        [
            Paragraph("<b>Tanggal Pinjam</b>", style_cell_bold),
            Paragraph(f": {format_indo_date(loan.borrow_date)}", style_cell),
            Paragraph("<b>Tanggal Kembali</b>", style_cell_bold),
            Paragraph(f": {format_indo_date(loan.return_date)}", style_cell),
        ],
        [
            Paragraph("<b>Waktu Pinjam</b>", style_cell_bold),
            Paragraph(f": {format_time_str(loan.borrow_time)}", style_cell),
            Paragraph("<b>Waktu Kembali</b>", style_cell_bold),
            Paragraph(f": {format_time_str(loan.return_time)}", style_cell),
        ],
        [
            Paragraph("<b>Tujuan Peminjaman</b>", style_cell_bold),
            Paragraph(f": {purpose_html}", style_cell),
            "",
            "",
        ],
    ]
    if loan.notes and loan.notes.strip():
        schedule_table_data.append([
            Paragraph("<b>Catatan Pinjam</b>", style_cell_bold),
            Paragraph(f": {escape(loan.notes.strip()).replace(chr(10), '<br/>')}", style_cell),
            "",
            "",
        ])

    if loan.status == 'Dikembalikan' or loan.actual_returned_at:
        ret_dt_str = timezone.localtime(loan.actual_returned_at).strftime('%d/%m/%Y %H:%M WIB') if loan.actual_returned_at else '-'
        ret_cond_str = escape((getattr(loan, 'return_condition', '') or 'Baik & Lengkap').strip())
        ret_notes_str = escape((getattr(loan, 'return_notes', '') or '-').strip())
        schedule_table_data.append([
            Paragraph("<b>Waktu Dikembalikan</b>", style_cell_bold),
            Paragraph(f": <font color='#059669'><b>{ret_dt_str}</b></font> &nbsp;|&nbsp; <b>Kondisi:</b> {ret_cond_str} &nbsp;|&nbsp; <b>Ket:</b> {ret_notes_str}", style_cell),
            "",
            "",
        ])

    schedule_table = Table(schedule_table_data, colWidths=[95, 174, 95, 175])
    schedule_styles = [
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#E2E8F0')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('SPAN', (1, 2), (3, 2)),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
    ]
    for r_i in range(3, len(schedule_table_data)):
        schedule_styles.append(('SPAN', (1, r_i), (3, r_i)))
    schedule_table.setStyle(TableStyle(schedule_styles))
    story.append(schedule_table)

    # 5. Bagian IV: Agreement, Ketentuan dan Persyaratan Peminjaman
    story.append(Paragraph("IV. AGREEMENT, KETENTUAN DAN PERSYARATAN PEMINJAMAN", style_section))

    clause_rows = []
    for idx, clause in enumerate(loan.AGREEMENT_CLAUSES, start=1):
        clause_rows.append([
            Paragraph(f"<b>{idx}.</b>", style_clause),
            Paragraph(escape(clause), style_clause),
        ])

    agreement_status_text = (
        "<font color='#059669'><b>[✓] DISETUJUI:</b></font> "
        "Peminjam menyatakan telah membaca, memahami, dan menyetujui seluruh Ketentuan dan Persyaratan Peminjaman Barang Asrama di atas."
    )
    clause_rows.append([
        Paragraph("", style_clause),
        Paragraph(agreement_status_text, style_clause),
    ])

    clause_table = Table(clause_rows, colWidths=[22, 517])
    clause_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -2), colors.HexColor('#FFFBEB')),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#ECFDF5')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#F59E0B')),
        ('LINEABOVE', (0, -1), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (0, -1), 7),
        ('RIGHTPADDING', (0, 0), (0, -1), 2),
        ('LEFTPADDING', (1, 0), (1, -1), 2),
        ('RIGHTPADDING', (1, 0), (1, -1), 8),
    ]))
    story.append(clause_table)
    story.append(Spacer(1, 10))

    # 6. Bagian V: Tanda Tangan Mengetahui Kepala Unit Asrama (ADE SUGANDI) & Peminjam
    kanit_fallback = get_default_kanit_signature_path() if loan.show_head_signature else None
    kanit_sig_flowable = (
        decode_signature_flowable(loan.head_unit_signature, fallback_path=kanit_fallback, width=110, height=52)
        if loan.show_head_signature else Spacer(1, 52)
    )
    active_borrower_sig = getattr(loan, 'return_signature', '') or loan.borrower_signature
    borrower_sig_flowable = decode_signature_flowable(active_borrower_sig, fallback_path=None, width=110, height=52)

    head_name = escape((loan.head_unit_name or 'ADE SUGANDI').strip())
    borrower_sign_name = escape((loan.borrower_name or '-').strip())
    borrower_nik_str = escape((loan.nik or '-').strip())

    left_sign_cell = [
        Paragraph("Mengetahui,<br/><b>Kepala Unit Asrama</b>", style_sign),
        Spacer(1, 3),
        kanit_sig_flowable,
        Spacer(1, 3),
        Paragraph(f"<b><u>{head_name}</u></b>", style_sign),
    ]

    right_sign_cell = [
        Paragraph(f"Curug, {format_indo_date(loan.borrow_date)}<br/><b>Peminjam,</b>", style_sign),
        Spacer(1, 3),
        borrower_sig_flowable,
        Spacer(1, 3),
        Paragraph(f"<b><u>{borrower_sign_name}</u></b><br/><font size='7.8' color='#475569'>NIK: {borrower_nik_str}</font>", style_sign),
    ]

    sign_table = Table(
        [[left_sign_cell, Paragraph("", style_cell), right_sign_cell]],
        colWidths=[235, 69, 235]
    )
    sign_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('BOX', (0, 0), (0, 0), 0.5, colors.HexColor('#E2E8F0')),
        ('BOX', (2, 0), (2, 0), 0.5, colors.HexColor('#E2E8F0')),
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F8FAFC')),
        ('BACKGROUND', (2, 0), (2, 0), colors.HexColor('#F8FAFC')),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))

    story.append(KeepTogether([sign_table]))

    doc.build(story, canvasmaker=LoanFooterCanvas)
    return buf.getvalue()


def generate_item_loans_recap_pdf_bytes(loans, status_filter='', search_query=''):
    """
    Membuat PDF Rekapitulasi Peminjaman Barang Asrama (Landscape A4)
    dilengkapi Ketentuan Peminjaman dan Pengesahan Kepala Unit Asrama (ADE SUGANDI).
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=22,
        bottomMargin=26,
    )
    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'RecapTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=14,
        leading=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_sub = ParagraphStyle(
        'RecapSub',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
    )
    style_th = ParagraphStyle(
        'RecapTH',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7.8,
        leading=10,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_td = ParagraphStyle(
        'RecapTD',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.8,
        leading=10.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_td_center = ParagraphStyle(
        'RecapTDCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.8,
        leading=10.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_sign = ParagraphStyle(
        'RecapSign',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []
    story.append(Paragraph("REKAPITULASI PEMINJAMAN BARANG ASRAMA", style_title))
    story.append(Paragraph("ASRAMA BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN (BP3) CURUG", style_sub))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1E3A8A'), spaceBefore=4, spaceAfter=8))

    table_data = [[
        Paragraph("NO", style_th),
        Paragraph("NO. FORM", style_th),
        Paragraph("DAFTAR BARANG &amp; S/N", style_th),
        Paragraph("JML", style_th),
        Paragraph("NAMA PEMINJAM &amp; NIK", style_th),
        Paragraph("UNIT KERJA &amp; NO HP/WA", style_th),
        Paragraph("PINJAM (TGL &amp; WAKTU)", style_th),
        Paragraph("KEMBALI (TGL &amp; WAKTU)", style_th),
        Paragraph("TUJUAN PEMINJAMAN", style_th),
        Paragraph("STATUS", style_th),
    ]]

    for idx, loan in enumerate(loans, start=1):
        items_list = loan.items_list
        if len(items_list) > 1:
            lines = []
            for i_idx, it in enumerate(items_list, start=1):
                sn_part = f" <font size='6.8' color='#64748B'>(S/N: {escape(it['serial_number'])})</font>" if it.get('serial_number') else ""
                lines.append(f"{i_idx}. <b>{escape(it['item_name'])}</b> ({it['quantity']} Unit){sn_part}")
            item_cell_html = "<br/>".join(lines)
        else:
            it = items_list[0]
            sn_str = f"<br/><font size='7' color='#64748B'>S/N: {escape(it['serial_number'])}</font>" if it.get('serial_number') else ""
            item_cell_html = f"<b>{escape(it['item_name'])}</b>{sn_str}"

        eff = loan.effective_status
        if eff == 'Dikembalikan':
            st_html = "<font color='#059669'><b>Dikembalikan</b></font>"
        elif eff == 'Terlambat':
            st_html = "<font color='#DC2626'><b>Terlambat</b></font>"
        else:
            st_html = "<font color='#2563EB'><b>Dipinjam</b></font>"

        table_data.append([
            Paragraph(str(idx), style_td_center),
            Paragraph(escape(loan.loan_code), style_td_center),
            Paragraph(item_cell_html, style_td),
            Paragraph(f"<b>{loan.quantity}</b>", style_td_center),
            Paragraph(f"<b>{escape(loan.borrower_name)}</b><br/><font size='7' color='#475569'>NIK: {escape(loan.nik)}</font>", style_td),
            Paragraph(f"{escape(loan.work_unit)}<br/><font size='7' color='#475569'>HP/WA: {escape(loan.phone_wa)}</font>", style_td),
            Paragraph(f"{format_indo_date(loan.borrow_date)}<br/><font size='7' color='#475569'>{format_time_str(loan.borrow_time)}</font>", style_td_center),
            Paragraph(f"{format_indo_date(loan.return_date)}<br/><font size='7' color='#475569'>{format_time_str(loan.return_time)}</font>", style_td_center),
            Paragraph(escape(loan.purpose or '-'), style_td),
            Paragraph(st_html, style_td_center),
        ])

    if len(table_data) == 1:
        table_data.append([
            Paragraph("-", style_td_center),
            Paragraph("Belum ada data peminjaman barang asrama.", style_td_center),
            "", "", "", "", "", "", "", ""
        ])

    recap_table = Table(
        table_data,
        colWidths=[24, 72, 130, 30, 108, 104, 84, 84, 97, 51],
        repeatRows=1
    )
    t_styles = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]
    if len(loans) == 0:
        t_styles.append(('SPAN', (1, 1), (-1, 1)))
    recap_table.setStyle(TableStyle(t_styles))
    story.append(recap_table)
    story.append(Spacer(1, 12))

    # Tanda tangan Kepala Unit Asrama di pojok kanan bawah rekap
    kanit_sig = decode_signature_flowable('', fallback_path=get_default_kanit_signature_path(), width=105, height=48)
    today_str = format_indo_date(timezone.localdate())
    sign_block = [
        Paragraph(f"Curug, {today_str}<br/>Mengetahui,<br/><b>Kepala Unit Asrama</b>", style_sign),
        Spacer(1, 2),
        kanit_sig,
        Spacer(1, 2),
        Paragraph("<b><u>ADE SUGANDI</u></b>", style_sign),
    ]
    sign_table = Table([[Spacer(1, 10), sign_block]], colWidths=[554, 240])
    sign_table.setStyle(TableStyle([
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(KeepTogether([sign_table]))

    doc.build(story, canvasmaker=LoanFooterCanvas)
    return buf.getvalue()
