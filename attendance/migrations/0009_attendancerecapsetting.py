# Generated manually for compatibility with Django 4.2 & 5.2

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('attendance', '0008_attendancegeofencesetting'),
    ]

    operations = [
        migrations.CreateModel(
            name='AttendanceRecapSetting',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('late_tolerance_minutes', models.PositiveIntegerField(default=15, verbose_name='Toleransi Keterlambatan (Menit)')),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('updated_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='updated_attendance_recap_settings', to=settings.AUTH_USER_MODEL, verbose_name='Diperbarui Oleh')),
            ],
            options={
                'verbose_name': 'Pengaturan Rekap Kehadiran',
                'verbose_name_plural': 'Pengaturan Rekap Kehadiran',
            },
        ),
    ]
