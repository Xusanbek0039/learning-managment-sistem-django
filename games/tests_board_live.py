"""♟ Taxta öyinlari: vaqt nazorati, rang tanlaş, bot öyinini serverga yoziş, durang,
çat, döstni taklif qiliş, tarix / qayta köriş / PGN va jonli tomoşa."""
from datetime import timedelta

from django.utils import timezone

from accounts.models import Message
from games.board_live import check_flag, export_text, setup_clock
from games.external_api import _initial_chess_board, _initial_shashka_board, issue_launch_token
from games.models import BoardMatch
from games.tests_anticheat import AntiCheatBase, clone

API = '/api/v1/games/external/'


def chess_after(*moves):
    """Boşlanğiç pozitsiyadan [(fr, fc, tr, tc), ...] yurişlarni bajaradi (oddiy yurişlar uçun)."""
    b = clone(_initial_chess_board())
    for fr, fc, tr, tc in moves:
        piece = dict(b[fr][fc], moved=True)
        b[tr][tc], b[fr][fc] = piece, None
    return b


E4 = (6, 4, 4, 4)
E5 = (1, 4, 3, 4)
NF3 = (7, 6, 5, 5)
NF6 = (0, 6, 2, 5)
NG1 = (5, 5, 7, 6)
NG8 = (2, 5, 0, 6)


class LiveBase(AntiCheatBase):
    def login(self, user):
        """force_login + DeviceLimitMiddleware kutadigan faol sessiya yozuvi."""
        from accounts.models import UserSession
        type(user).objects.filter(pk=user.pk).update(is_profile_completed=True, birth_date='2010-01-01')
        self.client.force_login(user)
        UserSession.objects.create(user=user, session_key=self.client.session.session_key, is_active=True,
                                   expires_at=timezone.now() + timedelta(days=1))

    def api(self, path, user, game=None, **body):
        game = game or self.chess
        body.update(token=issue_launch_token(user, game), game=game.slug)
        return self.post(API + path, body)


class ClockTests(LiveBase):
    def test_flag_fall_ends_match_for_opponent(self):
        m = self.match(self.chess, chess_after(E4, E5), time_base=60, move_count=2)
        setup_clock(m)
        m.turn_started_at = timezone.now() - timedelta(seconds=70)
        m.save()
        self.assertTrue(check_flag(m))
        m.refresh_from_db()
        self.assertEqual((m.status, m.winner, m.end_reason), ('ended', 'black', 'timeout'))

    def test_move_after_flag_rejected(self):
        m = self.match(self.chess, chess_after(E4, E5), time_base=60, move_count=2)
        setup_clock(m)
        m.turn_started_at = timezone.now() - timedelta(seconds=90)
        m.save()
        resp = self.move(self.chess, m, self.white, chess_after(E4, E5, NF3))
        self.assertEqual(resp.status_code, 409)
        m.refresh_from_db()
        self.assertEqual((m.status, m.winner, m.end_reason), ('ended', 'black', 'timeout'))

    def test_increment_added_and_first_moves_free(self):
        m = self.match(self.chess, _initial_chess_board(), time_base=60, time_increment=5)
        setup_clock(m)
        m.save()
        self.assertEqual(self.move(self.chess, m, self.white, chess_after(E4)).status_code, 200)
        m.refresh_from_db()
        self.assertIsNone(m.turn_started_at)   # birinçi yuriş bepul — soat hali yurmaydi
        self.assertEqual(self.move(self.chess, m, self.black, chess_after(E4, E5)).status_code, 200)
        m.refresh_from_db()
        self.assertIsNotNone(m.turn_started_at)
        state = self.api('mp/state/', self.white, match_id=m.pk).json()['match']
        self.assertEqual(state['clock']['running'], 'white')
        self.assertEqual(state['clock']['label'], '1+5')


