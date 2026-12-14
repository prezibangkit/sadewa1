"""
Script Otomatis Backup & Recall (Restore) Lengkap SADEWA <-> Google Drive (Mode Privat & Terenkripsi)
Mendukung Database (MariaDB/MySQL & SQLite) + Seluruh Media (PDF, Foto/Gambar, Dokumen):

1. BACKUP OTOMATIS (Default / tanpa argumen):
   - Ekspor MariaDB / MySQL dump (menggunakan MYSQL_PWD, tanpa password di argumen CLI) + SQLite
   - Pemindaian & kompresi folder media/ (PDF, foto/gambar, dokumen) dalam potongan (chunk ~12 MB)
     secara incremental (full awal + delta perubahan berikutnya)
   - Penyertaan media_manifest.json & metadata.json di dalam arsip sadewa_backup_*.zip
   - Enkripsi otomatis AES-256-GCM (.zip.enc) saat BACKUP_ENCRYPTION_KEY dikonfigurasi di .env
   - Upload terautentikasi ke folder Google Drive PRIVAT (GDRIVE_BACKUP_FOLDER_ID di .env) via:
     Google Drive API (Service Account / OAuth2) -> Apps Script Webhook + Secret Token -> Drive Desktop -> gdrive CLI
   - Retensi otomatis lokal & Google Drive + notifikasi WhatsApp (Fonnte)

2. RECALL / RESTORE OTOMATIS (--restore / --recall):
   - Memindai folder Google Drive PRIVAT secara terautentikasi (Drive API, Webhook + Secret, atau Drive Desktop)
   - Mengunduh & mendekripsi otomatis arsip backup (.zip.enc / .zip) menggunakan BACKUP_ENCRYPTION_KEY
   - Membuat safety backup database lokal sebelum menimpa database
   - Memulihkan database MariaDB (sadewa_db) / SQLite + menjalankan migrasi Django otomatis
   - Mengunduh & mengekstrak seluruh file media (PDF, Foto/Gambar, Dokumen) dari seluruh chunk full + delta
   - Optimasi hash SHA-256: melewati file media yang sudah identik di lokal sehingga proses recall sangat cepat
"""

import argparse
import base64
import contextlib
import datetime
import glob
import hashlib
import html as html_module
import io
import json
import logging
import os
import re
import secrets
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
RECALL_CACHE_DIR = BACKUP_DIR / "recall_cache"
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
_ENV_FILE_PATH = BASE_DIR / ".env"
_ENV_FILE_MTIME = _ENV_FILE_PATH.stat().st_mtime if _ENV_FILE_PATH.exists() else None
_LAST_UPLOAD_ERROR = ""


def reload_env_if_changed():
    """Muat ulang konfigurasi Backup/Google Drive dari .env otomatis jika file .env berubah di disk."""
    global ENV, _ENV_FILE_MTIME
    global GDRIVE_FOLDER_ID, CREDENTIALS_FILE, SERVICE_ACCOUNT_FILE
    global GDRIVE_WEBHOOK_URL, GDRIVE_WEBHOOK_SECRET, GDRIVE_LOCAL_SYNC_PATH, GDRIVE_ALLOW_PUBLIC_FALLBACK
    global BACKUP_ENCRYPTION_KEY, LOCAL_RETENTION_DAYS, GDRIVE_RETENTION_COUNT
    global AUTO_BACKUP_INTERVAL_HOURS, MEDIA_CHUNK_MAX_MB, MEDIA_CHUNK_MAX_BYTES, BACKUP_INCLUDE_MEDIA
    global FONNTE_TOKEN, OPERATOR_WA, BACKUP_NOTIFY_WA

    if not _ENV_FILE_PATH.exists():
        return False
    try:
        current_mtime = _ENV_FILE_PATH.stat().st_mtime
    except Exception:
        return False
    if _ENV_FILE_MTIME is not None and current_mtime == _ENV_FILE_MTIME:
        return False

    _ENV_FILE_MTIME = current_mtime
    ENV = load_env()
    GDRIVE_FOLDER_ID = (ENV.get("GDRIVE_BACKUP_FOLDER_ID") or os.getenv("GDRIVE_BACKUP_FOLDER_ID", "")).strip()
    CREDENTIALS_FILE = BASE_DIR / ENV.get("GDRIVE_CREDENTIALS_FILE", "credentials.json")
    SERVICE_ACCOUNT_FILE = BASE_DIR / ENV.get("GDRIVE_SERVICE_ACCOUNT_FILE", "service_account.json")
    GDRIVE_WEBHOOK_URL = (ENV.get("GDRIVE_WEBHOOK_URL") or os.getenv("GDRIVE_WEBHOOK_URL", "")).strip()
    GDRIVE_WEBHOOK_SECRET = (ENV.get("GDRIVE_WEBHOOK_SECRET") or os.getenv("GDRIVE_WEBHOOK_SECRET", "")).strip()
    GDRIVE_LOCAL_SYNC_PATH = (ENV.get("GDRIVE_LOCAL_SYNC_PATH") or os.getenv("GDRIVE_LOCAL_SYNC_PATH", "")).strip()
    GDRIVE_ALLOW_PUBLIC_FALLBACK = (
        ENV.get("GDRIVE_ALLOW_PUBLIC_FALLBACK") or os.getenv("GDRIVE_ALLOW_PUBLIC_FALLBACK", "False")
    ).lower() in ("true", "1", "yes")
    BACKUP_ENCRYPTION_KEY = (ENV.get("BACKUP_ENCRYPTION_KEY") or os.getenv("BACKUP_ENCRYPTION_KEY", "")).strip()
    LOCAL_RETENTION_DAYS = int(ENV.get("BACKUP_RETENTION_DAYS", "7") or "7")
    GDRIVE_RETENTION_COUNT = int(ENV.get("BACKUP_DRIVE_RETENTION_COUNT", "30") or "30")
    AUTO_BACKUP_INTERVAL_HOURS = float(ENV.get("AUTO_BACKUP_INTERVAL_HOURS", "6") or "6")
    MEDIA_CHUNK_MAX_MB = float(ENV.get("BACKUP_MEDIA_CHUNK_MB") or ENV.get("MEDIA_CHUNK_MAX_MB") or "12")
    MEDIA_CHUNK_MAX_BYTES = int(MEDIA_CHUNK_MAX_MB * 1024 * 1024)
    BACKUP_INCLUDE_MEDIA = ENV.get("BACKUP_INCLUDE_MEDIA", "True").lower() in ("true", "1", "yes")
    FONNTE_TOKEN = ENV.get("FONNTE_TOKEN", "")
    OPERATOR_WA = ENV.get("OPERATOR_WA", "")
    BACKUP_NOTIFY_WA = ENV.get("BACKUP_NOTIFY_WA", "False").lower() in ("true", "1", "yes")
    return True

