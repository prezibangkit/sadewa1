"""
Layanan Recall (Pemulihan Selektif) Rekap Presensi Petugas (AttendanceSession + Foto Presensi)
langsung dari arsip backup Database & Media di Google Drive tanpa menimpa tabel lain.
"""

import datetime
import json
import logging
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

import backup_database
from .models import AttendanceSession

logger = logging.getLogger("SADEWA_ATTENDANCE_RECALL")


# =============================================================================
# PARSER SQL DUMP MARIADB / MYSQL & FALLBACK SQLITE
# =============================================================================

_SQL_UNESCAPE_MAP = {
    "0": "\0",
    "b": "\b",
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "Z": "\x1a",
    "\\": "\\",
    "'": "'",
    '"': '"',
}


def _extract_table_columns_from_sql(sql_text, table_name):
    """Membaca daftar nama kolom berurutan dari pernyataan `CREATE TABLE` di dump SQL."""
    pattern = re.compile(
        rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?{re.escape(table_name)}`?\s*\((.*?)\)\s*ENGINE=",
        re.I | re.S,
    )
    m = pattern.search(sql_text)
    if not m:
        # Fallback tanpa klausa ENGINE=
        pattern_alt = re.compile(
            rf"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?{re.escape(table_name)}`?\s*\((.*?)\)\s*;",
            re.I | re.S,
        )
        m = pattern_alt.search(sql_text)
    if not m:
        return []

    body = m.group(1)
    cols = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith((
            "PRIMARY ", "UNIQUE ", "KEY ", "INDEX ", "FULLTEXT ", "SPATIAL ",
            "CONSTRAINT ", "FOREIGN ", "CHECK ", ")",
        )):
            continue
        col_match = re.match(r"^`([^`]+)`", line)
        if col_match:
            cols.append(col_match.group(1))
    return cols


def _parse_sql_values_block(values_text):
    """
    Mem-parsing bagian VALUES dari pernyataan INSERT INTO MariaDB/MySQL menjadi
    list of tuple Python secara akurat (aman terhadap koma, tanda kurung, titik koma,
    kutip tunggal, dan escape sequence di dalam string).
    """
    rows = []
    n = len(values_text)
    i = 0

    while i < n:
        # Cari pembuka tuple '('
        while i < n and values_text[i] != "(":
            if values_text[i] == ";":
                return rows
            i += 1
        if i >= n:
            break
        i += 1  # lewati '('

        row = []
        while i < n:
            # Lewati spasi/newline sebelum nilai
            while i < n and values_text[i] in " \t\r\n":
                i += 1
            if i >= n:
                break

            ch = values_text[i]
            if ch == ")":
                i += 1
                break

            if ch == "'":
                # String literal dengan escape backslash atau ''
                i += 1
                buf = []
                while i < n:
                    c = values_text[i]
                    if c == "\\":
                        if i + 1 < n:
                            nxt = values_text[i + 1]
                            buf.append(_SQL_UNESCAPE_MAP.get(nxt, nxt))
                            i += 2
                        else:
                            buf.append("\\")
                            i += 1
                    elif c == "'":
                        if i + 1 < n and values_text[i + 1] == "'":
                            buf.append("'")
                            i += 2
                        else:
                            i += 1
                            break
                    else:
                        buf.append(c)
                        i += 1
                row.append("".join(buf))
            else:
                # Token non-string: NULL, angka, hex, dll.
                start = i
                while i < n and values_text[i] not in ",)":
                    i += 1
                raw_tok = values_text[start:i].strip()
                upper_tok = raw_tok.upper()
                if upper_tok == "NULL" or raw_tok == "":
                    row.append(None)
                else:
                    try:
                        if "." in raw_tok:
                            row.append(float(raw_tok))
                        else:
                            row.append(int(raw_tok))
                    except ValueError:
                        row.append(raw_tok)

            # Lewati spasi setelah nilai
            while i < n and values_text[i] in " \t\r\n":
                i += 1
            if i < n and values_text[i] == ",":
                i += 1
            elif i < n and values_text[i] == ")":
                i += 1
                break

        rows.append(row)

        # Setelah ')', lanjut koma atau selesai ';'
        while i < n and values_text[i] in " \t\r\n":
            i += 1
        if i < n and values_text[i] == ",":
            i += 1
        elif i < n and values_text[i] == ";":
            break

    return rows


