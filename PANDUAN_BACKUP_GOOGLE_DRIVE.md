# Panduan Backup & Recall Otomatis SADEWA <-> Google Drive (Mode Privat & Terenkripsi)

> [!IMPORTANT]
> **Standar Keamanan Wajib**:
> 1. Folder Google Drive backup **WAJIB berstatus Privat / Restricted** (jangan pernah dibagikan publik *"Anyone with the link"*).
> 2. **Jangan pernah menuliskan Folder ID, URL Webhook, Secret Token, atau Encryption Key di kode sumber maupun Git.** Simpan seluruhnya hanya di file `.env` lokal (yang sudah masuk `.gitignore`).
> 3. Aktifkan **Enkripsi AES-256-GCM** dengan mengisi `BACKUP_ENCRYPTION_KEY` di `.env` agar setiap file backup database & media yang diunggah berformat `.zip.enc` dan tidak dapat dibaca tanpa kunci enkripsi.

---

## 📦 Apa Saja yang Dibackup & Dienkripsi

1. **Database (`sadewa_backup_*.zip.enc`)**:
   - Berisi dump lengkap MariaDB (`sadewa_db_*.sql`), SQLite jika digunakan, `metadata.json`, dan `media_manifest.json`.
   - Password MariaDB dilewatkan lewat environment variable `MYSQL_PWD` (tidak pernah muncul di argumen CLI proses).
2. **Media — PDF & Foto/Gambar (`sadewa_media_*.zip.enc`)**:
   - Mencakup seluruh PDF (Lapor PA, Invoice, QC Makanan, Perawatan Fasilitas, Lembar Kerja, Dokumen) dan seluruh foto/gambar (Profil, Presensi, Booking, Kerusakan/Perbaikan, Menu & Pembayaran Kantin, Fasilitas, Dokumentasi, QRIS, Tanda Tangan).
   - Dipecah otomatis per ~12 MB (`BACKUP_MEDIA_CHUNK_MB=12`) secara incremental (full awal + delta).
3. **Enkripsi AES-256-GCM (`BACKUP_ENCRYPTION_KEY`)**:
   - Menggunakan PBKDF2-HMAC-SHA256 (390.000 iterasi) + salt acak 16-byte + nonce acak 12-byte per file.
   - **Simpan salinan `BACKUP_ENCRYPTION_KEY` di tempat aman (password manager / catatan offline terpisah)** karena arsip `.zip.enc` tidak dapat didekripsi jika kunci ini hilang.

---

## 🔐 PILIHAN AUTENTIKASI FOLDER GOOGLE DRIVE PRIVAT

Karena folder Google Drive sudah diubah menjadi **Privat (Restricted)**, akses publik (`embeddedfolderview` / direct download) dinonaktifkan secara default (`GDRIVE_ALLOW_PUBLIC_FALLBACK=False`). Pilih salah satu metode autentikasi privat berikut:

---

### 🌟 METODE 1 (Direkomendasikan — Resmi & Tanpa Batas Ukuran): Service Account Google Cloud

