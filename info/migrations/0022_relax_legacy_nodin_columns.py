from django.db import migrations


def relax_legacy_nodin_columns(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != 'mysql':
        return

    with connection.cursor() as cursor:
        # 1. info_notadinas: salin sig_date_text lama ke letter_place_date jika kosong,
        #    lalu buat kolom legacy opsional/nullable dengan nilai default aman agar INSERT tidak gagal.
        cursor.execute("SHOW COLUMNS FROM info_notadinas")
        nodin_cols = {row[0] for row in cursor.fetchall()}

        if 'sig_date_text' in nodin_cols and 'letter_place_date' in nodin_cols:
            cursor.execute(
                "UPDATE info_notadinas "
                "SET letter_place_date = sig_date_text "
                "WHERE (letter_place_date = '' OR letter_place_date IS NULL) "
                "AND sig_date_text IS NOT NULL AND sig_date_text != ''"
            )

        legacy_nodin_alters = {
            'sig_date_text': "ALTER TABLE info_notadinas MODIFY COLUMN sig_date_text varchar(255) NULL DEFAULT ''",
            'table_cell_padding': "ALTER TABLE info_notadinas MODIFY COLUMN table_cell_padding smallint(5) unsigned NULL DEFAULT 5",
            'table_col_widths': "ALTER TABLE info_notadinas MODIFY COLUMN table_col_widths longtext NULL",
            'table_font_size': "ALTER TABLE info_notadinas MODIFY COLUMN table_font_size smallint(5) unsigned NULL DEFAULT 10",
            'table_width_pct': "ALTER TABLE info_notadinas MODIFY COLUMN table_width_pct smallint(5) unsigned NULL DEFAULT 100",
        }
        for col, sql in legacy_nodin_alters.items():
            if col in nodin_cols:
                cursor.execute(sql)

        # 2. info_notadinassetting: buat kolom legacy default_sig_date_text nullable dengan default aman.
        cursor.execute("SHOW COLUMNS FROM info_notadinassetting")
        setting_cols = {row[0] for row in cursor.fetchall()}
        if 'default_sig_date_text' in setting_cols:
            cursor.execute(
                "ALTER TABLE info_notadinassetting "
                "MODIFY COLUMN default_sig_date_text varchar(255) NULL DEFAULT ''"
            )


class Migration(migrations.Migration):

    dependencies = [
        ('info', '0021_notadinas_letter_place_notadinas_letter_place_date_and_more'),
    ]

    operations = [
        migrations.RunPython(relax_legacy_nodin_columns, migrations.RunPython.noop),
    ]
