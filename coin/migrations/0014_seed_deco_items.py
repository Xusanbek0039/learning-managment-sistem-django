from django.db import migrations


def seed(apps, schema_editor):
    from coin.deco_sync import sync_catalog
    sync_catalog(apps.get_model('coin', 'DecoItem'))


class Migration(migrations.Migration):
    dependencies = [('coin', '0013_deco_items')]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
