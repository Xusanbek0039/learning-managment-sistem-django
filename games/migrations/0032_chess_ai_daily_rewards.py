"""Şaxmatda botni yutganlik uçun coin: Havaskor 5000, Usta 7500, Grossmeyster 10000.

Har bir daraja uçun kuniga faqat 1 marta beriladi (cheklov submit_result'da).
"""
from django.db import migrations

NEW_REWARDS = {'easy': 5000, 'medium': 7500, 'hard': 10000}
OLD_REWARDS = {'easy': 5000, 'medium': 8000, 'hard': 10000}


def _chess_games(Game):
    for game in Game.objects.filter(game_type='external'):
        engine = str((game.config or {}).get('engine') or game.slug).lower()
        if 'chess' in engine or 'shaxmat' in engine:
            yield game


def set_rewards(apps, schema_editor):
    Game = apps.get_model('games', 'Game')
    for game in _chess_games(Game):
        cfg = dict(game.config or {})
        cfg['ai_coin_rewards'] = dict(NEW_REWARDS)
        cfg.pop('daily_ai_coin_limit', None)   # eski "kuniga 3 ta" cheklovi endi işlatilmaydi
        game.config = cfg
        game.save(update_fields=['config'])


def restore_rewards(apps, schema_editor):
    Game = apps.get_model('games', 'Game')
    for game in _chess_games(Game):
        cfg = dict(game.config or {})
        if cfg.get('ai_coin_rewards') == NEW_REWARDS:
            cfg['ai_coin_rewards'] = dict(OLD_REWARDS)
            game.config = cfg
            game.save(update_fields=['config'])


class Migration(migrations.Migration):

    dependencies = [
        ('games', '0031_boardmatch_spectator_seen'),
    ]

    operations = [
        migrations.RunPython(set_rewards, restore_rewards),
    ]