# Konfigurasi Database (tanpa hardcoded password di kode sumber)
DB_NAME = ENV.get("DB_NAME", os.getenv("DB_NAME", "sadewa_db"))
DB_USER = ENV.get("DB_USER", os.getenv("DB_USER", "root"))
DB_PASSWORD = ENV.get("DB_PASSWORD", os.getenv("DB_PASSWORD", ""))
DB_HOST = ENV.get("DB_HOST", os.getenv("DB_HOST", "127.0.0.1"))
DB_PORT = ENV.get("DB_PORT", os.getenv("DB_PORT", "3306"))
USE_SQLITE = ENV.get("USE_SQLITE", os.getenv("USE_SQLITE", "False")).lower() in ("true", "1", "yes")

# Konfigurasi Google Drive (WAJIB dari .env / environment variable — tanpa hardcoded di kode)
GDRIVE_FOLDER_ID = (ENV.get("GDRIVE_BACKUP_FOLDER_ID") or os.getenv("GDRIVE_BACKUP_FOLDER_ID", "")).strip()
CREDENTIALS_FILE = BASE_DIR / ENV.get("GDRIVE_CREDENTIALS_FILE", "credentials.json")
SERVICE_ACCOUNT_FILE = BASE_DIR / ENV.get("GDRIVE_SERVICE_ACCOUNT_FILE", "service_account.json")
TOKEN_FILE = BASE_DIR / "token.json"
STATE_FILE = BACKUP_DIR / "last_gdrive_sync.json"
RESTORE_STATE_FILE = BACKUP_DIR / "last_gdrive_restore.json"
MEDIA_SYNC_STATE_FILE = BACKUP_DIR / "media_sync_state.json"
JOB_STATUS_FILE = BACKUP_DIR / "gdrive_job_status.json"
LOCK_FILE = BACKUP_DIR / "backup.lock"

GDRIVE_WEBHOOK_URL = (ENV.get("GDRIVE_WEBHOOK_URL") or os.getenv("GDRIVE_WEBHOOK_URL", "")).strip()
GDRIVE_WEBHOOK_SECRET = (ENV.get("GDRIVE_WEBHOOK_SECRET") or os.getenv("GDRIVE_WEBHOOK_SECRET", "")).strip()
GDRIVE_LOCAL_SYNC_PATH = (ENV.get("GDRIVE_LOCAL_SYNC_PATH") or os.getenv("GDRIVE_LOCAL_SYNC_PATH", "")).strip()
GDRIVE_ALLOW_PUBLIC_FALLBACK = (
    ENV.get("GDRIVE_ALLOW_PUBLIC_FALLBACK") or os.getenv("GDRIVE_ALLOW_PUBLIC_FALLBACK", "False")
).lower() in ("true", "1", "yes")

# Enkripsi Arsip Backup AES-256-GCM (sangat disarankan aktif di produksi)
BACKUP_ENCRYPTION_KEY = (ENV.get("BACKUP_ENCRYPTION_KEY") or os.getenv("BACKUP_ENCRYPTION_KEY", "")).strip()
ENC_MAGIC = b"SADEWAENC1"
ENC_SALT_LEN = 16
ENC_NONCE_LEN = 12
ENC_PBKDF2_ITERS = 390000

# Retensi, Chunk Media & Interval
LOCAL_RETENTION_DAYS = int(ENV.get("BACKUP_RETENTION_DAYS", "7") or "7")
GDRIVE_RETENTION_COUNT = int(ENV.get("BACKUP_DRIVE_RETENTION_COUNT", "30") or "30")
AUTO_BACKUP_INTERVAL_HOURS = float(ENV.get("AUTO_BACKUP_INTERVAL_HOURS", "6") or "6")
MEDIA_CHUNK_MAX_MB = float(ENV.get("BACKUP_MEDIA_CHUNK_MB") or ENV.get("MEDIA_CHUNK_MAX_MB") or "12")
MEDIA_CHUNK_MAX_BYTES = int(MEDIA_CHUNK_MAX_MB * 1024 * 1024)
BACKUP_INCLUDE_MEDIA = ENV.get("BACKUP_INCLUDE_MEDIA", "True").lower() in ("true", "1", "yes")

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


# =============================================================================
# ENKRIPSI AES-256-GCM & STATUS KEAMANAN BACKUP
# =============================================================================

def is_encryption_enabled():
    return bool(BACKUP_ENCRYPTION_KEY)


def is_encrypted_archive(file_path):
    """Mengecek apakah file diawali magic header terenkripsi SADEWA (AES-256-GCM)."""
    p = Path(file_path)
    if not p.exists() or p.stat().st_size < len(ENC_MAGIC) + ENC_SALT_LEN + ENC_NONCE_LEN + 16:
        return False
    try:
        with open(p, "rb") as f:
            return f.read(len(ENC_MAGIC)) == ENC_MAGIC
    except Exception:
        return False


def _derive_aes_key(secret_key, salt):
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    key_bytes = secret_key.encode("utf-8") if isinstance(secret_key, str) else bytes(secret_key)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=ENC_PBKDF2_ITERS,
    )
    return kdf.derive(key_bytes)


def encrypt_bytes_aes_gcm(plaintext_bytes, secret_key=None):
    """Mengenkripsi byte arsip ZIP dengan AES-256-GCM (salt & nonce acak per file)."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key_str = (secret_key if secret_key is not None else BACKUP_ENCRYPTION_KEY).strip()
    if not key_str:
        raise ValueError("BACKUP_ENCRYPTION_KEY belum dikonfigurasi di .env.")
    salt = secrets.token_bytes(ENC_SALT_LEN)
    nonce = secrets.token_bytes(ENC_NONCE_LEN)
    aes_key = _derive_aes_key(key_str, salt)
    ciphertext = AESGCM(aes_key).encrypt(nonce, plaintext_bytes, ENC_MAGIC)
    return ENC_MAGIC + salt + nonce + ciphertext


def decrypt_bytes_aes_gcm(encrypted_bytes, secret_key=None):
    """Mendekripsi byte arsip SADEWAENC1 (AES-256-GCM) dan memverifikasi integritasnya."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key_str = (secret_key if secret_key is not None else BACKUP_ENCRYPTION_KEY).strip()
    if not key_str:
        raise ValueError(
            "Arsip backup ini terenkripsi (AES-256-GCM), tetapi BACKUP_ENCRYPTION_KEY belum diatur di .env."
        )
    header_len = len(ENC_MAGIC) + ENC_SALT_LEN + ENC_NONCE_LEN
    if len(encrypted_bytes) < header_len + 16 or not encrypted_bytes.startswith(ENC_MAGIC):
        raise ValueError("Format arsip terenkripsi tidak valid atau rusak.")
    salt = encrypted_bytes[len(ENC_MAGIC):len(ENC_MAGIC) + ENC_SALT_LEN]
    nonce = encrypted_bytes[len(ENC_MAGIC) + ENC_SALT_LEN:header_len]
    ciphertext = encrypted_bytes[header_len:]
    aes_key = _derive_aes_key(key_str, salt)
    try:
        return AESGCM(aes_key).decrypt(nonce, ciphertext, ENC_MAGIC)
    except Exception as exc:
        raise ValueError(
            "Gagal mendekripsi arsip backup: BACKUP_ENCRYPTION_KEY salah atau file terkorupsi."
        ) from exc


