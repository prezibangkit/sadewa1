import datetime
import logging
import threading
import time
from django.db import OperationalError, ProgrammingError, connections
from django.http import HttpResponseRedirect
from django.utils import timezone
from .models import UserLiveSession
from .utils import parse_user_agent, get_client_ip, get_friendly_page_name

_MIGRATION_LOGGER = logging.getLogger(__name__)
_AUTO_MIGRATE_LOCK = threading.Lock()
_LAST_AUTO_MIGRATE_ATTEMPT = 0.0
_AUTO_MIGRATE_COOLDOWN_SECONDS = 30.0

EXCLUDED_PREFIXES = (
    '/static/',
    '/media/',
    '/api/',
    '/sw.js',
    '/manifest.json',
    '/favicon.ico',
)


class ActiveUserTrackingMiddleware:
    """
    Middleware pelacak aktivitas akun live secara waktu nyata (real-time).
    Mencatat sesi aktif pengguna, URL terakhir yang diakses, perangkat, browser, OS, dan IP.
    Dilengkapi mekanisme throttling untuk menjaga efisiensi database MySQL.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path or '/'
        response = self.get_response(request)

        user = getattr(request, 'user', None)
        if user and user.is_authenticated:
            # Lewati aset statis, media, API/AJAX polling, dan aset PWA
            for prefix in EXCLUDED_PREFIXES:
                if path.startswith(prefix):
                    return response

            if (
                request.headers.get('x-requested-with') == 'XMLHttpRequest'
                or 'application/json' in request.headers.get('Accept', '')
                or (response.get('Content-Type') or '').startswith('image/')
            ):
                return response

            # Pastikan session_key terinisialisasi
            if not request.session.session_key:
                try:
                    request.session.save()
                except Exception:
                    pass

            session_key = request.session.session_key
            if session_key:
                now = timezone.now()
                last_db_sync = request.session.get('_live_last_sync')
                last_db_path = request.session.get('_live_last_path')
                should_sync = False

                if not last_db_sync or last_db_path != path:
                    should_sync = True
                else:
                    try:
                        dt = datetime.datetime.fromisoformat(last_db_sync)
                        if (now - dt).total_seconds() >= 60:
                            should_sync = True
                    except Exception:
                        should_sync = True

                if should_sync:
                    try:
                        ip = get_client_ip(request)
                        ua = request.META.get('HTTP_USER_AGENT', '')
                        device, os_name, browser = parse_user_agent(ua)
                        page_name = get_friendly_page_name(path)

                        UserLiveSession.objects.update_or_create(
                            session_key=session_key,
                            defaults={
                                'user': user,
                                'ip_address': ip,
                                'user_agent': ua[:500],
                                'device_type': device,
                                'os_name': os_name,
                                'browser': browser,
                                'last_path': path[:255],
                                'last_page_name': page_name[:150],
                                'is_active': True,
                                'last_activity': now,
                            }
                        )
                        request.session['_live_last_sync'] = now.isoformat()
                        request.session['_live_last_path'] = path
                    except Exception:
                        pass

        return response


def _is_missing_schema_db_error(exc):
    """Mendeteksi error DB akibat kolom/tabel migrasi baru belum diterapkan pasca-recall."""
    if not isinstance(exc, (OperationalError, ProgrammingError)):
        return False
    msg = str(exc).lower()
    return (
        '1054' in msg
        or 'unknown column' in msg
        or '1146' in msg
        or "doesn't exist" in msg
        or 'no such column' in msg
        or 'no such table' in msg
    )


class AutoSyncMigrationMiddleware:
    """
    Middleware pengaman (self-healing) tanpa overhead pada request normal:
    Jika terjadi OperationalError/ProgrammingError akibat kolom/tabel belum bermigrasi
    (misal setelah Recall backup SQL lama di server cPanel tanpa akses SSH/Terminal),
    middleware mengecek apakah benar-benar ada migrasi tertunda lalu menyinkronkannya
    secara in-process dan memuat ulang halaman GET agar pengguna langsung mendapat 200 OK.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        global _LAST_AUTO_MIGRATE_ATTEMPT

        if not _is_missing_schema_db_error(exception):
            return None

        now_mono = time.monotonic()
        with _AUTO_MIGRATE_LOCK:
            if (now_mono - _LAST_AUTO_MIGRATE_ATTEMPT) < _AUTO_MIGRATE_COOLDOWN_SECONDS:
                return None
            try:
                import backup_database
            except Exception:
                return None

            if not backup_database.has_pending_django_migrations():
                return None

            _LAST_AUTO_MIGRATE_ATTEMPT = now_mono
            _MIGRATION_LOGGER.warning(
                'Terdeteksi error skema database (%s) dengan migrasi tertunda; '
                'menjalankan sinkronisasi migrasi otomatis...',
                exception,
            )
            synced = backup_database.run_django_migrations(prefer_in_process=True)
            for conn in connections.all():
                if not getattr(conn, 'in_atomic_block', False):
                    try:
                        conn.close()
                    except Exception:
                        pass

            if synced and not backup_database.has_pending_django_migrations():
                if request.method in ('GET', 'HEAD'):
                    return HttpResponseRedirect(request.get_full_path())

        return None
