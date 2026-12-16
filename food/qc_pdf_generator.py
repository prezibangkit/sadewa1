import base64
import io
import os
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape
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
from PIL import Image as PILImage, ImageOps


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


def compress_qc_photo_bytes(raw_file_or_bytes, max_px=960, quality=72):
    """
    Memproses dan mengompresi foto secara lokal (menyesuaikan orientasi EXIF,
    mengubah ke RGB, mengecilkan dimensi ke max_px, dan mengompres ke JPEG ringan)
    agar penyimpanan lokal dan ukuran file PDF tetap kecil.
    """
    if hasattr(raw_file_or_bytes, 'read'):
        try:
            raw_file_or_bytes.seek(0)
        except Exception:
            pass
        raw_bytes = raw_file_or_bytes.read()
    elif isinstance(raw_file_or_bytes, (bytes, bytearray)):
        raw_bytes = bytes(raw_file_or_bytes)
    else:
        return None

    if not raw_bytes:
        return None

    with PILImage.open(io.BytesIO(raw_bytes)) as img:
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass

        if img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info):
            bg = PILImage.new('RGB', img.size, (255, 255, 255))
            rgba = img.convert('RGBA')
            bg.paste(rgba, mask=rgba.split()[3])
            img = bg
        elif img.mode != 'RGB':
            img = img.convert('RGB')

        orig_w, orig_h = img.size
        if orig_w > max_px or orig_h > max_px:
            ratio = min(max_px / float(orig_w), max_px / float(orig_h))
            new_size = (max(1, int(orig_w * ratio)), max(1, int(orig_h * ratio)))
            resample_filter = getattr(PILImage, 'Resampling', PILImage).LANCZOS
            img = img.resize(new_size, resample_filter)

        out_buf = io.BytesIO()
        img.save(out_buf, format='JPEG', quality=quality, optimize=True)
        return out_buf.getvalue()


def get_scaled_flowable_image(image_field_or_path, max_width=250, max_height=110):
    """
    Membuat objek Flowable Image yang diskalakan secara proporsional dan dikompresi
    di memori lokal sehingga foto pasti muncul saat export PDF dengan ukuran file PDF minimal
    dan posisi rata tengah (center).
    """
    if not image_field_or_path:
        return None

    try:
        pil_img = None
        if isinstance(image_field_or_path, (bytes, bytearray)):
            pil_img = PILImage.open(io.BytesIO(bytes(image_field_or_path)))
        elif isinstance(image_field_or_path, (str, os.PathLike)) and os.path.exists(image_field_or_path):
            pil_img = PILImage.open(image_field_or_path)
        elif hasattr(image_field_or_path, 'path'):
            try:
                if os.path.exists(image_field_or_path.path):
                    pil_img = PILImage.open(image_field_or_path.path)
            except Exception:
                pil_img = None

        if pil_img is None and hasattr(image_field_or_path, 'open'):
            image_field_or_path.open('rb')
            img_data = image_field_or_path.read()
            pil_img = PILImage.open(io.BytesIO(img_data))

        if pil_img is None:
            return None

        with pil_img:
            try:
                pil_img = ImageOps.exif_transpose(pil_img)
            except Exception:
                pass

            orig_w, orig_h = pil_img.size
            if orig_w <= 0 or orig_h <= 0:
                return None

            # Hitung ukuran tampilan pada dokumen PDF (dalam satuan point)
            ratio = min(max_width / float(orig_w), max_height / float(orig_h))
            display_w = max(1.0, orig_w * ratio)
            display_h = max(1.0, orig_h * ratio)

            # Konversi ke RGB agar kompatibel penuh dengan ReportLab PDF
            if pil_img.mode in ('RGBA', 'LA') or (pil_img.mode == 'P' and 'transparency' in pil_img.info):
                bg = PILImage.new('RGB', pil_img.size, (255, 255, 255))
                rgba = pil_img.convert('RGBA')
                bg.paste(rgba, mask=rgba.split()[3])
                rgb_img = bg
            elif pil_img.mode != 'RGB':
                rgb_img = pil_img.convert('RGB')
            else:
                rgb_img = pil_img.copy()

            # Resize piksel gambar ke ~2x ukuran tampil PDF (~150 DPI) agar PDF sangat ringan namun tetap tajam
            target_px_w = max(1, int(round(display_w * 2.2)))
            target_px_h = max(1, int(round(display_h * 2.2)))
            if orig_w > target_px_w or orig_h > target_px_h:
                resample_filter = getattr(PILImage, 'Resampling', PILImage).LANCZOS
                rgb_img = rgb_img.resize((target_px_w, target_px_h), resample_filter)

            img_buf = io.BytesIO()
            rgb_img.save(img_buf, format='JPEG', quality=72, optimize=True)
            img_buf.seek(0)

            flowable = Image(img_buf, width=display_w, height=display_h)
            flowable.hAlign = 'CENTER'
            return flowable
    except Exception as e:
        print("Gagal membuat flowable image:", e)

    return None