def _extract_table_rows_from_sql(sql_text, table_name):
    """
    Mengekstrak seluruh baris dari semua pernyataan `INSERT INTO table_name ... VALUES ...;`
    dan mengembalikannya sebagai list of dict {kolom: nilai}.
    """
    default_cols = _extract_table_columns_from_sql(sql_text, table_name)
    insert_pattern = re.compile(
        rf"INSERT\s+(?:IGNORE\s+)?INTO\s+`?{re.escape(table_name)}`?\s*"
        rf"(?:\(([^)]*)\)\s*)?VALUES\s*",
        re.I,
    )

    records = []
    pos = 0
    n = len(sql_text)
    while pos < n:
        m = insert_pattern.search(sql_text, pos)
        if not m:
            break

        explicit_cols_raw = m.group(1)
        if explicit_cols_raw:
            cols = [c.strip().strip("`").strip() for c in explicit_cols_raw.split(",") if c.strip()]
        else:
            cols = default_cols

        # Temukan akhir statement ';' di luar string literal
        val_start = m.end()
        i = val_start
        in_str = False
        while i < n:
            c = sql_text[i]
            if in_str:
                if c == "\\":
                    i += 2
                    continue
                if c == "'":
                    if i + 1 < n and sql_text[i + 1] == "'":
                        i += 2
                        continue
                    in_str = False
            else:
                if c == "'":
                    in_str = True
                elif c == ";":
                    break
            i += 1

        values_segment = sql_text[val_start:i + 1]
        parsed_rows = _parse_sql_values_block(values_segment)
        for vals in parsed_rows:
            if cols:
                rec = {}
                for idx, col in enumerate(cols):
                    rec[col] = vals[idx] if idx < len(vals) else None
                records.append(rec)
        pos = i + 1

    return records


def _extract_tables_from_sqlite_bytes(sqlite_bytes):
    """Fallback membaca tabel accounts_user & attendance_attendancesession dari db.sqlite3."""
    users = []
    sessions = []
    with tempfile.NamedTemporaryFile(suffix=".sqlite3", delete=False) as tf:
        tf.write(sqlite_bytes)
        tmp_path = tf.name
    try:
        conn = sqlite3.connect(tmp_path)
        conn.row_factory = sqlite3.Row
        cur = conn.cursor()
        try:
            cur.execute("SELECT * FROM accounts_user")
            users = [dict(r) for r in cur.fetchall()]
        except Exception:
            users = []
        try:
            cur.execute("SELECT * FROM attendance_attendancesession")
            sessions = [dict(r) for r in cur.fetchall()]
        except Exception:
            sessions = []
        conn.close()
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass
    return users, sessions


# =============================================================================
# NORMALISASI TANGGAL, WAKTU, DAN PATH FOTO
# =============================================================================

def _normalize_rel_path(val):
    if not val:
        return ""
    s = str(val).strip().replace("\\", "/").lstrip("/")
    if s.startswith("media/"):
        s = s[len("media/"):]
    return s


def _parse_date_value(val):
    if val is None or val == "":
        return None
    if isinstance(val, datetime.date) and not isinstance(val, datetime.datetime):
        return val
    if isinstance(val, datetime.datetime):
        return val.date()
    s = str(val).strip()[:10]
    try:
        return datetime.date.fromisoformat(s)
    except ValueError:
        return None


def _parse_datetime_value(val):
    """
    Mengurai timestamp dari dump SQL MariaDB / SQLite menjadi datetime Python.
    Ketika Django `USE_TZ=True`, nilai naive dari dump database adalah UTC.
    """
    if val is None or val == "":
        return None
    if isinstance(val, datetime.datetime):
        dt = val
    else:
        s = str(val).strip()
        if not s or s.startswith("0000-00-00"):
            return None
        s_iso = s.replace(" ", "T")
        if s_iso.endswith("Z"):
            s_iso = s_iso[:-1] + "+00:00"
        try:
            dt = datetime.datetime.fromisoformat(s_iso)
        except ValueError:
            dt = None
            for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
                try:
                    dt = datetime.datetime.strptime(s, fmt)
                    break
                except ValueError:
                    continue
            if dt is None:
                return None

    if getattr(settings, "USE_TZ", True):
        if timezone.is_naive(dt):
            dt = dt.replace(tzinfo=datetime.timezone.utc)
    else:
        if timezone.is_aware(dt):
            dt = timezone.make_naive(dt, timezone.get_current_timezone())
    return dt


def _format_local_time_label(dt):
    if not dt:
        return ""
    try:
        local_dt = timezone.localtime(dt) if getattr(settings, "USE_TZ", True) and timezone.is_aware(dt) else dt
        return local_dt.strftime("%H:%M:%S")
    except Exception:
        return dt.strftime("%H:%M:%S")


def _format_duration_label(dep_dt, ret_dt):
    if not dep_dt or not ret_dt:
        return ""
    delta = ret_dt - dep_dt
    total_sec = int(delta.total_seconds())
    if total_sec < 0:
        return ""
    hours = total_sec // 3600
    minutes = (total_sec % 3600) // 60
    if hours and minutes:
        return f"{hours} jam {minutes} menit"
    if hours:
        return f"{hours} jam"
    return f"{minutes} menit"


def _make_record_key(username, work_date_str, shift):
    return f"{(username or '').strip().lower()}|{work_date_str}|{(shift or '').strip()}"


# =============================================================================
# EKSTRAKSI DATA PRESENSI DARI ARSIP BACKUP ZIP
# =============================================================================

