"""
<<<<<<< HEAD
Script Otomatis Backup & Recall (Restore) Lengkap SADEWA <-> Google Drive
Mendukung Database (MariaDB/MySQL & SQLite) + Seluruh Media (PDF, Foto/Gambar, Dokumen):

1. BACKUP OTOMATIS (Default / tanpa argumen):
   - Ekspor MariaDB / MySQL dump (sadewa_db) + salinan SQLite (jika digunakan)
   - Pemindaian & kompresi folder media/ (PDF, foto/gambar, dokumen) dalam potongan (chunk ~12 MB)
     secara incremental (full awal + delta perubahan berikutnya) agar aman terhadap batas payload Webhook
   - Penyertaan media_manifest.json & metadata.json di dalam arsip sadewa_backup_*.zip
   - Upload otomatis ke Google Drive (Folder ID: 17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G) via:
     Webhook Apps Script -> gdrive CLI -> Google Drive Desktop -> Google Drive API resmi
   - Retensi otomatis lokal & Google Drive + notifikasi WhatsApp (Fonnte)

2. RECALL / RESTORE OTOMATIS (--restore / --recall):
   - Memindai folder Google Drive otomatis (API resmi, Drive Desktop, atau akses langsung folder Drive)
   - Mengunduh arsip backup database terbaru (atau file tertentu via --file-id / --backup-name)
   - Membuat safety backup database lokal sebelum menimpa database
   - Memulihkan database MariaDB (sadewa_db) / SQLite + menjalankan migrasi Django otomatis
   - Mengunduh & mengekstrak seluruh file media (PDF, Foto/Gambar, Dokumen) dari seluruh chunk full + delta
     berdasarkan media_manifest.json maupun pemindaian langsung arsip media di Google Drive
   - Optimasi hash SHA-256: melewati file media yang sudah identik di lokal sehingga proses recall sangat cepat
"""

import argparse
import base64
=======
Script Otomatis Backup Database & Media (PDF, Foto/Gambar) SADEWA ke Google Drive
Mendukung:
1. MariaDB / MySQL dump (sadewa_db) + Fallback SQLite (db.sqlite3 jika ada)
2. Backup lengkap folder media/ (semua PDF, foto/gambar, dan dokumen unggahan)
   - Pemecahan otomatis menjadi arsip ZIP mandiri per chunk (default 12 MB) agar
     100% aman untuk batas ukuran Google Apps Script Webhook (maks 50 MB)
   - Sinkronisasi inkremental berbasis hash SHA-256 & manifest per chunk
3. Jadwal otomatis harian pukul 12:00 dan 00:00 (24:00)
4. Rotasi & Auto-Overwrite Mingguan (7 hari = 14 slot tetap: Senin-Minggu x 00:00 & 12:00)
   - Setelah 1 minggu berjalan, file backup hari & jam yang sama otomatis di-overwrite
     agar penyimpanan lokal & Google Drive tetap hemat dan tidak membengkak
   - Arsip media dikompaksi otomatis setiap 7 hari (jika ada perubahan/delta) dengan
     overwrite aman sehingga tidak ada PDF/foto yang hilang
