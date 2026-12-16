# Panduan Kerja Agen (SADEWA / `prezibangkit/sadewa1`)

## Alur Git & GitHub Otomatis
Untuk setiap permintaan perubahan kode, perbaikan bug, atau penambahan fitur di repositori ini:

1. **Sinkronisasi & Feature Branch**
   - Selalu tarik pembaruan terbaru dari `origin/main` dan buat feature branch baru (mis. `feat/...` atau `fix/...`). Jangan push langsung ke `main`.
2. **Verifikasi Sebelum Push**
   - Jalankan pemeriksaan migrasi (`USE_SQLITE=True python manage.py makemigrations --check --dry-run`) dan unit test modul terkait hingga seluruh tes lolos (`OK`).
3. **Commit, Push, dan Buat Pull Request Otomatis**
   - Setelah seluruh perubahan selesai dan lulus verifikasi, **langsung lakukan tanpa perlu meminta konfirmasi terlebih dahulu**:
     - `git commit` dengan pesan yang jelas dan ringkas.
     - `git push -u origin <nama-branch>` ke repositori `prezibangkit/sadewa1`.
     - Buat Pull Request ke branch `main` menggunakan `gh pr create` dengan judul dan ringkasan perubahan (termasuk hasil test) dalam Bahasa Indonesia.
4. **Merge PR**
   - Jangan otomatis melakukan `merge` PR ke `main` kecuali diminta secara eksplisit oleh pengguna.
5. **Catatan Deployment cPanel**
   - Laporkan tautan PR yang dibuat beserta langkah singkat pasca-merge di cPanel jika diperlukan (mis. `git pull origin main`, `python manage.py migrate`, perintah management command, atau Restart Python App).