def extract_attendance_from_backup_zip(zip_path):
    """
    Membaca seluruh data `attendance_attendancesession` (diperkaya info petugas dari
    `accounts_user`), `metadata.json`, dan `media_manifest.json` dari satu arsip backup ZIP
    tanpa mengubah database lokal.
    """
    zip_path = Path(zip_path)
    if not zip_path.exists():
        raise FileNotFoundError(f"File backup tidak ditemukan: {zip_path}")

    zinfo = backup_database._extract_backup_zip_info(zip_path)
    if not zinfo.get("valid_zip"):
        err_detail = f" ({zinfo['decrypt_error']})" if zinfo.get("decrypt_error") else ""
        raise ValueError(f"File arsip bukan backup valid atau gagal didekripsi: {zip_path.name}{err_detail}")

    users_raw = []
    sessions_raw = []

    with backup_database.open_archive_as_zipfile(zip_path) as zf:
        if zinfo.get("sql_files"):
            sql_text = zf.read(zinfo["sql_files"][0]).decode("utf-8", errors="ignore")
            users_raw = _extract_table_rows_from_sql(sql_text, "accounts_user")
            sessions_raw = _extract_table_rows_from_sql(sql_text, "attendance_attendancesession")
        elif zinfo.get("has_sqlite"):
            users_raw, sessions_raw = _extract_tables_from_sqlite_bytes(zf.read("db.sqlite3"))

    user_by_id = {}
    for u in users_raw:
        uid = u.get("id")
        if uid is not None:
            user_by_id[int(uid)] = {
                "id": int(uid),
                "username": str(u.get("username") or "").strip(),
                "full_name": str(u.get("full_name") or "").strip(),
                "phone_wa": str(u.get("phone_wa") or "").strip(),
                "role": str(u.get("role") or "").strip(),
            }

    sessions = []
    for row in sessions_raw:
        work_date = _parse_date_value(row.get("work_date"))
        if not work_date:
            continue
        officer_id = row.get("officer_id")
        u_info = user_by_id.get(int(officer_id)) if officer_id is not None else None
        username = (u_info or {}).get("username") or ""
        full_name = (u_info or {}).get("full_name") or username or f"User #{officer_id}"
        phone_wa = (u_info or {}).get("phone_wa") or ""
        shift = str(row.get("shift") or "").strip()
        work_date_str = work_date.isoformat()

        dep_dt = _parse_datetime_value(row.get("departure_at"))
        ret_dt = _parse_datetime_value(row.get("return_at"))
        created_dt = _parse_datetime_value(row.get("created_at"))

        dep_photo = _normalize_rel_path(row.get("departure_photo"))
        ret_photo = _normalize_rel_path(row.get("return_photo"))

        sessions.append({
            "source_id": int(row["id"]) if row.get("id") is not None else None,
            "record_key": _make_record_key(username or str(officer_id or ""), work_date_str, shift),
            "officer_id": int(officer_id) if officer_id is not None else None,
            "officer_username": username,
            "officer_full_name": full_name,
            "officer_phone_wa": phone_wa,
            "shift": shift,
            "work_date": work_date,
            "work_date_str": work_date_str,
            "departure_at": dep_dt,
            "return_at": ret_dt,
            "departure_time_label": _format_local_time_label(dep_dt),
            "return_time_label": _format_local_time_label(ret_dt),
            "duration_label": _format_duration_label(dep_dt, ret_dt),
            "departure_gps": str(row.get("departure_gps") or "").strip(),
            "return_gps": str(row.get("return_gps") or "").strip(),
            "departure_location": str(row.get("departure_location") or "").strip(),
            "return_location": str(row.get("return_location") or "").strip(),
            "departure_photo": dep_photo,
            "return_photo": ret_photo,
            "notes": str(row.get("notes") or ""),
            "created_at": created_dt,
        })

    # Urutkan terbaru dulu
    def _sort_key(item):
        dep_ts = item["departure_at"].timestamp() if item["departure_at"] else 0.0
        return (item["work_date_str"], dep_ts, item["source_id"] or 0)

    sessions.sort(key=_sort_key, reverse=True)

    return {
        "sessions": sessions,
        "zinfo": zinfo,
        "metadata": zinfo.get("metadata") or {},
        "media_manifest": zinfo.get("media_manifest"),
    }


# =============================================================================
# KATALOG & RESOLUSI BACKUP GOOGLE DRIVE
# =============================================================================

def list_drive_backup_points(include_deep_metadata=True, max_inspect=15):
    """Mengambil daftar titik backup Database dari folder Google Drive SADEWA."""
    catalog = backup_database.inspect_gdrive_catalog(
        include_deep_metadata=include_deep_metadata,
        max_inspect=max_inspect,
    )
    local_hostname = (os.getenv("COMPUTERNAME") or "").strip()
    backups = []
    for b in catalog.get("db_backups", []):
        host = (b.get("hostname") or "").strip()
        backups.append({
            "id": b.get("id", ""),
            "name": b.get("name", ""),
            "timestamp": b.get("timestamp", ""),
            "modified_label": b.get("modified_label", ""),
            "hostname": host,
            "is_local_host": bool(local_hostname and host and host.lower() == local_hostname.lower()),
            "has_media_manifest": bool(b.get("has_media_manifest")),
            "size_kb": b.get("size_kb"),
            "url": b.get("url", ""),
        })
    return {
        "folder_id": catalog.get("folder_id", backup_database.GDRIVE_FOLDER_ID),
        "folder_url": catalog.get("folder_url", f"https://drive.google.com/drive/folders/{backup_database.GDRIVE_FOLDER_ID}"),
        "local_hostname": local_hostname,
        "db_backups": backups,
        "catalog": catalog,
    }


