"""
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
import datetime
import subprocess
from pathlib import Path

# Setup Base Directory
BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backups"
MEDIA_DIR = BASE_DIR / "media"
BACKUP_DIR.mkdir(exist_ok=True)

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

# Konfigurasi Notifikasi WhatsApp (Fonnte)
FONNTE_TOKEN = ENV.get("FONNTE_TOKEN", "")
OPERATOR_WA = ENV.get("OPERATOR_WA", "")
BACKUP_NOTIFY_WA = ENV.get("BACKUP_NOTIFY_WA", "False").lower() in ("true", "1", "yes")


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


def create_backup_archive(timestamp_str=None, slot_info=None, media_summary=None, media_manifest_snapshot=None):
    """
    Membuat file zip berisi dump SQL, SQLite (jika ada), metadata, dan media_manifest.json.
    Saat BACKUP_WEEKLY_OVERWRITE=True, menggunakan nama slot mingguan tetap
    (misal: sadewa_backup_01_Senin_1200.zip) sehingga otomatis overwrite setelah 1 minggu.
    """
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
    if sqlite_path.exists() and sqlite_path.stat().st_size > 0:
        files_to_pack.append((sqlite_path, "db.sqlite3"))
        logger.info(f"Menyertakan salinan SQLite: db.sqlite3 ({sqlite_path.stat().st_size / (1024 * 1024):.2f} MB)")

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
        "sqlite_included": sqlite_path.exists(),
        "hostname": os.getenv("COMPUTERNAME", "UNKNOWN"),
        "files": [name for _, name in files_to_pack],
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

    logger.info(f"Mengompresi ke file archive: {zip_filename}...")
    with zipfile.ZipFile(tmp_zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file_path, arcname in files_to_pack:
            zipf.write(file_path, arcname)
    os.replace(tmp_zip_path, zip_path)

    if temp_sql_path.exists():
        temp_sql_path.unlink()
    if metadata_path.exists():
        metadata_path.unlink()
    if manifest_snapshot_path and manifest_snapshot_path.exists():
        manifest_snapshot_path.unlink()

    zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
    logger.info(f"Backup archive database lokal selesai: {zip_filename} ({zip_size_mb:.2f} MB)")
    return zip_path


def cleanup_local_backups(obsolete_media_filenames=None):
    """
    Menghapus file backup lokal yang lebih lama dari LOCAL_RETENTION_DAYS (default 7 hari)
    serta arsip media lama yang sudah tergantikan oleh kompaksi mingguan.
    """
    logger.info(f"Memeriksa retensi file backup lokal (batas: {LOCAL_RETENTION_DAYS} hari)...")
    cutoff = datetime.datetime.now() - datetime.timedelta(days=LOCAL_RETENTION_DAYS)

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
        ).execute()

        files = results.get("files", [])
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
    except Exception as e:
        logger.warning(f"Gagal memeriksa retensi file di Google Drive: {e}")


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

    if success:
        pesan = (
            f"*Laporan Backup Database & Media SADEWA*\n"
            f"Status: *SUKSES*\n"
            f"Waktu: {now_str}\n"
            f"Slot Rotasi 7 Hari: {slot_str}\n"
            f"File DB: {zip_path.name} ({size_mb:.2f} MB)\n"
            f"{media_lines}"
            f"Tujuan: Google Drive SADEWA\n"
        )
        if gdrive_link:
            pesan += f"Link: {gdrive_link}\n"
    else:
        pesan = (
            f"*Laporan Backup Database & Media SADEWA*\n"
            f"Status: *PERINGATAN / GAGAL UPLOAD DRIVE*\n"
            f"Waktu: {now_str}\n"
            f"{media_lines}"
            f"Catatan: File lokal berhasil dibuat ({zip_path.name if zip_path else 'Gagal'}), tetapi ada bagian yang gagal tersinkron ke Google Drive. Mohon cek file backup.log."
        )

    url = "https://api.fonnte.com/send"
    headers = {"Authorization": FONNTE_TOKEN}
    payload = {"target": OPERATOR_WA, "message": pesan.strip()}

    try:
        res = requests.post(url, headers=headers, json=payload, timeout=10)
        logger.info(f"Notifikasi WhatsApp terkirim ke {OPERATOR_WA} (HTTP {res.status_code})")
    except Exception as e:
        logger.warning(f"Gagal mengirim notifikasi WhatsApp: {e}")


def record_sync_state(zip_path, slot_info=None, file_id=None, gdrive_link=None, media_summary=None, webhook_v2=None):
    """Menyimpan metadata waktu & slot terakhir backup sukses terunggah ke Google Drive."""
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
            "media_sync_complete": media_complete,
            "media_summary": media_summary or {"enabled": False},
        }
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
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
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            state = json.load(f)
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
    finally:
        try:
            if LOCK_FILE.exists():
                LOCK_FILE.unlink()
        except Exception:
            pass


def start_background_auto_backup_scheduler():
    """
    Menjalankan thread daemon otomatis di latar belakang saat aplikasi Django berjalan.
    Menjalankan backup otomatis setiap hari pukul 12:00 dan 00:00 (24:00) serta
    rotasi overwrite mingguan (7 hari).
    """
    import threading

    if getattr(start_background_auto_backup_scheduler, "_started", False):
        return
    start_background_auto_backup_scheduler._started = True

    def _worker():
        # Tunggu 15 detik setelah server menyala agar inisialisasi aplikasi selesai
        time.sleep(15)
        while True:
            try:
                if is_backup_due():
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

    t = threading.Thread(target=_worker, name="SadewaGDriveAutoBackup", daemon=True)
    t.start()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
