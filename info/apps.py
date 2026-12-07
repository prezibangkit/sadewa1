import sys
from django.apps import AppConfig
from django.conf import settings


class InfoConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'info'

    def ready(self):
        # Jalankan auto-scheduler backup di dalam proses web HANYA jika diaktifkan
        # (Default: aktif di PC lokal DEBUG=True, nonaktif di cPanel/production agar
        # tidak membebani worker WSGI/Passenger — di cPanel gunakan Cron Jobs).
        if not getattr(settings, 'ENABLE_IN_PROCESS_AUTO_BACKUP', False):
            return
        skip_cmds = {'test', 'makemigrations', 'migrate', 'collectstatic', 'shell', 'check', 'dbshell'}
        if any(cmd in sys.argv for cmd in skip_cmds):
            return
        try:
            import backup_database
            backup_database.start_background_auto_backup_scheduler()
        except Exception:
            pass
