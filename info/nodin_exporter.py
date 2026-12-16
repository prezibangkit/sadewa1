import base64
import io
import os
from xml.sax.saxutils import escape as xml_escape

from django.conf import settings
from PIL import Image as PILImage

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from reportlab.platypus import Flowable, Image as RLImage, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from docx import Document as DocxDocument
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

from .handover_doc_generator import get_default_kanit_signature_path, make_image_transparent_io
from .models import NotaDinasSetting
from .nodin_service import DEFAULT_NODIN_PLACE, format_nodin_place_date


def get_default_unit_asrama_logo_path():
    base_dir = str(settings.BASE_DIR)
    candidates = [
        os.path.join(base_dir, 'static', 'image', 'logo_unit_asrama.png'),
        os.path.join(base_dir, 'static', 'image', 'logo_unit_asrama.PNG'),
        os.path.join(base_dir, 'static', 'logo_unit_asrama.png'),
        os.path.join(base_dir, 'staticfiles', 'image', 'logo_unit_asrama.png'),
    ]
    static_root = getattr(settings, 'STATIC_ROOT', None)
    if static_root:
        candidates.append(os.path.join(str(static_root), 'image', 'logo_unit_asrama.png'))
    candidates.append(os.path.join(base_dir, 'static', 'image', 'logo1.png'))

    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def get_default_unit_asrama_logo_version():
    """Token versi berbasis mtime & ukuran file logo_unit_asrama.png agar browser selalu memuat logo terbaru."""
    path = get_default_unit_asrama_logo_path()
    if not path:
        return '0'
    try:
        st = os.stat(path)
        return f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        return '0'


def _decode_b64_bytes(b64_str):
    if not b64_str or not str(b64_str).strip():
        return None
    try:
        raw = str(b64_str).strip()
        if 'base64,' in raw:
            raw = raw.split('base64,', 1)[1]
        return base64.b64decode(raw)
    except Exception:
        return None


def _get_field(obj, name, default=''):
    if isinstance(obj, dict):
        val = obj.get(name, default)
    else:
        val = getattr(obj, name, default)
    return default if val is None else val


def _resolve_place_date_line(nodin):
    """Menentukan baris Tempat, Tanggal dan Tahun Surat Terbit (mis. 'Curug, 02 Desember 2026')."""
    explicit = str(_get_field(nodin, 'letter_place_date', '')).strip()
    if explicit:
        return explicit
    place = str(_get_field(nodin, 'letter_place', '')).strip()
    if not place:
        try:
            setting = NotaDinasSetting.get_settings()
            place = (setting.default_letter_place or '').strip()
        except Exception:
            place = ''
    if not place:
        place = DEFAULT_NODIN_PLACE
    letter_date = _get_field(nodin, 'letter_date', None)
    return format_nodin_place_date(place, letter_date)


def _resolve_kop_logo_bytes(nodin):
    show_kop = _get_field(nodin, 'show_kop_logo', True)
    if not show_kop:
        return None

    custom_b64 = _get_field(nodin, 'custom_kop_logo', '')
    raw = _decode_b64_bytes(custom_b64)
    if raw:
        return raw

    try:
        setting = NotaDinasSetting.get_settings()
        if setting.default_kop_logo:
            raw = _decode_b64_bytes(setting.default_kop_logo)
            if raw:
                return raw
    except Exception:
        pass

    path = get_default_unit_asrama_logo_path()
    if path and os.path.exists(path):
        with open(path, 'rb') as f:
            return f.read()
    return None


def _resolve_signature_bytes(nodin):
    sig_type = str(_get_field(nodin, 'head_signature_type', 'official') or 'official').strip().lower()
    if sig_type == 'none':
        return None

    if sig_type in ('direct', 'upload'):
        raw = _decode_b64_bytes(_get_field(nodin, 'head_unit_signature', ''))
        if raw:
            return make_image_transparent_io(raw) or raw
        return None

    # 'official': cek kustom pada surat, lalu default setting, lalu file static ttd_kepala_asrama_transparent.png
    raw = _decode_b64_bytes(_get_field(nodin, 'head_unit_signature', ''))
    if raw:
        return make_image_transparent_io(raw) or raw

    try:
        setting = NotaDinasSetting.get_settings()
        if setting.default_head_signature:
            raw_set = _decode_b64_bytes(setting.default_head_signature)
            if raw_set:
                return make_image_transparent_io(raw_set) or raw_set
    except Exception:
        pass

    path = get_default_kanit_signature_path()
    if path and os.path.exists(path):
        return make_image_transparent_io(path)
    return None


def _normalize_table_data(nodin):
    raw_headers = _get_field(nodin, 'table_headers', [])
    raw_rows = _get_field(nodin, 'table_rows', [])

    headers = [str(h or '').strip() for h in raw_headers] if isinstance(raw_headers, list) else []
    rows = []
    if isinstance(raw_rows, list):
        for r in raw_rows:
            if isinstance(r, list):
                rows.append([str(c if c is not None else '') for c in r])

    col_count = len(headers)
    if col_count == 0 and rows:
        col_count = max(len(r) for r in rows)
        headers = [f'KOLOM {i + 1}' for i in range(col_count)]

    normalized_rows = []
    for r in rows:
        padded = list(r[:col_count])
        while len(padded) < col_count:
            padded.append('')
        normalized_rows.append(padded)

    return headers, normalized_rows


