import datetime
from django.utils import timezone


def get_client_ip(request):
    """
    Mengambil IP address klien dari header request dengan aman,
    mendukung proxy, load balancer (Cloudflare, ngrok, reverse proxy), dan LAN IP.
    """
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip or '127.0.0.1'


def parse_user_agent(ua_string):
    """
    Mendeteksi tipe perangkat (Desktop/Mobile/Tablet), sistem operasi, dan peramban (browser)
    dari string User-Agent tanpa memerlukan paket eksternal tambahan.
    """
    ua = (ua_string or '').lower()
    
    # 1. Deteksi Tipe Perangkat
    if any(k in ua for k in ['ipad', 'tablet', 'playbook', 'silk', 'kindle']):
        device_type = 'Tablet'
    elif any(k in ua for k in ['mobile', 'iphone', 'ipod', 'android', 'blackberry', 'windows phone']):
        device_type = 'Mobile'
    else:
        device_type = 'Desktop'

    # 2. Deteksi Sistem Operasi
    if 'windows nt 10.0' in ua or 'windows nt 11.0' in ua or 'windows 10' in ua or 'windows 11' in ua:
        os_name = 'Windows 10/11'
    elif 'windows nt 6.3' in ua:
        os_name = 'Windows 8.1'
    elif 'windows nt 6.2' in ua:
        os_name = 'Windows 8'
    elif 'windows nt 6.1' in ua:
        os_name = 'Windows 7'
    elif 'windows' in ua:
        os_name = 'Windows'
    elif 'android' in ua:
        os_name = 'Android'
    elif 'iphone' in ua or 'ipad' in ua or 'ipod' in ua or 'ios' in ua:
        os_name = 'iOS'
    elif 'mac os' in ua or 'macintosh' in ua:
        os_name = 'macOS'
    elif 'cros' in ua:
        os_name = 'Chrome OS'
    elif 'linux' in ua:
        os_name = 'Linux'
    else:
        os_name = 'Perangkat Lain'

    # 3. Deteksi Peramban (Browser)
    if 'edg/' in ua or 'edge/' in ua:
        browser = 'Microsoft Edge'
    elif 'opr/' in ua or 'opera' in ua:
        browser = 'Opera'
    elif 'chrome/' in ua or 'crios/' in ua:
        browser = 'Google Chrome'
    elif 'firefox/' in ua or 'fxios/' in ua:
        browser = 'Mozilla Firefox'
    elif 'safari/' in ua:
        browser = 'Apple Safari'
    elif 'msie' in ua or 'trident/' in ua:
        browser = 'Internet Explorer'
    else:
        browser = 'Web Browser'

    return device_type, os_name, browser


