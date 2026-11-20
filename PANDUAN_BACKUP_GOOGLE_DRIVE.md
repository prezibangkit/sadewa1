# Panduan Backup Otomatis Database SADEWA ke Google Drive

Folder Google Drive Target:  
👉 [https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G?usp=sharing](https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G?usp=sharing)  
**Folder ID**: `17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G`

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
function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents);
    var targetFolderId = "17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G";
    var folder = DriveApp.getFolderById(targetFolderId);
    
    var decoded = Utilities.base64Decode(data.content_base64);
    var blob = Utilities.newBlob(decoded, data.mime_type || "application/zip", data.filename);
    var file = folder.createFile(blob);
    
    return ContentService.createTextOutput(JSON.stringify({
      status: "success",
      file_id: file.getId(),
      file_name: file.getName(),
      file_url: file.getUrl()
    })).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(JSON.stringify({
      status: "error",
      message: err.toString()
    })).setMimeType(ContentService.MimeType.JSON);
  }
}

function doGet(e) {
  return ContentService.createTextOutput("Endpoint Backup SADEWA Aktif!");
}
```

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

## ⏰ Mengaktifkan Jadwal Otomatis Harian

Setelah memilih salah satu metode di atas:
1. Dobel klik file **`Pasang_Jadwal_Backup.bat`**.
2. Masukkan jam backup yang diinginkan (default: `02:00` dini hari).
3. Komputer akan otomatis mencadangkan database dan mengunggahnya setiap hari tanpa perlu membuka aplikasi secara manual.
