"""👥 Admin › Foydalanuvçilar: filtrlar, ommaviy amallar, tez körish va AI boşqaruvçi."""
from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts import users_admin as ua
from accounts.models import Profession, StudyGroup
from accounts.tests_weather_effect import login
from accounts.users_ai import analyze_users, execute_pending

User = get_user_model()


@override_settings(OPENAI_API_KEY='', TELEGRAM_BOT_TOKEN='')
class AdminUsersBase(TestCase):
    _n = 0

    def mk(self, first, last, role='student', **kw):
        AdminUsersBase._n += 1
        n = AdminUsersBase._n
        kw.setdefault('is_profile_completed', True)
        return User.objects.create_user(
            username=f'au{n}', password='x', role=role, phone=f'+99890111{n:04d}',
            first_name=first, last_name=last, **kw)

    def setUp(self):
        self.admin = self.mk('Bosh', 'Admin', role='admin')
        self.prof = Profession.objects.create(name='Python')
        self.group = StudyGroup.objects.create(name='Python-1', profession=self.prof,
                                               start_time=time(9), end_time=time(11))
        self.ali = self.mk('Ali', 'Valiyev', birth_date='2008-05-01')
        self.shox = self.mk('Şoxrux', 'Karimov', birth_date='2009-01-01')
        self.old = self.mk('Eski', 'Öquvçi', birth_date='2007-01-01')
        User.objects.filter(pk=self.old.pk).update(
            date_joined=timezone.now() - timedelta(days=90),
            last_activity=timezone.now() - timedelta(days=60))
        self.teacher = self.mk('Ustoz', 'Olimov', role='teacher')
        self.group.students.add(self.ali)
        login(self.client, self.admin)


