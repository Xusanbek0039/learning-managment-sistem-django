import datetime
from datetime import timedelta
from unittest import mock

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import new_year
from accounts.models import Certificate, CustomUser, Profession, UserSession, VideoLesson, VideoProgress
from coin.models import CoinTransaction


def on(year, month, day):
    return mock.patch.object(new_year, '_today', return_value=datetime.date(year, month, day))


class NewYearSeasonTests(TestCase):
    """Mavsum çegaralari: 13-noyabr … 14-yanvar, 1-yanvardan tabrik bosqiçi."""

    def test_window_boundaries(self):
        cases = [
            ((2026, 11, 12), None), ((2026, 11, 13), 'before'), ((2026, 12, 31), 'before'),
            ((2027, 1, 1), 'after'), ((2027, 1, 14), 'after'), ((2027, 1, 15), None), ((2027, 6, 1), None),
        ]
        for day, phase in cases:
            with on(*day):
                season = new_year.season()
            self.assertEqual(season and season['phase'], phase, day)

    def test_target_is_tashkent_midnight_of_the_coming_year(self):
        with on(2026, 12, 20):
            season = new_year.season()
        self.assertEqual(season['year'], 2027)
        self.assertEqual(season['recap_year'], 2026)
        self.assertEqual(season['target_iso'], '2027-01-01T00:00:00+05:00')
        with on(2027, 1, 5):
            season = new_year.season()
        self.assertEqual((season['year'], season['recap_year']), (2027, 2026))

    @override_settings(NEW_YEAR_ENABLED=False)
    def test_kill_switch(self):
        with on(2026, 12, 20):
            self.assertIsNone(new_year.season())


class NewYearPagesTests(TestCase):
    """Landing va barça rollarning boş sahifasida bayram bezagi faqat mavsumda çiqadi."""

    def setUp(self):
        cache.clear()
        cache.set('birthday_check_done', True, 86400)

    def tearDown(self):
        cache.clear()

    def login(self, role, **extra):
        if role == 'student':
            extra.setdefault('is_profile_completed', True)
            extra.setdefault('birth_date', datetime.date(2008, 5, 12))
        user = CustomUser.objects.create_user(username=f'ny-{role}', password='x', role=role,
                                              first_name='Jasur', last_name='Aliyev',
                                              phone=f'+99890111{CustomUser.objects.count():04d}', **extra)
        self.client.force_login(user)
        UserSession.objects.create(user=user, session_key=self.client.session.session_key,
                                   expires_at=timezone.now() + timedelta(hours=2))
        return user

    def test_landing_in_season(self):
        with on(2026, 12, 20):
            resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'effects/new_year.js')
        self.assertContains(resp, 'data-target="2027-01-01T00:00:00+05:00"')
        self.assertContains(resp, 'data-page-garland')
        self.assertContains(resp, 'data-ny-phase="before"')
        self.assertContains(resp, 'Yangi 2027-yilgaça')

    def test_landing_after_new_year(self):
        with on(2027, 1, 3):
            resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'data-ny-phase="after"')
        self.assertContains(resp, 'Yangi yilingiz muborak!')

    def test_landing_out_of_season(self):
        with on(2027, 3, 1):
            resp = self.client.get(reverse('home'))
        self.assertEqual(resp.status_code, 200)
        self.assertNotContains(resp, 'new_year')
        self.assertNotContains(resp, 'data-ny-')
        self.assertContains(resp, 'Yangi oqimga qabul oçiq')

    def test_home_for_every_role(self):
        for role in ('student', 'teacher', 'admin', 'assistant_admin'):
            with self.subTest(role=role):
                self.login(role)
                with on(2026, 12, 20):
                    resp = self.client.get(reverse('home'))
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, 'class="ny-card"')
                self.assertContains(resp, 'Jasur, Yangi yil yaqinlaşmoqda!')
                self.assertContains(resp, 'effects/new_year.js')
                self.assertNotContains(resp, 'data-page-garland')
                with on(2027, 2, 1):
                    resp = self.client.get(reverse('home'))
                self.assertNotContains(resp, 'ny-card')
                self.assertNotContains(resp, 'effects/new_year.js')
                self.client.logout()

    def test_student_recap(self):
        user = self.login('student')
        other = CustomUser.objects.create_user(username='ny-other', password='x', role='student', phone='+998901119999')
        course = Profession.objects.create(name='Python', photo='a.jpg', description='d')
        in_2026 = timezone.make_aware(datetime.datetime(2026, 5, 1, 12))
        in_2025 = timezone.make_aware(datetime.datetime(2025, 5, 1, 12))

        videos = [self.make_video(course, i) for i in range(3)]
        VideoProgress.objects.create(user=user, video=videos[0], watched=True, watched_at=in_2026)
        VideoProgress.objects.create(user=user, video=videos[1], watched=True, watched_at=in_2025)
        VideoProgress.objects.create(user=user, video=videos[2], watched=False, watched_at=in_2026)
        VideoProgress.objects.create(user=other, video=videos[0], watched=True, watched_at=in_2026)
        for owner, action, amount, when in (
            (user, 'add', 40, in_2026), (user, 'add', 15, in_2026), (user, 'remove', 30, in_2026),
            (user, 'add', 500, in_2025), (other, 'add', 900, in_2026),
        ):
            tx = CoinTransaction.objects.create(user=owner, action=action, amount=amount)
            CoinTransaction.objects.filter(pk=tx.pk).update(created_at=when)
        cert = Certificate.objects.create(student=user, profession=course, certificate_id='NY-1', file='certificates/x.pdf')
        Certificate.objects.filter(pk=cert.pk).update(issued_at=in_2026)

        recap = new_year.year_recap(user, 2026)
        self.assertEqual((recap['lessons'], recap['coins'], recap['certificates']), (1, 55, 1))
        self.assertTrue(recap['has_any'])
        self.assertFalse(new_year.year_recap(other, 2025)['has_any'])

        with on(2026, 12, 20):
            resp = self.client.get(reverse('home'))
        self.assertContains(resp, '2026-yil yakunlaringiz')
        self.assertContains(resp, 'data-ny-count="55"')

    def test_staff_has_no_recap(self):
        self.login('teacher')
        with on(2026, 12, 20):
            resp = self.client.get(reverse('home'))
        self.assertNotContains(resp, 'yil yakunlaringiz')
        self.assertContains(resp, 'Bayram arafasi muborak!')

    @staticmethod
    def make_video(course, index):
        from accounts.models import Lesson
        lesson = Lesson.objects.create(profession=course, title=f'Dars {index}', lesson_type='video', order=index)
        return VideoLesson.objects.create(lesson=lesson, video_url='https://example.com/v.mp4')

    def test_nav_garland_script_on_other_pages_only_in_season(self):
        self.login('teacher')
        with on(2026, 12, 20):
            resp = self.client.get(reverse('profile'))
        self.assertContains(resp, 'effects/new_year.js')
        self.assertNotContains(resp, 'data-ny-root')  # qor va sanoq faqat boş sahifada
        with on(2027, 3, 1):
            resp = self.client.get(reverse('profile'))
        self.assertNotContains(resp, 'effects/new_year.js')