def _resolve_and_download_backup_zip(file_id=None, backup_name=None, prefer_remote_host=False):
    """
    Memilih & mengunduh (atau memakai cache lokal) file backup DB dari Google Drive.
    Mengembalikan tuple `(zip_path, selected_backup_dict, catalog)`.
    """
    service = backup_database.get_gdrive_service(allow_interactive_oauth=False)
    catalog = backup_database.inspect_gdrive_catalog(include_deep_metadata=True, max_inspect=15)
    db_backups = catalog.get("db_backups") or []

    if not db_backups and not file_id:
        raise ValueError("Tidak ditemukan file backup database (sadewa_backup_*.zip) di folder Google Drive.")

    selected = None
    if file_id:
        selected = next((b for b in db_backups if b["id"] == file_id), None)
        if not selected:
            selected = {"id": file_id, "name": backup_name or f"backup_{file_id}.zip"}
    elif backup_name:
        selected = next((b for b in db_backups if b["name"].lower() == backup_name.lower()), None)
        if not selected:
            raise ValueError(f"File backup '{backup_name}' tidak ditemukan di Google Drive.")
    else:
        local_host = (os.getenv("COMPUTERNAME") or "").strip().lower()
        if prefer_remote_host and local_host:
            remote_candidates = [
                b for b in db_backups
                if (b.get("hostname") or "").strip() and (b.get("hostname") or "").strip().lower() != local_host
            ]
            selected = remote_candidates[0] if remote_candidates else db_backups[0]
        else:
            selected = db_backups[0]

    # Gunakan cache meta_ atau selected_ jika sudah tersedia dan valid
    cache_dir = backup_database.RECALL_CACHE_DIR
    cache_dir.mkdir(parents=True, exist_ok=True)
    meta_cache = cache_dir / f"meta_{selected['id']}.zip"
    sel_cache = cache_dir / f"selected_{selected['id']}.zip"

    zip_path = None
    for cand in (sel_cache, meta_cache):
        if backup_database.is_valid_backup_archive(cand):
            zip_path = cand
            break

    if zip_path is None:
        ok = backup_database.download_gdrive_file(
            selected["id"],
            sel_cache,
            service=service,
            local_sync_name=selected.get("name"),
        )
        if not ok or not sel_cache.exists():
            raise RuntimeError(f"Gagal mengunduh file backup {selected.get('name')} dari Google Drive.")
        zip_path = sel_cache

    return zip_path, selected, catalog


# =============================================================================
# PEMBANDINGAN DENGAN DATABASE LOKAL & FILTERING
# =============================================================================

def _build_local_user_lookup():
    UserModel = get_user_model()
    by_username = {}
    by_id = {}
    for u in UserModel.objects.all():
        by_id[u.id] = u
        if u.username:
            by_username[u.username.strip().lower()] = u
    return by_username, by_id


def _match_local_user(rec, by_username, by_id):
    uname = (rec.get("officer_username") or "").strip().lower()
    if uname and uname in by_username:
        return by_username[uname]
    oid = rec.get("officer_id")
    if not uname and oid is not None and oid in by_id:
        return by_id[oid]
    return None


def _dt_equal(dt1, dt2):
    if dt1 is None and dt2 is None:
        return True
    if dt1 is None or dt2 is None:
        return False
    return abs((dt1 - dt2).total_seconds()) < 1.0


def _compare_session_with_local(rec, local_obj):
    """
    Membandingkan satu baris presensi dari Drive dengan baris lokal yang cocok.
    Mengembalikan tuple `(diff_fields, can_enrich_fields)`:
    - `diff_fields`: daftar nama field yang nilainya berbeda antara Drive & lokal
    - `can_enrich_fields`: daftar nama field yang kosong di lokal tetapi terisi di Drive
    """
    diff_fields = []
    can_enrich_fields = []

    checks = [
        ("departure_at", rec["departure_at"], local_obj.departure_at, True),
        ("return_at", rec["return_at"], local_obj.return_at, True),
        ("departure_gps", rec["departure_gps"], (local_obj.departure_gps or "").strip(), False),
        ("return_gps", rec["return_gps"], (local_obj.return_gps or "").strip(), False),
        ("departure_location", rec["departure_location"], (local_obj.departure_location or "").strip(), False),
        ("return_location", rec["return_location"], (local_obj.return_location or "").strip(), False),
        ("departure_photo", rec["departure_photo"], _normalize_rel_path(local_obj.departure_photo.name if local_obj.departure_photo else ""), False),
        ("return_photo", rec["return_photo"], _normalize_rel_path(local_obj.return_photo.name if local_obj.return_photo else ""), False),
        ("notes", (rec["notes"] or "").strip(), (local_obj.notes or "").strip(), False),
    ]

    for field_name, drive_val, local_val, is_dt in checks:
        if is_dt:
            is_same = _dt_equal(drive_val, local_val)
            drive_has = drive_val is not None
            local_has = local_val is not None
        else:
            is_same = (drive_val == local_val)
            drive_has = bool(drive_val)
            local_has = bool(local_val)

        if not is_same:
            diff_fields.append(field_name)
            if drive_has and not local_has:
                can_enrich_fields.append(field_name)

    return diff_fields, can_enrich_fields


