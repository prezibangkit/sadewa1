import base64
import io
import os
from xml.sax.saxutils import escape
from django.conf import settings
from django.utils import timezone

import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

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

INDONESIAN_DAYS = {
    0: 'Senin', 1: 'Selasa', 2: 'Rabu', 3: 'Kamis',
    4: 'Jumat', 5: 'Sabtu', 6: 'Minggu'
}


def format_indo_date(d):
    if not d:
        return '-'
    if hasattr(d, 'day') and hasattr(d, 'month') and hasattr(d, 'year'):
        return f"{d.day:02d} {INDONESIAN_MONTHS.get(d.month, '')} {d.year}"
    return str(d)


def format_indo_date_with_day(d):
    if not d:
        return '-'
    if hasattr(d, 'weekday') and hasattr(d, 'day') and hasattr(d, 'month') and hasattr(d, 'year'):
        day_name = INDONESIAN_DAYS.get(d.weekday(), '')
        return f"{day_name}, {d.day:02d} {INDONESIAN_MONTHS.get(d.month, '')} {d.year}"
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
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama_transparent.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama_transparent.png'),
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def format_nip_label(nip_raw):
    """
    Format NIP untuk ditampilkan di bawah nama tanda tangan PIHAK Pertama, PIHAK Kedua, dan ADE SUGANDI.
    Contoh: '19850101 201012 1 001' -> 'NIP. 19850101 201012 1 001'
    Jika kosong, dash, atau default non-NIP lama, kembalikan 'NIP. -'.
    """
    if not nip_raw or not str(nip_raw).strip() or str(nip_raw).strip() in ['-', 'Balai Diklat Penerbangan Curug']:
        return "NIP. -"
    s = str(nip_raw).strip()
    if s.upper().startswith("NIP"):
        return s
    return f"NIP. {s}"


def make_image_transparent_io(img_input):
    """
    Mengonversi latar belakang putih/terang pada gambar menjadi transparan (RGBA)
    sehingga tanda tangan menyatu sempurna tanpa kotak putih di dokumen PDF.
    """
    from PIL import Image as PILImage
    try:
        if isinstance(img_input, str) and os.path.exists(img_input):
            pil_img = PILImage.open(img_input).convert('RGBA')
        elif isinstance(img_input, bytes):
            pil_img = PILImage.open(io.BytesIO(img_input)).convert('RGBA')
        else:
            pil_img = PILImage.open(img_input).convert('RGBA')

        # Periksa apakah sudah ada transparansi dominan
        extrema = pil_img.getextrema()
        if len(extrema) == 4 and extrema[3][0] < 250:
            out = io.BytesIO()
            pil_img.save(out, format='PNG')
            return out.getvalue()

        # Konversi background putih/terang menjadi transparan
        datas = pil_img.getdata()
        new_data = []
        for item in datas:
            avg = (item[0] + item[1] + item[2]) / 3
            if avg > 225:
                # Transparan dengan gradient halus di tepi goresan
                alpha = int(max(0, (255 - avg) * (255 / 30)))
                new_data.append((item[0], item[1], item[2], alpha))
            else:
                new_data.append(item)
        pil_img.putdata(new_data)
        out = io.BytesIO()
        pil_img.save(out, format='PNG')
        return out.getvalue()
    except Exception:
        if isinstance(img_input, bytes):
            return img_input
        elif isinstance(img_input, str) and os.path.exists(img_input):
            with open(img_input, 'rb') as f:
                return f.read()
        return None


def decode_signature_flowable(b64_data, fallback_path=None, width=105, height=50, make_transparent=True):
    if b64_data and str(b64_data).strip():
        try:
            raw_b64 = str(b64_data).strip()
            if 'base64,' in raw_b64:
                raw_b64 = raw_b64.split('base64,', 1)[1]
            raw_bytes = base64.b64decode(raw_b64.strip())
            if make_transparent:
                trans_bytes = make_image_transparent_io(raw_bytes)
                if trans_bytes:
                    raw_bytes = trans_bytes
            img = Image(io.BytesIO(raw_bytes), width=width, height=height)
            img.hAlign = 'CENTER'
            return img
        except Exception:
            pass

    if fallback_path and os.path.exists(fallback_path):
        try:
            raw_bytes = None
            if make_transparent:
                raw_bytes = make_image_transparent_io(fallback_path)
            if raw_bytes:
                img = Image(io.BytesIO(raw_bytes), width=width, height=height)
            else:
                img = Image(fallback_path, width=width, height=height)
            img.hAlign = 'CENTER'
            return img
        except Exception:
            pass

    return Spacer(1, height)


class HandoverFooterCanvas(canvas.Canvas):
    """Canvas kustom dengan footer BAST resmi SADEWA BP3 Curug."""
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
        self.drawString(28, 14, "SADEWA - Berita Acara Serah Terima Barang Asrama BP3 Curug")
        self.drawRightString(page_w - 28, 14, f"Halaman {self._pageNumber} dari {page_count}")
        self.restoreState()


class HandoverRecapFooterCanvas(canvas.Canvas):
    """Canvas footer untuk rekapitulasi landscape."""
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
        self.drawString(28, 14, "SADEWA - Rekapitulasi Berita Acara Serah Terima Barang Asrama BP3 Curug")
        self.drawRightString(page_w - 28, 14, f"Halaman {self._pageNumber} dari {page_count}")
        self.restoreState()


