import base64
import io
import os
from datetime import datetime
from django.utils import timezone
from django.conf import settings
from django.core.files.base import ContentFile

from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, KeepTogether, Image
)
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.pdfgen import canvas
from PIL import Image as PILImage


class QCNumberedCanvas(canvas.Canvas):
    """Canvas kustom untuk mencantumkan nomor halaman dan watermark resmi."""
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
        self.setFont("Helvetica", 7.5)
        self.setFillColor(colors.HexColor('#64748B'))
        page_str = f"Halaman {self._pageNumber} dari {page_count}"
        self.drawRightString(A4[0] - 25, 12, page_str)
        self.drawString(25, 12, "Sistem SADEWA - Quality Control Permakanan BP3 Curug")
        self.restoreState()


def get_scaled_flowable_image(image_field_or_path, max_width=255, max_height=125):
    """Membuat objek Flowable Image yang diskalakan secara proporsional dari ImageField atau path fisik."""
    if not image_field_or_path:
        return None

    try:
        if hasattr(image_field_or_path, 'path') and os.path.exists(image_field_or_path.path):
            img_path = image_field_or_path.path
            with PILImage.open(img_path) as pil_img:
                orig_w, orig_h = pil_img.size
            if orig_w <= 0 or orig_h <= 0:
                return None
            ratio = min(max_width / orig_w, max_height / orig_h)
            new_w = max(1, orig_w * ratio)
            new_h = max(1, orig_h * ratio)
            flowable = Image(img_path, width=new_w, height=new_h)
            flowable.hAlign = 'CENTER'
            return flowable
    except Exception as e:
        print("Gagal membuat flowable image:", e)

    return None