class ColorPreferenceTests(LiveBase):
    def test_opposite_preferences_are_paired(self):
        a = self.api('mp/find/', self.white, color='black').json()['match']
        self.assertEqual((a['status'], a['your_role']), ('waiting', 'black'))
        b = self.api('mp/find/', self.black, color='white').json()['match']
        self.assertEqual((b['status'], b['your_role'], b['id']), ('active', 'white', a['id']))

    def test_same_fixed_preference_not_paired(self):
        a = self.api('mp/find/', self.white, color='black').json()['match']
        b = self.api('mp/find/', self.black, color='black').json()['match']
        self.assertNotEqual(a['id'], b['id'])
        self.assertEqual(b['status'], 'waiting')

    def test_flexible_creator_is_swapped(self):
        a = self.api('mp/find/', self.white, color='random').json()['match']
        self.assertEqual(a['your_role'], 'white')
        b = self.api('mp/find/', self.black, color='white').json()['match']
        self.assertEqual((b['id'], b['status'], b['your_role']), (a['id'], 'active', 'white'))
        m = BoardMatch.objects.get(pk=a['id'])
        self.assertEqual((m.white_player_id, m.black_player_id), (self.black.pk, self.white.pk))

    def test_time_control_must_match(self):
        a = self.api('mp/find/', self.white, color='random', tc_base=180, tc_inc=2).json()['match']
        b = self.api('mp/find/', self.black, color='random', tc_base=600, tc_inc=0).json()['match']
        self.assertNotEqual(a['id'], b['id'])
        c = self.api('mp/find/', self.user('ac-third'), color='random', tc_base=180, tc_inc=2).json()['match']
        self.assertEqual((c['id'], c['status'], c['time_control']), (a['id'], 'active', [180, 2]))

    def test_private_room_not_joined_by_random_search(self):
        room = self.api('mp/room/', self.white, action='create', color='white').json()['match']
        found = self.api('mp/find/', self.black).json()['match']
        self.assertNotEqual(found['id'], room['id'])
        self.assertEqual(BoardMatch.objects.get(pk=room['id']).status, 'waiting')

    def test_room_creator_color_choice(self):
        room = self.api('mp/room/', self.white, action='create', color='black', tc_base=300, tc_inc=3).json()['match']
        self.assertEqual(room['your_role'], 'black')
        joined = self.api('mp/room/', self.black, action='join', code=room['room_code']).json()['match']
        self.assertEqual((joined['status'], joined['your_role'], joined['time_control']), ('active', 'white', [300, 3]))


class DrawOfferTests(LiveBase):
    def setUp(self):
        super().setUp()
        self.m = self.match(self.chess, chess_after(E4, E5), move_count=2)

    def test_offer_and_accept(self):
        r = self.api('mp/draw/', self.white, match_id=self.m.pk, action='offer')
        self.assertEqual(r.json()['match']['draw_offer_by'], 'white')
        ping = self.api('mp/ping/', self.black, match_id=self.m.pk).json()
        self.assertEqual(ping['do'], 'white')
        r = self.api('mp/draw/', self.black, match_id=self.m.pk, action='accept')
        self.assertEqual(r.status_code, 200)
        self.m.refresh_from_db()
        self.assertEqual((self.m.status, self.m.winner, self.m.end_reason), ('ended', 'draw', 'draw_agreed'))

    def test_cannot_accept_own_offer_or_offer_too_early(self):
        self.api('mp/draw/', self.white, match_id=self.m.pk, action='offer')
        self.assertEqual(self.api('mp/draw/', self.white, match_id=self.m.pk, action='accept').status_code, 409)
        early = self.match(self.chess, _initial_chess_board())
        self.assertEqual(self.api('mp/draw/', self.white, match_id=early.pk, action='offer').status_code, 400)

    def test_own_move_keeps_offer_and_opponent_move_declines(self):
        self.api('mp/draw/', self.white, match_id=self.m.pk, action='offer')
        self.assertEqual(self.move(self.chess, self.m, self.white, chess_after(E4, E5, NF3)).status_code, 200)
        self.m.refresh_from_db()
        self.assertEqual(self.m.draw_offer_by, 'white')
        self.assertEqual(self.move(self.chess, self.m, self.black, chess_after(E4, E5, NF3, NF6)).status_code, 200)
        self.m.refresh_from_db()
        self.assertEqual(self.m.draw_offer_by, '')

    def test_decline(self):
        self.api('mp/draw/', self.white, match_id=self.m.pk, action='offer')
        self.api('mp/draw/', self.black, match_id=self.m.pk, action='decline')
        self.m.refresh_from_db()
        self.assertEqual((self.m.draw_offer_by, self.m.status), ('', 'active'))