1. Buka [Google Cloud Console](https://console.cloud.google.com/) dan aktifkan **Google Drive API**.
2. Buat **Service Account** baru > masuk ke tab **Keys** > **Add Key** > **Create new key (JSON)**.
3. Simpan file JSON tersebut di root folder SADEWA sebagai:
   `service_account.json` *(sudah masuk `.gitignore`, tidak ikut Git)*.
4. Buka folder Google Drive backup Anda yang **Privat**, klik **Bagikan (Share)**, lalu tambahkan **email Service Account** tersebut sebagai **Editor** (tetap biarkan akses umum **Dibatasi / Restricted**).
5. Pastikan di file `.env` terisi:
   ```env
   GDRIVE_BACKUP_FOLDER_ID=<ISI_FOLDER_ID_PRIVAT_ANDA>
   GDRIVE_ALLOW_PUBLIC_FALLBACK=False
   BACKUP_ENCRYPTION_KEY=<KUNCI_ACAK_KUAT_ANDA>
   ```
6. Selesai! Backup dan Recall (termasuk Recall Rekap Presensi) langsung berjalan lewat Google Drive API v3 resmi.

---

### 🛡️ METODE 2 (Cepat — 2 Menit): Google Apps Script Webhook v3 + Shared Secret Token

Cocok jika Anda sudah memakai Apps Script dan belum ingin membuat Google Cloud Console. Versi **v3** mendukung **Backup (`upload`), Daftar File (`list`), Unduh Recall (`download`), dan Pembersihan (`cleanup`) pada Folder Privat**, dilindungi **Shared Secret Token (`GDRIVE_WEBHOOK_SECRET`)**.

#### Langkah Pemasangan:
1. Buka proyek Google Apps Script Anda di [https://script.google.com](https://script.google.com) (login dengan akun pemilik folder Drive privat).
2. Di menu kiri klik **Setelan Proyek (Project Settings)** > bagian **Properti Skrip (Script Properties)** > klik **Tambahkan properti skrip (Add script property)**:
   - Properti 1: `WEBHOOK_SECRET` = *(salin persis nilai `GDRIVE_WEBHOOK_SECRET` dari file `.env` Anda)*
   - Properti 2: `TARGET_FOLDER_ID` = *(salin nilai `GDRIVE_BACKUP_FOLDER_ID` dari file `.env` Anda)*
3. Kembali ke **Editor**, ganti seluruh kode dengan **Apps Script v3** berikut:

```javascript
function _getConfig() {
  var props = PropertiesService.getScriptProperties();
  return {
    secret: props.getProperty("WEBHOOK_SECRET") || "",
    defaultFolderId: props.getProperty("TARGET_FOLDER_ID") || ""
  };
}

function _constantTimeEqual(a, b) {
  a = String(a || "");
  b = String(b || "");
  if (a.length !== b.length || a.length === 0) return false;
  var diff = 0;
  for (var i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function _jsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function _isFileInFolder(file, folderId) {
  var parents = file.getParents();
  while (parents.hasNext()) {
    if (parents.next().getId() === folderId) return true;
  }
  return false;
}

function _deleteOrTrashFile(file) {
  try {
    if (typeof Drive !== "undefined" && Drive.Files && Drive.Files.remove) {
      Drive.Files.remove(file.getId());
      return;
    }
  } catch (e) {}
  file.setTrashed(true);
}

function _cleanupOldFiles(folder, prefix, retentionDays, deleteFilenames) {
  var deletedCount = 0;
  if (deleteFilenames && deleteFilenames.length > 0) {
    for (var i = 0; i < deleteFilenames.length; i++) {
      var iter = folder.getFilesByName(deleteFilenames[i]);
      while (iter.hasNext()) {
        _deleteOrTrashFile(iter.next());
        deletedCount++;
      }
    }
  }
  if (prefix && retentionDays && retentionDays > 0) {
    var cutoffMs = new Date().getTime() - (retentionDays * 24 * 60 * 60 * 1000);
    var allFiles = folder.getFiles();
    while (allFiles.hasNext()) {
      var f = allFiles.next();
      if (f.getName().indexOf(prefix) === 0 && f.getLastUpdated().getTime() < cutoffMs) {
        _deleteOrTrashFile(f);
        deletedCount++;
      }
    }
  }
  return deletedCount;
}

function doPost(e) {
  try {
    var cfg = _getConfig();
    if (!cfg.secret) {
      return _jsonResponse({ status: "error", message: "WEBHOOK_SECRET belum diatur di Script Properties." });
    }

    var data = JSON.parse(e.postData.contents || "{}");
    if (!_constantTimeEqual(data.webhook_secret, cfg.secret)) {
      return _jsonResponse({ status: "error", message: "Unauthorized: webhook_secret tidak valid." });
    }

    var targetFolderId = cfg.defaultFolderId || data.folder_id;
    if (!targetFolderId) {
      return _jsonResponse({ status: "error", message: "TARGET_FOLDER_ID belum dikonfigurasi." });
    }
    var folder = DriveApp.getFolderById(targetFolderId);
    var action = String(data.action || "upload").toLowerCase();

    // 1. LIST file di folder privat
    if (action === "list") {
      var filesOut = [];
      var iter = folder.getFiles();
      while (iter.hasNext()) {
        var f = iter.next();
        if (f.isTrashed()) continue;
        filesOut.push({
          id: f.getId(),
          name: f.getName(),
          size: f.getSize(),
          modifiedTime: f.getLastUpdated().toISOString(),
          url: f.getUrl()
        });
      }
      filesOut.sort(function(a, b) {
        return a.modifiedTime < b.modifiedTime ? 1 : -1;
      });
      return _jsonResponse({ status: "success", action: "list", files: filesOut });
    }

    // 2. DOWNLOAD satu file dari folder privat (hanya file yang berada di dalam targetFolderId)
    if (action === "download") {
      var fileId = String(data.file_id || "").trim();
      if (!fileId) {
        return _jsonResponse({ status: "error", message: "file_id wajib diisi." });
      }
      var targetFile = DriveApp.getFileById(fileId);
      if (targetFile.isTrashed() || !_isFileInFolder(targetFile, targetFolderId)) {
        return _jsonResponse({ status: "error", message: "Akses ditolak: file tidak berada di folder backup target." });
      }
      var bytes = targetFile.getBlob().getBytes();
      return _jsonResponse({
        status: "success",
        action: "download",
        file_id: targetFile.getId(),
        file_name: targetFile.getName(),
        size: bytes.length,
        content_base64: Utilities.base64Encode(bytes)
      });
    }

    // 3. CLEANUP file lama
    if (action === "cleanup") {
      var deleted = _cleanupOldFiles(
        folder,
        data.cleanup_prefix || "",
        Number(data.retention_days || 0),
        data.delete_filenames || []
      );
      return _jsonResponse({ status: "success", action: "cleanup", deleted_count: deleted });
    }

    // 4. UPLOAD (+ overwrite opsional jika nama sama)
    var replacedCount = 0;
    if (data.overwrite !== false && data.filename) {
      var existing = folder.getFilesByName(data.filename);
      while (existing.hasNext()) {
        _deleteOrTrashFile(existing.next());
        replacedCount++;
      }
    }
    var decoded = Utilities.base64Decode(data.content_base64);
    var blob = Utilities.newBlob(decoded, data.mime_type || "application/octet-stream", data.filename);
    var created = folder.createFile(blob);

    var cleanedOld = 0;
    if (data.retention_days && Number(data.retention_days) > 0 && data.cleanup_prefix) {
      cleanedOld = _cleanupOldFiles(folder, data.cleanup_prefix, Number(data.retention_days), []);
    }

    return _jsonResponse({
      status: "success",
      action: "upload",
      file_id: created.getId(),
      file_name: created.getName(),
      file_url: created.getUrl(),
      replaced_count: replacedCount,
      cleaned_old_count: cleanedOld
    });
  } catch (err) {
    return _jsonResponse({ status: "error", message: err.toString() });
  }
}

function doGet(e) {
  return ContentService.createTextOutput("Endpoint Backup SADEWA v3 Aktif (Privat + Secret Token).");
}
```

4. Klik **Terapkan (Deploy)** > **Kelola deployment (Manage deployments)** > ikon pensil (**Edit**) > pilih **Versi baru (New version)** > **Terapkan (Deploy)**.
5. Pastikan di file `.env` lokal Anda terisi:
   ```env
   GDRIVE_BACKUP_FOLDER_ID=<ISI_FOLDER_ID_PRIVAT_ANDA>
   GDRIVE_WEBHOOK_URL=<URL_WEB_APP_APPS_SCRIPT_ANDA>
   GDRIVE_WEBHOOK_SECRET=<SECRET_TOKEN_YANG_SAMA_DENGAN_SCRIPT_PROPERTIES>
   GDRIVE_ALLOW_PUBLIC_FALLBACK=False
   BACKUP_ENCRYPTION_KEY=<KUNCI_ENKRIPSI_AES256_ANDA>
   ```

---

### 💻 METODE 3: OAuth2 (`credentials.json`) atau Google Drive for Desktop

- **OAuth2**: Unduh `credentials.json` (Desktop App OAuth Client) dari Google Cloud Console, letakkan di folder SADEWA, lalu jalankan `Hubungkan_Google_Drive.bat` (atau `python backup_database.py --oauth-login`). Token tersimpan otomatis di `token.json` (diabaikan oleh `.gitignore`).
- **Google Drive for Desktop**: Sinkronkan folder privat Anda di Windows, lalu isi `GDRIVE_LOCAL_SYNC_PATH=G:\My Drive\NamaFolderBackup` di `.env`.

---

## ⚙️ Opsi CLI Backup & Recall
- Backup lengkap terenkripsi: `python backup_database.py`
- Daftar isi folder Drive privat: `python backup_database.py --list`
- Recall lengkap (DB + Media, otomatis dekripsi `.zip.enc`): `python backup_database.py --restore --force`
- Otorisasi OAuth2 satu kali: `python backup_database.py --oauth-login`
- Restore offline dari folder lokal (mendukung `.zip` & `.zip.enc`): `python restore_backup.py --source "D:\folder_restore" --restore-db --restore-media --apply`
