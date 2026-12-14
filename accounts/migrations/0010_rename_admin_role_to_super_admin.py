from django.db import migrations, models


def rename_admin_role_label(apps, schema_editor):
    RoleDefinition = apps.get_model('accounts', 'RoleDefinition')
    RoleDefinition.objects.filter(code='Admin', name='Admin').update(name='Super Admin')


def revert_admin_role_label(apps, schema_editor):
    RoleDefinition = apps.get_model('accounts', 'RoleDefinition')
    RoleDefinition.objects.filter(code='Admin', name='Super Admin').update(name='Admin')


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0009_roledefinition_alter_user_role'),
    ]

    operations = [
        migrations.AlterField(
            model_name='user',
            name='role',
            field=models.CharField(
                choices=[
                    ('Admin', 'Super Admin'),
                    ('Petugas', 'Petugas'),
                    ('Keuangan', 'Keuangan'),
                    ('Monitoring', 'Monitoring'),
                    ('QC Permakanan', 'QC Permakanan'),
                    ('UPU', 'Unit Pengembangan Usaha (UPU)'),
                    ('CS', 'CS'),
                    ('Teknisi', 'Teknisi'),
                    ('User', 'User (Internal)'),
                    ('Viewer', 'Viewer'),
                    ('Kitchen', 'Kitchen'),
                    ('Penjual', 'Penjual'),
                    ('TO', 'Training Officer (TO)'),
                ],
                default='Viewer',
                max_length=50,
                verbose_name='Peran',
            ),
        ),
        migrations.RunPython(rename_admin_role_label, revert_admin_role_label),
    ]
