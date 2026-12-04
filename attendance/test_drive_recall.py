"""
Pengujian otomatis fitur Recall Rekap Presensi (AttendanceSession + Foto Presensi)
dari Database & Media Google Drive.
"""

import datetime
import hashlib
import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

import backup_database
from access.models import MenuPermission, ActionPermission
from attendance.models import AttendanceSession
from attendance import drive_recall

User = get_user_model()


def _make_zip(path, entries):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, content in entries.items():
            if isinstance(content, str):
                zf.writestr(arcname, content.encode("utf-8"))
            else:
                zf.writestr(arcname, content)


SAMPLE_SQL_DUMP = """
CREATE TABLE `accounts_user` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `username` varchar(150) NOT NULL,
  `full_name` varchar(150) NOT NULL,
  `role` varchar(50) NOT NULL,
  `phone_wa` varchar(25) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO `accounts_user` VALUES
(101,'petugas_a','Andi Pratama','Petugas','081234567890'),
(102,'petugas_b','Budi Santoso','Petugas','081298765432'),
(103,'petugas_hilang','Petugas Tidak Ada','Petugas','081111111111');

CREATE TABLE `attendance_attendancesession` (
  `id` bigint(20) NOT NULL AUTO_INCREMENT,
  `shift` varchar(20) NOT NULL,
  `work_date` date NOT NULL,
  `departure_at` datetime(6) DEFAULT NULL,
  `return_at` datetime(6) DEFAULT NULL,
  `departure_gps` varchar(100) NOT NULL,
  `return_gps` varchar(100) NOT NULL,
  `departure_photo` varchar(100) DEFAULT NULL,
  `return_photo` varchar(100) DEFAULT NULL,
  `notes` longtext NOT NULL,
  `created_at` datetime(6) NOT NULL,
  `officer_id` bigint(20) NOT NULL,
  `departure_location` varchar(255) NOT NULL,
  `return_location` varchar(255) NOT NULL,
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

INSERT INTO `attendance_attendancesession` VALUES
(10,'Siang','2026-12-01','2026-12-01 08:05:00.000000','2026-12-01 15:02:00.000000','-6.2789,106.5668','-6.2795,106.5659','attendance/departure/a_in_01.jpg','attendance/return/a_out_01.jpg','Catatan lengkap; aman, (terkontrol)\\nBaris 2', '2026-12-01 08:05:00.000000',101,'Asrama A','Asrama A'),
(11,'Pagi','2026-12-02','2026-12-02 00:05:00.000000','2026-12-02 08:00:00.000000','-6.2788,106.5667','-6.2790,106.5661','attendance/departure/b_in_02.jpg','attendance/return/b_out_02.jpg','Shift pagi \\'lancar\\'','2026-12-02 00:05:00.000000',102,'Pos Jaga','Pos Jaga'),
(12,'Malam','2026-12-03','2026-12-03 16:00:00.000000',NULL,'-6.2788,106.5667','','attendance/departure/h_in_03.jpg','','Belum pulang','2026-12-03 16:00:00.000000',103,'Gedung B','');
"""


class AttendanceDriveRecallTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_recall",
            password="password123",
            role="Admin",
            status="active",
            full_name="Admin Recall",
        )
        self.viewer = User.objects.create_user(
            username="viewer_recall",
            password="password123",
            role="Monitoring",
            status="active",
            full_name="Monitoring Only",
        )
        # Beri izin view saja pada attendance_recap, tanpa add/edit
        MenuPermission.objects.update_or_create(
            role="Monitoring", menu_key="attendance_recap", defaults={"custom_allowed": True, "level": 0}
        )
        MenuPermission.objects.update_or_create(
            role="Monitoring", menu_key="tbl_attendance_recap", defaults={"custom_allowed": True, "level": 0}
        )
        for act, is_allowed in (("view", True), ("add", False), ("edit", False), ("delete", False)):
            ActionPermission.objects.update_or_create(
                role="Monitoring",
                menu_key="tbl_attendance_recap",
                action=act,
                defaults={"allowed": is_allowed},
            )

        self.officer_a = User.objects.create_user(
            username="petugas_a",
            password="password123",
            role="Petugas",
            status="active",
            full_name="Andi Pratama",
            phone_wa="081234567890",
        )
        self.officer_b = User.objects.create_user(
            username="petugas_b",
            password="password123",
            role="Petugas",
            status="active",
            full_name="Budi Santoso",
            phone_wa="081298765432",
        )

        # Baris lokal yang belum punya jam pulang & foto pulang (akan dilengkapi oleh Recall merge!)
        self.local_incomplete = AttendanceSession.objects.create(
            officer=self.officer_a,
            shift="Siang",
            work_date=datetime.date(2026, 12, 1),
            departure_at=datetime.datetime(2026, 12, 1, 8, 5, 0, tzinfo=datetime.timezone.utc),
            return_at=None,
            departure_gps="-6.2789,106.5668",
            departure_location="Asrama A",
            departure_photo="attendance/departure/a_in_01.jpg",
            notes="",
        )
        # Baris lokal ekstra yang tidak ada di backup Drive (tidak boleh terhapus!)
        self.local_extra = AttendanceSession.objects.create(
            officer=self.officer_b,
            shift="Siang",
            work_date=datetime.date(2026, 11, 20),
            departure_at=datetime.datetime(2026, 11, 20, 8, 0, 0, tzinfo=datetime.timezone.utc),
            notes="Data lokal asli",
        )
        self.client = Client()

    def _build_mock_drive_env(self, tmp_path):
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir()
        media_dir = tmp_path / "media"
        media_dir.mkdir()

        # Buat 1 foto sudah ada lokal
        existing_photo = media_dir / "attendance/departure/a_in_01.jpg"
        existing_photo.parent.mkdir(parents=True, exist_ok=True)
        existing_photo.write_bytes(b"\xff\xd8\xff\xe0local_a_in")

        # Siapkan foto lain di arsip media Drive
        img_a_out = b"\xff\xd8\xff\xe0drive_a_out_01"
        img_b_in = b"\xff\xd8\xff\xe0drive_b_in_02"
        img_b_out = b"\xff\xd8\xff\xe0drive_b_out_02"

        media_chunk_zip = tmp_path / "media_chunk.zip"
        _make_zip(media_chunk_zip, {
            "media/attendance/return/a_out_01.jpg": img_a_out,
            "media/attendance/departure/b_in_02.jpg": img_b_in,
            "media/attendance/return/b_out_02.jpg": img_b_out,
            "media/documents/unrelated.pdf": b"%PDF-1.4 unrelated",
        })

        manifest = {
            "generated_at": "2026-12-04T18:26:00",
            "folder_id": backup_database.GDRIVE_FOLDER_ID,
            "summary": {"total_files": 4, "pdf_count": 1, "image_count": 3},
            "archives": [
                {
                    "filename": "sadewa_media_delta_20261204.zip",
                    "mode": "incremental",
                    "gdrive_file_id": "ID_MEDIA_1",
                }
            ],
            "files": {
                "attendance/return/a_out_01.jpg": {
                    "size": len(img_a_out),
                    "sha256": hashlib.sha256(img_a_out).hexdigest(),
                    "archive_name": "sadewa_media_delta_20261204.zip",
                    "gdrive_file_id": "ID_MEDIA_1",
                },
                "attendance/departure/b_in_02.jpg": {
                    "size": len(img_b_in),
                    "sha256": hashlib.sha256(img_b_in).hexdigest(),
                    "archive_name": "sadewa_media_delta_20261204.zip",
                    "gdrive_file_id": "ID_MEDIA_1",
                },
                "attendance/return/b_out_02.jpg": {
                    "size": len(img_b_out),
                    "sha256": hashlib.sha256(img_b_out).hexdigest(),
                    "archive_name": "sadewa_media_delta_20261204.zip",
                    "gdrive_file_id": "ID_MEDIA_1",
                },
            },
        }

        db_zip = tmp_path / "sadewa_backup_20261204_182630.zip"
        _make_zip(db_zip, {
            "sadewa_db_20261204_182630.sql": SAMPLE_SQL_DUMP,
            "metadata.json": json.dumps({
                "timestamp": "2026-12-04T18:26:30",
                "hostname": "SERVER-UTAMA",
            }),
            "media_manifest.json": json.dumps(manifest),
        })

        fake_files = {
            "ID_DB_1": db_zip,
            "ID_MEDIA_1": media_chunk_zip,
        }

        def fake_list_files(*args, **kwargs):
            return [
                {"id": "ID_DB_1", "name": "sadewa_backup_20261204_182630.zip", "modified_label": "6:26 pm", "source": "mock", "url": ""},
                {"id": "ID_MEDIA_1", "name": "sadewa_media_delta_20261204.zip", "modified_label": "6:26 pm", "source": "mock", "url": ""},
            ]

        def fake_download(file_id, dest_path, **kwargs):
            import shutil
            src = fake_files.get(file_id)
            if not src:
                return False
            Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest_path)
            return True

        return cache_dir, media_dir, fake_list_files, fake_download

    def test_preview_and_merge_recall_with_selective_photos(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_dir, media_dir, fake_list, fake_dl = self._build_mock_drive_env(Path(tmp))

            with (
                patch.object(backup_database, "RECALL_CACHE_DIR", cache_dir),
                patch.object(backup_database, "get_gdrive_service", return_value=None),
                patch.object(backup_database, "list_gdrive_folder_files", side_effect=fake_list),
                patch.object(backup_database, "download_gdrive_file", side_effect=fake_dl),
            ):
                # 1. Pratinjau data dari Drive
                preview = drive_recall.preview_attendance_from_drive(
                    file_id="ID_DB_1",
                    target_media_dir=media_dir,
                )
                self.assertEqual(preview["backup_info"]["hostname"], "SERVER-UTAMA")
                self.assertEqual(preview["summary"]["total_in_backup"], 3)
                self.assertEqual(preview["summary"]["new_count"], 1)          # petugas_b (2026-12-02)
                self.assertEqual(preview["summary"]["update_count"], 1)       # petugas_a (2026-12-01 perlu lengkapi pulang)
                self.assertEqual(preview["summary"]["missing_officer_count"], 1)  # petugas_hilang
                self.assertEqual(preview["summary"]["missing_photos_count"], 4)   # a_out, b_in, b_out, h_in

                # Pastikan escape karakter pada notes terurai rapi
                row_b = next(r for r in preview["records"] if r["officer_username"] == "petugas_b")
                self.assertEqual(row_b["notes"], "Shift pagi 'lancar'")
                self.assertEqual(row_b["sync_status"], "new")

                row_a = next(r for r in preview["records"] if r["officer_username"] == "petugas_a")
                self.assertEqual(row_a["sync_status"], "update")
                self.assertIn("return_at", row_a["can_enrich_fields"])
                self.assertEqual(row_a["notes"], "Catatan lengkap; aman, (terkontrol)\nBaris 2")

                # 2. Eksekusi Recall mode merge + pulihkan foto presensi
                res = drive_recall.recall_attendance_from_drive(
                    file_id="ID_DB_1",
                    mode="merge",
                    include_photos=True,
                    target_media_dir=media_dir,
                )
                self.assertTrue(res["success"])
                self.assertEqual(res["created_count"], 1)
                self.assertEqual(res["updated_count"], 1)
                self.assertEqual(res["missing_officer_count"], 1)
                self.assertEqual(res["photos_restored"], 3)
                self.assertEqual(res["photos_already_local"], 1)

                # Verifikasi data baru masuk ke DB lokal
                recalled_b = AttendanceSession.objects.get(
                    officer=self.officer_b, work_date=datetime.date(2026, 12, 2), shift="Pagi"
                )
                self.assertEqual(recalled_b.departure_location, "Pos Jaga")
                self.assertEqual(recalled_b.notes, "Shift pagi 'lancar'")
                self.assertEqual(recalled_b.departure_photo.name, "attendance/departure/b_in_02.jpg")

                # Verifikasi baris lokal yang kurang jam pulang kini lengkap!
                self.local_incomplete.refresh_from_db()
                self.assertIsNotNone(self.local_incomplete.return_at)
                self.assertEqual(self.local_incomplete.return_photo.name, "attendance/return/a_out_01.jpg")
                self.assertEqual(self.local_incomplete.return_location, "Asrama A")
                self.assertIn("Baris 2", self.local_incomplete.notes)

                # Verifikasi data lokal lama di luar backup tetap aman (tidak terhapus)
                self.assertTrue(AttendanceSession.objects.filter(pk=self.local_extra.pk).exists())

                # Verifikasi HANYA foto presensi yang diekstrak, file unrelated.pdf TIDAK ikut diekstrak
                self.assertTrue((media_dir / "attendance/return/a_out_01.jpg").exists())
                self.assertTrue((media_dir / "attendance/departure/b_in_02.jpg").exists())
                self.assertTrue((media_dir / "attendance/return/b_out_02.jpg").exists())
                self.assertFalse((media_dir / "documents/unrelated.pdf").exists())

    def test_selective_keys_and_overwrite_mode(self):
        # Beri catatan berbeda pada lokal untuk uji mode overwrite
        self.local_incomplete.notes = "Catatan lama lokal"
        self.local_incomplete.save()

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir, media_dir, fake_list, fake_dl = self._build_mock_drive_env(Path(tmp))
            with (
                patch.object(backup_database, "RECALL_CACHE_DIR", cache_dir),
                patch.object(backup_database, "get_gdrive_service", return_value=None),
                patch.object(backup_database, "list_gdrive_folder_files", side_effect=fake_list),
                patch.object(backup_database, "download_gdrive_file", side_effect=fake_dl),
            ):
                # Pilih hanya baris petugas_a saja (petugas_b tidak dipilih) dengan mode overwrite
                res = drive_recall.recall_attendance_from_drive(
                    file_id="ID_DB_1",
                    selected_keys=["petugas_a|2026-12-01|Siang"],
                    mode="overwrite",
                    include_photos=False,
                    target_media_dir=media_dir,
                )
                self.assertTrue(res["success"])
                self.assertEqual(res["created_count"], 0)
                self.assertEqual(res["updated_count"], 1)

                self.local_incomplete.refresh_from_db()
                self.assertEqual(self.local_incomplete.notes, "Catatan lengkap; aman, (terkontrol)\nBaris 2")
                # petugas_b tidak ikut masuk karena tidak dicentang
                self.assertFalse(
                    AttendanceSession.objects.filter(officer=self.officer_b, work_date=datetime.date(2026, 12, 2)).exists()
                )

    def test_extract_from_sqlite_backup_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sq_path = tmp_path / "db.sqlite3"
            conn = sqlite3.connect(sq_path)
            conn.execute("CREATE TABLE accounts_user (id INTEGER PRIMARY KEY, username TEXT, full_name TEXT, phone_wa TEXT, role TEXT)")
            conn.execute("INSERT INTO accounts_user VALUES (5, 'petugas_b', 'Budi SQLite', '0812', 'Petugas')")
            conn.execute("""
                CREATE TABLE attendance_attendancesession (
                    id INTEGER PRIMARY KEY, officer_id INTEGER, shift TEXT, work_date TEXT,
                    departure_at TEXT, return_at TEXT, departure_gps TEXT, return_gps TEXT,
                    departure_location TEXT, return_location TEXT, departure_photo TEXT,
                    return_photo TEXT, notes TEXT, created_at TEXT
                )
            """)
            conn.execute("""
                INSERT INTO attendance_attendancesession VALUES (
                    9, 5, 'Pagi', '2026-12-04', '2026-12-04 00:10:00', NULL,
                    '-6.27,106.56', '', 'Pos Utama', '', '', '', 'Dari SQLite', '2026-12-04 00:10:00'
                )
            """)
            conn.commit()
            conn.close()

            zpath = tmp_path / "sqlite_backup.zip"
            _make_zip(zpath, {
                "db.sqlite3": sq_path.read_bytes(),
                "metadata.json": json.dumps({"timestamp": "2026-12-04T08:00:00", "hostname": "PC-SQLITE"}),
            })

            extracted = drive_recall.extract_attendance_from_backup_zip(zpath)
            self.assertEqual(len(extracted["sessions"]), 1)
            self.assertEqual(extracted["sessions"][0]["officer_username"], "petugas_b")
            self.assertEqual(extracted["sessions"][0]["notes"], "Dari SQLite")

    def test_web_views_and_permissions(self):
        # 1. Role Monitoring (hanya izin Lihat) tidak boleh mengakses API Recall Drive
        self.client.login(username="viewer_recall", password="password123")
        res_recap_viewer = self.client.get(reverse("attendance_recap"))
        self.assertEqual(res_recap_viewer.status_code, 200)
        self.assertNotContains(res_recap_viewer, "btnOpenAttendanceDriveRecall")

        res_cat_denied = self.client.get(reverse("attendance_recap_drive_catalog"))
        self.assertEqual(res_cat_denied.status_code, 403)

        res_exec_denied = self.client.post(
            reverse("attendance_recap_drive_execute"),
            data=json.dumps({"file_id": "ID_DB_1"}),
            content_type="application/json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )
        self.assertEqual(res_exec_denied.status_code, 403)

        # 2. Admin melihat tombol Recall dari Drive di /kehadiran/rekap/ dan dapat mengeksekusi via API
        self.client.login(username="admin_recall", password="password123")
        res_recap_admin = self.client.get(reverse("attendance_recap"))
        self.assertEqual(res_recap_admin.status_code, 200)
        self.assertContains(res_recap_admin, "btnOpenAttendanceDriveRecall")
        self.assertContains(res_recap_admin, "Recall dari Drive")

        res_backup_page = self.client.get(reverse("backup_gdrive"))
        self.assertEqual(res_backup_page.status_code, 200)
        self.assertContains(res_backup_page, "Recall Rekap Presensi Saja")

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir, media_dir, fake_list, fake_dl = self._build_mock_drive_env(Path(tmp))
            with (
                patch.object(backup_database, "RECALL_CACHE_DIR", cache_dir),
                patch.object(backup_database, "get_gdrive_service", return_value=None),
                patch.object(backup_database, "list_gdrive_folder_files", side_effect=fake_list),
                patch.object(backup_database, "download_gdrive_file", side_effect=fake_dl),
                self.settings(MEDIA_ROOT=str(media_dir)),
            ):
                res_cat = self.client.get(reverse("attendance_recap_drive_catalog"))
                self.assertEqual(res_cat.status_code, 200)
                self.assertTrue(res_cat.json()["success"])
                self.assertEqual(len(res_cat.json()["db_backups"]), 1)

                res_prev = self.client.get(reverse("attendance_recap_drive_preview"), {"file_id": "ID_DB_1"})
                self.assertEqual(res_prev.status_code, 200)
                prev_data = res_prev.json()
                self.assertTrue(prev_data["success"])
                self.assertEqual(prev_data["summary"]["new_count"], 1)

                res_exec = self.client.post(
                    reverse("attendance_recap_drive_execute"),
                    data=json.dumps({
                        "file_id": "ID_DB_1",
                        "mode": "merge",
                        "include_photos": True,
                    }),
                    content_type="application/json",
                    HTTP_X_REQUESTED_WITH="XMLHttpRequest",
                )
                self.assertEqual(res_exec.status_code, 200)
                exec_data = res_exec.json()
                self.assertTrue(exec_data["success"])
                self.assertEqual(exec_data["created_count"], 1)
                self.assertEqual(exec_data["updated_count"], 1)
                self.assertEqual(exec_data["photos_restored"], 3)
