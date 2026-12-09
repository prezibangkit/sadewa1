import re
from datetime import datetime, time as dt_time
from django.db.models import Q
from django.utils import timezone

from .models import (
    NotaDinas,
    NotaDinasSetting,
    NeedReport,
    InventoryItem,
    HouseholdItem,
    ItemLoan,
    ItemHandover,
    OvertimeReport,
)


ROMAN_MONTHS = {
    1: 'I', 2: 'II', 3: 'III', 4: 'IV',
    5: 'V', 6: 'VI', 7: 'VII', 8: 'VIII',
    9: 'IX', 10: 'X', 11: 'XI', 12: 'XII',
}

INDONESIAN_MONTHS = {
    1: 'Januari', 2: 'Februari', 3: 'Maret', 4: 'April',
    5: 'Mei', 6: 'Juni', 7: 'Juli', 8: 'Agustus',
    9: 'September', 10: 'Oktober', 11: 'November', 12: 'Desember',
}

DEFAULT_NODIN_PLACE = 'Curug'
DEFAULT_NODIN_PATTERN = 'ND.{seq:03d}/UA/{roman_month}/{year}'

DEFAULT_SAMPLE_HEADERS = ['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN']
DEFAULT_SAMPLE_ROWS = [
    ['1', 'Daia Loundry', '5', 'Pcs'],
    ['2', 'Soklin lantai', '5', 'Pcs'],
    ['3', 'WPC', '5', 'Pcs'],
    ['4', 'WIPOL', '5', 'Pcs'],
    ['5', 'Kamper Kamar Mandi', '5', 'Pcs'],
]


