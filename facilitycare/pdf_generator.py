import base64
import io
import os
from datetime import datetime, date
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


MONTH_NAMES_ID = [
    '', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
    'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember'
]


def format_date_id(d):
    """Format tanggal ke bahasa Indonesia (contoh: 12 November 2026)."""
    if not d:
        return "-"
    if isinstance(d, str):
        try:
            d = datetime.strptime(d.strip(), '%Y-%m-%d').date()
        except ValueError:
            return d
    if isinstance(d, datetime):
        d = d.date()
    try:
        return f"{d.day} {MONTH_NAMES_ID[d.month]} {d.year}"
    except Exception:
        return str(d)


class NumberedCanvas(canvas.Canvas):
    """Canvas kustom untuk nomor halaman 'Halaman X dari Y' dan catatan kaki resmi."""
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
        self.drawString(25, 12, "PEMERIKSAAN & PERAWATAN FASILITAS ASRAMA - Balai Pendidikan dan Pelatihan Penerbangan Curug")
        self.restoreState()


def get_signature_image_path():
    """Mencari path absolut file gambar tanda tangan Kepala Unit Asrama."""
    candidates = [
        os.path.join(str(settings.BASE_DIR), 'static', 'image', 'ttd_kepala_asrama.png'),
        os.path.join(str(settings.BASE_DIR), 'staticfiles', 'image', 'ttd_kepala_asrama.png'),
        r'D:\PCsadewa\sadewa1\static\image\ttd_kepala_asrama.png',
        r'D:\AntiGrafity\1 Sadewa\static\image\ttd_kepala_asrama.png',
    ]
    for c in candidates:
        if c and os.path.exists(c):
            return c
    return None


