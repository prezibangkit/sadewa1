# Panduan Backup Otomatis Database & Media (PDF, Foto/Gambar) SADEWA ke Google Drive

Folder Google Drive Target:  
👉 [https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G?usp=sharing](https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G?usp=sharing)  
**Folder ID**: `17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G`

---

## 📦 Apa Saja yang Dibackup, Jadwal, & Rotasi Overwrite 7 Hari

Sistem backup mencadangkan **Database + seluruh file PDF dan Foto/Gambar** di folder `media/` secara otomatis **2 kali sehari: pukul 12:00 dan 00:00 (24:00)**, dengan **rotasi overwrite otomatis setelah 1 minggu (7 hari)**:
1. **Database — 14 Slot Mingguan Tetap (`sadewa_backup_01_Senin_0000.zip` s.d. `sadewa_backup_07_Minggu_1200.zip`)**:
   - Berisi dump lengkap MariaDB (`sadewa_db_*.sql`), SQLite jika ada, `metadata.json`, dan `media_manifest.json`.
   - Setelah 1 minggu berjalan, backup pada hari & jam yang sama (misal Senin 12:00) **otomatis menimpa (overwrite)** file minggu sebelumnya. Penyimpanan database di lokal & Drive selalu hemat (maks. 14 file / 7 hari).
2. **Media — PDF & Foto/Gambar (`sadewa_media_base_*.zip` & `sadewa_media_delta_*.zip`)**:
   - Mencakup seluruh PDF (Lapor PA, Invoice, QC Makanan, Perawatan Fasilitas, Lembar Kerja, Dokumen) dan seluruh foto/gambar (Profil, Presensi, Booking, Kerusakan/Perbaikan, Menu & Pembayaran Kantin, Fasilitas, Dokumentasi, QRIS, Tanda Tangan).
   - **Aman untuk batas ukuran Google Apps Script**: otomatis dipecah menjadi arsip ZIP mandiri maksimal `12 MB` per bagian (`BACKUP_MEDIA_CHUNK_MB=12` di `.env`).
   - **Inkremental & Kompaksi Mingguan**: setiap pukul 12:00 & 00:00 (24:00), hanya file PDF/foto yang baru atau berubah yang diunggah sebagai `sadewa_media_delta_*.zip`. Setelah 7 hari (jika ada delta baru), sistem otomatis mengompaksi ulang baseline `sadewa_media_base_*.zip` (overwrite) dan membersihkan file delta lama sehingga tidak ada PDF/foto yang hilang namun Drive tetap hemat ruang.

### Opsi CLI Tambahan:
- Backup standar (Database + Media baru/berubah): `python backup_database.py`
- Paksa backup penuh ulang seluruh Media: `python backup_database.py --full-media`
- Backup lokal saja tanpa upload: `python backup_database.py --no-upload`
- Restore Database & Media dari folder hasil unduhan Drive:
  - Preview: `python restore_backup.py --source "D:\folder_restore"`
  - Eksekusi restore lengkap: `python restore_backup.py --source "D:\folder_restore" --restore-db --restore-media --apply`

---

## ❓ Mengapa Folder Drive Awalnya Masih Kosong?

