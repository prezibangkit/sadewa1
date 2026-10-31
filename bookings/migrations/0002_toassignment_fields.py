import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('bookings', '0001_initial'),
        ('rooms', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterModelOptions(
            name='toassignment',
            options={
                'ordering': ['-created_at'],
                'verbose_name': 'Request Kuota Kamar TO',
                'verbose_name_plural': 'Daftar Request Kuota Kamar TO',
            },
        ),
        migrations.AddField(
            model_name='toassignment',
            name='code',
            field=models.CharField(blank=True, max_length=50, null=True, unique=True, verbose_name='Kode Request TO'),
        ),
        migrations.AddField(
            model_name='toassignment',
            name='rooms_requested',
            field=models.IntegerField(default=1, verbose_name='Jumlah Kuota Kamar'),
        ),
        migrations.AddField(
            model_name='toassignment',
            name='room_type_preference',
            field=models.CharField(
                choices=[('Executive', 'Executive'), ('Standard', 'Standar'), ('Semua Type', 'Semua Type')],
                default='Semua Type',
                max_length=30,
                verbose_name='Type Kamar',
            ),
        ),
        migrations.AddField(
            model_name='toassignment',
            name='confirmed_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='confirmed_to_assignments',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name='toassignment',
            name='confirmed_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='check_in',
            field=models.DateField(verbose_name='Tanggal Check-In'),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='check_out',
            field=models.DateField(verbose_name='Tanggal Check-Out'),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='fill_mode',
            field=models.CharField(
                choices=[('Sharing Room', 'Sharing Room'), ('Single Room', 'Single Room')],
                default='Sharing Room',
                max_length=50,
                verbose_name='Kapasitas per Kamar',
            ),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='gender_split',
            field=models.CharField(
                blank=True,
                choices=[('Sesama Jenis', 'Sesama Jenis'), ('Beda Jenis Kelamin', 'Beda Jenis Kelamin')],
                default='Sesama Jenis',
                max_length=50,
                verbose_name='Penghuni dalam 1 Kamar',
            ),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='rooms',
            field=models.ManyToManyField(blank=True, related_name='to_assignments', to='rooms.room'),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='status',
            field=models.CharField(
                choices=[
                    ('Menunggu', 'Menunggu'),
                    ('Sudah Dikonfirmasi', 'Sudah Dikonfirmasi'),
                    ('Selesai', 'Selesai'),
                    ('Batal', 'Batal'),
                ],
                default='Menunggu',
                max_length=30,
            ),
        ),
        migrations.AlterField(
            model_name='toassignment',
            name='to_user',
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.CASCADE,
                related_name='to_assignments',
                to=settings.AUTH_USER_MODEL,
                verbose_name='Training Officer',
            ),
        ),
        migrations.AddField(
            model_name='reservation',
            name='to_assignment',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='reservations',
                to='bookings.toassignment',
            ),
        ),
    ]