def generate_item_handover_pdf_bytes(handover):
    """
    Membuat dokumen PDF resmi Berita Acara Serah Terima (BAST) Barang Asrama:
    - Kop Surat / Header Dua Logo (BP3 Curug & SADEWA)
    - Nomor Dokumen BAST
    - Hari, Tanggal, Waktu & Lokasi Serah Terima
    - Pihak Pertama (Penyerah / Petugas Asrama)
    - Pihak Kedua (Penerima Barang / Instansi / Unit Kerja)
    - Tabel Daftar Rincian Barang (No, Nama Barang, Jumlah/Satuan, Kondisi, Keterangan)
    - Keperluan / Catatan Tambahan
    - Tiga Kolom Pengesahan Tanda Tangan:
      1. Kiri: Yang Menerima (TTD Langsung Penerima)
      2. Tengah: Mengetahui Kepala Unit Asrama (ADE SUGANDI + TTD Resmi)
      3. Kanan: Yang Menyerahkan (TTD Langsung Penyerah)
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=28,
        rightMargin=28,
        topMargin=22,
        bottomMargin=26,
    )
    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'HandoverTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=12.5,
        leading=15,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_sub = ParagraphStyle(
        'HandoverSub',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
    )
    style_doc_no = ParagraphStyle(
        'HandoverDocNo',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_section = ParagraphStyle(
        'HandoverSection',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        textColor=colors.HexColor('#1E3A8A'),
        spaceBefore=6,
        spaceAfter=3,
    )
    style_cell = ParagraphStyle(
        'HandoverCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.3,
        leading=11,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_bold = ParagraphStyle(
        'HandoverCellBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.3,
        leading=11,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_header = ParagraphStyle(
        'HandoverCellHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=10.5,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_cell_center = ParagraphStyle(
        'HandoverCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.3,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_sign = ParagraphStyle(
        'HandoverSign',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.8,
        leading=10,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_prose = ParagraphStyle(
        'HandoverProse',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.3,
        leading=11.5,
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor('#1E293B'),
    )

    story = []

    # 1. HEADER DENGAN DUA LOGO
    logo_left_path = get_logo_path()
    logo_right_path = get_logo2_path()

    logo_w = 46
    logo_h = 46

    logo_left_cell = Image(logo_left_path, width=logo_w, height=logo_h) if logo_left_path else Paragraph("", style_cell)
    logo_right_cell = Image(logo_right_path, width=logo_w, height=logo_h) if logo_right_path else Paragraph("", style_cell)

    header_text_cell = [
        Paragraph("BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG", style_sub),
        Spacer(1, 2),
        Paragraph("BERITA ACARA SERAH TERIMA BARANG ASRAMA", style_title),
        Paragraph(f"Nomor: <b>{escape(handover.code or '-')}</b>", style_doc_no),
    ]

    header_table = Table(
        [[logo_left_cell, header_text_cell, logo_right_cell]],
        colWidths=[52, 435, 52]
    )
    header_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (0, 0), (0, 0), 'LEFT'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 3))
    story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor('#1E3A8A'), spaceBefore=2, spaceAfter=5))

    # Pengantar Serah Terima
    formatted_full_date = format_indo_date_with_day(handover.handover_date)
    time_str = format_time_str(handover.handover_time)
    location_str = escape(handover.location or 'Asrama BP3 Curug')

    intro_text = (
        f"Pada hari ini, <b>{formatted_full_date}</b>, pukul <b>{time_str}</b>, bertempat di <b>{location_str}</b>, "
        "telah dilaksanakan serah terima barang asrama antara pihak-pihak sebagai berikut:"
    )
    story.append(Paragraph(intro_text, style_prose))
    story.append(Spacer(1, 4))

    # 2. IDENTITAS PARA PIHAK (PIHAK PERTAMA & PIHAK KEDUA)
    parties_data = [
        [
            Paragraph("<b>I. PIHAK PERTAMA (YANG MENYERAHKAN)</b>", style_cell_bold),
            Paragraph("<b>II. PIHAK KEDUA (YANG MENERIMA)</b>", style_cell_bold),
        ],
        [
            Paragraph(f"<b>Nama:</b> {escape(handover.giver_name or '-')}", style_cell),
            Paragraph(f"<b>Nama:</b> {escape(handover.receiver_name or '-')}", style_cell),
        ],
        [
            Paragraph(f"<b>NIP:</b> {escape(format_nip_label(getattr(handover, 'giver_nip', '')))}", style_cell),
            Paragraph(f"<b>NIP:</b> {escape(format_nip_label(getattr(handover, 'receiver_nip', '')))}", style_cell),
        ],
        [
            Paragraph(f"<b>Jabatan:</b> {escape(handover.giver_position or 'Petugas Asrama')}", style_cell),
            Paragraph(f"<b>Jabatan:</b> {escape(handover.receiver_position or '-')}", style_cell),
        ],
        [
            Paragraph(f"<b>Unit Kerja:</b> Unit Asrama BP3 Curug", style_cell),
            Paragraph(f"<b>Instansi/Unit:</b> {escape(handover.receiver_institution or '-')}", style_cell),
        ],
        [
            Paragraph(f"<b>No HP/WA:</b> {escape(handover.giver_phone or '-')}", style_cell),
            Paragraph(f"<b>No HP/WA:</b> {escape(handover.receiver_phone or '-')}", style_cell),
        ],
    ]
    parties_table = Table(parties_data, colWidths=[269, 270])
    parties_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, 0), colors.HexColor('#F1F5F9')),
        ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#EFF6FF')),
        ('BOX', (0, 0), (-1, -1), 0.7, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#E2E8F0')),
        ('LINEAFTER', (0, 0), (0, -1), 0.7, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(parties_table)
    story.append(Spacer(1, 5))

    # Klausul Penyerahan
    clause_text = (
        "PIHAK PERTAMA menyatakan telah menyerahkan barang asrama kepada PIHAK KEDUA, "
        "dan PIHAK KEDUA menyatakan telah menerima barang tersebut dari PIHAK PERTAMA dalam jumlah, "
        "keadaan, dan rincian sebagaimana tercantum dalam daftar di bawah ini:"
    )
    story.append(Paragraph(clause_text, style_prose))
    story.append(Spacer(1, 4))

    # 3. TABEL RINCIAN BARANG (MULTI-ITEM)
    items = handover.items_list
    total_qty = 0

    item_table_data = [
        [
            Paragraph("<b>No</b>", style_cell_header),
            Paragraph("<b>Nama Barang / Fasilitas Asrama</b>", style_cell_header),
            Paragraph("<b>Jumlah</b>", style_cell_header),
            Paragraph("<b>Satuan</b>", style_cell_header),
            Paragraph("<b>Kondisi</b>", style_cell_header),
            Paragraph("<b>Keterangan</b>", style_cell_header),
        ]
    ]

    for idx, item in enumerate(items, start=1):
        name_str = escape(item.get('item_name', '-'))
        qty_val = item.get('quantity', 1)
        try:
            qty_num = int(qty_val)
        except (ValueError, TypeError):
            qty_num = 1
        total_qty += qty_num

        unit_str = escape(item.get('unit', 'Unit') or 'Unit')
        cond_str = escape(item.get('condition', 'Baik') or 'Baik')
        notes_str = escape(item.get('notes', '-') or '-')

        cond_color = '#059669' if cond_str in ['Baik', 'Baru'] else ('#D97706' if cond_str in ['Cukup', 'Sedang'] else '#DC2626')
        cond_html = f"<font color='{cond_color}'><b>{cond_str}</b></font>"

        item_table_data.append([
            Paragraph(str(idx), style_cell_center),
            Paragraph(f"<b>{name_str}</b>", style_cell),
            Paragraph(f"<b>{qty_num}</b>", style_cell_center),
            Paragraph(unit_str, style_cell_center),
            Paragraph(cond_html, style_cell_center),
            Paragraph(notes_str, style_cell),
        ])

    # Baris Total
    item_table_data.append([
        Paragraph("", style_cell_center),
        Paragraph("<b>TOTAL KELENGKAPAN BARANG DISERAHTERIMAKAN</b>", style_cell_bold),
        Paragraph(f"<b>{total_qty}</b>", style_cell_center),
        Paragraph(f"<b>{len(items)} Jenis</b>", style_cell_center),
        Paragraph("", style_cell_center),
        Paragraph("", style_cell),
    ])

    item_table = Table(item_table_data, colWidths=[28, 206, 50, 55, 75, 125])
    item_table_styles = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#F8FAFC')]),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EFF6FF')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 3.5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3.5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]
    item_table.setStyle(TableStyle(item_table_styles))
    story.append(item_table)
    story.append(Spacer(1, 4))

    # 4. KEPERLUAN & KETENTUAN
    info_rows = []
    if handover.purpose and handover.purpose.strip():
        purpose_html = escape(handover.purpose.strip()).replace('\n', '<br/>')
        info_rows.append([
            Paragraph("<b>Keperluan / Tujuan</b>", style_cell_bold),
            Paragraph(f": {purpose_html}", style_cell),
        ])
    if handover.notes and handover.notes.strip():
        notes_html = escape(handover.notes.strip()).replace('\n', '<br/>')
        info_rows.append([
            Paragraph("<b>Catatan Tambahan</b>", style_cell_bold),
            Paragraph(f": {notes_html}", style_cell),
        ])

    info_rows.append([
        Paragraph("<b>Pernyataan / Ketentuan</b>", style_cell_bold),
        Paragraph(
            ": Barang-barang tersebut di atas telah diperiksa bersama secara fisik dan diserahterimakan "
            "dalam keadaan baik dan lengkap. Selanjutnya barang tersebut menjadi tanggung jawab PIHAK KEDUA "
            "untuk dipergunakan dan dirawat dengan sebaik-baiknya.",
            style_cell
        ),
    ])

    info_table = Table(info_rows, colWidths=[120, 419])
    info_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 0.6, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#E2E8F0')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 8))

    # 5. BLOK TANDA TANGAN (TIGA PIHAK: PENERIMA, KEPALA UNIT ADE SUGANDI, PENYERAH)
    kanit_fallback = get_default_kanit_signature_path()
    head_sig_type = getattr(handover, 'head_signature_type', 'official') or 'official'
    head_direct_sig = getattr(handover, 'head_unit_signature', '') or ''
    show_head = handover.show_head_signature and head_sig_type != 'none'

    if not show_head:
        kanit_sig_flowable = Spacer(1, 48)
    elif head_sig_type == 'direct' and head_direct_sig.strip():
        kanit_sig_flowable = decode_signature_flowable(
            head_direct_sig, fallback_path=None, width=105, height=48, make_transparent=True
        )
    else:
        # official scan
        kanit_sig_flowable = decode_signature_flowable(
            None, fallback_path=kanit_fallback, width=105, height=48, make_transparent=True
        )

    receiver_sig_flowable = decode_signature_flowable(
        handover.receiver_signature, fallback_path=None, width=105, height=48, make_transparent=True
    )
    giver_sig_flowable = decode_signature_flowable(
        handover.giver_signature, fallback_path=None, width=105, height=48, make_transparent=True
    )

    head_name = escape((handover.head_unit_name or 'ADE SUGANDI').strip())
    head_title = escape((handover.head_unit_title or 'Kepala Unit Asrama').strip())
    head_nip_label = escape(format_nip_label(getattr(handover, 'head_unit_subtext', '')))

    receiver_name = escape((handover.receiver_name or '-').strip())
    receiver_nip_label = escape(format_nip_label(getattr(handover, 'receiver_nip', '')))
    giver_name = escape((handover.giver_name or '-').strip())
    giver_nip_label = escape(format_nip_label(getattr(handover, 'giver_nip', '')))

    left_sign_cell = [
        Paragraph("<b>PIHAK KEDUA</b><br/>Yang Menerima,", style_sign),
        Spacer(1, 2),
        receiver_sig_flowable,
        Spacer(1, 2),
        Paragraph(f"<b><u>{receiver_name}</u></b><br/><font size='7' color='#475569'>{receiver_nip_label}</font>", style_sign),
    ]

    center_sign_cell = [
        Paragraph(f"Mengetahui,<br/><b>{head_title}</b>", style_sign),
        Spacer(1, 2),
        kanit_sig_flowable,
        Spacer(1, 2),
        Paragraph(f"<b><u>{head_name}</u></b><br/><font size='7' color='#475569'>{head_nip_label}</font>", style_sign),
    ]

    right_sign_cell = [
        Paragraph(f"Curug, {format_indo_date(handover.handover_date)}<br/><b>PIHAK PERTAMA</b> (Yang Menyerahkan),", style_sign),
        Spacer(1, 2),
        giver_sig_flowable,
        Spacer(1, 2),
        Paragraph(f"<b><u>{giver_name}</u></b><br/><font size='7' color='#475569'>{giver_nip_label}</font>", style_sign),
    ]

    sign_table = Table(
        [[left_sign_cell, center_sign_cell, right_sign_cell]],
        colWidths=[175, 189, 175]
    )
    sign_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('BOX', (0, 0), (0, 0), 0.5, colors.HexColor('#CBD5E1')),
        ('BOX', (1, 0), (1, 0), 0.5, colors.HexColor('#CBD5E1')),
        ('BOX', (2, 0), (2, 0), 0.5, colors.HexColor('#CBD5E1')),
        ('BACKGROUND', (0, 0), (0, 0), colors.white),
        ('BACKGROUND', (1, 0), (1, 0), colors.white),
        ('BACKGROUND', (2, 0), (2, 0), colors.white),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))

    story.append(KeepTogether([sign_table]))

    doc.build(story, canvasmaker=HandoverFooterCanvas)
    return buf.getvalue()


def generate_item_handovers_recap_pdf_bytes(handovers, search_query='', date_start='', date_end=''):
    """
    Membuat PDF Rekapitulasi Berita Acara Serah Terima Barang Asrama (Landscape A4)
    lengkap dengan Pengesahan Kepala Unit Asrama (ADE SUGANDI).
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=24,
        rightMargin=24,
        topMargin=20,
        bottomMargin=24,
    )
    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        'RecapTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_sub = ParagraphStyle(
        'RecapSub',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
    )
    style_filter = ParagraphStyle(
        'RecapFilter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_header = ParagraphStyle(
        'RecapHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7.5,
        leading=9.5,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_cell = ParagraphStyle(
        'RecapCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=9.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_center = ParagraphStyle(
        'RecapCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=9.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_sign = ParagraphStyle(
        'RecapSign',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=9.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []

    # Header
    logo_left_path = get_logo_path()
    logo_right_path = get_logo2_path()
    logo_w = 40
    logo_h = 40
    logo_left_cell = Image(logo_left_path, width=logo_w, height=logo_h) if logo_left_path else Paragraph("", style_cell)
    logo_right_cell = Image(logo_right_path, width=logo_w, height=logo_h) if logo_right_path else Paragraph("", style_cell)

    filter_desc = []
    if search_query:
        filter_desc.append(f"Pencarian: \"{escape(search_query)}\"")
    if date_start or date_end:
        filter_desc.append(f"Periode: {date_start or 'Awal'} s/d {date_end or 'Sekarang'}")
    filter_text = " | ".join(filter_desc) if filter_desc else "Seluruh Riwayat Serah Terima"

    header_text_cell = [
        Paragraph("BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN (BP3) CURUG", style_sub),
        Paragraph("REKAPITULASI BERITA ACARA SERAH TERIMA BARANG ASRAMA (BAST)", style_title),
        Paragraph(filter_text, style_filter),
    ]

    header_table = Table(
        [[logo_left_cell, header_text_cell, logo_right_cell]],
        colWidths=[48, 698, 48]
    )
    header_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (0, 0), (0, 0), 'LEFT'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
    ]))
    story.append(header_table)
    story.append(Spacer(1, 2))
    story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor('#1E3A8A'), spaceBefore=2, spaceAfter=4))

    # Table Recap
    table_data = [[
        Paragraph("<b>No</b>", style_header),
        Paragraph("<b>No. BAST</b>", style_header),
        Paragraph("<b>Tanggal &amp; Waktu</b>", style_header),
        Paragraph("<b>Pihak Penyerah</b>", style_header),
        Paragraph("<b>Penerima Barang</b>", style_header),
        Paragraph("<b>Instansi / Unit</b>", style_header),
        Paragraph("<b>Rincian Barang</b>", style_header),
        Paragraph("<b>Total Qty</b>", style_header),
        Paragraph("<b>Keperluan</b>", style_header),
        Paragraph("<b>Status TTD</b>", style_header),
    ]]

    total_records = len(handovers)
    grand_total_qty = 0

    for idx, h in enumerate(handovers, start=1):
        dt_str = f"{format_indo_date(h.handover_date)}<br/><font size='6.5' color='#64748B'>{format_time_str(h.handover_time)}</font>"
        giver_str = f"<b>{escape(h.giver_name or '-')}</b><br/><font size='6.5' color='#64748B'>{escape(h.giver_position or '')}</font>"
        receiver_str = f"<b>{escape(h.receiver_name or '-')}</b><br/><font size='6.5' color='#64748B'>{escape(h.receiver_phone or '')}</font>"
        inst_str = escape(h.receiver_institution or h.receiver_position or '-')

        items_desc = []
        for it in h.items_list:
            items_desc.append(f"{escape(it.get('item_name', ''))} ({it.get('quantity', 1)} {escape(it.get('unit', 'Unit'))})")
        items_str = "<br/>".join(items_desc[:3])
        if len(items_desc) > 3:
            items_str += f"<br/><font size='6.5' color='#2563EB'>+{len(items_desc)-3} barang lainnya</font>"

        qty = h.total_items or 1
        grand_total_qty += qty

        purpose_str = escape(h.purpose or '-')
        if len(purpose_str) > 40:
            purpose_str = purpose_str[:40] + '...'

        has_giver_sig = bool(h.giver_signature and str(h.giver_signature).strip())
        has_recv_sig = bool(h.receiver_signature and str(h.receiver_signature).strip())
        sig_status = (
            "<font color='#059669'><b>Lengkap (2 TTD)</b></font>"
            if (has_giver_sig and has_recv_sig)
            else ("<font color='#2563EB'>TTD Penerima</font>" if has_recv_sig else "<font color='#D97706'>Belum Lengkap</font>")
        )

        table_data.append([
            Paragraph(str(idx), style_cell_center),
            Paragraph(f"<b>{escape(h.code or '-')}</b>", style_cell_center),
            Paragraph(dt_str, style_cell_center),
            Paragraph(giver_str, style_cell),
            Paragraph(receiver_str, style_cell),
            Paragraph(inst_str, style_cell),
            Paragraph(items_str or '-', style_cell),
            Paragraph(str(qty), style_cell_center),
            Paragraph(purpose_str, style_cell),
            Paragraph(sig_status, style_cell_center),
        ])

    # Summary row
    table_data.append([
        Paragraph("", style_cell_center),
        Paragraph("<b>TOTAL REKAP</b>", style_cell_center),
        Paragraph(f"<b>{total_records} BAST</b>", style_cell_center),
        Paragraph("", style_cell),
        Paragraph("", style_cell),
        Paragraph("", style_cell),
        Paragraph("", style_cell),
        Paragraph(f"<b>{grand_total_qty}</b>", style_cell_center),
        Paragraph("", style_cell),
        Paragraph("", style_cell_center),
    ])

    recap_table = Table(table_data, colWidths=[24, 75, 75, 95, 95, 85, 155, 45, 85, 60])
    recap_styles = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -2), [colors.white, colors.HexColor('#F8FAFC')]),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EFF6FF')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]
    recap_table.setStyle(TableStyle(recap_styles))
    story.append(recap_table)
    story.append(Spacer(1, 6))

    # Tanda Tangan Mengetahui Kepala Unit Asrama (ADE SUGANDI)
    kanit_fallback = get_default_kanit_signature_path()
    kanit_sig_flowable = decode_signature_flowable(None, fallback_path=kanit_fallback, width=100, height=44)

    today_str = format_indo_date(timezone.localdate())
    sign_block = [
        Paragraph(f"Curug, {today_str}<br/>Mengetahui,<br/><b>Kepala Unit Asrama</b>", style_sign),
        Spacer(1, 2),
        kanit_sig_flowable,
        Spacer(1, 2),
        Paragraph("<b><u>ADE SUGANDI</u></b><br/><font size='7' color='#475569'>Balai Diklat Penerbangan Curug</font>", style_sign),
    ]

    sign_wrapper = Table(
        [[Paragraph("", style_cell), sign_block]],
        colWidths=[584, 210]
    )
    sign_wrapper.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('BOX', (1, 0), (1, 0), 0.5, colors.HexColor('#CBD5E1')),
        ('BACKGROUND', (1, 0), (1, 0), colors.HexColor('#F8FAFC')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(KeepTogether([sign_wrapper]))

    doc.build(story, canvasmaker=HandoverRecapFooterCanvas)
    return buf.getvalue()


# ==============================================================================
# EXCEL GENERATOR (OPENPYXL)
# ==============================================================================

def generate_item_handover_excel_bytes(handover):
    """
    Membuat file Excel (.xlsx) resmi untuk satu dokumen Berita Acara Serah Terima (BAST).
    Tersusun rapi dengan identitas para pihak, daftar rincian barang, dan kolom pengesahan TTD.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BAST Barang"
    ws.views.sheetView[0].showGridLines = True

    # Font definitions
    font_main_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_sub_title = Font(name="Calibri", size=10, bold=True, color="475569")
    font_meta = Font(name="Calibri", size=9, bold=True, color="0F172A")
    font_val = Font(name="Calibri", size=9, color="0F172A")
    font_header = Font(name="Calibri", size=9, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=9, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=9, bold=True, color="0F172A")
    font_center = Font(name="Calibri", size=9, color="0F172A")
    font_sign_title = Font(name="Calibri", size=9, bold=True, color="1E3A8A")
    font_sign_name = Font(name="Calibri", size=9, bold=True, underline="single", color="0F172A")
    font_sign_sub = Font(name="Calibri", size=8, italic=True, color="475569")

    # Fills
    fill_header = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    fill_section = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    fill_total = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")
    fill_alt = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    # Borders
    thin_side = Side(border_style="thin", color="CBD5E1")
    border_cell = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    border_top_thick = Border(top=Side(border_style="medium", color="1E3A8A"))

    # Set Column Widths
    ws.column_dimensions['A'].width = 6
    ws.column_dimensions['B'].width = 30
    ws.column_dimensions['C'].width = 12
    ws.column_dimensions['D'].width = 12
    ws.column_dimensions['E'].width = 16
    ws.column_dimensions['F'].width = 32

    # Row 1-4: Header
    ws.merge_cells('A1:F1')
    ws['A1'] = "BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN (BP3) CURUG"
    ws['A1'].font = font_sub_title
    ws['A1'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells('A2:F2')
    ws['A2'] = "BERITA ACARA SERAH TERIMA BARANG ASRAMA"
    ws['A2'].font = font_main_title
    ws['A2'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells('A3:F3')
    ws['A3'] = f"Nomor BAST: {handover.code or '-'}"
    ws['A3'].font = font_meta
    ws['A3'].alignment = Alignment(horizontal="center", vertical="center")

    ws.row_dimensions[1].height = 20
    ws.row_dimensions[2].height = 24
    ws.row_dimensions[3].height = 18

    # Row 5-11: Data Waktu & Para Pihak
    current_row = 5
    ws.merge_cells(f'A{current_row}:F{current_row}')
    ws[f'A{current_row}'] = "I. INFORMASI PELAKSANAAN & PARA PIHAK"
    ws[f'A{current_row}'].font = font_header
    ws[f'A{current_row}'].fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    ws[f'A{current_row}'].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[current_row].height = 20
    current_row += 1

    giver_nip_disp = format_nip_label(getattr(handover, 'giver_nip', ''))
    receiver_nip_disp = format_nip_label(getattr(handover, 'receiver_nip', ''))

    info_pairs = [
        ("Hari & Tanggal", format_indo_date_with_day(handover.handover_date), "Lokasi / Tempat", handover.location or 'Asrama BP3 Curug'),
        ("Waktu Pelaksanaan", format_time_str(handover.handover_time), "Keperluan", handover.purpose or '-'),
        ("Pihak Penyerah (Petugas)", f"{handover.giver_name} ({giver_nip_disp})", "No HP Penyerah", handover.giver_phone or '-'),
        ("Pihak Penerima Barang", f"{handover.receiver_name} ({receiver_nip_disp})", "Instansi / No HP", f"{handover.receiver_institution or '-'} / {handover.receiver_phone or '-'}"),
    ]

    for p in info_pairs:
        ws[f'A{current_row}'] = p[0]
        ws[f'A{current_row}'].font = font_meta
        ws.merge_cells(f'B{current_row}:C{current_row}')
        ws[f'B{current_row}'] = p[1]
        ws[f'B{current_row}'].font = font_val

        ws[f'D{current_row}'] = p[2]
        ws[f'D{current_row}'].font = font_meta
        ws.merge_cells(f'E{current_row}:F{current_row}')
        ws[f'E{current_row}'] = p[3]
        ws[f'E{current_row}'].font = font_val

        for c_idx in range(1, 7):
            cell = ws.cell(row=current_row, column=c_idx)
            cell.border = border_cell
            if c_idx in [1, 4]:
                cell.fill = fill_section

        ws.row_dimensions[current_row].height = 19
        current_row += 1

    current_row += 1

    # Row Items Header
    ws.merge_cells(f'A{current_row}:F{current_row}')
    ws[f'A{current_row}'] = "II. DAFTAR RINCIAN BARANG YANG DISERAHTERIMAKAN"
    ws[f'A{current_row}'].font = font_header
    ws[f'A{current_row}'].fill = PatternFill(start_color="334155", end_color="334155", fill_type="solid")
    ws[f'A{current_row}'].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[current_row].height = 20
    current_row += 1

    headers = [("A", "No"), ("B", "Nama Barang / Fasilitas"), ("C", "Jumlah"), ("D", "Satuan"), ("E", "Kondisi"), ("F", "Keterangan")]
    for col_letter, h_text in headers:
        cell = ws[f'{col_letter}{current_row}']
        cell.value = h_text
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border_cell
    ws.row_dimensions[current_row].height = 22
    current_row += 1

    # Items Data
    items = handover.items_list
    total_qty = 0

    for idx, it in enumerate(items, start=1):
        nm = it.get('item_name', '-')
        qty = it.get('quantity', 1)
        try:
            qty_num = int(qty)
        except (ValueError, TypeError):
            qty_num = 1
        total_qty += qty_num
        satuan = it.get('unit', 'Unit')
        kondisi = it.get('condition', 'Baik')
        ket = it.get('notes', '-')

        row_fill = fill_alt if idx % 2 == 0 else PatternFill(fill_type=None)

        ws[f'A{current_row}'] = idx
        ws[f'A{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
        ws[f'B{current_row}'] = nm
        ws[f'B{current_row}'].alignment = Alignment(horizontal="left", vertical="center")
        ws[f'C{current_row}'] = qty_num
        ws[f'C{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
        ws[f'D{current_row}'] = satuan
        ws[f'D{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
        ws[f'E{current_row}'] = kondisi
        ws[f'E{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
        ws[f'F{current_row}'] = ket
        ws[f'F{current_row}'].alignment = Alignment(horizontal="left", vertical="center")

        for col_l in ['A', 'B', 'C', 'D', 'E', 'F']:
            c = ws[f'{col_l}{current_row}']
            c.font = font_cell
            c.border = border_cell
            if row_fill.fill_type:
                c.fill = row_fill

        ws.row_dimensions[current_row].height = 20
        current_row += 1

    # Total Row
    ws[f'A{current_row}'] = ""
    ws[f'B{current_row}'] = "TOTAL KELENGKAPAN BARANG"
    ws[f'B{current_row}'].font = font_cell_bold
    ws[f'C{current_row}'] = total_qty
    ws[f'C{current_row}'].font = font_cell_bold
    ws[f'C{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
    ws[f'D{current_row}'] = f"{len(items)} Jenis"
    ws[f'D{current_row}'].font = font_cell_bold
    ws[f'D{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
    ws[f'E{current_row}'] = ""
    ws[f'F{current_row}'] = ""

    for col_l in ['A', 'B', 'C', 'D', 'E', 'F']:
        c = ws[f'{col_l}{current_row}']
        c.fill = fill_total
        c.border = border_cell
    ws.row_dimensions[current_row].height = 21
    current_row += 2

    # Row Pernyataan
    ws.merge_cells(f'A{current_row}:F{current_row}')
    ws[f'A{current_row}'] = (
        "Pernyataan: Barang-barang di atas telah diserahterimakan dalam keadaan baik dan lengkap. "
        "Selanjutnya barang menjadi tanggung jawab Pihak Kedua untuk digunakan dan dirawat dengan sebaik-baiknya."
    )
    ws[f'A{current_row}'].font = Font(name="Calibri", size=8.5, italic=True, color="334155")
    ws[f'A{current_row}'].alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[current_row].height = 28
    current_row += 2

    # Section Tanda Tangan Tiga Pihak
    # Kolom A-B: Penerima, C-D: Mengetahui Ade Sugandi, E-F: Penyerah
    ws.merge_cells(f'A{current_row}:B{current_row}')
    ws[f'A{current_row}'] = "PIHAK KEDUA (YANG MENERIMA)"
    ws[f'A{current_row}'].font = font_sign_title
    ws[f'A{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'C{current_row}:D{current_row}')
    ws[f'C{current_row}'] = f"MENGETAHUI {handover.head_unit_title or 'KEPALA UNIT ASRAMA'}".upper()
    ws[f'C{current_row}'].font = font_sign_title
    ws[f'C{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'E{current_row}:F{current_row}')
    ws[f'E{current_row}'] = f"Curug, {format_indo_date(handover.handover_date)}"
    ws[f'E{current_row}'].font = font_sign_title
    ws[f'E{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
    current_row += 1

    ws.merge_cells(f'E{current_row}:F{current_row}')
    ws[f'E{current_row}'] = "PIHAK PERTAMA (YANG MENYERAHKAN)"
    ws[f'E{current_row}'].font = font_sign_title
    ws[f'E{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
    current_row += 1

    # Blank row for signature pad / mark
    for _ in range(3):
        ws.row_dimensions[current_row].height = 18
        current_row += 1

    # Names under signature
    receiver_name = handover.receiver_name or '-'
    head_name = handover.head_unit_name or 'ADE SUGANDI'
    giver_name = handover.giver_name or '-'

    ws.merge_cells(f'A{current_row}:B{current_row}')
    ws[f'A{current_row}'] = receiver_name
    ws[f'A{current_row}'].font = font_sign_name
    ws[f'A{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'C{current_row}:D{current_row}')
    ws[f'C{current_row}'] = head_name
    ws[f'C{current_row}'].font = font_sign_name
    ws[f'C{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'E{current_row}:F{current_row}')
    ws[f'E{current_row}'] = giver_name
    ws[f'E{current_row}'].font = font_sign_name
    ws[f'E{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
    current_row += 1

    # Titles/NIP under name (NIP input manual bukan nama jabatan)
    ws.merge_cells(f'A{current_row}:B{current_row}')
    ws[f'A{current_row}'] = format_nip_label(getattr(handover, 'receiver_nip', ''))
    ws[f'A{current_row}'].font = font_sign_sub
    ws[f'A{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'C{current_row}:D{current_row}')
    ws[f'C{current_row}'] = format_nip_label(getattr(handover, 'head_unit_subtext', ''))
    ws[f'C{current_row}'].font = font_sign_sub
    ws[f'C{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'E{current_row}:F{current_row}')
    ws[f'E{current_row}'] = format_nip_label(getattr(handover, 'giver_nip', ''))
    ws[f'E{current_row}'].font = font_sign_sub
    ws[f'E{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def generate_item_handovers_recap_excel_bytes(handovers_qs, search_query='', date_start='', date_end=''):
    """
    Membuat file Excel (.xlsx) Rekapitulasi Berita Acara Serah Terima Barang Asrama.
    """
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Serah Terima"
    ws.views.sheetView[0].showGridLines = True

    # Font definitions
    font_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=9.5, italic=True, color="475569")
    font_filter = Font(name="Calibri", size=9, bold=True, color="0F172A")
    font_header = Font(name="Calibri", size=9.5, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=9, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=9, bold=True, color="0F172A")
    font_cell_center = Font(name="Calibri", size=9, color="0F172A")

    fill_header = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
    fill_alt = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    fill_total = PatternFill(start_color="EFF6FF", end_color="EFF6FF", fill_type="solid")

    thin_side = Side(border_style="thin", color="CBD5E1")
    border_cell = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # Column definition: (Letter, Width)
    cols = [
        ('A', 'No', 6),
        ('B', 'No. BAST', 20),
        ('C', 'Tanggal', 14),
        ('D', 'Waktu', 10),
        ('E', 'Lokasi', 20),
        ('F', 'Pihak Penyerah', 22),
        ('G', 'Jabatan Penyerah', 18),
        ('H', 'Penerima Barang', 22),
        ('I', 'Jabatan Penerima', 18),
        ('J', 'Instansi / Unit', 22),
        ('K', 'No HP Penerima', 15),
        ('L', 'Total Qty', 10),
        ('M', 'Rincian Barang', 36),
        ('N', 'Keperluan', 25),
        ('O', 'Mengetahui Kepala Unit', 20),
        ('P', 'Status TTD', 18),
    ]

    for col_letter, _, w in cols:
        ws.column_dimensions[col_letter].width = w

    # Header section
    last_col = cols[-1][0]
    ws.merge_cells(f'A1:{last_col}1')
    ws['A1'] = "BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN (BP3) CURUG"
    ws['A1'].font = Font(name="Calibri", size=10, bold=True, color="475569")
    ws['A1'].alignment = Alignment(horizontal="center", vertical="center")

    ws.merge_cells(f'A2:{last_col}2')
    ws['A2'] = "REKAPITULASI BERITA ACARA SERAH TERIMA BARANG ASRAMA (BAST)"
    ws['A2'].font = font_title
    ws['A2'].alignment = Alignment(horizontal="center", vertical="center")

    filter_desc = []
    if search_query:
        filter_desc.append(f"Pencarian: \"{search_query}\"")
    if date_start or date_end:
        filter_desc.append(f"Periode: {date_start or 'Awal'} s/d {date_end or 'Sekarang'}")
    filter_text = " | ".join(filter_desc) if filter_desc else "Semua Data Serah Terima Barang"

    ws.merge_cells(f'A3:{last_col}3')
    ws['A3'] = filter_text
    ws['A3'].font = font_filter
    ws['A3'].alignment = Alignment(horizontal="center", vertical="center")

    ws.row_dimensions[1].height = 18
    ws.row_dimensions[2].height = 24
    ws.row_dimensions[3].height = 18

    # Table Header (Row 5)
    header_row = 5
    for col_letter, h_name, _ in cols:
        cell = ws[f'{col_letter}{header_row}']
        cell.value = h_name
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border_cell
    ws.row_dimensions[header_row].height = 26

    # Rows Data
    current_row = 6
    grand_total_qty = 0
    handovers = list(handovers_qs)

    for idx, h in enumerate(handovers, start=1):
        items_desc = []
        for it in h.items_list:
            items_desc.append(f"{it.get('item_name', '')} ({it.get('quantity', 1)} {it.get('unit', 'Unit')})")
        items_text = ", ".join(items_desc)

        qty = h.total_items or 1
        grand_total_qty += qty

        has_giver = bool(h.giver_signature and str(h.giver_signature).strip())
        has_recv = bool(h.receiver_signature and str(h.receiver_signature).strip())
        sig_status = "Lengkap (2 TTD)" if (has_giver and has_recv) else ("TTD Penerima" if has_recv else "Belum Lengkap")

        row_values = [
            (idx, "center"),
            (h.code or '-', "center"),
            (format_indo_date(h.handover_date), "center"),
            (format_time_str(h.handover_time), "center"),
            (h.location or 'Asrama BP3 Curug', "left"),
            (h.giver_name or '-', "left"),
            (h.giver_position or 'Petugas Asrama', "left"),
            (h.receiver_name or '-', "left"),
            (h.receiver_position or '-', "left"),
            (h.receiver_institution or '-', "left"),
            (h.receiver_phone or '-', "center"),
            (qty, "center"),
            (items_text, "left"),
            (h.purpose or '-', "left"),
            (h.head_unit_name or 'ADE SUGANDI', "left"),
            (sig_status, "center"),
        ]

        row_fill = fill_alt if idx % 2 == 0 else PatternFill(fill_type=None)

        for col_idx, (val, align) in enumerate(row_values):
            col_letter = cols[col_idx][0]
            cell = ws[f'{col_letter}{current_row}']
            cell.value = val
            cell.font = font_cell
            cell.alignment = Alignment(horizontal=align, vertical="center")
            cell.border = border_cell
            if row_fill.fill_type:
                cell.fill = row_fill

        ws.row_dimensions[current_row].height = 22
        current_row += 1

    # Total Row
    ws[f'A{current_row}'] = ""
    ws[f'B{current_row}'] = "TOTAL REKAP"
    ws[f'B{current_row}'].font = font_cell_bold
    ws[f'B{current_row}'].alignment = Alignment(horizontal="center", vertical="center")
    ws[f'C{current_row}'] = f"{len(handovers)} Transaksi"
    ws[f'C{current_row}'].font = font_cell_bold
    ws[f'C{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    for col_letter, _, _ in cols[3:11]:
        ws[f'{col_letter}{current_row}'] = ""

    ws[f'L{current_row}'] = grand_total_qty
    ws[f'L{current_row}'].font = font_cell_bold
    ws[f'L{current_row}'].alignment = Alignment(horizontal="center", vertical="center")

    for col_letter, _, _ in cols[12:]:
        ws[f'{col_letter}{current_row}'] = ""

    for col_letter, _, _ in cols:
        cell = ws[f'{col_letter}{current_row}']
        cell.fill = fill_total
        cell.border = border_cell

    ws.row_dimensions[current_row].height = 24
    current_row += 2

    # Signature ADE SUGANDI in recap
    sig_row = current_row
    ws.merge_cells(f'N{sig_row}:P{sig_row}')
    ws[f'N{sig_row}'] = f"Curug, {format_indo_date(timezone.localdate())}"
    ws[f'N{sig_row}'].font = font_cell_bold
    ws[f'N{sig_row}'].alignment = Alignment(horizontal="center", vertical="center")
    sig_row += 1

    ws.merge_cells(f'N{sig_row}:P{sig_row}')
    ws[f'N{sig_row}'] = "Mengetahui, Kepala Unit Asrama"
    ws[f'N{sig_row}'].font = font_cell_bold
    ws[f'N{sig_row}'].alignment = Alignment(horizontal="center", vertical="center")
    sig_row += 4

    ws.merge_cells(f'N{sig_row}:P{sig_row}')
    ws[f'N{sig_row}'] = "ADE SUGANDI"
    ws[f'N{sig_row}'].font = Font(name="Calibri", size=10, bold=True, underline="single", color="0F172A")
    ws[f'N{sig_row}'].alignment = Alignment(horizontal="center", vertical="center")

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