def _compute_column_weights(headers, rows):
    """Menghitung proporsi lebar kolom secara cerdas berdasarkan label header & panjang isi."""
    col_count = len(headers)
    if col_count == 0:
        return []
    weights = []
    for idx, h in enumerate(headers):
        hl = h.strip().lower()
        if idx == 0 and hl in ('no', 'no.', '#'):
            weights.append(0.8)
        elif hl in ('jumlah', 'qty', 'jml', 'satuan', 'unit', 'durasi (jam)'):
            weights.append(1.5)
        elif hl in ('status', 'kondisi', 'tanggal', 'hasil qc'):
            weights.append(2.2)
        else:
            max_len = max([len(h)] + [len(r[idx]) for r in rows if idx < len(r)])
            weights.append(max(2.5, min(6.5, max_len / 7.5)))
    total = sum(weights) or 1.0
    return [w / total for w in weights]


# Skala konversi kanvas editor (~708 px area konten A4) ke A4 usable width (17.0 cm)
EDITOR_PX_TO_CM = 17.0 / 708.0


def _get_int_field(nodin, name, default, min_v, max_v):
    raw = _get_field(nodin, name, default)
    try:
        val = int(round(float(raw)))
    except (ValueError, TypeError):
        val = default
    return max(min_v, min(max_v, val))


def _get_image_size_by_width(img_bytes, target_width_cm, max_height_cm=11.0):
    try:
        with PILImage.open(io.BytesIO(img_bytes)) as im:
            w, h = im.size
            if w <= 0 or h <= 0:
                return target_width_cm, target_width_cm * 0.4
            ratio = w / float(h)
            target_w = max(1.0, float(target_width_cm))
            target_h = target_w / ratio
            if target_h > max_height_cm:
                target_h = max_height_cm
                target_w = target_h * ratio
            return target_w, target_h
    except Exception:
        return target_width_cm, target_width_cm * 0.4


class PositionedImageFlowable(Flowable):
    """Flowable gambar PDF yang menghormati ukuran serta offset X/Y hasil drag-and-drop dari editor."""
    def __init__(self, img_bytes, width_pt, height_pt, offset_x_pt=0.0, offset_y_pt=0.0, container_w_pt=None):
        super().__init__()
        self.img_bytes = img_bytes
        self.img_w = float(width_pt)
        self.img_h = float(height_pt)
        self.offset_x = float(offset_x_pt)
        self.offset_y = float(offset_y_pt)
        self.container_w = float(container_w_pt) if container_w_pt is not None else float(width_pt)

    def wrap(self, availWidth, availHeight):
        box_w = min(self.container_w, availWidth) if availWidth else self.container_w
        self._box_w = box_w
        return box_w, self.img_h

    def draw(self):
        box_w = getattr(self, '_box_w', self.container_w)
        x = (box_w - self.img_w) / 2.0 + self.offset_x
        y = -self.offset_y
        reader = ImageReader(io.BytesIO(self.img_bytes))
        self.canv.drawImage(
            reader,
            x,
            y,
            width=self.img_w,
            height=self.img_h,
            preserveAspectRatio=True,
            mask='auto',
        )


class PositionedFlowableBlock(Flowable):
    """
    Flowable blok teks/paragraf PDF (mis. blok Tembusan) yang menghormati lebar serta
    offset X/Y hasil drag-and-drop dari editor NODIN.
    - offset_x positif menggeser ke kanan; negatif ke kiri.
    - offset_y positif menggeser ke bawah; negatif menggeser ke atas (mis. sejajar blok TTD)
      tanpa memaksa halaman kosong ekstra.
    """
    def __init__(self, flowables, block_w_pt, offset_x_pt=0.0, offset_y_pt=0.0):
        super().__init__()
        self.flowables = list(flowables or [])
        self.block_w = float(block_w_pt)
        self.offset_x = float(offset_x_pt)
        self.offset_y = float(offset_y_pt)
        self._measured = []
        self._total_h = 0.0
        self._eff_h = 0.0
        self._avail_w = float(block_w_pt)

    def wrap(self, availWidth, availHeight):
        avail_w = float(availWidth) if availWidth else self.block_w
        inner_w = max(2.0 * cm, min(self.block_w, avail_w))
        measured = []
        total_h = 0.0
        for fl in self.flowables:
            fw, fh = fl.wrap(inner_w, availHeight)
            measured.append((fl, fw, fh))
            total_h += fh
        self._measured = measured
        self._total_h = total_h
        self._avail_w = avail_w
        if self.offset_y < 0:
            self._eff_h = max(0.0, total_h + self.offset_y)
        else:
            self._eff_h = total_h + self.offset_y
        self.width = avail_w
        self.height = self._eff_h
        return avail_w, self._eff_h

    def draw(self):
        x = max(-1.8 * cm, min(self._avail_w - 2.0 * cm, self.offset_x))
        y = self._eff_h - self.offset_y
        for fl, _, fh in self._measured:
            y -= fh
            fl.drawOn(self.canv, x, y)


def _get_image_aspect_size(img_bytes, max_width_cm, max_height_cm):
    try:
        with PILImage.open(io.BytesIO(img_bytes)) as im:
            w, h = im.size
            if w <= 0 or h <= 0:
                return max_width_cm, max_height_cm
            ratio = w / float(h)
            target_w = max_width_cm
            target_h = target_w / ratio
            if target_h > max_height_cm:
                target_h = max_height_cm
                target_w = target_h * ratio
            return target_w, target_h
    except Exception:
        return max_width_cm, max_height_cm


