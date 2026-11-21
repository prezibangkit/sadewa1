"""
Script Otomatis Backup Database SADEWA ke Google Drive
Mendukung:
1. MariaDB / MySQL dump (sadewa_db)
2. Fallback / Salinan SQLite (db.sqlite3 jika ada)
3. Kompresi ZIP otomatis
4. Upload langsung ke folder Google Drive:
   Folder ID: 17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
   (https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G)
5. Retensi lokal & retensi Google Drive (otomatis hapus backup lama)
6. Opsional notifikasi WhatsApp via Fonnte
"""

import os
import sys
import glob
import json
import shutil
import zipfile
import logging
import datetime
import subprocess
from pathlib import Path

# Setup Base Directory
BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backups"
BACKUP_DIR.mkdir(exist_ok=True)

# Setup Logging
LOG_FILE = BACKUP_DIR / "backup.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("SADEWA_BACKUP")

# Muat variabel environment dari .env jika ada
def load_env():
    env_file = BASE_DIR / ".env"
    env_vars = {}
    if env_file.exists():
        with open(env_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                env_vars[k.strip()] = v.strip().strip("'\"")
    return env_vars

ENV = load_env()

# Konfigurasi Database
DB_NAME = ENV.get("DB_NAME", os.getenv("DB_NAME", "sadewa_db"))
DB_USER = ENV.get("DB_USER", os.getenv("DB_USER", "root"))
DB_PASSWORD = ENV.get("DB_PASSWORD", os.getenv("DB_PASSWORD", "maria"))
DB_HOST = ENV.get("DB_HOST", os.getenv("DB_HOST", "127.0.0.1"))
DB_PORT = ENV.get("DB_PORT", os.getenv("DB_PORT", "3306"))

# Konfigurasi Google Drive
DEFAULT_GDRIVE_FOLDER_ID = "17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G"
DEFAULT_GDRIVE_WEBHOOK_URL = "https://script.google.com/macros/s/AKfycbyilzrqC8H6mC2leKdGb6igsL22SOCUNZWM1xrHv5d3m_8iZ1AkZ-ih54PWj_6J7acR/exec"

GDRIVE_FOLDER_ID = ENV.get("GDRIVE_BACKUP_FOLDER_ID") or DEFAULT_GDRIVE_FOLDER_ID
CREDENTIALS_FILE = BASE_DIR / ENV.get("GDRIVE_CREDENTIALS_FILE", "credentials.json")
SERVICE_ACCOUNT_FILE = BASE_DIR / ENV.get("GDRIVE_SERVICE_ACCOUNT_FILE", "service_account.json")
TOKEN_FILE = BASE_DIR / "token.json"
STATE_FILE = BACKUP_DIR / "last_gdrive_sync.json"
LOCK_FILE = BACKUP_DIR / "backup.lock"

# Metode Upload Alternatif (Sangat Mudah):
# 1. Google Apps Script Webhook (Tidak perlu Google Cloud Console)
GDRIVE_WEBHOOK_URL = ENV.get("GDRIVE_WEBHOOK_URL") or DEFAULT_GDRIVE_WEBHOOK_URL

# 2. Path Sinkronisasi Google Drive for Desktop di Windows (misal: G:\My Drive\Backup_Sadewa)
GDRIVE_LOCAL_SYNC_PATH = ENV.get("GDRIVE_LOCAL_SYNC_PATH", "")

# Konfigurasi Retensi & Interval Otomatis (Pembersihan file lama & jadwal otomatis)
LOCAL_RETENTION_DAYS = int(ENV.get("BACKUP_RETENTION_DAYS", "7") or "7")
GDRIVE_RETENTION_COUNT = int(ENV.get("BACKUP_DRIVE_RETENTION_COUNT", "30") or "30")
AUTO_BACKUP_INTERVAL_HOURS = float(ENV.get("AUTO_BACKUP_INTERVAL_HOURS", "6") or "6")

# Konfigurasi Notifikasi WhatsApp (Fonnte)
FONNTE_TOKEN = ENV.get("FONNTE_TOKEN", "")
OPERATOR_WA = ENV.get("OPERATOR_WA", "")
BACKUP_NOTIFY_WA = ENV.get("BACKUP_NOTIFY_WA", "False").lower() in ("true", "1", "yes")


def find_mysqldump():
    """Mencari path executable mysqldump di sistem Windows."""
    # 1. Cek di PATH sistem
    dump_in_path = shutil.which("mysqldump")
    if dump_in_path:
        return dump_in_path

    # 2. Cek lokasi instalasi MariaDB / MySQL yang umum di Windows
    patterns = [
        r"C:\Program Files\MariaDB*\bin\mysqldump.exe",
        r"C:\Program Files (x86)\MariaDB*\bin\mysqldump.exe",
        r"C:\Program Files\MySQL\MySQL Server *\bin\mysqldump.exe",
        r"C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysqldump.exe",
        r"C:\xampp\mysql\bin\mysqldump.exe",
        r"C:\laragon\bin\mysql\*\bin\mysqldump.exe",
    ]
    for pattern in patterns:
        matches = glob.glob(pattern)
        if matches:
            # Gunakan versi terbaru
            matches.sort(reverse=True)
            return matches[0]

    return None


def export_mariadb(dump_exe, output_sql_path):
    """Menjalankan mysqldump untuk mengekspor database sadewa_db."""
    logger.info(f"Mengekspor database MariaDB '{DB_NAME}' menggunakan: {dump_exe}...")
    
    cmd = [
        dump_exe,
        f"-h{DB_HOST}",
        f"-P{DB_PORT}",
        f"-u{DB_USER}",
        f"-p{DB_PASSWORD}",
        "--single-transaction",
        "--quick",
        "--routines",
        "--triggers",
        "--events",
        "--default-character-set=utf8mb4",
        DB_NAME
    ]

    try:
        with open(output_sql_path, "wb") as f_out:
            result = subprocess.run(cmd, stdout=f_out, stderr=subprocess.PIPE, check=True)
        size_mb = os.path.getsize(output_sql_path) / (1024 * 1024)
        logger.info(f"Ekspor MariaDB sukses: {output_sql_path.name} ({size_mb:.2f} MB)")
        return True
    except subprocess.CalledProcessError as e:
        err_msg = e.stderr.decode("utf-8", errors="ignore")
        logger.error(f"Gagal melakukan mysqldump: {err_msg}")
        return False
    except Exception as e:
        logger.error(f"Error ekspor MariaDB: {e}")
        return False


def create_backup_archive():
    """Membuat file zip berisi dump SQL, SQLite (jika ada), dan metadata."""
    now = datetime.datetime.now()
    timestamp_str = now.strftime("%Y%m%d_%H%M%S")
    zip_filename = f"sadewa_backup_{timestamp_str}.zip"
    zip_path = BACKUP_DIR / zip_filename

    temp_sql_path = BACKUP_DIR / f"sadewa_db_{timestamp_str}.sql"
    dump_exe = find_mysqldump()
    
    files_to_pack = []
    mariadb_success = False

    if dump_exe:
        mariadb_success = export_mariadb(dump_exe, temp_sql_path)
        if mariadb_success and temp_sql_path.exists():
            files_to_pack.append((temp_sql_path, temp_sql_path.name))
    else:
        logger.warning("mysqldump.exe tidak ditemukan di direktori standar! Melewati dump MariaDB.")

    # Cek SQLite db.sqlite3
    sqlite_path = BASE_DIR / "db.sqlite3"
    if sqlite_path.exists() and sqlite_path.stat().st_size > 0:
        files_to_pack.append((sqlite_path, "db.sqlite3"))
        logger.info(f"Menyertakan salinan SQLite: db.sqlite3 ({sqlite_path.stat().st_size / (1024*1024):.2f} MB)")

    if not files_to_pack:
        logger.error("Tidak ada file database yang dapat dibackup!")
        return None

    # Buat metadata.json
    metadata = {
        "app": "SADEWA - Asrama BP3 Curug",
        "timestamp": now.isoformat(),
        "database_mariadb": DB_NAME if mariadb_success else None,
        "sqlite_included": sqlite_path.exists(),
        "hostname": os.getenv("COMPUTERNAME", "UNKNOWN"),
        "files": [name for _, name in files_to_pack]
    }
    metadata_path = BACKUP_DIR / "metadata.json"
    with open(metadata_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    files_to_pack.append((metadata_path, "metadata.json"))

    # Packing ke ZIP
    logger.info(f"Mengompresi ke file archive: {zip_filename}...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file_path, arcname in files_to_pack:
            zipf.write(file_path, arcname)

    # Bersihkan file temporary SQL dan metadata
    if temp_sql_path.exists():
        temp_sql_path.unlink()
    if metadata_path.exists():
        metadata_path.unlink()

    zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
    logger.info(f"Backup archive lokal selesai: {zip_filename} ({zip_size_mb:.2f} MB)")
    return zip_path


def cleanup_local_backups():
    """Menghapus file backup lokal yang lebih lama dari LOCAL_RETENTION_DAYS hari."""
    logger.info(f"Memeriksa retensi file backup lokal (batas: {LOCAL_RETENTION_DAYS} hari)...")
    cutoff = datetime.datetime.now() - datetime.timedelta(days=LOCAL_RETENTION_DAYS)
    
    count_deleted = 0
    for zip_file in BACKUP_DIR.glob("sadewa_backup_*.zip"):
        file_mtime = datetime.datetime.fromtimestamp(zip_file.stat().st_mtime)
        if file_mtime < cutoff:
            try:
                zip_file.unlink()
                count_deleted += 1
                logger.info(f"Menghapus backup lokal lama: {zip_file.name}")
            except Exception as e:
                logger.warning(f"Gagal menghapus {zip_file.name}: {e}")
    
    if count_deleted == 0:
        logger.info("Tidak ada file backup lokal kadaluarsa yang perlu dihapus.")


def get_gdrive_service():
    """
    Mengautentikasi dan mengembalikan Google Drive API service.
    Mendukung Service Account (service_account.json) atau OAuth2 (credentials.json).
    """
    try:
        from googleapiclient.discovery import build
        from googleapiclient.http import MediaFileUpload
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
    except ImportError:
        logger.error("Library Google API belum terpasang. Jalankan: pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib")
        return None

    SCOPES = ["https://www.googleapis.com/auth/drive"]

    # 1. Cek Service Account (Prioritas utama untuk background / server automation)
    if SERVICE_ACCOUNT_FILE.exists():
        logger.info(f"Menggunakan otentikasi Service Account: {SERVICE_ACCOUNT_FILE.name}")
        try:
            creds = service_account.Credentials.from_service_account_file(
                str(SERVICE_ACCOUNT_FILE), scopes=SCOPES
            )
            service = build("drive", "v3", credentials=creds)
            return service
        except Exception as e:
            logger.error(f"Gagal menginisialisasi Service Account: {e}")

    # 2. Cek OAuth 2.0 Client (credentials.json & token.json)
    creds = None
    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        except Exception as e:
            logger.warning(f"Token tersimpan tidak valid: {e}")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            logger.info("Memperbarui token otentikasi Google Drive...")
            try:
                creds.refresh(Request())
                with open(TOKEN_FILE, "w", encoding="utf-8") as token_out:
                    token_out.write(creds.to_json())
            except Exception as e:
                logger.warning(f"Gagal me-refresh token: {e}")
                creds = None

        if not creds:
            if CREDENTIALS_FILE.exists():
                logger.info("Memulai otentikasi browser baru untuk Google Drive...")
                try:
                    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
                    creds = flow.run_local_server(port=0)
                    with open(TOKEN_FILE, "w", encoding="utf-8") as token_out:
                        token_out.write(creds.to_json())
                    logger.info("Otentikasi berhasil dan token tersimpan di token.json")
                except Exception as e:
                    logger.error(f"Gagal otentikasi OAuth: {e}")
                    return None
            else:
                sep = "=" * 70
                warn_msg = (
                    f"\n{sep}\n"
                    "PERINGATAN: Kredensial Google Drive belum ditemukan!\n"
                    "Agar backup otomatis terunggah ke Google Drive:\n"
                    "1. Letakkan file 'service_account.json' (Direkomendasikan untuk Server),\n"
                    "   ATAU 'credentials.json' (OAuth Client ID) di folder SADEWA ini.\n"
                    f"2. Pastikan folder Google Drive ({GDRIVE_FOLDER_ID}) telah dibagikan (Shared)\n"
                    "   ke email Service Account / Akun Google terkait sebagai Editor.\n"
                    f"{sep}"
                )
                logger.warning(warn_msg)
                return None

    try:
        service = build("drive", "v3", credentials=creds)
        return service
    except Exception as e:
        logger.error(f"Gagal membuat service Google Drive: {e}")
        return None


def upload_to_gdrive(service, zip_path):
    """Mengunggah file zip ke folder Google Drive via API resmi."""
    from googleapiclient.http import MediaFileUpload
    
    file_name = zip_path.name
    logger.info(f"Mengunggah {file_name} ke Google Drive (Folder ID: {GDRIVE_FOLDER_ID})...")

    file_metadata = {
        "name": file_name,
        "parents": [GDRIVE_FOLDER_ID]
    }
    media = MediaFileUpload(str(zip_path), mimetype="application/zip", resumable=True)

    try:
        request = service.files().create(body=file_metadata, media_body=media, fields="id, name, webViewLink")
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info(f"Proses upload: {int(status.progress() * 100)}%")

        file_id = response.get("id")
        file_link = response.get("webViewLink", "")
        logger.info(f"[SUKSES] File berhasil diunggah ke Google Drive! File ID: {file_id}")
        return response
    except Exception as e:
        logger.error(f"Gagal mengunggah file ke Google Drive: {e}")
        return None


def upload_via_apps_script_webhook(webhook_url, zip_path):
    """
    Mengunggah file backup ke Google Drive melalui Google Apps Script Webhook.
    Metode ini sangat praktis, tidak memerlukan Google Cloud Console atau API Key!
    """
    import base64
    import requests

    logger.info(f"Mengunggah {zip_path.name} via Google Apps Script Webhook...")
    try:
        with open(zip_path, "rb") as f:
            b64_content = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "filename": zip_path.name,
            "folder_id": GDRIVE_FOLDER_ID,
            "mime_type": "application/zip",
            "content_base64": b64_content
        }

        response = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=180,
            allow_redirects=True
        )

        if response.status_code == 200:
            try:
                res_data = response.json()
                if res_data.get("status") == "success":
                    file_id = res_data.get("file_id", "Uploaded")
                    file_url = res_data.get("file_url", f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
                    logger.info(f"[SUKSES] File berhasil diunggah via Webhook ke Google Drive! ID: {file_id}")
                    return {"id": file_id, "webViewLink": file_url}
                else:
                    logger.error(f"Gagal upload via Webhook: {res_data.get('message', res_data)}")
                    return None
            except Exception:
                logger.info(f"[SUKSES] Upload via Webhook berhasil diterima (HTTP 200).")
                return {"id": "webhook_uploaded", "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"}
        else:
            logger.error(f"Webhook Google Apps Script mengembalikan status HTTP {response.status_code}")
            return None
    except Exception as e:
        logger.error(f"Error saat mengunggah via Webhook: {e}")
        return None


def upload_via_gdrive_cli(zip_path):
    """
    Mengunggah file backup menggunakan CLI 'gdrive' bawaan plugin Google Drive.
    """
    gdrive_cmd = shutil.which("gdrive")
    if not gdrive_cmd:
        plugin_gdrive = Path(os.environ.get("USERPROFILE", "")) / ".gemini" / "config" / "plugins" / "gdrive" / "skills" / "gdrive" / "scripts" / "gdrive.cmd"
        if plugin_gdrive.exists():
            gdrive_cmd = str(plugin_gdrive)

    if not gdrive_cmd:
        return None

    logger.info(f"Mencoba mengunggah {zip_path.name} via gdrive CLI...")
    try:
        cmd = [gdrive_cmd, "mutate", "upload", str(zip_path), "--parent", GDRIVE_FOLDER_ID]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if res.returncode == 0:
            logger.info(f"[SUKSES] Berhasil diunggah ke Google Drive via gdrive CLI!\n{res.stdout.strip()}")
            return {"id": "gdrive_cli", "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"}
        else:
            logger.warning(f"gdrive CLI belum terotentikasi atau gagal: {res.stderr.strip() or res.stdout.strip()}")
            return None
    except Exception as e:
        logger.warning(f"Error gdrive CLI: {e}")
        return None


def upload_via_local_sync(local_sync_path, zip_path):
    """
    Menyalin file backup ke folder sinkronisasi Google Drive for Desktop di Windows.
    Aplikasi Google Drive akan otomatis mengunggahnya ke cloud.
    """
    target_dir = Path(local_sync_path)
    if not target_dir.exists():
        logger.warning(f"Direktori Google Drive Desktop '{local_sync_path}' tidak ditemukan!")
        return None

    dest_file = target_dir / zip_path.name
    logger.info(f"Menyalin file backup ke folder Google Drive Desktop: {dest_file}...")
    try:
        shutil.copy2(zip_path, dest_file)
        logger.info(f"[SUKSES] File backup berhasil disalin ke Google Drive Desktop!")
        return {"id": "local_sync", "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"}
    except Exception as e:
        logger.error(f"Gagal menyalin ke Google Drive Desktop: {e}")
        return None


def cleanup_gdrive_backups(service):
    """Menjaga batas jumlah file backup di Google Drive agar tidak memenuhi kuota."""
    logger.info(f"Memeriksa retensi file di Google Drive (maksimal simpan: {GDRIVE_RETENTION_COUNT} file)...")
    try:
        query = f"'{GDRIVE_FOLDER_ID}' in parents and name contains 'sadewa_backup_' and trashed = false"
        results = service.files().list(
            q=query,
            fields="files(id, name, createdTime)",
            orderBy="createdTime desc",
            pageSize=100
        ).execute()

        files = results.get("files", [])
        logger.info(f"Total file backup di folder Google Drive saat ini: {len(files)}")

        if len(files) > GDRIVE_RETENTION_COUNT:
            files_to_delete = files[GDRIVE_RETENTION_COUNT:]
            logger.info(f"Menghapus {len(files_to_delete)} file backup lama di Google Drive...")
            for f in files_to_delete:
                try:
                    service.files().delete(fileId=f["id"]).execute()
                    logger.info(f"Berhasil menghapus dari Drive: {f['name']} (ID: {f['id']})")
                except Exception as e:
                    logger.warning(f"Gagal menghapus file {f['name']} dari Drive: {e}")
    except Exception as e:
        logger.warning(f"Gagal memeriksa retensi file di Google Drive: {e}")


def send_whatsapp_notification(zip_path, success, gdrive_link=None):
    """Mengirim notifikasi status backup via WhatsApp (Fonnte)."""
    if not (BACKUP_NOTIFY_WA and FONNTE_TOKEN and OPERATOR_WA):
        return

    import requests

    now_str = datetime.datetime.now().strftime("%d-%m-%Y %H:%M WIB")
    size_mb = zip_path.stat().st_size / (1024 * 1024) if zip_path and zip_path.exists() else 0

    if success:
        pesan = (
            f"*Laporan Backup Database SADEWA*\n"
            f"Status: *SUKSES*\n"
            f"Waktu: {now_str}\n"
            f"File: {zip_path.name}\n"
            f"Ukuran: {size_mb:.2f} MB\n"
            f"Tujuan: Google Drive SADEWA\n"
        )
        if gdrive_link:
            pesan += f"Link: {gdrive_link}\n"
    else:
        pesan = (
            f"*Laporan Backup Database SADEWA*\n"
            f"Status: *PERINGATAN / GAGAL UPLOAD DRIVE*\n"
            f"Waktu: {now_str}\n"
            f"Catatan: File lokal berhasil dibuat ({zip_path.name if zip_path else 'Gagal'}), tetapi gagal tersinkron ke Google Drive. Mohon cek file backup.log."
        )

    url = "https://api.fonnte.com/send"
    headers = {"Authorization": FONNTE_TOKEN}
    payload = {
        "target": OPERATOR_WA,
        "message": pesan.strip()
    }

    try:
        res = requests.post(url, headers=headers, json=payload, timeout=10)
        logger.info(f"Notifikasi WhatsApp terkirim ke {OPERATOR_WA} (HTTP {res.status_code})")
    except Exception as e:
        logger.warning(f"Gagal mengirim notifikasi WhatsApp: {e}")


def record_sync_state(zip_path, file_id=None, gdrive_link=None):
    """Menyimpan metadata waktu terakhir backup sukses terunggah ke Google Drive."""
    try:
        now = datetime.datetime.now()
        state = {
            "status": "success",
            "date": now.strftime("%Y-%m-%d"),
            "timestamp": now.isoformat(),
            "epoch": now.timestamp(),
            "filename": zip_path.name if zip_path else "",
            "file_id": file_id or "",
            "folder_id": GDRIVE_FOLDER_ID,
            "folder_url": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}",
            "file_url": gdrive_link or f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}",
        }
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
    except Exception as e:
        logger.warning(f"Gagal menyimpan state sinkronisasi Drive: {e}")


