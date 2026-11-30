import io
import os
import re
import unicodedata
from datetime import datetime
from django.utils import timezone
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.pagebreak import Break

from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import cm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, PageBreak
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

# Kamus konversi karakter homoglyph (Cyrillic, Greek, dsb yang menyerupai huruf Latin)
HOMOGLYPH_MAP = {
    # Cyrillic uppercase to Latin lookalikes
    '\u0410': 'A',  # ? -> A
    '\u0412': 'B',  # ? -> B
    '\u0421': 'C',  # ? -> C
    '\u0415': 'E',  # ? -> E
    '\u041d': 'H',  # ? -> H
    '\u0406': 'I',  # ? -> I
    '\u0408': 'J',  # ? -> J
    '\u041a': 'K',  # ? -> K
    '\u041c': 'M',  # ? -> M
    '\u041e': 'O',  # ? -> O
    '\u0420': 'P',  # ? -> P
    '\u0405': 'S',  # ? -> S
    '\u0422': 'T',  # ? -> T
    '\u0423': 'Y',  # ? -> Y
    '\u0425': 'X',  # ? -> X
    # Cyrillic lowercase to Latin lookalikes
    '\u0430': 'a',  # ? -> a
    '\u0432': 'b',  # ? -> b
    '\u0441': 'c',  # ? -> c
    '\u0435': 'e',  # ? -> e
    '\u0456': 'i',  # ? -> i
    '\u0458': 'j',  # ? -> j
    '\u043a': 'k',  # ? -> k
    '\u043c': 'm',  # ? -> m
    '\u043e': 'o',  # ? -> o
    '\u0440': 'p',  # ? -> p
    '\u0455': 's',  # ? -> s
    '\u0442': 't',  # ? -> t
    '\u0443': 'y',  # ? -> y
    '\u0445': 'x',  # ? -> x
    # Greek uppercase
    '\u0391': 'A', '\u0392': 'B', '\u0395': 'E', '\u0397': 'H', '\u0399': 'I',
    '\u039a': 'K', '\u039c': 'M', '\u039d': 'N', '\u039f': 'O', '\u03a1': 'P',
    '\u03a4': 'T', '\u03a5': 'Y', '\u03a7': 'X', '\u0396': 'Z',
    # Greek lowercase
    '\u03b1': 'a', '\u03bf': 'o', '\u03bd': 'v',
    # Zero-width & non-standard spaces / joiners
    '\u00a0': ' ', '\u200b': '', '\u200c': '', '\u200d': '', '\u2060': '', '\ufeff': '',
}

def clean_text_for_export(val):
    """
    Membersihkan teks dari homoglyph (misal huruf Cyrillic/Greek yang menyerupai huruf Latin),
    zero-width characters (seperti Word Joiner \u2060), dan karakter non-standar agar dapat terbaca
    sempurna baik saat di-export ke PDF maupun Excel.
    """
    if val is None:
        return ""
    s = str(val)
    if not s:
        return ""
    s = unicodedata.normalize('NFKC', s)
    return ''.join(HOMOGLYPH_MAP.get(c, c) for c in s)


PDF_FONT_REGULAR = 'Helvetica'
PDF_FONT_BOLD = 'Helvetica-Bold'
PDF_FONT_OBLIQUE = 'Helvetica-Oblique'

def init_pdf_unicode_fonts():
    """
    Mendaftarkan font TrueType Unicode (misal Arial / Calibri) ke ReportLab agar mampu merender
    seluruh karakter Unicode tanpa menghasilkan kotak hitam (tofu).
    """
    global PDF_FONT_REGULAR, PDF_FONT_BOLD, PDF_FONT_OBLIQUE
    font_candidates = [
        ('Arial', 'C:/Windows/Fonts/arial.ttf', 'C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/ariali.ttf'),
        ('Arial', 'C:\\Windows\\Fonts\\arial.ttf', 'C:\\Windows\\Fonts\\arialbd.ttf', 'C:\\Windows\\Fonts\\ariali.ttf'),
        ('Calibri', 'C:/Windows/Fonts/calibri.ttf', 'C:/Windows/Fonts/calibrib.ttf', 'C:/Windows/Fonts/calibrii.ttf'),
        ('DejaVuSans', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf'),
    ]
    for family, reg_path, bold_path, ital_path in font_candidates:
        if os.path.exists(reg_path) and os.path.exists(bold_path):
            try:
                reg_name = f"{family}-Unicode"
                bold_name = f"{family}-Bold-Unicode"
                ital_name = f"{family}-Italic-Unicode" if (ital_path and os.path.exists(ital_path)) else reg_name

                if reg_name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(reg_name, reg_path))
                if bold_name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                if ital_path and os.path.exists(ital_path) and ital_name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(ital_name, ital_path))

                PDF_FONT_REGULAR = reg_name
                PDF_FONT_BOLD = bold_name
                PDF_FONT_OBLIQUE = ital_name
                return
            except Exception:
                pass

init_pdf_unicode_fonts()


def clean_filename(name):
    """Membersihkan karakter khusus pada nama file."""
    cleaned = re.sub(r'[\\/*?:"<>|]', '_', name or 'Diklat')
    cleaned = re.sub(r'\s+', '_', cleaned).strip('_')
    return cleaned[:60]


def format_room_bed(p):
    """
    Format gedung & kamar yang disederhanakan.
    Contoh: 'Arjuna-101 Bed A'
    """
    bldg = (p.get('building_name') or '').strip()
    rm = (p.get('room_number') or p.get('room_key') or '').strip()
    bed = (p.get('bed_code') or '').strip()

    # Normalisasi kode bed agar konsisten 'Bed X'
    if bed.lower().startswith('bed'):
        bed = re.sub(r'(?i)^bed\s*', '', bed).strip()

    if bldg and rm.startswith(bldg + '-'):
        room_label = rm
    elif bldg and rm:
        room_label = f"{bldg}-{rm}"
    else:
        room_label = rm or bldg or '-'

    if bed:
        return f"{room_label} Bed {bed}"
    return room_label


