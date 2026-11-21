import sys
from django.apps import AppConfig


class InfoConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'info'

    def ready(self):
        # Jalankan auto-scheduler backup database ke Google Drive saat server aktif
        skip_cmds = {'test', 'makemigrations', 'migrate', 'collectstatic', 'shell', 'check', 'dbshell'}
        if any(cmd in sys.argv for cmd in skip_cmds):
            return
        try:
            import backup_database
            backup_database.start_background_auto_backup_scheduler()
        except Exception:
            pass
