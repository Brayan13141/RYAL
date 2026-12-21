from django.db import migrations, models

# Tiempo de llegada inicial por vía (semanas); se edita en Catálogos → Fletes.
SEMANAS = {'aereo': 2, 'maritimo': 8, 'nacional': 1}


def sembrar(apps, schema_editor):
    TarifaFlete = apps.get_model('inventario', 'TarifaFlete')
    for via, semanas in SEMANAS.items():
        TarifaFlete.objects.filter(via=via).update(semanas_llegada=semanas)


class Migration(migrations.Migration):

    dependencies = [
        ('inventario', '0012_lote_cancelado'),
    ]

    operations = [
        migrations.AddField(
            model_name='tarifaflete',
            name='semanas_llegada',
            field=models.PositiveSmallIntegerField(default=1, verbose_name='semanas de llegada'),
        ),
        migrations.RunPython(sembrar, migrations.RunPython.noop),
    ]