def generate_food_qc_pdf_bytes(inspection):
    """
    Menghasilkan berkas PDF Quality Control (QC) Permakanan Peserta Diklat:
    - Format persis sesuai lembar inspeksi resmi BP3 Curug
    - Memuat informasi produk, sesi waktu makan, dan petugas QC
    - Tabel 11 poin inspeksi (Sensory & Organoleptik, Fisik & Higiene, Pengemasan)
    - Foto Dokumentasi 1 & 2
    - Tanda tangan petugas Quality Control
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=25,
        rightMargin=25,
        topMargin=20,
        bottomMargin=20,
    )

    styles = getSampleStyleSheet()

    # Gaya teks
    style_title = ParagraphStyle(
        'QCTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=12,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_subtitle = ParagraphStyle(
        'QCSubtitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=13,
        leading=15,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_info_label = ParagraphStyle(
        'QCInfoLabel',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=7,
        leading=8.5,
        textColor=colors.HexColor('#64748B'),
    )
    style_info_val = ParagraphStyle(
        'QCInfoVal',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=10.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_th = ParagraphStyle(
        'QCTH',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=9.5,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_cat_header = ParagraphStyle(
        'QCCatHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8,
        leading=9.5,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_cell = ParagraphStyle(
        'QCCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=9,
        textColor=colors.HexColor('#1E293B'),
    )
    style_cell_center = ParagraphStyle(
        'QCCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=7.5,
        leading=9,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E293B'),
    )
    style_footnote = ParagraphStyle(
        'QCFootnote',
        parent=styles['Normal'],
        fontName='Helvetica-Oblique',
        fontSize=7,
        leading=8.5,
        textColor=colors.HexColor('#64748B'),
    )
    style_section_title = ParagraphStyle(
        'QCSectionTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=10,
        textColor=colors.HexColor('#1E3A8A'),
    )
    style_sign_center = ParagraphStyle(
        'QCSignCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        leading=10,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []

    # 1. Judul Header Dokumen
    story.append(Paragraph("QUALITY CONTROL PERMAKANAN PESERTA DIKLAT", style_title))
    story.append(Spacer(1, 2))
    story.append(Paragraph("BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG", style_subtitle))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1E3A8A'), spaceBefore=4, spaceAfter=6))

    # 2. Kotak Informasi Pemeriksaan (2x2 Grid)
    # Format Tanggal / Waktu: e.g. 01/07/2026, 11.54 (Siang)
    if hasattr(inspection.date, 'strftime'):
        date_str = inspection.date.strftime('%d/%m/%Y')
    else:
        date_str = str(inspection.date)

    if hasattr(inspection.inspection_time, 'strftime'):
        time_str = inspection.inspection_time.strftime('%H.%M')
    elif inspection.inspection_time:
        time_str = str(inspection.inspection_time)[:5].replace(':', '.')
    else:
        time_str = '-'

    meal_str = inspection.get_meal_time_display() if hasattr(inspection, 'get_meal_time_display') else inspection.meal_time
    datetime_display = f"{date_str}, {time_str} ({meal_str})"

    info_data = [
        [
            [
                Paragraph("NAMA PRODUK (MENU)", style_info_label),
                Spacer(1, 1),
                Paragraph(inspection.menu_name or "-", style_info_val),
            ],
            [
                Paragraph("TANGGAL / WAKTU", style_info_label),
                Spacer(1, 1),
                Paragraph(datetime_display, style_info_val),
            ],
        ],
        [
            [
                Paragraph("JUMLAH SAMPEL", style_info_label),
                Spacer(1, 1),
                Paragraph(str(inspection.sample_count), style_info_val),
            ],
            [
                Paragraph("PETUGAS QC", style_info_label),
                Spacer(1, 1),
                Paragraph(inspection.inspector_name or "-", style_info_val),
            ],
        ],
    ]

    info_table = Table(info_data, colWidths=[270, 275])
    info_table.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.75, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(info_table)
    story.append(Spacer(1, 5))

    # 3. Tabel 11 Poin Inspeksi
    # Kolom: NO (26), KATEGORI & POIN INSPEKSI (130), STANDAR KUALITAS (TARGET) (195), STATUS (64), CATATAN (130) -> Total 545
    table_data = [
        [
            Paragraph("<b>NO</b>", style_th),
            Paragraph("<b>KATEGORI &amp; POIN INSPEKSI</b>", style_th),
            Paragraph("<b>STANDAR KUALITAS (TARGET)</b>", style_th),
            Paragraph("<b>STATUS</b>", style_th),
            Paragraph("<b>CATATAN</b>", style_th),
        ]
    ]

    def render_status_pill(status_code):
        if status_code == 'L':
            return Paragraph("<font color='#0284C7'><b>(●) L</b></font>&nbsp;&nbsp;<font color='#94A3B8'>(○) G</font>", style_cell_center)
        else:
            return Paragraph("<font color='#94A3B8'>(○) L</font>&nbsp;&nbsp;<font color='#E11D48'><b>(●) G</b></font>", style_cell_center)

    structured_categories = inspection.get_structured_items()
    row_idx = 1
    category_rows = []

    for cat in structured_categories:
        # Baris Header Kategori (Roman Numeral)
        table_data.append([
            Paragraph(f"<b>{cat['category_num']}</b>", style_cat_header),
            Paragraph(f"<b>{cat['category_name']}</b>", style_cat_header),
            "",
            "",
            "",
        ])
        category_rows.append(row_idx)
        row_idx += 1

        # Baris Item Pemeriksaan
        for item in cat['items']:
            notes_text = item['notes'] or "-"
            table_data.append([
                Paragraph(item['no'], style_cell_center),
                Paragraph(item['name'], style_cell),
                Paragraph(item['target'], style_cell),
                render_status_pill(item['status']),
                Paragraph(notes_text, style_cell),
            ])
            row_idx += 1

    qc_table = Table(table_data, colWidths=[26, 130, 195, 64, 130])
    ts = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, -1), 0.75, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]

    # Style untuk baris header kategori
    for r in category_rows:
        ts.append(('SPAN', (1, r), (-1, r)))
        ts.append(('BACKGROUND', (0, r), (-1, r), colors.HexColor('#F1F5F9')))
        ts.append(('TOPPADDING', (0, r), (-1, r), 2.5))
        ts.append(('BOTTOMPADDING', (0, r), (-1, r), 2.5))

    qc_table.setStyle(TableStyle(ts))
    story.append(qc_table)
    story.append(Spacer(1, 3))

    # Keterangan Status Footnote
    story.append(Paragraph("*Keterangan Status: <font color='#0284C7'><b>L = Lolos</b></font> / <font color='#E11D48'><b>G = Gagal</b></font>", style_footnote))
    story.append(Spacer(1, 4))

    # 4. Foto Dokumentasi & Tanda Tangan (Wrapped neatly)
    # Section Title Foto Dokumentasi
    story.append(Paragraph("<b>FOTO DOKUMENTASI</b>", style_section_title))
    story.append(Spacer(1, 3))

    flowable_p1 = get_scaled_flowable_image(inspection.photo_1, max_width=255, max_height=110)
    flowable_p2 = get_scaled_flowable_image(inspection.photo_2, max_width=255, max_height=110)

    p1_box = [
        Paragraph("<font size=7 color='#64748B'><b>Foto 1:</b></font>", style_cell),
        Spacer(1, 1),
        flowable_p1 if flowable_p1 else Paragraph("<font color='#94A3B8'><i>(Belum ada foto 1)</i></font>", style_cell_center),
    ]

    p2_box = [
        Paragraph("<font size=7 color='#64748B'><b>Foto 2:</b></font>", style_cell),
        Spacer(1, 1),
        flowable_p2 if flowable_p2 else Paragraph("<font color='#94A3B8'><i>(Belum ada foto 2)</i></font>", style_cell_center),
    ]

    photo_table = Table([[p1_box, p2_box]], colWidths=[270, 275])
    photo_table.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 3),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(photo_table)
    story.append(Spacer(1, 4))

    # 5. Kolom Tanda Tangan Petugas QC (Sisi Kanan)
    sig_flowable = None
    if inspection.signature_data:
        try:
            raw_sig = inspection.signature_data
            if 'base64,' in raw_sig:
                raw_sig = raw_sig.split('base64,', 1)[1]
            img_bytes = base64.b64decode(raw_sig.strip())
            sig_flowable = Image(io.BytesIO(img_bytes), width=85, height=40)
            sig_flowable.hAlign = 'CENTER'
        except Exception as e:
            print("Gagal decode signature QC:", e)
            sig_flowable = None

    if not sig_flowable:
        sig_flowable = Spacer(1, 40)

    inspector_name_display = inspection.inspector_name or (
        inspection.inspector.full_name if inspection.inspector else "Petugas QC"
    )

    sign_block = [
        Paragraph("<b>Petugas Quality Control,</b>", style_sign_center),
        Spacer(1, 1),
        sig_flowable,
        Spacer(1, 1),
        Paragraph(f"<b>( {inspector_name_display.upper()} )</b>", style_sign_center),
    ]

    sign_table = Table([[Paragraph("", style_cell), sign_block]], colWidths=[340, 205])
    sign_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))
    story.append(sign_table)

    # Build PDF
    doc.build(story, canvasmaker=QCNumberedCanvas)
    return buf.getvalue()


def save_food_qc_pdf_file(inspection):
    """Menyimpan berkas PDF ke model FoodQCInspection."""
    pdf_bytes = generate_food_qc_pdf_bytes(inspection)
    date_code = inspection.date.strftime('%Y%m%d') if hasattr(inspection.date, 'strftime') else str(inspection.date).replace('-', '')
    clean_meal = str(inspection.meal_time).lower()
    filename = f"QC_{clean_meal}_{date_code}_{inspection.id}.pdf"

    inspection.pdf_file.save(filename, ContentFile(pdf_bytes), save=False)
    inspection.pdf_updated_at = timezone.now()
    inspection.save(update_fields=['pdf_file', 'pdf_updated_at', 'updated_at'])
    return inspection
