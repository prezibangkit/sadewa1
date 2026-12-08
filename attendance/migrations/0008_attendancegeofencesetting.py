# Generated manually for compatibility with Django 4.2 & 5.2

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('attendance', '0007_dutyscheduleplan_shift_quotas'),
    ]

    operations = [
        migrations.CreateModel(
            name='AttendanceGeofenceSetting',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('is_active', models.BooleanField(default=False, verbose_name='Aktifkan Pembatasan Radius Area Presensi')),
                ('location_name', models.CharField(default='Asrama BP3 Curug', max_length=150, verbose_name='Nama Titik Lokasi')),
                ('latitude', models.FloatField(blank=True, null=True, verbose_name='Latitude Titik Pusat')),
                ('longitude', models.FloatField(blank=True, null=True, verbose_name='Longitude Titik Pusat')),
                ('radius_meters', models.PositiveIntegerField(default=100, verbose_name='Radius Area Presensi (Meter)')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='updated_attendance_geofences', to=settings.AUTH_USER_MODEL, verbose_name='Diperbarui Oleh')),
            ],
            options={
                'verbose_name': 'Pengaturan Lokasi & Radius Presensi',
                'verbose_name_plural': 'Pengaturan Lokasi & Radius Presensi',
            },
        ),
    ]
