import base64
import io
import os
from datetime import datetime
from xml.sax.saxutils import escape as xml_escape
from django.utils import timezone
from django.conf import settings
from django.core.files.base import ContentFile

from reportlab.lib.pagesizes import A4
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, KeepTogether, Image
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT, TA_JUSTIFY
from reportlab.pdfgen import canvas


class NumberedCanvas(canvas.Canvas):
    """Canvas kustom untuk mencantumkan nomor halaman 'Halaman X dari Y' dan catatan kaki."""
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
            self.draw_page_number(num_pages)
            super().showPage()
        super().save()

    def draw_page_number(self, page_count):
        self.saveState()
        self.setFont("Helvetica", 7.5)
        self.setFillColor(colors.HexColor('#64748B'))
        page_str = f"Halaman {self._pageNumber} dari {page_count}"
        self.drawRightString(A4[0] - 25, 12, page_str)
        self.drawString(25, 12, "LAPOR PA - Balai Pendidikan dan Pelatihan Penerbangan Curug")
        self.restoreState()


def format_room_list_display(room_list):
    """Format daftar kamar menjadi teks ringkas."""
    if not room_list:
        return "<font color='#64748B'><i>(Tidak ada kamar diceklist)</i></font>"
    if isinstance(room_list, list):
        rooms_str = ", ".join(str(r) for r in room_list)
        return f"<font color='#059669'><b>[Terlaksana]</b></font> {rooms_str}"
    return str(room_list)