def _filter_sessions(sessions, start_date="", end_date="", shift="", officer=""):
    s_date = _parse_date_value(start_date) if start_date else None
    e_date = _parse_date_value(end_date) if end_date else None
    shift_clean = (shift or "").strip()
    officer_q = (officer or "").strip().lower()

    out = []
    for rec in sessions:
        wd = rec["work_date"]
        if s_date and wd < s_date:
            continue
        if e_date and wd > e_date:
            continue
        if shift_clean and rec["shift"] != shift_clean:
            continue
        if officer_q:
            hay = f"{rec['officer_full_name']} {rec['officer_username']}".lower()
            if officer_q not in hay:
                continue
        out.append(rec)
    return out


# =============================================================================
# PEMULIHAN SELEKTIF FOTO PRESENSI DARI GOOGLE DRIVE
# =============================================================================

def _extract_selected_paths_from_zip(zip_path, wanted_rel_paths, target_media_dir):
    """
    Mengekstrak HANYA file yang berada di `wanted_rel_paths` (set rel_path relatif ke media/)
    dari satu arsip ZIP ke `target_media_dir`.
    """
    target_media_dir = Path(target_media_dir).resolve()
    target_media_dir.mkdir(parents=True, exist_ok=True)
    extracted = set()

    with backup_database.open_archive_as_zipfile(zip_path) as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            raw_name = member.filename.replace("\\", "/").lstrip("/")
            rel_path = raw_name[len("media/"):] if raw_name.startswith("media/") else raw_name
            if rel_path not in wanted_rel_paths:
                continue
            if rel_path.startswith("..") or "/../" in f"/{rel_path}/":
                continue

            dest_file = (target_media_dir / rel_path).resolve()
            try:
                dest_file.relative_to(target_media_dir)
            except ValueError:
                continue

            dest_file.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(member, "r") as src, open(dest_file, "wb") as dst:
                shutil.copyfileobj(src, dst, length=262144)
            extracted.add(rel_path)

    return extracted