def generate_facility_care_pdf_bytes(report):
    """
    Membuat file PDF Laporan Pemeriksaan & Perawatan Fasilitas Asrama (bergaya Lapor PA):
    - Full colour dengan Navy Header (#1E3A8A)
    - Metadata Grid pemeriksaan teknis
    - Highlight jadwal perawatan berkala berikutnya
    - Tabel 4 Kegiatan (Rutin, Perbaikan, Lepas Unit, Pasang Baru)
    - Rincian Lokasi, Kamar Terceklist, dan Bagian Lain
    - Catatan Temuan & Bukti Dokumentasi Foto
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

    # Tipografi Resmi
    style_title = ParagraphStyle(
        'FTitle',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=14,
        leading=18,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'FSub',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=9,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=6,
    )
    style_section = ParagraphStyle(
        'FSection',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=10,
        leading=13,
        textColor=colors.HexColor('#1E3A8A'),
        spaceBefore=8,
        spaceAfter=4,
    )
    style_cell = ParagraphStyle(
        'FCell',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_bold = ParagraphStyle(
        'FCellBold',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11.5,
        textColor=colors.HexColor('#0F172A'),
    )
    style_cell_header = ParagraphStyle(
        'FCellHeader',
        parent=styles['Normal'],
        fontName='Helvetica-Bold',
        fontSize=8.5,
        leading=11.5,
        alignment=TA_CENTER,
        textColor=colors.white,
    )
    style_cell_center = ParagraphStyle(
        'FCellCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=11.5,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )
    style_sign_center = ParagraphStyle(
        'FSignCenter',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8.5,
        leading=12,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#0F172A'),
    )

    story = []

    # 1. Header Dokumen (Navy Theme)
    story.append(Paragraph("LAPORAN PEMERIKSAAN &amp; PERAWATAN FASILITAS ASRAMA", style_title))
    category_title = f"SUB MENU: {report.category.upper()}"
    story.append(Paragraph(f"{category_title} &bull; BALAI PENDIDIKAN DAN PELATIHAN PENERBANGAN CURUG", style_sub))
    story.append(HRFlowable(width="100%", thickness=1.5, color=colors.HexColor('#1E3A8A'), spaceAfter=8, spaceBefore=2))

    # 2. Metadata Grid Pemeriksaan
    officer_name = report.officer.full_name if (report.officer and report.officer.full_name) else (report.officer.username if report.officer else "Teknisi")
    officer_role = getattr(report.officer, 'role', 'Teknisi Fasilitas Asrama')
    check_date_str = format_date_id(report.check_date)
    update_time_str = timezone.localtime(report.pdf_updated_at or timezone.now()).strftime('%d/%m/%Y %H:%M WIB')

    # Format lokasi
    if report.building:
        lokasi_utama = f"Gedung {report.building.name}"
    elif report.location_manual:
        lokasi_utama = report.location_manual
    else:
        lokasi_utama = "Area Asrama"

    # Status Badge
    if report.status == 'Baik':
        status_html = "<font color='#059669'><b>NORMAL / BAIK</b></font>"
    elif report.status == 'Perlu Perbaikan':
        status_html = "<font color='#D97706'><b>PERLU PERBAIKAN / PEMANTAUAN</b></font>"
    else:
        status_html = "<font color='#DC2626'><b>RUSAK / MENUNGGU UNIT</b></font>"

    meta_table_data = [
        [
            Paragraph(f"<b>Tanggal Pemeriksaan:</b> {check_date_str}", style_cell),
            Paragraph(f"<b>Teknisi / Petugas:</b> {officer_name}", style_cell),
        ],
        [
            Paragraph(f"<b>Sub Menu / Kategori:</b> <b>{report.category}</b>", style_cell),
            Paragraph(f"<b>Jabatan / Peran:</b> {officer_role}", style_cell),
        ],
        [
            Paragraph(f"<b>Lokasi Fasilitas:</b> {lokasi_utama}", style_cell),
            Paragraph(f"<b>Kondisi Hasil:</b> {status_html}", style_cell),
        ],
        [
            Paragraph(f"<b>Bagian Lain:</b> {report.bagian_lain or '<i>(Tidak ada)</i>'}", style_cell),
            Paragraph(f"<b>Waktu Update PDF:</b> {update_time_str}", style_cell),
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

    # 3. Jadwal Perawatan Rutin Berikutnya (Highlight Callout)
    if report.next_maintenance_date or report.is_routine_maintenance:
        next_date_str = format_date_id(report.next_maintenance_date)
        schedule_table_data = [
            [
                Paragraph(
                    f"<b><font color='#1E3A8A' size='9.5'>JADWAL PERAWATAN RUTIN BERIKUTNYA: &nbsp; "
                    f"<font color='#059669'>{next_date_str.upper()}</font></font></b><br/>"
                    f"<font color='#475569' size='8'>Sistem secara otomatis menjadwalkan siklus pemeliharaan berkala untuk fasilitas {report.category} ini.</font>",
                    style_cell
                )
            ]
        ]
        schedule_table = Table(schedule_table_data, colWidths=[545])
        schedule_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#EFF6FF')),
            ('BOX', (0, 0), (-1, -1), 1.2, colors.HexColor('#2563EB')),
            ('TOPPADDING', (0, 0), (-1, -1), 5),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 10),
        ]))
        story.append(schedule_table)
        story.append(Spacer(1, 6))

    # 4. Bagian I: Kegiatan & Tindakan Pemeriksaan / Perawatan (Dinamis sesuai konfigurasi Admin)
    story.append(Paragraph("I. KEGIATAN &amp; TINDAKAN YANG DILAKUKAN", style_section))

    from .models import FacilityCareActivityItem
    from .services import get_report_activity_rows

    # Kamus label fallback untuk kunci bawaan lama
    default_sub_labels = {
        'bersihkan_filter_evaporator': 'Bersihkan filter dan evaporator',
        'cek_freon': 'Cek freon & tekanan pendingin',
        'saluran_drain': 'Saluran drain / pembuangan air',
        'kelistrikan': 'Kelistrikan & kabel koneksi',
        'kebisingan': 'Tingkat kebisingan & getaran unit',
        'strainer_filter': 'Pembersihan strainer / filter saringan & impeller',
        'tekanan_air': 'Cek tekanan air & pressure switch',
        'saluran_valve': 'Pemeriksaan pemipaan, valve & cek kebocoran',
        'kelistrikan_panel': 'Pengecekan kelistrikan, panel kontrol & otomatis',
        'bearing_pelumasan': 'Pengecekan bearing, getaran & pelumasan motor',
        'panel_mcb': 'Cek panel MCB & baut terminal kabel',
        'tegangan_beban': 'Cek tegangan listrik & beban fase',
        'grounding': 'Cek sistem grounding & pentanahan',
        'lampu_saklar_stopkontak': 'Pemeriksaan saklar, stop kontak & armatur lampu',
        'pembersihan_panel': 'Pembersihan box panel listrik dari debu & kotoran',
    }

    act_table_data = [
        [
            Paragraph("No", style_cell_header),
            Paragraph("Kegiatan yang Dilakukan", style_cell_header),
            Paragraph("Status", style_cell_header),
            Paragraph("Rincian Pelaksanaan &amp; Spesifikasi", style_cell_header),
        ],
    ]

    activity_rows = get_report_activity_rows(report)
    if activity_rows:
        for row in activity_rows:
            idx = row['index']
            item = row['item']
            checked = row['checked']
            detail = row['detail']
            sub_list = row['sub_checklist']
            label_map = {**default_sub_labels, **row['sub_label_map']}
            next_date = row['next_date']

            if item.activity_type == FacilityCareActivityItem.TYPE_ROUTINE:
                if checked:
                    status_html = "<font color='#059669'><b>[Terlaksana]</b></font>"
                    if sub_list:
                        detail_html = "<br/>".join([
                            f"&bull; <b>[&#10003;]</b> {xml_escape(str(label_map.get(sk, sk)))}"
                            for sk in sub_list
                        ])
                    else:
                        detail_html = "<i>Pemeriksaan rutin seluruh komponen standar telah diselesaikan.</i>"
                    if next_date:
                        detail_html += f"<br/><font color='#1E3A8A'><b>Jadwal Perawatan Berikutnya:</b> {xml_escape(format_date_id(next_date))}</font>"
                else:
                    status_html = "<font color='#64748B'><i>[Tidak Dilakukan]</i></font>"
                    detail_html = "<font color='#94A3B8'>Tidak ada jadwal perawatan rutin pada sesi ini.</font>"
            elif item.activity_type == FacilityCareActivityItem.TYPE_CHECKBOX_ONLY:
                if checked:
                    status_html = "<font color='#059669'><b>[Terlaksana]</b></font>"
                    detail_html = xml_escape(detail).replace('\n', '<br/>') if detail else "Telah dilaksanakan dan diverifikasi."
                else:
                    status_html = "<font color='#64748B'><i>[-]</i></font>"
                    detail_html = "<font color='#94A3B8'>Tidak dilaksanakan pada sesi ini.</font>"
            else:
                if checked:
                    status_html = "<font color='#059669'><b>[Terlaksana]</b></font>"
                    detail_html = xml_escape(detail).replace('\n', '<br/>') if detail else "Telah dilaksanakan sesuai prosedur teknis."
                else:
                    status_html = "<font color='#64748B'><i>[-]</i></font>"
                    detail_html = f"<font color='#94A3B8'>Tidak ada {xml_escape(item.title.lower())}.</font>"

            act_table_data.append([
                Paragraph(str(idx), style_cell_center),
                Paragraph(f"<b>{xml_escape(item.title)}</b>", style_cell_bold),
                Paragraph(status_html, style_cell_center),
                Paragraph(detail_html, style_cell),
            ])
    else:
        act_table_data.append([
            Paragraph("-", style_cell_center),
            Paragraph("<i>Belum ada daftar kegiatan yang dikonfigurasi.</i>", style_cell),
            Paragraph("-", style_cell_center),
            Paragraph("-", style_cell),
        ])

    act_table = Table(act_table_data, colWidths=[24, 150, 75, 296])
    act_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
    ]))
    story.append(act_table)
    story.append(Spacer(1, 6))

    # 5. Bagian II: Cakupan Lokasi, Kamar & Bagian Lain
    story.append(Paragraph("II. CAKUPAN LOKASI, KAMAR &amp; FASILITAS TERPERIKSA", style_section))

    rooms_text = ", ".join(report.rooms) if report.rooms else "<i>(Tidak ada kamar khusus diceklist)</i>"
    if report.rooms:
        rooms_display = f"<b>{len(report.rooms)} Kamar:</b> {rooms_text}"
    else:
        rooms_display = rooms_text

    loc_table_data = [
        [
            Paragraph("<b>Lokasi / Gedung Asrama</b>", style_cell_bold),
            Paragraph(lokasi_utama, style_cell),
        ],
        [
            Paragraph("<b>Nomor Kamar Terceklist</b>", style_cell_bold),
            Paragraph(rooms_display, style_cell),
        ],
        [
            Paragraph("<b>Bagian Lain (Fasilitas Lain)</b>", style_cell_bold),
            Paragraph(report.bagian_lain or "<i>(Tidak diisi)</i>", style_cell),
        ],
    ]
    loc_table = Table(loc_table_data, colWidths=[174, 371])
    loc_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (0, -1), colors.HexColor('#F1F5F9')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
    ]))
    story.append(loc_table)
    story.append(Spacer(1, 6))

    # 6. Bagian III: Catatan & Bukti Dokumentasi Foto
    story.append(Paragraph("III. CATATAN TEMUAN &amp; DOKUMENTASI", style_section))

    notes_text = report.notes or "Pemeriksaan dan perawatan telah diselesaikan sesuai standar teknis dan prosedur operasional baku."
    photo_flowable = None
    if report.photo:
        try:
            photo_path = report.photo.path
            if os.path.exists(photo_path):
                photo_flowable = Image(photo_path, width=170, height=105)
                photo_flowable.hAlign = 'CENTER'
        except Exception as e:
            print("Gagal memuat foto dokumentasi:", e)
            photo_flowable = None

    if photo_flowable:
        note_doc_data = [
            [
                Paragraph(f"<b>Catatan Rekomendasi / Temuan Teknis:</b><br/>{notes_text}", style_cell),
                [
                    Paragraph("<b>Foto Dokumentasi Bukti:</b>", style_cell_center),
                    Spacer(1, 3),
                    photo_flowable
                ]
            ]
        ]
        note_doc_table = Table(note_doc_data, colWidths=[355, 190])
    else:
        note_doc_data = [
            [
                Paragraph(f"<b>Catatan Rekomendasi / Temuan Teknis:</b><br/>{notes_text}", style_cell)
            ]
        ]
        note_doc_table = Table(note_doc_data, colWidths=[545])

    note_doc_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor('#F8FAFC')),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor('#CBD5E1')),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#E2E8F0')),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 8),
        ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
    ]))
    story.append(note_doc_table)
    story.append(Spacer(1, 14))

    # Kolom Tanda Tangan: Mengetahui Kepala Unit Asrama (ADE SUGANDI) & Pembuat Laporan
    show_kanit = getattr(report, 'show_kanit_signature', True)
    kanit_img_path = get_signature_image_path()
    ttd_flowable = None
    if show_kanit and kanit_img_path:
        try:
            ttd_flowable = Image(kanit_img_path, width=105, height=52)
            ttd_flowable.hAlign = 'CENTER'
        except Exception as e:
            print("Gagal memuat tanda tangan kanit:", e)
            ttd_flowable = None

    if not ttd_flowable:
        ttd_flowable = Spacer(1, 52)

    officer_sig_data = getattr(report, 'officer_signature', '')
    officer_flowable = None
    if officer_sig_data:
        try:
            raw_b64 = officer_sig_data
            if 'base64,' in raw_b64:
                raw_b64 = raw_b64.split('base64,', 1)[1]
            raw_bytes = base64.b64decode(raw_b64.strip())
            officer_flowable = Image(io.BytesIO(raw_bytes), width=105, height=52)
            officer_flowable.hAlign = 'CENTER'
        except Exception as e:
            print("Gagal decode tanda tangan teknisi:", e)
            officer_flowable = None

    if not officer_flowable:
        officer_flowable = Spacer(1, 52)

    left_sign = [
        Paragraph("Mengetahui,<br/><b>Kepala Unit Asrama</b>", style_sign_center),
        Spacer(1, 2),
        ttd_flowable,
        Spacer(1, 2),
        Paragraph("<b><u>ADE SUGANDI</u></b>", style_sign_center),
    ]

    right_sign = [
        Paragraph(f"Curug, {check_date_str}<br/><b>Pembuat Laporan,</b>", style_sign_center),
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

    story.append(KeepTogether([sign_table]))

    doc.build(story, canvasmaker=NumberedCanvas)
    return buf.getvalue()


def save_facility_care_pdf_file(report):
    """
    Menyimpan file PDF ke model FacilityMaintenanceReport:
    - Menimpa berkas lama milik akun/petugas ini bila ada pembaruan
    - Setiap pemilik akun memiliki berkas PDF tersendiri
    """
    pdf_bytes = generate_facility_care_pdf_bytes(report)
    date_code = report.check_date.strftime('%Y%m%d') if hasattr(report.check_date, 'strftime') else str(report.check_date).replace('-', '')
    cat_code = report.category.replace(' ', '_').upper()
    user_tag = "".join(c for c in report.officer.username if c.isalnum() or c in ['_', '-']).upper() if report.officer else f"USER_{report.officer_id}"
    filename = f"PERAWATAN_{cat_code}_{user_tag}_{date_code}.pdf"

    if report.pdf_file:
        try:
            report.pdf_file.delete(save=False)
        except Exception:
            pass

    report.pdf_file.save(filename, ContentFile(pdf_bytes), save=False)
    report.pdf_updated_at = timezone.now()
    report.save(update_fields=['pdf_file', 'pdf_updated_at', 'updated_at'])
    return report
