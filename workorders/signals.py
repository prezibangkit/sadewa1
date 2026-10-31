from django.contrib.auth.signals import user_logged_in
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from django.utils import timezone
from .models import LaporPAReport
from .services import get_or_create_daily_lapor_pa, sync_damage_reports_to_lapor_pa
from maintenance.models import DamageReport


@receiver(user_logged_in)
def auto_create_lapor_pa_on_login(sender, request, user, **kwargs):
    """
    Otomatis membuat entri dan file PDF LAPOR PA untuk hari berjalan saat petugas / pengguna login.
    """
    try:
        if user and user.is_authenticated:
            get_or_create_daily_lapor_pa(user, report_date=timezone.localdate())
    except Exception as e:
        # Jangan gagalkan proses login bila terjadi kendala database
        pass


@receiver([post_save, post_delete], sender=DamageReport)
def sync_lapor_pa_on_damage_report_change(sender, instance, **kwargs):
    """
    Otomatis memperbarui catatan temuan, laporan kerusakan, perbaikan,
    dan catatan masa lampau pada lembar kerja LAPOR PA hari berjalan
    setiap kali ada laporan kerusakan dibuat, diubah statusnya, atau dihapus.
    """
    try:
        today = timezone.localdate()
        today_reports = LaporPAReport.objects.filter(report_date=today)
        for rep in today_reports:
            sync_damage_reports_to_lapor_pa(rep, save=True)
    except Exception as e:
        pass