class UsersPageTests(AdminUsersBase):
    def test_page_renders_with_tabs_and_counts(self):
        resp = self.client.get(reverse('admin_users'))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn('id="auBulk"', html)
        self.assertIn('id="uaiDrawer"', html)
        self.assertEqual(resp.context['counts']['no_group'], 2)  # shox + old
        self.assertEqual(resp.context['counts']['inactive'], 1)

    def test_search_matches_old_and_new_alphabet(self):
        resp = self.client.get(reverse('admin_users'), {'q': 'Shoxrux'})
        self.assertEqual([u.pk for u in resp.context['users']], [self.shox.pk])
        resp = self.client.get(reverse('admin_users'), {'q': 'ali valiyev'})
        self.assertEqual([u.pk for u in resp.context['users']], [self.ali.pk])

    def test_filters(self):
        get = lambda **p: {u.pk for u in self.client.get(reverse('admin_users'), p).context['users']}
        self.assertEqual(get(group='none'), {self.shox.pk, self.old.pk})
        self.assertEqual(get(group=str(self.group.pk)), {self.ali.pk})
        self.assertEqual(get(flag='inactive'), {self.old.pk})
        self.assertEqual(get(role='staff'), {self.admin.pk})
        # notöğri qiymatlar 500 bermasin
        self.assertEqual(self.client.get(reverse('admin_users'), {'group': 'abc', 'profession': 'x', 'per_page': 'zz'}).status_code, 200)

    def test_non_admin_redirected(self):
        login(self.client, self.ali)
        self.assertEqual(self.client.get(reverse('admin_users')).status_code, 302)
        self.assertEqual(self.client.post(reverse('admin_users_bulk'), {'action': 'block', 'ids': self.shox.pk}).status_code, 403)

    def test_quick_view(self):
        resp = self.client.get(reverse('admin_user_quick', args=[self.ali.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Python-1')


class BulkTests(AdminUsersBase):
    def bulk(self, **data):
        return self.client.post(reverse('admin_users_bulk'), data).json()

    def test_block_skips_admin_and_already_blocked(self):
        ids = f'{self.admin.pk},{self.ali.pk},{self.shox.pk}'
        preview = self.bulk(action='block', ids=ids, preview='1')
        self.assertEqual((preview['count'], preview['selected']), (2, 3))
        res = self.bulk(action='block', ids=ids)
        self.assertEqual(res['done'], 2)
        self.assertTrue(User.objects.get(pk=self.ali.pk).is_blocked)
        self.assertFalse(User.objects.get(pk=self.admin.pk).is_blocked)
        self.assertEqual(self.bulk(action='block', ids=ids)['done'], 0)

    def test_all_matching_uses_filters(self):
        res = self.bulk(action='finish', all_matching='1', group='none')
        self.assertEqual(res['done'], 2)
        self.assertEqual(set(User.objects.filter(is_finished=True).values_list('pk', flat=True)),
                         {self.shox.pk, self.old.pk})

    def test_add_and_remove_group(self):
        ids = f'{self.shox.pk},{self.teacher.pk}'
        self.assertEqual(self.bulk(action='add_group', ids=ids, group=self.group.pk)['done'], 1)  # öqituvçi emas
        self.assertTrue(self.group.students.filter(pk=self.shox.pk).exists())
        self.assertEqual(self.bulk(action='remove_group', ids=ids, group=self.group.pk)['done'], 1)
        self.assertFalse(self.bulk(action='add_group', ids=ids)['ok'])  # guruhsiz

    def test_fix_names(self):
        u = self.mk('ali  VALIYEV', "o'g'li")
        self.bulk(action='fix_names', ids=str(u.pk))
        u.refresh_from_db()
        self.assertEqual((u.first_name, u.last_name), ('Ali Valiyev', "O'g'li"))

    def test_requires_post(self):
        self.assertEqual(self.client.get(reverse('admin_users_bulk')).status_code, 405)

    def test_export_selected_ids(self):
        page = self.client.get(reverse('admin_export_students'), {'ids': f'{self.ali.pk},{self.teacher.pk}'})
        self.assertContains(page, '2 ta belgilangan')
        resp = self.client.post(reverse('admin_export_students'),
                                {'ids': f'{self.ali.pk},{self.teacher.pk}', 'fields': ['first_name']})
        self.assertEqual(resp.status_code, 200)
        self.assertIn('spreadsheet', resp['Content-Type'])


@override_settings(OPENAI_API_KEY='', TELEGRAM_BOT_TOKEN='')
class UsersAIFallbackTests(AdminUsersBase):
    def ask(self, q, **kw):
        return analyze_users(q, admin=self.admin, **kw)

    def test_stats(self):
        r = self.ask('Statistika')
        self.assertTrue(r['ok'])
        self.assertIn('Foydalanuvçilar statistikasi', r['answer'])

    def test_inactive_students_list(self):
        r = self.ask("30 kundan beri kirmagan öquvçilar")
        self.assertIn('1 ta', r['answer'])
        self.assertIn('Eski', r['answer'])

    def test_selected_bulk_needs_confirmation(self):
        r = self.ask('Tanlanganlarni blokla', selected_ids=f'{self.ali.pk},{self.shox.pk}')
        self.assertIsNotNone(r['pending'])
        self.assertEqual(r['pending']['count'], 2)
        self.assertFalse(User.objects.filter(is_blocked=True).exists())  # hali bajarilmagan
        other = self.mk('Boşqa', 'Admin', role='admin')
        self.assertFalse(execute_pending(r['pending']['token'], other)['ok'])
        done = execute_pending(r['pending']['token'], self.admin)
        self.assertTrue(done['ok'] and done['refresh'])
        self.assertEqual(User.objects.filter(is_blocked=True).count(), 2)
        self.assertFalse(execute_pending('buzilgan-token', self.admin)['ok'])

    def test_single_user_block_by_name_with_suffix(self):
        r = self.ask('Alini blokla')
        self.assertIsNone(r['pending'])
        self.assertTrue(User.objects.get(pk=self.ali.pk).is_blocked)

    def test_name_with_role_word_is_single_user_not_bulk(self):
        r = self.ask('Ali Valiyev öquvçini blokla')
        self.assertIsNone(r['pending'])
        self.assertTrue(User.objects.get(pk=self.ali.pk).is_blocked)
        self.assertFalse(User.objects.get(pk=self.shox.pk).is_blocked)

    def test_unknown_name_does_not_fall_back_to_bulk(self):
        r = self.ask('Zulfiyaxon öquvçini blokla')
        self.assertIsNone(r['pending'])
        self.assertFalse(User.objects.filter(is_blocked=True).exists())

    def test_group_bulk_add(self):
        r = self.ask('Guruhsiz öquvçilarni Python-1 guruhiga qöş')
        self.assertEqual(r['pending']['action'], 'add_group')
        self.assertEqual(r['pending']['count'], 2)

    def test_fix_names_is_pending_not_immediate(self):
        u = self.mk('vali', 'aliyev')
        r = self.ask('Barça ismlarni boş harfini katta qilib çiq')
        self.assertEqual(r['pending']['action'], 'fix_names')
        u.refresh_from_db()
        self.assertEqual(u.first_name, 'vali')

    def test_fuzzy_profile(self):
        r = self.ask('Valiyv haqida')
        self.assertIn('Ali Valiyev', r['answer'])

    def test_endpoint_confirm_flow(self):
        url = reverse('admin_users_ai')
        r = self.client.post(url, {'question': 'Tanlanganlarni blokla', 'selected': str(self.shox.pk)}).json()
        token = r['pending']['token']
        done = self.client.post(url, {'confirm_token': token, 'notify': '0'}).json()
        self.assertTrue(done['ok'])
        self.assertTrue(User.objects.get(pk=self.shox.pk).is_blocked)


class SearchHelperTests(TestCase):
    def test_fix_name(self):
        self.assertEqual(ua.fix_name('abdu-RAHMON  ali'), 'Abdu-Rahmon Ali')

    def test_variants_cover_both_alphabets(self):
        v = ua._variants('Shoxrux')
        self.assertIn('şoxrux', v)
        self.assertIn('Şoxrux', v)
        self.assertIn('shoxrux', v)
