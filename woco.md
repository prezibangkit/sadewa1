# SADEWA – Sistem Administrasi dan Sewa Asrama BP3 Curug

Aplikasi web modern berbasis **Python/Django 5.2 LTS** dengan basis data **MySQL / MariaDB** untuk manajemen operasional, pemesanan, okupansi, presensi, pemeliharaan, konsumsi, dan tayangan layar monitor (Display) di Asrama Balai Pendidikan dan Pelatihan Penerbang (BP3) Curug.

Dibuat berdasarkan spesifikasi lengkap **PRD SADEWA Versi 1.1**.

---

## 🚀 Fitur Utama & Modul Sistem

1. **Dashboard & Okupansi Kamar (`rooms`)**:
   - Ringkasan live okupansi bed & kamar (Tersedia, Terisi, Hold/Dibersihkan, Rusak).
   - Tabel ringkasan okupansi per gedung (Gatotkaca, Arjuna, Kresna, Janoko, Abimanyu, Tetuko).
   - Pengaturan visibilitas gedung (hanya Admin) yang otomatis mempengaruhi Display dan Analytics.
   - Mapping room interaktif dan perubahan cepat status kamar.
2. **Dashboard Analytics / Diagram Keseluruhan (`analytics`)**:
   - Agregasi dihitung di server (server-side aggregation).
   - Capaian target okupansi, gauge, dan target pendapatan bulanan.
   - Tren bulanan (3, 6, atau 12 bulan) laporan vs perbaikan tuntas dan pendapatan terbayar vs belum lunas.
   - Presensi 14 hari terakhir dan distribusi per shift.
   - Konfigurasi tersimpan di database server (Aturan B15) sehingga seragam di semua role dan Display.
3. **Display Layar Monitor (`display`)**:
   - Tayangan slideshow otomatis tanpa operator untuk monitor TV di lokasi asrama.
   - Polling live sync (`/api/display/live/`) dengan ETag / ChangeStamp setiap 3 detik.
   - Kontrol keyboard: `Spasi` untuk jeda/lanjut, `Esc` untuk keluar.
4. **Pemesanan & Reservasi Kamar (`bookings`)**:
   - Formulir pemesanan kamar publik tanpa login (`/pesan-kamar/`).
   - Pencegahan bentrok pemesanan di level database menggunakan tabel `BedNight` unik dan transaksi atomik `select_for_update()`.
   - Checkout Aktual tamu sebagai sumber kebenaran status kepulangan (Aturan B6).
   - Integrasi notifikasi WhatsApp via Fonnte API (Aturan B5).
5. **Keuangan & Invoice (`billing`)**:
   - Penghitungan invoice otomatis dari data reservasi (tarif per malam, extra bed, deposit).
   - Tampilan cetak / PDF dokumen resmi invoice dengan kop BP3 Curug dan QRIS pembayaran.
   - Laporan Rekap Sewa periodik.
6. **Presensi Petugas (`attendance`)**:
   - Presensi masuk (berangkat) dan pulang dengan foto kamera dan koordinat GPS.
   - Rekap kehadiran sesi kerja shift jaga (Pagi, Siang, Malam).
7. **Pemeliharaan & Kerusakan (`maintenance`, `workorders`, `facilitycare`)**:
   - Lapor kerusakan kamar & area lain dengan foto.
   - Antrean status perbaikan teknisi (Menunggu, On Process, Selesai).
   - Isian Lembar Kerja harian petugas.
   - Checklist pemeriksaan rutin titik fasilitas (AC, sanitasi, kelistrikan).
8. **Konsumsi & Makanan (`food`)**:
   - Katalog menu makanan & sajian hari ini (Sarapan, Siang, Malam).
   - Polling menu makanan harian dengan pemungutan suara pengguna.
   - Pencatatan data pantangan / alergi makanan tamu & peserta diklat.
   - Kantin makanan berbayar (Makanan, Minuman, Snack, Oleh-Oleh - Aturan B11) dengan bukti bayar QRIS dan chat dua arah penjual-pembeli.
9. **Manajemen Akun & Hak Akses (`accounts`, `access`)**:
   - Otentikasi username/password dan login khusus NIK internal BP3 Curug.
   - Pendaftaran pengguna baru dengan persetujuan Admin (status pending -> active).
   - Matriks pengaturan hak akses menu dan aksi (add, edit, delete) per role (Aturan B17).

---

## 🛠️ Tech Stack