def get_kanit_signature_image_path():
    """Mencari path file tanda tangan resmi bawaan Kepala Unit Asrama."""
    from .models import FoodQCSetting
    return FoodQCSetting.get_default_kanit_signature_path()


def generate_food_qc_pdf_bytes(inspection):
    """
    Menghasilkan berkas PDF Quality Control (QC) Permakanan Peserta Diklat:
    - Format persis sesuai lembar inspeksi resmi BP3 Curug
    - Memuat informasi produk, sesi waktu makan, dan petugas QC
    - Tabel 11 poin inspeksi (Sensory & Organoleptik, Fisik & Higiene, Pengemasan)
      dengan kolom STATUS yang hanya menampilkan status yang di-checklist saja
    - Foto Dokumentasi 1 & 2 ditampilkan rata tengah (center) dan terkompresi lokal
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

    # 3. Tabel 11 Poin Inspeksi (Kolom STATUS hanya menampilkan opsi yang di-checklist)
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
            return Paragraph("<font color='#0284C7'><font name='ZapfDingbats'>4</font> <b>L (Lolos)</b></font>", style_cell_center)
        else:
            return Paragraph("<font color='#E11D48'><font name='ZapfDingbats'>8</font> <b>G (Gagal)</b></font>", style_cell_center)

    structured_categories = inspection.get_structured_items()
    row_idx = 1
    category_rows = []

    for cat in structured_categories:
        cat_num_esc = xml_escape(str(cat.get('category_num') or ''))
        cat_name_esc = xml_escape(str(cat.get('category_name') or ''))
        table_data.append([
            Paragraph(f"<b>{cat_num_esc}</b>", style_cat_header),
            Paragraph(f"<b>{cat_name_esc}</b>", style_cat_header),
            "",
            "",
            "",
        ])
        category_rows.append(row_idx)
        row_idx += 1

        for item in cat.get('items', []):
            notes_raw = item.get('notes') or "-"
            item_no_esc = xml_escape(str(item.get('no') or ''))
            item_name_esc = xml_escape(str(item.get('name') or ''))
            item_target_esc = xml_escape(str(item.get('target') or '')).replace('\n', '<br/>')
            notes_esc = xml_escape(str(notes_raw)).replace('\n', '<br/>')
            table_data.append([
                Paragraph(item_no_esc, style_cell_center),
                Paragraph(item_name_esc, style_cell),
                Paragraph(item_target_esc, style_cell),
                render_status_pill(item.get('status', 'L')),
                Paragraph(notes_esc, style_cell),
            ])
            row_idx += 1

    if len(table_data) == 1:
        table_data.append([
            Paragraph("-", style_cell_center),
            Paragraph("Belum ada kategori &amp; poin inspeksi aktif.", style_cell),
            Paragraph("-", style_cell),
            Paragraph("-", style_cell_center),
            Paragraph("-", style_cell),
        ])

    qc_table = Table(table_data, colWidths=[26, 130, 195, 64, 130])
    ts = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, -1), 0.75, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (3, 1), (3, -1), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]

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

    # 4. Foto Dokumentasi (Dibuat Rata Tengah / Center)
    story.append(Paragraph("<b>FOTO DOKUMENTASI</b>", style_section_title))
    story.append(Spacer(1, 3))

    flowable_p1 = get_scaled_flowable_image(inspection.photo_1, max_width=250, max_height=110)
    flowable_p2 = get_scaled_flowable_image(inspection.photo_2, max_width=250, max_height=110)

    photo_header_row = [
        Paragraph("<font size=7.5 color='#475569'><b>Foto Dokumentasi 1</b></font>", style_cell_center),
        Paragraph("<font size=7.5 color='#475569'><b>Foto Dokumentasi 2</b></font>", style_cell_center),
    ]
    photo_content_row = [
        flowable_p1 if flowable_p1 else Paragraph("<font color='#94A3B8'><i>(Belum ada foto 1)</i></font>", style_cell_center),
        flowable_p2 if flowable_p2 else Paragraph("<font color='#94A3B8'><i>(Belum ada foto 2)</i></font>", style_cell_center),
    ]

    photo_table = Table([photo_header_row, photo_content_row], colWidths=[272.5, 272.5])
    photo_table.hAlign = 'CENTER'
    photo_table.setStyle(TableStyle([
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#F1F5F9')),
        ('BACKGROUND', (0, 1), (-1, 1), colors.HexColor('#F8FAFC')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, 0), 3),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 3),
        ('TOPPADDING', (0, 1), (-1, 1), 6),
        ('BOTTOMPADDING', (0, 1), (-1, 1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(photo_table)
    story.append(Spacer(1, 4))

    # 5. Kolom Tanda Tangan: Kiri (Mengetahui / Kepala Unit Asrama) & Kanan (Petugas QC) — dapat dikelola Super Admin
    from .models import FoodQCSetting
    qc_setting = FoodQCSetting.get_settings()

    left_sign_block = Paragraph("", style_cell)
    if qc_setting.show_kanit_block:
        kanit_sig_src = qc_setting.get_kanit_signature_source()
        kanit_sig_flowable = (
            get_scaled_flowable_image(kanit_sig_src, max_width=95, max_height=40)
            if kanit_sig_src
            else None
        )
        if not kanit_sig_flowable:
            kanit_sig_flowable = Spacer(1, 40)

        kanit_prefix = (qc_setting.kanit_prefix or '').strip()
        kanit_title = (qc_setting.kanit_title or 'Kepala Unit Asrama').strip()
        kanit_name = (qc_setting.kanit_name or 'ADE SUGANDI').strip()
        kanit_nip = qc_setting.formatted_kanit_nip

        if kanit_prefix:
            left_header_html = f"{xml_escape(kanit_prefix)}<br/><b>{xml_escape(kanit_title)}</b>"
        else:
            left_header_html = f"<br/><b>{xml_escape(kanit_title)}</b>"

        left_name_html = f"<b>( {xml_escape(kanit_name.upper())} )</b>"
        if kanit_nip:
            left_name_html += f"<br/><font size=7 color='#475569'>{xml_escape(kanit_nip)}</font>"

        left_sign_block = [
            Paragraph(left_header_html, style_sign_center),
            Spacer(1, 1),
            kanit_sig_flowable,
            Spacer(1, 1),
            Paragraph(left_name_html, style_sign_center),
        ]

    right_sign_block = Paragraph("", style_cell)
    if qc_setting.show_inspector_block:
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

        inspector_title = (qc_setting.inspector_title or 'Petugas Quality Control').strip()
        inspector_name_display = (
            (inspection.inspector_name or '').strip()
            or (qc_setting.inspector_default_name or '').strip()
            or (inspection.inspector.full_name if inspection.inspector else '')
            or "Petugas QC"
        )

        right_sign_block = [
            Paragraph(f"<br/><b>{xml_escape(inspector_title)},</b>", style_sign_center),
            Spacer(1, 1),
            sig_flowable,
            Spacer(1, 1),
            Paragraph(f"<b>( {xml_escape(inspector_name_display.upper())} )</b>", style_sign_center),
        ]

    if qc_setting.show_kanit_block or qc_setting.show_inspector_block:
        sign_table = Table(
            [[left_sign_block, Paragraph("", style_cell), right_sign_block]],
            colWidths=[215, 115, 215],
        )
        sign_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('ALIGN', (0, 0), (0, 0), 'CENTER'),
            ('ALIGN', (2, 0), (2, 0), 'CENTER'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        story.append(KeepTogether([sign_table]))

    # Build PDF
    doc.build(story, canvasmaker=QCNumberedCanvas)
    return buf.getvalue()


def save_food_qc_pdf_file(inspection):
    """Menyimpan berkas PDF ke model FoodQCInspection (menghapus file lama jika ada agar hemat ruang lokal)."""
    pdf_bytes = generate_food_qc_pdf_bytes(inspection)
    date_code = inspection.date.strftime('%Y%m%d') if hasattr(inspection.date, 'strftime') else str(inspection.date).replace('-', '')
    clean_meal = str(inspection.meal_time).lower()
    filename = f"QC_{clean_meal}_{date_code}_{inspection.id}.pdf"

    if inspection.pdf_file:
        try:
            old_path = inspection.pdf_file.path
            if os.path.exists(old_path):
                os.remove(old_path)
        except Exception:
            pass

    inspection.pdf_file.save(filename, ContentFile(pdf_bytes), save=False)
    inspection.pdf_updated_at = timezone.now()
    inspection.save(update_fields=['pdf_file', 'pdf_updated_at', 'updated_at'])
    return inspection