def get_column_definitions(selected_columns=None, include_ttd=False):
    """
    Definisi kolom standar yang dapat dipilih (checklist) saat export.
    Isi kolom Unit Kerja dibuat rata tengah (center).
    """
    all_cols = [
        ('no', 'NO', 7, 'center'),
        ('name', 'NAMA PESERTA / PENGHUNI', 30, 'left'),
        ('gender', 'JENIS KELAMIN', 18, 'center'),
        ('institution', 'UNIT KERJA / ALAMAT', 30, 'center'), # Rata tengah sesuai permintaan
        ('wa', 'NO. HP / WA', 20, 'center'),
        ('room', 'GEDUNG & NOMOR KAMAR', 28, 'center'),
    ]
    if selected_columns:
        cols = [c for c in all_cols if c[0] in selected_columns]
    else:
        cols = list(all_cols)

    # Pastikan kolom No selalu ada di awal
    if not any(c[0] == 'no' for c in cols):
        cols.insert(0, ('no', 'NO', 7, 'center'))

    # Tambahkan kolom TTD di akhir kolom jika dicentang
    if include_ttd or (selected_columns and 'ttd' in selected_columns):
        if not any(c[0] == 'ttd' for c in cols):
            cols.append(('ttd', 'TANDA TANGAN (TTD)', 24, 'center'))

    return cols


def get_export_title(to_req):
    """
    Menghasilkan judul dokumen export sesuai permintaan:
    Judul diawali 'DAFTAR PESERTA DIKLAT' tanpa tanda titik dua (:).
    Jika nama diklat ada, disambungkan tanpa pengulangan kata 'DIKLAT'.
    Contoh: 'DAFTAR PESERTA DIKLAT NAVIGASI UDARA'
    """
    t_name = (getattr(to_req, 'training_name', '') or '').strip()
    if not t_name:
        return "DAFTAR PESERTA DIKLAT"
    t_clean = re.sub(r'^diklat\s*', '', t_name, flags=re.IGNORECASE).strip()
    if t_clean and t_clean.upper() != 'DIKLAT':
        return f"DAFTAR PESERTA DIKLAT {t_clean.upper()}"
    return "DAFTAR PESERTA DIKLAT"


def get_room_identifier(p, idx):
    """Mengidentifikasi kunci unik kamar peserta untuk pengelompokan nomor urut."""
    r_id = p.get('room_id')
    if r_id:
        return f"id_{r_id}"
    bldg = (p.get('building_name') or '').strip().lower()
    rm = (p.get('room_number') or p.get('room_key') or '').strip().lower()
    if rm and rm not in ('-', 'none'):
        return f"{bldg}_{rm}"
    return f"noroom_{idx}"


def compute_room_numbers(participants):
    """
    Menetapkan nomor urut baris berdasarkan kamar:
    Peserta dengan kamar yang sama dijadikan satu nomor urut yang sama.
    """
    room_map = {}
    current_room_no = 0
    assigned_numbers = []
    for idx, p in enumerate(participants, 1):
        key = get_room_identifier(p, idx)
        if key not in room_map:
            current_room_no += 1
            room_map[key] = current_room_no
        assigned_numbers.append(room_map[key])
    return assigned_numbers


def get_merge_spans(numbers):
    """
    Mencari rentang baris berturut-turut yang memiliki nomor kamar yang sama
    dalam satu chunk/halaman untuk dilakukan penggabungan sel (merge/span).
    """
    spans = []
    if not numbers:
        return spans
    start = 0
    for i in range(1, len(numbers)):
        if numbers[i] != numbers[start]:
            if i - 1 > start:
                spans.append((start, i - 1, numbers[start]))
            start = i
    if len(numbers) - 1 > start:
        spans.append((start, len(numbers) - 1, numbers[start]))
    return spans