def encrypt_file_aes_gcm(src_path, dst_path=None, secret_key=None):
    """Mengenkripsi file ZIP ke file `.zip.enc` menggunakan AES-256-GCM."""
    src = Path(src_path)
    dst = Path(dst_path) if dst_path else src.with_name(src.name + ".enc")
    plaintext = src.read_bytes()
    encrypted = encrypt_bytes_aes_gcm(plaintext, secret_key=secret_key)
    dst.write_bytes(encrypted)
    return dst


@contextlib.contextmanager
def open_archive_as_zipfile(archive_path, secret_key=None):
    """
    Context manager yang membuka arsip backup baik format `.zip` biasa maupun `.zip.enc`
    (AES-256-GCM terenkripsi) secara transparan tanpa menulis plaintext ZIP ke disk.
    """
    p = Path(archive_path)
    if is_encrypted_archive(p):
        decrypted = decrypt_bytes_aes_gcm(p.read_bytes(), secret_key=secret_key)
        bio = io.BytesIO(decrypted)
        with zipfile.ZipFile(bio, "r") as zf:
            yield zf
    else:
        with zipfile.ZipFile(p, "r") as zf:
            yield zf


def is_valid_backup_archive(archive_path, secret_key=None):
    """Memeriksa apakah file berupa arsip ZIP biasa atau arsip `.zip.enc` valid."""
    p = Path(archive_path)
    if not p.exists() or p.stat().st_size == 0:
        return False
    if is_encrypted_archive(p):
        try:
            with open_archive_as_zipfile(p, secret_key=secret_key) as zf:
                return bool(zf.namelist())
        except Exception:
            return False
    return zipfile.is_zipfile(p)


def get_gdrive_security_status():
    """Mengembalikan ringkasan status keamanan & autentikasi Backup Google Drive."""
    reload_env_if_changed()
    has_sa = SERVICE_ACCOUNT_FILE.exists()
    has_token = TOKEN_FILE.exists()
    has_creds = CREDENTIALS_FILE.exists()
    has_webhook = bool(GDRIVE_WEBHOOK_URL)
    has_webhook_secret = bool(GDRIVE_WEBHOOK_SECRET)
    has_local_sync = bool(GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists())
    enc_enabled = bool(BACKUP_ENCRYPTION_KEY)

    if has_sa:
        auth_mode = "Google Drive API (Service Account — Privat)"
    elif has_token:
        auth_mode = "Google Drive API (OAuth2 — Privat)"
    elif has_webhook and has_webhook_secret:
        auth_mode = "Apps Script Webhook + Secret Token (Privat)"
    elif has_local_sync:
        auth_mode = "Google Drive Desktop Sync (Privat)"
    elif has_webhook:
        auth_mode = "Apps Script Webhook (Belum Ada Secret Token)"
    else:
        auth_mode = "Belum Terkonfigurasi"

    warnings = []
    if not GDRIVE_FOLDER_ID:
        warnings.append("GDRIVE_BACKUP_FOLDER_ID belum diisi di file .env.")
    if not has_sa and not has_token and not (has_webhook and has_webhook_secret) and not has_local_sync:
        warnings.append(
            "Belum ada jalur autentikasi privat aktif (Service Account / OAuth2 / Webhook + GDRIVE_WEBHOOK_SECRET)."
        )
    if has_webhook and not has_webhook_secret:
        warnings.append("GDRIVE_WEBHOOK_SECRET belum diatur di .env — Webhook perlu dilindungi shared secret token.")
    if not enc_enabled:
        warnings.append("BACKUP_ENCRYPTION_KEY belum diatur di .env — arsip backup belum terenkripsi AES-256-GCM.")
    if GDRIVE_ALLOW_PUBLIC_FALLBACK:
        warnings.append("GDRIVE_ALLOW_PUBLIC_FALLBACK aktif — nonaktifkan (False) agar hanya akses privat yang diizinkan.")

    return {
        "folder_configured": bool(GDRIVE_FOLDER_ID),
        "has_service_account": has_sa,
        "has_oauth_token": has_token,
        "has_oauth_credentials": has_creds,
        "has_webhook": has_webhook,
        "has_webhook_secret": has_webhook_secret,
        "has_local_sync": has_local_sync,
        "encryption_enabled": enc_enabled,
        "public_fallback_allowed": GDRIVE_ALLOW_PUBLIC_FALLBACK,
        "auth_mode": auth_mode,
        "is_private_ready": bool(
            GDRIVE_FOLDER_ID and (has_sa or has_token or (has_webhook and has_webhook_secret) or has_local_sync)
        ),
        "warnings": warnings,
    }


def _mysql_subprocess_env():
    """Menyertakan MYSQL_PWD di environment subprocess agar password DB tidak tampil di argumen CLI."""
    sub_env = os.environ.copy()
    if DB_PASSWORD:
        sub_env["MYSQL_PWD"] = DB_PASSWORD
    return sub_env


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
    candidates = [
        BASE_DIR / "venv" / "Scripts" / "python.exe",
        BASE_DIR / "venv" / "bin" / "python",
        BASE_DIR / "venv" / "bin" / "python3",
    ]
    if sys.prefix:
        prefix_path = Path(sys.prefix)
        candidates.extend([
            prefix_path / "Scripts" / "python.exe",
            prefix_path / "bin" / "python",
            prefix_path / "bin" / "python3",
        ])
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    if sys.executable and Path(sys.executable).name.lower().startswith("python"):
        return sys.executable
    for cmd_name in ("python3", "python"):
        found = shutil.which(cmd_name)
        if found:
            return found
    return sys.executable


# =============================================================================
# EKSPOR & IMPOR DATABASE MARIADB / SQLITE
# =============================================================================