def restore_attendance_photos_from_drive(
    photo_rel_paths,
    backup_zip_path=None,
    backup_zinfo=None,
    catalog=None,
    target_media_dir=None,
):
    """
    Memulihkan HANYA file foto presensi (`attendance/departure/...` & `attendance/return/...`)
    yang belum tersedia secara lokal di `MEDIA_ROOT`, secara cepat dengan memanfaatkan
    indeks `media_manifest.json` lalu fallback ke arsip media delta/full di Google Drive.
    """
    media_root = Path(target_media_dir) if target_media_dir else Path(settings.MEDIA_ROOT)
    media_root.mkdir(parents=True, exist_ok=True)

    normalized_paths = {
        _normalize_rel_path(p)
        for p in (photo_rel_paths or [])
        if _normalize_rel_path(p)
    }

    already_local = set()
    missing = set()
    for rel in normalized_paths:
        local_f = media_root / rel
        if local_f.exists() and local_f.stat().st_size > 0:
            already_local.add(rel)
        else:
            missing.add(rel)

    restored = set()
    if not missing:
        return {
            "already_local": len(already_local),
            "restored": 0,
            "still_missing": [],
        }

    # 1. Cek media inline di dalam arsip backup DB itu sendiri (jika ada)
    if backup_zip_path and Path(backup_zip_path).exists() and (backup_zinfo or {}).get("has_inline_media"):
        try:
            got = _extract_selected_paths_from_zip(backup_zip_path, missing, media_root)
            restored |= got
            missing -= got
        except Exception as exc:
            logger.warning(f"Gagal mengekstrak foto presensi inline dari backup ZIP: {exc}")

    if not missing:
        return {
            "already_local": len(already_local),
            "restored": len(restored),
            "still_missing": [],
        }

    service = backup_database.get_gdrive_service(allow_interactive_oauth=False)
    if catalog is None:
        catalog = backup_database.inspect_gdrive_catalog(include_deep_metadata=True, max_inspect=10)

    # 2. Cari manifest media terbaik (dari backup terpilih atau backup lengkap terbaru di Drive)
    manifest = (backup_zinfo or {}).get("media_manifest")
    if not manifest:
        for cand in catalog.get("db_backups", []):
            if cand.get("has_media_manifest"):
                c_zip = backup_database.RECALL_CACHE_DIR / f"meta_{cand['id']}.zip"
                if not c_zip.exists():
                    backup_database.download_gdrive_file(
                        cand["id"], c_zip, service=service, local_sync_name=cand.get("name")
                    )
                if c_zip.exists():
                    c_info = backup_database._extract_backup_zip_info(c_zip)
                    if c_info.get("media_manifest"):
                        manifest = c_info["media_manifest"]
                        break

    # 3. Unduh HANYA paket arsip media yang tercantum di manifest untuk foto yang hilang
    manifest_files = (manifest or {}).get("files") or {}
    needed_archives = {}  # archive_id -> {"name": ..., "paths": set()}
    for rel in list(missing):
        m_entry = manifest_files.get(rel)
        if m_entry and m_entry.get("gdrive_file_id"):
            gid = m_entry["gdrive_file_id"]
            if gid not in needed_archives:
                needed_archives[gid] = {
                    "id": gid,
                    "name": m_entry.get("archive_name") or f"media_{gid}.zip",
                    "paths": set(),
                }
            needed_archives[gid]["paths"].add(rel)

    processed_arch_ids = set()
    for gid, arch_info in needed_archives.items():
        if not missing:
            break
        processed_arch_ids.add(gid)
        tmp_zip = backup_database.RECALL_CACHE_DIR / f"att_media_{gid}.zip"
        try:
            ok = backup_database.download_gdrive_file(
                gid, tmp_zip, service=service, local_sync_name=arch_info["name"]
            )
            if ok and tmp_zip.exists():
                got = _extract_selected_paths_from_zip(tmp_zip, missing, media_root)
                restored |= got
                missing -= got
        except Exception as exc:
            logger.warning(f"Gagal memulihkan foto presensi dari {arch_info['name']}: {exc}")
        finally:
            try:
                if tmp_zip.exists():
                    tmp_zip.unlink()
            except Exception:
                pass

    # 4. Fallback: jika masih ada foto belum ditemukan di manifest, pindai arsip delta terbaru lalu full
    if missing:
        fallback_archives = list(reversed(catalog.get("media_delta_archives") or [])) + list(
            catalog.get("media_full_archives") or []
        )
        for arch in fallback_archives:
            if not missing:
                break
            gid = arch.get("id")
            if not gid or gid in processed_arch_ids:
                continue
            processed_arch_ids.add(gid)
            tmp_zip = backup_database.RECALL_CACHE_DIR / f"att_media_{gid}.zip"
            try:
                ok = backup_database.download_gdrive_file(
                    gid, tmp_zip, service=service, local_sync_name=arch.get("name")
                )
                if ok and tmp_zip.exists():
                    got = _extract_selected_paths_from_zip(tmp_zip, missing, media_root)
                    restored |= got
                    missing -= got
            except Exception as exc:
                logger.warning(f"Gagal memindai fallback media {arch.get('name')}: {exc}")
            finally:
                try:
                    if tmp_zip.exists():
                        tmp_zip.unlink()
                except Exception:
                    pass

    return {
        "already_local": len(already_local),
        "restored": len(restored),
        "still_missing": sorted(missing),
    }


# =============================================================================
# PRATINJAU & EKSEKUSI RECALL REKAP PRESENSI DARI GOOGLE DRIVE
# =============================================================================