NODIN_DATA_SOURCES = [
    {
        'key': 'need_report',
        'label': 'Laporan Kebutuhan',
        'group': 'Logistik & Pengadaan',
        'icon': 'fa-cart-shopping',
        'default_perihal': 'Laporan Kebutuhan',
        'default_opening': 'Dalam rangka mendukung lancarnya pelaksanaan diklat, adapun kebutuhan Asrama yang harus segera dipenuhi sebagai berikut:',
        'headers': ['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN'],
        'filters': [
            {'value': '', 'label': 'Semua Urgensi'},
            {'value': 'Darurat', 'label': 'Darurat'},
            {'value': 'Penting', 'label': 'Penting'},
            {'value': 'Biasa', 'label': 'Biasa'},
        ],
    },
    {
        'key': 'damage_report',
        'label': 'Laporan Kerusakan',
        'group': 'Pemeliharaan & Fasilitas',
        'icon': 'fa-screwdriver-wrench',
        'default_perihal': 'Laporan Kerusakan Fasilitas Asrama',
        'default_opening': 'Dalam rangka menjaga kelayakan serta kenyamanan fasilitas asrama selama pelaksanaan diklat, bersama ini kami sampaikan daftar kerusakan yang memerlukan tindak lanjut perbaikan sebagai berikut:',
        'headers': ['NO', 'LOKASI / KAMAR', 'URAIAN KERUSAKAN', 'STATUS'],
        'filters': [
            {'value': '', 'label': 'Semua Status'},
            {'value': 'menunggu', 'label': 'Menunggu Penanganan'},
            {'value': 'on_process', 'label': 'Sedang Dikerjakan'},
            {'value': 'selesai', 'label': 'Selesai Diperbaiki'},
        ],
    },
    {
        'key': 'inventory_rooms',
        'label': 'Inventaris Ruangan',
        'group': 'Inventaris & Aset',
        'icon': 'fa-door-open',
        'default_perihal': 'Laporan Data Inventaris Ruangan Asrama',
        'default_opening': 'Sehubungan dengan pemutakhiran data aset dan perlengkapan kamar asrama, bersama ini kami sampaikan rincian data inventaris ruangan sebagai berikut:',
        'headers': ['NO', 'NAMA BARANG', 'LOKASI', 'JUMLAH', 'KONDISI'],
        'filters': [
            {'value': '', 'label': 'Semua Kondisi'},
            {'value': 'Rusak', 'label': 'Rusak'},
            {'value': 'Rusak Ringan', 'label': 'Rusak Ringan'},
            {'value': 'Baik', 'label': 'Baik'},
        ],
    },
    {
        'key': 'inventory_household',
        'label': 'Barang Rumah Tangga (Stok)',
        'group': 'Inventaris & Aset',
        'icon': 'fa-boxes-packing',
        'default_perihal': 'Laporan Kebutuhan Perlengkapan Rumah Tangga Asrama',
        'default_opening': 'Dalam rangka mendukung lancarnya pelaksanaan diklat, adapun kebutuhan perlengkapan rumah tangga Asrama yang harus segera dipenuhi sebagai berikut:',
        'headers': ['NO', 'NAMA BARANG', 'JUMLAH', 'SATUAN'],
        'filters': [
            {'value': 'low', 'label': 'Stok Habis & Menipis'},
            {'value': '', 'label': 'Semua Barang'},
            {'value': 'Habis', 'label': 'Stok Habis Saja'},
            {'value': 'Menipis', 'label': 'Stok Menipis Saja'},
            {'value': 'Aman', 'label': 'Stok Aman'},
        ],
    },
    {
        'key': 'item_loans',
        'label': 'Peminjaman Barang',
        'group': 'Inventaris & Aset',
        'icon': 'fa-handshake',
        'default_perihal': 'Laporan Peminjaman Barang Asrama',
        'default_opening': 'Sehubungan dengan tertib administrasi peminjaman barang inventaris asrama, bersama ini kami sampaikan rekapitulasi peminjaman barang sebagai berikut:',
        'headers': ['NO', 'NAMA BARANG', 'JUMLAH', 'PEMINJAM / UNIT', 'STATUS'],
        'filters': [
            {'value': '', 'label': 'Semua Status'},
            {'value': 'Dipinjam', 'label': 'Sedang Dipinjam'},
            {'value': 'Terlambat', 'label': 'Terlambat'},
            {'value': 'Dikembalikan', 'label': 'Dikembalikan'},
        ],
    },
    {
        'key': 'item_handovers',
        'label': 'Serah Terima Barang (BAST)',
        'group': 'Inventaris & Aset',
        'icon': 'fa-people-carry-box',
        'default_perihal': 'Laporan Serah Terima Barang Asrama',
        'default_opening': 'Sehubungan dengan pelaksanaan serah terima barang perlengkapan asrama, bersama ini kami laporkan rincian berita acara serah terima barang sebagai berikut:',
        'headers': ['NO', 'NOMOR BAST', 'RINCIAN BARANG', 'PENERIMA', 'TANGGAL'],
        'filters': [
            {'value': '', 'label': 'Semua BAST'},
        ],
    },
    {
        'key': 'facility_care',
        'label': 'Pemeriksaan & Perawatan Fasilitas',
        'group': 'Pemeliharaan & Fasilitas',
        'icon': 'fa-clipboard-check',
        'default_perihal': 'Laporan Pemeriksaan & Perawatan Fasilitas Asrama',
        'default_opening': 'Dalam rangka pemeliharaan berkala sarana dan prasarana asrama, bersama ini kami sampaikan hasil pemeriksaan dan perawatan fasilitas sebagai berikut:',
        'headers': ['NO', 'TANGGAL', 'KATEGORI / LOKASI', 'KONDISI', 'CATATAN / RINCIAN'],
        'filters': [
            {'value': '', 'label': 'Semua Kategori'},
            {'value': 'AC', 'label': 'AC'},
            {'value': 'Pompa Air', 'label': 'Pompa Air'},
            {'value': 'Listrik', 'label': 'Listrik'},
        ],
    },
    {
        'key': 'lapor_pa',
        'label': 'Lapor PA (Operasional Harian)',
        'group': 'Operasional Asrama',
        'icon': 'fa-file-lines',
        'default_perihal': 'Laporan Operasional Harian Petugas Asrama',
        'default_opening': 'Sehubungan dengan pelaksanaan tugas operasional harian petugas asrama, bersama ini kami sampaikan rangkuman laporan dan catatan temuan sebagai berikut:',
        'headers': ['NO', 'TANGGAL', 'PETUGAS', 'LAPORAN KERUSAKAN / TEMUAN', 'CATATAN'],
        'filters': [
            {'value': '', 'label': 'Semua Laporan'},
        ],
    },
    {
        'key': 'overtime_report',
        'label': 'Laporan Lembur Petugas',
        'group': 'Operasional Asrama',
        'icon': 'fa-clock',
        'default_perihal': 'Laporan Pelaksanaan Lembur Petugas Asrama',
        'default_opening': 'Dalam rangka mendukung kelancaran kegiatan operasional dan pelayanan peserta diklat di luar jam kerja reguler, bersama ini kami sampaikan rekapitulasi lembur petugas sebagai berikut:',
        'headers': ['NO', 'NAMA PETUGAS', 'TANGGAL', 'DURASI (JAM)', 'PEKERJAAN / ALASAN'],
        'filters': [
            {'value': '', 'label': 'Semua Status'},
            {'value': 'Disetujui', 'label': 'Disetujui'},
            {'value': 'Menunggu', 'label': 'Menunggu'},
        ],
    },
    {
        'key': 'food_allergies',
        'label': 'Data Alergi Makanan Peserta',
        'group': 'Permakanan & Tata Boga',
        'icon': 'fa-utensils',
        'default_perihal': 'Laporan Data Alergi & Diet Khusus Peserta Diklat',
        'default_opening': 'Dalam rangka menjamin keamanan dan ketepatan layanan permakanan bagi peserta diklat, bersama ini kami sampaikan daftar peserta dengan alergi/pantangan makanan sebagai berikut:',
        'headers': ['NO', 'NAMA PESERTA', 'DIKLAT', 'ALERGI / PANTANGAN', 'REKOMENDASI'],
        'filters': [
            {'value': '', 'label': 'Semua Data'},
        ],
    },
    {
        'key': 'food_qc',
        'label': 'QC Permakanan',
        'group': 'Permakanan & Tata Boga',
        'icon': 'fa-shield-heart',
        'default_perihal': 'Laporan Quality Control (QC) Permakanan Asrama',
        'default_opening': 'Dalam rangka pengendalian mutu layanan permakanan peserta diklat, bersama ini kami laporkan hasil inspeksi Quality Control (QC) permakanan sebagai berikut:',
        'headers': ['NO', 'TANGGAL / SESI', 'NAMA MENU', 'PETUGAS QC', 'HASIL QC'],
        'filters': [
            {'value': '', 'label': 'Semua Sesi'},
            {'value': 'Pagi', 'label': 'Sesi Pagi'},
            {'value': 'Siang', 'label': 'Sesi Siang'},
            {'value': 'Sore', 'label': 'Sesi Sore'},
        ],
    },
    {
        'key': 'duty_schedule',
        'label': 'Jadwal Piket',
        'group': 'Presensi',
        'icon': 'fa-calendar-days',
        'default_perihal': 'Penyampaian Jadwal Piket Petugas Asrama',
        'default_opening': 'Dalam rangka mendukung kelancaran operasional dan kesiapsiagaan pelayanan asrama, bersama ini kami sampaikan daftar jadwal piket petugas asrama sebagai berikut:',
        'headers': ['NO', 'TANGGAL', 'NAMA PETUGAS', 'SHIFT PIKET', 'JAM TUGAS'],
        'filters': [
            {'value': 'duty_only', 'label': 'Hanya Shift Tugas (Non-Libur)'},
            {'value': '', 'label': 'Semua Shift (Termasuk Libur)'},
            {'value': 'P', 'label': 'Shift Pagi (P)'},
            {'value': 'S', 'label': 'Shift Siang (S)'},
            {'value': 'M', 'label': 'Shift Malam (M)'},
            {'value': 'F1', 'label': 'Full time 1 (F1)'},
            {'value': 'F2', 'label': 'Full time 2 (F2)'},
            {'value': 'L', 'label': 'Libur (L)'},
        ],
    },
    {
        'key': 'attendance_recap',
        'label': 'Rekap Kehadiran',
        'group': 'Presensi',
        'icon': 'fa-user-check',
        'default_perihal': 'Laporan Rekapitulasi Kehadiran Petugas Asrama',
        'default_opening': 'Sehubungan dengan monitoring kedisiplinan dan pelaksanaan tugas jaga petugas asrama, bersama ini kami sampaikan rekapitulasi kehadiran petugas sebagai berikut:',
        'headers': ['NO', 'TANGGAL', 'NAMA PETUGAS', 'SHIFT', 'MASUK / PULANG', 'STATUS'],
        'filters': [
            {'value': '', 'label': 'Semua Kehadiran (Rincian Harian)'},
            {'value': 'summary_per_officer', 'label': 'Ringkasan Total per Petugas'},
            {'value': 'complete', 'label': 'Hadir Lengkap (Masuk & Pulang)'},
            {'value': 'ongoing', 'label': 'Belum Pulang / Sedang Tugas'},
            {'value': 'Pagi', 'label': 'Shift Pagi'},
            {'value': 'Siang', 'label': 'Shift Siang'},
            {'value': 'Malam', 'label': 'Shift Malam'},
            {'value': 'Full time 1', 'label': 'Full time 1'},
            {'value': 'Full time 2', 'label': 'Full time 2'},
        ],
    },
]


