from django.db import migrations


def reset_default_kop_logo_to_static_file(apps, schema_editor):
    """
    Kosongkan override Base64 default_kop_logo pada NotaDinasSetting agar
    logo default Nota Dinas kembali membaca langsung file static/image/logo_unit_asrama.png.
    """
    NotaDinasSetting = apps.get_model('info', 'NotaDinasSetting')
    NotaDinasSetting.objects.exclude(default_kop_logo='').update(default_kop_logo='')


class Migration(migrations.Migration):

    dependencies = [
        ('info', '0022_relax_legacy_nodin_columns'),
    ]

    operations = [
        migrations.RunPython(reset_default_kop_logo_to_static_file, migrations.RunPython.noop),
    ]