- **Backend Framework**: Python 3.12+ / Django 5.2 LTS
- **API**: Django REST Framework (DRF)
- **Database**: MariaDB 10.11+ / MySQL 8.0 (menggunakan driver PyMySQL)
- **Frontend**: Django Templates + Tailwind CSS (CDN) + Font Awesome + Chart.js
- **Notifikasi**: Fonnte WhatsApp API
- **Pengujian**: Django Test Suite (8 Automated Unit Tests untuk aturan bisnis B1–B17)

---

## ⚙️ Panduan Menjalankan Aplikasi

### 1. Kloning & Virtual Environment
Virtual environment sudah terpasang di folder `venv`. Untuk mengaktifkannya:
```powershell
# Windows PowerShell
.\venv\Scripts\Activate.ps1
```

### 2. Konfigurasi Basis Data MariaDB / MySQL
Buka file `.env` dan sesuaikan kredensial server MariaDB Anda:
```env
DB_ENGINE=django.db.backends.mysql
DB_NAME=sadewa_db
DB_USER=root
DB_PASSWORD=password_mariadb_anda
DB_HOST=127.0.0.1
DB_PORT=3306
```

Buat basis data `sadewa_db` secara otomatis:
```powershell
.\venv\Scripts\python.exe init_db.py 127.0.0.1 3306 root password_mariadb_anda
```

### 3. Jalankan Migrasi & Data Seeding
Jalankan migrasi skema tabel dan isi data awal:
```powershell
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py seed_sadewa
```

*(Catatan: Jika MariaDB belum aktif atau belum memasukkan password, Anda dapat menjalankan aplikasi menggunakan basis data lokal dengan menambahkan parameter `$env:USE_SQLITE="True"`).*

### 4. Menjalankan Server Pengembangan (AutoRun & Manual)
```powershell
.\venv\Scripts\python.exe manage.py runserver 0.0.0.0:8000
```
Buka browser dan akses:
- **Aplikasi Web SADEWA**: [http://localhost:8000/](http://localhost:8000/)
- **Layar Display Monitor**: [http://localhost:8000/display/](http://localhost:8000/display/)
- **Formulir Publik Pemesanan**: [http://localhost:8000/pesan-kamar/](http://localhost:8000/pesan-kamar/)
- **Django Admin Panel**: [http://localhost:8000/admin/](http://localhost:8000/admin/)

#### AutoRun & File Pengendali Server
Semua skrip otomasi telah disediakan di root direktori project:
- **`Pasang_AutoRun_Server.bat`**: Mengaktifkan server otomatis jalan saat komputer dinyalakan/direstart.
- **`Hapus_AutoRun_Server.bat`**: Menonaktifkan autorun di Windows Startup.
- **`Jalankan_Server.bat`**: Menjalankan server manual (dengan jendela CMD).
- **`Status_Server.bat`**: Mengecek apakah server SADEWA aktif di port 8000.
- **`Hentikan_Server.bat`**: Mematikan proses server SADEWA.
- **`server_autorun.log`**: File catatan aktivitas server saat berjalan otomatis.

---

## 🔑 Akun Pengguna Bawaan (Default Accounts)

| Role | Username | Password Bawaan | Wewenang |
|---|---|---|---|
| **Admin** | `admin` | `admin123` | Akses penuh, manajemen akun, hak akses, tarif, dan konfigurasi |
| **Petugas** | `petugas` | `petugas123` | Operasional harian kamar, presensi, perbaikan, dan checkout |

---

## 🧪 Pengujian Otomatis (Unit Tests)

Seluruh aturan bisnis utama yang disyaratkan pada PRD Bab 19 telah diuji secara otomatis:
- **B1**: Gedung tipe Executive hanya boleh di Arjuna, Kresna, Janoko, Abimanyu.
- **B2**: Kamar Arjuna-102 hanya memiliki Single Bed (Bed B otomatis ditolak).
- **B3**: Opsi status pemesanan (Menunggu, Sudah Dikonfirmasi, Check Out Dipercepat, Batal).
- **Pencegahan Bentrok**: Dua pemesanan pada bed dan tanggal yang sama tidak akan bertabrakan.
- **B12**: Pembatasan akses role TO.
- **B14**: Minimal 1 kolom tabel Dashboard harus tetap aktif.
- **B15**: Pengaturan Diagram hanya dapat diubah oleh Admin.
- **B16**: Validasi durasi slide Display (3 s.d 300 detik).
- **B17**: Hak akses aksi hanya membatasi, Admin selalu penuh.

Jalankan pengujian:
```powershell
$env:USE_SQLITE="True"; .\venv\Scripts\python.exe manage.py test
```
Hasil: `Ran 8 tests ... OK`.
