# Generated manually to fix existing notification link URLs
from django.db import migrations


def fix_notification_links(apps, schema_editor):
    InAppNotification = apps.get_model('notifications', 'InAppNotification')

    # Perbaiki URL legacy / salah rute
    InAppNotification.objects.filter(link_url='/bookings/to-shared/').update(link_url='/pemesanan/daftar/')
    InAppNotification.objects.filter(link_url='/food/paid-orders/').update(link_url='/makanan/pesanan/')
    InAppNotification.objects.filter(link_url='/maintenance/repairs/').update(link_url='/pemeliharaan/status-perbaikan/')

    # Isi URL kosong atau '#' sesuai kategori
    InAppNotification.objects.filter(category='booking', link_url__in=['', '#', '/']).update(link_url='/pemesanan/daftar/')
    InAppNotification.objects.filter(category='food', link_url__in=['', '#', '/']).update(link_url='/makanan/pesanan/')
    InAppNotification.objects.filter(category='damage', link_url__in=['', '#', '/']).update(link_url='/pemeliharaan/status-perbaikan/')


def reverse_fix(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('notifications', '0003_notificationsetting_fonnte_token'),
    ]

    operations = [
        migrations.RunPython(fix_notification_links, reverse_fix),
    ]