Proses pencadangan di komputer lokal **telah berhasil 100%** (file `.zip` sudah tersimpan rapi di folder `D:\AntiGrafity\1 Sadewa\backups\`). 

Namun, file tersebut **belum masuk ke folder Google Drive** karena Google memiliki sistem keamanan yang ketat: **Google Drive melarang aplikasi/komputer luar mengunggah file tanpa otorisasi resmi pemilik akun**.

Untuk menghubungkan komputer Anda ke folder Drive tersebut, kami telah menyiapkan **3 metode pilihan**, dari yang **paling mudah (hanya 2 menit)** sampai yang menggunakan Google Cloud Console.

---

## 🌟 METODE 1: Google Apps Script Webhook (PALING MUDAH - 2 MENIT, TANPA GOOGLE CLOUD CONSOLE)

Metode ini adalah cara paling instan dan praktis karena Anda tidak perlu mendaftar Google Cloud Console atau kartu kredit apapun.

### Langkah-langkah:
1. Buka Google Drive di browser Anda (pastikan login dengan akun pemilik folder).
2. Buka folder target: [Folder Backup SADEWA](https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G?usp=sharing).
3. Klik tombol **+ Baru (+ New)** di pojok kiri atas > pilih **Lainnya (More)** > pilih **Google Apps Script**.  
   *(Jika tidak ada, buka https://script.google.com langsung).*
4. Hapus semua teks yang ada di editor Apps Script, lalu salin dan tempel kode berikut:

```javascript
function _deleteOrTrashFile(file) {
  try {
    // Jika layanan lanjutan Drive API diaktifkan, hapus permanen (langsung bebaskan kuota)
    if (typeof Drive !== "undefined" && Drive.Files && Drive.Files.remove) {
      Drive.Files.remove(file.getId());
      return;
    }
  } catch (e) {}
  // Fallback standar DriveApp: pindahkan ke Sampah (auto-hapus oleh Google setelah 30 hari)
  file.setTrashed(true);
}

function _cleanupOldFiles(folder, prefix, retentionDays, deleteFilenames) {
  var deletedCount = 0;

  // 1. Hapus daftar nama file spesifik (misal arsip delta lama setelah kompaksi 7 hari)
  if (deleteFilenames && deleteFilenames.length > 0) {
    for (var i = 0; i < deleteFilenames.length; i++) {
      var iter = folder.getFilesByName(deleteFilenames[i]);
      while (iter.hasNext()) {
        _deleteOrTrashFile(iter.next());
        deletedCount++;
      }
    }
  }

  // 2. Hapus file backup dengan prefix tertentu yang lebih tua dari retentionDays (7 hari)
  if (prefix && retentionDays && retentionDays > 0) {
    var cutoffMs = new Date().getTime() - (retentionDays * 24 * 60 * 60 * 1000);
    var allFiles = folder.getFiles();
    while (allFiles.hasNext()) {
      var f = allFiles.next();
      var name = f.getName();
      if (name.indexOf(prefix) === 0 && f.getLastUpdated().getTime() < cutoffMs) {
        _deleteOrTrashFile(f);
        deletedCount++;
      }
    }
  }

  return deletedCount;
}

function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var targetFolderId = data.folder_id || "17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G";
    var folder = DriveApp.getFolderById(targetFolderId);

    // Mode pembersihan file lama (dipanggil otomatis saat kompaksi 7 hari)
    if (data.action === "cleanup") {
      var deleted = _cleanupOldFiles(
        folder,
        data.cleanup_prefix || "",
        Number(data.retention_days || 0),
        data.delete_filenames || []
      );
      return ContentService.createTextOutput(JSON.stringify({
        status: "success",
        action: "cleanup",
        deleted_count: deleted,
        overwrite_supported: true
      })).setMimeType(ContentService.MimeType.JSON);
    }

    // Mode upload + overwrite otomatis jika nama file sama sudah ada
    var replacedCount = 0;
    if (data.overwrite !== false && data.filename) {
      var existing = folder.getFilesByName(data.filename);
      while (existing.hasNext()) {
        _deleteOrTrashFile(existing.next());
        replacedCount++;
      }
    }

    var decoded = Utilities.base64Decode(data.content_base64);
    var blob = Utilities.newBlob(decoded, data.mime_type || "application/zip", data.filename);
    var file = folder.createFile(blob);

    // Bersihkan backup lama (> 7 hari) jika diminta
    var cleanedOld = 0;
    if (data.retention_days && Number(data.retention_days) > 0 && data.cleanup_prefix) {
      cleanedOld = _cleanupOldFiles(folder, data.cleanup_prefix, Number(data.retention_days), []);
    }

    return ContentService.createTextOutput(JSON.stringify({
      status: "success",
      file_id: file.getId(),
      file_name: file.getName(),
      file_url: file.getUrl(),
      replaced_count: replacedCount,
      cleaned_old_count: cleanedOld,
      overwrite_supported: true
    })).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({
      status: "error",
      message: err.toString()
    })).setMimeType(ContentService.MimeType.JSON);
  }
}