5. Upload langsung ke folder Google Drive:
   Folder ID: 17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G
   (https://drive.google.com/drive/folders/17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G)
6. Opsional notifikasi WhatsApp via Fonnte
"""

import os
import sys
import glob
import json
import time
import shutil
import hashlib
import zipfile
import logging
import argparse
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
import datetime
import glob
import hashlib
import html as html_module
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

# Setup Base Directory
BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backups"
<<<<<<< HEAD
RECALL_CACHE_DIR = BACKUP_DIR / "recall_cache"
=======
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
MEDIA_DIR = BASE_DIR / "media"
BACKUP_DIR.mkdir(exist_ok=True)
RECALL_CACHE_DIR.mkdir(exist_ok=True)

# Setup Logging
LOG_FILE = BACKUP_DIR / "backup.log"
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("SADEWA_BACKUP")


<<<<<<< HEAD
=======
# Muat variabel environment dari .env jika ada
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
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
USE_SQLITE = ENV.get("USE_SQLITE", os.getenv("USE_SQLITE", "False")).lower() in ("true", "1", "yes")

# Konfigurasi Google Drive
DEFAULT_GDRIVE_FOLDER_ID = "17tD3vY1L99ZXO4fGEGti_LcNDgK_3Z9G"
DEFAULT_GDRIVE_WEBHOOK_URL = (
    "https://script.google.com/macros/s/"
    "AKfycbyilzrqC8H6mC2leKdGb6igsL22SOCUNZWM1xrHv5d3m_8iZ1AkZ-ih54PWj_6J7acR/exec"
)

GDRIVE_FOLDER_ID = ENV.get("GDRIVE_BACKUP_FOLDER_ID") or DEFAULT_GDRIVE_FOLDER_ID
CREDENTIALS_FILE = BASE_DIR / ENV.get("GDRIVE_CREDENTIALS_FILE", "credentials.json")
SERVICE_ACCOUNT_FILE = BASE_DIR / ENV.get("GDRIVE_SERVICE_ACCOUNT_FILE", "service_account.json")
TOKEN_FILE = BASE_DIR / "token.json"
STATE_FILE = BACKUP_DIR / "last_gdrive_sync.json"
<<<<<<< HEAD
RESTORE_STATE_FILE = BACKUP_DIR / "last_gdrive_restore.json"
MEDIA_SYNC_STATE_FILE = BACKUP_DIR / "media_sync_state.json"
JOB_STATUS_FILE = BACKUP_DIR / "gdrive_job_status.json"
LOCK_FILE = BACKUP_DIR / "backup.lock"

GDRIVE_WEBHOOK_URL = ENV.get("GDRIVE_WEBHOOK_URL") or DEFAULT_GDRIVE_WEBHOOK_URL
GDRIVE_LOCAL_SYNC_PATH = ENV.get("GDRIVE_LOCAL_SYNC_PATH", "")

# Retensi, Chunk Media & Interval
LOCAL_RETENTION_DAYS = int(ENV.get("BACKUP_RETENTION_DAYS", "7") or "7")
GDRIVE_RETENTION_COUNT = int(ENV.get("BACKUP_DRIVE_RETENTION_COUNT", "30") or "30")
AUTO_BACKUP_INTERVAL_HOURS = float(ENV.get("AUTO_BACKUP_INTERVAL_HOURS", "6") or "6")
MEDIA_CHUNK_MAX_MB = float(ENV.get("MEDIA_CHUNK_MAX_MB", "12") or "12")
MEDIA_CHUNK_MAX_BYTES = int(MEDIA_CHUNK_MAX_MB * 1024 * 1024)
BACKUP_INCLUDE_MEDIA = ENV.get("BACKUP_INCLUDE_MEDIA", "True").lower() in ("true", "1", "yes")
=======
MEDIA_MANIFEST_FILE = BACKUP_DIR / "media_sync_manifest.json"
LOCK_FILE = BACKUP_DIR / "backup.lock"

# Metode Upload Alternatif
GDRIVE_WEBHOOK_URL = ENV.get("GDRIVE_WEBHOOK_URL") or DEFAULT_GDRIVE_WEBHOOK_URL
GDRIVE_LOCAL_SYNC_PATH = ENV.get("GDRIVE_LOCAL_SYNC_PATH", "")

# Konfigurasi Backup Media (PDF, Foto/Gambar, Dokumen di folder media/)
BACKUP_INCLUDE_MEDIA = ENV.get("BACKUP_INCLUDE_MEDIA", "True").lower() in ("true", "1", "yes")
BACKUP_MEDIA_CHUNK_MB = float(ENV.get("BACKUP_MEDIA_CHUNK_MB", "12") or "12")
UPLOAD_MAX_RETRIES = int(ENV.get("BACKUP_UPLOAD_RETRIES", "3") or "3")

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg", ".heic", ".tif", ".tiff"}
PRECOMPRESSED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4", ".mp3", ".zip", ".gz"}
IGNORED_MEDIA_NAMES = {".gitkeep", "thumbs.db", ".ds_store", "desktop.ini"}

# Konfigurasi Jadwal & Rotasi Overwrite Mingguan (7 Hari, jam 12:00 & 00:00 / 24:00)
BACKUP_WEEKLY_OVERWRITE = ENV.get("BACKUP_WEEKLY_OVERWRITE", "True").lower() in ("true", "1", "yes")
LOCAL_RETENTION_DAYS = int(ENV.get("BACKUP_RETENTION_DAYS", "7") or "7")
GDRIVE_RETENTION_DAYS = int(ENV.get("BACKUP_DRIVE_RETENTION_DAYS", str(LOCAL_RETENTION_DAYS)) or str(LOCAL_RETENTION_DAYS))
GDRIVE_RETENTION_COUNT = int(ENV.get("BACKUP_DRIVE_RETENTION_COUNT", "14") or "14")


def _parse_schedule_hours(raw_value):
    """Mem-parsing daftar jam jadwal backup (default: 0 dan 12 -> 00:00/24:00 & 12:00)."""
    hours = []
    for part in str(raw_value or "0,12").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            h = int(part)
            if h == 24:
                h = 0
            if 0 <= h <= 23 and h not in hours:
                hours.append(h)
        except ValueError:
            continue
    return sorted(hours) if hours else [0, 12]


BACKUP_SCHEDULE_HOURS = _parse_schedule_hours(ENV.get("BACKUP_SCHEDULE_HOURS", "0,12"))

DAY_NAMES_ID = {
    0: "Senin",
    1: "Selasa",
    2: "Rabu",
    3: "Kamis",
    4: "Jumat",
    5: "Sabtu",
    6: "Minggu",
}
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001

# Konfigurasi Notifikasi WhatsApp (Fonnte)
FONNTE_TOKEN = ENV.get("FONNTE_TOKEN", "")
OPERATOR_WA = ENV.get("OPERATOR_WA", "")
BACKUP_NOTIFY_WA = ENV.get("BACKUP_NOTIFY_WA", "False").lower() in ("true", "1", "yes")

PDF_EXTENSIONS = {".pdf"}
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp",
    ".jfif", ".svg", ".heic", ".heif", ".tif", ".tiff", ".ico",
}
IGNORED_MEDIA_NAMES = {".gitkeep", ".ds_store", "thumbs.db", "desktop.ini"}

<<<<<<< HEAD

# =============================================================================
# UTILITAS STATUS JOB & KLASIFIKASI FILE MEDIA
# =============================================================================

def update_job_status(
    job_type=None,
    status=None,
    progress=None,
    step=None,
    message=None,
    details=None,
    append_log=None,
):
    """Menyimpan status progres real-time agar halaman Web Admin dapat memantau Backup/Recall."""
    current = {}
    if JOB_STATUS_FILE.exists():
        try:
            current = json.loads(JOB_STATUS_FILE.read_text(encoding="utf-8"))
        except Exception:
            current = {}

    if job_type is not None:
        current["job_type"] = job_type
    if status is not None:
        current["status"] = status
        if status == "running":
            current["started_at"] = datetime.datetime.now().isoformat()
            current["finished_at"] = None
            current["logs"] = []
        elif status in ("success", "error", "warning"):
            current["finished_at"] = datetime.datetime.now().isoformat()
    if progress is not None:
        current["progress"] = max(0, min(100, int(progress)))
    if step is not None:
        current["step"] = step
    if message is not None:
        current["message"] = message
    if details is not None:
        merged = dict(current.get("details") or {})
        merged.update(details)
        current["details"] = merged
    if append_log:
        logs = list(current.get("logs") or [])
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        logs.append(f"[{ts}] {append_log}")
        current["logs"] = logs[-80:]

    current["updated_at"] = datetime.datetime.now().isoformat()
    try:
        JOB_STATUS_FILE.write_text(json.dumps(current, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return current


def get_job_status():
    if not JOB_STATUS_FILE.exists():
        return {"status": "idle", "progress": 0, "step": "", "message": "", "logs": [], "details": {}}
    try:
        return json.loads(JOB_STATUS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {"status": "idle", "progress": 0, "step": "", "message": "", "logs": [], "details": {}}


def classify_media_file(rel_path):
    ext = Path(rel_path).suffix.lower()
    if ext in PDF_EXTENSIONS:
        return "pdf"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    return "other"


def compute_sha256(file_path):
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_local_media_stats(media_root=None):
    """Menghitung statistik lokal folder media/ (PDF, Foto/Gambar, Lainnya, total ukuran MB)."""
    root = Path(media_root) if media_root else MEDIA_DIR
    stats = {
        "total_files": 0,
        "pdf_count": 0,
        "image_count": 0,
        "other_count": 0,
        "total_size_bytes": 0,
        "total_size_mb": 0.0,
    }
    if not root.exists():
        return stats

    for p in root.rglob("*"):
        if not p.is_file():
            continue
        if p.name.lower() in IGNORED_MEDIA_NAMES:
            continue
        cat = classify_media_file(p.name)
        sz = p.stat().st_size
        stats["total_files"] += 1
        stats["total_size_bytes"] += sz
        if cat == "pdf":
            stats["pdf_count"] += 1
        elif cat == "image":
            stats["image_count"] += 1
        else:
            stats["other_count"] += 1

    stats["total_size_mb"] = round(stats["total_size_bytes"] / (1024 * 1024), 2)
    return stats


# =============================================================================
# PENCARIAN EXECUTABLE MARIADB / MYSQL & PYTHON
# =============================================================================

def _find_mysql_binary(exe_name):
    found = shutil.which(exe_name)
    if found:
        return found

=======
def get_current_schedule_slot(now=None):
    """
    Menentukan slot jadwal backup aktif saat ini berdasarkan BACKUP_SCHEDULE_HOURS
    (default 00:00 / 24:00 dan 12:00 setiap hari -> 14 slot tetap per minggu).

    Contoh weekly_slot_tag:
      - 01_Senin_0000  (Senin 00:00 / Minggu 24:00)
      - 01_Senin_1200  (Senin 12:00)
      ...
      - 07_Minggu_1200 (Minggu 12:00)
    """
    now = now or datetime.datetime.now()
    eligible = [h for h in BACKUP_SCHEDULE_HOURS if h <= now.hour]
    if eligible:
        slot_date = now.date()
        slot_hour = eligible[-1]
    else:
        slot_date = (now - datetime.timedelta(days=1)).date()
        slot_hour = BACKUP_SCHEDULE_HOURS[-1]

    weekday_idx = slot_date.weekday()  # 0=Senin .. 6=Minggu
    day_num = weekday_idx + 1
    day_name = DAY_NAMES_ID[weekday_idx]
    slot_key = f"{slot_date.strftime('%Y-%m-%d')}_{slot_hour:02d}"
    weekly_slot_tag = f"{day_num:02d}_{day_name}_{slot_hour:02d}00"
    hour_display = "00:00 (24:00)" if slot_hour == 0 else f"{slot_hour:02d}:00"

    return {
        "slot_key": slot_key,
        "weekly_slot_tag": weekly_slot_tag,
        "date": slot_date.strftime("%Y-%m-%d"),
        "day_name": day_name,
        "slot_hour": slot_hour,
        "hour_display": hour_display,
    }


def touch_lock_file():
    """Memperbarui timestamp lock file agar proses upload besar tidak dianggap stale."""
    try:
        LOCK_FILE.write_text(str(os.getpid()), encoding="utf-8")
    except Exception:
        pass


def sha256_file(file_path):
    """Menghitung hash SHA-256 file secara streaming."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def classify_media_file(rel_path_str):
    """Mengelompokkan file media menjadi 'pdf', 'image', atau 'other'."""
    ext = Path(rel_path_str).suffix.lower()
    if ext in PDF_EXTENSIONS:
        return "pdf"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    return "other"


def load_media_sync_manifest():
    """Memuat manifest sinkronisasi media ke Google Drive."""
    default_manifest = {
        "version": 2,
        "folder_id": GDRIVE_FOLDER_ID,
        "updated_at": None,
        "base_synced_at": None,
        "archives": [],
        "files": {},
    }
    if not MEDIA_MANIFEST_FILE.exists():
        return default_manifest
    try:
        with open(MEDIA_MANIFEST_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("folder_id") != GDRIVE_FOLDER_ID:
            logger.info("Folder ID Google Drive berubah — mereset manifest sinkronisasi media untuk baseline penuh.")
            return default_manifest
        data.setdefault("archives", [])
        data.setdefault("files", {})
        # Migrasi mulus dari manifest v1: ambil base_synced_at dari arsip full/base terakhir
        if not data.get("base_synced_at"):
            base_times = [
                a.get("uploaded_at")
                for a in data.get("archives", [])
                if a.get("mode") in ("full", "base") and a.get("uploaded_at")
            ]
            if base_times:
                data["base_synced_at"] = sorted(base_times)[-1]
        data["version"] = 2
        return data
    except Exception as e:
        logger.warning(f"Manifest media tidak dapat dibaca ({e}), akan dibuat ulang.")
        return default_manifest


def save_media_sync_manifest(manifest):
    """Menyimpan manifest sinkronisasi media secara atomik."""
    manifest["folder_id"] = GDRIVE_FOLDER_ID
    manifest["updated_at"] = datetime.datetime.now().isoformat()
    tmp_path = MEDIA_MANIFEST_FILE.with_suffix(".json.tmp")
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)
    os.replace(tmp_path, MEDIA_MANIFEST_FILE)


def needs_weekly_media_compaction(manifest):
    """
    Mengecek apakah arsip media sudah melewati siklus 7 hari (1 minggu) dan memiliki
    arsip delta yang perlu dikompaksi ulang menjadi baseline bersih (overwrite) agar
    penyimpanan Google Drive tetap hemat tanpa kehilangan file media.
    """
    if not BACKUP_WEEKLY_OVERWRITE:
        return False
    base_synced_at = manifest.get("base_synced_at")
    if not base_synced_at:
        return False
    has_deltas = any(a.get("mode") == "delta" for a in manifest.get("archives", []))
    if not has_deltas:
        return False
    try:
        base_dt = datetime.datetime.fromisoformat(base_synced_at)
        age_days = (datetime.datetime.now() - base_dt).total_seconds() / 86400.0
        return age_days >= float(GDRIVE_RETENTION_DAYS)
    except Exception:
        return False


def scan_media_files(manifest, force_full=False):
    """
    Memindai seluruh folder media/ (PDF, foto/gambar, dokumen).
    Mengembalikan:
      - current_files: dict rel_path -> metadata file di disk saat ini
      - pending_files: list entry file baru/berubah yang perlu diupload ke Drive
      - stats: ringkasan jumlah file & ukuran per kategori
    """
    stats = {
        "total_files": 0,
        "pdf_count": 0,
        "image_count": 0,
        "other_count": 0,
        "total_size_bytes": 0,
        "pending_count": 0,
        "pending_pdf_count": 0,
        "pending_image_count": 0,
        "pending_other_count": 0,
        "pending_size_bytes": 0,
    }
    current_files = {}
    pending_files = []

    if not MEDIA_DIR.exists():
        logger.warning(f"Direktori media tidak ditemukan: {MEDIA_DIR}")
        return current_files, pending_files, stats

    synced_files = {} if force_full else manifest.get("files", {})

    all_paths = sorted(
        (p for p in MEDIA_DIR.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(MEDIA_DIR).as_posix().lower(),
    )

    for path in all_paths:
        if path.name.lower() in IGNORED_MEDIA_NAMES or path.name.endswith(".tmp"):
            continue
        rel_path = path.relative_to(MEDIA_DIR).as_posix()
        try:
            st = path.stat()
        except OSError as e:
            logger.warning(f"Gagal membaca stat file media '{rel_path}': {e}")
            continue

        file_size = st.st_size
        mtime_ns = st.st_mtime_ns
        category = classify_media_file(rel_path)

        stats["total_files"] += 1
        stats["total_size_bytes"] += file_size
        stats[f"{category}_count"] += 1

        prev = synced_files.get(rel_path)
        needs_sync = True
        file_hash = None

        if prev and prev.get("size") == file_size:
            if prev.get("mtime_ns") == mtime_ns and prev.get("sha256"):
                needs_sync = False
                file_hash = prev["sha256"]
            else:
                file_hash = sha256_file(path)
                if prev.get("sha256") == file_hash:
                    needs_sync = False
                    prev["mtime_ns"] = mtime_ns

        if needs_sync:
            if file_hash is None:
                file_hash = sha256_file(path)
            entry = {
                "path": path,
                "rel_path": rel_path,
                "size": file_size,
                "mtime_ns": mtime_ns,
                "sha256": file_hash,
                "category": category,
            }
            pending_files.append(entry)
            stats["pending_count"] += 1
            stats["pending_size_bytes"] += file_size
            stats[f"pending_{category}_count"] += 1
            current_files[rel_path] = {
                "size": file_size,
                "mtime_ns": mtime_ns,
                "sha256": file_hash,
                "category": category,
                "archive_name": prev.get("archive_name") if prev else None,
                "gdrive_file_id": prev.get("gdrive_file_id") if prev else None,
            }
        else:
            current_files[rel_path] = {
                "size": file_size,
                "mtime_ns": mtime_ns,
                "sha256": file_hash,
                "category": category,
                "archive_name": prev.get("archive_name"),
                "gdrive_file_id": prev.get("gdrive_file_id"),
            }

    return current_files, pending_files, stats


def create_media_chunk_archives(pending_files, timestamp_str, is_full_sync, slot_info=None, max_chunk_mb=None):
    """
    Mengemas file media (PDF, foto/gambar, dokumen) menjadi satu atau beberapa file ZIP
    mandiri dengan batas ukuran aman untuk Webhook.

    Penamaan saat BACKUP_WEEKLY_OVERWRITE=True:
      - Full/Baseline: sadewa_media_base_part01_of_NN.zip (atau sadewa_media_base.zip)
      - Delta harian : sadewa_media_delta_01_Senin_1200.zip (atau _part01_of_NN.zip)
    """
    if not pending_files:
        return []

    chunk_limit_mb = max_chunk_mb if max_chunk_mb is not None else BACKUP_MEDIA_CHUNK_MB
    max_chunk_bytes = int(max(1.0, chunk_limit_mb) * 1024 * 1024)
    mode_tag = "base" if (is_full_sync and BACKUP_WEEKLY_OVERWRITE) else ("full" if is_full_sync else "delta")
    weekly_slot_tag = slot_info["weekly_slot_tag"] if slot_info else timestamp_str

    chunks = []
    current_entries = []
    current_zip = None
    current_tmp_path = None
    part_index = 0

    def _open_new_chunk():
        nonlocal part_index, current_zip, current_tmp_path, current_entries
        part_index += 1
        current_entries = []
        current_tmp_path = BACKUP_DIR / f".tmp_sadewa_media_{timestamp_str}_{mode_tag}_p{part_index:02d}.zip"
        current_zip = zipfile.ZipFile(current_tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6)

    def _close_current_chunk():
        nonlocal current_zip, current_tmp_path, current_entries
        if current_zip is None:
            return
        pdf_cnt = sum(1 for e in current_entries if e["category"] == "pdf")
        img_cnt = sum(1 for e in current_entries if e["category"] == "image")
        oth_cnt = sum(1 for e in current_entries if e["category"] == "other")
        chunk_info = {
            "app": "SADEWA - Media Backup",
            "mode": mode_tag,
            "timestamp": datetime.datetime.now().isoformat(),
            "timestamp_str": timestamp_str,
            "weekly_slot_tag": weekly_slot_tag,
            "part_index": part_index,
            "file_count": len(current_entries),
            "pdf_count": pdf_cnt,
            "image_count": img_cnt,
            "other_count": oth_cnt,
            "files": [
                {
                    "rel_path": e["rel_path"],
                    "size": e["size"],
                    "sha256": e["sha256"],
                    "category": e["category"],
                }
                for e in current_entries
            ],
        }
        current_zip.writestr("media_chunk_info.json", json.dumps(chunk_info, indent=2))
        current_zip.close()
        chunks.append(
            {
                "tmp_path": current_tmp_path,
                "entries": list(current_entries),
                "pdf_count": pdf_cnt,
                "image_count": img_cnt,
                "other_count": oth_cnt,
            }
        )
        current_zip = None
        current_tmp_path = None
        current_entries = []

    _open_new_chunk()

    for entry in pending_files:
        path = entry["path"]
        rel_path = entry["rel_path"]
        ext = path.suffix.lower()
        is_precompressed = ext in PRECOMPRESSED_EXTENSIONS
        compress_type = zipfile.ZIP_STORED if is_precompressed else zipfile.ZIP_DEFLATED
        estimated_bytes = entry["size"] if is_precompressed else int(entry["size"] * 0.85)

        current_bytes = current_zip.fp.tell() if current_zip and current_zip.fp else 0
        if current_entries and (current_bytes + estimated_bytes) > max_chunk_bytes:
            _close_current_chunk()
            _open_new_chunk()

        arcname = f"media/{rel_path}"
        current_zip.write(path, arcname, compress_type=compress_type)
        current_entries.append(entry)

    _close_current_chunk()

    total_parts = len(chunks)
    final_chunks = []
    for idx, ch in enumerate(chunks, start=1):
        if BACKUP_WEEKLY_OVERWRITE:
            if is_full_sync:
                if total_parts == 1:
                    final_name = "sadewa_media_base.zip"
                else:
                    final_name = f"sadewa_media_base_part{idx:02d}_of_{total_parts:02d}.zip"
            else:
                if total_parts == 1:
                    final_name = f"sadewa_media_delta_{weekly_slot_tag}.zip"
                else:
                    final_name = f"sadewa_media_delta_{weekly_slot_tag}_part{idx:02d}_of_{total_parts:02d}.zip"
        else:
            if total_parts == 1:
                final_name = f"sadewa_media_{timestamp_str}_{mode_tag}.zip"
            else:
                final_name = f"sadewa_media_{timestamp_str}_{mode_tag}_part{idx:02d}_of_{total_parts:02d}.zip"

        final_path = BACKUP_DIR / final_name
        os.replace(ch["tmp_path"], final_path)
        size_mb = final_path.stat().st_size / (1024 * 1024)
        logger.info(
            f"Arsip media selesai [{idx}/{total_parts}]: {final_name} "
            f"({size_mb:.2f} MB | {len(ch['entries'])} file: {ch['pdf_count']} PDF, {ch['image_count']} foto/gambar)"
        )
        final_chunks.append(
            {
                "zip_path": final_path,
                "entries": ch["entries"],
                "pdf_count": ch["pdf_count"],
                "image_count": ch["image_count"],
                "other_count": ch["other_count"],
                "part": idx,
                "total_parts": total_parts,
                "mode": mode_tag,
            }
        )

    return final_chunks


def find_mysqldump():
    """Mencari path executable mysqldump di sistem Windows."""
    dump_in_path = shutil.which("mysqldump")
    if dump_in_path:
        return dump_in_path

>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    patterns = [
        rf"C:\Program Files\MariaDB*\bin\{exe_name}.exe",
        rf"C:\Program Files (x86)\MariaDB*\bin\{exe_name}.exe",
        rf"C:\Program Files\MySQL\MySQL Server *\bin\{exe_name}.exe",
        rf"C:\Program Files (x86)\MySQL\MySQL Server *\bin\{exe_name}.exe",
        rf"C:\xampp\mysql\bin\{exe_name}.exe",
        rf"C:\laragon\bin\mysql\*\bin\{exe_name}.exe",
    ]
    for pattern in patterns:
        matches = glob.glob(pattern)
        if matches:
            matches.sort(reverse=True)
            return matches[0]
    return None


def find_mysqldump():
    """Mencari path executable mysqldump di sistem Windows."""
    return _find_mysql_binary("mysqldump")


def find_mysql_client():
    """Mencari path executable mysql client untuk impor SQL di sistem Windows."""
    return _find_mysql_binary("mysql")


def find_python_executable():
    venv_py = BASE_DIR / "venv" / "Scripts" / "python.exe"
    if venv_py.exists():
        return str(venv_py)
    return sys.executable


# =============================================================================
# EKSPOR & IMPOR DATABASE MARIADB / SQLITE
# =============================================================================

def export_mariadb(dump_exe, output_sql_path):
    """Menjalankan mysqldump untuk mengekspor database sadewa_db."""
    logger.info(f"Mengekspor database MariaDB '{DB_NAME}' menggunakan: {dump_exe}...")
<<<<<<< HEAD
=======

>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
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
        DB_NAME,
    ]
    try:
        with open(output_sql_path, "wb") as f_out:
            subprocess.run(cmd, stdout=f_out, stderr=subprocess.PIPE, check=True)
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


<<<<<<< HEAD
def import_mariadb_sql(sql_path):
    """
    Mengimpor file SQL hasil backup ke database MariaDB/MySQL target (`DB_NAME`).
    Menggunakan `mysql.exe` (prioritas utama karena mendukung seluruh sintaks dump MariaDB,
    trigger, routines, dan file besar), dengan fallback ke PyMySQL jika `mysql.exe` tidak ada.
    """
    sql_path = Path(sql_path)
    if not sql_path.exists() or sql_path.stat().st_size == 0:
        logger.error(f"File SQL tidak ditemukan atau kosong: {sql_path}")
        return False

    mysql_exe = find_mysql_client()
    if mysql_exe:
        logger.info(f"Mengimpor SQL '{sql_path.name}' ke MariaDB '{DB_NAME}' menggunakan: {mysql_exe}...")
        # Pastikan database target ada terlebih dahulu
        try:
            create_cmd = [
                mysql_exe,
                f"-h{DB_HOST}",
                f"-P{DB_PORT}",
                f"-u{DB_USER}",
                f"-p{DB_PASSWORD}",
                "-e",
                f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
            ]
            subprocess.run(create_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        except Exception:
            pass

        cmd = [
            mysql_exe,
            f"-h{DB_HOST}",
            f"-P{DB_PORT}",
            f"-u{DB_USER}",
            f"-p{DB_PASSWORD}",
            "--default-character-set=utf8mb4",
            DB_NAME,
        ]
        try:
            with open(sql_path, "rb") as f_in:
                res = subprocess.run(cmd, stdin=f_in, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if res.returncode == 0:
                logger.info(f"[SUKSES] Database MariaDB '{DB_NAME}' berhasil dipulihkan dari {sql_path.name}!")
                return True
            err_msg = res.stderr.decode("utf-8", errors="ignore").strip()
            logger.error(f"Gagal mengimpor SQL via mysql.exe (kode {res.returncode}): {err_msg}")
            return False
        except Exception as e:
            logger.error(f"Error saat menjalankan mysql.exe: {e}")
            return False

    # Fallback: PyMySQL
    logger.warning("mysql.exe tidak ditemukan, mencoba impor via PyMySQL...")
    try:
        import pymysql

        conn = pymysql.connect(
            host=DB_HOST,
            port=int(DB_PORT),
            user=DB_USER,
            password=DB_PASSWORD,
            database=DB_NAME,
            charset="utf8mb4",
            autocommit=True,
        )
        sql_text = sql_path.read_text(encoding="utf-8", errors="ignore")
        with conn.cursor() as cur:
            cur.execute("SET FOREIGN_KEY_CHECKS=0;")
            stmt_buf = []
            for line in sql_text.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("--") or stripped.startswith("/*"):
                    if stripped.startswith("/*!") and stripped.endswith(";"):
                        cur.execute(stripped)
                    continue
                stmt_buf.append(line)
                if stripped.endswith(";"):
                    stmt = "\n".join(stmt_buf).strip()
                    stmt_buf = []
                    if stmt:
                        cur.execute(stmt)
            cur.execute("SET FOREIGN_KEY_CHECKS=1;")
        conn.close()
        logger.info(f"[SUKSES] Database MariaDB '{DB_NAME}' berhasil dipulihkan via PyMySQL!")
        return True
    except Exception as e:
        logger.error(f"Gagal impor SQL via PyMySQL: {e}")
        return False


def run_django_migrations():
    """Menjalankan `manage.py migrate --noinput` pasca-restore agar skema tabel selalu sinkron."""
    py_exe = find_python_executable()
    manage_py = BASE_DIR / "manage.py"
    if not manage_py.exists():
        return True
    logger.info("Menjalankan migrasi Django pasca-recall agar seluruh tabel aplikasi sinkron...")
    try:
        res = subprocess.run(
            [py_exe, str(manage_py), "migrate", "--noinput"],
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=120,
        )
        if res.returncode == 0:
            logger.info("Migrasi Django pasca-recall selesai dengan sukses.")
            return True
        logger.warning(f"Migrasi Django mengembalikan peringatan: {res.stderr.strip() or res.stdout.strip()}")
        return False
    except Exception as e:
        logger.warning(f"Gagal menjalankan migrasi pasca-recall: {e}")
        return False


# =============================================================================
# AUTENTIKASI & UPLOAD GOOGLE DRIVE (API, WEBHOOK, CLI, DESKTOP SYNC)
# =============================================================================

def get_gdrive_service(allow_interactive_oauth=False):
    """
    Mengautentikasi dan mengembalikan Google Drive API service.
    Mendukung Service Account (service_account.json) atau OAuth2 (credentials.json / token.json).
    """
    try:
        from googleapiclient.discovery import build
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
    except ImportError:
        return None

    SCOPES = ["https://www.googleapis.com/auth/drive"]

    if SERVICE_ACCOUNT_FILE.exists():
        try:
            creds = service_account.Credentials.from_service_account_file(
                str(SERVICE_ACCOUNT_FILE), scopes=SCOPES
            )
            return build("drive", "v3", credentials=creds)
        except Exception as e:
            logger.error(f"Gagal menginisialisasi Service Account: {e}")

    creds = None
    if TOKEN_FILE.exists():
        try:
            creds = Credentials.from_authorized_user_file(str(TOKEN_FILE), SCOPES)
        except Exception as e:
            logger.warning(f"Token tersimpan tidak valid: {e}")

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            except Exception as e:
                logger.warning(f"Gagal me-refresh token: {e}")
                creds = None

        if not creds and allow_interactive_oauth and CREDENTIALS_FILE.exists():
            try:
                flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_FILE), SCOPES)
                creds = flow.run_local_server(port=0)
                TOKEN_FILE.write_text(creds.to_json(), encoding="utf-8")
            except Exception as e:
                logger.error(f"Gagal otentikasi OAuth: {e}")
                return None

    if not creds:
        return None

    try:
        return build("drive", "v3", credentials=creds)
    except Exception as e:
        logger.error(f"Gagal membuat service Google Drive: {e}")
        return None


def upload_to_gdrive(service, zip_path):
    """Mengunggah file zip ke folder Google Drive via API resmi."""
    from googleapiclient.http import MediaFileUpload

    file_name = zip_path.name
    logger.info(f"Mengunggah {file_name} ke Google Drive (Folder ID: {GDRIVE_FOLDER_ID})...")
    file_metadata = {"name": file_name, "parents": [GDRIVE_FOLDER_ID]}
    media = MediaFileUpload(str(zip_path), mimetype="application/zip", resumable=True)
    try:
        request = service.files().create(body=file_metadata, media_body=media, fields="id, name, webViewLink")
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info(f"Proses upload: {int(status.progress() * 100)}%")
        logger.info(f"[SUKSES] File berhasil diunggah ke Google Drive! File ID: {response.get('id')}")
        return response
    except Exception as e:
        logger.error(f"Gagal mengunggah file ke Google Drive: {e}")
        return None


def upload_via_apps_script_webhook(webhook_url, zip_path):
    """Mengunggah file backup/media ke Google Drive melalui Google Apps Script Webhook."""
    import requests

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    logger.info(f"Mengunggah {zip_path.name} ({size_mb:.2f} MB) via Google Apps Script Webhook...")
    try:
        with open(zip_path, "rb") as f:
            b64_content = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "filename": zip_path.name,
            "folder_id": GDRIVE_FOLDER_ID,
            "mime_type": "application/zip",
            "content_base64": b64_content,
        }
        response = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=240,
            allow_redirects=True,
        )
        if response.status_code == 200:
            try:
                res_data = response.json()
                if res_data.get("status") == "success":
                    file_id = res_data.get("file_id", "Uploaded")
                    file_url = res_data.get(
                        "file_url", f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"
                    )
                    logger.info(f"[SUKSES] {zip_path.name} terunggah via Webhook! ID: {file_id}")
                    return {"id": file_id, "webViewLink": file_url}
                logger.error(f"Gagal upload via Webhook: {res_data.get('message', res_data)}")
                return None
            except Exception:
                logger.info(f"[SUKSES] Upload {zip_path.name} via Webhook diterima (HTTP 200).")
                return {
                    "id": "webhook_uploaded",
                    "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}",
                }
        logger.error(f"Webhook Google Apps Script mengembalikan status HTTP {response.status_code}")
        return None
    except Exception as e:
        logger.error(f"Error saat mengunggah via Webhook: {e}")
        return None