class NodinNumberedCanvas(canvas.Canvas):
    """Canvas PDF Nota Dinas dengan footer resmi Portal SADEWA dan nomor halaman."""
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
            self._draw_footer(num_pages)
            super().showPage()
        super().save()

    def _draw_footer(self, page_count):
        page_num = self._pageNumber
        self.saveState()
        self.setStrokeColor(colors.HexColor('#E2E8F0'))
        self.setLineWidth(0.5)
        self.line(2.0 * cm, 1.45 * cm, A4[0] - 2.0 * cm, 1.45 * cm)
        self.setFont('Helvetica', 7.5)
        self.setFillColor(colors.HexColor('#64748B'))
        self.drawString(2.0 * cm, 1.05 * cm, 'Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug')
        self.drawRightString(A4[0] - 2.0 * cm, 1.05 * cm, f'Halaman {page_num} dari {page_count}')
        self.restoreState()


def generate_nodin_pdf_bytes(nodin):
    """Menghasilkan berkas PDF Nota Dinas (A4) sesuai template resmi Unit Asrama BP3 Curug."""
    buf = io.BytesIO()
    margin_lr = 2.0 * cm
    usable_w = A4[0] - (2 * margin_lr)

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=margin_lr,
        rightMargin=margin_lr,
        topMargin=1.4 * cm,
        bottomMargin=2.0 * cm,
        title=str(_get_field(nodin, 'nomor_surat', 'Nota Dinas')),
    )

    styles = getSampleStyleSheet()
    style_title = ParagraphStyle(
        'NodinTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=14,
        leading=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_nomor = ParagraphStyle(
        'NodinNomor',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10.5,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_meta = ParagraphStyle(
        'NodinMeta',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10.5,
        leading=14.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor('#0F172A'),
    )
    style_body = ParagraphStyle(
        'NodinBody',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10.5,
        leading=15,
        alignment=TA_JUSTIFY,
        textColor=colors.HexColor('#0F172A'),
    )
    style_th = ParagraphStyle(
        'NodinTH',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=12.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_td = ParagraphStyle(
        'NodinTD',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9.5,
        leading=13,
        alignment=TA_LEFT,
        textColor=colors.HexColor('#0F172A'),
    )
    style_td_center = ParagraphStyle(
        'NodinTDCenter',
        parent=style_td,
        alignment=TA_CENTER,
    )
    style_sig_center = ParagraphStyle(
        'NodinSigCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10.5,
        leading=14,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_tembusan = ParagraphStyle(
        'NodinTembusan',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=9.5,
        leading=13.5,
        alignment=TA_LEFT,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []

    # 1. Kop Logo Unit Asrama (mendukung ukuran & posisi drag-and-drop)
    kop_bytes = _resolve_kop_logo_bytes(nodin)
    if kop_bytes:
        kop_w_px = _get_int_field(nodin, 'kop_logo_width', 380, 60, 680)
        kop_x_px = _get_int_field(nodin, 'kop_logo_offset_x', 0, -350, 350)
        kop_y_px = _get_int_field(nodin, 'kop_logo_offset_y', 0, -150, 350)
        logo_w_cm, logo_h_cm = _get_image_size_by_width(kop_bytes, kop_w_px * EDITOR_PX_TO_CM, max_height_cm=10.5)
        story.append(
            PositionedImageFlowable(
                kop_bytes,
                width_pt=logo_w_cm * cm,
                height_pt=logo_h_cm * cm,
                offset_x_pt=kop_x_px * EDITOR_PX_TO_CM * cm,
                offset_y_pt=kop_y_px * EDITOR_PX_TO_CM * cm,
                container_w_pt=usable_w,
            )
        )
        story.append(Spacer(1, 0.35 * cm))

    # 2. Judul & Nomor Surat
    letter_title = str(_get_field(nodin, 'letter_title', 'N  O  T  A    –    D  I  N  A  S')).strip()
    nomor_label = str(_get_field(nodin, 'nomor_label', 'Nomor')).strip()
    nomor_surat = str(_get_field(nodin, 'nomor_surat', '')).strip()

    if letter_title:
        story.append(Paragraph(f"<u><b>{xml_escape(letter_title)}</b></u>", style_title))
        story.append(Spacer(1, 0.12 * cm))
    if nomor_surat or nomor_label:
        nomor_line = f"{xml_escape(nomor_label)}  : {xml_escape(nomor_surat)}" if nomor_label else xml_escape(nomor_surat)
        story.append(Paragraph(nomor_line, style_nomor))
    story.append(Spacer(1, 0.55 * cm))

    # 3. Blok Metadata (Kepada Yth. / Dari / Perihal)
    meta_rows = [
        [
            Paragraph(xml_escape(str(_get_field(nodin, 'kepada_label', 'Kepada Yth.'))), style_meta),
            Paragraph(':', style_meta),
            Paragraph(xml_escape(str(_get_field(nodin, 'kepada', ''))).replace('\n', '<br/>'), style_meta),
        ],
        [
            Paragraph(xml_escape(str(_get_field(nodin, 'dari_label', 'Dari'))), style_meta),
            Paragraph(':', style_meta),
            Paragraph(xml_escape(str(_get_field(nodin, 'dari', ''))).replace('\n', '<br/>'), style_meta),
        ],
        [
            Paragraph(xml_escape(str(_get_field(nodin, 'perihal_label', 'Perihal'))), style_meta),
            Paragraph(':', style_meta),
            Paragraph(f"<b>{xml_escape(str(_get_field(nodin, 'perihal', ''))).replace(chr(10), '<br/>')}</b>", style_meta),
        ],
    ]
    meta_table = Table(meta_rows, colWidths=[3.1 * cm, 0.45 * cm, usable_w - 3.55 * cm])
    meta_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 2),
        ('TOPPADDING', (0, 0), (-1, -1), 2),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 3),
        ('LINEBELOW', (0, -1), (-1, -1), 1.0, colors.HexColor('#1E293B')),
        ('BOTTOMPADDING', (0, -1), (-1, -1), 7),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 0.45 * cm))

    # 4. Paragraf Pembuka
    opening_text = str(_get_field(nodin, 'opening_text', '')).strip()
    if opening_text:
        for para in opening_text.split('\n'):
            if para.strip():
                story.append(Paragraph(xml_escape(para.strip()), style_body))
                story.append(Spacer(1, 0.22 * cm))
        story.append(Spacer(1, 0.15 * cm))

    # 5. Tabel Data Nota Dinas
    headers, rows = _normalize_table_data(nodin)
    if headers:
        weights = _compute_column_weights(headers, rows)
        col_widths = [usable_w * w for w in weights]

        t_data = [[Paragraph(xml_escape(h), style_th) for h in headers]]
        for r in rows:
            row_cells = []
            for c_idx, cell_val in enumerate(r):
                row_cells.append(Paragraph(xml_escape(cell_val).replace('\n', '<br/>'), style_td_center))
            t_data.append(row_cells)

        data_table = Table(t_data, colWidths=col_widths, repeatRows=1)
        data_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#F1F5F9')),
            ('GRID', (0, 0), (-1, -1), 0.75, colors.HexColor('#334155')),
            ('BOX', (0, 0), (-1, -1), 1.0, colors.HexColor('#0F172A')),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 5),
            ('RIGHTPADDING', (0, 0), (-1, -1), 5),
        ]))
        story.append(data_table)
        story.append(Spacer(1, 0.45 * cm))

    # 6. Paragraf Penutup
    closing_text = str(_get_field(nodin, 'closing_text', '')).strip()
    if closing_text:
        for para in closing_text.split('\n'):
            if para.strip():
                story.append(Paragraph(xml_escape(para.strip()), style_body))
                story.append(Spacer(1, 0.2 * cm))
        story.append(Spacer(1, 0.35 * cm))

    # 7. Blok Tanda Tangan Kepala Unit (rata kanan)
    place_date_line = _resolve_place_date_line(nodin)
    head_title = str(_get_field(nodin, 'head_unit_title', 'Kanit asrama')).strip()
    head_name = str(_get_field(nodin, 'head_unit_name', 'ADE SUGANDI, S.Ap')).strip()
    head_nip = str(_get_field(nodin, 'head_unit_nip', 'NIP. 197112021991031001')).strip()

    sig_elements = []
    if place_date_line:
        sig_elements.append(Paragraph(xml_escape(place_date_line), style_sig_center))
    if head_title:
        sig_elements.append(Paragraph(xml_escape(head_title).replace('\n', '<br/>'), style_sig_center))
    sig_elements.append(Spacer(1, 0.15 * cm))

    sig_bytes = _resolve_signature_bytes(nodin)
    if sig_bytes:
        sig_w_px = _get_int_field(nodin, 'sig_width', 165, 50, 420)
        sig_x_px = _get_int_field(nodin, 'sig_offset_x', 0, -450, 260)
        sig_y_px = _get_int_field(nodin, 'sig_offset_y', 0, -220, 220)
        sw, sh = _get_image_size_by_width(sig_bytes, sig_w_px * EDITOR_PX_TO_CM, max_height_cm=6.5)
        sig_elements.append(
            PositionedImageFlowable(
                sig_bytes,
                width_pt=sw * cm,
                height_pt=sh * cm,
                offset_x_pt=sig_x_px * EDITOR_PX_TO_CM * cm,
                offset_y_pt=sig_y_px * EDITOR_PX_TO_CM * cm,
                container_w_pt=6.8 * cm,
            )
        )
    else:
        sig_elements.append(Spacer(1, 1.8 * cm))

    sig_elements.append(Spacer(1, 0.12 * cm))
    if head_name:
        sig_elements.append(Paragraph(f"<u><b>{xml_escape(head_name)}</b></u>", style_sig_center))
    if head_nip:
        sig_elements.append(Paragraph(xml_escape(head_nip), style_sig_center))

    sb_x_px = _get_int_field(nodin, 'sign_block_offset_x', 0, -450, 120)
    sb_y_px = _get_int_field(nodin, 'sign_block_offset_y', 0, -350, 350)
    if sb_x_px != 0 or sb_y_px != 0:
        sig_block_flowable = PositionedFlowableBlock(
            sig_elements,
            block_w_pt=6.8 * cm,
            offset_x_pt=(usable_w - 6.8 * cm) + (sb_x_px * EDITOR_PX_TO_CM * cm),
            offset_y_pt=sb_y_px * EDITOR_PX_TO_CM * cm,
        )
    else:
        sig_table = Table([['', sig_elements]], colWidths=[usable_w - 6.8 * cm, 6.8 * cm])
        sig_table.setStyle(TableStyle([
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('LEFTPADDING', (0, 0), (-1, -1), 0),
            ('RIGHTPADDING', (0, 0), (-1, -1), 0),
            ('TOPPADDING', (0, 0), (-1, -1), 0),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
        ]))
        sig_block_flowable = sig_table

    # 8. Tembusan (mendukung posisi & lebar hasil drag-and-drop dari editor)
    tembusan_label = str(_get_field(nodin, 'tembusan_label', 'Tembusan  :')).strip()
    tembusan_text = str(_get_field(nodin, 'tembusan', '')).strip()
    temb_w_px = _get_int_field(nodin, 'tembusan_width', 420, 180, 708)
    temb_x_px = _get_int_field(nodin, 'tembusan_offset_x', 0, -80, 520)
    temb_y_px = _get_int_field(nodin, 'tembusan_offset_y', 0, -450, 350)

    if tembusan_text:
        temb_block = []
        if tembusan_label:
            temb_block.append(Paragraph(f"<b>{xml_escape(tembusan_label)}</b>", style_tembusan))
        for line in tembusan_text.split('\n'):
            if line.strip():
                temb_block.append(Paragraph(xml_escape(line.strip()), style_tembusan))

        if temb_x_px != 0 or temb_y_px != 0 or temb_w_px < 700:
            temb_flowable = PositionedFlowableBlock(
                temb_block,
                block_w_pt=temb_w_px * EDITOR_PX_TO_CM * cm,
                offset_x_pt=temb_x_px * EDITOR_PX_TO_CM * cm,
                offset_y_pt=temb_y_px * EDITOR_PX_TO_CM * cm,
            )
            if temb_y_px < 0:
                # Digeser ke atas (mis. sejajar blok TTD): ikat bersama blok TTD agar 1 halaman
                story.append(KeepTogether([sig_block_flowable, Spacer(1, 0.65 * cm), temb_flowable]))
            else:
                story.append(KeepTogether([sig_block_flowable]))
                story.append(Spacer(1, 0.65 * cm))
                story.append(KeepTogether([temb_flowable]))
        else:
            story.append(KeepTogether([sig_block_flowable]))
            story.append(Spacer(1, 0.65 * cm))
            story.append(KeepTogether(temb_block))
    else:
        story.append(KeepTogether([sig_block_flowable]))

    doc.build(story, canvasmaker=NodinNumberedCanvas)
    return buf.getvalue()