class ChatTests(LiveBase):
    def test_preset_phrase_only_and_rate_limited(self):
        m = self.match(self.chess, _initial_chess_board())
        r = self.api('mp/chat/', self.white, match_id=m.pk, key='gl')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['chat'][0]['r'], 'white')
        self.assertIn('Omad', r.json()['chat'][0]['text'])
        self.assertEqual(self.api('mp/chat/', self.white, match_id=m.pk, key='gg').status_code, 429)
        self.assertEqual(self.api('mp/chat/', self.black, match_id=m.pk, key='<script>').status_code, 400)
        ping = self.api('mp/ping/', self.black, match_id=m.pk).json()
        self.assertEqual(ping['cc'], 1)

    def test_outsider_cannot_chat(self):
        m = self.match(self.chess, _initial_chess_board())
        r = self.api('mp/chat/', self.user('ac-outsider'), match_id=m.pk, key='gl')
        self.assertIn(r.status_code, (403, 404))


class InviteTests(LiveBase):
    def test_invite_send_notify_accept(self):
        r = self.api('mp/invite/', self.white, action='send', user_id=self.black.pk, color='white', tc_base=180, tc_inc=2)
        self.assertEqual(r.status_code, 200, r.content)
        match_id = r.json()['match']['id']
        self.assertTrue(Message.objects.filter(recipient=self.black, sender=self.white).exists())
        incoming = self.api('mp/invite/', self.black, action='list').json()['incoming']
        self.assertEqual([(i['match_id'], i['your_color']) for i in incoming], [(match_id, 'black')])
        acc = self.api('mp/invite/', self.black, action='accept', match_id=match_id)
        self.assertEqual(acc.json()['match']['status'], 'active')
        self.assertEqual(acc.json()['match']['your_role'], 'black')

    def test_stranger_cannot_use_invite_code(self):
        r = self.api('mp/invite/', self.white, action='send', user_id=self.black.pk)
        code = r.json()['match']['room_code']
        self.assertEqual(self.api('mp/room/', self.user('ac-stranger'), action='join', code=code).status_code, 403)

    def test_decline_closes_room(self):
        r = self.api('mp/invite/', self.white, action='send', user_id=self.black.pk)
        match_id = r.json()['match']['id']
        self.api('mp/invite/', self.black, action='decline', match_id=match_id)
        self.assertEqual(BoardMatch.objects.get(pk=match_id).status, 'abandoned')

    def test_search_players(self):
        players = self.api('mp/invite/', self.white, action='search', q='ac-bl').json()['players']
        self.assertIn(self.black.pk, [p['id'] for p in players])
        self.assertNotIn(self.white.pk, [p['id'] for p in players])