def upload_via_gdrive_cli(zip_path):
    """Mengunggah file backup menggunakan CLI 'gdrive' jika terpasang dan terotentikasi."""
    gdrive_cmd = shutil.which("gdrive")
    if not gdrive_cmd:
        plugin_gdrive = (
            Path(os.environ.get("USERPROFILE", ""))
            / ".gemini" / "config" / "plugins" / "gdrive" / "skills" / "gdrive" / "scripts" / "gdrive.cmd"
        )
        if plugin_gdrive.exists():
            gdrive_cmd = str(plugin_gdrive)
    if not gdrive_cmd:
        return None

    try:
        cmd = [gdrive_cmd, "mutate", "upload", str(zip_path), "--parent", GDRIVE_FOLDER_ID]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=180)
        if res.returncode == 0:
            logger.info(f"[SUKSES] {zip_path.name} terunggah via gdrive CLI!")
            return {"id": "gdrive_cli", "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"}
        return None
    except Exception:
        return None


def upload_via_local_sync(local_sync_path, zip_path):
    """Menyalin file ke folder sinkronisasi Google Drive for Desktop di Windows."""
    target_dir = Path(local_sync_path)
    if not target_dir.exists():
        return None
    dest_file = target_dir / zip_path.name
    try:
        shutil.copy2(zip_path, dest_file)
        logger.info(f"[SUKSES] {zip_path.name} disalin ke Google Drive Desktop!")
        return {"id": "local_sync", "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"}
    except Exception as e:
        logger.error(f"Gagal menyalin ke Google Drive Desktop: {e}")
        return None


def upload_archive_any_channel(zip_path, service=None):
    """Mengunggah satu file ZIP ke Google Drive melalui jalur terbaik yang tersedia."""
    if GDRIVE_WEBHOOK_URL:
        resp = upload_via_apps_script_webhook(GDRIVE_WEBHOOK_URL, zip_path)
        if resp:
            return resp

    if GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
        resp = upload_via_local_sync(GDRIVE_LOCAL_SYNC_PATH, zip_path)
        if resp:
            return resp

    svc = service or get_gdrive_service(allow_interactive_oauth=False)
    if svc:
        resp = upload_to_gdrive(svc, zip_path)
        if resp:
            return resp

    resp = upload_via_gdrive_cli(zip_path)
    if resp:
        return resp

    return None


# =============================================================================
# BACKUP MEDIA (PDF, FOTO/GAMBAR, DOKUMEN) SECARA CHUNKED & INCREMENTAL
# =============================================================================

def _load_media_sync_state():
    if MEDIA_SYNC_STATE_FILE.exists():
        try:
            data = json.loads(MEDIA_SYNC_STATE_FILE.read_text(encoding="utf-8"))
            if data.get("folder_id") == GDRIVE_FOLDER_ID:
                return data
        except Exception:
            pass
    return {
        "folder_id": GDRIVE_FOLDER_ID,
        "base_synced_at": None,
        "archives": [],
        "files": {},
    }


def _save_media_sync_state(state):
    try:
        MEDIA_SYNC_STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"Gagal menyimpan media_sync_state.json: {e}")