def preview_attendance_from_drive(
    file_id=None,
    backup_name=None,
    start_date="",
    end_date="",
    shift="",
    officer="",
    target_media_dir=None,
):
    """
    Mengambil pratinjau Rekap Presensi dari satu titik backup Google Drive dan
    membandingkannya dengan data lokal saat ini (tanpa menulis perubahan ke DB).
    """
    media_root = Path(target_media_dir) if target_media_dir else Path(settings.MEDIA_ROOT)
    zip_path, selected, _ = _resolve_and_download_backup_zip(file_id=file_id, backup_name=backup_name)
    extracted = extract_attendance_from_backup_zip(zip_path)
    filtered = _filter_sessions(
        extracted["sessions"],
        start_date=start_date,
        end_date=end_date,
        shift=shift,
        officer=officer,
    )

    by_username, by_id = _build_local_user_lookup()

    # Indeks lokal berdasarkan (officer_id, work_date, shift)
    local_map = {}
    for s in AttendanceSession.objects.select_related("officer").all():
        local_map[(s.officer_id, s.work_date, s.shift)] = s

    summary = {
        "total_in_backup": len(extracted["sessions"]),
        "filtered_total": len(filtered),
        "new_count": 0,
        "update_count": 0,
        "same_count": 0,
        "missing_officer_count": 0,
        "missing_photos_count": 0,
    }

    preview_rows = []
    missing_photo_set = set()

    for rec in filtered:
        local_user = _match_local_user(rec, by_username, by_id)
        local_obj = local_map.get((local_user.id, rec["work_date"], rec["shift"])) if local_user else None

        diff_fields = []
        can_enrich_fields = []
        if not local_user:
            sync_status = "missing_officer"
            summary["missing_officer_count"] += 1
        elif local_obj is None:
            sync_status = "new"
            summary["new_count"] += 1
        else:
            diff_fields, can_enrich_fields = _compare_session_with_local(rec, local_obj)
            if diff_fields:
                sync_status = "update"
                summary["update_count"] += 1
            else:
                sync_status = "same"
                summary["same_count"] += 1

        dep_exists = bool(rec["departure_photo"] and (media_root / rec["departure_photo"]).exists())
        ret_exists = bool(rec["return_photo"] and (media_root / rec["return_photo"]).exists())
        photos_needed = []
        if rec["departure_photo"] and not dep_exists:
            photos_needed.append(rec["departure_photo"])
            missing_photo_set.add(rec["departure_photo"])
        if rec["return_photo"] and not ret_exists:
            photos_needed.append(rec["return_photo"])
            missing_photo_set.add(rec["return_photo"])

        preview_rows.append({
            "record_key": rec["record_key"],
            "source_id": rec["source_id"],
            "officer_username": rec["officer_username"],
            "officer_full_name": rec["officer_full_name"],
            "officer_phone_wa": rec["officer_phone_wa"],
            "local_officer_name": (local_user.full_name or local_user.username) if local_user else "",
            "work_date": rec["work_date_str"],
            "shift": rec["shift"],
            "departure_time": rec["departure_time_label"],
            "return_time": rec["return_time_label"],
            "duration_label": rec["duration_label"],
            "departure_location": rec["departure_location"],
            "return_location": rec["return_location"],
            "departure_gps": rec["departure_gps"],
            "return_gps": rec["return_gps"],
            "has_departure_photo": bool(rec["departure_photo"]),
            "has_return_photo": bool(rec["return_photo"]),
            "departure_photo_local": dep_exists,
            "return_photo_local": ret_exists,
            "photos_to_download": len(photos_needed),
            "notes": rec["notes"],
            "sync_status": sync_status,
            "diff_fields": diff_fields,
            "can_enrich_fields": can_enrich_fields,
            "local_return_time": _format_local_time_label(local_obj.return_at) if local_obj else "",
        })

    summary["missing_photos_count"] = len(missing_photo_set)

    meta = extracted["metadata"]
    backup_info = {
        "id": selected.get("id", ""),
        "name": selected.get("name", zip_path.name),
        "timestamp": meta.get("timestamp") or selected.get("timestamp") or selected.get("modified_label", ""),
        "hostname": meta.get("hostname") or selected.get("hostname", ""),
        "has_media_manifest": bool(extracted["zinfo"].get("has_media_manifest")),
    }

    return {
        "backup_info": backup_info,
        "summary": summary,
        "records": preview_rows,
    }