class AiMatchTests(LiveBase):
    def start(self, color='white', **extra):
        r = self.api('ai/start/', self.white, difficulty='hard', color=color, **extra)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()['match']

    def test_start_as_black_and_bot_moves_first(self):
        m = self.start('black')
        self.assertEqual((m['your_role'], m['ai_role'], m['mode']), ('black', 'white', 'ai'))
        r = self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4))
        self.assertEqual(r.status_code, 200, r.content)
        r = self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5), great=True)
        obj = BoardMatch.objects.get(pk=m['id'])
        self.assertEqual([mv['san'] for mv in obj.moves], ['e4', 'e5'])
        self.assertTrue(obj.moves[1].get('g'))

    def test_illegal_board_rejected(self):
        m = self.start()
        fake = clone(_initial_chess_board())
        fake[0][3] = None   # qora vazirni öçiriş
        self.assertEqual(self.api('ai/move/', self.white, match_id=m['id'], board=fake).status_code, 400)

    def test_human_clock_runs_out(self):
        m = self.start('white', tc_base=60)
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4))
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5))
        BoardMatch.objects.filter(pk=m['id']).update(turn_started_at=timezone.now() - timedelta(seconds=120))
        r = self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5, NF3))
        self.assertEqual(r.status_code, 409)
        self.assertEqual((r.json()['match']['winner'], r.json()['match']['end_reason']), ('black', 'timeout'))

    def test_bot_clock_runs_out(self):
        m = self.start('white', tc_base=60)
        self.assertEqual((m['clock']['white'], m['clock']['black']), (60000, 60000))   # botning ham soati bor
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4))
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5))
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5, NF3))
        BoardMatch.objects.filter(pk=m['id']).update(turn_started_at=timezone.now() - timedelta(seconds=120))
        r = self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5, NF3, NF6))
        self.assertEqual(r.status_code, 409)
        self.assertEqual((r.json()['match']['winner'], r.json()['match']['end_reason']), ('white', 'timeout'))
        # Ğalaba qabul qilinadi (mat şart emas), lekin coin berilmaydi
        body = {'result': 'win', 'score': 1, 'time_spent': 60,
                'meta': {'mode': 'ai', 'difficulty': 'hard', 'color': 'white', 'match_id': m['id'],
                         'end_reason': 'timeout', 'history': [[6, 4, 4, 4, ''], [1, 4, 3, 4, ''], [7, 6, 5, 5, '']]}}
        r = self.api('result/', self.white, **body)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['coins_awarded'], 0)

    def test_bot_clock_charged(self):
        m = self.start('white', tc_base=60)
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4))
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5))
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5, NF3))
        BoardMatch.objects.filter(pk=m['id']).update(turn_started_at=timezone.now() - timedelta(seconds=10))
        r = self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5, NF3, NF6))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertLess(r.json()['match']['clock']['black'], 51000)

    def test_win_rejected_when_player_flagged(self):
        m = self.start('white', tc_base=60)
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4))
        self.api('ai/move/', self.white, match_id=m['id'], board=chess_after(E4, E5))
        BoardMatch.objects.filter(pk=m['id']).update(turn_started_at=timezone.now() - timedelta(seconds=120))
        body = {'result': 'win', 'score': 1, 'time_spent': 60,
                'meta': {'mode': 'ai', 'difficulty': 'hard', 'color': 'white', 'match_id': m['id'],
                         'history': [[6, 4, 4, 4, ''], [1, 4, 3, 4, '']]}}
        self.assertEqual(self.api('result/', self.white, **body).status_code, 403)

    def test_same_token_two_games_both_saved(self):
        """Bitta sahifada (bitta token) ketma-ket ikki partiya — ikkinçisi "allaqaçon yuborilgan" bölmaydi."""
        from games.external_api import issue_launch_token
        token = issue_launch_token(self.white, self.chess)
        for _ in range(2):
            m = self.api('ai/start/', self.white, difficulty='easy', color='white').json()['match']
            body = {'token': token, 'game': self.chess.slug, 'result': 'lose', 'score': 0, 'time_spent': 60,
                    'meta': {'mode': 'ai', 'difficulty': 'easy', 'color': 'white', 'match_id': m['id']}}
            r = self.post(API + 'result/', body)
            self.assertEqual(r.status_code, 200, r.content)
            # aynan şu partiyani qayta yuboriş — rad etiladi
            self.assertEqual(self.post(API + 'result/', body).status_code, 409)

    def test_new_start_abandons_previous(self):
        first = self.start()
        self.start()
        self.assertEqual(BoardMatch.objects.get(pk=first['id']).status, 'abandoned')

    def test_draw_agreed_with_bot(self):
        m = self.start()
        shuffle = [[7, 6, 5, 5, ''], [0, 6, 2, 5, ''], [5, 5, 7, 6, ''], [2, 5, 0, 6, '']] * 5   # 20 yarim yuriş
        body = {'result': 'draw', 'score': 1, 'time_spent': 60,
                'meta': {'mode': 'ai', 'difficulty': 'hard', 'color': 'white', 'match_id': m['id'],
                         'draw_agreed': True, 'end_reason': 'draw_agreed', 'history': shuffle}}
        r = self.api('result/', self.white, **body)
        self.assertEqual(r.status_code, 200, r.content)
        obj = BoardMatch.objects.get(pk=m['id'])
        self.assertEqual((obj.status, obj.winner, obj.end_reason), ('ended', 'draw', 'draw_agreed'))

    def test_short_draw_agreed_rejected(self):
        body = {'result': 'draw', 'score': 1, 'time_spent': 60,
                'meta': {'mode': 'ai', 'difficulty': 'hard', 'draw_agreed': True,
                         'history': [[7, 6, 5, 5, ''], [0, 6, 2, 5, '']]}}
        self.assertEqual(self.api('result/', self.white, **body).status_code, 403)

    def test_color_mismatch_rejected(self):
        m = self.start('black')
        body = {'result': 'lose', 'score': 0, 'time_spent': 60,
                'meta': {'mode': 'ai', 'difficulty': 'hard', 'color': 'white', 'match_id': m['id']}}
        self.assertEqual(self.api('result/', self.white, **body).status_code, 403)

    def test_checkers_ai_match(self):
        r = self.api('ai/start/', self.white, game=self.checkers, difficulty='easy', color='white')
        m = r.json()['match']
        b = clone(_initial_shashka_board())
        # oq: (5,0) -> (4,1)
        b[4][1], b[5][0] = b[5][0], None
        r = self.api('ai/move/', self.white, game=self.checkers, match_id=m['id'], board=b)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(len(BoardMatch.objects.get(pk=m['id']).moves), 1)


