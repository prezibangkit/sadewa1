"""
Script Restore Backup SADEWA (Database + Media PDF & Foto/Gambar)

Mendukung nama file rotasi mingguan (sadewa_backup_01_Senin_1200.zip, sadewa_media_base_*.zip,
sadewa_media_delta_*.zip) maupun format timestamp lama (sadewa_backup_YYYYMMDD_*.zip).

Cara pakai:
1. Unduh file backup dari Google Drive ke satu folder (misal: D:\\restore_sadewa\\):
   - File DB terbaru (atau semua sadewa_backup_*.zip — script otomatis memilih yang paling baru)
   - Semua file media: sadewa_media_*.zip
2. Preview isi backup (aman, tidak mengubah apapun):
   python restore_backup.py --source "D:\\restore_sadewa"
3. Restore seluruh PDF & foto/gambar ke folder media/:
   python restore_backup.py --source "D:\\restore_sadewa" --restore-media --apply
4. Restore database MariaDB dari backup terbaru:
   python restore_backup.py --source "D:\\restore_sadewa" --restore-db --apply
5. Restore keduanya sekaligus (DB + seluruh PDF & foto/gambar):
   python restore_backup.py --source "D:\\restore_sadewa" --restore-db --restore-media --apply
"""

import os
import sys
import glob
import json
import shutil
import zipfile
import argparse
import tempfile
import datetime
import subprocess
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MEDIA_DIR = (BASE_DIR / "media").resolve()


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


def find_mysql():
    exe = shutil.which("mysql")
    if exe:
        return exe
    patterns = [
        r"C:\Program Files\MariaDB*\bin\mysql.exe",
        r"C:\Program Files (x86)\MariaDB*\bin\mysql.exe",
        r"C:\Program Files\MySQL\MySQL Server *\bin\mysql.exe",
        r"C:\Program Files (x86)\MySQL\MySQL Server *\bin\mysql.exe",
        r"C:\xampp\mysql\bin\mysql.exe",
        r"C:\laragon\bin\mysql\*\bin\mysql.exe",
    ]
    for pattern in patterns:
        matches = glob.glob(pattern)
        if matches:
            matches.sort(reverse=True)
            return matches[0]
    return None


def _read_zip_timestamp(zp, json_member):
    """Membaca timestamp ISO dari JSON internal ZIP (.zip / .zip.enc), fallback ke mtime file."""
    import backup_database
    try:
        with backup_database.open_archive_as_zipfile(zp) as zf:
            if json_member in zf.namelist():
                data = json.loads(zf.read(json_member).decode("utf-8"))
                ts = data.get("timestamp")
                if ts:
                    return datetime.datetime.fromisoformat(ts).timestamp(), data
    except Exception:
        pass
    return zp.stat().st_mtime, {}


def sort_db_archives(db_zips):
    """Mengurutkan arsip DB dari terlama ke terbaru berdasarkan metadata.json['timestamp']."""
    return sorted(db_zips, key=lambda p: (_read_zip_timestamp(p, "metadata.json")[0], p.name))


def sort_media_archives(media_zips):
    """
    Mengurutkan arsip media agar:
      1. Arsip baseline (base / full) selalu diekstrak LEBIH DULU
      2. Arsip delta diekstrak SETELAHNYA sesuai urutan kronologis (timestamp terbaru menimpa versi lama)
    """
    def _key(p):
        ts, info = _read_zip_timestamp(p, "media_chunk_info.json")
        mode = info.get("mode", "")
        if not mode:
            lower = p.name.lower()
            if "_base" in lower or "_full" in lower:
                mode = "base"
            else:
                mode = "delta"
        is_delta = 1 if mode == "delta" else 0
        part_idx = int(info.get("part_index", 0) or 0)
        return (is_delta, ts, part_idx, p.name)

    return sorted(media_zips, key=_key)


