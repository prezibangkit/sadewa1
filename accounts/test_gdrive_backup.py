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

    def test_aes256_gcm_encryption_decryption_and_tamper_detection(self):
        """Memastikan arsip .zip.enc terenkripsi AES-256-GCM, gagal jika kunci salah atau file diubah."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            plain_zip = tmp_path / "sadewa_backup_20261204_230000.zip"
            _make_zip(plain_zip, {
                "sadewa_db_20261204_230000.sql": "SELECT 42;",
                "metadata.json": json.dumps({"timestamp": "2026-12-04T23:00:00", "hostname": "SRV-PRIVAT"}),
            })

            secret = "kunci-super-rahasia-sadewa-2026-aes256"
            enc_path = backup_database.encrypt_file_aes_gcm(plain_zip, secret_key=secret)
            self.assertTrue(enc_path.name.endswith(".zip.enc"))
            self.assertTrue(backup_database.is_encrypted_archive(enc_path))
            # Pastikan tidak berupa ZIP plaintext lagi
            self.assertFalse(zipfile.is_zipfile(enc_path))

            # Dekripsi dengan kunci benar sukses
            with patch.object(backup_database, "BACKUP_ENCRYPTION_KEY", secret):
                zinfo = backup_database._extract_backup_zip_info(enc_path)
                self.assertTrue(zinfo["valid_zip"])
                self.assertTrue(zinfo["encrypted"])
                self.assertEqual(zinfo["hostname"], "SRV-PRIVAT")
                self.assertEqual(zinfo["sql_files"], ["sadewa_db_20261204_230000.sql"])

            # Dekripsi dengan kunci salah ditolak
            with patch.object(backup_database, "BACKUP_ENCRYPTION_KEY", "kunci-salah"):
                zinfo_bad = backup_database._extract_backup_zip_info(enc_path)
                self.assertFalse(zinfo_bad["valid_zip"])
                self.assertIn("Gagal mendekripsi", zinfo_bad["decrypt_error"])

            # File yang diubah 1 byte (tampered) gagal autentikasi GCM
            tampered_bytes = bytearray(enc_path.read_bytes())
            tampered_bytes[-1] ^= 0xFF
            enc_path.write_bytes(bytes(tampered_bytes))
            with patch.object(backup_database, "BACKUP_ENCRYPTION_KEY", secret):
                with self.assertRaises(ValueError):
                    with backup_database.open_archive_as_zipfile(enc_path):
                        pass

    def test_private_webhook_v3_auth_and_encrypted_restore_flow(self):
        """
        Memastikan:
        1. Webhook v3 selalu mengirim `webhook_secret` pada upload/list/download.
        2. Jalur publik embeddedfolderview TIDAK dipanggil saat GDRIVE_ALLOW_PUBLIC_FALLBACK=False.
        3. restore_from_gdrive() dapat memulihkan arsip DB & media terenkripsi (.zip.enc) secara transparan.
        """
        secret_key = "kunci-enkripsi-uji-coba-sadewa"
        webhook_secret = "tok_rahasia_webhook_v3"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            target_media = tmp_path / "restored_media"
            cache_dir = tmp_path / "cache"
            cache_dir.mkdir()

            # Buat media chunk terenkripsi (.zip.enc)
            raw_media = tmp_path / "m_raw.zip"
            img_bytes = b"\xff\xd8\xff\xe0encrypted_attendance_photo"
            _make_zip(raw_media, {
                "media/attendance/departure/enc_foto.jpg": img_bytes,
                "media_chunk_info.json": '{"mode":"incremental"}',
            })
            enc_media = backup_database.encrypt_file_aes_gcm(raw_media, secret_key=secret_key)

            # Buat DB backup terenkripsi (.zip.enc)
            raw_db = tmp_path / "db_raw.zip"
            manifest = {
                "generated_at": "2026-12-04T23:05:00",
                "folder_id": "PRIVATE_FOLDER_XYZ",
                "summary": {"total_files": 1, "pdf_count": 0, "image_count": 1, "total_size_mb": 0.01},
                "archives": [{
                    "filename": "sadewa_media_delta_20261204_230500.zip.enc",
                    "mode": "incremental",
                    "gdrive_file_id": "ID_ENC_MEDIA",
                    "uploaded_at": "2026-12-04T23:05:00",
                }],
                "files": {
                    "attendance/departure/enc_foto.jpg": {
                        "size": len(img_bytes),
                        "sha256": hashlib.sha256(img_bytes).hexdigest(),
                        "archive_name": "sadewa_media_delta_20261204_230500.zip.enc",
                        "gdrive_file_id": "ID_ENC_MEDIA",
                    }
                },
            }
            _make_zip(raw_db, {
                "sadewa_db_20261204_230500.sql": "-- Encrypted DB SQL\nSELECT 99;\n",
                "metadata.json": json.dumps({"timestamp": "2026-12-04T23:05:00", "hostname": "PRIV-SERVER"}),
                "media_manifest.json": json.dumps(manifest),
            })
            enc_db = backup_database.encrypt_file_aes_gcm(raw_db, secret_key=secret_key)

            import base64
            captured_payloads = []

            class FakeResp:
                def __init__(self, data, status_code=200):
                    self._data = data
                    self.status_code = status_code

                def json(self):
                    return self._data

            def fake_post(url, json=None, **kwargs):
                captured_payloads.append(json)
                if json.get("webhook_secret") != webhook_secret:
                    return FakeResp({"status": "error", "message": "Unauthorized"})
                act = json.get("action")
                if act == "list":
                    return FakeResp({
                        "status": "success",
                        "files": [
                            {"id": "ID_ENC_DB", "name": "sadewa_backup_20261204_230500.zip.enc", "modifiedTime": "2026-12-04T23:05:00Z", "size": enc_db.stat().st_size},
                            {"id": "ID_ENC_MEDIA", "name": "sadewa_media_delta_20261204_230500.zip.enc", "modifiedTime": "2026-12-04T23:05:00Z", "size": enc_media.stat().st_size},
                        ],
                    })
                if act == "download":
                    fid = json.get("file_id")
                    src = enc_db if fid == "ID_ENC_DB" else enc_media
                    return FakeResp({
                        "status": "success",
                        "file_id": fid,
                        "content_base64": base64.b64encode(src.read_bytes()).decode("utf-8"),
                    })
                return FakeResp({"status": "error", "message": "unknown"})

            imported = []
            with (
                patch.object(backup_database, "GDRIVE_FOLDER_ID", "PRIVATE_FOLDER_XYZ"),
                patch.object(backup_database, "GDRIVE_WEBHOOK_URL", "https://example.invalid/webhook"),
                patch.object(backup_database, "GDRIVE_WEBHOOK_SECRET", webhook_secret),
                patch.object(backup_database, "GDRIVE_ALLOW_PUBLIC_FALLBACK", False),
                patch.object(backup_database, "BACKUP_ENCRYPTION_KEY", secret_key),
                patch.object(backup_database, "GDRIVE_LOCAL_SYNC_PATH", ""),
                patch.object(backup_database, "RECALL_CACHE_DIR", cache_dir),
                patch.object(backup_database, "RESTORE_STATE_FILE", tmp_path / "last_restore.json"),
                patch.object(backup_database, "MEDIA_SYNC_STATE_FILE", tmp_path / "media_sync.json"),
                patch.object(backup_database, "JOB_STATUS_FILE", tmp_path / "job_status.json"),
                patch.object(backup_database, "USE_SQLITE", False),
                patch.object(backup_database, "get_gdrive_service", return_value=None),
                patch.object(backup_database, "import_mariadb_sql", side_effect=lambda p: (imported.append(Path(p).read_text()), True)[1]),
                patch.object(backup_database, "run_django_migrations", return_value=True),
                patch("requests.post", side_effect=fake_post),
                patch("requests.get", side_effect=AssertionError("Public GET tidak boleh dipanggil saat folder privat!")),
            ):
                res = backup_database.restore_from_gdrive(
                    include_db=True,
                    include_media=True,
                    create_safety_backup=False,
                    run_migrations=True,
                    target_media_dir=target_media,
                )

            self.assertTrue(res["success"])
            self.assertTrue(res["db_restored"])
            self.assertEqual(len(imported), 1)
            self.assertIn("SELECT 99;", imported[0])
            self.assertTrue((target_media / "attendance/departure/enc_foto.jpg").exists())
            self.assertEqual((target_media / "attendance/departure/enc_foto.jpg").read_bytes(), img_bytes)
            # Pastikan setiap panggilan webhook membawa webhook_secret yang benar
            self.assertTrue(len(captured_payloads) >= 2)
            for pl in captured_payloads:
                self.assertEqual(pl.get("webhook_secret"), webhook_secret)

    def test_run_django_migrations_recovers_multiple_already_exists_tables(self):
        """
        Memastikan run_django_migrations() menyelaraskan beberapa tabel eksisting (Error 1050)
        secara berurutan tanpa salah mengambil migrasi sebelumnya yang sudah OK,
        hingga seluruh migrasi berikutnya (misal info.0018..0022) benar-benar diterapkan.
        """
        from types import SimpleNamespace

        # Pastikan helper memilih migrasi gagal terakhir (bukan yang sudah OK)
        sample_stdout = (
            "Running migrations:\n"
            "  Applying info.0018_householditem_photo... OK\n"
            "  Applying info.0019_householditem_stock_adjustment... OK\n"
            "  Applying info.0020_householdreportsetting..."
        )
        sample_stderr = 'django.db.utils.OperationalError: (1050, "Table \'info_householdreportsetting\' already exists")'
        self.assertEqual(
            backup_database._extract_failing_migration(sample_stdout, sample_stderr),
            ("info", "0020_householdreportsetting"),
        )

        call_log = []
        migrate_runs = {"count": 0}

        def fake_subprocess_run(cmd, **kwargs):
            call_log.append(cmd)
            if "--fake" in cmd:
                return SimpleNamespace(returncode=0, stdout="Faked OK\n", stderr="")

            migrate_runs["count"] += 1
            step = migrate_runs["count"]
            if step == 1:
                return SimpleNamespace(
                    returncode=1,
                    stdout="Running migrations:\n  Applying attendance.0008_attendancegeofencesetting...",
                    stderr='OperationalError: (1050, "Table \'attendance_attendancegeofencesetting\' already exists")',
                )
            if step == 2:
                return SimpleNamespace(
                    returncode=1,
                    stdout="Running migrations:\n  Applying attendance.0009_attendancerecapsetting...",
                    stderr='OperationalError: (1050, "Table \'attendance_attendancerecapsetting\' already exists")',
                )
            if step == 3:
                return SimpleNamespace(
                    returncode=1,
                    stdout=sample_stdout,
                    stderr=sample_stderr,
                )
            return SimpleNamespace(
                returncode=0,
                stdout=(
                    "Running migrations:\n"
                    "  Applying info.0021_notadinas_letter_place... OK\n"
                    "  Applying info.0022_relax_legacy_nodin_columns... OK\n"
                ),
                stderr="",
            )

        with patch("backup_database.subprocess.run", side_effect=fake_subprocess_run):
            ok = backup_database.run_django_migrations(max_retries=10)

        self.assertTrue(ok)
        faked_targets = [
            (cmd[-4], cmd[-3])
            for cmd in call_log
            if "--fake" in cmd
        ]
        self.assertEqual(
            faked_targets,
            [
                ("attendance", "0008_attendancegeofencesetting"),
                ("attendance", "0009_attendancerecapsetting"),
                ("info", "0020_householdreportsetting"),
            ],
        )

    def test_in_process_migrations_and_auto_sync_middleware(self):
        """
        Memastikan:
        1. run_django_migrations(prefer_in_process=True) mampu menyelaraskan beberapa Error 1050
           langsung via call_command (andal di cPanel Passenger tanpa subprocess).
        2. AutoSyncMigrationMiddleware menyinkronkan migrasi otomatis saat Error 1054 (Unknown column)
           muncul dengan migrasi tertunda lalu mengarahkan ulang GET agar langsung 200 OK,
           dan tidak mengintervensi jika tidak ada migrasi tertunda.
        """
        from django.db import OperationalError
        from django.test import RequestFactory
        import accounts.middleware as mw_mod

        fake_calls = []
        state = {"step": 0}

        def fake_call_command(cmd, *args, **kwargs):
            stdout = kwargs.get("stdout")
            if kwargs.get("fake"):
                fake_calls.append(args)
                return
            state["step"] += 1
            if state["step"] == 1:
                if stdout:
                    stdout.write("Running migrations:\n  Applying attendance.0008_attendancegeofencesetting...")
                raise OperationalError(1050, "Table 'attendance_attendancegeofencesetting' already exists")
            if state["step"] == 2:
                if stdout:
                    stdout.write(
                        "Running migrations:\n"
                        "  Applying info.0018_householditem_photo... OK\n"
                        "  Applying info.0020_householdreportsetting..."
                    )
                raise OperationalError(1050, "Table 'info_householdreportsetting' already exists")
            if stdout:
                stdout.write("Running migrations:\n  Applying info.0021_notadinas... OK\n")

        with patch("django.core.management.call_command", side_effect=fake_call_command):
            ok = backup_database.run_django_migrations(prefer_in_process=True, max_retries=10)

        self.assertTrue(ok)
        self.assertEqual(
            fake_calls,
            [
                ("attendance", "0008_attendancegeofencesetting"),
                ("info", "0020_householdreportsetting"),
            ],
        )

        # Uji AutoSyncMigrationMiddleware
        rf = RequestFactory()
        req = rf.get("/informasi/inventaris/rumah-tangga/?status=all")
        mw = mw_mod.AutoSyncMigrationMiddleware(lambda r: None)
        err_1054 = OperationalError(1054, "Unknown column 'info_householditem.photo' in 'SELECT'")

        # Kasus A: Ada migrasi tertunda -> sinkronisasi dijalankan & GET di-redirect ulang
        mw_mod._LAST_AUTO_MIGRATE_ATTEMPT = 0.0
        with (
            patch.object(backup_database, "has_pending_django_migrations", side_effect=[True, False]),
            patch.object(backup_database, "run_django_migrations", return_value=True) as mock_sync,
        ):
            resp = mw.process_exception(req, err_1054)

        self.assertIsNotNone(resp)
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp["Location"], "/informasi/inventaris/rumah-tangga/?status=all")
        mock_sync.assert_called_once_with(prefer_in_process=True)

        # Kasus B: Tidak ada migrasi tertunda -> tidak memanggil migrate dan tidak redirect
        mw_mod._LAST_AUTO_MIGRATE_ATTEMPT = 0.0
        with (
            patch.object(backup_database, "has_pending_django_migrations", return_value=False),
            patch.object(backup_database, "run_django_migrations") as mock_sync_none,
        ):
            resp_none = mw.process_exception(req, err_1054)

        self.assertIsNone(resp_none)
        mock_sync_none.assert_not_called()