class ExportAndViewTests(LiveBase):
    def setUp(self):
        super().setUp()
        self.m = self.match(self.chess, _initial_chess_board(), time_base=180, time_increment=2)
        setup_clock(self.m)
        self.m.save()
        self.move(self.chess, self.m, self.white, chess_after(E4))
        self.move(self.chess, self.m, self.black, chess_after(E4, E5))
        self.m.refresh_from_db()

    def test_pgn_export(self):
        name, text, mime = export_text(self.m)
        self.assertTrue(name.endswith('.pgn'))
        self.assertIn('[TimeControl "180+2"]', text)
        self.assertIn('1. e4 e5', text)
        self.assertIn('[Result "*"]', text)

    def test_history_replay_pgn_views(self):
        BoardMatch.objects.filter(pk=self.m.pk).update(status='ended', winner='white', end_reason='resign',
                                                       ended_at=timezone.now())
        self.login(self.white)
        r = self.client.get('/games/board/history/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Qayta köriş')
        r = self.client.get(f'/games/board/{self.m.pk}/replay/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'rp-data')
        r = self.client.get(f'/games/board/{self.m.pk}/pgn/')
        self.assertEqual(r.status_code, 200)
        self.assertIn('attachment', r['Content-Disposition'])
        self.assertIn(b'1-0', r.content)

    def test_live_api_and_spectate_include_ai_match(self):
        ai = self.api('ai/start/', self.white, difficulty='medium', color='white').json()['match']
        viewer = self.user('ac-viewer')
        self.login(viewer)
        r = self.client.get('/games/live/api/')
        self.assertEqual(r.status_code, 200)
        ids = [c['id'] for c in r.json()['cards']]
        self.assertIn(ai['id'], ids)
        self.assertIn(self.m.pk, ids)
        self.assertEqual(self.client.get('/games/live/').status_code, 200)
        r = self.client.get(f'/games/live/{ai["id"]}/')
        self.assertEqual(r.status_code, 200)
        r = self.client.get(f'/games/live/{self.m.pk}/state/?moves_from=1')
        data = r.json()
        self.assertEqual((data['moves_from'], len(data['moves'])), (1, 1))

    def test_names_are_escaped_on_live_page(self):
        CustomUser = type(self.white)
        CustomUser.objects.filter(pk=self.white.pk).update(first_name='<img src=x onerror=alert(1)>')
        self.login(self.black)
        r = self.client.get(f'/games/live/{self.m.pk}/')
        self.assertNotContains(r, '<img src=x onerror=alert(1)>')


class IdleArenaTests(LiveBase):
    def test_empty_arena_shows_quick_start(self):
        self.login(self.white)
        r = self.client.get('/games/live/')
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'id="lv-idle"')
        self.assertContains(r, '/games/shaxmat/launch/')
        self.assertContains(r, '/games/shashka/launch/')
        self.assertEqual(r.context['cards'], [])