def get_signature_image_path():
    """Mencari path absolut file gambar tanda tangan Kepala Unit Asrama."""
    candidates = [
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
        r'D:\AntiGrafity\1 Sadewa\static\image\ttd_kepala_asrama.png',
        r'D:\AntiGrafity\sadewa1\static\image\ttd_kepala_asrama.png',
        r'C:\Users\bbban\.gemini\antigravity\brain\032fdc6e-84b6-467c-81e4-589eaef6eb94\.user_uploaded\media_1792986272685_8e6c28e6.png',
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def generate_lapor_pa_pdf_bytes(report):
    """
    Membuat file PDF LAPOR PA (Laporan Petugas Asrama):
    - Full colour dengan Navy Header (#1E3A8A)
    - Memuat 12 item ceklist operasional, kerusakan, perbaikan, dan evaluasi
    - Tanda tangan pengesahan petugas di bagian bawah
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=25,
        rightMargin=25,
        topMargin=25,
        bottomMargin=25
    )
    styles = getSampleStyleSheet()

    # Gaya Tipografi
    style_title = ParagraphStyle(
        'LaporTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=15,
        leading=19,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'LaporSub',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9.5,
        leading=13,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=6,
    )
    style_section = ParagraphStyle(
        'LaporSection',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10.5,
        leading=14,
        textColor=colors.HexColor('#1E3A8A'),
        spaceBefore=8,
        spaceAfter=4,
    )
    style_cell = ParagraphStyle(
        'LaporCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_bold = ParagraphStyle(
        'LaporCellBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_header = ParagraphStyle(
        'LaporCellHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11.5,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_cell_center = ParagraphStyle(
        'LaporCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_sign_center = ParagraphStyle(
        'LaporSignCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []

    # 1. Header Dokumen
    story.append(Paragraph("LAPOR PA (LAPORAN PETUGAS ASRAMA)", style_title))
    story.append(Paragraph("ASRAMA BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG", style_sub))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1E3A8A'), spaceAfter=8, spaceBefore=2))

    # 2. Metadata Petugas & Tanggal Laporan
    officer_name = report.officer.full_name or report.officer.username
    officer_role = getattr(report.officer, 'role', 'Petugas Asrama')
    report_date_str = report.report_date.strftime('%d %B %Y') if hasattr(report.report_date, 'strftime') else str(report.report_date)
    update_time_str = timezone.localtime(report.pdf_updated_at or timezone.now()).strftime('%d/%m/%Y %H:%M WIB')

    meta_table_data = [
        [
            Paragraph(f"<b>Tanggal Laporan:</b> {report_date_str}", style_cell),
            Paragraph(f"<b>Nama Petugas:</b> {officer_name}", style_cell),
        ],
        [
            Paragraph(f"<b>Waktu Update PDF:</b> {update_time_str}", style_cell),
            Paragraph(f"<b>Jabatan / Peran:</b> {officer_role}", style_cell),
        ]
    ]
    meta_table = Table(meta_table_data, colWidths=[270, 275])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(meta_table)
    story.append(Spacer(1, 6))

    # 3. Bagian I: Ceklist Kegiatan Operasional & Kebersihan Asrama (Dinamis sesuai konfigurasi Admin)
    story.append(Paragraph("I. KEGIATAN &amp; OPERASIONAL HARIAN ASRAMA", style_section))

    from .models import LaporPAOperationalItem
    from .services import get_report_operational_rows

    ops_table_data = [
        [
            Paragraph("NO", style_cell_header),
            Paragraph("URAIAN TUGAS / CEKLIST OPERASIONAL", style_cell_header),
            Paragraph("HASIL PELAKSANAAN / DETAIL LOKASI", style_cell_header),
        ],
    ]

    op_rows = get_report_operational_rows(report, include_inactive=False)
    if op_rows:
        for row in op_rows:
            idx = row['index']
            item = row['item']
            val = row['value']

            title_html = xml_escape(item.title or '')
            if item.description:
                desc_html = f"<br/><font color='#64748B' size='7.5'>({xml_escape(item.description)})</font>"
            else:
                desc_html = ""

            if item.input_type == LaporPAOperationalItem.INPUT_AUTO_CHECK:
                result_html = "<font color='#059669'><b>[Terceklist Otomatis]</b></font> Terlaksana dan Selesai"
                title_style = style_cell_bold
            elif item.input_type == LaporPAOperationalItem.INPUT_CHECKBOX:
                if val:
                    result_html = "<font color='#059669'><b>[Terlaksana]</b></font> Sudah Dilaksanakan"
                else:
                    result_html = "<font color='#64748B'><i>(Belum diceklist)</i></font>"
                title_style = style_cell
            elif item.input_type == LaporPAOperationalItem.INPUT_ROOM_CHECKLIST:
                result_html = format_room_list_display(val)
                title_style = style_cell
            else:
                text_val = str(val or '').strip()
                if text_val:
                    result_html = xml_escape(text_val).replace('\n', '<br/>')
                else:
                    result_html = "<font color='#64748B'><i>(Tidak ada catatan)</i></font>"
                title_style = style_cell_bold

            ops_table_data.append([
                Paragraph(str(idx), style_cell_bold),
                Paragraph(f"{title_html}{desc_html}", title_style),
                Paragraph(result_html, style_cell),
            ])
    else:
        ops_table_data.append([
            Paragraph("-", style_cell_bold),
            Paragraph("<i>Belum ada item kegiatan operasional harian yang aktif.</i>", style_cell),
            Paragraph("-", style_cell),
        ])

    ops_table = Table(ops_table_data, colWidths=[25, 250, 270])
    ops_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('ALIGN', (0, 0), (0, -1), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(ops_table)
    story.append(Spacer(1, 6))

    # 4. Bagian II: Laporan Kerusakan, Perbaikan & Catatan Temuan
    story.append(Paragraph("II. LAPORAN KERUSAKAN, PERBAIKAN &amp; CATATAN TEMUAN", style_section))

    def wrap_text(txt, fallback="Tidak ada catatan."):
        if not txt or not str(txt).strip():
            return f"<font color='#64748B'><i>{fallback}</i></font>"
        return str(txt).replace('\n', '<br/>')

    dmg_table_data = [
        [
            Paragraph("NO", style_cell_header),
            Paragraph("KATEGORI LAPORAN", style_cell_header),
            Paragraph("RINCIAN / CATATAN SISTEM &amp; TEMUAN", style_cell_header),
        ],
        [
            Paragraph("9", style_cell_bold),
            Paragraph("<b>Membuat Laporan Kerusakan</b><br/><font color='#64748B' size='7.5'>(Otomatis terisi dari sistem laporan)</font>", style_cell),
            Paragraph(wrap_text(report.item9_laporan_kerusakan, "Tidak ada laporan kerusakan baru pada hari ini."), style_cell),
        ],
        [
            Paragraph("10", style_cell_bold),
            Paragraph("<b>Membuat Laporan Perbaikan</b><br/><font color='#64748B' size='7.5'>(Otomatis terisi dari perbaikan kerusakan)</font>", style_cell),
            Paragraph(wrap_text(report.item10_laporan_perbaikan, "Tidak ada tindakan perbaikan baru pada hari ini."), style_cell),
        ],
        [
            Paragraph("11", style_cell_bold),
            Paragraph("<b>Catatan Temuan</b><br/><font color='#64748B' size='7.5'>(Otomatis dari temuan laporan kerusakan)</font>", style_cell),
            Paragraph(wrap_text(report.item11_catatan_temuan, "Tidak ada catatan temuan kerusakan baru pada hari ini."), style_cell),
        ],
        [
            Paragraph("•", style_cell_bold),
            Paragraph("<b>Catatan Masa Lampau</b><br/><font color='#D97706' size='7.5'>(Kerusakan Belum Terselesaikan)</font>", style_cell),
            Paragraph(wrap_text(report.catatan_masa_lampau, "Tidak ada catatan masa lampau (seluruh laporan kerusakan masa lampau telah terselesaikan)."), style_cell),
        ],
    ]

    dmg_table = Table(dmg_table_data, colWidths=[25, 200, 320])
    dmg_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('ALIGN', (0, 0), (0, -1), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(dmg_table)
    story.append(Spacer(1, 6))

    # 5. Bagian III: Evaluasi Kondisi Fasilitas Area Asrama
    def eval_badge(val):
        val_str = str(val or 'Baik').strip()
        if val_str.lower() == 'baik':
            return "<font color='#059669'><b>Baik</b></font>"
        return "<font color='#DC2626'><b>Perlu Perbaikan</b></font>"

    eval_table_data = [
        [
            Paragraph("AREA FASILITAS", style_cell_header),
            Paragraph("ASPEK EVALUASI", style_cell_header),
            Paragraph("PENILAIAN", style_cell_header),
            Paragraph("STATUS &amp; KETERANGAN", style_cell_header),
        ],
        # a. Area Ruang Asrama & Kamar
        [
            Paragraph("<b>a. Area Ruang Asrama &amp; Kamar</b>", style_cell_bold),
            Paragraph("Kebersihan<br/>Ketertiban<br/>Listrik dan Air<br/>Toilet", style_cell_center),
            Paragraph(f"{eval_badge(report.eval_asrama_kebersihan)}<br/>{eval_badge(report.eval_asrama_ketertiban)}<br/>{eval_badge(report.eval_asrama_listrik_air)}<br/>{eval_badge(report.eval_asrama_toilet)}", style_cell_center),
            Paragraph("Pemeriksaan kondisi kamar tidur, ventilasi, aliran air bersih, penerangan, dan sanitasi toilet.", style_cell),
        ],
        # b. Area Ruang Makan
        [
            Paragraph("<b>b. Area Ruang Makan</b>", style_cell_bold),
            Paragraph("Kebersihan<br/>Keamanan<br/>Ketertiban<br/>Listrik dan Air<br/>Toilet", style_cell_center),
            Paragraph(f"{eval_badge(report.eval_makan_kebersihan)}<br/>{eval_badge(report.eval_makan_keamanan)}<br/>{eval_badge(report.eval_makan_ketertiban)}<br/>{eval_badge(report.eval_makan_listrik_air)}<br/>{eval_badge(report.eval_makan_toilet)}", style_cell_center),
            Paragraph("Pemeriksaan meja makan, tempat cuci tangan, sanitasi makanan, dan kelayakan fasilitas makan.", style_cell),
        ],
        # c. Area Ruang Kelas
        [
            Paragraph("<b>c. Area Ruang Kelas</b>", style_cell_bold),
            Paragraph("Kebersihan<br/>Keamanan<br/>Ketertiban<br/>Listrik dan Air<br/>Toilet", style_cell_center),
            Paragraph(f"{eval_badge(report.eval_kelas_kebersihan)}<br/>{eval_badge(report.eval_kelas_keamanan)}<br/>{eval_badge(report.eval_kelas_ketertiban)}<br/>{eval_badge(report.eval_kelas_listrik_air)}<br/>{eval_badge(report.eval_kelas_toilet)}", style_cell_center),
            Paragraph("Pemeriksaan kenyamanan ruang belajar diklat, papan tulis/proyektor, AC/lampu, dan toilet kelas.", style_cell),
        ],
    ]

    eval_table = Table(eval_table_data, colWidths=[150, 115, 110, 170])
    eval_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('ALIGN', (1, 0), (2, -1), 'CENTER'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))

    # 6. Tanda Tangan & Pengesahan
    # 6a. Tanda tangan Kepala Unit Asrama (dikontrol oleh Admin: tampil / hide)
    show_kanit = getattr(report, 'show_kanit_signature', True)
    ttd_path = get_signature_image_path() if show_kanit else None

    if show_kanit and ttd_path and os.path.exists(ttd_path):
        ttd_flowable = Image(ttd_path, width=105, height=54)
        ttd_flowable.hAlign = 'CENTER'
    else:
        ttd_flowable = Spacer(1, 54)

    # 6b. Tanda tangan langsung Petugas Asrama Pelapor
    officer_sig_data = getattr(report, 'officer_signature', '')
    officer_flowable = None
    if officer_sig_data:
        try:
            raw_b64 = officer_sig_data
            if 'base64,' in raw_b64:
                raw_b64 = raw_b64.split('base64,', 1)[1]
            raw_bytes = base64.b64decode(raw_b64.strip())
            officer_flowable = Image(io.BytesIO(raw_bytes), width=105, height=54)
            officer_flowable.hAlign = 'CENTER'
        except Exception as e:
            print("Gagal decode tanda tangan petugas:", e)
            officer_flowable = None

    if not officer_flowable:
        officer_flowable = Spacer(1, 54)

    left_sign = [
        Paragraph("Mengetahui,<br/><b>Kepala Unit Asrama</b>", style_sign_center),
        Spacer(1, 2),
        ttd_flowable,
        Spacer(1, 2),
        Paragraph("<b><u>ADE SUGANDI</u></b>", style_sign_center),
    ]

    right_sign = [
        Paragraph(f"Curug, {report_date_str}<br/><b>Petugas Asrama Pelapor,</b>", style_sign_center),
        Spacer(1, 2),
        officer_flowable,
        Spacer(1, 2),
        Paragraph(f"<b><u>{officer_name}</u></b><br/><font color='#64748B'>{officer_role}</font>", style_sign_center),
    ]

    sign_table_data = [
        [
            left_sign,
            Paragraph("", style_cell),
            right_sign,
        ]
    ]
    sign_table = Table(sign_table_data, colWidths=[240, 65, 240])
    sign_table.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('LEFTPADDING', (0, 0), (-1, -1), 0),
        ('RIGHTPADDING', (0, 0), (-1, -1), 0),
        ('TOPPADDING', (0, 0), (-1, -1), 0),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 0),
    ]))

    # Bagian III (Evaluasi) dan Tanda Tangan disatukan dalam KeepTogether
    # agar tanda tangan tidak pernah berdiri sendiri pada satu halaman.
    # Jika laporan panjang dan halaman berpindah, tabel evaluasi ikut ke halaman tanda tangan.
    eval_sign_block = [
        Paragraph("III. EVALUASI KONDISI FASILITAS AREA ASRAMA", style_section),
        eval_table,
        Spacer(1, 14),
        sign_table,
    ]
    story.append(KeepTogether(eval_sign_block))

    doc.build(story, canvasmaker=NumberedCanvas)
    return buf.getvalue()


def save_lapor_pa_pdf_file(report):
    """
    Menyimpan file PDF ke model LaporPAReport:
    - Dalam satu hari hanya dibuat satu file PDF per petugas
    - Jika ada perubahan, file lama ditimpa dengan data terbaru
    """
    pdf_bytes = generate_lapor_pa_pdf_bytes(report)
    date_code = report.report_date.strftime('%Y%m%d') if hasattr(report.report_date, 'strftime') else str(report.report_date).replace('-', '')
    filename = f"LAPOR_PA_{report.officer.username}_{date_code}.pdf"

    # Hapus file lama jika sudah ada agar benar-benar menimpa
    if report.pdf_file:
        try:
            report.pdf_file.delete(save=False)
        except Exception:
            pass

    report.pdf_file.save(filename, ContentFile(pdf_bytes), save=False)
    report.pdf_updated_at = timezone.now()
    report.save(update_fields=['pdf_file', 'pdf_updated_at', 'updated_at'])
    return report