def restore_media_archives(media_zips, apply_changes=False):
    if not media_zips:
        print("[INFO] Tidak ada file sadewa_media_*.zip ditemukan.")
        return 0

    media_zips = sort_media_archives(media_zips)
    print(f"\n=== RESTORE MEDIA ({len(media_zips)} arsip ZIP) ===")
    total_extracted = 0

    import backup_database
    for zp in media_zips:
        with backup_database.open_archive_as_zipfile(zp) as zf:
            members = [m for m in zf.namelist() if m.startswith("media/") and not m.endswith("/")]
            print(f"  - {zp.name}: {len(members)} file media")
            if not apply_changes:
                total_extracted += len(members)
                continue

            for member in members:
                target_path = (BASE_DIR / member).resolve()
                if MEDIA_DIR not in target_path.parents:
                    print(f"    [SKIP-UNSAFE] Path tidak valid di arsip: {member}")
                    continue
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member, "r") as src, open(target_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                total_extracted += 1

    if apply_changes:
        print(f"[SUKSES] Total {total_extracted} file media (PDF/foto/gambar) berhasil dipulihkan ke {MEDIA_DIR}")
    else:
        print(f"[PREVIEW] {total_extracted} file media siap dipulihkan (tambahkan --apply untuk mengeksekusi).")
    return total_extracted


def restore_database_archive(db_zip, apply_changes=False):
    if not db_zip or not db_zip.exists():
        print("[INFO] Tidak ada file sadewa_backup_*.zip ditemukan.")
        return False

    import backup_database
    print(f"\n=== RESTORE DATABASE ({db_zip.name}) ===")
    with backup_database.open_archive_as_zipfile(db_zip) as zf:
        sql_names = [n for n in zf.namelist() if n.endswith(".sql")]
        if "metadata.json" in zf.namelist():
            meta = json.loads(zf.read("metadata.json").decode("utf-8"))
            print(f"  Waktu Backup : {meta.get('timestamp')}")
            if meta.get("weekly_slot_tag"):
                print(f"  Slot Mingguan: {meta.get('weekly_slot_tag')}")
            print(f"  Database     : {meta.get('database_mariadb')}")
            mb = meta.get("media_backup", {})
            if mb.get("enabled"):
                print(
                    f"  Info Media   : {mb.get('total_files')} file "
                    f"({mb.get('pdf_count')} PDF, {mb.get('image_count')} foto/gambar, {mb.get('total_size_mb')} MB)"
                )

        if not sql_names:
            print("[ERROR] File .sql tidak ditemukan di dalam arsip backup!")
            return False

        sql_member = sql_names[0]
        print(f"  File SQL     : {sql_member}")

        if not apply_changes:
            print("[PREVIEW] Database siap diimpor (tambahkan --restore-db --apply untuk mengeksekusi).")
            return True

        mysql_exe = find_mysql()
        if not mysql_exe:
            print("[ERROR] mysql.exe tidak ditemukan di sistem! Silakan impor SQL secara manual.")
            return False

        env = load_env()
        db_name = env.get("DB_NAME", os.getenv("DB_NAME", "sadewa_db"))
        db_user = env.get("DB_USER", os.getenv("DB_USER", "root"))
        db_pass = env.get("DB_PASSWORD", os.getenv("DB_PASSWORD", ""))
        db_host = env.get("DB_HOST", os.getenv("DB_HOST", "127.0.0.1"))
        db_port = env.get("DB_PORT", os.getenv("DB_PORT", "3306"))

        sub_env = os.environ.copy()
        if db_pass:
            sub_env["MYSQL_PWD"] = db_pass

        with tempfile.TemporaryDirectory() as td:
            sql_path = Path(td) / Path(sql_member).name
            with zf.open(sql_member, "r") as src, open(sql_path, "wb") as dst:
                shutil.copyfileobj(src, dst)

            cmd = [
                mysql_exe,
                f"-h{db_host}",
                f"-P{db_port}",
                f"-u{db_user}",
                "--default-character-set=utf8mb4",
                db_name,
            ]
            print(f"  Mengimpor {sql_path.name} ke database '{db_name}'...")
            with open(sql_path, "rb") as f_in:
                res = subprocess.run(cmd, stdin=f_in, stderr=subprocess.PIPE, env=sub_env)
            if res.returncode == 0:
                print(f"[SUKSES] Database '{db_name}' berhasil dipulihkan dari {db_zip.name}!")
                print("  Menjalankan sinkronisasi migrasi Django pasca-restore...")
                if backup_database.run_django_migrations():
                    print("[SUKSES] Migrasi Django pasca-restore selesai sinkron.")
                else:
                    print("[PERINGATAN] Migrasi Django pasca-restore memerlukan perhatian. Jalankan manage.py migrate.")
                return True
            print(f"[ERROR] Gagal mengimpor SQL: {res.stderr.decode('utf-8', errors='ignore')}")
            return False


def main():
    parser = argparse.ArgumentParser(description="Restore Backup Database & Media (PDF/Foto) SADEWA")
    parser.add_argument(
        "--source",
        default=str(BASE_DIR / "backups"),
        help="Folder tempat file sadewa_backup_*.zip dan sadewa_media_*.zip berada.",
    )
    parser.add_argument("--db-zip", default="", help="Path spesifik file sadewa_backup_*.zip (opsional).")
    parser.add_argument("--restore-media", action="store_true", help="Pulihkan seluruh PDF & foto/gambar ke media/.")
    parser.add_argument("--restore-db", action="store_true", help="Pulihkan database MariaDB dari arsip SQL.")
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Eksekusi restore sebenarnya (tanpa flag ini hanya mode preview/dry-run).",
    )
    args = parser.parse_args()

    src_dir = Path(args.source)
    if not src_dir.exists():
        print(f"[ERROR] Folder sumber tidak ditemukan: {src_dir}")
        return 1

    db_zips = sort_db_archives(list(src_dir.glob("sadewa_backup_*.zip")) + list(src_dir.glob("sadewa_backup_*.zip.enc")))
    media_zips = list(src_dir.glob("sadewa_media_*.zip")) + list(src_dir.glob("sadewa_media_*.zip.enc"))

    selected_db_zip = Path(args.db_zip) if args.db_zip else (db_zips[-1] if db_zips else None)

    print("=" * 64)
    print("   SADEWA - RESTORE BACKUP (DATABASE + PDF & FOTO/GAMBAR)")
    print(f"   Folder Sumber : {src_dir.resolve()}")
    print(f"   Mode          : {'EKSEKUSI (--apply)' if args.apply else 'PREVIEW (Dry-Run)'}")
    print("=" * 64)

    do_db = args.restore_db or (not args.restore_db and not args.restore_media)
    do_media = args.restore_media or (not args.restore_db and not args.restore_media)

    if do_db:
        restore_database_archive(selected_db_zip, apply_changes=(args.apply and args.restore_db))
    if do_media:
        restore_media_archives(media_zips, apply_changes=(args.apply and args.restore_media))

    return 0


if __name__ == "__main__":
    sys.exit(main())
