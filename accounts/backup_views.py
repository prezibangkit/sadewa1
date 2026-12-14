"""
Halaman & API Admin untuk Backup & Recall (Restore) Lengkap Database + PDF + Foto/Gambar
langsung dari dan ke Google Drive melalui antarmuka web SADEWA (`/administrasi/backup-gdrive/`).
"""

import json
import threading
from pathlib import Path
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render

import backup_database


_JOB_THREAD_LOCK = threading.Lock()
_ACTIVE_JOB_THREAD = None


def _is_super_admin(user):
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    return bool(user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin' or getattr(user, 'is_admin', False))


def _read_json_file(path_obj):
    try:
        if path_obj.exists():
            return json.loads(path_obj.read_text(encoding='utf-8'))
    except Exception:
        pass
    return {}


def _is_job_running():
    global _ACTIVE_JOB_THREAD
    if _ACTIVE_JOB_THREAD is not None and _ACTIVE_JOB_THREAD.is_alive():
        return True
    st = backup_database.get_job_status()
    if st.get('status') == 'running':
        # Jika thread tidak hidup lagi (misal server direstart), anggap sudah tidak berjalan
        return False
    return False


@login_required
def backup_gdrive_view(request):
    """Halaman utama Manajemen Backup & Recall Google Drive (Khusus Admin)."""
    if not _is_super_admin(request.user):
        messages.error(request, 'Hanya Admin yang dapat mengakses manajemen Backup & Recall Google Drive.')
        return redirect('dashboard')

    local_media = backup_database.scan_local_media_stats()
    last_sync = _read_json_file(backup_database.STATE_FILE)
    last_restore = _read_json_file(backup_database.RESTORE_STATE_FILE)
    job_status = backup_database.get_job_status()

    # Daftar safety backup lokal yang ada di folder backups/
    safety_files = []
    if backup_database.BACKUP_DIR.exists():
        for p in sorted(backup_database.BACKUP_DIR.glob('pre_restore_safety_*.sql'), reverse=True)[:10]:
            safety_files.append({
                'name': p.name,
                'size_mb': round(p.stat().st_size / (1024 * 1024), 2),
            })

    security_status = backup_database.get_gdrive_security_status()
    folder_id = backup_database.GDRIVE_FOLDER_ID
    folder_url = f'https://drive.google.com/drive/folders/{folder_id}' if folder_id else ''

    return render(request, 'accounts/backup_gdrive.html', {
        'gdrive_folder_id': folder_id,
        'gdrive_folder_url': folder_url,
        'db_name': backup_database.DB_NAME,
        'use_sqlite': backup_database.USE_SQLITE,
        'local_media': local_media,
        'last_sync': last_sync,
        'last_restore': last_restore,
        'job_status': job_status,
        'is_job_running': _is_job_running(),
        'safety_files': safety_files,
        'security_status': security_status,
    })


@login_required
def backup_gdrive_catalog_api(request):
    """Mengambil katalog file backup DB & arsip media (PDF + Foto) langsung dari Google Drive."""
    if not _is_super_admin(request.user):
        return JsonResponse({'error': 'Akses ditolak. Khusus Admin.'}, status=403)

    deep = str(request.GET.get('deep', '1')).lower() not in ('0', 'false', 'no')
    try:
        catalog = backup_database.inspect_gdrive_catalog(include_deep_metadata=deep, max_inspect=8)
        return JsonResponse({'success': True, 'catalog': catalog})
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)}, status=500)


@login_required
def backup_gdrive_status_api(request):
    """Mengembalikan status progres real-time proses Backup / Recall dan statistik media lokal."""
    if not _is_super_admin(request.user):
        return JsonResponse({'error': 'Akses ditolak. Khusus Admin.'}, status=403)

    return JsonResponse({
        'success': True,
        'is_running': _is_job_running(),
        'job': backup_database.get_job_status(),
        'local_media': backup_database.scan_local_media_stats(),
        'last_sync': _read_json_file(backup_database.STATE_FILE),
        'last_restore': _read_json_file(backup_database.RESTORE_STATE_FILE),
    })