def _set_docx_table_borders(table, border_color='334155', size='6'):
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{size}" w:space="0" w:color="{border_color}"/>'
        f'<w:left w:val="single" w:sz="{size}" w:space="0" w:color="{border_color}"/>'
        f'<w:bottom w:val="single" w:sz="{size}" w:space="0" w:color="{border_color}"/>'
        f'<w:right w:val="single" w:sz="{size}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideH w:val="single" w:sz="{size}" w:space="0" w:color="{border_color}"/>'
        f'<w:insideV w:val="single" w:sz="{size}" w:space="0" w:color="{border_color}"/>'
        f'</w:tblBorders>'
    )
    tbl_pr.append(borders)


def _set_docx_table_no_borders(table):
    tbl_pr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:left w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:bottom w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:right w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:insideH w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '<w:insideV w:val="none" w:sz="0" w:space="0" w:color="auto"/>'
        '</w:tblBorders>'
    )
    tbl_pr.append(borders)


def _set_docx_cell_shading(cell, fill_hex='F1F5F9'):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tc_pr.append(shd)


def _set_docx_cell_margins(cell, top=80, bottom=80, left=110, right=110):
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement('w:tcMar')
    for side, val in (('top', top), ('bottom', bottom), ('left', left), ('right', right)):
        node = OxmlElement(f'w:{side}')
        node.set(qn('w:w'), str(val))
        node.set(qn('w:type'), 'dxa')
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _set_docx_cell_bottom_border(cell, color='1E293B', size='10'):
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_borders = parse_xml(
        f'<w:tcBorders {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="{size}" w:space="0" w:color="{color}"/>'
        f'</w:tcBorders>'
    )
    tc_pr.append(tc_borders)