def generate_to_participants_excel(to_req, participants, selected_columns=None, include_ttd=False, title=None):
    """
    Membuat file Excel (.xlsx) dengan spesifikasi:
    - Default kertas A4, Landscape
    - Mampu memuat 20 baris penghuni yang masuk per lembar cetak
    - Jika data lebih dari 20 penghuni, masuk ke lembar berikutnya (Page Break setiap 20 baris)
    - Full colour
    - Judul file & Tabel: Nama Diklat (atau judul kustom jika diberikan)
    - Nama TO berada di luar tabel tanpa border dan shading, 1 baris rata kanan bagian atas
    - Bagian gedung & kamar disederhanakan (Contoh: Arjuna-101 Bed A)
    - Isi kolom Unit Kerja dibuat center
    - Header tabel: Center, Huruf Kapital, Navy background
    - Opsi kolom TTD di akhir kolom
    """
    wb = openpyxl.Workbook()
    ws = wb.active

    doc_title = clean_text_for_export(title or get_export_title(to_req))
    sheet_title = clean_filename(title or to_req.training_name or 'Peserta')[:30]
    ws.title = sheet_title

    # Konfigurasi Page Setup: Default Kertas A4, Landscape
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.fitToPage = True

    # Margin kertas A4 Landscape: Margin Bawah 1.5 cm (0.591 inci)
    ws.page_margins.left = 0.4
    ws.page_margins.right = 0.4
    ws.page_margins.top = 0.5
    ws.page_margins.bottom = round(1.5 / 2.54, 3)
    ws.page_margins.header = 0.3
    ws.page_margins.footer = 0.3

    # Header & Baris Judul berulang di setiap lembar cetak
    ws.print_title_rows = '1:4'

    # Footer
    ws.oddFooter.left.text = "Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug"
    ws.oddFooter.right.text = "Lembar &P dari &N"

    cols_def = get_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def)

    # Palet Warna Full Colour SADEWA
    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid") # Deep Navy Header
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid") # Putih Bersih
    alt_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")   # Shading Soft Blue Full Colour
    ttd_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")   # Kolom TTD Lembut

    font_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=10, italic=True, color="475569")
    font_to = Font(name="Calibri", size=10.5, bold=True, color="0F172A")
    font_header = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=10.5, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=10.5, bold=True, color="0F172A")
    font_cell_no = Font(name="Calibri", size=10.5, bold=True, color="1E3A8A")
    font_cell_male = Font(name="Calibri", size=10.5, bold=True, color="0284C7")
    font_cell_female = Font(name="Calibri", size=10.5, bold=True, color="DB2777")
    font_cell_room = Font(name="Calibri", size=10.5, bold=True, color="059669")

    border_thin = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    # 1. Judul Tabel: Sesuai Judul Dokumen (Format: 'DAFTAR PESERTA DIKLAT ...' tanpa titik dua)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    cell_t = ws.cell(row=1, column=1, value=doc_title)
    cell_t.font = font_title
    cell_t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24

    # 2. Sub-judul: Periode & Lokasi
    check_in_str = to_req.check_in.strftime('%d/%m/%Y') if hasattr(to_req.check_in, 'strftime') else str(to_req.check_in)
    check_out_str = to_req.check_out.strftime('%d/%m/%Y') if hasattr(to_req.check_out, 'strftime') else str(to_req.check_out)
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    cell_s = ws.cell(row=2, column=1, value=f"Periode Check In: {check_in_str} s.d Check Out: {check_out_str} | Lokasi: Asrama BP3 Curug")
    cell_s.font = font_sub
    cell_s.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # 3. Baris 3: Nama TO berada di luar tabel tanpa border dan shading, 1 baris rata Kanan
    to_name = clean_text_for_export((to_req.to_user.full_name or to_req.to_user.username) if getattr(to_req, 'to_user', None) else 'Training Officer')
    ws.row_dimensions[3].height = 20
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=num_cols)
    cell_to = ws.cell(row=3, column=1, value=f"Training Officer (TO): {to_name}")
    cell_to.font = font_to
    cell_to.alignment = Alignment(horizontal="right", vertical="center")
    # Tanpa border dan shading pada baris Nama TO

    # 4. Baris 4: Header Tabel (Center, Huruf Kapital, Navy Full Colour)
    ws.row_dimensions[4].height = 26
    for c_idx, (_, label, width, _) in enumerate(cols_def, 1):
        c = ws.cell(row=4, column=c_idx, value=label.upper())
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(
            left=Side(border_style="thin", color="0F172A"),
            right=Side(border_style="thin", color="0F172A"),
            top=Side(border_style="medium", color="0F172A"),
            bottom=Side(border_style="medium", color="0F172A")
        )
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = width

    # 5. Baris 5+: Data Peserta (Maksimal 20 baris per lembar, full page dengan margin bawah 1.5 cm)
    CHUNK_SIZE = 20
    AVAILABLE_DATA_HEIGHT = 425.0

    no_col_excel = None
    for c_i, (k, _, _, _) in enumerate(cols_def, 1):
        if k == 'no':
            no_col_excel = c_i
            break

    all_room_numbers = compute_room_numbers(participants)

    if not participants:
        ws.row_dimensions[5].height = AVAILABLE_DATA_HEIGHT
        ws.merge_cells(start_row=5, start_column=1, end_row=5, end_column=num_cols)
        c_empty = ws.cell(row=5, column=1, value="Belum ada penghuni / peserta Diklat yang terdaftar.")
        c_empty.font = Font(name="Calibri", size=10.5, italic=True, color="64748B")
        c_empty.alignment = Alignment(horizontal="center", vertical="center")
        for c_idx in range(1, num_cols + 1):
            ws.cell(row=5, column=c_idx).border = cell_border
    else:
        participant_chunks = [participants[i:i + CHUNK_SIZE] for i in range(0, len(participants), CHUNK_SIZE)]
        total_chunks = len(participant_chunks)
        page1_len = len(participant_chunks[0]) if participant_chunks else 0
        page1_row_h = (AVAILABLE_DATA_HEIGHT / page1_len) if page1_len > 0 else 21.25

        global_idx = 0
        for chunk_idx, chunk in enumerate(participant_chunks, 1):
            chunk_len = len(chunk)
            # Jika terdapat lebih dari 1 halaman, ukuran baris di halaman berikutnya mengikuti ukuran baris halaman 1
            if total_chunks > 1:
                row_h = page1_row_h
            else:
                row_h = AVAILABLE_DATA_HEIGHT / chunk_len if chunk_len > 0 else 21.25
            chunk_start_no = (chunk_idx - 1) * CHUNK_SIZE
            chunk_start_r = 4 + chunk_start_no + 1
            chunk_room_numbers = all_room_numbers[chunk_start_no : chunk_start_no + chunk_len]

            for p_in_c, p in enumerate(chunk, 1):
                global_idx += 1
                r_idx = 4 + global_idx
                ws.row_dimensions[r_idx].height = row_h
                room_num = chunk_room_numbers[p_in_c - 1]
                row_fill = alt_fill if (room_num % 2 == 0) else white_fill

                for c_idx, (col_key, _, _, align_type) in enumerate(cols_def, 1):
                    val = ""
                    c_font = font_cell
                    if col_key == 'no':
                        val = room_num
                        c_font = font_cell_no
                    elif col_key == 'name':
                        val = clean_text_for_export(p.get('guest_name')) or '-'
                        c_font = font_cell_bold
                    elif col_key == 'gender':
                        val = clean_text_for_export(p.get('gender')) or '-'
                        if val == 'Laki-laki':
                            c_font = font_cell_male
                        elif val == 'Perempuan':
                            c_font = font_cell_female
                    elif col_key == 'institution':
                        val = clean_text_for_export(p.get('institution')) or '-'
                    elif col_key == 'wa':
                        val = clean_text_for_export(p.get('guest_wa')) or '-'
                    elif col_key == 'room':
                        val = clean_text_for_export(format_room_bed(p))
                        c_font = font_cell_room
                    elif col_key == 'ttd':
                        val = "" # Kolom TTD tanpa angka dan titik-titik

                    c = ws.cell(row=r_idx, column=c_idx, value=val)
                    c.font = c_font
                    c.fill = ttd_fill if col_key == 'ttd' else row_fill
                    c.border = cell_border
                    align_h = align_type
                    c.alignment = Alignment(horizontal=align_h, vertical="center", wrap_text=True)

                # Jika data lebih dari 20 penghuni, setiap 20 baris dipisah ke lembar berikutnya
                if global_idx % CHUNK_SIZE == 0 and global_idx < len(participants):
                    ws.row_breaks.append(Break(id=r_idx))

            # Gabungkan nomor baris untuk penghuni dengan kamar yang sama (merge cells) dalam lembar ini
            if no_col_excel is not None:
                spans = get_merge_spans(chunk_room_numbers)
                for s_i, e_i, _ in spans:
                    m_start = chunk_start_r + s_i
                    m_end = chunk_start_r + e_i
                    ws.merge_cells(start_row=m_start, start_column=no_col_excel, end_row=m_end, end_column=no_col_excel)
                    ws.cell(row=m_start, column=no_col_excel).alignment = Alignment(horizontal="center", vertical="center")

    ws.views.sheetView[0].showGridLines = True

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class NumberedCanvas(canvas.Canvas):
    """Canvas dua tahap untuk menambahkan nomor halaman 'Lembar X dari Y' dan catatan kaki resmi."""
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
        self.setFont(PDF_FONT_REGULAR, 8)
        self.setFillColor(colors.HexColor('#64748B'))
        # Catatan kaki kiri
        self.drawString(20, 12, 'Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug')
        # Catatan halaman kanan
        page_text = f"Lembar {self._pageNumber} dari {page_count}"
        self.drawRightString(landscape(A4)[0] - 20, 12, page_text)
        self.restoreState()