def export_mariadb(dump_exe, output_sql_path):
    """Menjalankan mysqldump untuk mengekspor database sadewa_db (tanpa password di argumen CLI)."""
    logger.info(f"Mengekspor database MariaDB '{DB_NAME}' menggunakan: {dump_exe}...")
    cmd = [
        dump_exe,
        f"-h{DB_HOST}",
        f"-P{DB_PORT}",
        f"-u{DB_USER}",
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
            subprocess.run(cmd, stdout=f_out, stderr=subprocess.PIPE, env=_mysql_subprocess_env(), check=True)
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


def import_mariadb_sql(sql_path):
    """
    Mengimpor file SQL hasil backup ke database MariaDB/MySQL target (`DB_NAME`).
    Menggunakan `mysql.exe` dengan MYSQL_PWD (tanpa password di argumen CLI),
    dengan fallback ke PyMySQL jika `mysql.exe` tidak ada.
    """
    sql_path = Path(sql_path)
    if not sql_path.exists() or sql_path.stat().st_size == 0:
        logger.error(f"File SQL tidak ditemukan atau kosong: {sql_path}")
        return False

    mysql_exe = find_mysql_client()
    if mysql_exe:
        logger.info(f"Mengimpor SQL '{sql_path.name}' ke MariaDB '{DB_NAME}' menggunakan: {mysql_exe}...")
        sub_env = _mysql_subprocess_env()
        # Pastikan database target ada terlebih dahulu
        try:
            create_cmd = [
                mysql_exe,
                f"-h{DB_HOST}",
                f"-P{DB_PORT}",
                f"-u{DB_USER}",
                "-e",
                f"CREATE DATABASE IF NOT EXISTS `{DB_NAME}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
            ]
            subprocess.run(create_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=sub_env, check=False)
        except Exception:
            pass

        cmd = [
            mysql_exe,
            f"-h{DB_HOST}",
            f"-P{DB_PORT}",
            f"-u{DB_USER}",
            "--default-character-set=utf8mb4",
            DB_NAME,
        ]
        try:
            with open(sql_path, "rb") as f_in:
                res = subprocess.run(cmd, stdin=f_in, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=sub_env)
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


def _extract_failing_migration(stdout_text, stderr_text=""):
    """
    Mengambil pasangan (app_label, migration_name) terakhir yang sedang diterapkan
    saat `manage.py migrate` gagal. Memprioritaskan baris `Applying app.mig...`
    yang belum diikuti `OK` agar tidak salah memilih migrasi sebelumnya yang sukses.
    """
    combined = (stdout_text or "") + "\n" + (stderr_text or "")
    pending_matches = re.findall(
        r"Applying\s+([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)\.\.\.(?![ \t]*OK\b)",
        combined,
    )
    if pending_matches:
        return pending_matches[-1]
    all_matches = re.findall(r"Applying\s+([a-zA-Z0-9_]+)\.([a-zA-Z0-9_]+)\.\.\.", combined)
    if all_matches:
        return all_matches[-1]
    return None


def _is_existing_schema_migration_error(err_out):
    """Mendeteksi error skema yang menandakan tabel/kolom/indeks migrasi sudah ada di DB."""
    err_lower = (err_out or "").lower()
    return (
        "1050" in err_out
        or "already exists" in err_lower
        or "1060" in err_out
        or "duplicate column" in err_lower
        or "1061" in err_out
        or "duplicate key name" in err_lower
    )


def has_pending_django_migrations():
    """Mengecek apakah masih ada migrasi Django yang belum diterapkan di database aktif."""
    try:
        from django.apps import apps
        if not apps.ready:
            return False
        from django.db import connections
        from django.db.migrations.executor import MigrationExecutor

        conn = connections["default"]
        executor = MigrationExecutor(conn)
        targets = executor.loader.graph.leaf_nodes()
        return bool(executor.migration_plan(targets))
    except Exception:
        return False


def _run_django_migrations_in_process(max_retries=50):
    """
    Menjalankan migrasi Django langsung di dalam proses Python aktif menggunakan `call_command`.
    Sangat andal di lingkungan cPanel / Phusion Passenger di mana subprocess Python sering
    mengarah ke binary sistem atau dibatasi batas proses (NPROC).
    """
    try:
        from django.apps import apps
        if not apps.ready:
            os.environ.setdefault("DJANGO_SETTINGS_MODULE", "sadewa.settings")
            import django
            django.setup()
        from django.core.management import call_command
        from django.db import connections
    except Exception as e:
        logger.warning(f"Tidak dapat memuat Django in-process untuk migrasi: {e}")
        return False

    logger.info("Menjalankan migrasi Django (in-process) agar seluruh tabel aplikasi sinkron...")
    faked_migrations = set()
    try:
        for _attempt in range(max(1, int(max_retries))):
            out_buf = io.StringIO()
            err_buf = io.StringIO()
            try:
                call_command("migrate", interactive=False, stdout=out_buf, stderr=err_buf)
                if faked_migrations:
                    logger.info(
                        f"Migrasi Django (in-process) selesai sinkron "
                        f"({len(faked_migrations)} migrasi eksisting diselaraskan via --fake)."
                    )
                else:
                    logger.info("Migrasi Django (in-process) selesai dengan sukses.")
                for conn in connections.all():
                    if not getattr(conn, "in_atomic_block", False):
                        conn.close()
                return True
            except Exception as exc:
                stdout_text = out_buf.getvalue()
                stderr_text = (err_buf.getvalue() + "\n" + str(exc)).strip()
                err_out = stdout_text + "\n" + stderr_text
                if _is_existing_schema_migration_error(err_out):
                    failing = _extract_failing_migration(stdout_text, stderr_text)
                    if failing and failing not in faked_migrations:
                        app_lbl, mig_name = failing
                        faked_migrations.add(failing)
                        logger.warning(
                            f"Skema untuk {app_lbl}.{mig_name} sudah ada di DB; "
                            f"menyinkronkan catatan migrasi (--fake, in-process) dan melanjutkan..."
                        )
                        call_command(
                            "migrate",
                            app_lbl,
                            mig_name,
                            fake=True,
                            interactive=False,
                            stdout=io.StringIO(),
                            stderr=io.StringIO(),
                        )
                        continue
                logger.warning(f"Migrasi Django (in-process) mengembalikan peringatan: {stderr_text or stdout_text}")
                return False

        logger.warning(f"Migrasi Django (in-process) melebihi batas maksimum {max_retries} percobaan.")
        return False
    except Exception as e:
        logger.warning(f"Gagal menjalankan migrasi Django in-process: {e}")
        return False


def run_django_migrations(max_retries=50, prefer_in_process=False):
    """
    Menjalankan `manage.py migrate --noinput` pasca-restore agar skema tabel selalu sinkron.
    Mendukung pemulihan berulang apabila beberapa tabel migrasi baru sudah lebih dulu ada
    di database sebelum SQL backup versi lama diimpor (Error 1050 / 1060 / 1061),
    serta mendukung eksekusi in-process agar andal di cPanel / Phusion Passenger.
    """
    if prefer_in_process:
        return _run_django_migrations_in_process(max_retries=max_retries)

    py_exe = find_python_executable()
    manage_py = BASE_DIR / "manage.py"
    if not manage_py.exists():
        return True
    logger.info("Menjalankan migrasi Django pasca-recall agar seluruh tabel aplikasi sinkron...")
    faked_migrations = set()
    try:
        for _attempt in range(max(1, int(max_retries))):
            res = subprocess.run(
                [py_exe, str(manage_py), "migrate", "--noinput"],
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=120,
            )
            if res.returncode == 0:
                if faked_migrations:
                    logger.info(
                        f"Migrasi Django pasca-recall selesai sinkron "
                        f"({len(faked_migrations)} migrasi eksisting diselaraskan via --fake)."
                    )
                else:
                    logger.info("Migrasi Django pasca-recall selesai dengan sukses.")
                return True

            err_out = (res.stdout or "") + "\n" + (res.stderr or "")
            if _is_existing_schema_migration_error(err_out):
                failing = _extract_failing_migration(res.stdout, res.stderr)
                if failing and failing not in faked_migrations:
                    app_lbl, mig_name = failing
                    faked_migrations.add(failing)
                    logger.warning(
                        f"Skema untuk {app_lbl}.{mig_name} sudah ada di DB; "
                        f"menyinkronkan catatan migrasi (--fake) dan melanjutkan migrasi tersisa..."
                    )
                    fake_res = subprocess.run(
                        [py_exe, str(manage_py), "migrate", app_lbl, mig_name, "--fake", "--noinput"],
                        cwd=str(BASE_DIR),
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        text=True,
                        timeout=120,
                    )
                    if fake_res.returncode == 0:
                        continue
                    logger.warning(
                        f"Gagal menyelaraskan migrasi {app_lbl}.{mig_name} (--fake): "
                        f"{(fake_res.stderr or fake_res.stdout or '').strip()}"
                    )
                    return False

            # Fallback ke in-process bila subprocess menggunakan binary Python sistem (misal di cPanel Passenger)
            if "modulenotfounderror" in err_out.lower() or "no module named" in err_out.lower():
                logger.warning("Subprocess Python tidak menemukan modul Django; beralih ke migrasi in-process...")
                return _run_django_migrations_in_process(max_retries=max_retries)

            logger.warning(f"Migrasi Django mengembalikan peringatan: {(res.stderr or '').strip() or (res.stdout or '').strip()}")
            return False

        logger.warning(f"Migrasi Django pasca-recall melebihi batas maksimum {max_retries} percobaan.")
        return False
    except Exception as e:
        logger.warning(f"Gagal menjalankan migrasi pasca-recall via subprocess ({e}); mencoba in-process...")
        return _run_django_migrations_in_process(max_retries=max_retries)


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
    """Mengunggah file backup (.zip / .zip.enc) ke folder Google Drive via API resmi."""
    from googleapiclient.http import MediaFileUpload

    if not GDRIVE_FOLDER_ID:
        logger.error("GDRIVE_BACKUP_FOLDER_ID belum diatur di file .env.")
        return None
    file_name = zip_path.name
    mime = "application/octet-stream" if file_name.lower().endswith(".enc") else "application/zip"
    logger.info(f"Mengunggah {file_name} ke Google Drive (API Resmi, Folder Privat)...")
    file_metadata = {"name": file_name, "parents": [GDRIVE_FOLDER_ID]}
    media = MediaFileUpload(str(zip_path), mimetype=mime, resumable=True)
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
    """
    Mengunggah file backup/media ke folder Google Drive privat melalui Google Apps Script Webhook
    dengan verifikasi shared secret token (`GDRIVE_WEBHOOK_SECRET`).
    """
    import requests

    if not GDRIVE_FOLDER_ID:
        logger.error("GDRIVE_BACKUP_FOLDER_ID belum diatur di file .env.")
        return None
    if not GDRIVE_WEBHOOK_SECRET:
        logger.warning(
            "[PERINGATAN KEAMANAN] GDRIVE_WEBHOOK_SECRET belum diatur di .env. "
            "Segera pasang shared secret token di .env dan Apps Script agar Webhook terlindungi!"
        )

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    mime = "application/octet-stream" if zip_path.name.lower().endswith(".enc") else "application/zip"
    logger.info(f"Mengunggah {zip_path.name} ({size_mb:.2f} MB) via Google Apps Script Webhook...")
    try:
        with open(zip_path, "rb") as f:
            b64_content = base64.b64encode(f.read()).decode("utf-8")

        payload = {
            "action": "upload",
            "webhook_secret": GDRIVE_WEBHOOK_SECRET,
            "filename": zip_path.name,
            "folder_id": GDRIVE_FOLDER_ID,
            "mime_type": mime,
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
                err_detail = str(res_data.get("message", res_data))
                globals()["_LAST_UPLOAD_ERROR"] = f"Webhook menolak unggahan: {err_detail}"
                logger.error(f"Gagal upload via Webhook: {err_detail}")
                return None
            except Exception:
                globals()["_LAST_UPLOAD_ERROR"] = "Webhook Apps Script mengembalikan respons non-JSON (pastikan deployment Apps Script v3 aktif)."
                logger.error(globals()["_LAST_UPLOAD_ERROR"])
                return None
        globals()["_LAST_UPLOAD_ERROR"] = f"Webhook Google Apps Script mengembalikan status HTTP {response.status_code}"
        logger.error(globals()["_LAST_UPLOAD_ERROR"])
        return None
    except Exception as e:
        globals()["_LAST_UPLOAD_ERROR"] = f"Error saat mengunggah via Webhook: {e}"
        logger.error(globals()["_LAST_UPLOAD_ERROR"])
        return None


def list_via_apps_script_webhook(webhook_url, folder_id=None):
    """
    Memindai isi folder Google Drive PRIVAT melalui Apps Script Webhook v3
    menggunakan autentikasi `GDRIVE_WEBHOOK_SECRET`.
    """
    import requests

    fid = folder_id or GDRIVE_FOLDER_ID
    if not webhook_url or not fid:
        return []

    payload = {
        "action": "list",
        "webhook_secret": GDRIVE_WEBHOOK_SECRET,
        "folder_id": fid,
    }
    try:
        response = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=45,
            allow_redirects=True,
        )
        if response.status_code != 200:
            logger.warning(f"Webhook list mengembalikan HTTP {response.status_code}")
            return []
        res_data = response.json()
        if res_data.get("status") != "success":
            logger.warning(f"Webhook list ditolak/gagal: {res_data.get('message', res_data)}")
            return []
        items = []
        for f in res_data.get("files", []):
            mod_iso = f.get("modifiedTime") or f.get("modified_time") or ""
            items.append({
                "id": f["id"],
                "name": f["name"],
                "modified_time": mod_iso,
                "modified_label": mod_iso[:19].replace("T", " ") if mod_iso else "",
                "size_bytes": int(f.get("size") or 0),
                "source": "gdrive_webhook_private",
                "url": f.get("url") or f"https://drive.google.com/file/d/{f['id']}/view",
            })
        return items
    except Exception as e:
        logger.warning(f"Gagal listing folder via Apps Script Webhook: {e}")
        return []


def download_via_apps_script_webhook(webhook_url, file_id, dest_path, folder_id=None):
    """
    Mengunduh satu file dari folder Google Drive PRIVAT melalui Apps Script Webhook v3
    menggunakan autentikasi `GDRIVE_WEBHOOK_SECRET` (file diverifikasi berada di folder target).
    """
    import requests

    fid = folder_id or GDRIVE_FOLDER_ID
    if not webhook_url or not fid or not file_id:
        return False

    payload = {
        "action": "download",
        "webhook_secret": GDRIVE_WEBHOOK_SECRET,
        "folder_id": fid,
        "file_id": file_id,
    }
    try:
        response = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=240,
            allow_redirects=True,
        )
        if response.status_code != 200:
            logger.warning(f"Webhook download mengembalikan HTTP {response.status_code} untuk {file_id}")
            return False
        res_data = response.json()
        if res_data.get("status") != "success" or not res_data.get("content_base64"):
            logger.warning(f"Webhook download gagal untuk {file_id}: {res_data.get('message', 'tanpa konten')}")
            return False
        raw_bytes = base64.b64decode(res_data["content_base64"])
        dest_path = Path(dest_path)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = dest_path.with_suffix(dest_path.suffix + ".part")
        tmp_file.write_bytes(raw_bytes)
        tmp_file.replace(dest_path)
        return dest_path.exists() and dest_path.stat().st_size > 0
    except Exception as e:
        logger.warning(f"Gagal mengunduh {file_id} via Apps Script Webhook: {e}")
        return False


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
    """
    Mengunggah satu file arsip backup (.zip / .zip.enc) ke folder Google Drive PRIVAT
    dengan prioritas jalur terautentikasi:
    1. Google Drive API resmi (Service Account / OAuth2)
    2. Google Apps Script Webhook + Secret Token
    3. Google Drive for Desktop Local Sync
    4. gdrive CLI
    """
    global _LAST_UPLOAD_ERROR
    reload_env_if_changed()
    _LAST_UPLOAD_ERROR = ""

    svc = service or get_gdrive_service(allow_interactive_oauth=False)
    if svc:
        resp = upload_to_gdrive(svc, zip_path)
        if resp:
            return resp

    if GDRIVE_WEBHOOK_URL:
        resp = upload_via_apps_script_webhook(GDRIVE_WEBHOOK_URL, zip_path)
        if resp:
            return resp

    if GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
        resp = upload_via_local_sync(GDRIVE_LOCAL_SYNC_PATH, zip_path)
        if resp:
            return resp

    resp = upload_via_gdrive_cli(zip_path)
    if resp:
        return resp

    if not _LAST_UPLOAD_ERROR:
        _LAST_UPLOAD_ERROR = (
            "Tidak ada jalur unggah Google Drive yang aktif (periksa GDRIVE_WEBHOOK_URL & "
            "GDRIVE_WEBHOOK_SECRET di .env, atau pasang service_account.json / token.json)."
        )
        logger.error(_LAST_UPLOAD_ERROR)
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

        upload_target_path = chunk_path
        upload_archive_name = chunk_name
        encrypted_chunk_path = None
        try:
            with zipfile.ZipFile(chunk_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for it in chunk_items:
                    zf.write(it["abs_path"], f"media/{it['rel_path']}")
                zf.writestr("media_chunk_info.json", json.dumps(chunk_info, indent=2))

            if is_encryption_enabled():
                encrypted_chunk_path = encrypt_file_aes_gcm(chunk_path)
                upload_target_path = encrypted_chunk_path
                upload_archive_name = encrypted_chunk_path.name

            resp = upload_archive_any_channel(upload_target_path, service=service)
            if resp and resp.get("id"):
                gid = resp["id"]
                gurl = resp.get("webViewLink", f"https://drive.google.com/file/d/{gid}/view?usp=drivesdk")
                arch_meta = {
                    "filename": upload_archive_name,
                    "encrypted": is_encryption_enabled(),
                    "mode": mode_label,
                    "part": idx,
                    "total_parts": len(chunks),
                    "file_count": len(chunk_items),
                    "pdf_count": c_pdf,
                    "image_count": c_img,
                    "other_count": c_oth,
                    "size_bytes": upload_target_path.stat().st_size,
                    "gdrive_file_id": gid,
                    "gdrive_url": gurl,
                    "uploaded_at": datetime.datetime.now().isoformat(),
                }
                known_archives.append(arch_meta)
                uploaded_archives_this_run.append(upload_archive_name)
                uploaded_files_count += len(chunk_items)

                for it in chunk_items:
                    scanned[it["rel_path"]] = {
                        "size": it["size"],
                        "mtime_ns": it["mtime_ns"],
                        "sha256": it["sha256"],
                        "category": it["category"],
                        "archive_name": upload_archive_name,
                        "gdrive_file_id": gid,
                    }
                pct = 40 + int((idx / max(len(chunks), 1)) * 35)
                update_job_status(
                    progress=pct,
                    append_log=f"Media {idx}/{len(chunks)} ({upload_archive_name}) terunggah ({len(chunk_items)} file: {c_pdf} PDF, {c_img} Foto).",
                )
            else:
                failed_chunks += 1
                logger.error(f"Gagal mengunggah paket media {upload_archive_name} ke Google Drive.")
        finally:
            for tmp_p in (chunk_path, encrypted_chunk_path):
                try:
                    if tmp_p and tmp_p.exists():
                        tmp_p.unlink()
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

    sqlite_path = BASE_DIR / "db.sqlite3"
    sqlite_included = False
    if (USE_SQLITE or not mariadb_success) and sqlite_path.exists() and sqlite_path.stat().st_size > 0:
        files_to_pack.append((sqlite_path, "db.sqlite3"))
        sqlite_included = True
        logger.info(f"Menyertakan salinan SQLite: db.sqlite3 ({sqlite_path.stat().st_size / (1024*1024):.2f} MB)")

    if not files_to_pack:
        logger.error("Tidak ada file database yang dapat dibackup!")
        return None

    metadata = {
        "app": "SADEWA - Asrama BP3 Curug",
        "timestamp": now.isoformat(),
        "database_mariadb": DB_NAME if mariadb_success else None,
        "sqlite_included": sqlite_included,
        "hostname": os.getenv("COMPUTERNAME", "UNKNOWN"),
        "files": [name for _, name in files_to_pack],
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

    logger.info(f"Mengompresi ke file archive: {zip_filename}...")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for file_path, arcname in files_to_pack:
            zipf.write(file_path, arcname)

    for tmp in (temp_sql_path, metadata_path, manifest_path):
        if tmp and tmp.exists():
            try:
                tmp.unlink()
            except Exception:
                pass

    if is_encryption_enabled():
        enc_path = encrypt_file_aes_gcm(zip_path)
        try:
            zip_path.unlink()
        except Exception:
            pass
        enc_size_mb = enc_path.stat().st_size / (1024 * 1024)
        logger.info(f"Backup archive terenkripsi AES-256-GCM selesai: {enc_path.name} ({enc_size_mb:.2f} MB)")
        return enc_path

    logger.warning(
        "[PERINGATAN KEAMANAN] BACKUP_ENCRYPTION_KEY belum diatur di .env — arsip backup dibuat tanpa enkripsi!"
    )
    zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
    logger.info(f"Backup archive lokal selesai: {zip_filename} ({zip_size_mb:.2f} MB)")
    return zip_path


def cleanup_local_backups():
    """Menghapus file backup lokal (.zip / .zip.enc) yang lebih lama dari LOCAL_RETENTION_DAYS hari."""
    cutoff = datetime.datetime.now() - datetime.timedelta(days=LOCAL_RETENTION_DAYS)
    count_deleted = 0
    for pattern in ("sadewa_backup_*.zip", "sadewa_backup_*.zip.enc"):
        for zip_file in BACKUP_DIR.glob(pattern):
            file_mtime = datetime.datetime.fromtimestamp(zip_file.stat().st_mtime)
            if file_mtime < cutoff:
                try:
                    zip_file.unlink()
                    count_deleted += 1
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
        ).execute()
        files = results.get("files", [])
        if len(files) > GDRIVE_RETENTION_COUNT:
            for f in files[GDRIVE_RETENTION_COUNT:]:
                try:
                    service.files().delete(fileId=f["id"]).execute()
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"Gagal memeriksa retensi file di Google Drive: {e}")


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
    Mengambil daftar seluruh file di folder Google Drive target (PRIVAT) melalui jalur terautentikasi:
    1. Google Drive API resmi (Service Account / OAuth2)
    2. Google Apps Script Webhook v3 + GDRIVE_WEBHOOK_SECRET (bekerja pada folder privat!)
    3. Google Drive Desktop Local Sync (jika dikonfigurasi)
    4. Public embeddedfolderview HANYA jika GDRIVE_ALLOW_PUBLIC_FALLBACK=True (nonaktif secara default)
    """
    fid = folder_id or GDRIVE_FOLDER_ID
    if not fid:
        logger.error("GDRIVE_BACKUP_FOLDER_ID belum dikonfigurasi di file .env.")
        return []
    files = []

    # Jalur 1: Drive API resmi (Service Account / OAuth2)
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
            logger.warning(f"Gagal listing via Drive API, mencoba jalur terautentikasi berikutnya: {e}")

    # Jalur 2: Authenticated Apps Script Webhook v3 (bekerja pada folder Privat!)
    if GDRIVE_WEBHOOK_URL:
        files = list_via_apps_script_webhook(GDRIVE_WEBHOOK_URL, folder_id=fid)
        if files:
            return files

    # Jalur 3: Google Drive Desktop Local Sync
    if GDRIVE_LOCAL_SYNC_PATH and Path(GDRIVE_LOCAL_SYNC_PATH).exists():
        sync_dir = Path(GDRIVE_LOCAL_SYNC_PATH)
        candidates = list(sync_dir.glob("sadewa_*.zip")) + list(sync_dir.glob("sadewa_*.zip.enc"))
        for p in sorted(candidates, key=lambda x: x.stat().st_mtime, reverse=True):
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
        if files:
            return files

    # Jalur 4 (NONAKTIF secara default): Public embeddedfolderview hanya jika diizinkan eksplisit
    if GDRIVE_ALLOW_PUBLIC_FALLBACK:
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
            logger.warning(f"Gagal memindai folder Google Drive publik: {e}")

    return files


def download_gdrive_file(file_id, dest_path, service=None, local_sync_name=None, retries=3):
    """
    Mengunduh satu file dari folder Google Drive PRIVAT ke `dest_path` secara aman & terautentikasi:
    1. Google Drive Desktop Local Sync (jika tersedia)
    2. Google Drive API resmi (Service Account / OAuth2)
    3. Google Apps Script Webhook v3 + GDRIVE_WEBHOOK_SECRET (bekerja pada folder privat!)
    4. Direct HTTPS publik HANYA jika GDRIVE_ALLOW_PUBLIC_FALLBACK=True (nonaktif secara default)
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

    # Jalur 1: Drive API resmi (Service Account / OAuth2)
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
            logger.warning(f"Unduh via Drive API gagal untuk {file_id}, mencoba jalur berikutnya: {e}")

    # Jalur 2: Authenticated Apps Script Webhook v3 (bekerja pada folder Privat!)
    if GDRIVE_WEBHOOK_URL:
        for attempt in range(1, min(retries, 2) + 1):
            if download_via_apps_script_webhook(GDRIVE_WEBHOOK_URL, file_id, dest_path):
                return True
            if attempt < min(retries, 2):
                time.sleep(2)

    if not GDRIVE_ALLOW_PUBLIC_FALLBACK:
        logger.error(
            f"Gagal mengunduh file {file_id} dari folder Google Drive Privat. "
            "Pastikan Service Account/OAuth2 terpasang atau Apps Script v3 + GDRIVE_WEBHOOK_SECRET telah diterapkan."
        )
        return False

    # Jalur 3 (NONAKTIF secara default): Direct HTTPS publik hanya jika diizinkan eksplisit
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
    """Membaca metadata.json, daftar file SQL, dan media_manifest.json dari arsip `.zip` maupun `.zip.enc`."""
    info = {
        "valid_zip": False,
        "encrypted": is_encrypted_archive(zip_path),
        "decrypt_error": "",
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
        with open_archive_as_zipfile(zip_path) as zf:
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
    except ValueError as ve:
        info["decrypt_error"] = str(ve)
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
        if not (low.endswith(".zip") or low.endswith(".zip.enc")):
            continue
        item_base = dict(f)
        item_base["is_encrypted"] = low.endswith(".zip.enc")
        if low.startswith("sadewa_backup_"):
            db_backups.append(item_base)
        elif low.startswith("sadewa_media_") and "_full_part" in low:
            # Parse batch timestamp & nomor part (.zip atau .zip.enc)
            m_part = re.search(r"sadewa_media_(.+?)_full_part(\d+)_of_(\d+)\.zip(?:\.enc)?$", name, re.I)
            item_base["batch"] = m_part.group(1) if m_part else ""
            item_base["part"] = int(m_part.group(2)) if m_part else 0
            item_base["total_parts"] = int(m_part.group(3)) if m_part else 0
            media_full.append(item_base)
        elif low.startswith("sadewa_media_"):
            media_delta.append(item_base)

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
                item["is_encrypted"] = item.get("is_encrypted") or zinfo.get("encrypted", False)
                item["decrypt_error"] = zinfo.get("decrypt_error", "")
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

    with open_archive_as_zipfile(zip_path) as zf:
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
    in_process_migrations=False,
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
        err_detail = f" ({zinfo['decrypt_error']})" if zinfo.get("decrypt_error") else ""
        msg = f"File yang diunduh ({selected_backup['name']}) bukan arsip backup yang valid atau gagal didekripsi{err_detail}."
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
            with open_archive_as_zipfile(db_zip_path) as zf:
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
            if in_process_migrations:
                result_summary["migrations_ok"] = run_django_migrations(prefer_in_process=True)
            else:
                result_summary["migrations_ok"] = run_django_migrations()
            if result_summary["migrations_ok"]:
                update_job_status(append_log="Sinkronisasi migrasi Django pasca-recall berhasil.")
            else:
                update_job_status(
                    append_log="[PERINGATAN] Sinkronisasi migrasi Django belum sepenuhnya selesai. Periksa backup.log."
                )

        if result_summary["db_restored"]:
            try:
                from django.db import connections
                for conn in connections.all():
                    if not getattr(conn, "in_atomic_block", False):
                        conn.close()
            except Exception:
                pass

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

    migration_warn = bool(result_summary["db_restored"] and run_migrations and not result_summary["migrations_ok"])
    final_msg = (
        f"Recall Google Drive selesai! Database: {'OK' if result_summary['db_restored'] else 'Dilewati'}"
        f"{' (PERINGATAN: migrasi belum sinkron)' if migration_warn else ''} | "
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
        status="success" if (result_summary["media_errors"] == 0 and not migration_warn) else "warning",
        progress=100,
        step="Selesai" if not migration_warn else "Selesai dengan Peringatan",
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
    if not (BACKUP_NOTIFY_WA and FONNTE_TOKEN and OPERATOR_WA):
        return
    import requests

    now_str = datetime.datetime.now().strftime("%d-%m-%Y %H:%M WIB")
    size_mb = zip_path.stat().st_size / (1024 * 1024) if zip_path and zip_path.exists() else 0

    media_line = ""
    if media_summary and isinstance(media_summary, dict):
        media_line = (
            f"Media Tersinkron: {media_summary.get('total_files', 0)} file "
            f"({media_summary.get('pdf_count', 0)} PDF, {media_summary.get('image_count', 0)} Foto, "
            f"{media_summary.get('total_size_mb', 0)} MB)\n"
        )

    if success:
        pesan = (
            f"*Laporan Backup Lengkap SADEWA (DB + PDF & Foto)*\n"
            f"Status: *SUKSES*\n"
            f"Waktu: {now_str}\n"
            f"File DB: {zip_path.name} ({size_mb:.2f} MB)\n"
            f"{media_line}"
            f"Tujuan: Google Drive SADEWA\n"
        )
        if gdrive_link:
            pesan += f"Link: {gdrive_link}\n"
    else:
        pesan = (
            f"*Laporan Backup SADEWA*\n"
            f"Status: *PERINGATAN / GAGAL UPLOAD DRIVE*\n"
            f"Waktu: {now_str}\n"
            f"Catatan: File lokal dibuat ({zip_path.name if zip_path else 'Gagal'}), tetapi gagal tersinkron ke Google Drive."
        )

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


def record_sync_state(zip_path, file_id=None, gdrive_link=None, media_summary=None):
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
            "media_summary": media_summary or {},
        }
        STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as e:
        logger.warning(f"Gagal menyimpan state sinkronisasi Drive: {e}")


def is_backup_due(max_age_hours=None):
    """Mengecek apakah sudah waktunya menjalankan backup otomatis ke Google Drive."""
    interval_hours = max_age_hours if max_age_hours is not None else AUTO_BACKUP_INTERVAL_HOURS
    if not STATE_FILE.exists():
        return True
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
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


# =============================================================================
# PROSES BACKUP UTAMA & CLI ENTRYPOINT
# =============================================================================

def run_backup(include_media=True, force_full_media=False):
    """Menjalankan backup lengkap (Database + Media PDF/Foto) dan unggah ke Google Drive."""
    reload_env_if_changed()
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
            reason = f" Penyebab: {_LAST_UPLOAD_ERROR}" if _LAST_UPLOAD_ERROR else ""
            warn_msg = f"Backup lokal sukses ({zip_path.name}), namun gagal mengunggah ke Google Drive.{reason}"
            logger.info("   " + warn_msg)
            update_job_status(status="warning", progress=100, step="Peringatan", message=warn_msg, append_log=warn_msg)
        logger.info("=" * 65)
        return 0 if upload_success else 2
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
    parser.add_argument("--oauth-login", action="store_true",
                        help="Lakukan otorisasi interaktif OAuth2 Google Drive (credentials.json -> token.json)")
    parser.add_argument("--no-safety-backup", action="store_true",
                        help="Saat --restore, lewati pembuatan safety backup SQL lokal")
    parser.add_argument("--no-migrate", action="store_true",
                        help="Saat --restore, lewati jalankan manage.py migrate otomatis")

    args = parser.parse_args(argv)

    # Mode 0: Otorisasi OAuth2 interaktif satu kali
    if args.oauth_login:
        svc = get_gdrive_service(allow_interactive_oauth=True)
        if svc:
            print("[SUKSES] Otorisasi Google Drive API (OAuth2) berhasil! Token tersimpan di token.json.")
            return 0
        print(
            "[GAGAL] Tidak dapat melakukan otorisasi OAuth2. Pastikan file credentials.json "
            "dari Google Cloud Console sudah diletakkan di folder SADEWA."
        )
        return 1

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
    Memastikan database + media PDF & foto otomatis terbackup ke Google Drive secara berkala.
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
                    logger.info("[AUTO-SCHEDULER] Jadwal backup otomatis jatuh tempo. Menjalankan backup lengkap ke Google Drive...")
                    run_backup(include_media=True, force_full_media=False)
            except Exception as exc:
                logger.warning(f"[AUTO-SCHEDULER] Kendala saat menjalankan auto-backup: {exc}")
            time.sleep(1800)

    t = threading.Thread(target=_worker, name="SadewaGDriveAutoBackup", daemon=True)
    t.start()


if __name__ == "__main__":
    sys.exit(main())