def _convert_inline_to_floating_anchor(run, pos_x_cm, pos_y_cm):
    """
    Mengubah <wp:inline> hasil run.add_picture() menjadi <wp:anchor> (floating In Front of Text)
    sehingga posisi X/Y hasil drag-and-drop dipertahankan di Microsoft Word dan tetap dapat digeser ulang.
    """
    drawing = run._r.find(qn('w:drawing'))
    if drawing is None:
        return
    inline = drawing.find(qn('wp:inline'))
    if inline is None:
        return

    extent = inline.find(qn('wp:extent'))
    doc_pr = inline.find(qn('wp:docPr'))
    c_nv = inline.find(qn('wp:cNvGraphicFramePr'))
    graphic = inline.find(qn('a:graphic'))
    if extent is None or doc_pr is None or graphic is None:
        return

    emu_per_cm = 360000
    pos_x_emu = int(round(float(pos_x_cm) * emu_per_cm))
    pos_y_emu = int(round(float(pos_y_cm) * emu_per_cm))

    anchor = parse_xml(
        f'<wp:anchor {nsdecls("wp")} distT="0" distB="0" distL="0" distR="0" '
        f'simplePos="0" relativeHeight="251659264" behindDoc="0" locked="0" '
        f'layoutInCell="1" allowOverlap="1">'
        f'<wp:simplePos x="0" y="0"/>'
        f'<wp:positionH relativeFrom="column"><wp:posOffset>{pos_x_emu}</wp:posOffset></wp:positionH>'
        f'<wp:positionV relativeFrom="paragraph"><wp:posOffset>{pos_y_emu}</wp:posOffset></wp:positionV>'
        f'</wp:anchor>'
    )
    anchor.append(extent)
    anchor.append(parse_xml(f'<wp:effectExtent {nsdecls("wp")} l="0" t="0" r="0" b="0"/>'))
    anchor.append(parse_xml(f'<wp:wrapNone {nsdecls("wp")}/>'))
    anchor.append(doc_pr)
    if c_nv is not None:
        anchor.append(c_nv)
    else:
        anchor.append(parse_xml(f'<wp:cNvGraphicFramePr {nsdecls("wp")}/>'))
    anchor.append(graphic)

    drawing.remove(inline)
    drawing.append(anchor)