PATH_FRIENDLY_NAMES = [
    ('/', 'Dashboard Utama'),
    ('/kamar/mapping/', 'Manajemen Kamar & Hunian'),
    ('/kamar/riwayat/', 'Riwayat Hunian Kamar'),
    ('/classroom/analitik/', 'Diagram Analitik Penggunaan Kelas'),
    ('/classroom/jadwal/', 'Jadwal Penggunaan Ruang Kelas'),
    ('/classroom/daftar/', 'Daftar & Denah Ruang Kelas'),
    ('/classroom/', 'Dashboard Manajemen Ruang Kelas'),
    ('/pemesanan/daftar/', 'Daftar Reservasi & Tamu'),
    ('/pemesanan/checkin-massal/', 'Check-In Massal'),
    ('/pemesanan/diklat-to/', 'Alokasi Kamar Diklat TO'),
    ('/pemesanan/checkout-aktual/', 'Checkout Aktual'),
    ('/keuangan/invoice/', 'Daftar Invoice & Pembayaran'),
    ('/keuangan/rekap-sewa/', 'Rekap Penerimaan Sewa'),
    ('/kehadiran/petugas-hari-ini/', 'Petugas Jaga Hari Ini'),
    ('/kehadiran/jadwal-piket/', 'Jadwal Piket Asrama'),
    ('/kehadiran/presensi/', 'Presensi & Kehadiran'),
    ('/kehadiran/rekap/', 'Rekap Kehadiran'),
    ('/pemeliharaan/lapor-kerusakan/', 'Lapor Kerusakan'),
    ('/pemeliharaan/status-perbaikan/', 'Status Perbaikan Kerusakan'),
    ('/pemeliharaan/lembar-kerja/', 'Lembar Kerja Teknisi'),
    ('/pemeliharaan/perawatan-fasilitas/', 'Perawatan Fasilitas'),
    ('/makanan/menu/', 'Katalog Menu Makanan'),
    ('/makanan/polling/', 'Polling Selera Makanan'),
    ('/makanan/alergi/', 'Data Alergi Penghuni'),
    ('/makanan/berbayar/', 'Pemesanan Makanan Berbayar'),
    ('/makanan/pesanan/', 'Daftar Pesanan Makanan'),
    ('/makanan/qc/', 'Quality Control Makanan'),
    ('/informasi/fasilitas/', 'Informasi Fasilitas'),
    ('/informasi/pengumuman/', 'Papan Pengumuman'),
    ('/informasi/inventaris/', 'Inventaris Rumah Tangga'),
    ('/administrasi/akun/live/', 'Pemantau Akun Sedang Live'),
    ('/administrasi/akun/', 'Manajemen Akun'),
    ('/administrasi/hak-akses/', 'Pengaturan Hak Akses'),
    ('/administrasi/backup-gdrive/', 'Backup & Recall Google Drive'),
    ('/notifikasi/pengaturan/', 'Pengaturan Notifikasi & WA'),
    ('/display/live/', 'Layar Display Live'),
    ('/akun/profil/', 'Profil Pengguna'),
    ('/akun/ganti-password/', 'Ubah Kata Sandi Mandiri'),
]


def get_friendly_page_name(path, default_title=''):
    """
    Mengonversi path URL menjadi nama modul/menu bahasa Indonesia yang ramah bagi Admin.
    """
    clean_path = (path or '').strip()
    if not clean_path:
        return 'Dashboard Utama'

    # Jika dikirim judul halaman eksplisit yang bukan placeholder umum
    if default_title:
        title = default_title.strip()
        title = title.replace(' - SADEWA', '').replace(' | SADEWA', '').strip()
        if title and title.lower() not in ('sadewa', 'login', 'beranda'):
            return title

    for prefix, name in PATH_FRIENDLY_NAMES:
        if clean_path == prefix:
            return name
        if prefix != '/' and clean_path.startswith(prefix):
            return name

    # Fallback ke path jika tidak ada mapping khusus
    return clean_path


def format_time_ago(seconds):
    """
    Mengonversi selisih detik menjadi teks waktu ramah (e.g. 'Baru saja', '20 detik lalu', '2 menit lalu').
    """
    sec = max(0, int(seconds))
    if sec < 10:
        return 'Baru saja'
    if sec < 60:
        return f'{sec} detik lalu'
    minutes = sec // 60
    if minutes < 60:
        return f'{minutes} menit lalu'
    hours = minutes // 60
    if hours < 24:
        return f'{hours} jam lalu'
    days = hours // 24
    return f'{days} hari lalu'


def format_duration(seconds):
    """
    Mengonversi durasi aktif (sejak login) menjadi teks ramah.
    """
    sec = max(0, int(seconds))
    if sec < 60:
        return f'{sec} dtk'
    minutes = sec // 60
    if minutes < 60:
        return f'{minutes} mnt'
    hours = minutes // 60
    rem_min = minutes % 60
    if hours < 24:
        return f'{hours}j {rem_min}m' if rem_min else f'{hours} jam'
    days = hours // 24
    rem_hours = hours % 24
    return f'{days}h {rem_hours}j' if rem_hours else f'{days} hari'