class NewYearGiftTests(TestCase):
    """Qorbobo sovğasi: kuniga bir marta coin, 1-yanvarda katta sovğa va Premium qur'asi."""

    def setUp(self):
        cache.clear()
        cache.set('birthday_check_done', True, 86400)
        self.url = reverse('new_year_gift')
        self.user = self.make('gift-main')

    def tearDown(self):
        cache.clear()

    def make(self, username, role='student', **extra):
        if role == 'student':
            extra.setdefault('is_profile_completed', True)
            extra.setdefault('birth_date', datetime.date(2008, 5, 12))
        return CustomUser.objects.create_user(username=username, password='x', role=role, first_name='Jasur',
                                              phone=f'+99890222{CustomUser.objects.count():04d}', **extra)

    def login(self, user):
        self.client.force_login(user)
        UserSession.objects.create(user=user, session_key=self.client.session.session_key,
                                   expires_at=timezone.now() + timedelta(hours=2))

    def test_daily_gift_once_per_day(self):
        from accounts.models import NewYearGift
        with on(2026, 12, 20):
            gift, created = new_year.claim_gift(self.user)
            again, created_again = new_year.claim_gift(self.user)
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(again.pk, gift.pk)
        self.assertEqual(gift.kind, 'daily')
        self.assertTrue(100 <= gift.coins <= 300)
        self.user.refresh_from_db()
        self.assertEqual(self.user.coins, gift.coins)
        self.assertEqual(CoinTransaction.objects.filter(user=self.user, action='add').count(), 1)

        with on(2026, 12, 21):
            second, created = new_year.claim_gift(self.user)
        self.assertTrue(created)
        self.user.refresh_from_db()
        self.assertEqual(self.user.coins, gift.coins + second.coins)
        self.assertEqual(NewYearGift.objects.filter(user=self.user).count(), 2)

    def test_gift_amounts_stay_in_range(self):
        for index in range(40):
            with on(2026, 12, 1):
                gift, _ = new_year.claim_gift(self.make(f'gift-d{index}'))
            self.assertTrue(100 <= gift.coins <= 300, gift.coins)
            with on(2027, 1, 1):
                big, _ = new_year.claim_gift(self.make(f'gift-b{index}'))
            self.assertEqual(big.kind, 'new_year')
            self.assertTrue(3000 <= big.coins <= 15000, big.coins)

    def test_no_gift_out_of_season_or_for_finished_student(self):
        with on(2027, 3, 1):
            self.assertEqual(new_year.claim_gift(self.user), (None, False))
        finished = self.make('gift-finished', is_finished=True)
        with on(2026, 12, 20):
            self.assertIsNone(new_year.gift_state(finished))
            self.assertEqual(new_year.claim_gift(finished), (None, False))

    def test_endpoint(self):
        self.login(self.user)
        with on(2026, 12, 20):
            self.assertEqual(self.client.get(self.url).status_code, 405)
            first = self.client.post(self.url).json()
            second = self.client.post(self.url).json()
        self.assertTrue(first['ok'] and first['created'])
        self.assertFalse(second['created'])
        self.assertEqual(first['coins'], second['coins'])
        self.assertEqual(first['balance'], first['coins'])
        self.assertEqual(second['balance'], first['coins'])  # ikkinçi bosiş coin qöşmaydi
        with on(2027, 3, 1):
            self.assertEqual(self.client.post(self.url).status_code, 400)

    def test_endpoint_requires_login(self):
        with on(2026, 12, 20):
            resp = self.client.post(self.url)
        self.assertEqual(resp.status_code, 302)

    def test_home_shows_gift_for_every_role_and_remembers_it(self):
        for role in ('student', 'teacher', 'admin', 'assistant_admin'):
            with self.subTest(role=role):
                user = self.make(f'gift-{role}', role=role)
                self.login(user)
                with on(2026, 12, 20):
                    resp = self.client.get(reverse('home'))
                    self.assertContains(resp, 'data-ny-santa')
                    self.assertContains(resp, 'data-state="ready"')
                    self.assertContains(resp, '3000–15000 coin')
                    coins = self.client.post(self.url).json()['coins']
                    resp = self.client.get(reverse('home'))
                self.assertContains(resp, 'data-state="done"')
                self.assertContains(resp, f'<span data-ny-gift-coins>{coins}</span>')
                self.client.logout()

    def test_premium_draw(self):
        from accounts.models import Message, NewYearDraw, NewYearGift
        players = [self.make(f'gift-p{index}') for index in range(8)]
        early = self.make('gift-early')
        active_until = timezone.now() + timedelta(days=10)
        CustomUser.objects.filter(pk=players[0].pk).update(is_premium=True, premium_expires_at=active_until)
        with on(2026, 12, 31):
            new_year.claim_gift(early)
        with on(2027, 1, 1):
            for player in players:
                new_year.claim_gift(player)
            self.assertIsNone(new_year.run_premium_draw())  # kun hali tugamadi
        self.assertFalse(NewYearDraw.objects.exists())

        with on(2027, 1, 2):
            winners = new_year.run_premium_draw()
            self.assertIsNone(new_year.run_premium_draw())  # faqat bir marta
            cache.clear()
            self.assertIsNone(new_year.run_premium_draw())  # keş töz bölsa ham qayta ötkazilmaydi
        self.assertEqual(len(winners), 5)
        self.assertEqual(NewYearDraw.objects.get(year=2027).winners, 5)
        won = NewYearGift.objects.filter(premium_won=True)
        self.assertEqual(won.count(), 5)
        self.assertFalse(won.filter(user=early).exists())  # faqat 1-yanvarda oçganlar qatnaşadi
        for gift in won:
            user = gift.user
            self.assertTrue(user.is_premium)
            base = active_until if user.pk == players[0].pk else timezone.now()
            self.assertAlmostEqual(user.premium_expires_at, base + timedelta(days=90), delta=timedelta(minutes=5))
            self.assertEqual(Message.objects.filter(recipient=user, title__contains='Premium yutdingiz').count(), 1)
        self.assertEqual(CustomUser.objects.filter(is_premium=True).count(), 5 if won.filter(user=players[0]).exists() else 6)

    def test_draw_runs_lazily_from_home_and_winner_sees_prize(self):
        from accounts.models import NewYearGift
        with on(2027, 1, 1):
            new_year.claim_gift(self.user)
        self.login(self.user)
        with on(2027, 1, 1):
            resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'Premium qur')
        self.assertNotContains(resp, 'ny-prize')
        with on(2027, 1, 2):
            resp = self.client.get(reverse('home'))
        self.assertTrue(NewYearGift.objects.get(user=self.user, kind='new_year').premium_won)  # yagona qatnaşçi
        self.assertContains(resp, 'ny-prize')
        self.assertContains(resp, '3 oylik Premium yutdingiz')

    def test_draw_with_few_or_no_players(self):
        from accounts.models import NewYearDraw
        with on(2027, 1, 2):
            self.assertEqual(new_year.run_premium_draw(), [])
        self.assertEqual(NewYearDraw.objects.get(year=2027).winners, 0)