def generate_nodin_docx_bytes(nodin):
    """Menghasilkan berkas Word (.docx) Nota Dinas yang rapi dan 100% siap edit di Microsoft Word."""
    doc = DocxDocument()

    # Pengaturan kertas A4 & margin
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.0)
    section.right_margin = Cm(2.0)
    section.top_margin = Cm(1.4)
    section.bottom_margin = Cm(1.8)
    usable_w_cm = 17.0

    # Style font dasar
    normal_style = doc.styles['Normal']
    normal_style.font.name = 'Calibri'
    normal_style.font.size = Pt(11)
    normal_style.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    # Footer halaman resmi
    footer_p = section.footer.paragraphs[0]
    footer_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_run = footer_p.add_run('Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug')
    footer_run.font.name = 'Calibri'
    footer_run.font.size = Pt(8)
    footer_run.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)

    # 1. Kop Logo Unit Asrama (mendukung ukuran & posisi drag-and-drop)
    kop_bytes = _resolve_kop_logo_bytes(nodin)
    if kop_bytes:
        kop_w_px = _get_int_field(nodin, 'kop_logo_width', 380, 60, 680)
        kop_x_px = _get_int_field(nodin, 'kop_logo_offset_x', 0, -350, 350)
        kop_y_px = _get_int_field(nodin, 'kop_logo_offset_y', 0, -150, 350)
        logo_w_cm, logo_h_cm = _get_image_size_by_width(kop_bytes, kop_w_px * EDITOR_PX_TO_CM, max_height_cm=10.5)
        p_logo = doc.add_paragraph()
        p_logo.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_logo.paragraph_format.space_before = Pt(0)
        run_logo = p_logo.add_run()
        run_logo.add_picture(io.BytesIO(kop_bytes), width=Cm(logo_w_cm))
        if kop_x_px != 0 or kop_y_px != 0:
            pos_x_cm = (usable_w_cm - logo_w_cm) / 2.0 + (kop_x_px * EDITOR_PX_TO_CM)
            pos_y_cm = kop_y_px * EDITOR_PX_TO_CM
            _convert_inline_to_floating_anchor(run_logo, pos_x_cm, pos_y_cm)
            p_logo.paragraph_format.space_after = Pt(max(6, int(round(logo_h_cm * 28.35))))
        else:
            p_logo.paragraph_format.space_after = Pt(6)

    # 2. Judul & Nomor Surat
    letter_title = str(_get_field(nodin, 'letter_title', 'N  O  T  A    –    D  I  N  A  S')).strip()
    nomor_label = str(_get_field(nodin, 'nomor_label', 'Nomor')).strip()
    nomor_surat = str(_get_field(nodin, 'nomor_surat', '')).strip()

    if letter_title:
        p_title = doc.add_paragraph()
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_title.paragraph_format.space_before = Pt(2)
        p_title.paragraph_format.space_after = Pt(2)
        r_title = p_title.add_run(letter_title)
        r_title.bold = True
        r_title.underline = True
        r_title.font.size = Pt(14)

    if nomor_surat or nomor_label:
        p_nom = doc.add_paragraph()
        p_nom.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_nom.paragraph_format.space_before = Pt(0)
        p_nom.paragraph_format.space_after = Pt(12)
        nom_text = f"{nomor_label}  : {nomor_surat}" if nomor_label else nomor_surat
        r_nom = p_nom.add_run(nom_text)
        r_nom.font.size = Pt(11)

    # 3. Blok Metadata (Kepada Yth. / Dari / Perihal)
    meta_table = doc.add_table(rows=3, cols=3)
    meta_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta_table.autofit = False
    _set_docx_table_no_borders(meta_table)

    meta_widths = [Cm(3.2), Cm(0.5), Cm(usable_w_cm - 3.7)]
    meta_entries = [
        (str(_get_field(nodin, 'kepada_label', 'Kepada Yth.')), ':', str(_get_field(nodin, 'kepada', '')), False),
        (str(_get_field(nodin, 'dari_label', 'Dari')), ':', str(_get_field(nodin, 'dari', '')), False),
        (str(_get_field(nodin, 'perihal_label', 'Perihal')), ':', str(_get_field(nodin, 'perihal', '')), True),
    ]
    for r_idx, (lbl, colon, val, is_bold) in enumerate(meta_entries):
        row_cells = meta_table.rows[r_idx].cells
        for c_idx, txt in enumerate((lbl, colon, val)):
            cell = row_cells[c_idx]
            cell.width = meta_widths[c_idx]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.TOP
            _set_docx_cell_margins(cell, top=35, bottom=50 if r_idx < 2 else 110, left=0, right=40)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(txt)
            run.font.size = Pt(11)
            if is_bold and c_idx == 2:
                run.bold = True
            if r_idx == 2:
                _set_docx_cell_bottom_border(cell)

    # Spasi sebelum pembuka
    p_sp = doc.add_paragraph()
    p_sp.paragraph_format.space_before = Pt(0)
    p_sp.paragraph_format.space_after = Pt(4)

    # 4. Kalimat Pembuka
    opening_text = str(_get_field(nodin, 'opening_text', '')).strip()
    if opening_text:
        for para in opening_text.split('\n'):
            if para.strip():
                p = doc.add_paragraph(para.strip())
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(8)

    # 5. Tabel Data
    headers, rows = _normalize_table_data(nodin)
    if headers:
        weights = _compute_column_weights(headers, rows)
        col_widths_cm = [usable_w_cm * w for w in weights]

        tbl = doc.add_table(rows=1 + len(rows), cols=len(headers))
        tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        tbl.autofit = False
        _set_docx_table_borders(tbl, border_color='334155', size='6')

        # Header row
        hdr_cells = tbl.rows[0].cells
        for c_idx, h_text in enumerate(headers):
            cell = hdr_cells[c_idx]
            cell.width = Cm(col_widths_cm[c_idx])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            _set_docx_cell_shading(cell, 'F1F5F9')
            _set_docx_cell_margins(cell, top=80, bottom=80, left=100, right=100)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            run = p.add_run(h_text)
            run.bold = True
            run.font.size = Pt(10)

        # Body rows
        for r_idx, row_vals in enumerate(rows):
            row_cells = tbl.rows[r_idx + 1].cells
            for c_idx, val in enumerate(row_vals):
                cell = row_cells[c_idx]
                cell.width = Cm(col_widths_cm[c_idx])
                cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
                _set_docx_cell_margins(cell, top=70, bottom=70, left=100, right=100)
                p = cell.paragraphs[0]
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(0)
                run = p.add_run(val)
                run.font.size = Pt(10)

    # 6. Kalimat Penutup
    closing_text = str(_get_field(nodin, 'closing_text', '')).strip()
    if closing_text:
        p_after = doc.add_paragraph()
        p_after.paragraph_format.space_before = Pt(6)
        p_after.paragraph_format.space_after = Pt(0)
        for para in closing_text.split('\n'):
            if para.strip():
                p = doc.add_paragraph(para.strip())
                p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(10)

    # 7. Blok Tanda Tangan Kepala Unit (mendukung posisi drag-and-drop dari editor)
    place_date_line = _resolve_place_date_line(nodin)
    head_title = str(_get_field(nodin, 'head_unit_title', 'Kanit asrama')).strip()
    head_name = str(_get_field(nodin, 'head_unit_name', 'ADE SUGANDI, S.Ap')).strip()
    head_nip = str(_get_field(nodin, 'head_unit_nip', 'NIP. 197112021991031001')).strip()
    sb_x_px = _get_int_field(nodin, 'sign_block_offset_x', 0, -450, 120)
    sb_y_px = _get_int_field(nodin, 'sign_block_offset_y', 0, -350, 350)
    sb_is_positioned = (sb_x_px != 0 or sb_y_px != 0)

    if sb_is_positioned:
        sig_tbl = doc.add_table(rows=1, cols=1)
        sig_tbl.autofit = False
        _set_docx_table_no_borders(sig_tbl)
        sig_right = sig_tbl.rows[0].cells[0]
        sig_right.width = Cm(7.0)
        twips_per_cm = 566.93
        sb_x_cm = (usable_w_cm - 7.0) + (sb_x_px * EDITOR_PX_TO_CM)
        sb_y_cm = sb_y_px * EDITOR_PX_TO_CM
        sb_x_twips = int(round(max(-1.5, min(usable_w_cm - 2.0, sb_x_cm)) * twips_per_cm))
        sb_y_twips = int(round(sb_y_cm * twips_per_cm))
        tbl_pr = sig_tbl._tbl.tblPr
        tblp_pr = parse_xml(
            f'<w:tblpPr {nsdecls("w")} w:leftFromText="0" w:rightFromText="0" '
            f'w:topFromText="0" w:bottomFromText="0" '
            f'w:vertAnchor="text" w:horzAnchor="margin" '
            f'w:tblpX="{sb_x_twips}" w:tblpY="{sb_y_twips}"/>'
        )
        tbl_pr.insert(0, tblp_pr)
    else:
        sig_tbl = doc.add_table(rows=1, cols=2)
        sig_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
        sig_tbl.autofit = False
        _set_docx_table_no_borders(sig_tbl)
        sig_left = sig_tbl.rows[0].cells[0]
        sig_right = sig_tbl.rows[0].cells[1]
        sig_left.width = Cm(usable_w_cm - 7.0)
        sig_right.width = Cm(7.0)

    p_first = sig_right.paragraphs[0]
    p_first.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_first.paragraph_format.space_before = Pt(6)
    if place_date_line:
        p_first.paragraph_format.space_after = Pt(1)
        p_first.add_run(place_date_line).font.size = Pt(11)
        p_st = sig_right.add_paragraph()
        p_st.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_st.paragraph_format.space_before = Pt(0)
        p_st.paragraph_format.space_after = Pt(4)
        p_st.add_run(head_title).font.size = Pt(11)
    else:
        p_first.paragraph_format.space_after = Pt(4)
        p_first.add_run(head_title).font.size = Pt(11)

    sig_bytes = _resolve_signature_bytes(nodin)
    p_img = sig_right.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(2)
    p_img.paragraph_format.space_after = Pt(2)
    sig_height_pt = 54
    if sig_bytes:
        sig_w_px = _get_int_field(nodin, 'sig_width', 165, 50, 420)
        sig_x_px = _get_int_field(nodin, 'sig_offset_x', 0, -450, 260)
        sig_y_px = _get_int_field(nodin, 'sig_offset_y', 0, -220, 220)
        sw, sh = _get_image_size_by_width(sig_bytes, sig_w_px * EDITOR_PX_TO_CM, max_height_cm=6.5)
        sig_height_pt = max(36, int(round(sh * 28.35)))
        run_sig = p_img.add_run()
        run_sig.add_picture(io.BytesIO(sig_bytes), width=Cm(sw))
        if sig_x_px != 0 or sig_y_px != 0:
            pos_x_cm = (7.0 - sw) / 2.0 + (sig_x_px * EDITOR_PX_TO_CM)
            pos_y_cm = sig_y_px * EDITOR_PX_TO_CM
            _convert_inline_to_floating_anchor(run_sig, pos_x_cm, pos_y_cm)
            p_img.paragraph_format.space_after = Pt(max(12, int(round(sh * 28.35))))
    else:
        p_img.paragraph_format.space_before = Pt(24)
        p_img.paragraph_format.space_after = Pt(24)

    if head_name:
        p_nm = sig_right.add_paragraph()
        p_nm.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_nm.paragraph_format.space_before = Pt(2)
        p_nm.paragraph_format.space_after = Pt(0)
        r_nm = p_nm.add_run(head_name)
        r_nm.bold = True
        r_nm.underline = True
        r_nm.font.size = Pt(11)

    if head_nip:
        p_nip = sig_right.add_paragraph()
        p_nip.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_nip.paragraph_format.space_before = Pt(0)
        p_nip.paragraph_format.space_after = Pt(0)
        r_nip = p_nip.add_run(head_nip)
        r_nip.font.size = Pt(10.5)

    if sb_is_positioned:
        # Sisipkan ruang vertikal setara tinggi blok TTD floating agar blok Tembusan di bawahnya tetap berada di posisi normal
        spacer_pt = max(0, int(round(sig_height_pt + 68 + max(0.0, sb_y_px * EDITOR_PX_TO_CM * 28.35))))
        p_sb_sp = doc.add_paragraph()
        p_sb_sp.paragraph_format.space_before = Pt(spacer_pt)
        p_sb_sp.paragraph_format.space_after = Pt(0)

    # 8. Tembusan (mendukung posisi & lebar hasil drag-and-drop dari editor)
    tembusan_label = str(_get_field(nodin, 'tembusan_label', 'Tembusan  :')).strip()
    tembusan_text = str(_get_field(nodin, 'tembusan', '')).strip()
    temb_w_px = _get_int_field(nodin, 'tembusan_width', 420, 180, 708)
    temb_x_px = _get_int_field(nodin, 'tembusan_offset_x', 0, -80, 520)
    temb_y_px = _get_int_field(nodin, 'tembusan_offset_y', 0, -450, 350)

    def _apply_tembusan_frame(paragraph, width_cm, pos_x_cm, pos_y_cm):
        twips_per_cm = 566.93
        w_twips = max(2800, min(int(round(usable_w_cm * twips_per_cm)), int(round(width_cm * twips_per_cm))))
        x_twips = int(round(pos_x_cm * twips_per_cm))
        y_twips = int(round(pos_y_cm * twips_per_cm))
        p_pr = paragraph._p.get_or_add_pPr()
        frame_pr = parse_xml(
            f'<w:framePr {nsdecls("w")} w:w="{w_twips}" w:hRule="auto" '
            f'w:hSpace="0" w:vSpace="0" w:wrap="none" '
            f'w:hAnchor="margin" w:vAnchor="text" '
            f'w:x="{x_twips}" w:y="{y_twips}" w:dropCap="none"/>'
        )
        p_pr.insert(0, frame_pr)

    if tembusan_text:
        is_positioned = (temb_x_px != 0 or temb_y_px != 0)
        temb_w_cm = max(5.0, min(usable_w_cm, temb_w_px * EDITOR_PX_TO_CM))
        temb_x_cm = temb_x_px * EDITOR_PX_TO_CM
        temb_y_cm = 0.5 + (temb_y_px * EDITOR_PX_TO_CM)

        p_t_lbl = doc.add_paragraph()
        p_t_lbl.paragraph_format.space_before = Pt(0 if is_positioned else 14)
        p_t_lbl.paragraph_format.space_after = Pt(2)
        if is_positioned:
            _apply_tembusan_frame(p_t_lbl, temb_w_cm, temb_x_cm, temb_y_cm)
        r_tl = p_t_lbl.add_run(tembusan_label or 'Tembusan :')
        r_tl.bold = True
        r_tl.font.size = Pt(10)

        for line in tembusan_text.split('\n'):
            if line.strip():
                p_tl = doc.add_paragraph()
                p_tl.paragraph_format.space_before = Pt(0)
                p_tl.paragraph_format.space_after = Pt(1)
                if is_positioned:
                    _apply_tembusan_frame(p_tl, temb_w_cm, temb_x_cm, temb_y_cm)
                r_line = p_tl.add_run(line.strip())
                r_line.font.size = Pt(10)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