class SpectatorPresenceTests(LiveBase):
    """Öyinçi (bot bilan ham, odam bilan ham) kim tomoşa qilayotganini köradi."""

    def spectators(self, user, match_id, game=None):
        return self.api('board/spectators/', user, game=game, match_id=match_id)

    def test_player_sees_spectator_of_ai_game(self):
        ai = self.api('ai/start/', self.white, difficulty='easy', color='white').json()['match']
        self.assertEqual(self.spectators(self.white, ai['id']).json()['count'], 0)
        viewer = self.user('sp-viewer', first_name='Ali')
        self.login(viewer)
        self.assertEqual(self.client.get(f'/games/live/{ai["id"]}/').status_code, 200)
        data = self.spectators(self.white, ai['id']).json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['spectators'][0]['id'], viewer.id)
        self.assertEqual(data['spectators'][0]['initial'], 'A')

    def test_both_players_of_mp_game_see_spectator_and_leave_removes(self):
        m = self.match(self.chess, chess_after(E4), move_count=1)
        viewer = self.user('sp-viewer2')
        self.login(viewer)
        self.client.get(f'/games/live/{m.pk}/')
        for player in (self.white, self.black):
            self.assertEqual(self.spectators(player, m.pk).json()['count'], 1)
        self.assertEqual(self.client.post(f'/games/live/{m.pk}/leave/').status_code, 200)
        self.assertEqual(self.spectators(self.white, m.pk).json()['count'], 0)
        m.refresh_from_db()
        self.assertIn(viewer.id, m.spectator_ids)       # jami tarixda qoladi

    def test_stale_spectator_expires(self):
        import time
        m = self.match(self.chess, chess_after(E4), move_count=1)
        viewer = self.user('sp-viewer3')
        m.spectator_seen = {str(viewer.id): int(time.time()) - 60}
        m.save(update_fields=['spectator_seen'])
        self.assertEqual(self.spectators(self.white, m.pk).json()['count'], 0)
        self.assertEqual(m.spectator_count, 0)

    def test_players_are_not_listed_as_spectators(self):
        m = self.match(self.chess, chess_after(E4), move_count=1)
        self.login(self.black)
        self.client.get(f'/games/live/{m.pk}/state/')
        self.assertEqual(self.spectators(self.white, m.pk).json()['count'], 0)

    def test_only_participants_can_ask(self):
        m = self.match(self.chess, chess_after(E4), move_count=1)
        outsider = self.user('sp-outsider')
        self.assertEqual(self.spectators(outsider, m.pk).status_code, 403)