def backup_media_to_gdrive(timestamp_str, force_full=False, service=None):
    """
    Memindai seluruh folder media/ (PDF, foto/gambar, dokumen), mendeteksi file baru/berubah,
    mengemasnya ke arsip ZIP berukuran ~12 MB agar aman untuk Webhook Google Apps Script,
    mengunggahnya ke Google Drive, dan mengembalikan struktur media_manifest.json lengkap.
    """
    if not BACKUP_INCLUDE_MEDIA or not MEDIA_DIR.exists():
        return None

    state = _load_media_sync_state()
    if force_full:
        state = {
            "folder_id": GDRIVE_FOLDER_ID,
            "base_synced_at": None,
            "archives": [],
            "files": {},
        }

    known_files = dict(state.get("files") or {})
    known_archives = list(state.get("archives") or [])
    is_full_mode = force_full or not known_archives

    scanned = {}
    new_or_changed = []
    pdf_total = 0
    img_total = 0
    other_total = 0
    total_bytes = 0

    for p in sorted(MEDIA_DIR.rglob("*")):
        if not p.is_file():
            continue
        if p.name.lower() in IGNORED_MEDIA_NAMES:
            continue
        rel = p.relative_to(MEDIA_DIR).as_posix()
        st = p.stat()
        sz = st.st_size
        mtime_ns = st.st_mtime_ns
        cat = classify_media_file(rel)

        total_bytes += sz
        if cat == "pdf":
            pdf_total += 1
        elif cat == "image":
            img_total += 1
        else:
            other_total += 1

        prev = known_files.get(rel)
        if not is_full_mode and prev and prev.get("size") == sz and prev.get("mtime_ns") == mtime_ns and prev.get("gdrive_file_id"):
            scanned[rel] = prev
            continue

        sha = compute_sha256(p)
        if not is_full_mode and prev and prev.get("size") == sz and prev.get("sha256") == sha and prev.get("gdrive_file_id"):
            updated_prev = dict(prev)
            updated_prev["mtime_ns"] = mtime_ns
            scanned[rel] = updated_prev
            continue

        entry = {
            "size": sz,
            "mtime_ns": mtime_ns,
            "sha256": sha,
            "category": cat,
            "abs_path": p,
            "rel_path": rel,
        }
        new_or_changed.append(entry)

    # Bagi file baru/berubah menjadi potongan <= MEDIA_CHUNK_MAX_BYTES
    chunks = []
    cur_chunk = []
    cur_size = 0
    for item in new_or_changed:
        if cur_chunk and (cur_size + item["size"] > MEDIA_CHUNK_MAX_BYTES):
            chunks.append(cur_chunk)
            cur_chunk = []
            cur_size = 0
        cur_chunk.append(item)
        cur_size += item["size"]
    if cur_chunk:
        chunks.append(cur_chunk)

    uploaded_archives_this_run = []
    uploaded_files_count = 0
    failed_chunks = 0
    mode_label = "full" if is_full_mode else "incremental"

    if chunks:
        logger.info(
            f"Menyinkronkan {len(new_or_changed)} file media ({mode_label}) dalam {len(chunks)} paket arsip ke Google Drive..."
        )
        update_job_status(
            progress=40,
            step="Mengunggah Media (PDF & Foto)",
            append_log=f"Mengemas {len(new_or_changed)} file media ({len(chunks)} bagian) ke Google Drive...",
        )

    for idx, chunk_items in enumerate(chunks, 1):
        if is_full_mode:
            chunk_name = f"sadewa_media_{timestamp_str}_full_part{idx:02d}_of_{len(chunks):02d}.zip"
        elif len(chunks) == 1:
            chunk_name = f"sadewa_media_delta_{timestamp_str}.zip"
        else:
            chunk_name = f"sadewa_media_delta_{timestamp_str}_part{idx:02d}_of_{len(chunks):02d}.zip"

        chunk_path = BACKUP_DIR / chunk_name
        c_pdf = sum(1 for x in chunk_items if x["category"] == "pdf")
        c_img = sum(1 for x in chunk_items if x["category"] == "image")
        c_oth = sum(1 for x in chunk_items if x["category"] == "other")

        chunk_info = {
            "filename": chunk_name,
            "mode": mode_label,
            "part": idx,
            "total_parts": len(chunks),
            "generated_at": datetime.datetime.now().isoformat(),
            "file_count": len(chunk_items),
            "pdf_count": c_pdf,
            "image_count": c_img,
            "other_count": c_oth,
        }

        try:
            with zipfile.ZipFile(chunk_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for it in chunk_items:
                    zf.write(it["abs_path"], f"media/{it['rel_path']}")
                zf.writestr("media_chunk_info.json", json.dumps(chunk_info, indent=2))

            resp = upload_archive_any_channel(chunk_path, service=service)
            if resp and resp.get("id"):
                gid = resp["id"]
                gurl = resp.get("webViewLink", f"https://drive.google.com/file/d/{gid}/view?usp=drivesdk")
                arch_meta = {
                    "filename": chunk_name,
                    "mode": mode_label,
                    "part": idx,
                    "total_parts": len(chunks),
                    "file_count": len(chunk_items),
                    "pdf_count": c_pdf,
                    "image_count": c_img,
                    "other_count": c_oth,
                    "size_bytes": chunk_path.stat().st_size,
                    "gdrive_file_id": gid,
                    "gdrive_url": gurl,
                    "uploaded_at": datetime.datetime.now().isoformat(),
                }
                known_archives.append(arch_meta)
                uploaded_archives_this_run.append(chunk_name)
                uploaded_files_count += len(chunk_items)

                for it in chunk_items:
                    scanned[it["rel_path"]] = {
                        "size": it["size"],
                        "mtime_ns": it["mtime_ns"],
                        "sha256": it["sha256"],
                        "category": it["category"],
                        "archive_name": chunk_name,
                        "gdrive_file_id": gid,
                    }
                pct = 40 + int((idx / max(len(chunks), 1)) * 35)
                update_job_status(
                    progress=pct,
                    append_log=f"Media {idx}/{len(chunks)} ({chunk_name}) terunggah ({len(chunk_items)} file: {c_pdf} PDF, {c_img} Foto).",
                )
            else:
                failed_chunks += 1
                logger.error(f"Gagal mengunggah paket media {chunk_name} ke Google Drive.")
        finally:
            try:
                if chunk_path.exists():
                    chunk_path.unlink()
            except Exception:
                pass

    now_iso = datetime.datetime.now().isoformat()
    if is_full_mode and failed_chunks == 0:
        state["base_synced_at"] = now_iso

    summary = {
        "enabled": True,
        "mode": mode_label,
        "total_files": pdf_total + img_total + other_total,
        "pdf_count": pdf_total,
        "image_count": img_total,
        "other_count": other_total,
        "total_size_mb": round(total_bytes / (1024 * 1024), 2),
        "new_or_changed_files": len(new_or_changed),
        "uploaded_files_this_run": uploaded_files_count,
        "remaining_unsynced_files": max(0, len(new_or_changed) - uploaded_files_count),
        "uploaded_archives_this_run": uploaded_archives_this_run,
        "failed_chunks": failed_chunks,
        "sync_complete": failed_chunks == 0,
        "total_archives_in_drive": len(known_archives),
        "base_synced_at": state.get("base_synced_at") or now_iso,
        "obsolete_cleaned_count": 0,
    }

    manifest = {
        "generated_at": now_iso,
        "folder_id": GDRIVE_FOLDER_ID,
        "summary": summary,
        "archives": known_archives,
        "files": scanned,
    }

    state["folder_id"] = GDRIVE_FOLDER_ID
    state["archives"] = known_archives
    state["files"] = scanned
    _save_media_sync_state(state)

    return manifest


def create_backup_archive(media_manifest=None):
    """Membuat file zip berisi dump SQL MariaDB, SQLite (jika ada), metadata.json, dan media_manifest.json."""
=======
def create_backup_archive(timestamp_str=None, slot_info=None, media_summary=None, media_manifest_snapshot=None):
    """
    Membuat file zip berisi dump SQL, SQLite (jika ada), metadata, dan media_manifest.json.
    Saat BACKUP_WEEKLY_OVERWRITE=True, menggunakan nama slot mingguan tetap
    (misal: sadewa_backup_01_Senin_1200.zip) sehingga otomatis overwrite setelah 1 minggu.
    """
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    now = datetime.datetime.now()
    if not timestamp_str:
        timestamp_str = now.strftime("%Y%m%d_%H%M%S")
    slot_info = slot_info or get_current_schedule_slot(now)

    if BACKUP_WEEKLY_OVERWRITE:
        zip_filename = f"sadewa_backup_{slot_info['weekly_slot_tag']}.zip"
    else:
        zip_filename = f"sadewa_backup_{timestamp_str}.zip"
    zip_path = BACKUP_DIR / zip_filename
    tmp_zip_path = BACKUP_DIR / f".tmp_{zip_filename}"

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

    sqlite_path = BASE_DIR / "db.sqlite3"
    sqlite_included = False
    if (USE_SQLITE or not mariadb_success) and sqlite_path.exists() and sqlite_path.stat().st_size > 0:
        files_to_pack.append((sqlite_path, "db.sqlite3"))
<<<<<<< HEAD
        sqlite_included = True
        logger.info(f"Menyertakan salinan SQLite: db.sqlite3 ({sqlite_path.stat().st_size / (1024*1024):.2f} MB)")
=======
        logger.info(f"Menyertakan salinan SQLite: db.sqlite3 ({sqlite_path.stat().st_size / (1024 * 1024):.2f} MB)")
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001

    if not files_to_pack:
        logger.error("Tidak ada file database yang dapat dibackup!")
        return None

    metadata = {
        "app": "SADEWA - Asrama BP3 Curug",
        "timestamp": now.isoformat(),
        "slot_key": slot_info["slot_key"],
        "weekly_slot_tag": slot_info["weekly_slot_tag"],
        "weekly_overwrite_enabled": BACKUP_WEEKLY_OVERWRITE,
        "retention_days": GDRIVE_RETENTION_DAYS,
        "database_mariadb": DB_NAME if mariadb_success else None,
        "sqlite_included": sqlite_included,
        "hostname": os.getenv("COMPUTERNAME", "UNKNOWN"),
        "files": [name for _, name in files_to_pack],
<<<<<<< HEAD
    }
    if media_manifest and isinstance(media_manifest, dict):
        metadata["media_backup"] = media_manifest.get("summary", {})

    metadata_path = BACKUP_DIR / "metadata.json"
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    files_to_pack.append((metadata_path, "metadata.json"))

    manifest_path = None
    if media_manifest and isinstance(media_manifest, dict):
        manifest_path = BACKUP_DIR / "media_manifest.json"
        manifest_path.write_text(json.dumps(media_manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        files_to_pack.append((manifest_path, "media_manifest.json"))
=======
        "media_backup": media_summary or {"enabled": False},
    }
    metadata_path = BACKUP_DIR / f".tmp_metadata_{timestamp_str}.json"
    with open(metadata_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=2)
    files_to_pack.append((metadata_path, "metadata.json"))

    manifest_snapshot_path = None
    if media_manifest_snapshot is not None:
        manifest_snapshot_path = BACKUP_DIR / f".tmp_media_manifest_{timestamp_str}.json"
        with open(manifest_snapshot_path, "w", encoding="utf-8") as f:
            json.dump(media_manifest_snapshot, f, indent=2)
        files_to_pack.append((manifest_snapshot_path, "media_manifest.json"))
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001

    logger.info(f"Mengompresi ke file archive: {zip_filename}...")
    with zipfile.ZipFile(tmp_zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file_path, arcname in files_to_pack:
            zipf.write(file_path, arcname)
    os.replace(tmp_zip_path, zip_path)

<<<<<<< HEAD
    for tmp in (temp_sql_path, metadata_path, manifest_path):
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass
=======
    if temp_sql_path.exists():
        temp_sql_path.unlink()
    if metadata_path.exists():
        metadata_path.unlink()
    if manifest_snapshot_path and manifest_snapshot_path.exists():
        manifest_snapshot_path.unlink()
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001

    zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
    logger.info(f"Backup archive database lokal selesai: {zip_filename} ({zip_size_mb:.2f} MB)")
    return zip_path


<<<<<<< HEAD
def cleanup_local_backups():
    """Menghapus file backup lokal yang lebih lama dari LOCAL_RETENTION_DAYS hari."""
    cutoff = datetime.datetime.now() - datetime.timedelta(days=LOCAL_RETENTION_DAYS)
=======
def cleanup_local_backups(obsolete_media_filenames=None):
    """
    Menghapus file backup lokal yang lebih lama dari LOCAL_RETENTION_DAYS (default 7 hari)
    serta arsip media lama yang sudah tergantikan oleh kompaksi mingguan.
    """
    logger.info(f"Memeriksa retensi file backup lokal (batas: {LOCAL_RETENTION_DAYS} hari)...")
    cutoff = datetime.datetime.now() - datetime.timedelta(days=LOCAL_RETENTION_DAYS)

>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    count_deleted = 0
    for pattern in ("sadewa_backup_*.zip", "sadewa_media_*.zip"):
        for zip_file in BACKUP_DIR.glob(pattern):
            file_mtime = datetime.datetime.fromtimestamp(zip_file.stat().st_mtime)
            if file_mtime < cutoff:
                try:
                    zip_file.unlink()
                    count_deleted += 1
                    logger.info(f"Menghapus backup lokal lama (> {LOCAL_RETENTION_DAYS} hari): {zip_file.name}")
                except Exception as e:
                    logger.warning(f"Gagal menghapus {zip_file.name}: {e}")

    for fname in obsolete_media_filenames or []:
        fpath = BACKUP_DIR / fname
        if fpath.exists():
            try:
                fpath.unlink()
                count_deleted += 1
<<<<<<< HEAD
            except Exception:
                pass
    if count_deleted:
        logger.info(f"Menghapus {count_deleted} file backup lokal kadaluarsa.")


def cleanup_gdrive_backups(service):
    """Menjaga batas jumlah file backup di Google Drive agar tidak memenuhi kuota."""
    try:
        query = f"'{GDRIVE_FOLDER_ID}' in parents and name contains 'sadewa_backup_' and trashed = false"
        results = service.files().list(
            q=query, fields="files(id, name, createdTime)", orderBy="createdTime desc", pageSize=100
=======
                logger.info(f"Menghapus arsip media lokal tergantikan: {fname}")
            except Exception as e:
                logger.warning(f"Gagal menghapus arsip media lokal {fname}: {e}")

    if count_deleted == 0:
        logger.info("Tidak ada file backup lokal kadaluarsa yang perlu dihapus.")


def get_gdrive_service():
    """
    Mengautentikasi dan mengembalikan Google Drive API service.
    Mendukung Service Account (service_account.json) atau OAuth2 (credentials.json).
    """
    try:
        from googleapiclient.discovery import build
        from google.oauth2 import service_account
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
    except ImportError:
        logger.error("Library Google API belum terpasang. Jalankan: pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib")
        return None

    SCOPES = ["https://www.googleapis.com/auth/drive"]

    if SERVICE_ACCOUNT_FILE.exists():
        logger.info(f"Menggunakan otentikasi Service Account: {SERVICE_ACCOUNT_FILE.name}")
        try:
            creds = service_account.Credentials.from_service_account_file(
                str(SERVICE_ACCOUNT_FILE), scopes=SCOPES
            )
            return build("drive", "v3", credentials=creds)
        except Exception as e:
            logger.error(f"Gagal menginisialisasi Service Account: {e}")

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
                return None

    try:
        return build("drive", "v3", credentials=creds)
    except Exception as e:
        logger.error(f"Gagal membuat service Google Drive: {e}")
        return None


def upload_to_gdrive(service, zip_path, overwrite=True):
    """
    Mengunggah file zip ke folder Google Drive via API resmi.
    Jika overwrite=True dan file bernama sama sudah ada, langsung menimpa (update in-place)
    agar hemat kuota dan tidak membuat duplikat.
    """
    from googleapiclient.http import MediaFileUpload

    file_name = zip_path.name
    logger.info(f"Mengunggah {file_name} ke Google Drive (Folder ID: {GDRIVE_FOLDER_ID})...")
    media = MediaFileUpload(str(zip_path), mimetype="application/zip", resumable=True)

    try:
        existing_id = None
        if overwrite:
            escaped_name = file_name.replace("'", "\\'")
            query = f"'{GDRIVE_FOLDER_ID}' in parents and name = '{escaped_name}' and trashed = false"
            res = service.files().list(q=query, fields="files(id, name)", pageSize=10).execute()
            matches = res.get("files", [])
            if matches:
                existing_id = matches[0]["id"]
                # Hapus duplikat berlebih jika sebelumnya pernah ada
                for dup in matches[1:]:
                    try:
                        service.files().delete(fileId=dup["id"]).execute()
                    except Exception:
                        pass

        if existing_id:
            logger.info(f"Menimpa (overwrite) file yang sudah ada di Google Drive: {file_name} (ID: {existing_id})...")
            request = service.files().update(fileId=existing_id, media_body=media, fields="id, name, webViewLink")
        else:
            file_metadata = {"name": file_name, "parents": [GDRIVE_FOLDER_ID]}
            request = service.files().create(body=file_metadata, media_body=media, fields="id, name, webViewLink")

        response = None
        while response is None:
            status, response = request.next_chunk()
            if status:
                logger.info(f"Proses upload: {int(status.progress() * 100)}%")

        file_id = response.get("id")
        logger.info(f"[SUKSES] File berhasil diunggah ke Google Drive! File ID: {file_id}")
        return response
    except Exception as e:
        logger.error(f"Gagal mengunggah file ke Google Drive: {e}")
        return None


def upload_via_apps_script_webhook(webhook_url, zip_path, overwrite=True, cleanup_db_retention=False):
    """
    Mengunggah file backup ke Google Drive melalui Google Apps Script Webhook.
    Mengirim flag overwrite=True dan retention_days=7 (kompatibel penuh dengan Apps Script v1 & v2).
    """
    import base64
    import requests

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    if size_mb > 35.0:
        logger.warning(
            f"Ukuran file {zip_path.name} ({size_mb:.2f} MB) mendekati/melebihi batas "
            "Google Apps Script Webhook (~35 MB biner / 50 MB base64). Upload mungkin gagal."
        )

    logger.info(f"Mengunggah {zip_path.name} ({size_mb:.2f} MB) via Google Apps Script Webhook...")
    try:
        with open(zip_path, "rb") as f:
            b64_content = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "action": "upload",
            "filename": zip_path.name,
            "folder_id": GDRIVE_FOLDER_ID,
            "mime_type": "application/zip",
            "content_base64": b64_content,
            "overwrite": bool(overwrite),
            "retention_days": GDRIVE_RETENTION_DAYS if cleanup_db_retention else 0,
            "cleanup_prefix": "sadewa_backup_" if cleanup_db_retention else "",
        }

        response = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=300,
            allow_redirects=True,
        )

        if response.status_code == 200:
            try:
                res_data = response.json()
                if res_data.get("status") == "success":
                    file_id = res_data.get("file_id", "Uploaded")
                    file_url = res_data.get("file_url", f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
                    replaced = res_data.get("replaced_count", 0)
                    cleaned = res_data.get("cleaned_old_count", 0)
                    extra = []
                    if replaced:
                        extra.append(f"overwrite {replaced} file lama")
                    if cleaned:
                        extra.append(f"hapus {cleaned} backup > {GDRIVE_RETENTION_DAYS} hari")
                    extra_str = f" ({', '.join(extra)})" if extra else ""
                    logger.info(f"[SUKSES] File berhasil diunggah via Webhook ke Google Drive! ID: {file_id}{extra_str}")
                    return {
                        "id": file_id,
                        "webViewLink": file_url,
                        "webhook_v2": bool(res_data.get("overwrite_supported", False)),
                    }
                logger.error(f"Gagal upload via Webhook: {res_data.get('message', res_data)}")
                return None
            except Exception:
                snippet = (response.text or "")[:300].strip()
                lower_body = snippet.lower()
                if any(marker in lower_body for marker in ("<html", "<!doctype", "exception", "error", "accounts.google.com")):
                    logger.error(f"Webhook mengembalikan halaman error/HTML (bukan JSON sukses): {snippet}")
                    return None
                logger.error(f"Webhook mengembalikan respon non-JSON tak dikenal: {snippet}")
                return None
        else:
            logger.error(f"Webhook Google Apps Script mengembalikan status HTTP {response.status_code}")
            return None
    except Exception as e:
        logger.error(f"Error saat mengunggah via Webhook: {e}")
        return None


def cleanup_gdrive_obsolete_files(delete_filenames=None, retention_days=None):
    """
    Membersihkan file backup lama di Google Drive:
      - delete_filenames: daftar nama file media lama yang sudah digantikan setelah kompaksi mingguan
      - retention_days: menghapus sadewa_backup_* yang lebih tua dari N hari (default 7 hari)
    Bekerja di Apps Script Webhook v2, Google Drive Desktop Local Sync, maupun Google Drive API.
    """
    delete_filenames = [f for f in (delete_filenames or []) if f]
    if not delete_filenames and not retention_days:
        return

    # 1. Google Apps Script Webhook v2
    if GDRIVE_WEBHOOK_URL:
        try:
            import requests

            payload = {
                "action": "cleanup",
                "folder_id": GDRIVE_FOLDER_ID,
                "delete_filenames": delete_filenames,
                "retention_days": retention_days or 0,
                "cleanup_prefix": "sadewa_backup_" if retention_days else "",
            }
            res = requests.post(
                GDRIVE_WEBHOOK_URL,
                json=payload,
                headers={"Content-Type": "application/json"},
                timeout=120,
                allow_redirects=True,
            )
            if res.status_code == 200:
                try:
                    data = res.json()
                    if data.get("status") == "success":
                        logger.info(
                            f"[CLEANUP DRIVE] Berhasil membersihkan {data.get('deleted_count', 0)} file lama di Google Drive via Webhook."
                        )
                        return
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"Cleanup Google Drive via Webhook dilewati: {e}")

    # 2. Google Drive Desktop Local Sync
    if GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
        sync_dir = Path(GDRIVE_LOCAL_SYNC_PATH)
        for fname in delete_filenames:
            fpath = sync_dir / fname
            if fpath.exists():
                try:
                    fpath.unlink()
                    logger.info(f"[CLEANUP DRIVE DESKTOP] Menghapus file tergantikan: {fname}")
                except Exception as e:
                    logger.warning(f"Gagal menghapus {fname} di Drive Desktop: {e}")
        if retention_days:
            cutoff = datetime.datetime.now() - datetime.timedelta(days=retention_days)
            for zf in sync_dir.glob("sadewa_backup_*.zip"):
                if datetime.datetime.fromtimestamp(zf.stat().st_mtime) < cutoff:
                    try:
                        zf.unlink()
                        logger.info(f"[CLEANUP DRIVE DESKTOP] Menghapus backup lama (> {retention_days} hari): {zf.name}")
                    except Exception:
                        pass

    # 3. Google Drive API Resmi
    if SERVICE_ACCOUNT_FILE.exists() or TOKEN_FILE.exists() or CREDENTIALS_FILE.exists():
        service = get_gdrive_service()
        if service:
            for fname in delete_filenames:
                try:
                    escaped = fname.replace("'", "\\'")
                    q = f"'{GDRIVE_FOLDER_ID}' in parents and name = '{escaped}' and trashed = false"
                    res = service.files().list(q=q, fields="files(id, name)", pageSize=10).execute()
                    for f in res.get("files", []):
                        service.files().delete(fileId=f["id"]).execute()
                        logger.info(f"[CLEANUP DRIVE API] Menghapus arsip media tergantikan: {f['name']}")
                except Exception as e:
                    logger.warning(f"Gagal menghapus {fname} via Drive API: {e}")
            if retention_days:
                cleanup_gdrive_backups(service)


def upload_via_gdrive_cli(zip_path):
    """Mengunggah file backup menggunakan CLI 'gdrive' bawaan plugin Google Drive."""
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
        logger.warning(f"gdrive CLI belum terotentikasi atau gagal: {res.stderr.strip() or res.stdout.strip()}")
        return None
    except Exception as e:
        logger.warning(f"Error gdrive CLI: {e}")
        return None


def upload_via_local_sync(local_sync_path, zip_path):
    """Menyalin (menimpa jika nama sama) file backup ke folder sinkronisasi Google Drive for Desktop."""
    target_dir = Path(local_sync_path)
    if not target_dir.exists():
        logger.warning(f"Direktori Google Drive Desktop '{local_sync_path}' tidak ditemukan!")
        return None

    dest_file = target_dir / zip_path.name
    logger.info(f"Menyalin (overwrite) file backup ke folder Google Drive Desktop: {dest_file}...")
    try:
        shutil.copy2(zip_path, dest_file)
        logger.info("[SUKSES] File backup berhasil disalin ke Google Drive Desktop!")
        return {"id": "local_sync", "webViewLink": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}"}
    except Exception as e:
        logger.error(f"Gagal menyalin ke Google Drive Desktop: {e}")
        return None


def cleanup_gdrive_backups(service):
    """
    Menjaga batas penyimpanan backup DB ('sadewa_backup_') di Google Drive:
      - Hapus yang lebih tua dari GDRIVE_RETENTION_DAYS (default 7 hari / 1 minggu)
      - Serta jaga maksimal GDRIVE_RETENTION_COUNT (default 14 file = 7 hari x 2/hari)
    PENTING: Arsip media aktif ('sadewa_media_') TIDAK ikut terhapus di sini.
    """
    logger.info(
        f"Memeriksa retensi file backup DB di Google Drive "
        f"(batas: {GDRIVE_RETENTION_DAYS} hari / maks {GDRIVE_RETENTION_COUNT} file)..."
    )
    try:
        query = f"'{GDRIVE_FOLDER_ID}' in parents and name contains 'sadewa_backup_' and trashed = false"
        results = service.files().list(
            q=query,
            fields="files(id, name, createdTime, modifiedTime)",
            orderBy="modifiedTime desc",
            pageSize=100,
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
        ).execute()
        files = results.get("files", [])
<<<<<<< HEAD
        if len(files) > GDRIVE_RETENTION_COUNT:
            for f in files[GDRIVE_RETENTION_COUNT:]:
                try:
                    service.files().delete(fileId=f["id"]).execute()
                except Exception:
                    pass
=======
        logger.info(f"Total file backup DB di folder Google Drive saat ini: {len(files)}")
        cutoff_utc = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=GDRIVE_RETENTION_DAYS)

        deleted_ids = set()
        for idx, f in enumerate(files):
            should_delete = idx >= GDRIVE_RETENTION_COUNT
            if not should_delete:
                ts_str = f.get("modifiedTime") or f.get("createdTime")
                if ts_str:
                    try:
                        f_dt = datetime.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                        if f_dt < cutoff_utc:
                            should_delete = True
                    except Exception:
                        pass
            if should_delete and f["id"] not in deleted_ids:
                try:
                    service.files().delete(fileId=f["id"]).execute()
                    deleted_ids.add(f["id"])
                    logger.info(f"Berhasil menghapus backup DB lama dari Drive: {f['name']} (ID: {f['id']})")
                except Exception as e:
                    logger.warning(f"Gagal menghapus file {f['name']} dari Drive: {e}")
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    except Exception as e:
        logger.warning(f"Gagal memeriksa retensi file di Google Drive: {e}")


<<<<<<< HEAD
# =============================================================================
# PEMINDAIAN & PENGUNDUHAN FILE DARI GOOGLE DRIVE (RECALL / RESTORE)
# =============================================================================

def parse_embedded_folder_html(html_text):
    """
    Mem-parsing daftar file dari halaman Google Drive `embeddedfolderview`.
    Mengembalikan list dict: [{'id', 'name', 'modified_label', 'kind'}]
    """
    pattern = re.compile(
        r'id="entry-([a-zA-Z0-9_-]+)".*?flip-entry-title">([^<]+)</div>.*?flip-entry-last-modified"><div>([^<]*)</div>',
        re.S,
    )
    items = []
    seen = set()
    for fid, raw_name, raw_mod in pattern.findall(html_text or ""):
        if fid in seen:
            continue
        seen.add(fid)
        name = html_module.unescape(raw_name).strip()
        mod = html_module.unescape(raw_mod).strip()
        items.append({
            "id": fid,
            "name": name,
            "modified_label": mod,
            "source": "gdrive_public",
            "url": f"https://drive.google.com/file/d/{fid}/view",
        })
    return items


def list_gdrive_folder_files(folder_id=None, service=None):
    """
    Mengambil daftar seluruh file di folder Google Drive target melalui jalur terbaik:
    1. Google Drive API resmi (jika Service Account / OAuth tersedia)
    2. Google Drive embeddedfolderview (otomatis tanpa perlu kredensial tambahan pada folder shared)
    3. Google Drive Desktop Local Sync (jika dikonfigurasi)
    """
    fid = folder_id or GDRIVE_FOLDER_ID
    files = []

    # Jalur 1: Drive API resmi
    svc = service or get_gdrive_service(allow_interactive_oauth=False)
    if svc:
        try:
            page_token = None
            while True:
                res = svc.files().list(
                    q=f"'{fid}' in parents and trashed = false",
                    fields="nextPageToken, files(id, name, modifiedTime, size)",
                    orderBy="modifiedTime desc",
                    pageSize=200,
                    pageToken=page_token,
                ).execute()
                for f in res.get("files", []):
                    files.append({
                        "id": f["id"],
                        "name": f["name"],
                        "modified_time": f.get("modifiedTime", ""),
                        "modified_label": (f.get("modifiedTime", "") or "")[:19].replace("T", " "),
                        "size_bytes": int(f.get("size") or 0),
                        "source": "gdrive_api",
                        "url": f"https://drive.google.com/file/d/{f['id']}/view",
                    })
                page_token = res.get("nextPageToken")
                if not page_token:
                    break
            if files:
                return files
        except Exception as e:
            logger.warning(f"Gagal listing via Drive API, beralih ke pemindaian langsung folder: {e}")

    # Jalur 2: Akses langsung Google Drive embeddedfolderview
    try:
        import requests

        url = f"https://drive.google.com/embeddedfolderview?id={fid}#list"
        res = requests.get(
            url,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SADEWA-Recall/2.0"},
            timeout=30,
        )
        if res.status_code == 200:
            files = parse_embedded_folder_html(res.text)
            if files:
                return files
    except Exception as e:
        logger.warning(f"Gagal memindai folder Google Drive langsung: {e}")

    # Jalur 3: Google Drive Desktop Local Sync
    if GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
        sync_dir = Path(GDRIVE_LOCAL_SYNC_PATH)
        for p in sorted(sync_dir.glob("sadewa_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True):
            dt_str = datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
            files.append({
                "id": f"local::{p.name}",
                "name": p.name,
                "modified_label": dt_str,
                "size_bytes": p.stat().st_size,
                "source": "local_sync",
                "local_path": str(p),
                "url": "",
            })

    return files


def download_gdrive_file(file_id, dest_path, service=None, local_sync_name=None, retries=3):
    """
    Mengunduh satu file dari Google Drive ke `dest_path` secara andal.
    Mendukung: Drive API, Local Sync, dan direct HTTPS (`drive.usercontent.google.com` + `drive.google.com/uc`)
    termasuk penanganan otomatis halaman konfirmasi virus-scan Google Drive untuk file berukuran besar.
    """
    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    # Cek Local Sync terlebih dahulu jika file lokal
    if str(file_id).startswith("local::"):
        fname = str(file_id).split("local::", 1)[1]
        src = Path(GDRIVE_LOCAL_SYNC_PATH) / fname
        if src.exists():
            shutil.copy2(src, dest_path)
            return True
        return False

    if local_sync_name and GDRIVE_LOCAL_SYNC_PATH:
        candidate = Path(GDRIVE_LOCAL_SYNC_PATH) / local_sync_name
        if candidate.exists():
            shutil.copy2(candidate, dest_path)
            return True

    # Jalur 1: Drive API resmi
    svc = service or get_gdrive_service(allow_interactive_oauth=False)
    if svc:
        try:
            from googleapiclient.http import MediaIoBaseDownload

            req = svc.files().get_media(fileId=file_id)
            with open(dest_path, "wb") as fh:
                downloader = MediaIoBaseDownload(fh, req)
                done = False
                while not done:
                    _, done = downloader.next_chunk()
            if dest_path.exists() and dest_path.stat().st_size > 0:
                return True
        except Exception as e:
            logger.warning(f"Unduh via Drive API gagal untuk {file_id}, beralih ke unduh langsung HTTPS: {e}")

    # Jalur 2: Direct HTTPS download (bekerja otomatis tanpa kredensial untuk folder shared)
    import requests

    session = requests.Session()
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SADEWA-Recall/2.0"}
    candidate_urls = [
        f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t",
        f"https://drive.google.com/uc?export=download&confirm=t&id={file_id}",
    ]

    for attempt in range(1, retries + 1):
        for url in candidate_urls:
            try:
                with session.get(url, headers=headers, stream=True, timeout=180, allow_redirects=True) as r:
                    if r.status_code != 200:
                        continue
                    ct = (r.headers.get("Content-Type") or "").lower()
                    if "text/html" in ct:
                        # Tangani halaman konfirmasi virus-scan Google Drive (jika ada form download)
                        html_body = r.text
                        confirm_match = re.search(r'name="confirm"\s+value="([^"]+)"', html_body)
                        uuid_match = re.search(r'name="uuid"\s+value="([^"]+)"', html_body)
                        if confirm_match:
                            params = {
                                "id": file_id,
                                "export": "download",
                                "confirm": confirm_match.group(1),
                            }
                            if uuid_match:
                                params["uuid"] = uuid_match.group(1)
                            with session.get(
                                "https://drive.usercontent.google.com/download",
                                params=params,
                                headers=headers,
                                stream=True,
                                timeout=180,
                            ) as r2:
                                if r2.status_code == 200 and "text/html" not in (r2.headers.get("Content-Type") or "").lower():
                                    tmp_file = dest_path.with_suffix(dest_path.suffix + ".part")
                                    with open(tmp_file, "wb") as fout:
                                        for chunk in r2.iter_content(chunk_size=262144):
                                            if chunk:
                                                fout.write(chunk)
                                    tmp_file.replace(dest_path)
                                    if dest_path.stat().st_size > 0:
                                        return True
                        continue

                    tmp_file = dest_path.with_suffix(dest_path.suffix + ".part")
                    with open(tmp_file, "wb") as fout:
                        for chunk in r.iter_content(chunk_size=262144):
                            if chunk:
                                fout.write(chunk)
                    tmp_file.replace(dest_path)
                    if dest_path.exists() and dest_path.stat().st_size > 0:
                        return True
            except Exception as e:
                logger.warning(f"Percobaan unduh {attempt}/{retries} gagal untuk {file_id}: {e}")
        if attempt < retries:
            time.sleep(2 * attempt)

    return False


def _extract_backup_zip_info(zip_path):
    """Membaca metadata.json, daftar file SQL, dan media_manifest.json dari satu arsip backup ZIP."""
    info = {
        "valid_zip": False,
        "timestamp": "",
        "hostname": "",
        "sql_files": [],
        "has_sqlite": False,
        "has_media_manifest": False,
        "has_inline_media": False,
        "media_summary": {},
        "media_manifest": None,
        "metadata": {},
    }
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            info["valid_zip"] = True
            info["sql_files"] = [n for n in names if n.lower().endswith(".sql")]
            info["has_sqlite"] = "db.sqlite3" in names
            info["has_inline_media"] = any(n.startswith("media/") and not n.endswith("/") for n in names)

            if "metadata.json" in names:
                try:
                    meta = json.loads(zf.read("metadata.json").decode("utf-8", errors="ignore"))
                    info["metadata"] = meta
                    info["timestamp"] = meta.get("timestamp", "")
                    info["hostname"] = meta.get("hostname", "")
                    if isinstance(meta.get("media_backup"), dict):
                        info["media_summary"] = meta["media_backup"]
                except Exception:
                    pass

            if "media_manifest.json" in names:
                try:
                    manifest = json.loads(zf.read("media_manifest.json").decode("utf-8", errors="ignore"))
                    info["has_media_manifest"] = True
                    info["media_manifest"] = manifest
                    if isinstance(manifest.get("summary"), dict):
                        info["media_summary"] = manifest["summary"]
                except Exception:
                    pass
    except Exception:
        pass
    return info


def _parse_filename_sort_key(filename):
    """Kunci pengurutan fallback berdasarkan timestamp di nama file jika metadata tidak ada."""
    m = re.search(r"(\d{8}_\d{6})", filename or "")
    if m:
        return m.group(1)
    return filename or ""


def inspect_gdrive_catalog(include_deep_metadata=True, max_inspect=8):
    """
    Memindai folder Google Drive dan mengelompokkan:
    - db_backups: daftar file sadewa_backup_*.zip (diperkaya metadata.json & info PDF/Foto)
    - media_full_archives: daftar file sadewa_media_*_full_part*_of_*.zip
    - media_delta_archives: daftar file sadewa_media_delta_*.zip
    """
    all_files = list_gdrive_folder_files()
    db_backups = []
    media_full = []
    media_delta = []

    for f in all_files:
        name = f["name"]
        low = name.lower()
        if not low.endswith(".zip"):
            continue
        if low.startswith("sadewa_backup_"):
            db_backups.append(dict(f))
        elif low.startswith("sadewa_media_") and "_full_part" in low:
            # Parse batch timestamp & nomor part
            m_part = re.search(r"sadewa_media_(.+?)_full_part(\d+)_of_(\d+)\.zip$", name, re.I)
            item = dict(f)
            item["batch"] = m_part.group(1) if m_part else ""
            item["part"] = int(m_part.group(2)) if m_part else 0
            item["total_parts"] = int(m_part.group(3)) if m_part else 0
            media_full.append(item)
        elif low.startswith("sadewa_media_"):
            media_delta.append(dict(f))

    # Urutkan kandidat backup DB agar yang terbaru diperiksa lebih dulu
    # Prioritaskan file yang dimodifikasi hari ini (format waktu "9:00 pm" / ISO terbaru) dan nama timestamp terbaru
    def _prelim_rank(item):
        mod = (item.get("modified_label") or "").lower()
        is_time_today = 1 if (":" in mod and ("am" in mod or "pm" in mod)) else 0
        is_weekly_slot = 1 if re.match(r"sadewa_backup_\d{2}_", item["name"]) else 0
        return (is_time_today, _parse_filename_sort_key(item["name"]), is_weekly_slot)

    db_backups.sort(key=_prelim_rank, reverse=True)

    # Perkaya kandidat teratas dengan membaca metadata.json & media_manifest.json (cache berdasarkan file_id)
    if include_deep_metadata and db_backups:
        # Pastikan slot mingguan terbaru (seperti sadewa_backup_01_Senin_1200.zip) ikut diinspeksi
        candidates = list(db_backups[:max_inspect])
        for item in db_backups[max_inspect:]:
            if re.match(r"sadewa_backup_\d{2}_", item["name"]) and len(candidates) < max_inspect + 4:
                candidates.append(item)

        for item in candidates:
            cache_zip = RECALL_CACHE_DIR / f"meta_{item['id']}.zip"
            if not cache_zip.exists() or cache_zip.stat().st_size == 0:
                download_gdrive_file(item["id"], cache_zip, local_sync_name=item["name"], retries=2)
            if cache_zip.exists() and cache_zip.stat().st_size > 0:
                zinfo = _extract_backup_zip_info(cache_zip)
                item["timestamp"] = zinfo["timestamp"]
                item["hostname"] = zinfo["hostname"]
                item["has_media_manifest"] = zinfo["has_media_manifest"]
                item["has_inline_media"] = zinfo["has_inline_media"]
                item["media_summary"] = zinfo["media_summary"]
                item["sql_files"] = zinfo["sql_files"]
                item["size_kb"] = round(cache_zip.stat().st_size / 1024, 1)

        # Urutkan ulang berdasarkan ISO timestamp asli dari metadata.json
        db_backups.sort(
            key=lambda x: (x.get("timestamp") or "", _parse_filename_sort_key(x["name"])),
            reverse=True,
        )

    # Urutkan media full berdasarkan batch terbaru & part ascending
    media_full.sort(key=lambda x: (x.get("batch", ""), -x.get("part", 0)), reverse=True)
    # Rapikan part ascending untuk batch yang sama
    if media_full:
        latest_batch = media_full[0].get("batch", "")
        media_full_latest = sorted(
            [m for m in media_full if m.get("batch", "") == latest_batch],
            key=lambda x: x.get("part", 0),
        )
    else:
        media_full_latest = []

    media_delta.sort(key=lambda x: _parse_filename_sort_key(x["name"]))

    return {
        "folder_id": GDRIVE_FOLDER_ID,
        "folder_url": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}",
        "db_backups": db_backups,
        "media_full_archives": media_full_latest,
        "media_all_full_archives": media_full,
        "media_delta_archives": media_delta,
    }


def _safe_extract_media_zip(zip_path, target_media_dir, manifest_files=None):
    """
    Mengekstrak seluruh file PDF, foto/gambar, dan dokumen dari arsip media ZIP ke `target_media_dir`.
    - Mencegah Zip Slip path traversal
    - Mendukung struktur arcname `media/folder/file.jpg` maupun `folder/file.jpg`
    - Melewati file yang sudah ada di lokal dengan ukuran & SHA-256 identik (hemat waktu & disk I/O)
    """
    target_media_dir = Path(target_media_dir).resolve()
    target_media_dir.mkdir(parents=True, exist_ok=True)
    manifest_files = manifest_files or {}

    counts = {
        "extracted": 0,
        "skipped_identical": 0,
        "pdf_extracted": 0,
        "image_extracted": 0,
        "other_extracted": 0,
        "errors": 0,
    }

    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            raw_name = member.filename.replace("\\", "/").lstrip("/")
            if not raw_name or raw_name.endswith(".json") and "/" not in raw_name:
                # Lewati file metadata root seperti media_chunk_info.json / metadata.json / media_manifest.json
                continue
            if raw_name.lower().endswith(".sql") and "/" not in raw_name:
                continue
            if raw_name == "db.sqlite3":
                continue

            if raw_name.startswith("media/"):
                rel_path = raw_name[len("media/"):]
            else:
                rel_path = raw_name

            if not rel_path or rel_path.startswith("..") or "/../" in f"/{rel_path}/":
                continue

            dest_file = (target_media_dir / rel_path).resolve()
            try:
                dest_file.relative_to(target_media_dir)
            except ValueError:
                continue

            # Cek apakah file sudah identik secara lokal
            m_entry = manifest_files.get(rel_path)
            if dest_file.exists() and dest_file.stat().st_size == member.file_size:
                if m_entry and m_entry.get("sha256"):
                    try:
                        if compute_sha256(dest_file) == m_entry["sha256"]:
                            counts["skipped_identical"] += 1
                            continue
                    except Exception:
                        pass
                else:
                    # Bandingkan CRC32 dari zip info secara cepat tanpa baca seluruh archive
                    try:
                        import zlib

                        crc = 0
                        with open(dest_file, "rb") as f_chk:
                            for blk in iter(lambda: f_chk.read(65536), b""):
                                crc = zlib.crc32(blk, crc)
                        if (crc & 0xFFFFFFFF) == member.CRC:
                            counts["skipped_identical"] += 1
                            continue
                    except Exception:
                        pass

            try:
                dest_file.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, open(dest_file, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=262144)

                # Pulihkan timestamp modifikasi asli jika tersedia di manifest
                if m_entry and m_entry.get("mtime_ns"):
                    try:
                        ns = int(m_entry["mtime_ns"])
                        os.utime(dest_file, ns=(ns, ns))
                    except Exception:
                        pass

                counts["extracted"] += 1
                cat = classify_media_file(rel_path)
                if cat == "pdf":
                    counts["pdf_extracted"] += 1
                elif cat == "image":
                    counts["image_extracted"] += 1
                else:
                    counts["other_extracted"] += 1
            except Exception as e:
                counts["errors"] += 1
                logger.warning(f"Gagal mengekstrak {rel_path}: {e}")

    return counts


def _archive_already_satisfied_locally(archive_name, manifest_files, target_media_dir):
    """
    Mengecek apakah SELURUH file yang tercatat di `archive_name` sudah ada di lokal
    dengan ukuran & SHA-256 yang sama persis, sehingga chunk ZIP tidak perlu diunduh ulang.
    """
    if not manifest_files:
        return False
    arch_entries = [
        (rel, meta) for rel, meta in manifest_files.items() if meta.get("archive_name") == archive_name
    ]
    if not arch_entries:
        return False

    root = Path(target_media_dir)
    for rel, meta in arch_entries:
        local_f = root / rel
        if not local_f.exists():
            return False
        if local_f.stat().st_size != meta.get("size"):
            return False
        if meta.get("sha256"):
            try:
                if compute_sha256(local_f) != meta["sha256"]:
                    return False
            except Exception:
                return False
    return True


def restore_from_gdrive(
    file_id=None,
    backup_name=None,
    include_db=True,
    include_media=True,
    prefer_complete=False,
    create_safety_backup=True,
    run_migrations=True,
    target_media_dir=None,
):
    """
    Recall / Restore otomatis & lengkap dari Google Drive:
    1. Mengunduh arsip backup database terbaru (atau yang dipilih via file_id / backup_name)
    2. Membuat safety backup database lokal sebelum menimpa database
    3. Memulihkan MariaDB (`sadewa_db`) / SQLite + menjalankan migrasi Django
    4. Mengunduh & mengekstrak seluruh file media (PDF, Foto/Gambar, Dokumen) dari:
       - inline `media/` jika ada di dalam backup ZIP,
       - seluruh arsip di `media_manifest.json` (chunk full_part01..N + delta),
       - atau fallback otomatis dari daftar arsip `sadewa_media_*` di folder Google Drive
         apabila arsip database terpilih belum menyertakan `media_manifest.json`!
    """
    media_root = Path(target_media_dir) if target_media_dir else MEDIA_DIR
    media_root.mkdir(parents=True, exist_ok=True)

    update_job_status(
        job_type="restore",
        status="running",
        progress=5,
        step="Memindai Folder Google Drive",
        message="Menghubungi folder Google Drive SADEWA untuk mencari backup database & media terbaru...",
        details={"folder_id": GDRIVE_FOLDER_ID},
        append_log=f"Memulai proses Recall / Restore otomatis dari Google Drive (Folder: {GDRIVE_FOLDER_ID})",
    )

    logger.info("=" * 65)
    logger.info("   MEMULAI RECALL / RESTORE LENGKAP DARI GOOGLE DRIVE")
    logger.info(f"   Folder Drive: https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
    logger.info("=" * 65)

    service = get_gdrive_service(allow_interactive_oauth=False)
    catalog = inspect_gdrive_catalog(include_deep_metadata=True)
    db_backups = catalog["db_backups"]

    if not db_backups and not file_id:
        msg = "Tidak ditemukan file backup sadewa_backup_*.zip di folder Google Drive."
        logger.error(msg)
        update_job_status(status="error", progress=100, step="Gagal", message=msg, append_log=msg)
        return {"success": False, "error": msg}

    # Pilih target backup DB
    selected_backup = None
    if file_id:
        selected_backup = next((b for b in db_backups if b["id"] == file_id), None)
        if not selected_backup:
            selected_backup = {"id": file_id, "name": backup_name or f"backup_{file_id}.zip"}
    elif backup_name:
        selected_backup = next((b for b in db_backups if b["name"].lower() == backup_name.lower()), None)
        if not selected_backup:
            msg = f"File backup '{backup_name}' tidak ditemukan di Google Drive."
            logger.error(msg)
            update_job_status(status="error", progress=100, step="Gagal", message=msg, append_log=msg)
            return {"success": False, "error": msg}
    else:
        if prefer_complete:
            complete_list = [b for b in db_backups if b.get("has_media_manifest") or b.get("has_inline_media")]
            selected_backup = complete_list[0] if complete_list else db_backups[0]
        else:
            selected_backup = db_backups[0]

    logger.info(
        f"Backup terpilih: {selected_backup['name']} (ID: {selected_backup['id']}, "
        f"Timestamp: {selected_backup.get('timestamp') or selected_backup.get('modified_label', '-')})"
    )
    update_job_status(
        progress=15,
        step="Mengunduh Arsip Database",
        message=f"Mengunduh arsip backup {selected_backup['name']}...",
        append_log=f"Backup terpilih: {selected_backup['name']} ({selected_backup.get('timestamp') or '-'})",
    )

    # Unduh arsip backup utama
    db_zip_path = RECALL_CACHE_DIR / f"selected_{selected_backup['id']}.zip"
    if not db_zip_path.exists() or db_zip_path.stat().st_size == 0:
        ok_dl = download_gdrive_file(
            selected_backup["id"], db_zip_path, service=service, local_sync_name=selected_backup["name"]
        )
        if not ok_dl:
            msg = f"Gagal mengunduh file backup {selected_backup['name']} dari Google Drive."
            logger.error(msg)
            update_job_status(status="error", progress=100, step="Gagal", message=msg, append_log=msg)
            return {"success": False, "error": msg}

    zinfo = _extract_backup_zip_info(db_zip_path)
    if not zinfo["valid_zip"]:
        msg = f"File yang diunduh ({selected_backup['name']}) bukan arsip ZIP yang valid."
        logger.error(msg)
        update_job_status(status="error", progress=100, step="Gagal", message=msg, append_log=msg)
        return {"success": False, "error": msg}

    result_summary = {
        "success": True,
        "backup_filename": selected_backup["name"],
        "backup_file_id": selected_backup["id"],
        "backup_timestamp": zinfo.get("timestamp") or selected_backup.get("modified_label", ""),
        "db_restored": False,
        "safety_backup_path": "",
        "media_restored": False,
        "media_archives_processed": 0,
        "media_archives_skipped_cached": 0,
        "media_extracted_files": 0,
        "media_pdf_extracted": 0,
        "media_image_extracted": 0,
        "media_other_extracted": 0,
        "media_skipped_identical": 0,
        "media_errors": 0,
        "migrations_ok": False,
    }

    # =========================================================================
    # TAHAP 1: RESTORE DATABASE (MARIADB / SQLITE)
    # =========================================================================
    if include_db:
        if create_safety_backup:
            dump_exe = find_mysqldump()
            if dump_exe and not USE_SQLITE:
                safety_name = f"pre_restore_safety_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.sql"
                safety_path = BACKUP_DIR / safety_name
                update_job_status(
                    progress=22,
                    step="Membuat Safety Backup Lokal",
                    append_log=f"Membuat cadangan pengaman database lokal: {safety_name}...",
                )
                if export_mariadb(dump_exe, safety_path):
                    result_summary["safety_backup_path"] = str(safety_path)

        update_job_status(
            progress=30,
            step="Memulihkan Database",
            message="Mengimpor struktur & data database dari arsip Google Drive...",
            append_log="Mengekstrak & mengimpor database SQL ke MariaDB...",
        )

        with tempfile.TemporaryDirectory(prefix="sadewa_restore_db_") as tmpdir:
            tmp_dir = Path(tmpdir)
            with zipfile.ZipFile(db_zip_path, "r") as zf:
                if not USE_SQLITE and zinfo["sql_files"]:
                    sql_member = zinfo["sql_files"][0]
                    zf.extract(sql_member, tmp_dir)
                    extracted_sql = tmp_dir / sql_member
                    ok_sql = import_mariadb_sql(extracted_sql)
                    if not ok_sql:
                        msg = "Gagal mengimpor file SQL ke database MariaDB."
                        update_job_status(status="error", progress=100, step="Gagal", message=msg, append_log=msg)
                        result_summary["success"] = False
                        result_summary["error"] = msg
                        return result_summary
                    result_summary["db_restored"] = True
                    update_job_status(
                        progress=42,
                        append_log=f"Database MariaDB '{DB_NAME}' berhasil dipulihkan dari {sql_member}!",
                    )
                elif zinfo["has_sqlite"]:
                    sqlite_dest = BASE_DIR / "db.sqlite3"
                    if sqlite_dest.exists():
                        shutil.copy2(
                            sqlite_dest,
                            BACKUP_DIR / f"pre_restore_sqlite_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite3",
                        )
                    zf.extract("db.sqlite3", tmp_dir)
                    shutil.copy2(tmp_dir / "db.sqlite3", sqlite_dest)
                    result_summary["db_restored"] = True
                    update_job_status(progress=42, append_log="Database SQLite (db.sqlite3) berhasil dipulihkan!")
                else:
                    logger.warning("Tidak ditemukan file .sql atau db.sqlite3 di dalam arsip backup.")

        if result_summary["db_restored"] and run_migrations:
            update_job_status(
                progress=48,
                step="Sinkronisasi Migrasi Django",
                append_log="Menjalankan migrasi database Django agar seluruh tabel tetap terbaru...",
            )
            result_summary["migrations_ok"] = run_django_migrations()

    # =========================================================================
    # TAHAP 2: RESTORE SELURUH MEDIA (PDF, FOTO/GAMBAR, DOKUMEN)
    # =========================================================================
    if include_media:
        update_job_status(
            progress=52,
            step="Memulihkan Media (PDF & Foto)",
            message="Mengumpulkan daftar arsip PDF & foto/gambar dari Google Drive...",
            append_log="Memulai pemulihan file media (PDF, Foto/Gambar, Dokumen)...",
        )

        # 2A. Jika arsip DB menyertakan media inline (media/...)
        if zinfo["has_inline_media"]:
            c_inline = _safe_extract_media_zip(db_zip_path, media_root)
            result_summary["media_extracted_files"] += c_inline["extracted"]
            result_summary["media_pdf_extracted"] += c_inline["pdf_extracted"]
            result_summary["media_image_extracted"] += c_inline["image_extracted"]
            result_summary["media_other_extracted"] += c_inline["other_extracted"]
            result_summary["media_skipped_identical"] += c_inline["skipped_identical"]
            result_summary["media_errors"] += c_inline["errors"]

        # 2B. Tentukan manifest media terbaik:
        #     Prioritas 1: media_manifest.json dari backup terpilih
        #     Prioritas 2: media_manifest.json dari backup terbaru di Drive yang memilikinya
        manifest = zinfo.get("media_manifest")
        if not manifest:
            for cand in db_backups:
                if cand.get("has_media_manifest"):
                    c_zip = RECALL_CACHE_DIR / f"meta_{cand['id']}.zip"
                    if not c_zip.exists():
                        download_gdrive_file(cand["id"], c_zip, service=service, local_sync_name=cand["name"])
                    if c_zip.exists():
                        c_info = _extract_backup_zip_info(c_zip)
                        if c_info.get("media_manifest"):
                            manifest = c_info["media_manifest"]
                            logger.info(f"Menggunakan media_manifest.json terlengkap dari: {cand['name']}")
                            update_job_status(
                                append_log=f"Menemukan indeks media lengkap ({cand['name']}) berisi "
                                f"{manifest.get('summary', {}).get('total_files', 0)} file (PDF & Foto)."
                            )
                            break

        # Susun daftar arsip media yang akan dipulihkan secara berurutan (full part 01..N, lalu delta)
        archives_to_restore = []
        seen_arch_ids = set()
        manifest_files = (manifest or {}).get("files", {}) if isinstance(manifest, dict) else {}

        if manifest and isinstance(manifest.get("archives"), list):
            full_list = [a for a in manifest["archives"] if a.get("mode") == "full"]
            full_list.sort(key=lambda a: int(a.get("part") or 0))
            delta_list = [a for a in manifest["archives"] if a.get("mode") != "full"]
            delta_list.sort(key=lambda a: a.get("uploaded_at") or a.get("filename") or "")
            for arch in full_list + delta_list:
                gid = arch.get("gdrive_file_id")
                fname = arch.get("filename", "")
                if gid and gid not in seen_arch_ids:
                    seen_arch_ids.add(gid)
                    archives_to_restore.append({"id": gid, "name": fname, "mode": arch.get("mode", "full")})

        # Gabungkan arsip media yang ada di folder Drive (jika ada delta lebih baru di luar manifest, atau jika tidak ada manifest)
        for arch in catalog.get("media_full_archives", []):
            if not manifest and arch["id"] not in seen_arch_ids:
                seen_arch_ids.add(arch["id"])
                archives_to_restore.append({"id": arch["id"], "name": arch["name"], "mode": "full"})
        for arch in catalog.get("media_delta_archives", []):
            if arch["id"] not in seen_arch_ids:
                seen_arch_ids.add(arch["id"])
                archives_to_restore.append({"id": arch["id"], "name": arch["name"], "mode": "incremental"})

        total_arch = len(archives_to_restore)
        logger.info(f"Total paket arsip media (PDF & Foto) yang akan disinkronkan: {total_arch} paket.")
        update_job_status(
            append_log=f"Menyinkronkan {total_arch} paket arsip media (PDF & Foto) dari Google Drive..."
        )

        for idx, arch in enumerate(archives_to_restore, 1):
            arch_name = arch["name"]
            arch_id = arch["id"]
            pct = 52 + int((idx / max(total_arch, 1)) * 42)

            # Optimasi: jika seluruh file di chunk ini sudah ada lokal dengan SHA-256 identik, lewati unduh!
            if _archive_already_satisfied_locally(arch_name, manifest_files, media_root):
                result_summary["media_archives_skipped_cached"] += 1
                arch_file_cnt = sum(1 for m in manifest_files.values() if m.get("archive_name") == arch_name)
                result_summary["media_skipped_identical"] += arch_file_cnt
                logger.info(f"[{idx}/{total_arch}] Lewati unduh {arch_name} ({arch_file_cnt} file sudah identik di lokal).")
                update_job_status(
                    progress=pct,
                    step=f"Memulihkan Media ({idx}/{total_arch})",
                    append_log=f"[{idx}/{total_arch}] {arch_name}: {arch_file_cnt} file sudah lengkap & identik di lokal.",
                )
                continue

            logger.info(f"[{idx}/{total_arch}] Mengunduh & mengekstrak {arch_name} (ID: {arch_id})...")
            update_job_status(
                progress=pct,
                step=f"Mengunduh Media ({idx}/{total_arch})",
                message=f"Mengunduh & mengekstrak {arch_name}...",
                append_log=f"[{idx}/{total_arch}] Mengunduh {arch_name}...",
            )

            tmp_arch_path = RECALL_CACHE_DIR / f"media_{arch_id}.zip"
            dl_ok = download_gdrive_file(arch_id, tmp_arch_path, service=service, local_sync_name=arch_name)
            if not dl_ok:
                result_summary["media_errors"] += 1
                logger.error(f"Gagal mengunduh arsip media {arch_name} (ID: {arch_id}).")
                update_job_status(append_log=f"[ERROR] Gagal mengunduh {arch_name}.")
                continue

            try:
                counts = _safe_extract_media_zip(tmp_arch_path, media_root, manifest_files=manifest_files)
                result_summary["media_archives_processed"] += 1
                result_summary["media_extracted_files"] += counts["extracted"]
                result_summary["media_pdf_extracted"] += counts["pdf_extracted"]
                result_summary["media_image_extracted"] += counts["image_extracted"]
                result_summary["media_other_extracted"] += counts["other_extracted"]
                result_summary["media_skipped_identical"] += counts["skipped_identical"]
                result_summary["media_errors"] += counts["errors"]
                logger.info(
                    f"[{idx}/{total_arch}] Selesai {arch_name}: "
                    f"+{counts['extracted']} file ({counts['pdf_extracted']} PDF, {counts['image_extracted']} Foto), "
                    f"{counts['skipped_identical']} identik dilewati."
                )
                update_job_status(
                    append_log=f"[{idx}/{total_arch}] {arch_name}: +{counts['extracted']} file "
                    f"({counts['pdf_extracted']} PDF, {counts['image_extracted']} Foto), "
                    f"{counts['skipped_identical']} identik."
                )
            except zipfile.BadZipFile:
                result_summary["media_errors"] += 1
                logger.error(f"File arsip media rusak / bukan ZIP valid: {arch_name}")
            finally:
                # Hapus file sementara chunk setelah diekstrak agar tidak memenuhi disk
                try:
                    if tmp_arch_path.exists():
                        tmp_arch_path.unlink()
                except Exception:
                    pass

        result_summary["media_restored"] = result_summary["media_errors"] == 0 or (
            result_summary["media_extracted_files"] > 0 or result_summary["media_skipped_identical"] > 0
        )

        # Sinkronkan media_sync_state.json lokal dari manifest yang dipulihkan agar backup berikutnya cukup incremental!
        if manifest and isinstance(manifest, dict) and manifest.get("archives") and manifest.get("files"):
            _save_media_sync_state({
                "folder_id": GDRIVE_FOLDER_ID,
                "base_synced_at": manifest.get("summary", {}).get("base_synced_at") or manifest.get("generated_at"),
                "archives": manifest["archives"],
                "files": manifest["files"],
            })

    # Statistik akhir folder media lokal
    local_media_after = scan_local_media_stats(media_root)
    result_summary["local_media_after"] = local_media_after

    # Simpan riwayat recall/restore terakhir
    now = datetime.datetime.now()
    restore_record = {
        "status": "success" if result_summary["success"] else "error",
        "timestamp": now.isoformat(),
        "date": now.strftime("%Y-%m-%d"),
        **result_summary,
    }
    try:
        RESTORE_STATE_FILE.write_text(json.dumps(restore_record, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass

    final_msg = (
        f"Recall Google Drive selesai! Database: {'OK' if result_summary['db_restored'] else 'Dilewati'} | "
        f"Media dipulihkan: +{result_summary['media_extracted_files']} file baru "
        f"({result_summary['media_pdf_extracted']} PDF, {result_summary['media_image_extracted']} Foto), "
        f"{result_summary['media_skipped_identical']} identik | "
        f"Total media lokal kini: {local_media_after['total_files']} file "
        f"({local_media_after['pdf_count']} PDF, {local_media_after['image_count']} Foto, {local_media_after['total_size_mb']} MB)."
    )
    logger.info("=" * 65)
    logger.info("   " + final_msg)
    logger.info("=" * 65)

    update_job_status(
        status="success" if result_summary["media_errors"] == 0 else "warning",
        progress=100,
        step="Selesai",
        message=final_msg,
        details=result_summary,
        append_log=final_msg,
    )
    return result_summary


# =============================================================================
# NOTIFIKASI WHATSAPP & STATE SINKRONISASI
# =============================================================================

def send_whatsapp_notification(zip_path, success, gdrive_link=None, media_summary=None):
    """Mengirim notifikasi status backup via WhatsApp (Fonnte)."""
=======
def upload_file_to_gdrive(zip_path, run_db_retention_cleanup=False):
    """
    Mengunggah satu file ZIP ke Google Drive melalui jalur yang tersedia
    (Webhook -> gdrive CLI -> Local Sync -> Drive API) dengan retry otomatis & overwrite.
    """
    for attempt in range(1, UPLOAD_MAX_RETRIES + 1):
        if attempt > 1:
            wait_sec = 5 * attempt
            logger.info(f"Mencoba ulang upload {zip_path.name} (percobaan {attempt}/{UPLOAD_MAX_RETRIES}) dalam {wait_sec} detik...")
            time.sleep(wait_sec)

        touch_lock_file()

        # Jalur A: Google Apps Script Webhook
        if GDRIVE_WEBHOOK_URL:
            resp = upload_via_apps_script_webhook(
                GDRIVE_WEBHOOK_URL,
                zip_path,
                overwrite=BACKUP_WEEKLY_OVERWRITE,
                cleanup_db_retention=run_db_retention_cleanup,
            )
            if resp:
                return resp

        # Jalur B: CLI gdrive
        resp = upload_via_gdrive_cli(zip_path)
        if resp:
            return resp

        # Jalur C: Google Drive Desktop Local Sync
        if GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
            resp = upload_via_local_sync(GDRIVE_LOCAL_SYNC_PATH, zip_path)
            if resp:
                if run_db_retention_cleanup:
                    cleanup_gdrive_obsolete_files(retention_days=GDRIVE_RETENTION_DAYS)
                return resp

        # Jalur D: Google Drive API Resmi (Service Account / OAuth)
        if SERVICE_ACCOUNT_FILE.exists() or TOKEN_FILE.exists() or CREDENTIALS_FILE.exists():
            service = get_gdrive_service()
            if service:
                resp = upload_to_gdrive(service, zip_path, overwrite=BACKUP_WEEKLY_OVERWRITE)
                if resp:
                    if run_db_retention_cleanup:
                        cleanup_gdrive_backups(service)
                    return resp

    logger.warning(
        f"Upload {zip_path.name} ke Google Drive gagal setelah {UPLOAD_MAX_RETRIES} percobaan. "
        f"File lokal tetap aman di: {zip_path.resolve()}"
    )
    return None


def sync_media_to_gdrive(timestamp_str, slot_info=None, force_full=False, do_upload=True):
    """
    Memindai folder media/ (PDF, foto/gambar, dokumen), membuat arsip ZIP chunked
    untuk file baru/berubah (atau baseline penuh saat pertama kali / kompaksi 7 hari),
    dan mengunggahnya ke Drive dengan checkpoint per-chunk + pembersihan arsip tergantikan.
    """
    manifest = load_media_sync_manifest()
    weekly_compaction = (not force_full) and needs_weekly_media_compaction(manifest)

    previous_archives = list(manifest.get("archives", []))
    obsolete_media_filenames = []

    if force_full or weekly_compaction:
        if weekly_compaction:
            logger.info(
                f"Siklus rotasi {GDRIVE_RETENTION_DAYS} hari tercapai dengan adanya delta media — "
                "menjalankan kompaksi/overwrite baseline media agar penyimpanan Google Drive tetap hemat."
            )
        else:
            logger.info("Mode --full-media aktif: seluruh file media (PDF & foto/gambar) akan dibackup ulang penuh.")

    is_full_sync = force_full or weekly_compaction or (len(manifest.get("files", {})) == 0)

    logger.info(f"Memindai folder media ({MEDIA_DIR}) untuk PDF, foto/gambar, dan dokumen...")
    current_files, pending_files, stats = scan_media_files(manifest, force_full=is_full_sync)

    logger.info(
        f"Hasil pindai media: total {stats['total_files']} file "
        f"({stats['pdf_count']} PDF, {stats['image_count']} foto/gambar, {stats['other_count']} lainnya | "
        f"{stats['total_size_bytes'] / (1024 * 1024):.2f} MB). "
        f"Perlu sinkron ke Drive: {stats['pending_count']} file "
        f"({stats['pending_size_bytes'] / (1024 * 1024):.2f} MB)."
    )

    uploaded_archives = []
    failed_chunks = 0
    synced_new_count = 0
    new_manifest_files = {} if is_full_sync else dict(manifest.get("files", {}))
    new_manifest_archives = [] if is_full_sync else list(manifest.get("archives", []))

    if pending_files:
        chunks = create_media_chunk_archives(
            pending_files=pending_files,
            timestamp_str=timestamp_str,
            is_full_sync=is_full_sync,
            slot_info=slot_info,
            max_chunk_mb=BACKUP_MEDIA_CHUNK_MB,
        )

        if do_upload:
            for ch in chunks:
                zip_path = ch["zip_path"]
                logger.info(f"Mengunggah arsip media [{ch['part']}/{ch['total_parts']}]: {zip_path.name}...")
                resp = upload_file_to_gdrive(zip_path, run_db_retention_cleanup=False)
                if resp:
                    file_id = resp.get("id", "")
                    file_url = resp.get("webViewLink", f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
                    now_iso = datetime.datetime.now().isoformat()

                    for e in ch["entries"]:
                        rec = {
                            "size": e["size"],
                            "mtime_ns": e["mtime_ns"],
                            "sha256": e["sha256"],
                            "category": e["category"],
                            "archive_name": zip_path.name,
                            "gdrive_file_id": file_id,
                            "synced_at": now_iso,
                        }
                        new_manifest_files[e["rel_path"]] = rec
                        manifest["files"][e["rel_path"]] = rec
                        if e["rel_path"] in current_files:
                            current_files[e["rel_path"]]["archive_name"] = zip_path.name
                            current_files[e["rel_path"]]["gdrive_file_id"] = file_id

                    archive_record = {
                        "filename": zip_path.name,
                        "mode": ch["mode"],
                        "part": ch["part"],
                        "total_parts": ch["total_parts"],
                        "file_count": len(ch["entries"]),
                        "pdf_count": ch["pdf_count"],
                        "image_count": ch["image_count"],
                        "other_count": ch["other_count"],
                        "size_bytes": zip_path.stat().st_size,
                        "gdrive_file_id": file_id,
                        "gdrive_url": file_url,
                        "uploaded_at": now_iso,
                    }

                    # Ganti entry arsip lama bernama sama di manifest (overwrite)
                    new_manifest_archives = [a for a in new_manifest_archives if a.get("filename") != zip_path.name]
                    new_manifest_archives.append(archive_record)
                    manifest["archives"] = [a for a in manifest["archives"] if a.get("filename") != zip_path.name]
                    manifest["archives"].append(archive_record)
                    save_media_sync_manifest(manifest)

                    uploaded_archives.append(archive_record)
                    synced_new_count += len(ch["entries"])
                else:
                    failed_chunks += 1
                    logger.error(
                        f"Upload arsip media {zip_path.name} gagal. "
                        "Chunk sebelumnya sudah tersimpan di manifest dan akan dilanjutkan otomatis."
                    )

            # Jika baseline/kompaksi penuh berhasil 100%, perbarui manifest & bersihkan arsip delta/lama yang tergantikan
            if is_full_sync and failed_chunks == 0:
                new_names = {a["filename"] for a in uploaded_archives}
                obsolete_media_filenames = [
                    a["filename"]
                    for a in previous_archives
                    if a.get("filename") and a["filename"] not in new_names
                ]
                manifest["files"] = new_manifest_files
                manifest["archives"] = new_manifest_archives
                manifest["base_synced_at"] = datetime.datetime.now().isoformat()
                save_media_sync_manifest(manifest)

                if obsolete_media_filenames:
                    logger.info(
                        f"Kompaksi media selesai! Membersihkan {len(obsolete_media_filenames)} arsip media lama yang sudah tergantikan..."
                    )
                    cleanup_gdrive_obsolete_files(delete_filenames=obsolete_media_filenames)
        else:
            logger.info("Mode --no-upload aktif: arsip media lokal selesai dibuat tanpa diunggah ke Drive.")
            for ch in chunks:
                uploaded_archives.append(
                    {
                        "filename": ch["zip_path"].name,
                        "mode": ch["mode"],
                        "part": ch["part"],
                        "total_parts": ch["total_parts"],
                        "file_count": len(ch["entries"]),
                        "pdf_count": ch["pdf_count"],
                        "image_count": ch["image_count"],
                        "other_count": ch["other_count"],
                        "size_bytes": ch["zip_path"].stat().st_size,
                        "gdrive_file_id": None,
                        "gdrive_url": None,
                    }
                )
    else:
        logger.info("Semua file media (PDF & foto/gambar) sudah tersinkron terbaru di Google Drive.")

    remaining_unsynced = max(0, stats["pending_count"] - synced_new_count) if do_upload else stats["pending_count"]
    media_complete = (failed_chunks == 0) and (remaining_unsynced == 0 or not do_upload)

    media_summary = {
        "enabled": True,
        "mode": "weekly_compaction" if weekly_compaction else ("full" if is_full_sync else "incremental"),
        "total_files": stats["total_files"],
        "pdf_count": stats["pdf_count"],
        "image_count": stats["image_count"],
        "other_count": stats["other_count"],
        "total_size_mb": round(stats["total_size_bytes"] / (1024 * 1024), 2),
        "new_or_changed_files": stats["pending_count"],
        "uploaded_files_this_run": synced_new_count,
        "remaining_unsynced_files": remaining_unsynced,
        "uploaded_archives_this_run": [a["filename"] for a in uploaded_archives],
        "failed_chunks": failed_chunks,
        "sync_complete": media_complete,
        "total_archives_in_drive": len(manifest.get("archives", [])),
        "base_synced_at": manifest.get("base_synced_at"),
        "obsolete_cleaned_count": len(obsolete_media_filenames),
    }

    media_manifest_snapshot = {
        "generated_at": datetime.datetime.now().isoformat(),
        "folder_id": GDRIVE_FOLDER_ID,
        "summary": media_summary,
        "archives": manifest.get("archives", []),
        "current_files": current_files,
    }

    return media_summary, media_manifest_snapshot, obsolete_media_filenames


def send_whatsapp_notification(zip_path, success, gdrive_link=None, media_summary=None, slot_info=None):
    """Mengirim notifikasi status backup (DB + Media PDF/Foto) via WhatsApp (Fonnte)."""
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    if not (BACKUP_NOTIFY_WA and FONNTE_TOKEN and OPERATOR_WA):
        return
    import requests

    now_str = datetime.datetime.now().strftime("%d-%m-%Y %H:%M WIB")
    size_mb = zip_path.stat().st_size / (1024 * 1024) if zip_path and zip_path.exists() else 0
    slot_str = f"{slot_info['day_name']} {slot_info['hour_display']}" if slot_info else "-"

    media_lines = ""
    if media_summary and media_summary.get("enabled"):
        media_status = "LENGKAP" if media_summary.get("sync_complete") else "SEBAGIAN (akan dilanjutkan)"
        media_lines = (
            f"Media (PDF & Foto): {media_status}\n"
            f"Total Media: {media_summary.get('pdf_count', 0)} PDF, "
            f"{media_summary.get('image_count', 0)} Foto/Gambar "
            f"({media_summary.get('total_size_mb', 0):.2f} MB)\n"
            f"Media Baru Diupload: {media_summary.get('uploaded_files_this_run', 0)} file\n"
        )

    media_line = ""
    if media_summary and isinstance(media_summary, dict):
        media_line = (
            f"Media Tersinkron: {media_summary.get('total_files', 0)} file "
            f"({media_summary.get('pdf_count', 0)} PDF, {media_summary.get('image_count', 0)} Foto, "
            f"{media_summary.get('total_size_mb', 0)} MB)\n"
        )

    if success:
        pesan = (
<<<<<<< HEAD
            f"*Laporan Backup Lengkap SADEWA (DB + PDF & Foto)*\n"
            f"Status: *SUKSES*\n"
            f"Waktu: {now_str}\n"
            f"File DB: {zip_path.name} ({size_mb:.2f} MB)\n"
            f"{media_line}"
=======
            f"*Laporan Backup Database & Media SADEWA*\n"
            f"Status: *SUKSES*\n"
            f"Waktu: {now_str}\n"
            f"Slot Rotasi 7 Hari: {slot_str}\n"
            f"File DB: {zip_path.name} ({size_mb:.2f} MB)\n"
            f"{media_lines}"
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
            f"Tujuan: Google Drive SADEWA\n"
        )
        if gdrive_link:
            pesan += f"Link: {gdrive_link}\n"
    else:
        pesan = (
<<<<<<< HEAD
            f"*Laporan Backup SADEWA*\n"
            f"Status: *PERINGATAN / GAGAL UPLOAD DRIVE*\n"
            f"Waktu: {now_str}\n"
            f"Catatan: File lokal dibuat ({zip_path.name if zip_path else 'Gagal'}), tetapi gagal tersinkron ke Google Drive."
        )

=======
            f"*Laporan Backup Database & Media SADEWA*\n"
            f"Status: *PERINGATAN / GAGAL UPLOAD DRIVE*\n"
            f"Waktu: {now_str}\n"
            f"{media_lines}"
            f"Catatan: File lokal berhasil dibuat ({zip_path.name if zip_path else 'Gagal'}), tetapi ada bagian yang gagal tersinkron ke Google Drive. Mohon cek file backup.log."
        )

    url = "https://api.fonnte.com/send"
    headers = {"Authorization": FONNTE_TOKEN}
    payload = {"target": OPERATOR_WA, "message": pesan.strip()}

>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    try:
        res = requests.post(
            "https://api.fonnte.com/send",
            headers={"Authorization": FONNTE_TOKEN},
            json={"target": OPERATOR_WA, "message": pesan.strip()},
            timeout=10,
        )
        logger.info(f"Notifikasi WhatsApp terkirim ke {OPERATOR_WA} (HTTP {res.status_code})")
    except Exception as e:
        logger.warning(f"Gagal mengirim notifikasi WhatsApp: {e}")


<<<<<<< HEAD
def record_sync_state(zip_path, file_id=None, gdrive_link=None, media_summary=None):
    """Menyimpan metadata waktu terakhir backup sukses terunggah ke Google Drive."""
=======
def record_sync_state(zip_path, slot_info=None, file_id=None, gdrive_link=None, media_summary=None, webhook_v2=None):
    """Menyimpan metadata waktu & slot terakhir backup sukses terunggah ke Google Drive."""
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    try:
        now = datetime.datetime.now()
        slot_info = slot_info or get_current_schedule_slot(now)
        media_complete = True
        if media_summary and media_summary.get("enabled"):
            media_complete = bool(media_summary.get("sync_complete", False))

        state = {
            "status": "success" if media_complete else "partial",
            "date": now.strftime("%Y-%m-%d"),
            "timestamp": now.isoformat(),
            "epoch": now.timestamp(),
            "slot": slot_info["slot_key"],
            "weekly_slot_tag": slot_info["weekly_slot_tag"],
            "schedule_hours": BACKUP_SCHEDULE_HOURS,
            "weekly_overwrite": BACKUP_WEEKLY_OVERWRITE,
            "retention_days": GDRIVE_RETENTION_DAYS,
            "webhook_v2_overwrite_active": webhook_v2,
            "filename": zip_path.name if zip_path else "",
            "file_id": file_id or "",
            "folder_id": GDRIVE_FOLDER_ID,
            "folder_url": f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}",
            "file_url": gdrive_link or f"https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}",
<<<<<<< HEAD
            "media_summary": media_summary or {},
=======
            "media_sync_complete": media_complete,
            "media_summary": media_summary or {"enabled": False},
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
        }
        STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"Gagal menyimpan state sinkronisasi Drive: {e}")


def is_backup_due(now=None):
    """
    Mengecek apakah slot jadwal backup saat ini (jam 00:00 / 24:00 atau 12:00) belum
    dijalankan atau sinkronisasi media sebelumnya belum tuntas.
    """
    if not STATE_FILE.exists():
        return True
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        if state.get("folder_id") != GDRIVE_FOLDER_ID or state.get("status") != "success":
            return True
        if BACKUP_INCLUDE_MEDIA and not state.get("media_sync_complete", False):
            return True
        current_slot = get_current_schedule_slot(now)
        if state.get("slot") != current_slot["slot_key"]:
            return True
        return False
    except Exception:
        return True


<<<<<<< HEAD
# =============================================================================
# PROSES BACKUP UTAMA & CLI ENTRYPOINT
# =============================================================================

def run_backup(include_media=True, force_full_media=False):
    """Menjalankan backup lengkap (Database + Media PDF/Foto) dan unggah ke Google Drive."""
=======
def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Backup Database & Media (PDF/Foto) SADEWA ke Google Drive")
    parser.add_argument(
        "--full-media",
        action="store_true",
        help="Paksa backup penuh seluruh file di folder media/ (PDF & foto/gambar) meskipun sudah pernah tersinkron.",
    )
    parser.add_argument(
        "--db-only",
        action="store_true",
        help="Hanya backup database tanpa menyertakan folder media/.",
    )
    parser.add_argument(
        "--no-upload",
        action="store_true",
        help="Hanya buat file arsip backup lokal tanpa mengunggah ke Google Drive.",
    )
    return parser.parse_args(argv if argv is not None else [])


def main(argv=None):
    args = parse_args(argv)

    # Hindari tabrakan proses backup bersamaan menggunakan lock file
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    if LOCK_FILE.exists():
        try:
            lock_age = datetime.datetime.now().timestamp() - LOCK_FILE.stat().st_mtime
            if lock_age < 600:
                logger.info("Proses backup lain sedang berjalan. Melewati eksekusi ganda.")
                return 0
        except Exception:
            pass

    touch_lock_file()

    try:
<<<<<<< HEAD
        update_job_status(
            job_type="backup",
            status="running",
            progress=5,
            step="Memulai Backup",
            message="Memulai pencadangan Database + Media (PDF & Foto) ke Google Drive...",
            append_log="Memulai proses Backup Lengkap SADEWA (Database + Media PDF & Foto)...",
        )

        logger.info("=" * 65)
        logger.info("   MEMULAI PROSES BACKUP LENGKAP SADEWA (DATABASE + PDF & FOTO)")
        logger.info(f"   Target Google Drive Folder: https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
        logger.info("=" * 65)

        service = get_gdrive_service(allow_interactive_oauth=False)
        timestamp_str = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

        # 1. Sinkronkan media (PDF, Foto/Gambar, Dokumen) dalam potongan chunk ke Google Drive
        media_manifest = None
        if include_media and BACKUP_INCLUDE_MEDIA:
            update_job_status(
                progress=20,
                step="Memindai Folder Media",
                message="Memindai PDF & Foto/Gambar lokal untuk sinkronisasi ke Google Drive...",
            )
            media_manifest = backup_media_to_gdrive(
                timestamp_str=timestamp_str,
                force_full=force_full_media,
                service=service,
            )

        # 2. Buat arsip backup database + metadata.json + media_manifest.json
        update_job_status(
            progress=78,
            step="Mengekspor Database",
            message="Mengekspor database MariaDB & mengemas arsip backup...",
            append_log="Mengekspor database MariaDB & menyematkan media_manifest.json...",
        )
        zip_path = create_backup_archive(media_manifest=media_manifest)
        if not zip_path:
            msg = "Proses backup dihentikan karena pembuatan file arsip database gagal."
            logger.error(msg)
            update_job_status(status="error", progress=100, step="Gagal", message=msg, append_log=msg)
            return 1

        cleanup_local_backups()

        # 3. Unggah arsip backup database ke Google Drive
        update_job_status(
            progress=88,
            step="Mengunggah Database ke Drive",
            message=f"Mengunggah {zip_path.name} ke Google Drive...",
            append_log=f"Mengunggah {zip_path.name} ke Google Drive...",
        )
        resp = upload_archive_any_channel(zip_path, service=service)
        upload_success = bool(resp)
        uploaded_file_id = resp.get("id") if resp else None
        gdrive_link = resp.get("webViewLink") if resp else None

        if upload_success and service:
            cleanup_gdrive_backups(service)

        media_summary = (media_manifest or {}).get("summary", {})
        if upload_success:
            record_sync_state(
                zip_path,
                file_id=uploaded_file_id,
                gdrive_link=gdrive_link,
                media_summary=media_summary,
            )

        send_whatsapp_notification(zip_path, upload_success, gdrive_link, media_summary=media_summary)

        logger.info("=" * 65)
        if upload_success:
            done_msg = (
                f"Backup Lengkap SUKSES! File: {zip_path.name} | "
                f"Media: {media_summary.get('total_files', 0)} file "
                f"({media_summary.get('pdf_count', 0)} PDF, {media_summary.get('image_count', 0)} Foto)."
            )
            logger.info("   " + done_msg)
            update_job_status(
                status="success",
                progress=100,
                step="Selesai",
                message=done_msg,
                details={"filename": zip_path.name, "file_id": uploaded_file_id, "media_summary": media_summary},
                append_log=done_msg,
            )
        else:
            warn_msg = f"Backup lokal sukses ({zip_path.name}), namun gagal mengunggah ke Google Drive."
            logger.info("   " + warn_msg)
            update_job_status(status="warning", progress=100, step="Peringatan", message=warn_msg, append_log=warn_msg)
        logger.info("=" * 65)
        return 0 if upload_success else 2
=======
        now = datetime.datetime.now()
        timestamp_str = now.strftime("%Y%m%d_%H%M%S")
        slot_info = get_current_schedule_slot(now)
        include_media = BACKUP_INCLUDE_MEDIA and not args.db_only
        do_upload = not args.no_upload

        schedule_str = ", ".join("00:00 (24:00)" if h == 0 else f"{h:02d}:00" for h in BACKUP_SCHEDULE_HOURS)

        logger.info("=" * 68)
        logger.info("   MEMULAI PROSES BACKUP DATABASE & MEDIA SADEWA")
        logger.info(f"   Target Google Drive Folder : https://drive.google.com/drive/folders/{GDRIVE_FOLDER_ID}")
        logger.info(f"   Jadwal Harian              : {schedule_str}")
        logger.info(
            f"   Slot Rotasi 7 Hari         : {slot_info['weekly_slot_tag']} "
            f"(Overwrite Mingguan: {'AKTIF' if BACKUP_WEEKLY_OVERWRITE else 'NONAKTIF'})"
        )
        logger.info(f"   Sertakan Media (PDF/Foto)  : {'YA' if include_media else 'TIDAK (--db-only)'}")
        logger.info("=" * 68)

        # 1. Sinkronisasi Media (PDF, foto/gambar, dokumen)
        media_summary = {"enabled": False}
        media_manifest_snapshot = None
        obsolete_media_filenames = []
        if include_media:
            media_summary, media_manifest_snapshot, obsolete_media_filenames = sync_media_to_gdrive(
                timestamp_str=timestamp_str,
                slot_info=slot_info,
                force_full=args.full_media,
                do_upload=do_upload,
            )

        # 2. Buat backup archive database lokal (MariaDB + SQLite + Metadata + Media Manifest)
        zip_path = create_backup_archive(
            timestamp_str=timestamp_str,
            slot_info=slot_info,
            media_summary=media_summary,
            media_manifest_snapshot=media_manifest_snapshot,
        )
        if not zip_path:
            logger.error("Proses backup dihentikan karena pembuatan file arsip database gagal.")
            return 1

        # 3. Hapus file backup lokal yang lebih lama dari 7 hari & arsip media tergantikan
        cleanup_local_backups(obsolete_media_filenames=obsolete_media_filenames)

        # 4. Pengunggahan arsip database ke Google Drive (dengan overwrite & retensi 7 hari)
        db_upload_success = False
        gdrive_link = None
        uploaded_file_id = None
        webhook_v2 = None

        if do_upload:
            resp = upload_file_to_gdrive(zip_path, run_db_retention_cleanup=True)
            if resp:
                db_upload_success = True
                uploaded_file_id = resp.get("id")
                gdrive_link = resp.get("webViewLink")
                if "webhook_v2" in resp:
                    webhook_v2 = resp.get("webhook_v2")
                    if not webhook_v2:
                        logger.warning(
                            "CATATAN: Google Apps Script Webhook masih versi v1 (belum mendukung overwrite otomatis di Google Drive). "
                            "Silakan perbarui kode Apps Script ke versi v2 di PANDUAN_BACKUP_GOOGLE_DRIVE.md agar file lama di Drive otomatis ditimpa setelah 7 hari."
                        )
        else:
            logger.info("Mode --no-upload aktif: melewati pengunggahan ke Google Drive.")

        media_ok = (not include_media) or bool(media_summary.get("sync_complete", False))
        overall_success = db_upload_success and media_ok

        if do_upload and db_upload_success:
            record_sync_state(
                zip_path,
                slot_info=slot_info,
                file_id=uploaded_file_id,
                gdrive_link=gdrive_link,
                media_summary=media_summary,
                webhook_v2=webhook_v2,
            )

        # 5. Kirim notifikasi WhatsApp jika diaktifkan
        if do_upload:
            send_whatsapp_notification(
                zip_path,
                overall_success,
                gdrive_link,
                media_summary=media_summary,
                slot_info=slot_info,
            )

        logger.info("=" * 68)
        if not do_upload:
            logger.info("   BACKUP LOKAL (DATABASE + MEDIA) SELESAI (--no-upload).")
        elif overall_success:
            logger.info("   PROSES BACKUP DATABASE + MEDIA (PDF & FOTO) KE GOOGLE DRIVE SUKSES!")
        elif db_upload_success and not media_ok:
            logger.warning("   DATABASE TERUNGGAH, NAMUN SEBAGIAN ARSIP MEDIA BELUM SELESAI (akan dilanjutkan otomatis).")
        else:
            logger.info("   BACKUP LOKAL SUKSES (Belum terunggah ke Google Drive).")
        logger.info("=" * 68)

        if not do_upload:
            return 0
        return 0 if overall_success else 2
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    finally:
        try:
            if LOCK_FILE.exists():
                LOCK_FILE.unlink()
        except Exception:
            pass


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="SADEWA Backup & Recall Otomatis (Database + PDF + Foto/Gambar) <-> Google Drive"
    )
    parser.add_argument("--restore", "--recall", action="store_true", dest="restore",
                        help="Memanggil/memasang (recall) database + PDF + foto/gambar dari Google Drive")
    parser.add_argument("--force", action="store_true",
                        help="Langsung eksekusi recall tanpa prompt konfirmasi interaktif")
    parser.add_argument("--list", action="store_true", dest="list_drive",
                        help="Menampilkan daftar file backup database & arsip media di Google Drive")
    parser.add_argument("--file-id", default=None,
                        help="ID file backup spesifik di Google Drive yang ingin di-recall")
    parser.add_argument("--backup-name", default=None,
                        help="Nama file backup spesifik di Google Drive yang ingin di-recall")
    parser.add_argument("--prefer-complete", action="store_true",
                        help="Pilih backup terbaru yang memiliki media_manifest.json tersemat")
    parser.add_argument("--skip-db", action="store_true",
                        help="Saat --restore, lewati impor database (hanya pulihkan PDF & foto/gambar)")
    parser.add_argument("--skip-media", action="store_true",
                        help="Lewati backup/restore media (hanya database)")
    parser.add_argument("--full-media", action="store_true",
                        help="Saat backup, paksa unggah ulang seluruh folder media (full chunked)")
    parser.add_argument("--no-safety-backup", action="store_true",
                        help="Saat --restore, lewati pembuatan safety backup SQL lokal")
    parser.add_argument("--no-migrate", action="store_true",
                        help="Saat --restore, lewati jalankan manage.py migrate otomatis")

    args = parser.parse_args(argv)

    # Mode 1: List isi folder Google Drive
    if args.list_drive:
        cat = inspect_gdrive_catalog(include_deep_metadata=True)
        print(f"\nFolder Google Drive: {cat['folder_url']}")
        print(f"Total Arsip Database : {len(cat['db_backups'])}")
        print(f"Total Paket Media Full: {len(cat['media_full_archives'])}")
        print(f"Total Paket Media Delta: {len(cat['media_delta_archives'])}\n")
        print("--- ARSIP DATABASE TERBARU ---")
        for i, b in enumerate(cat["db_backups"][:15], 1):
            ms = b.get("media_summary") or {}
            media_txt = (
                f" | Media: {ms.get('total_files', 0)} file ({ms.get('pdf_count', 0)} PDF, {ms.get('image_count', 0)} Foto)"
                if ms
                else " | DB Only (media diambil otomatis dari folder)"
            )
            print(f"{i:2d}. {b['name']} | {b.get('timestamp') or b.get('modified_label', '-')} | ID: {b['id']}{media_txt}")
        return 0

    # Mode 2: Recall / Restore dari Google Drive
    if args.restore:
        if not args.force and sys.stdin.isatty():
            print("\nPERHATIAN: Proses ini akan memulihkan Database dan seluruh PDF & Foto dari Google Drive.")
            ans = input("Lanjutkan proses Recall/Restore? [y/N]: ").strip().lower()
            if ans not in ("y", "ya", "yes"):
                print("Dibatalkan oleh pengguna.")
                return 0

        res = restore_from_gdrive(
            file_id=args.file_id,
            backup_name=args.backup_name,
            include_db=not args.skip_db,
            include_media=not args.skip_media,
            prefer_complete=args.prefer_complete,
            create_safety_backup=not args.no_safety_backup,
            run_migrations=not args.no_migrate,
        )
        return 0 if res.get("success") else 1

    # Mode 3: Backup Lengkap (Database + PDF + Foto/Gambar) ke Google Drive
    return run_backup(include_media=not args.skip_media, force_full_media=args.full_media)


def start_background_auto_backup_scheduler():
    """
    Menjalankan thread daemon otomatis di latar belakang saat aplikasi Django berjalan.
<<<<<<< HEAD
    Memastikan database + media PDF & foto otomatis terbackup ke Google Drive secara berkala.
=======
    Menjalankan backup otomatis setiap hari pukul 12:00 dan 00:00 (24:00) serta
    rotasi overwrite mingguan (7 hari).
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001
    """
    import threading

    if getattr(start_background_auto_backup_scheduler, "_started", False):
        return
    start_background_auto_backup_scheduler._started = True

    def _worker():
        time.sleep(15)
        while True:
            try:
                if is_backup_due():
<<<<<<< HEAD
                    logger.info("[AUTO-SCHEDULER] Jadwal backup otomatis jatuh tempo. Menjalankan backup lengkap ke Google Drive...")
                    run_backup(include_media=True, force_full_media=False)
            except Exception as exc:
                logger.warning(f"[AUTO-SCHEDULER] Kendala saat menjalankan auto-backup: {exc}")
            time.sleep(1800)
=======
                    slot = get_current_schedule_slot()
                    logger.info(
                        f"[AUTO-SCHEDULER] Jadwal backup slot {slot['weekly_slot_tag']} "
                        f"({slot['day_name']} {slot['hour_display']}) jatuh tempo. "
                        "Menjalankan backup DB + Media ke Google Drive..."
                    )
                    main([])
            except Exception as exc:
                logger.warning(f"[AUTO-SCHEDULER] Kendala saat menjalankan auto-backup: {exc}")
            # Periksa setiap 60 detik agar eksekusi tepat pukul 12:00 dan 00:00 (24:00)
            time.sleep(60)
>>>>>>> 47b09c20ffa1305306701669290ceacad6b63001

    t = threading.Thread(target=_worker, name="SadewaGDriveAutoBackup", daemon=True)
    t.start()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
