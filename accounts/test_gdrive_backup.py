"""
Pengujian otomatis fitur Backup & Recall (Restore) Lengkap Database + PDF + Foto/Gambar
dari Google Drive (`backup_database.py` dan panel web `/administrasi/backup-gdrive/`).
"""

import hashlib
import json
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

import backup_database

User = get_user_model()


def _make_zip(path, entries):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for arcname, content in entries.items():
            if isinstance(content, str):
                zf.writestr(arcname, content.encode("utf-8"))
            else:
                zf.writestr(arcname, content)


class GDriveBackupAndRecallTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            username="admin_gdrive",
            password="password123",
            role="Admin",
            status="active",
            full_name="Admin Drive",
        )
        self.petugas = User.objects.create_user(
            username="petugas_gdrive",
            password="password123",
            role="Petugas",
            status="active",
            full_name="Petugas Biasa",
        )
        self.client = Client()

    def test_parse_embedded_folder_html(self):
        sample_html = '''
        <div class="flip-entry" id="entry-FILE_DB_1"><div class="flip-entry-info">
          <div class="flip-entry-title">sadewa_backup_01_Senin_1200.zip</div>
        </div><div class="flip-entry-last-modified"><div>9:00 pm</div></div></div>
        <div class="flip-entry" id="entry-FILE_M_1"><div class="flip-entry-info">
          <div class="flip-entry-title">sadewa_media_20261123_093802_full_part01_of_02.zip</div>
        </div><div class="flip-entry-last-modified"><div>Nov 22</div></div></div>
        <div class="flip-entry" id="entry-FILE_D_1"><div class="flip-entry-info">
          <div class="flip-entry-title">sadewa_media_delta_01_Senin_1200.zip</div>
        </div><div class="flip-entry-last-modified"><div>9:00 pm</div></div></div>
        '''
        items = backup_database.parse_embedded_folder_html(sample_html)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[0]["id"], "FILE_DB_1")
        self.assertEqual(items[0]["name"], "sadewa_backup_01_Senin_1200.zip")
        self.assertEqual(items[1]["id"], "FILE_M_1")
        self.assertEqual(items[2]["id"], "FILE_D_1")

    def test_safe_extract_media_zip_pdf_photos_dedup_and_zip_slip_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            media_zip = tmp_path / "media_part1.zip"
            target_media = tmp_path / "media_out"

            pdf_bytes = b"%PDF-1.4 dummy report content"
            jpg_bytes = b"\xff\xd8\xff\xe0dummy jpg photo"
            _make_zip(media_zip, {
                "media/lapor_pa/pdf/LAPOR_PA_01.pdf": pdf_bytes,
                "media/profiles/petugas_foto.jpg": jpg_bytes,
                "media/profiles/avatar.jfif": jpg_bytes,
                "media_chunk_info.json": '{"part": 1}',
                "../../evil_traversal.txt": b"should not escape",
            })

            manifest_files = {
                "lapor_pa/pdf/LAPOR_PA_01.pdf": {
                    "size": len(pdf_bytes),
                    "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                    "archive_name": "media_part1.zip",
                },
                "profiles/petugas_foto.jpg": {
                    "size": len(jpg_bytes),
                    "sha256": hashlib.sha256(jpg_bytes).hexdigest(),
                    "archive_name": "media_part1.zip",
                },
            }

            # Ekstraksi pertama: seluruh PDF & foto diekstrak, zip slip ditolak
            c1 = backup_database._safe_extract_media_zip(media_zip, target_media, manifest_files=manifest_files)
            self.assertEqual(c1["extracted"], 3)
            self.assertEqual(c1["pdf_extracted"], 1)
            self.assertEqual(c1["image_extracted"], 2)
            self.assertEqual(c1["skipped_identical"], 0)
            self.assertTrue((target_media / "lapor_pa/pdf/LAPOR_PA_01.pdf").exists())
            self.assertTrue((target_media / "profiles/petugas_foto.jpg").exists())
            self.assertTrue((target_media / "profiles/avatar.jfif").exists())
            self.assertFalse((tmp_path / "evil_traversal.txt").exists())

            # Ekstraksi kedua: file identik dilewati otomatis (hemat waktu & I/O)
            c2 = backup_database._safe_extract_media_zip(media_zip, target_media, manifest_files=manifest_files)
            self.assertEqual(c2["extracted"], 0)
            self.assertEqual(c2["skipped_identical"], 3)

    def test_restore_from_gdrive_complete_db_plus_full_and_delta_media(self):
        """
        Memastikan restore_from_gdrive() memulihkan:
        - Database SQL dari arsip backup terbaru
        - Seluruh PDF & foto dari multi-part full media archives + delta archive
        - Meskipun arsip DB terbaru tidak memiliki media_manifest.json (fallback otomatis ke arsip media di Drive)
        """
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            target_media = tmp_path / "restored_media"
            cache_dir = tmp_path / "cache"
            cache_dir.mkdir()

            pdf_data = b"%PDF-1.4 LAPOR PA Curug"
            img_full = b"\xff\xd8\xff\xe0photo_from_full_chunk"
            img_delta = b"\xff\xd8\xff\xe0photo_from_delta_chunk"

            # Siapkan 3 file palsu di "Google Drive"
            full_zip_src = tmp_path / "src_full_part01.zip"
            _make_zip(full_zip_src, {
                "media/documents/SOP_Asrama.pdf": pdf_data,
                "media/attendance/departure/check_in_01.jpg": img_full,
                "media_chunk_info.json": '{"mode":"full","part":1}',
            })

            delta_zip_src = tmp_path / "src_delta.zip"
            _make_zip(delta_zip_src, {
                "media/profiles/raden_baru.jfif": img_delta,
                "media_chunk_info.json": '{"mode":"incremental"}',
            })

            manifest_obj = {
                "generated_at": "2026-11-23T12:00:00",
                "folder_id": backup_database.GDRIVE_FOLDER_ID,
                "summary": {"total_files": 3, "pdf_count": 1, "image_count": 2, "total_size_mb": 0.01},
                "archives": [
                    {
                        "filename": "sadewa_media_20261123_093802_full_part01_of_01.zip",
                        "mode": "full",
                        "part": 1,
                        "total_parts": 1,
                        "gdrive_file_id": "ID_MEDIA_FULL_1",
                    },
                    {
                        "filename": "sadewa_media_delta_01_Senin_1200.zip",
                        "mode": "incremental",
                        "gdrive_file_id": "ID_MEDIA_DELTA_1",
                        "uploaded_at": "2026-11-23T12:00:00",
                    },
                ],
                "files": {
                    "documents/SOP_Asrama.pdf": {
                        "size": len(pdf_data),
                        "sha256": hashlib.sha256(pdf_data).hexdigest(),
                        "archive_name": "sadewa_media_20261123_093802_full_part01_of_01.zip",
                        "gdrive_file_id": "ID_MEDIA_FULL_1",
                    },
                    "attendance/departure/check_in_01.jpg": {
                        "size": len(img_full),
                        "sha256": hashlib.sha256(img_full).hexdigest(),
                        "archive_name": "sadewa_media_20261123_093802_full_part01_of_01.zip",
                        "gdrive_file_id": "ID_MEDIA_FULL_1",
                    },
                    "profiles/raden_baru.jfif": {
                        "size": len(img_delta),
                        "sha256": hashlib.sha256(img_delta).hexdigest(),
                        "archive_name": "sadewa_media_delta_01_Senin_1200.zip",
                        "gdrive_file_id": "ID_MEDIA_DELTA_1",
                    },
                },
            }

            # DB backup lengkap (punya media_manifest.json)
            db_complete_zip = tmp_path / "src_db_complete.zip"
            _make_zip(db_complete_zip, {
                "sadewa_db_20261123_120001.sql": "-- SQL dump lengkap\nSELECT 1;\n",
                "metadata.json": json.dumps({"timestamp": "2026-11-23T12:00:21", "hostname": "SERVER-UTAMA"}),
                "media_manifest.json": json.dumps(manifest_obj),
            })

            # DB backup lebih baru tapi tanpa media_manifest.json
            db_newer_only_zip = tmp_path / "src_db_newer.zip"
            _make_zip(db_newer_only_zip, {
                "sadewa_db_20261123_224722.sql": "-- SQL dump terbaru\nSELECT 2;\n",
                "metadata.json": json.dumps({"timestamp": "2026-11-23T22:47:22", "hostname": "PC-LOKAL"}),
            })

            fake_drive_files = {
                "ID_DB_NEWER": db_newer_only_zip,
                "ID_DB_COMPLETE": db_complete_zip,
                "ID_MEDIA_FULL_1": full_zip_src,
                "ID_MEDIA_DELTA_1": delta_zip_src,
            }

            def fake_list_files(*args, **kwargs):
                return [
                    {"id": "ID_DB_NEWER", "name": "sadewa_backup_20261123_224722.zip", "modified_label": "7:47 am", "source": "mock", "url": ""},
                    {"id": "ID_DB_COMPLETE", "name": "sadewa_backup_01_Senin_1200.zip", "modified_label": "9:00 pm", "source": "mock", "url": ""},
                    {"id": "ID_MEDIA_FULL_1", "name": "sadewa_media_20261123_093802_full_part01_of_01.zip", "modified_label": "Nov 22", "source": "mock", "url": ""},
                    {"id": "ID_MEDIA_DELTA_1", "name": "sadewa_media_delta_01_Senin_1200.zip", "modified_label": "9:00 pm", "source": "mock", "url": ""},
                ]

            def fake_download(file_id, dest_path, **kwargs):
                import shutil
                src = fake_drive_files.get(file_id)
                if not src:
                    return False
                Path(dest_path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dest_path)
                return True

            imported_sqls = []

            def fake_import_sql(sql_path):
                imported_sqls.append(Path(sql_path).read_text(encoding="utf-8"))
                return True

            with (
                patch.object(backup_database, "RECALL_CACHE_DIR", cache_dir),
                patch.object(backup_database, "RESTORE_STATE_FILE", tmp_path / "last_restore.json"),
                patch.object(backup_database, "MEDIA_SYNC_STATE_FILE", tmp_path / "media_sync.json"),
                patch.object(backup_database, "JOB_STATUS_FILE", tmp_path / "job_status.json"),
                patch.object(backup_database, "USE_SQLITE", False),
                patch.object(backup_database, "get_gdrive_service", return_value=None),
                patch.object(backup_database, "list_gdrive_folder_files", side_effect=fake_list_files),
                patch.object(backup_database, "download_gdrive_file", side_effect=fake_download),
                patch.object(backup_database, "import_mariadb_sql", side_effect=fake_import_sql),
                patch.object(backup_database, "run_django_migrations", return_value=True),
            ):
                res = backup_database.restore_from_gdrive(
                    include_db=True,
                    include_media=True,
                    prefer_complete=False,  # pilih DB terbaru (ID_DB_NEWER), tetap otomatis tarik media dari manifest!
                    create_safety_backup=False,
                    run_migrations=True,
                    target_media_dir=target_media,
                )

            self.assertTrue(res["success"])
            self.assertEqual(res["backup_file_id"], "ID_DB_NEWER")
            self.assertTrue(res["db_restored"])
            self.assertTrue(res["media_restored"])
            self.assertEqual(len(imported_sqls), 1)
            self.assertIn("SELECT 2;", imported_sqls[0])

            # Seluruh PDF & foto (dari full chunk dan delta chunk) berhasil dipulihkan!
            self.assertEqual(res["media_extracted_files"], 3)
            self.assertEqual(res["media_pdf_extracted"], 1)
            self.assertEqual(res["media_image_extracted"], 2)
            self.assertTrue((target_media / "documents/SOP_Asrama.pdf").exists())
            self.assertTrue((target_media / "attendance/departure/check_in_01.jpg").exists())
            self.assertTrue((target_media / "profiles/raden_baru.jfif").exists())

    def test_backup_gdrive_admin_web_page_and_permissions(self):
        # 1. Petugas non-admin ditolak membuka /administrasi/backup-gdrive/
        self.client.login(username="petugas_gdrive", password="password123")
        res_denied = self.client.get(reverse("backup_gdrive"))
        self.assertEqual(res_denied.status_code, 302)

        res_api_denied = self.client.get(reverse("backup_gdrive_status_api"))
        self.assertIn(res_api_denied.status_code, (302, 403))

        # 2. Admin dapat membuka halaman /administrasi/backup-gdrive/ dan memantau status API
        self.client.login(username="admin_gdrive", password="password123")
        res_ok = self.client.get(reverse("backup_gdrive"))
        self.assertEqual(res_ok.status_code, 200)
        self.assertContains(res_ok, "Backup &amp; Recall Otomatis Google Drive")
        self.assertContains(res_ok, "Recall Sekarang (DB + PDF + Foto)")

        res_status = self.client.get(reverse("backup_gdrive_status_api"))
        self.assertEqual(res_status.status_code, 200)
        data = res_status.json()
        self.assertTrue(data.get("success"))
        self.assertIn("local_media", data)
        self.assertIn("pdf_count", data["local_media"])
        self.assertIn("image_count", data["local_media"])