def recall_attendance_from_drive(
    file_id=None,
    backup_name=None,
    selected_keys=None,
    mode="merge",
    start_date="",
    end_date="",
    shift="",
    officer="",
    include_photos=True,
    target_media_dir=None,
    progress_callback=None,
):
    """
    Menjalankan Recall (pemulihan) data Rekap Presensi (`AttendanceSession`) dan
    foto presensi terkait (`media/attendance/...`) dari arsip backup Google Drive.

    Mode:
    - `merge` (default, aman): Menambah baris baru yang belum ada di lokal + melengkapi
      kolom kosong (seperti jam pulang, GPS pulang, foto, lokasi, catatan) pada baris lokal.
    - `overwrite`: Menambah baris baru + menimpa seluruh kolom pada baris yang cocok agar
      sama persis dengan backup Drive (tidak menghapus baris lokal di luar backup).
    """
    def _notify(pct, step, msg):
        if progress_callback:
            try:
                progress_callback(pct, step, msg)
            except Exception:
                pass

    mode = (mode or "merge").strip().lower()
    if mode not in ("merge", "overwrite"):
        mode = "merge"

    _notify(10, "Mengunduh Backup Database Drive", "Mengambil arsip backup database dari Google Drive...")
    zip_path, selected, catalog = _resolve_and_download_backup_zip(file_id=file_id, backup_name=backup_name)

    _notify(30, "Membaca Data Rekap Presensi", f"Mengekstrak tabel presensi dari {selected.get('name', zip_path.name)}...")
    extracted = extract_attendance_from_backup_zip(zip_path)
    filtered = _filter_sessions(
        extracted["sessions"],
        start_date=start_date,
        end_date=end_date,
        shift=shift,
        officer=officer,
    )

    if selected_keys:
        wanted_keys = {str(k).strip().lower() for k in selected_keys if str(k).strip()}
        filtered = [r for r in filtered if r["record_key"].lower() in wanted_keys]

    by_username, by_id = _build_local_user_lookup()

    created_count = 0
    updated_count = 0
    skipped_count = 0
    missing_officer_count = 0
    missing_officers = []
    photo_paths_needed = set()

    _notify(50, "Menyimpan Rekap Presensi ke Database", f"Memproses {len(filtered)} baris data presensi ({mode})...")

    with transaction.atomic():
        for rec in filtered:
            local_user = _match_local_user(rec, by_username, by_id)
            if not local_user:
                missing_officer_count += 1
                uname_lbl = rec["officer_username"] or rec["officer_full_name"]
                if uname_lbl not in missing_officers:
                    missing_officers.append(uname_lbl)
                continue

            if rec["departure_photo"]:
                photo_paths_needed.add(rec["departure_photo"])
            if rec["return_photo"]:
                photo_paths_needed.add(rec["return_photo"])

            existing = AttendanceSession.objects.filter(
                officer=local_user,
                work_date=rec["work_date"],
                shift=rec["shift"],
            ).first()

            if existing is None:
                obj = AttendanceSession.objects.create(
                    officer=local_user,
                    shift=rec["shift"],
                    work_date=rec["work_date"],
                    departure_at=rec["departure_at"],
                    return_at=rec["return_at"],
                    departure_gps=rec["departure_gps"],
                    return_gps=rec["return_gps"],
                    departure_location=rec["departure_location"],
                    return_location=rec["return_location"],
                    departure_photo=rec["departure_photo"] or None,
                    return_photo=rec["return_photo"] or None,
                    notes=rec["notes"],
                )
                if rec["created_at"]:
                    AttendanceSession.objects.filter(pk=obj.pk).update(created_at=rec["created_at"])
                created_count += 1
                continue

            # Baris sudah ada di lokal
            changed = False
            if mode == "overwrite":
                diff_fields, _ = _compare_session_with_local(rec, existing)
                if diff_fields:
                    existing.departure_at = rec["departure_at"]
                    existing.return_at = rec["return_at"]
                    existing.departure_gps = rec["departure_gps"]
                    existing.return_gps = rec["return_gps"]
                    existing.departure_location = rec["departure_location"]
                    existing.return_location = rec["return_location"]
                    existing.departure_photo = rec["departure_photo"] or None
                    existing.return_photo = rec["return_photo"] or None
                    existing.notes = rec["notes"]
                    existing.save()
                    changed = True
            else:
                # Mode merge (aman): lengkapi kolom yang masih kosong di lokal dari backup Drive
                if not existing.departure_at and rec["departure_at"]:
                    existing.departure_at = rec["departure_at"]
                    changed = True
                if not existing.return_at and rec["return_at"]:
                    existing.return_at = rec["return_at"]
                    changed = True
                if not (existing.departure_gps or "").strip() and rec["departure_gps"]:
                    existing.departure_gps = rec["departure_gps"]
                    changed = True
                if not (existing.return_gps or "").strip() and rec["return_gps"]:
                    existing.return_gps = rec["return_gps"]
                    changed = True
                if not (existing.departure_location or "").strip() and rec["departure_location"]:
                    existing.departure_location = rec["departure_location"]
                    changed = True
                if not (existing.return_location or "").strip() and rec["return_location"]:
                    existing.return_location = rec["return_location"]
                    changed = True
                if not (existing.departure_photo and existing.departure_photo.name) and rec["departure_photo"]:
                    existing.departure_photo = rec["departure_photo"]
                    changed = True
                if not (existing.return_photo and existing.return_photo.name) and rec["return_photo"]:
                    existing.return_photo = rec["return_photo"]
                    changed = True
                if not (existing.notes or "").strip() and (rec["notes"] or "").strip():
                    existing.notes = rec["notes"]
                    changed = True
                if changed:
                    existing.save()

            if changed:
                updated_count += 1
            else:
                skipped_count += 1

    photo_result = {"already_local": 0, "restored": 0, "still_missing": []}
    if include_photos and photo_paths_needed:
        _notify(
            75,
            "Memulihkan Foto Presensi",
            f"Memeriksa & memulihkan {len(photo_paths_needed)} file foto presensi dari Google Drive...",
        )
        photo_result = restore_attendance_photos_from_drive(
            photo_paths_needed,
            backup_zip_path=zip_path,
            backup_zinfo=extracted["zinfo"],
            catalog=catalog,
            target_media_dir=target_media_dir,
        )

    meta = extracted["metadata"]
    backup_filename = selected.get("name", zip_path.name)
    backup_timestamp = meta.get("timestamp") or selected.get("timestamp") or selected.get("modified_label", "")
    backup_hostname = meta.get("hostname") or selected.get("hostname", "")

    summary_msg = (
        f"Recall Rekap Presensi dari {backup_filename} selesai! "
        f"Ditambahkan: {created_count}, Diperbarui: {updated_count}, "
        f"Sudah sama/dilewati: {skipped_count}"
    )
    if missing_officer_count:
        summary_msg += f", Akun tidak ditemukan: {missing_officer_count}"
    if include_photos:
        summary_msg += (
            f" | Foto presensi: +{photo_result['restored']} dipulihkan, "
            f"{photo_result['already_local']} sudah ada di lokal."
        )

    _notify(100, "Selesai", summary_msg)

    return {
        "success": True,
        "message": summary_msg,
        "backup_filename": backup_filename,
        "backup_file_id": selected.get("id", ""),
        "backup_timestamp": backup_timestamp,
        "backup_hostname": backup_hostname,
        "mode": mode,
        "processed_count": len(filtered),
        "created_count": created_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "missing_officer_count": missing_officer_count,
        "missing_officers": missing_officers,
        "photos_restored": photo_result["restored"],
        "photos_already_local": photo_result["already_local"],
        "photos_still_missing": photo_result["still_missing"],
    }
