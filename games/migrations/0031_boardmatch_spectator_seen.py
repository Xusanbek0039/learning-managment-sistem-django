from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('games', '0030_chess_ai_coin_rewards'),
    ]

    operations = [
        migrations.AddField(
            model_name='boardmatch',
            name='spectator_seen',
            field=models.JSONField(blank=True, default=dict, verbose_name='Tomoşabinlar (oxirgi körinişi)'),
        ),
    ]