def get_source_meta(source_key):
    for src in NODIN_DATA_SOURCES:
        if src['key'] == source_key:
            return src
    return None


def parse_date_safe(date_val, default=None):
    if default is None:
        default = timezone.localdate()
    if not date_val:
        return default
    if hasattr(date_val, 'year') and hasattr(date_val, 'month') and hasattr(date_val, 'day'):
        return date_val
    try:
        return datetime.strptime(str(date_val).strip()[:10], '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return default


def format_indo_date(letter_date):
    """Format tanggal surat ke format Indonesia: '02 Desember 2026'."""
    d = parse_date_safe(letter_date)
    month_name = INDONESIAN_MONTHS.get(d.month, '')
    return f"{d.day:02d} {month_name} {d.year}".strip()


def format_nodin_place_date(place, letter_date):
    """Format Tempat, Tanggal dan Tahun Surat Terbit: 'Curug, 02 Desember 2026'."""
    date_str = format_indo_date(letter_date)
    place_clean = (place or '').strip().rstrip(',').strip()
    if place_clean:
        return f"{place_clean}, {date_str}"
    return date_str


def extract_place_from_place_date(place_date_text, fallback=DEFAULT_NODIN_PLACE):
    """Ekstrak nama tempat dari teks 'Curug, 02 Desember 2026' -> 'Curug'."""
    text = (place_date_text or '').strip()
    if text and ',' in text:
        part = text.rsplit(',', 1)[0].strip()
        if part:
            return part
    return (fallback or DEFAULT_NODIN_PLACE).strip()


def format_nodin_number(pattern, seq, letter_date):
    """Format nomor NODIN dengan token {seq}, {seq:03d}, {roman_month}, {month}, {year}, {day}."""
    d = parse_date_safe(letter_date)
    pat = (pattern or '').strip() or DEFAULT_NODIN_PATTERN
    context = {
        'seq': int(seq),
        'roman_month': ROMAN_MONTHS.get(d.month, 'I'),
        'month': d.month,
        'year': d.year,
        'day': d.day,
    }
    try:
        return pat.format(**context)
    except Exception:
        return DEFAULT_NODIN_PATTERN.format(**context)


def build_pattern_regex(pattern):
    """Membangun regex dari pola nomor untuk mengekstrak angka urutan ({seq}) dari nomor yang sudah ada."""
    pat = (pattern or '').strip() or DEFAULT_NODIN_PATTERN
    tokens = re.split(r'(\{[a-zA-Z0-9_:]+\})', pat)
    regex_parts = []
    has_seq = False
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith('{seq'):
            regex_parts.append(r'(?P<seq>\d+)')
            has_seq = True
        elif tok == '{roman_month}':
            regex_parts.append(r'[IVX]+')
        elif tok.startswith('{month'):
            regex_parts.append(r'\d{1,2}')
        elif tok == '{year}':
            regex_parts.append(r'\d{4}')
        elif tok.startswith('{day'):
            regex_parts.append(r'\d{1,2}')
        else:
            regex_parts.append(re.escape(tok))
    if not has_seq:
        return None
    return re.compile('^' + ''.join(regex_parts) + '$', re.IGNORECASE)


def extract_sequence_from_number(nomor_surat, pattern=None):
    """Mengekstrak nomor urut integer dari nomor surat berdasarkan pola atau angka pertama pada nomor."""
    text = (nomor_surat or '').strip()
    if not text:
        return None
    if pattern:
        rx = build_pattern_regex(pattern)
        if rx:
            m = rx.match(text)
            if m and m.group('seq'):
                try:
                    return int(m.group('seq'))
                except ValueError:
                    pass
    # Fallback: cari angka setelah 'ND.' atau segmen angka pertama sebelum '/'
    m_nd = re.search(r'ND[.\-/\s]*(\d+)', text, re.IGNORECASE)
    if m_nd:
        try:
            return int(m_nd.group(1))
        except ValueError:
            pass
    m_first = re.search(r'(\d+)', text)
    if m_first:
        try:
            return int(m_first.group(1))
        except ValueError:
            pass
    return None


def infer_pattern_from_existing_number(nomor_surat, fallback_pattern=None):
    """
    Mendeteksi pola nomor NODIN secara otomatis dari contoh nomor yang sudah ada.
    Contoh: 'ND.005/UA/XII/2026' -> 'ND.{seq:03d}/UA/{roman_month}/{year}'
            '012/ND-UA/XI/2026'  -> '{seq:03d}/ND-UA/{roman_month}/{year}'
    """
    text = (nomor_surat or '').strip()
    if not text:
        return fallback_pattern or DEFAULT_NODIN_PATTERN

    # Ganti tahun 4 digit (20xx) dengan {year}
    pat = re.sub(r'\b(20\d{2})\b', '{year}', text)
    # Ganti segmen bulan Romawi (/I/ s.d. /XII/) dengan {roman_month}
    roman_set = set(ROMAN_MONTHS.values())
    parts = pat.split('/')
    for i, p in enumerate(parts):
        if p.strip().upper() in roman_set:
            parts[i] = '{roman_month}'
    pat = '/'.join(parts)

    # Ganti segmen urutan angka pertama dengan {seq:0Nd}
    m_seq = re.search(r'\d+', pat)
    if m_seq:
        digits = m_seq.group(0)
        width = len(digits)
        seq_token = f'{{seq:0{width}d}}' if width >= 2 else '{seq}'
        pat = pat[:m_seq.start()] + seq_token + pat[m_seq.end():]
        return pat

    return fallback_pattern or DEFAULT_NODIN_PATTERN


def generate_next_nodin_number(letter_date=None, custom_pattern=None, adapt_from_latest=True):
    """
    Menghasilkan nomor Nota Dinas berikutnya secara otomatis sesuai pola yang sudah ada.
    - Memeriksa pola dari custom_pattern -> NotaDinasSetting -> pola surat terakhir (jika ada & adapt_from_latest)
    - Mencari nomor urut tertinggi pada tahun yang sama dan menaikkannya (+1)
    - Memastikan nomor hasil tidak bertabrakan dengan nomor yang sudah tersimpan di DB
    """
    d = parse_date_safe(letter_date)
    setting = NotaDinasSetting.get_settings()

    if custom_pattern and str(custom_pattern).strip():
        pattern = str(custom_pattern).strip()
    else:
        pattern = (setting.number_pattern or '').strip() or DEFAULT_NODIN_PATTERN
        # Jika pola masih default dan sudah ada arsip sebelumnya dengan pola kustom, adaptasikan otomatis
        if adapt_from_latest and pattern == DEFAULT_NODIN_PATTERN:
            latest = NotaDinas.objects.filter(letter_date__year=d.year).order_by('-id').first()
            if latest and latest.nomor_surat:
                inferred = infer_pattern_from_existing_number(latest.nomor_surat, fallback_pattern=pattern)
                if '{seq' in inferred:
                    pattern = inferred

    rx = build_pattern_regex(pattern)
    same_year_qs = NotaDinas.objects.filter(letter_date__year=d.year)

    max_seq = 0
    for nd in same_year_qs.only('nomor_surat', 'sequence_number'):
        extracted = None
        if rx:
            m = rx.match((nd.nomor_surat or '').strip())
            if m and m.group('seq'):
                extracted = int(m.group('seq'))
        if extracted is None:
            extracted = extract_sequence_from_number(nd.nomor_surat, pattern=pattern)
        candidate_seq = max(extracted or 0, nd.sequence_number or 0)
        if candidate_seq > max_seq:
            max_seq = candidate_seq

    next_seq = max_seq + 1
    candidate = format_nodin_number(pattern, next_seq, d)
    while NotaDinas.objects.filter(nomor_surat=candidate).exists():
        next_seq += 1
        candidate = format_nodin_number(pattern, next_seq, d)

    return candidate, next_seq, pattern


def fetch_nodin_source_data(source_key, search='', status_filter='', date_from='', date_to='', limit=100):
    """
    Mengambil data dari berbagai menu operasional SADEWA agar dapat dipilih & dimasukkan ke tabel NODIN.
    Mengembalikan dict: {source, label, default_perihal, default_opening, headers, items:[{id, label, sublabel, cells}]}
    """
    meta = get_source_meta(source_key)
    if not meta:
        return None

    q = (search or '').strip()
    st = (status_filter or '').strip()
    d_from = parse_date_safe(date_from, default=None) if date_from else None
    d_to = parse_date_safe(date_to, default=None) if date_to else None

    items = []
    effective_headers = list(meta['headers'])

    if source_key == 'need_report':
        qs = NeedReport.objects.select_related('officer').all().order_by('-created_at')
        if st:
            qs = qs.filter(urgency=st)
        if q:
            qs = qs.filter(Q(item_name__icontains=q) | Q(reason__icontains=q))
        if d_from:
            tz = timezone.get_current_timezone()
            qs = qs.filter(created_at__gte=timezone.make_aware(datetime.combine(d_from, dt_time.min), tz))
        if d_to:
            tz = timezone.get_current_timezone()
            qs = qs.filter(created_at__lte=timezone.make_aware(datetime.combine(d_to, dt_time.max), tz))
        for idx, obj in enumerate(qs[:limit], start=1):
            officer_name = (obj.officer.full_name or obj.officer.username) if obj.officer else '-'
            items.append({
                'id': obj.id,
                'label': f"{obj.item_name} ({obj.quantity})",
                'sublabel': f"Urgensi: {obj.urgency} | Pengusul: {officer_name} | {obj.reason[:80]}",
                'cells': [str(idx), obj.item_name, str(obj.quantity), 'Pcs'],
            })

    elif source_key == 'damage_report':
        from maintenance.models import DamageReport
        qs = DamageReport.objects.select_related('room', 'room__building').all().order_by('-reported_at')
        if st:
            qs = qs.filter(progress=st)
        if q:
            qs = qs.filter(
                Q(code__icontains=q)
                | Q(other_area__icontains=q)
                | Q(description__icontains=q)
                | Q(room__number__icontains=q)
                | Q(room__building__name__icontains=q)
            )
        if d_from:
            tz = timezone.get_current_timezone()
            qs = qs.filter(reported_at__gte=timezone.make_aware(datetime.combine(d_from, dt_time.min), tz))
        if d_to:
            tz = timezone.get_current_timezone()
            qs = qs.filter(reported_at__lte=timezone.make_aware(datetime.combine(d_to, dt_time.max), tz))
        for idx, obj in enumerate(qs[:limit], start=1):
            loc = obj.location_name
            status_disp = obj.get_progress_display()
            items.append({
                'id': obj.id,
                'label': f"[{obj.code}] {loc}",
                'sublabel': f"{obj.description[:90]} ({status_disp})",
                'cells': [str(idx), loc, obj.description, status_disp],
            })

    elif source_key == 'inventory_rooms':
        qs = InventoryItem.objects.select_related('room', 'room__building').all().order_by('item_name', 'id')
        if st:
            qs = qs.filter(condition=st)
        if q:
            qs = qs.filter(
                Q(item_name__icontains=q)
                | Q(notes__icontains=q)
                | Q(room__number__icontains=q)
                | Q(room__building__name__icontains=q)
            )
        for idx, obj in enumerate(qs[:limit], start=1):
            loc = obj.room.key if obj.room else 'Gudang Umum'
            cond_str = f"{obj.condition} ({obj.condition_percentage}%)"
            items.append({
                'id': obj.id,
                'label': f"{obj.item_name} @ {loc}",
                'sublabel': f"Jumlah: {obj.quantity} | Kondisi: {cond_str}",
                'cells': [str(idx), obj.item_name, loc, str(obj.quantity), cond_str],
            })

    elif source_key == 'inventory_household':
        qs = HouseholdItem.objects.all().order_by('name')
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(category__icontains=q) | Q(description__icontains=q))
        matched = []
        for obj in qs:
            status_now = obj.stock_status
            if st == 'low' and status_now not in ('Habis', 'Menipis'):
                continue
            elif st in ('Habis', 'Menipis', 'Aman') and status_now != st:
                continue
            matched.append((obj, status_now))
        for idx, (obj, status_now) in enumerate(matched[:limit], start=1):
            suggested_qty = max(obj.min_stock, 5) if status_now in ('Habis', 'Menipis') else max(1, obj.current_stock)
            unit_cap = obj.unit.capitalize() if obj.unit else 'Pcs'
            items.append({
                'id': obj.id,
                'label': f"{obj.name} (Stok: {obj.current_stock} {obj.unit} - {status_now})",
                'sublabel': f"Kategori: {obj.category} | Ambang Min: {obj.min_stock} {obj.unit} | Saran Jumlah: {suggested_qty}",
                'cells': [str(idx), obj.name, str(suggested_qty), unit_cap],
            })

    elif source_key == 'item_loans':
        qs = ItemLoan.objects.all().order_by('-borrow_date', '-id')
        if st:
            qs = qs.filter(status=st)
        if q:
            qs = qs.filter(Q(item_name__icontains=q) | Q(borrower_name__icontains=q) | Q(work_unit__icontains=q))
        if d_from:
            qs = qs.filter(borrow_date__gte=d_from)
        if d_to:
            qs = qs.filter(borrow_date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            peminjam = f"{obj.borrower_name} ({obj.work_unit})" if obj.work_unit else obj.borrower_name
            items.append({
                'id': obj.id,
                'label': f"{obj.item_name} ({obj.quantity}) - {obj.borrower_name}",
                'sublabel': f"Pinjam: {obj.borrow_date.strftime('%d/%m/%Y')} | Status: {obj.effective_status}",
                'cells': [str(idx), obj.item_name, str(obj.quantity), peminjam, obj.effective_status],
            })

    elif source_key == 'item_handovers':
        qs = ItemHandover.objects.all().order_by('-handover_date', '-id')
        if q:
            qs = qs.filter(Q(code__icontains=q) | Q(item_summary__icontains=q) | Q(receiver_name__icontains=q))
        if d_from:
            qs = qs.filter(handover_date__gte=d_from)
        if d_to:
            qs = qs.filter(handover_date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            tgl = obj.handover_date.strftime('%d/%m/%Y') if obj.handover_date else '-'
            rec = f"{obj.receiver_name} ({obj.receiver_institution})" if obj.receiver_institution else obj.receiver_name
            items.append({
                'id': obj.id,
                'label': f"{obj.code} - {obj.item_summary}",
                'sublabel': f"Penerima: {rec} | Tanggal: {tgl}",
                'cells': [str(idx), obj.code, obj.item_summary or '-', rec, tgl],
            })

    elif source_key == 'facility_care':
        from facilitycare.models import FacilityMaintenanceReport
        qs = FacilityMaintenanceReport.objects.select_related('building', 'officer').all().order_by('-check_date', '-id')
        if st:
            qs = qs.filter(category=st)
        if q:
            qs = qs.filter(
                Q(category__icontains=q)
                | Q(location_manual__icontains=q)
                | Q(bagian_lain__icontains=q)
                | Q(notes__icontains=q)
                | Q(building__name__icontains=q)
            )
        if d_from:
            qs = qs.filter(check_date__gte=d_from)
        if d_to:
            qs = qs.filter(check_date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            loc_parts = []
            if obj.building:
                loc_parts.append(obj.building.name)
            if obj.rooms:
                loc_parts.append(', '.join(str(r) for r in obj.rooms[:5]))
            if obj.location_manual:
                loc_parts.append(obj.location_manual)
            loc_str = f"{obj.category} - {' / '.join(loc_parts)}" if loc_parts else obj.category
            detail_parts = [p for p in [obj.repair_detail, obj.uninstall_detail, obj.install_detail, obj.notes] if p]
            catatan = '; '.join(detail_parts)[:140] or '-'
            tgl = obj.check_date.strftime('%d/%m/%Y') if obj.check_date else '-'
            items.append({
                'id': obj.id,
                'label': f"{tgl} | {loc_str}",
                'sublabel': f"Kondisi: {obj.status} | {catatan[:80]}",
                'cells': [str(idx), tgl, loc_str, obj.status, catatan],
            })

    elif source_key == 'lapor_pa':
        from workorders.models import LaporPAReport
        qs = LaporPAReport.objects.select_related('officer').all().order_by('-report_date', '-id')
        if q:
            qs = qs.filter(
                Q(item9_laporan_kerusakan__icontains=q)
                | Q(item10_laporan_perbaikan__icontains=q)
                | Q(item11_catatan_temuan__icontains=q)
                | Q(officer__full_name__icontains=q)
                | Q(officer__username__icontains=q)
            )
        if d_from:
            qs = qs.filter(report_date__gte=d_from)
        if d_to:
            qs = qs.filter(report_date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            tgl = obj.report_date.strftime('%d/%m/%Y') if obj.report_date else '-'
            petugas = (obj.officer.full_name or obj.officer.username) if obj.officer else '-'
            temuan = (obj.item9_laporan_kerusakan or obj.item11_catatan_temuan or 'Operasional normal')[:120]
            catatan = (obj.item10_laporan_perbaikan or obj.catatan_masa_lampau or '-')[:120]
            items.append({
                'id': obj.id,
                'label': f"{tgl} - {petugas}",
                'sublabel': temuan[:90],
                'cells': [str(idx), tgl, petugas, temuan, catatan],
            })

    elif source_key == 'overtime_report':
        qs = OvertimeReport.objects.select_related('officer').all().order_by('-date', '-id')
        if st:
            qs = qs.filter(status=st)
        if q:
            qs = qs.filter(
                Q(reason__icontains=q)
                | Q(officer__full_name__icontains=q)
                | Q(officer__username__icontains=q)
            )
        if d_from:
            qs = qs.filter(date__gte=d_from)
        if d_to:
            qs = qs.filter(date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            petugas = (obj.officer.full_name or obj.officer.username) if obj.officer else '-'
            tgl = obj.date.strftime('%d/%m/%Y') if obj.date else '-'
            items.append({
                'id': obj.id,
                'label': f"{petugas} ({obj.hours} jam - {tgl})",
                'sublabel': f"Status: {obj.status} | {obj.reason[:80]}",
                'cells': [str(idx), petugas, tgl, f"{obj.hours} Jam", obj.reason],
            })

    elif source_key == 'food_allergies':
        from food.models import FoodAllergy
        qs = FoodAllergy.objects.all().order_by('-start_date', '-id')
        if q:
            qs = qs.filter(
                Q(full_name__icontains=q)
                | Q(training_name__icontains=q)
                | Q(allergy_note__icontains=q)
            )
        if d_from:
            qs = qs.filter(end_date__gte=d_from)
        if d_to:
            qs = qs.filter(start_date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            items.append({
                'id': obj.id,
                'label': f"{obj.full_name} ({obj.training_name or '-'})",
                'sublabel': f"Alergi: {obj.allergy_note[:80]}",
                'cells': [str(idx), obj.full_name, obj.training_name or '-', obj.allergy_note, obj.food_recommendation or '-'],
            })

    elif source_key == 'food_qc':
        from food.models import FoodQCInspection
        qs = FoodQCInspection.objects.all().order_by('-date', 'meal_time')
        if st:
            qs = qs.filter(meal_time=st)
        if q:
            qs = qs.filter(Q(menu_name__icontains=q) | Q(inspector_name__icontains=q))
        if d_from:
            qs = qs.filter(date__gte=d_from)
        if d_to:
            qs = qs.filter(date__lte=d_to)
        for idx, obj in enumerate(qs[:limit], start=1):
            tgl_sesi = f"{obj.date.strftime('%d/%m/%Y')} ({obj.meal_time})"
            hasil = 'Lolos Semua (L)' if obj.is_all_passed else 'Ada Temuan Gagal (G)'
            items.append({
                'id': obj.id,
                'label': f"{tgl_sesi} - {obj.menu_name or '-'}",
                'sublabel': f"Petugas: {obj.inspector_name} | {hasil}",
                'cells': [str(idx), tgl_sesi, obj.menu_name or '-', obj.inspector_name or '-', hasil],
            })

    elif source_key == 'duty_schedule':
        from attendance.models import DutyScheduleEntry
        qs = DutyScheduleEntry.objects.select_related('plan', 'personnel', 'officer').all().order_by('work_date', 'personnel__order', 'id')
        if st == 'duty_only':
            qs = qs.exclude(shift_code='L')
        elif st in ('P', 'S', 'M', 'F1', 'F2', 'L'):
            qs = qs.filter(shift_code=st)
        if q:
            qs = qs.filter(
                Q(officer__full_name__icontains=q)
                | Q(officer__username__icontains=q)
                | Q(personnel__display_name__icontains=q)
                | Q(shift_code__icontains=q)
                | Q(notes__icontains=q)
            )
        if d_from:
            qs = qs.filter(work_date__gte=d_from)
        if d_to:
            qs = qs.filter(work_date__lte=d_to)

        plan_defs_cache = {}
        for idx, obj in enumerate(qs[:limit], start=1):
            if obj.plan_id not in plan_defs_cache:
                plan_defs_cache[obj.plan_id] = obj.plan.get_shift_definitions() if obj.plan else {}
            defs = plan_defs_cache[obj.plan_id]
            code = (obj.shift_code or 'L').upper()
            s_info = defs.get(code, {})
            shift_name = s_info.get('name') or obj.get_shift_code_display()
            shift_time = s_info.get('time') or '-'
            shift_label = f"{shift_name} ({code})"
            petugas = (
                obj.personnel.label_name
                if obj.personnel
                else ((obj.officer.full_name or obj.officer.username) if obj.officer else '-')
            )
            tgl = obj.work_date.strftime('%d/%m/%Y') if obj.work_date else '-'
            note_suffix = f" | Catatan: {obj.notes}" if obj.notes else ''
            items.append({
                'id': obj.id,
                'label': f"{tgl} - {petugas} ({shift_label})",
                'sublabel': f"Jam Tugas: {shift_time}{note_suffix}",
                'cells': [str(idx), tgl, petugas, shift_label, shift_time],
            })

    elif source_key == 'attendance_recap':
        from attendance.models import AttendanceSession
        qs = AttendanceSession.objects.select_related('officer').all().order_by('-work_date', '-departure_at', 'id')
        if st == 'complete':
            qs = qs.filter(departure_at__isnull=False, return_at__isnull=False)
        elif st == 'ongoing':
            qs = qs.filter(departure_at__isnull=False, return_at__isnull=True)
        elif st in ('Pagi', 'Siang', 'Malam', 'Full time 1', 'Full time 2'):
            qs = qs.filter(shift=st)
        if q:
            qs = qs.filter(
                Q(officer__full_name__icontains=q)
                | Q(officer__username__icontains=q)
                | Q(shift__icontains=q)
                | Q(notes__icontains=q)
                | Q(departure_location__icontains=q)
            )
        if d_from:
            qs = qs.filter(work_date__gte=d_from)
        if d_to:
            qs = qs.filter(work_date__lte=d_to)

        if st == 'summary_per_officer':
            effective_headers = ['NO', 'NAMA PETUGAS', 'TOTAL HADIR', 'LENGKAP', 'BELUM PULANG', 'RINCIAN SHIFT']
            grouped = {}
            for obj in qs[:500]:
                oid = obj.officer_id
                petugas = (obj.officer.full_name or obj.officer.username) if obj.officer else '-'
                if oid not in grouped:
                    grouped[oid] = {
                        'id': oid,
                        'name': petugas,
                        'total': 0,
                        'complete': 0,
                        'ongoing': 0,
                        'shifts': {},
                    }
                g = grouped[oid]
                g['total'] += 1
                if obj.departure_at and obj.return_at:
                    g['complete'] += 1
                else:
                    g['ongoing'] += 1
                sh = obj.shift or '-'
                g['shifts'][sh] = g['shifts'].get(sh, 0) + 1

            sorted_officers = sorted(grouped.values(), key=lambda x: (-x['total'], x['name'].lower()))
            for idx, g in enumerate(sorted_officers[:limit], start=1):
                shift_summary = ', '.join(f"{k}: {v}" for k, v in sorted(g['shifts'].items()))
                items.append({
                    'id': g['id'],
                    'label': f"{g['name']} — {g['total']} Sesi Hadir",
                    'sublabel': f"Lengkap: {g['complete']} | Belum Pulang: {g['ongoing']} | Shift: {shift_summary}",
                    'cells': [str(idx), g['name'], str(g['total']), str(g['complete']), str(g['ongoing']), shift_summary],
                })
        else:
            for idx, obj in enumerate(qs[:limit], start=1):
                petugas = (obj.officer.full_name or obj.officer.username) if obj.officer else '-'
                tgl = obj.work_date.strftime('%d/%m/%Y') if obj.work_date else '-'
                masuk = timezone.localtime(obj.departure_at).strftime('%H:%M') if obj.departure_at else '-'
                pulang = timezone.localtime(obj.return_at).strftime('%H:%M') if obj.return_at else 'Belum'
                waktu_str = f"{masuk} - {pulang}"
                if obj.departure_at and obj.return_at:
                    status_str = 'Hadir Lengkap'
                elif obj.departure_at:
                    status_str = 'Sedang Tugas / Belum Pulang'
                else:
                    status_str = 'Tercatat'
                if obj.notes:
                    status_str = f"{status_str} ({obj.notes[:50]})"
                items.append({
                    'id': obj.id,
                    'label': f"{tgl} - {petugas} (Shift {obj.shift})",
                    'sublabel': f"Waktu: {waktu_str} | {status_str}",
                    'cells': [str(idx), tgl, petugas, obj.shift or '-', waktu_str, status_str],
                })

    return {
        'source': meta['key'],
        'label': meta['label'],
        'default_perihal': meta['default_perihal'],
        'default_opening': meta['default_opening'],
        'headers': effective_headers,
        'items': items,
        'total': len(items),
    }
