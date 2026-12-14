"""Şaxmatda botni yutganlik uçun yangi coin mukofotlari: oson 5000, örta 8000, qiyin 10000.

Faqat engine='chess' bölgan öyinlarning config.ai_coin_rewards qiymati yangilanadi
(şaşka va boşqa öyinlarda coin berilmaydi — özgarmaydi).
"""
from django.db import migrations

NEW_REWARDS = {'easy': 5000, 'medium': 8000, 'hard': 10000}
OLD_REWARDS = {'easy': 25, 'medium': 35, 'hard': 50}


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
        ('games', '0029_board_live_features'),
    ]

    operations = [
        migrations.RunPython(set_rewards, restore_rewards),
    ]