def generate_to_participants_pdf(to_req, participants, selected_columns=None, include_ttd=False, title=None):
    """
    Membuat dokumen PDF (A4 Landscape) dengan ReportLab sesuai spesifikasi:
    - Default kertas A4, Landscape
    - Mampu memuat 20 baris penghuni yang masuk per lembar cetak
    - Jika data lebih dari 20 penghuni, masuk ke lembar berikutnya
    - Jika baris penghuni yang masuk kurang dari 20 baris maka dibuat full page dengan margin bawah 1.5 cm
    - Full colour
    - Judul file & Tabel: Nama Diklat (atau judul kustom jika diberikan)
    - Nama TO berada di luar tabel tanpa border dan shading, 1 baris bagian atas rata Kanan
    - Bagian gedung & kamar disederhanakan (Contoh: Arjuna-101 Bed A)
    - Isi kolom Unit Kerja dibuat center
    - Header tabel: Center, Huruf Kapital, Navy background
    - Opsi kolom TTD di akhir kolom
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=16,
        bottomMargin=1.5 * cm
    )
    styles = getSampleStyleSheet()

    cols_def = get_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def)

    # Lebar kertas A4 landscape: 841.89 pt, margin kiri & kanan: 20 pt -> lebar tabel: 801.89 pt
    available_width = landscape(A4)[0] - 40.0
    total_requested_width = sum(w for _, _, w, _ in cols_def)
    col_widths = [(w / total_requested_width) * available_width for _, _, w, _ in cols_def]

    style_title = ParagraphStyle(
        'DiklatDocTitle',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'DiklatDocSub',
        parent=styles['Normal'],
        fontName=PDF_FONT_OBLIQUE,
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=3,
    )
    style_to_right = ParagraphStyle(
        'TOHeaderRight',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=9,
        leading=12,
        alignment=TA_RIGHT,
        textColor=colors.HexColor('#0F172A'),
        spaceAfter=4,
    )
    th_style = ParagraphStyle(
        'TH_Style',
        alignment=TA_CENTER,
        fontName=PDF_FONT_BOLD,
        fontSize=9.5,
        leading=12,
        textColor=colors.white
    )

    to_name = clean_text_for_export((to_req.to_user.full_name or to_req.to_user.username) if getattr(to_req, 'to_user', None) else 'Training Officer')
    check_in_str = to_req.check_in.strftime('%d/%m/%Y') if hasattr(to_req.check_in, 'strftime') else str(to_req.check_in)
    check_out_str = to_req.check_out.strftime('%d/%m/%Y') if hasattr(to_req.check_out, 'strftime') else str(to_req.check_out)

    # Header & Penomoran Kamar
    no_col_pdf = None
    for c_i, (k, _, _, _) in enumerate(cols_def):
        if k == 'no':
            no_col_pdf = c_i
            break

    all_room_numbers = compute_room_numbers(participants)

    # Pecah data peserta menjadi kelompok maksimal 20 baris per lembar
    # Jika baris peserta kurang dari 20, tabel dibuat full page sampai batas margin bawah 1.5 cm
    CHUNK_SIZE = 20
    AVAILABLE_DATA_HEIGHT = 450.0  # Tinggi area data agar tepat memenuhi full page sampai margin bawah 1.5 cm
    chunks = [participants[i:i + CHUNK_SIZE] for i in range(0, len(participants), CHUNK_SIZE)] or [[]]
    total_pages_est = len(chunks)

    story = []
    doc_title = clean_text_for_export(title or get_export_title(to_req))

    for page_idx, chunk in enumerate(chunks, 1):
        if page_idx > 1:
            story.append(PageBreak())

        # Header lembar dokumen
        story.append(Paragraph(doc_title, style_title))
        story.append(Paragraph(f"Periode Check In: {check_in_str} s.d Check Out: {check_out_str} &bull; Lokasi: Asrama BP3 Curug", style_sub))
        story.append(Paragraph(f"<b>Training Officer (TO):</b> {to_name}", style_to_right))

        table_data = []

        # Row 0: Header Tabel
        hdr_row = []
        for _, label, _, _ in cols_def:
            hdr_row.append(Paragraph(f"<b>{label.upper()}</b>", th_style))
        table_data.append(hdr_row)

        if not chunk:
            empty_style = ParagraphStyle(
                'EmptyNoticeStyle',
                alignment=TA_CENTER,
                fontName=PDF_FONT_OBLIQUE,
                fontSize=9.5,
                leading=12,
                textColor=colors.HexColor('#64748B')
            )
            empty_row = [Paragraph("Belum ada penghuni / peserta Diklat yang terdaftar.", empty_style)]
            empty_row.extend([''] * (num_cols - 1))
            table_data.append(empty_row)

            row_heights = [24.0, AVAILABLE_DATA_HEIGHT]
            t = Table(table_data, colWidths=col_widths, rowHeights=row_heights)
            t.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
                ('BOX', (0, 0), (-1, -1), 1.0, colors.HexColor('#1E3A8A')),
                ('SPAN', (0, 1), (-1, 1)),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
                ('TOPPADDING', (0, 0), (-1, 0), 4),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
                ('TOPPADDING', (0, 1), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
            ]))
            story.append(t)
            continue

        # Baris Data Peserta (Maksimal 20 baris per lembar)
        chunk_len = len(chunk)
        page1_len = len(chunks[0]) if chunks else 0
        page1_data_row_height = (AVAILABLE_DATA_HEIGHT / page1_len) if page1_len > 0 else 22.5

        # Jika terdapat lebih dari 1 halaman, ukuran baris di halaman berikutnya mengikuti ukuran baris halaman 1
        if total_pages_est > 1:
            data_row_height = page1_data_row_height
        else:
            data_row_height = AVAILABLE_DATA_HEIGHT / chunk_len if chunk_len > 0 else 22.5

        start_no = (page_idx - 1) * CHUNK_SIZE
        chunk_room_numbers = all_room_numbers[start_no : start_no + chunk_len]

        for idx_in_chunk, p in enumerate(chunk, 1):
            room_num = chunk_room_numbers[idx_in_chunk - 1]
            row_cells = []

            for col_key, _, _, align_type in cols_def:
                p_align = TA_CENTER if align_type == 'center' else TA_LEFT
                cell_txt = ""

                if col_key == 'no':
                    cell_txt = f"<font color='#1E3A8A'><b>{room_num}</b></font>"
                elif col_key == 'name':
                    clean_name = clean_text_for_export(p.get('guest_name')) or '-'
                    cell_txt = f"<b>{clean_name}</b>"
                elif col_key == 'gender':
                    g = clean_text_for_export(p.get('gender')) or '-'
                    g_color = "#0284C7" if g == 'Laki-laki' else "#DB2777"
                    cell_txt = f"<font color='{g_color}'><b>{g}</b></font>"
                elif col_key == 'institution':
                    cell_txt = clean_text_for_export(p.get('institution')) or '-'
                    p_align = TA_CENTER
                elif col_key == 'wa':
                    cell_txt = clean_text_for_export(p.get('guest_wa')) or '-'
                elif col_key == 'room':
                    room_text = clean_text_for_export(format_room_bed(p))
                    cell_txt = f"<font color='#059669'><b>{room_text}</b></font>"
                elif col_key == 'ttd':
                    cell_txt = "" # Kolom TTD tanpa angka dan titik-titik

                cell_p = Paragraph(
                    cell_txt,
                    ParagraphStyle(
                        f'Cell_{col_key}_{page_idx}_{idx_in_chunk}',
                        alignment=p_align,
                        fontName=PDF_FONT_REGULAR,
                        fontSize=9,
                        leading=11.5,
                        textColor=colors.HexColor('#0F172A')
                    )
                )
                row_cells.append(cell_p)
            table_data.append(row_cells)

        row_heights = [24.0] + [data_row_height] * chunk_len
        table_style_cmds = [
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            # Header Row (Row 0)
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
            ('BOX', (0, 0), (-1, 0), 1.0, colors.HexColor('#0F172A')),
            ('TOPPADDING', (0, 0), (-1, 0), 4),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
            # Data Rows (Row 1+)
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('TOPPADDING', (0, 1), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 2),
        ]

        # Pewarnaan baris berdasarkan kamar agar penghuni di kamar yang sama serasi
        for idx_in_c, r_num in enumerate(chunk_room_numbers, 1):
            bg = colors.HexColor('#DBEAFE') if (r_num % 2 == 0) else colors.white
            table_style_cmds.append(('BACKGROUND', (0, idx_in_c), (-1, idx_in_c), bg))

        # Gabungkan nomor baris untuk penghuni dengan kamar yang sama (SPAN)
        if no_col_pdf is not None:
            spans = get_merge_spans(chunk_room_numbers)
            for s_i, e_i, _ in spans:
                tbl_s = 1 + s_i
                tbl_e = 1 + e_i
                table_style_cmds.append(('SPAN', (no_col_pdf, tbl_s), (no_col_pdf, tbl_e)))
                table_style_cmds.append(('VALIGN', (no_col_pdf, tbl_s), (no_col_pdf, tbl_e), 'MIDDLE'))
                table_style_cmds.append(('ALIGN', (no_col_pdf, tbl_s), (no_col_pdf, tbl_e), 'CENTER'))

        t = Table(table_data, colWidths=col_widths, rowHeights=row_heights)
        t.setStyle(TableStyle(table_style_cmds))
        story.append(t)

    doc.build(story, canvasmaker=NumberedCanvas)
    return buf.getvalue()


# =============================================================================
# EXPORT DAFTAR RESERVASI KAMAR (SAMA SEPERTI MENU TO)
# =============================================================================

def get_reservation_column_definitions(selected_columns=None, include_ttd=False):
    """
    Definisi kolom standar yang dapat dipilih (checklist) saat export Daftar Reservasi Kamar.
    Format kolom, lebar kolom, dan perataan teks dibuat sama persis seperti pada menu TO.
    """
    column_registry = {
        'no': ('no', 'NO', 7, 'center'),
        'code': ('code', 'ID RESERVASI', 16, 'center'),
        'name': ('name', 'NAMA TAMU / PENGHUNI', 28, 'left'),
        'gender': ('gender', 'JENIS KELAMIN', 16, 'center'),
        'institution': ('institution', 'UNIT KERJA / ALAMAT', 26, 'center'),
        'wa': ('wa', 'NO. HP / WA', 18, 'center'),
        'room': ('room', 'GEDUNG & NOMOR KAMAR', 24, 'center'),
        'check_in': ('check_in', 'CHECK-IN', 19, 'center'),
        'check_out': ('check_out', 'CHECK-OUT', 19, 'center'),
        'status': ('status', 'STATUS', 16, 'center'),
    }

    default_column_keys = ['no', 'name', 'gender', 'institution', 'wa', 'room', 'check_in', 'check_out']

    if selected_columns:
        cols = []
        for key in selected_columns:
            k = str(key).strip().lower()
            if k in column_registry and not any(c[0] == k for c in cols):
                cols.append(column_registry[k])
    else:
        cols = [column_registry[k] for k in default_column_keys if k in column_registry]

    # Pastikan kolom No selalu ada di awal
    if not any(c[0] == 'no' for c in cols):
        cols.insert(0, column_registry['no'])

    # Tambahkan kolom TTD di akhir kolom jika dicentang
    if include_ttd or (selected_columns and 'ttd' in [str(s).strip().lower() for s in selected_columns]):
        if not any(c[0] == 'ttd' for c in cols):
            cols.append(('ttd', 'TANDA TANGAN (TTD)', 22, 'center'))

    return cols


def generate_reservations_excel(reservations_data, title=None, subtitle=None, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat file Excel (.xlsx) untuk Daftar Reservasi Kamar dengan spesifikasi persis seperti menu TO:
    - Default kertas A4, Landscape
    - Mampu memuat 20 baris per lembar cetak (Page Break setiap 20 baris)
    - Full page dengan margin bawah 1.5 cm bila data < 20 baris
    - Full colour dengan Deep Navy Header (#1E3A8A) dan Soft Blue Shading (#DBEAFE)
    - Judul file & Tabel sesuai judul kustom yang diinputkan pengguna
    - Info pencetak di luar tabel tanpa border dan shading, 1 baris rata kanan di atas tabel
    - Format gedung & kamar disederhanakan (Contoh: Arjuna-101 Bed A)
    - Isi kolom Unit Kerja dibuat center
    - Header tabel: Center, Huruf Kapital, Navy background
    - Opsi kolom TTD di akhir kolom
    """
    wb = openpyxl.Workbook()
    ws = wb.active

    doc_title = clean_text_for_export(title or 'DAFTAR RESERVASI KAMAR').strip().upper()
    sheet_title = clean_filename(doc_title)[:30]
    ws.title = sheet_title

    # Konfigurasi Page Setup: Default Kertas A4, Landscape
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.fitToPage = True

    # Margin kertas A4 Landscape: Margin Bawah 1.5 cm (0.591 inci)
    ws.page_margins.left = 0.4
    ws.page_margins.right = 0.4
    ws.page_margins.top = 0.5
    ws.page_margins.bottom = round(1.5 / 2.54, 3)
    ws.page_margins.header = 0.3
    ws.page_margins.footer = 0.3

    # Header & Baris Judul berulang di setiap lembar cetak
    ws.print_title_rows = '1:4'

    # Footer
    ws.oddFooter.left.text = "Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug"
    ws.oddFooter.right.text = "Lembar &P dari &N"

    cols_def = get_reservation_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def)

    # Palet Warna Full Colour SADEWA (Sama persis seperti Menu TO)
    navy_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid") # Deep Navy Header
    white_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid") # Putih Bersih
    alt_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")   # Shading Soft Blue Full Colour
    ttd_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")   # Kolom TTD Lembut

    font_title = Font(name="Calibri", size=14, bold=True, color="1E3A8A")
    font_sub = Font(name="Calibri", size=10, italic=True, color="475569")
    font_to = Font(name="Calibri", size=10.5, bold=True, color="0F172A")
    font_header = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    font_cell = Font(name="Calibri", size=10.5, color="0F172A")
    font_cell_bold = Font(name="Calibri", size=10.5, bold=True, color="0F172A")
    font_cell_no = Font(name="Calibri", size=10.5, bold=True, color="1E3A8A")
    font_cell_male = Font(name="Calibri", size=10.5, bold=True, color="0284C7")
    font_cell_female = Font(name="Calibri", size=10.5, bold=True, color="DB2777")
    font_cell_room = Font(name="Calibri", size=10.5, bold=True, color="059669")

    border_thin = Side(border_style="thin", color="CBD5E1")
    cell_border = Border(left=border_thin, right=border_thin, top=border_thin, bottom=border_thin)

    # 1. Judul Tabel: Sesuai Judul yang diinputkan pengguna
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=num_cols)
    cell_t = ws.cell(row=1, column=1, value=doc_title)
    cell_t.font = font_title
    cell_t.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 24

    # 2. Sub-judul: Periode & Lokasi
    if not subtitle:
        check_in_list = [p.get('check_in') for p in reservations_data if p.get('check_in') and p.get('check_in') != '-']
        check_out_list = [p.get('check_out') for p in reservations_data if p.get('check_out') and p.get('check_out') != '-']
        if check_in_list and check_out_list:
            first_in = check_in_list[0]
            last_out = check_out_list[-1]
            subtitle = f"Periode Check In / Check Out: {first_in} s.d {last_out} | Lokasi: Asrama BP3 Curug"
        else:
            now_str = timezone.localtime().strftime('%d/%m/%Y')
            subtitle = f"Tanggal Cetak: {now_str} | Lokasi: Asrama BP3 Curug"

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=num_cols)
    cell_s = ws.cell(row=2, column=1, value=subtitle)
    cell_s.font = font_sub
    cell_s.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # 3. Baris 3: Info Petugas / Tanggal Cetak (tanpa border dan shading, rata kanan)
    printed_by = (meta_info or {}).get('printed_by')
    if printed_by:
        info_label = f"Petugas: {clean_text_for_export(printed_by)}"
    else:
        info_label = f"Dicetak pada: {timezone.localtime().strftime('%d/%m/%Y %H:%M')}"

    ws.row_dimensions[3].height = 20
    ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=num_cols)
    cell_to = ws.cell(row=3, column=1, value=info_label)
    cell_to.font = font_to
    cell_to.alignment = Alignment(horizontal="right", vertical="center")

    # 4. Baris 4: Header Tabel (Center, Huruf Kapital, Navy Full Colour)
    ws.row_dimensions[4].height = 26
    for c_idx, (_, label, width, _) in enumerate(cols_def, 1):
        c = ws.cell(row=4, column=c_idx, value=label.upper())
        c.font = font_header
        c.fill = navy_fill
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = Border(
            left=Side(border_style="thin", color="0F172A"),
            right=Side(border_style="thin", color="0F172A"),
            top=Side(border_style="medium", color="0F172A"),
            bottom=Side(border_style="medium", color="0F172A")
        )
        col_letter = get_column_letter(c_idx)
        ws.column_dimensions[col_letter].width = width

    # 5. Baris 5+: Data Reservasi (Maksimal 20 baris per lembar, full page jika < 20 baris)
    CHUNK_SIZE = 20
    AVAILABLE_DATA_HEIGHT = 425.0

    no_col_excel = None
    for c_i, (k, _, _, _) in enumerate(cols_def, 1):
        if k == 'no':
            no_col_excel = c_i
            break

    all_room_numbers = compute_room_numbers(reservations_data)

    if not reservations_data:
        ws.row_dimensions[5].height = AVAILABLE_DATA_HEIGHT
        ws.merge_cells(start_row=5, start_column=1, end_row=5, end_column=num_cols)
        c_empty = ws.cell(row=5, column=1, value="Belum ada data reservasi kamar yang terdaftar.")
        c_empty.font = Font(name="Calibri", size=10.5, italic=True, color="64748B")
        c_empty.alignment = Alignment(horizontal="center", vertical="center")
        for c_idx in range(1, num_cols + 1):
            ws.cell(row=5, column=c_idx).border = cell_border
    else:
        reservation_chunks = [reservations_data[i:i + CHUNK_SIZE] for i in range(0, len(reservations_data), CHUNK_SIZE)]
        total_chunks = len(reservation_chunks)
        page1_len = len(reservation_chunks[0]) if reservation_chunks else 0
        page1_row_h = (AVAILABLE_DATA_HEIGHT / page1_len) if page1_len > 0 else 21.25

        global_idx = 0
        for chunk_idx, chunk in enumerate(reservation_chunks, 1):
            chunk_len = len(chunk)
            if total_chunks > 1:
                row_h = page1_row_h
            else:
                row_h = AVAILABLE_DATA_HEIGHT / chunk_len if chunk_len > 0 else 21.25
            chunk_start_no = (chunk_idx - 1) * CHUNK_SIZE
            chunk_start_r = 4 + chunk_start_no + 1
            chunk_room_numbers = all_room_numbers[chunk_start_no : chunk_start_no + chunk_len]

            for p_in_c, p in enumerate(chunk, 1):
                global_idx += 1
                r_idx = 4 + global_idx
                ws.row_dimensions[r_idx].height = row_h
                room_num = chunk_room_numbers[p_in_c - 1]
                row_fill = alt_fill if (room_num % 2 == 0) else white_fill

                for c_idx, (col_key, _, _, align_type) in enumerate(cols_def, 1):
                    val = ""
                    c_font = font_cell
                    if col_key == 'no':
                        val = room_num
                        c_font = font_cell_no
                    elif col_key == 'code':
                        val = clean_text_for_export(p.get('code') or p.get('rsv_code')) or '-'
                    elif col_key == 'name':
                        val = clean_text_for_export(p.get('guest_name')) or '-'
                        c_font = font_cell_bold
                    elif col_key == 'gender':
                        val = clean_text_for_export(p.get('gender')) or '-'
                        if val == 'Laki-laki':
                            c_font = font_cell_male
                        elif val == 'Perempuan':
                            c_font = font_cell_female
                    elif col_key == 'institution':
                        val = clean_text_for_export(p.get('institution')) or '-'
                    elif col_key == 'wa':
                        val = clean_text_for_export(p.get('guest_wa')) or '-'
                    elif col_key == 'room':
                        val = clean_text_for_export(format_room_bed(p))
                        c_font = font_cell_room
                    elif col_key == 'check_in':
                        val = clean_text_for_export(p.get('check_in')) or '-'
                    elif col_key == 'check_out':
                        val = clean_text_for_export(p.get('check_out')) or '-'
                    elif col_key == 'status':
                        val = clean_text_for_export(p.get('status')) or '-'
                    elif col_key == 'ttd':
                        val = "" # Kolom TTD kosong tanpa teks untuk tanda tangan

                    c = ws.cell(row=r_idx, column=c_idx, value=val)
                    c.font = c_font
                    c.fill = ttd_fill if col_key == 'ttd' else row_fill
                    c.border = cell_border
                    align_h = align_type
                    c.alignment = Alignment(horizontal=align_h, vertical="center", wrap_text=True)

                if global_idx % CHUNK_SIZE == 0 and global_idx < len(reservations_data):
                    ws.row_breaks.append(Break(id=r_idx))

            # Gabungkan nomor baris untuk tamu dengan kamar yang sama (merge cells) dalam lembar ini
            if no_col_excel is not None:
                spans = get_merge_spans(chunk_room_numbers)
                for s_i, e_i, _ in spans:
                    m_start = chunk_start_r + s_i
                    m_end = chunk_start_r + e_i
                    ws.merge_cells(start_row=m_start, start_column=no_col_excel, end_row=m_end, end_column=no_col_excel)
                    ws.cell(row=m_start, column=no_col_excel).alignment = Alignment(horizontal="center", vertical="center")

    ws.views.sheetView[0].showGridLines = True

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def generate_reservations_pdf(reservations_data, title=None, subtitle=None, meta_info=None, selected_columns=None, include_ttd=False):
    """
    Membuat dokumen PDF (A4 Landscape) untuk Daftar Reservasi Kamar dengan ReportLab:
    - Spesifikasi persis seperti menu TO (Navy header full colour, A4 landscape, 20 baris per lembar, dll)
    """
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=20,
        rightMargin=20,
        topMargin=16,
        bottomMargin=1.5 * cm
    )
    styles = getSampleStyleSheet()

    cols_def = get_reservation_column_definitions(selected_columns, include_ttd)
    num_cols = len(cols_def)

    # Lebar kertas A4 landscape: 841.89 pt, margin kiri & kanan: 20 pt -> lebar tabel: 801.89 pt
    available_width = landscape(A4)[0] - 40.0
    total_requested_width = sum(w for _, _, w, _ in cols_def)
    col_widths = [(w / total_requested_width) * available_width for _, _, w, _ in cols_def]

    style_title = ParagraphStyle(
        'RsvDocTitle',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=13,
        leading=16,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#1E3A8A'),
        spaceAfter=2,
    )
    style_sub = ParagraphStyle(
        'RsvDocSub',
        parent=styles['Normal'],
        fontName=PDF_FONT_OBLIQUE,
        fontSize=8.5,
        leading=11,
        alignment=TA_CENTER,
        textColor=colors.HexColor('#475569'),
        spaceAfter=3,
    )
    style_to_right = ParagraphStyle(
        'RsvHeaderRight',
        parent=styles['Normal'],
        fontName=PDF_FONT_BOLD,
        fontSize=9,
        leading=12,
        alignment=TA_RIGHT,
        textColor=colors.HexColor('#0F172A'),
        spaceAfter=4,
    )
    th_style = ParagraphStyle(
        'RsvTH_Style',
        alignment=TA_CENTER,
        fontName=PDF_FONT_BOLD,
        fontSize=9.5,
        leading=12,
        textColor=colors.white
    )

    doc_title = clean_text_for_export(title or 'DAFTAR RESERVASI KAMAR').strip().upper()

    if not subtitle:
        check_in_list = [p.get('check_in') for p in reservations_data if p.get('check_in') and p.get('check_in') != '-']
        check_out_list = [p.get('check_out') for p in reservations_data if p.get('check_out') and p.get('check_out') != '-']
        if check_in_list and check_out_list:
            first_in = check_in_list[0]
            last_out = check_out_list[-1]
            subtitle = f"Periode Check In / Check Out: {first_in} s.d {last_out} &bull; Lokasi: Asrama BP3 Curug"
        else:
            now_str = timezone.localtime().strftime('%d/%m/%Y')
            subtitle = f"Tanggal Cetak: {now_str} &bull; Lokasi: Asrama BP3 Curug"

    printed_by = (meta_info or {}).get('printed_by')
    if printed_by:
        info_label_pdf = f"<b>Petugas:</b> {clean_text_for_export(printed_by)}"
    else:
        info_label_pdf = f"<b>Dicetak pada:</b> {timezone.localtime().strftime('%d/%m/%Y %H:%M')}"

    no_col_pdf = None
    for c_i, (k, _, _, _) in enumerate(cols_def):
        if k == 'no':
            no_col_pdf = c_i
            break

    all_room_numbers = compute_room_numbers(reservations_data)

    CHUNK_SIZE = 20
    AVAILABLE_DATA_HEIGHT = 450.0
    chunks = [reservations_data[i:i + CHUNK_SIZE] for i in range(0, len(reservations_data), CHUNK_SIZE)] or [[]]
    total_pages_est = len(chunks)

    story = []

    for page_idx, chunk in enumerate(chunks, 1):
        if page_idx > 1:
            story.append(PageBreak())

        # Header lembar dokumen
        story.append(Paragraph(doc_title, style_title))
        story.append(Paragraph(subtitle, style_sub))
        story.append(Paragraph(info_label_pdf, style_to_right))

        table_data = []

        # Row 0: Header Tabel
        hdr_row = []
        for _, label, _, _ in cols_def:
            hdr_row.append(Paragraph(f"<b>{label.upper()}</b>", th_style))
        table_data.append(hdr_row)

        if not chunk:
            empty_style = ParagraphStyle(
                'EmptyNoticeStyleRsv',
                alignment=TA_CENTER,
                fontName=PDF_FONT_OBLIQUE,
                fontSize=9.5,
                leading=12,
                textColor=colors.HexColor('#64748B')
            )
            empty_row = [Paragraph("Belum ada data reservasi kamar yang terdaftar.", empty_style)]
            empty_row.extend([''] * (num_cols - 1))
            table_data.append(empty_row)

            row_heights = [24.0, AVAILABLE_DATA_HEIGHT]
            t = Table(table_data, colWidths=col_widths, rowHeights=row_heights)
            t.setStyle(TableStyle([
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
                ('BOX', (0, 0), (-1, -1), 1.0, colors.HexColor('#1E3A8A')),
                ('SPAN', (0, 1), (-1, 1)),
                ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
                ('TOPPADDING', (0, 0), (-1, 0), 4),
                ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
                ('TOPPADDING', (0, 1), (-1, -1), 6),
                ('BOTTOMPADDING', (0, 1), (-1, -1), 6),
            ]))
            story.append(t)
            continue

        chunk_len = len(chunk)
        page1_len = len(chunks[0]) if chunks else 0
        page1_data_row_height = (AVAILABLE_DATA_HEIGHT / page1_len) if page1_len > 0 else 22.5

        if total_pages_est > 1:
            data_row_height = page1_data_row_height
        else:
            data_row_height = AVAILABLE_DATA_HEIGHT / chunk_len if chunk_len > 0 else 22.5

        start_no = (page_idx - 1) * CHUNK_SIZE
        chunk_room_numbers = all_room_numbers[start_no : start_no + chunk_len]

        for idx_in_chunk, p in enumerate(chunk, 1):
            room_num = chunk_room_numbers[idx_in_chunk - 1]
            row_cells = []

            for col_key, _, _, align_type in cols_def:
                p_align = TA_CENTER if align_type == 'center' else TA_LEFT
                cell_txt = ""

                if col_key == 'no':
                    cell_txt = f"<font color='#1E3A8A'><b>{room_num}</b></font>"
                elif col_key == 'code':
                    cell_txt = clean_text_for_export(p.get('code') or p.get('rsv_code')) or '-'
                elif col_key == 'name':
                    clean_name = clean_text_for_export(p.get('guest_name')) or '-'
                    cell_txt = f"<b>{clean_name}</b>"
                elif col_key == 'gender':
                    g = clean_text_for_export(p.get('gender')) or '-'
                    g_color = "#0284C7" if g == 'Laki-laki' else "#DB2777"
                    cell_txt = f"<font color='{g_color}'><b>{g}</b></font>"
                elif col_key == 'institution':
                    cell_txt = clean_text_for_export(p.get('institution')) or '-'
                    p_align = TA_CENTER
                elif col_key == 'wa':
                    cell_txt = clean_text_for_export(p.get('guest_wa')) or '-'
                elif col_key == 'room':
                    room_text = clean_text_for_export(format_room_bed(p))
                    cell_txt = f"<font color='#059669'><b>{room_text}</b></font>"
                elif col_key == 'check_in':
                    cell_txt = clean_text_for_export(p.get('check_in')) or '-'
                elif col_key == 'check_out':
                    cell_txt = clean_text_for_export(p.get('check_out')) or '-'
                elif col_key == 'status':
                    cell_txt = clean_text_for_export(p.get('status')) or '-'
                elif col_key == 'ttd':
                    cell_txt = ""

                cell_p = Paragraph(
                    cell_txt,
                    ParagraphStyle(
                        f'RsvCell_{col_key}_{page_idx}_{idx_in_chunk}',
                        alignment=p_align,
                        fontName=PDF_FONT_REGULAR,
                        fontSize=9,
                        leading=11.5,
                        textColor=colors.HexColor('#0F172A')
                    )
                )
                row_cells.append(cell_p)
            table_data.append(row_cells)

        row_heights = [24.0] + [data_row_height] * chunk_len
        table_style_cmds = [
            ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
            # Header Row (Row 0)
            ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
            ('BOX', (0, 0), (-1, 0), 1.0, colors.HexColor('#0F172A')),
            ('TOPPADDING', (0, 0), (-1, 0), 4),
            ('BOTTOMPADDING', (0, 0), (-1, 0), 4),
            # Data Rows (Row 1+)
            ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
            ('TOPPADDING', (0, 1), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 1), (-1, -1), 2),
        ]

        for idx_in_c, r_num in enumerate(chunk_room_numbers, 1):
            bg = colors.HexColor('#DBEAFE') if (r_num % 2 == 0) else colors.white
            table_style_cmds.append(('BACKGROUND', (0, idx_in_c), (-1, idx_in_c), bg))

        if no_col_pdf is not None:
            spans = get_merge_spans(chunk_room_numbers)
            for s_i, e_i, _ in spans:
                tbl_s = 1 + s_i
                tbl_e = 1 + e_i
                table_style_cmds.append(('SPAN', (no_col_pdf, tbl_s), (no_col_pdf, tbl_e)))
                table_style_cmds.append(('VALIGN', (no_col_pdf, tbl_s), (no_col_pdf, tbl_e), 'MIDDLE'))
                table_style_cmds.append(('ALIGN', (no_col_pdf, tbl_s), (no_col_pdf, tbl_e), 'CENTER'))

        t = Table(table_data, colWidths=col_widths, rowHeights=row_heights)
        t.setStyle(TableStyle(table_style_cmds))
        story.append(t)

    doc.build(story, canvasmaker=NumberedCanvas)
    return buf.getvalue()