@login_required
def backup_gdrive_run_api(request):
    """
    Memicu proses Backup Lengkap atau Recall/Restore Lengkap (DB + PDF + Foto/Gambar)
    di background thread agar tidak timeout di browser.
    """
    global _ACTIVE_JOB_THREAD

    if not _is_super_admin(request.user):
        return JsonResponse({'error': 'Akses ditolak. Khusus Admin.'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Metode HTTP harus POST.'}, status=405)

    try:
        payload = json.loads(request.body.decode('utf-8')) if request.body else request.POST
    except Exception:
        payload = request.POST

    mode = str(payload.get('mode') or '').strip().lower()
    if mode not in ('backup', 'restore', 'restore_attendance', 'sync_migrations'):
        return JsonResponse({'error': 'Mode tidak valid. Gunakan "backup", "restore", "restore_attendance", atau "sync_migrations".'}, status=400)

    with _JOB_THREAD_LOCK:
        if _is_job_running():
            return JsonResponse({'error': 'Proses Backup/Recall lain sedang berjalan. Harap tunggu hingga selesai.'}, status=409)

        if mode == 'backup':
            include_media = str(payload.get('include_media', '1')).lower() not in ('0', 'false', 'no')
            force_full_media = str(payload.get('force_full_media', '0')).lower() in ('1', 'true', 'yes', 'on')

            def _run_backup_job():
                try:
                    backup_database.run_backup(include_media=include_media, force_full_media=force_full_media)
                except Exception as exc:
                    backup_database.update_job_status(
                        status='error', progress=100, step='Error', message=str(exc), append_log=f'[ERROR] {exc}'
                    )

            backup_database.update_job_status(
                job_type='backup',
                status='running',
                progress=2,
                step='Menyiapkan Backup',
                message='Menjalankan proses Backup Lengkap ke Google Drive...',
                append_log='Permintaan Backup Lengkap dimulai dari panel Admin Web.',
            )
            _ACTIVE_JOB_THREAD = threading.Thread(target=_run_backup_job, name='SadewaWebBackupJob', daemon=True)
            _ACTIVE_JOB_THREAD.start()
            return JsonResponse({'success': True, 'message': 'Proses Backup Lengkap dimulai di latar belakang.'})

        elif mode == 'restore_attendance':
            from attendance.drive_recall import recall_attendance_from_drive

            file_id = (payload.get('file_id') or '').strip() or None
            recall_mode = (payload.get('recall_mode') or 'merge').strip().lower()
            include_photos = str(payload.get('include_photos', '1')).lower() not in ('0', 'false', 'no')

            def _run_attendance_recall_job():
                try:
                    def _cb(pct, step, msg):
                        backup_database.update_job_status(
                            progress=pct,
                            step=step,
                            message=msg,
                            append_log=msg,
                        )

                    res = recall_attendance_from_drive(
                        file_id=file_id,
                        mode=recall_mode,
                        include_photos=include_photos,
                        progress_callback=_cb,
                    )
                    backup_database.update_job_status(
                        status='success',
                        progress=100,
                        step='Selesai',
                        message=res.get('message', 'Recall Rekap Presensi selesai.'),
                        details=res,
                    )
                except Exception as exc:
                    backup_database.update_job_status(
                        status='error',
                        progress=100,
                        step='Error',
                        message=str(exc),
                        append_log=f'[ERROR] {exc}',
                    )

            backup_database.update_job_status(
                job_type='restore_attendance',
                status='running',
                progress=5,
                step='Menyiapkan Recall Presensi',
                message='Menjalankan proses Recall Rekap Presensi dari Database Google Drive...',
                append_log='Permintaan Recall Rekap Presensi dimulai dari panel Backup & Recall Drive.',
            )
            _ACTIVE_JOB_THREAD = threading.Thread(
                target=_run_attendance_recall_job,
                name='SadewaWebAttendanceRecallJob',
                daemon=True,
            )
            _ACTIVE_JOB_THREAD.start()
            return JsonResponse({'success': True, 'message': 'Proses Recall Rekap Presensi dari Google Drive dimulai.'})

        elif mode == 'sync_migrations':
            def _run_sync_migrations_job():
                try:
                    ok = backup_database.run_django_migrations(prefer_in_process=True)
                    if ok:
                        backup_database.update_job_status(
                            status='success',
                            progress=100,
                            step='Selesai',
                            message='Sinkronisasi skema & migrasi database selesai. Seluruh modul siap diakses.',
                            append_log='[SUKSES] Sinkronisasi migrasi database selesai tanpa error.',
                        )
                    else:
                        backup_database.update_job_status(
                            status='warning',
                            progress=100,
                            step='Peringatan',
                            message='Sinkronisasi migrasi selesai dengan peringatan. Periksa backups/backup.log.',
                            append_log='[PERINGATAN] Sinkronisasi migrasi belum sepenuhnya selesai.',
                        )
                except Exception as exc:
                    backup_database.update_job_status(
                        status='error',
                        progress=100,
                        step='Error',
                        message=str(exc),
                        append_log=f'[ERROR] {exc}',
                    )

            backup_database.update_job_status(
                job_type='sync_migrations',
                status='running',
                progress=15,
                step='Sinkronisasi Migrasi Database',
                message='Menyelaraskan tabel & kolom database agar sesuai versi aplikasi terbaru...',
                append_log='Permintaan Sinkronisasi Migrasi Database dimulai dari panel Admin Web.',
            )
            _ACTIVE_JOB_THREAD = threading.Thread(
                target=_run_sync_migrations_job,
                name='SadewaWebSyncMigrationsJob',
                daemon=True,
            )
            _ACTIVE_JOB_THREAD.start()
            return JsonResponse({'success': True, 'message': 'Proses Sinkronisasi Migrasi Database dimulai.'})

        else:
            file_id = (payload.get('file_id') or '').strip() or None
            include_db = str(payload.get('include_db', '1')).lower() not in ('0', 'false', 'no')
            include_media = str(payload.get('include_media', '1')).lower() not in ('0', 'false', 'no')
            prefer_complete = str(payload.get('prefer_complete', '1')).lower() not in ('0', 'false', 'no')
            create_safety = str(payload.get('create_safety_backup', '1')).lower() not in ('0', 'false', 'no')
            run_migrations = str(payload.get('run_migrations', '1')).lower() not in ('0', 'false', 'no')

            if not include_db and not include_media:
                return JsonResponse({'error': 'Pilih minimal salah satu: Pulihkan Database atau Pulihkan Media (PDF & Foto).'}, status=400)

            def _run_restore_job():
                try:
                    backup_database.restore_from_gdrive(
                        file_id=file_id,
                        include_db=include_db,
                        include_media=include_media,
                        prefer_complete=prefer_complete,
                        create_safety_backup=create_safety,
                        run_migrations=run_migrations,
                        in_process_migrations=True,
                    )
                except Exception as exc:
                    backup_database.update_job_status(
                        status='error', progress=100, step='Error', message=str(exc), append_log=f'[ERROR] {exc}'
                    )

            backup_database.update_job_status(
                job_type='restore',
                status='running',
                progress=2,
                step='Menyiapkan Recall',
                message='Menjalankan proses Recall Lengkap dari Google Drive...',
                append_log='Permintaan Recall / Restore Lengkap dimulai dari panel Admin Web.',
            )
            _ACTIVE_JOB_THREAD = threading.Thread(target=_run_restore_job, name='SadewaWebRestoreJob', daemon=True)
            _ACTIVE_JOB_THREAD.start()
            return JsonResponse({'success': True, 'message': 'Proses Recall Lengkap dari Google Drive dimulai.'})
