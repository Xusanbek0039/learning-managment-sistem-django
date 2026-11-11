"""🛡 N1: yordamçi admin öz huquqidan yuqori akkauntni (admin / boşqa yordamçi) egallab ololmasin."""
from django.test import TestCase
from rest_framework.test import APIClient

from accounts.models import AssistantRole, CustomUser

BASE = '/api/v1/assistant/users/'


class AssistantPrivilegeTests(TestCase):
    def setUp(self):
        n = iter(range(10, 99))

        def mk(username, role, **extra):
            return CustomUser.objects.create_user(
                username=username, password='orig-pass-123', role=role,
                phone=f'+9989000000{next(n)}', email=f'{username}@example.com', **extra)

        users_role = AssistantRole.objects.create(
            code='test-users-manager', name='Users manager',
            permissions=['users.view', 'users.edit', 'users.set_password', 'users.block', 'users.delete',
                         'system.roles_manage'])
        self.super_role, _ = AssistantRole.objects.get_or_create(
            code='super_admin', defaults={'name': 'Super admin', 'permissions': []})

        self.admin = mk('pv-admin', 'admin')
        self.assistant = mk('pv-assistant', 'assistant_admin', assistant_role=users_role)
        self.other_assistant = mk('pv-other-assistant', 'assistant_admin', assistant_role=users_role)
        self.super_assistant = mk('pv-super', 'assistant_admin', assistant_role=self.super_role)
        self.student = mk('pv-student', 'student')
        self.api = APIClient()

    def as_user(self, user):
        self.api.force_authenticate(user)
        return self.api

    # --- Hujum yöllari: admin akkauntini egallaş ---

    def test_assistant_cannot_set_admin_password(self):
        resp = self.as_user(self.assistant).post(f'{BASE}{self.admin.pk}/set-password/',
                                                 {'new_password': 'hacked-123'}, format='json')
        self.assertEqual(resp.status_code, 403)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password('orig-pass-123'))

    def test_assistant_cannot_change_admin_email(self):
        resp = self.as_user(self.assistant).patch(f'{BASE}{self.admin.pk}/',
                                                  {'email': 'attacker@evil.test'}, format='json')
        self.assertEqual(resp.status_code, 403)
        self.admin.refresh_from_db()
        self.assertEqual(self.admin.email, 'pv-admin@example.com')

    def test_assistant_cannot_block_admin_via_patch(self):
        resp = self.as_user(self.assistant).patch(f'{BASE}{self.admin.pk}/', {'is_blocked': True}, format='json')
        self.assertEqual(resp.status_code, 403)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_blocked)

    def test_even_super_assistant_cannot_touch_admin(self):
        resp = self.as_user(self.super_assistant).post(f'{BASE}{self.admin.pk}/set-password/',
                                                       {'new_password': 'hacked-123'}, format='json')
        self.assertEqual(resp.status_code, 403)

    # --- Yordamçilar bir-birini egallay olmasin ---

    def test_assistant_cannot_take_over_other_assistant(self):
        api = self.as_user(self.assistant)
        self.assertEqual(api.post(f'{BASE}{self.other_assistant.pk}/set-password/',
                                  {'new_password': 'hacked-123'}, format='json').status_code, 403)
        self.assertEqual(api.patch(f'{BASE}{self.other_assistant.pk}/',
                                   {'email': 'x@evil.test'}, format='json').status_code, 403)
        self.assertEqual(api.post(f'{BASE}{self.other_assistant.pk}/toggle-block/').status_code, 403)
        self.assertEqual(api.delete(f'{BASE}{self.other_assistant.pk}/').status_code, 403)
        self.assertTrue(CustomUser.objects.filter(pk=self.other_assistant.pk, is_blocked=False).exists())

    def test_assistant_cannot_grant_self_super_admin(self):
        resp = self.as_user(self.assistant).post(f'{BASE}{self.assistant.pk}/assign-role/',
                                                 {'role_code': 'super_admin'}, format='json')
        self.assertEqual(resp.status_code, 403)
        self.assistant.refresh_from_db()
        self.assertNotEqual(self.assistant.assistant_role_id, self.super_role.pk)

    # --- Oddiy ish oqimi buzilmagan ---

    def test_assistant_can_still_manage_students(self):
        api = self.as_user(self.assistant)
        self.assertEqual(api.patch(f'{BASE}{self.student.pk}/', {'email': 'new@example.com'},
                                   format='json').status_code, 200)
        self.assertEqual(api.post(f'{BASE}{self.student.pk}/set-password/', {'new_password': 'new-pass-1'},
                                  format='json').status_code, 200)
        self.student.refresh_from_db()
        self.assertEqual(self.student.email, 'new@example.com')
        self.assertTrue(self.student.check_password('new-pass-1'))

    def test_super_assistant_and_admin_can_manage_assistants(self):
        self.assertEqual(self.as_user(self.super_assistant).post(
            f'{BASE}{self.assistant.pk}/set-password/', {'new_password': 'reset-pass-1'},
            format='json').status_code, 200)
        self.assertEqual(self.as_user(self.admin).patch(
            f'{BASE}{self.assistant.pk}/', {'email': 'a2@example.com'}, format='json').status_code, 200)
