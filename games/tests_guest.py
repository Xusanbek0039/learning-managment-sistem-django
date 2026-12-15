"""Xona havolasi orqali mehmon (loginsiz) öynaşi: games/guest.py, games/guest_views.py."""
import itertools
import json

from django.core.cache import cache
from django.test import TestCase, modify_settings
from django.urls import reverse

from accounts.models import CustomUser

from .external_api import create_room, issue_launch_token
from .models import BoardMatch, Game, GameAttempt

_phone = itertools.count(700)
SKIP_MW = modify_settings(MIDDLEWARE={'remove': [
    'accounts.middleware.DeviceLimitMiddleware',
    'accounts.middleware.ProfileCompletionMiddleware',
]})
API = '/api/v1/games/external'


def make_user(name, coins=1000):
    u = CustomUser.objects.create_user(username=name, password='x', role='student', first_name=name.title(),
                                       phone=f'+9989{next(_phone):07d}')
    CustomUser.objects.filter(pk=u.pk).update(coins=coins)
    u.refresh_from_db()
    return u


@SKIP_MW
class GuestRoomLinkTests(TestCase):
    def setUp(self):
        cache.clear()
        self.game, _ = Game.objects.update_or_create(slug='shaxmat', defaults=dict(
            title='Şaxmat', game_type='external', is_active=True,
            config={'engine': 'chess', 'allow_casual_matches': True, 'allow_coin_matches': True,
                    'min_wager': 5, 'max_wager': 5000}))
        self.host = make_user('host')
        self.room, err = create_room(self.host, self.game, {'mode': 'casual', 'color': 'white'})
        self.assertIsNone(err)
        self.url = reverse('games:board_room_link', args=['shaxmat', self.room.room_code])

    def enter(self, name='Jasur'):
        return self.client.post(self.url, {'name': name})

    def guest_token(self, resp):
        from urllib.parse import parse_qs, urlparse
        return parse_qs(urlparse(resp['Location']).query)['token'][0]

    def api(self, path, token, **body):
        body.update(token=token, game='shaxmat')
        return self.client.post(f'{API}/{path}/', json.dumps(body), content_type='application/json')

    def test_anonymous_sees_name_form(self):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'name="name"')
        self.assertContains(r, self.room.room_code)

    def test_logged_in_user_goes_to_normal_launch(self):
        self.client.force_login(make_user('friend'))
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 302)
        self.assertIn(f'/games/shaxmat/launch/?room={self.room.room_code}', r['Location'])

    def test_name_creates_guest_and_redirects_to_game(self):
        r = self.enter('Jasur')
        self.assertEqual(r.status_code, 302)
        self.assertIn('/static/games/shaxmat/index.html?', r['Location'])
        self.assertIn(f'room={self.room.room_code}', r['Location'])
        self.assertIn('guest=1', r['Location'])
        g = CustomUser.objects.get(role='guest')
        self.assertEqual(g.first_name, 'Jasur')
        self.assertFalse(g.has_usable_password())
        self.assertLess(g.student_id, 0)        # öquvçilarning 5 xonali ID'larini egallamaydi
        # Django sessiyasiga login qilinmaydi
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_same_browser_reuses_guest(self):
        self.enter('Jasur')
        self.enter('Jasurbek')
        self.assertEqual(CustomUser.objects.filter(role='guest').count(), 1)
        self.assertEqual(CustomUser.objects.get(role='guest').first_name, 'Jasurbek')

    def test_bad_name_rejected(self):
        for bad in ('', 'a', '123', '<script>', 'x' * 40):
            r = self.enter(bad)
            self.assertEqual(r.status_code, 400, bad)
        self.assertFalse(CustomUser.objects.filter(role='guest').exists())

    def test_guest_can_join_and_play_but_not_other_endpoints(self):
        token = self.guest_token(self.enter())
        v = self.api('verify', token).json()
        self.assertTrue(v['ok'])
        self.assertEqual(v['user'].get('guest'), 1)
        j = self.api('mp/room', token, action='join', code=self.room.room_code).json()
        self.assertTrue(j['ok'], j)
        self.assertEqual(j['match']['status'], 'active')
        self.assertTrue(j['match']['black_player']['guest'])
        self.assertEqual(self.api('mp/state', token, match_id=self.room.pk).status_code, 200)
        # Taqiqlanganlar: tasodifiy raqib, xona oçiş, taklif, bot, gamify, natija yuboriş
        self.assertEqual(self.api('mp/find', token, mode='casual').status_code, 403)
        self.assertEqual(self.api('mp/room', token, action='create', mode='casual').status_code, 403)
        self.assertEqual(self.api('mp/invite', token, action='list').status_code, 403)
        self.assertEqual(self.api('ai/start', token, difficulty='easy').status_code, 403)
        self.assertEqual(self.api('gx/profile', token).status_code, 403)
        self.assertEqual(self.api('result', token, result='win', score=100, time_spent=60).status_code, 403)

    def test_guest_match_end_records_only_registered_player(self):
        token = self.guest_token(self.enter())
        self.api('mp/room', token, action='join', code=self.room.room_code)
        r = self.api('mp/resign', token, match_id=self.room.pk)
        self.assertEqual(r.status_code, 200, r.content)
        self.room.refresh_from_db()
        self.assertIn(self.room.status, ('ended', 'abandoned'))
        guest = CustomUser.objects.get(role='guest')
        self.assertFalse(GameAttempt.objects.filter(user=guest).exists())

    def test_coin_room_closed_to_guests(self):
        token = self.guest_token(self.enter())   # host yangi xona oçsa, eski xonasi yopiladi
        coin_room, err = create_room(self.host, self.game, {'mode': 'coin', 'wager': 50, 'color': 'white'})
        self.assertIsNone(err)
        url = reverse('games:board_room_link', args=['shaxmat', coin_room.room_code])
        self.assertEqual(self.client.get(url).status_code, 403)
        # Kod bilan API orqali ham kira olmaydi
        r = self.api('mp/room', token, action='join', code=coin_room.room_code)
        self.assertEqual(r.status_code, 403)
        coin_room.refresh_from_db()
        self.assertEqual(coin_room.status, 'waiting')

    def test_unknown_room_404(self):
        url = reverse('games:board_room_link', args=['shaxmat', 'ZZZZZ'])
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_full_room_refused_for_new_guest(self):
        other = make_user('other')
        from .external_api import join_room
        join_room(other, self.game, self.room.room_code)
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, 409)

    def test_guest_creation_rate_limited_per_ip(self):
        from . import guest
        for i in range(guest.CREATE_LIMIT):
            self.client.cookies.clear()
            self.assertEqual(self.enter('Ali').status_code, 302)
        self.client.cookies.clear()
        self.assertEqual(self.enter('Ali').status_code, 429)

    def test_guest_token_cannot_use_regular_launch_token_paths(self):
        # Mehmon tokeni oddiy öquvçi tokeni emas — role tokenda 'guest'
        self.enter()
        g = CustomUser.objects.get(role='guest')
        tok = issue_launch_token(g, self.game)
        self.assertEqual(self.api('ai/move', tok).status_code, 403)