function doGet(e) {
  return ContentService.createTextOutput("Endpoint Backup SADEWA v2 Aktif! (Mendukung Overwrite & Rotasi 7 Hari)");
}
```

> **Jika Anda sudah pernah memasang Apps Script versi lama**: cukup buka proyek Apps Script Anda di https://script.google.com, ganti seluruh kode dengan versi v2 di atas, lalu klik **Terapkan (Deploy) > Kelola deployment (Manage deployments) > ikon pensil (Edit) > Versi: Versi baru (New version) > Terapkan (Deploy)**. URL Webhook tidak berubah dan fitur overwrite 7 hari di Google Drive langsung aktif!

5. Di pojok kanan atas, klik tombol biru **Terapkan (Deploy)** > pilih **Deployment baru (New deployment)**.
6. Klik ikon gerigi (Settings) di sebelah kiri > pilih jenis **Aplikasi web (Web app)**:
   - **Deskripsi**: `Backup SADEWA`
   - **Jalankan sebagai (Execute as)**: `Saya (emailanda@gmail.com)`
   - **Siapa yang memiliki akses (Who has access)**: `Siapa saja (Anyone)` *(Sangat penting agar komputer bisa mengirim file)*
7. Klik **Terapkan (Deploy)**. Jika diminta izin akses Google (Authorize Access), klik izinkan.
8. Salin **URL Aplikasi Web** yang muncul (bentuknya mirip: `https://script.google.com/macros/s/AKfycb.../exec`).
9. Masukkan URL tersebut ke file `.env` di folder SADEWA:
   ```env
   GDRIVE_WEBHOOK_URL=https://script.google.com/macros/s/AKfycb.../exec
   ```
   *(Atau cukup kirimkan URL tersebut di chat, kami yang akan pasangkan ke sistem).*
10. Dobel klik **`Jalankan_Backup.bat`**. File backup database akan langsung terkirim dan muncul di folder Google Drive Anda!

---

## 💻 METODE 2: Google Drive for Desktop (Sinkronisasi Windows Langsung)

Jika Anda sudah menginstal aplikasi resmi **Google Drive for Desktop** di Windows:
1. Pastikan folder `17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G` tersinkron di komputer Anda (misal berada di `G:\My Drive\Backup_Sadewa`).
2. Masukkan path folder tersebut ke file `.env`:
   ```env
   GDRIVE_LOCAL_SYNC_PATH=G:\My Drive\Backup_Sadewa
   ```
3. Sistem akan otomatis menyalin backup ke folder itu setiap hari, dan aplikasi Google Drive Windows yang mengunggahnya ke cloud.

---

## 🏢 METODE 3: Service Account (Google Cloud Console Resmi)

Jika Anda ingin menggunakan jalur API resmi perusahaan:
1. Buka [Google Cloud Console](https://console.cloud.google.com/).
2. Aktifkan **Google Drive API**.
3. Buat **Service Account**, buat kunci baru format **JSON**.
4. Simpan file kunci tersebut sebagai:
   `D:\AntiGrafity\1 Sadewa\service_account.json`
5. Buka [Folder Drive Anda](https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G?usp=sharing), klik **Bagikan (Share)**, lalu undang email Service Account tersebut sebagai **Editor**.
6. Dobel klik `Jalankan_Backup.bat`.

---

## ⏰ Mengaktifkan Jadwal Otomatis Harian (12:00 & 24:00)

Sistem sudah otomatis menjadwalkan backup di dalam aplikasi saat server SADEWA aktif setiap pukul **12:00** dan **00:00 (24:00)**. Agar backup tetap berjalan meskipun server SADEWA sedang mati:
1. Dobel klik file **`Pasang_Jadwal_Backup.bat`**.
2. Tekan Enter untuk menggunakan jadwal default (**`12:00`** dan **`00:00` / `24:00`** setiap hari).
3. Komputer akan otomatis mencadangkan database + PDF/foto dan mengunggahnya ke Google Drive setiap pukul 12:00 dan 24:00, dengan overwrite otomatis setiap 1 minggu (7 hari).