def is_backup_due(max_age_hours=None):
    """Mengecek apakah sudah waktunya menjalankan backup otomatis ke Google Drive."""
    interval_hours = max_age_hours if max_age_hours is not None else AUTO_BACKUP_INTERVAL_HOURS
    if not STATE_FILE.exists():
        return True
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
        if state.get("folder_id") != GDRIVE_FOLDER_ID or state.get("status") != "success":
            return True
        last_epoch = float(state.get("epoch", 0))
        elapsed_hours = (datetime.datetime.now().timestamp() - last_epoch) / 3600.0
        today_str = datetime.datetime.now().strftime("%Y-%m-%d")
        if state.get("date") != today_str or elapsed_hours >= interval_hours:
            return True
        return False
    except Exception:
        return True


def main():
    # Hindari tabrakan proses backup bersamaan menggunakan lock file
    if LOCK_FILE.exists():
        try:
            lock_age = datetime.datetime.now().timestamp() - LOCK_FILE.stat().st_mtime
            if lock_age < 600:
                logger.info("Proses backup lain sedang berjalan. Melewati eksekusi ganda.")
                return 0
        except Exception:
            pass

    try:
        LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass

    try:
        logger.info("=" * 60)
        logger.info("   MEMULAI PROSES BACKUP DATABASE SADEWA")
        logger.info(f"   Target Google Drive Folder: https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
        logger.info("=" * 60)

        # 1. Buat backup archive lokal (MariaDB + SQLite + Metadata)
        zip_path = create_backup_archive()
        if not zip_path:
            logger.error("Proses backup dihentikan karena pembuatan file arsip gagal.")
            return 1

        # 2. Hapus file backup lokal yang sudah lama
        cleanup_local_backups()

        # 3. Pengunggahan ke Google Drive
        upload_success = False
        gdrive_link = None
        uploaded_file_id = None

        # Jalur A: Google Apps Script Webhook (Paling Praktis & Otomatis Tanpa Browser)
        if GDRIVE_WEBHOOK_URL:
            resp = upload_via_apps_script_webhook(GDRIVE_WEBHOOK_URL, zip_path)
            if resp:
                upload_success = True
                uploaded_file_id = resp.get("id")
                gdrive_link = resp.get("webViewLink")

        # Jalur B: CLI gdrive (Plugin Google Drive Resmi)
        if not upload_success:
            resp = upload_via_gdrive_cli(zip_path)
            if resp:
                upload_success = True
                uploaded_file_id = resp.get("id")
                gdrive_link = resp.get("webViewLink")

        # Jalur C: Google Drive Desktop Local Sync (Jika aplikasi desktop terpasang)
        if not upload_success and GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
            resp = upload_via_local_sync(GDRIVE_LOCAL_SYNC_PATH, zip_path)
            if resp:
                upload_success = True
                uploaded_file_id = resp.get("id")
                gdrive_link = resp.get("webViewLink")

        # Jalur D: Google Drive API Resmi (Service Account atau OAuth credentials.json)
        if not upload_success:
            service = get_gdrive_service()
            if service:
                resp = upload_to_gdrive(service, zip_path)
                if resp:
                    upload_success = True
                    uploaded_file_id = resp.get("id")
                    gdrive_link = resp.get("webViewLink")
                    cleanup_gdrive_backups(service)
            else:
                logger.warning(
                    "Upload ke Google Drive dilewati. Backup tetap tersimpan aman di direktori lokal:\n"
                    f"-> {zip_path.resolve()}"
                )

        if upload_success:
            record_sync_state(zip_path, file_id=uploaded_file_id, gdrive_link=gdrive_link)

        # 6. Kirim notifikasi WhatsApp jika diaktifkan
        send_whatsapp_notification(zip_path, upload_success, gdrive_link)

        logger.info("=" * 60)
        if upload_success:
            logger.info("   PROSES BACKUP DAN UPLOAD GOOGLE DRIVE SELESAI DENGAN SUKSES!")
        else:
            logger.info("   BACKUP LOKAL SUKSES (Belum terunggah ke Google Drive).")
        logger.info("=" * 60)
        return 0 if upload_success else 2
    finally:
        try:
            if LOCK_FILE.exists():
                LOCK_FILE.unlink()
        except Exception:
            pass


def start_background_auto_backup_scheduler():
    """
    Menjalankan thread daemon otomatis di latar belakang saat aplikasi Django berjalan.
    Memastikan database otomatis terbackup ke Google Drive (17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G)
    secara berkala tanpa perlu intervensi manual.
    """
    import threading
    import time

    if getattr(start_background_auto_backup_scheduler, "_started", False):
        return
    start_background_auto_backup_scheduler._started = True

    def _worker():
        # Tunggu 15 detik setelah server menyala agar inisialisasi aplikasi selesai
        time.sleep(15)
        while True:
            try:
                if is_backup_due():
                    logger.info("[AUTO-SCHEDULER] Jadwal backup otomatis jatuh tempo. Menjalankan backup ke Google Drive...")
                    main()
            except Exception as exc:
                logger.warning(f"[AUTO-SCHEDULER] Kendala saat menjalankan auto-backup: {exc}")
            # Periksa kembali setiap 30 menit
            time.sleep(1800)

    t = threading.Thread(target=_worker, name="SadewaGDriveAutoBackup", daemon=True)
    t.start()


if __name__ == "__main__":
    sys.exit(main())
