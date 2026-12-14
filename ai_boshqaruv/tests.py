"""AI Boşqariş testlari — OpenAI çaqiruvlari mock qilinadi (tarmoq yöq)."""
import json
from datetime import date
from types import SimpleNamespace
from unittest import mock

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.models import (
    AssistantActionLog, AssistantRole, CustomUser, Homework, HomeworkSubmission, Lesson,
    Profession, Section, VideoLesson,
)
from quiz.models import Attempt, Quiz, QuizQuestion
from video_quiz.models import VideoQuiz

from .models import AIAdminAction, AIAdminMessage
from .permissions import can_use_ai_admin
from .services import dispatch_tool, execute_action, ActionError
from .tools import CONFIRM_PHRASE, ToolContext

TEST_KEY = 'sk-test-not-real'


def make_user(role, username, **extra):
    defaults = {
        'first_name': 'Ism', 'last_name': 'Familiya', 'role': role,
        'phone': f'+99890{abs(hash(username)) % 10_000_000:07d}',
        'is_profile_completed': True, 'birth_date': date(2000, 1, 1),
    }
    defaults.update(extra)
    return CustomUser.objects.create_user(username=username, password='pass12345!', **defaults)


def login(user):
    """Client + UserSession (DeviceLimitMiddleware admin bölmaganlarni aks holda çiqaradi)."""
    from datetime import timedelta
    from django.utils import timezone
    from accounts.models import UserSession
    c = Client()
    c.force_login(user)
    UserSession.objects.create(user=user, session_key=c.session.session_key,
                               expires_at=timezone.now() + timedelta(hours=2))
    return c


def tool_response(*calls):
    tcs = [SimpleNamespace(id=f'call_{i}', type='function',
                           function=SimpleNamespace(name=name, arguments=json.dumps(args)))
           for i, (name, args) in enumerate(calls)]
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=tcs))])


def text_response(text):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text, tool_calls=None))])


def generated_questions(n):
    return [{
        'text': f'Django savoli {i}?', 'type': 'single_choice', 'difficulty': 'medium',
        'explanation': 'Izoh', '_errors': [],
        'options': [{'text': f'Javob {i}-{k}', 'is_correct': k == 0} for k in range(4)],
    } for i in range(n)]


class BaseAITest(TestCase):
    def setUp(self):
        cache.clear()
        self.admin = make_user('admin', 'mainadmin')
        self.course = Profession.objects.create(name='Python dasturlash', description='d', kind='course')
        self.other_course = Profession.objects.create(name='HTML va CSS', description='d', kind='course')
        self.s1 = Section.objects.create(profession=self.course, title='Asoslar', order=1)
        self.s2 = Section.objects.create(profession=self.course, title='Django', order=2)
        self.other_section = Section.objects.create(profession=self.other_course, title='Teglar', order=1)
        self.ctx = ToolContext(user=self.admin, instruction='test')

    def propose(self, name, args):
        text, ids = dispatch_tool(self.ctx, name, json.dumps(args))
        return json.loads(text), ids

    def confirm(self, action_id, phrase=''):
        action = AIAdminAction.objects.get(pk=action_id)
        return execute_action(action.pk, self.admin, action.approval_token(), phrase)


# 1-3. Ruxsatlar ─────────────────────────────────────────────────────────

class AccessTests(BaseAITest):
    def test_students_teachers_parents_cannot_open(self):
        for role in ('student', 'teacher', 'parent'):
            user = make_user(role, f'u_{role}')
            self.assertFalse(can_use_ai_admin(user))
            c = login(user)
            r = c.get(reverse('ai_boshqaruv:index'))
            self.assertEqual(r.status_code, 302, role)
            r = c.post(reverse('ai_boshqaruv:api_chat'), data='{"message":"x"}', content_type='application/json')
            self.assertEqual(r.status_code, 403, role)
            r = c.get(reverse('ai_boshqaruv:api_actions'))
            self.assertEqual(r.status_code, 403, role)

    def test_anonymous_redirected(self):
        r = Client().get(reverse('ai_boshqaruv:index'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('login', r['Location'])

    def test_assistant_admin_without_explicit_permission_denied(self):
        role, _ = AssistantRole.objects.update_or_create(
            code='super_admin', defaults={'name': 'SA', 'permissions': ['users.view'], 'is_active': True})
        assistant = make_user('assistant_admin', 'asst', assistant_role=role)
        self.assertTrue(assistant.has_assistant_perm('ai_admin.use'))  # "hammasi" qoidasi…
        self.assertFalse(can_use_ai_admin(assistant))                  # …AI'ni bermaydi
        c = login(assistant)
        self.assertEqual(c.get(reverse('ai_boshqaruv:api_actions')).status_code, 403)

    def test_assistant_admin_with_explicit_permission_allowed(self):
        role = AssistantRole.objects.create(code='content', name='C', permissions=['ai_admin.use'])
        assistant = make_user('assistant_admin', 'asst2', assistant_role=role)
        self.assertTrue(can_use_ai_admin(assistant))
        c = login(assistant)
        self.assertEqual(c.get(reverse('ai_boshqaruv:index')).status_code, 200)
        role.is_active = False
        role.save()
        assistant.refresh_from_db()
        self.assertFalse(can_use_ai_admin(assistant))

    def test_authorized_admins_can_access(self):
        superuser = make_user('student', 'root', is_superuser=True, is_staff=True)
        for user in (self.admin, superuser):
            c = login(user)
            r = c.get(reverse('ai_boshqaruv:index'))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'AI Boşqariş')

    def test_sidebar_link_only_for_authorized(self):
        c = Client()
        c.force_login(self.admin)
        r = c.get(reverse('ai_boshqaruv:index'))
        self.assertContains(r, reverse('ai_boshqaruv:index'))
        html = r.content.decode()
        self.assertLess(html.index('<span>Dashboard</span>'), html.index('<span>AI Boşqariş</span>'))

    def test_roles_manage_assistant_cannot_grant_ai_permission(self):
        from api.assistant.serializers_roles import AssistantRoleSerializer
        mgr_role = AssistantRole.objects.create(code='mgr', name='M', permissions=['system.roles_manage'])
        mgr = make_user('assistant_admin', 'mgr', assistant_role=mgr_role)
        req = SimpleNamespace(user=mgr)
        s = AssistantRoleSerializer(instance=mgr_role, data={'permissions': ['system.roles_manage', 'ai_admin.use']},
                                    partial=True, context={'request': req})
        self.assertFalse(s.is_valid())
        s = AssistantRoleSerializer(instance=mgr_role, data={'permissions': ['ai_admin.use']},
                                    partial=True, context={'request': SimpleNamespace(user=self.admin)})
        self.assertTrue(s.is_valid(), s.errors)

    def test_csrf_enforced_on_mutations(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.admin)
        r = c.post(reverse('ai_boshqaruv:api_clear'), data='{}', content_type='application/json')
        self.assertEqual(r.status_code, 403)

    def test_mutation_endpoints_are_post_only(self):
        c = Client()
        c.force_login(self.admin)
        for name in ('api_chat', 'api_clear', 'api_action_confirm', 'api_action_reject'):
            self.assertEqual(c.get(reverse(f'ai_boshqaruv:{name}')).status_code, 405, name)


# 4. Kurs va bölimlarni topiş ─────────────────────────────────────────────

class LookupTests(BaseAITest):
    def test_find_course_by_fuzzy_name(self):
        data, ids = self.propose('get_courses', {'query': 'PYTHON'})
        self.assertEqual(ids, [])
        self.assertEqual(data['courses'][0]['id'], self.course.pk)
        data, _ = self.propose('get_courses', {'query': 'html'})
        self.assertEqual(data['courses'][0]['id'], self.other_course.pk)

    def test_sections_have_positions(self):
        data, _ = self.propose('get_sections', {'course_id': self.course.pk})
        positions = {s['position']: s['id'] for s in data['sections']}
        self.assertEqual(positions[2], self.s2.pk)

    def test_read_tool_creates_audit_record(self):
        self.propose('get_courses', {})
        a = AIAdminAction.objects.get(tool_name='get_courses')
        self.assertEqual(a.operation_type, 'read')
        self.assertEqual(a.status, 'success')
        self.assertEqual(a.user, self.admin)


# 5-6. Test generatsiyasi va tasdiq ───────────────────────────────────────

@override_settings(OPENAI_API_KEY=TEST_KEY)
class QuizTests(BaseAITest):
    @mock.patch('quiz.ai_generator.generate_questions')
    def test_generate_quiz_requires_approval_then_saves(self, gen):
        gen.return_value = (generated_questions(10), [])
        data, ids = self.propose('propose_create_quiz', {
            'course_id': self.course.pk, 'section_id': self.s2.pk, 'title': 'Django testi',
            'count': 10, 'difficulty': 'medium', 'interpretation': "2-bölimga 10 ta test"})
        self.assertEqual(data['status'], 'pending_admin_approval')
        self.assertEqual(len(ids), 1)
        self.assertEqual(Quiz.objects.count(), 0)          # tasdiqsiz heç narsa yozilmaydi
        action = AIAdminAction.objects.get(pk=ids[0])
        self.assertEqual(action.status, 'pending')
        self.assertEqual(len(action.preview['items']), 10)
        self.assertIn('Django', gen.call_args.kwargs.get('context', '') or '')

        action = self.confirm(ids[0])
        self.assertEqual(action.status, 'success', action.error)
        quiz = Quiz.objects.get()
        self.assertEqual(quiz.lesson.section, self.s2)
        self.assertEqual(quiz.lesson.lesson_type, 'test')
        self.assertEqual(QuizQuestion.objects.filter(quiz=quiz).count(), 10)
        self.assertEqual(quiz.settings.passing_score, 60)
        self.assertEqual(quiz.created_by, self.admin)

    def test_model_written_questions_are_validated(self):
        bad = [{'text': 'Savol?', 'options': [{'text': 'A', 'is_correct': False}, {'text': 'B', 'is_correct': False}]}]
        data, ids = self.propose('propose_create_quiz', {
            'course_id': self.course.pk, 'title': 'Test 1', 'questions': bad, 'interpretation': 'x'})
        self.assertIn('error', data)
        self.assertEqual(ids, [])
        self.assertFalse(AIAdminAction.objects.filter(operation_type='create').exists())

    def test_invalid_token_and_reject(self):
        good = [{'text': 'Savol?', 'options': [{'text': 'A', 'is_correct': True}, {'text': 'B', 'is_correct': False}]}]
        _, ids = self.propose('propose_create_quiz', {
            'course_id': self.course.pk, 'title': 'Test 1', 'questions': good, 'interpretation': 'x'})
        with self.assertRaises(ActionError):
            execute_action(ids[0], self.admin, 'forged-token')
        self.assertEqual(Quiz.objects.count(), 0)
        other_admin = make_user('admin', 'admin2')
        action = AIAdminAction.objects.get(pk=ids[0])
        with self.assertRaises(ActionError):  # boşqa admin begona taklifni bajara olmaydi
            execute_action(ids[0], other_admin, action.approval_token())

        c = Client()
        c.force_login(self.admin)
        r = c.post(reverse('ai_boshqaruv:api_action_reject'), data=json.dumps({'action_id': ids[0]}),
                   content_type='application/json')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(AIAdminAction.objects.get(pk=ids[0]).status, 'rejected')
        with self.assertRaises(ActionError):
            self.confirm(ids[0])

    def test_tampered_payload_is_not_executed(self):
        good = [{'text': 'Savol?', 'options': [{'text': 'A', 'is_correct': True}, {'text': 'B', 'is_correct': False}]}]
        _, ids = self.propose('propose_create_quiz', {
            'course_id': self.course.pk, 'title': 'Test 1', 'questions': good, 'interpretation': 'x'})
        action = AIAdminAction.objects.get(pk=ids[0])
        token = action.approval_token()
        action.payload['title'] = 'Boşqa'
        action.save()
        with self.assertRaises(ActionError):
            execute_action(action.pk, self.admin, token)
        self.assertEqual(Quiz.objects.count(), 0)

    def test_delete_quiz_with_attempts_refused(self):
        lesson = Lesson.objects.create(profession=self.course, title='L', lesson_type='test')
        quiz = Quiz.objects.create(lesson=lesson, title='Eski test')
        from django.utils import timezone
        Attempt.objects.create(quiz=quiz, student=make_user('student', 'st'), expires_at=timezone.now())
        data, ids = self.propose('propose_delete_quiz', {'quiz_id': quiz.pk, 'interpretation': 'x'})
        self.assertIn('error', data)
        self.assertEqual(ids, [])
        self.assertTrue(Quiz.objects.filter(pk=quiz.pk).exists())


# 7. Video vaqtli testlar ─────────────────────────────────────────────────

def fake_video_client(seconds):
    payload = {'items': [{
        'second': s, 'question': f'{s}-soniyadagi funksiya haqida savol?',
        'options': ['def', 'func', 'function', 'lambda'], 'correct': 'A', 'explanation': 'def kalit sözi.',
    } for s in seconds]}
    create = mock.Mock(return_value=SimpleNamespace(choices=[SimpleNamespace(
        message=SimpleNamespace(content=json.dumps(payload)))]))
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


SNIPPETS = [{'text': f'funksiyalar haqida gap {i}', 'start': float(i * 30), 'duration': 30.0} for i in range(25)]


@override_settings(OPENAI_API_KEY=TEST_KEY)
class VideoQuizTests(BaseAITest):
    def setUp(self):
        super().setUp()
        lesson = Lesson.objects.create(profession=self.course, section=self.s1, title='Python funksiyalari',
                                       lesson_type='video')
        self.video = VideoLesson.objects.create(lesson=lesson, youtube_url='https://youtu.be/abcdefghijk', duration=12)

    @mock.patch('video_quiz.transcript.get_or_fetch_transcript', return_value=('matn', None, SNIPPETS))
    def test_video_questions_created_at_correct_timestamps(self, _tr):
        with mock.patch('ai_boshqaruv.generation.openai_client', return_value=fake_video_client([150, 315, 520])) as oc:
            data, ids = self.propose('propose_add_video_quizzes', {
                'video_id': self.video.pk, 'items': [{'at': '02:30'}, {'at': '05:15'}, {'at': '08:40'}],
                'interpretation': 'x'})
        self.assertEqual(data['status'], 'pending_admin_approval', data)
        prompt = oc.return_value.chat.completions.create.call_args.kwargs['messages'][1]['content']
        self.assertIn('funksiyalar haqida gap', prompt)    # haqiqiy transkript yuborildi
        self.assertIn('<untrusted>', prompt)
        self.assertEqual(VideoQuiz.objects.count(), 0)
        action = self.confirm(ids[0])
        self.assertEqual(action.status, 'success', action.error)
        self.assertEqual(sorted(VideoQuiz.objects.values_list('trigger_second', flat=True)), [150, 315, 520])
        self.assertTrue(all(q.created_by == self.admin for q in VideoQuiz.objects.all()))

    @mock.patch('video_quiz.transcript.get_or_fetch_transcript', return_value=('', 'Bu videoda subtitrlar öçirilgan.', []))
    def test_missing_transcript_is_not_hidden(self, _tr):
        data, ids = self.propose('propose_add_video_quizzes', {
            'video_id': self.video.pk, 'items': [{'at': '01:00'}], 'interpretation': 'x'})
        self.assertIn('transkript', data['error'].lower())
        self.assertEqual(ids, [])

    @mock.patch('video_quiz.transcript.get_or_fetch_transcript', return_value=('matn', None, SNIPPETS))
    def test_failed_execution_leaves_no_partial_changes(self, _tr):
        with mock.patch('ai_boshqaruv.generation.openai_client', return_value=fake_video_client([60, 120])):
            _, ids = self.propose('propose_add_video_quizzes', {
                'video_id': self.video.pk, 'items': [{'at': 60}, {'at': 120}], 'interpretation': 'x'})
        # Taklifdan keyin boşqa admin 120-soniyani band qildi
        VideoQuiz.objects.create(video=self.video, trigger_second=120, question='Mavjud savol',
                                 option_a='a', option_b='b', option_c='c', option_d='d', correct_option='A')
        action = self.confirm(ids[0])
        self.assertEqual(action.status, 'failed')
        self.assertTrue(action.error)
        self.assertEqual(VideoQuiz.objects.count(), 1)   # 60-soniya ham yozilmadi

    def test_timestamp_beyond_duration_rejected(self):
        data, ids = self.propose('propose_add_video_quizzes', {
            'video_id': self.video.pk, 'interpretation': 'x',
            'items': [{'at': '59:00', 'question': 'Savol matni?', 'options': ['a', 'b', 'c', 'd'], 'correct': 'B'}]})
        self.assertIn('error', data)
        self.assertEqual(ids, [])

    def test_three_options_rejected_with_explanation(self):
        data, _ = self.propose('propose_add_video_quizzes', {
            'video_id': self.video.pk, 'interpretation': 'x',
            'items': [{'at': '01:00', 'question': 'Savol matni?', 'options': ['a', 'b', 'c'], 'correct': 'B'}]})
        self.assertIn('4', data['error'])


# 8. Uyga vazifalar ───────────────────────────────────────────────────────

class HomeworkTests(BaseAITest):
    def homework_items(self, n):
        return [{'title': f'Amaliy vazifa {i}',
                 'description': f'HTML sahifa yarating: sarlavha, röyxat va jadval bilan. Variant {i}.',
                 'due_date': '2099-01-15', 'max_score': 10} for i in range(1, n + 1)]

    def test_homework_generation_and_creation(self):
        data, ids = self.propose('propose_create_homeworks', {
            'course_id': self.other_course.pk, 'section_id': self.other_section.pk,
            'items': self.homework_items(5), 'interpretation': '5 ta amaliy vazifa'})
        self.assertEqual(data['status'], 'pending_admin_approval', data)
        self.assertEqual(Homework.objects.count(), 0)
        action = self.confirm(ids[0])
        self.assertEqual(action.status, 'success', action.error)
        hws = Homework.objects.filter(lesson__section=self.other_section)
        self.assertEqual(hws.count(), 5)
        self.assertTrue(all(h.due_date is not None for h in hws))

    def test_failure_rolls_back_all_homeworks(self):
        _, ids = self.propose('propose_create_homeworks', {
            'course_id': self.other_course.pk, 'items': self.homework_items(3), 'interpretation': 'x'})
        real_create = Homework.objects.create
        calls = {'n': 0}

        def flaky(**kw):
            calls['n'] += 1
            if calls['n'] == 2:
                raise RuntimeError('DB uzildi')
            return real_create(**kw)

        with mock.patch.object(Homework.objects, 'create', side_effect=flaky):
            action = self.confirm(ids[0])
        self.assertEqual(action.status, 'failed')
        self.assertEqual(Homework.objects.count(), 0)
        self.assertEqual(Lesson.objects.filter(lesson_type='homework').count(), 0)

    def test_section_from_other_course_rejected(self):
        data, ids = self.propose('propose_create_homeworks', {
            'course_id': self.course.pk, 'section_id': self.other_section.pk,
            'items': self.homework_items(1), 'interpretation': 'x'})
        self.assertIn('tegişli emas', data['error'])
        self.assertEqual(ids, [])


# 9. Öçiriş amallari ──────────────────────────────────────────────────────

class DestructiveTests(BaseAITest):
    def test_delete_requires_typed_confirmation(self):
        lesson = Lesson.objects.create(profession=self.course, title='Eski vazifa', lesson_type='homework')
        hw = Homework.objects.create(lesson=lesson, description='desc')
        HomeworkSubmission.objects.create(homework=hw, student=make_user('student', 'st1'), text_content='x')
        data, ids = self.propose('propose_delete_homework', {'lesson_id': lesson.pk, 'interpretation': 'x'})
        action = AIAdminAction.objects.get(pk=ids[0])
        self.assertTrue(action.requires_typed_confirmation)
        self.assertEqual(action.preview['confirm_phrase'], CONFIRM_PHRASE)
        self.assertTrue(action.preview['warnings'])  # öquvçi topşiriqlari haqida ogohlantiriş

        c = Client()
        c.force_login(self.admin)
        body = {'action_id': ids[0], 'token': action.approval_token()}
        r = c.post(reverse('ai_boshqaruv:api_action_confirm'), data=json.dumps(body), content_type='application/json')
        self.assertEqual(r.status_code, 400)
        self.assertTrue(Lesson.objects.filter(pk=lesson.pk).exists())

        body['confirm_text'] = CONFIRM_PHRASE
        r = c.post(reverse('ai_boshqaruv:api_action_confirm'), data=json.dumps(body), content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(Lesson.objects.filter(pk=lesson.pk).exists())
        # Natija suhbatga tizim xabari sifatida yozilmaydi (suhbat yöq), lekin audit bor
        self.assertEqual(AIAdminAction.objects.get(pk=ids[0]).status, 'success')

    def test_delete_refused_when_dependencies_changed(self):
        lesson = Lesson.objects.create(profession=self.course, title='Vazifa', lesson_type='homework')
        hw = Homework.objects.create(lesson=lesson, description='desc')
        _, ids = self.propose('propose_delete_lesson', {'lesson_id': lesson.pk, 'interpretation': 'x'})
        HomeworkSubmission.objects.create(homework=hw, student=make_user('student', 'st2'), text_content='y')
        action = self.confirm(ids[0], CONFIRM_PHRASE)
        self.assertEqual(action.status, 'failed')
        self.assertTrue(Lesson.objects.filter(pk=lesson.pk).exists())


# 10. Notöğri argumentlar ─────────────────────────────────────────────────

class InvalidArgumentTests(BaseAITest):
    def test_invalid_arguments_rejected(self):
        cases = [
            ('no_such_tool', {}),
            ('get_sections', {'course_id': 'abc'}),
            ('get_sections', {'course_id': 999999}),
            ('get_sections', {'course_id': self.course.pk, 'sql': 'DROP TABLE x'}),
            ('propose_create_section', {'course_id': self.course.pk, 'title': '', 'interpretation': 'x'}),
            ('propose_create_lesson', {'course_id': self.course.pk, 'title': 'Video', 'lesson_type': 'video',
                                       'video_url': 'javascript:alert(1)', 'interpretation': 'x'}),
            ('propose_delete_quiz_questions', {'quiz_id': 1, 'question_ids': 'all', 'interpretation': 'x'}),
        ]
        for name, args in cases:
            data, ids = self.propose(name, args)
            self.assertIn('error', data, (name, args))
            self.assertEqual(ids, [], name)
        text, ids = dispatch_tool(self.ctx, 'get_courses', '{not json')
        self.assertIn('error', json.loads(text))
        self.assertFalse(AIAdminAction.objects.filter(status='pending').exists())

    def test_expired_action_not_executed(self):
        _, ids = self.propose('propose_create_section', {'course_id': self.course.pk, 'title': 'Yangi',
                                                         'interpretation': 'x'})
        from django.utils import timezone
        AIAdminAction.objects.filter(pk=ids[0]).update(created_at=timezone.now() - timezone.timedelta(hours=2))
        with self.assertRaises(ActionError):
            self.confirm(ids[0])
        self.assertEqual(AIAdminAction.objects.get(pk=ids[0]).status, 'expired')
        self.assertFalse(Section.objects.filter(title='Yangi').exists())


# 11-12. Agent sikli va audit ─────────────────────────────────────────────

@override_settings(OPENAI_API_KEY=TEST_KEY)
class AgentFlowTests(BaseAITest):
    def chat(self, client, message):
        return client.post(reverse('ai_boshqaruv:api_chat'), data=json.dumps({'message': message}),
                           content_type='application/json')

    def test_full_chat_flow_with_audit(self):
        responses = [
            tool_response(('get_courses', {'query': 'python'})),
            tool_response(('propose_create_section', {'course_id': self.course.pk, 'title': 'Flask',
                                                      'interpretation': "Python kursiga Flask bölimi"})),
            text_response("Preview tayyor — tekşirib tasdiqlang."),
        ]
        c = Client()
        c.force_login(self.admin)
        with mock.patch('ai_boshqaruv.agent.call_model', side_effect=responses):
            r = self.chat(c, "Python kursiga Flask bölimini qöş")
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertEqual(len(body['action_ids']), 1)
        act = body['actions'][body['action_ids'][0]]
        self.assertEqual(act['status'], 'pending')
        self.assertIn('token', act)
        self.assertFalse(Section.objects.filter(title='Flask').exists())

        audit = AIAdminAction.objects.get(pk=body['action_ids'][0])
        self.assertEqual(audit.user, self.admin)
        self.assertEqual(audit.instruction, "Python kursiga Flask bölimini qöş")
        self.assertEqual(audit.interpretation, "Python kursiga Flask bölimi")
        self.assertEqual(audit.target['course_id'], self.course.pk)

        r = c.post(reverse('ai_boshqaruv:api_action_confirm'),
                   data=json.dumps({'action_id': act['id'], 'token': act['token']}), content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(Section.objects.filter(title='Flask', profession=self.course).exists())
        audit.refresh_from_db()
        self.assertEqual(audit.status, 'success')
        self.assertIsNotNone(audit.executed_at)
        self.assertTrue(AssistantActionLog.objects.filter(action_code='ai_admin.propose_create_section').exists())
        # Natija suhbatga [TIZIM] sifatida qöşildi — AI keyingi qadamda haqiqiy holatni biladi
        self.assertTrue(AIAdminMessage.objects.filter(content__startswith='[TIZIM]').exists())
        # Qayta tasdiqlab bölmaydi
        r = c.post(reverse('ai_boshqaruv:api_action_confirm'),
                   data=json.dumps({'action_id': act['id'], 'token': act['token']}), content_type='application/json')
        self.assertEqual(r.status_code, 409)

        history = c.get(reverse('ai_boshqaruv:api_actions')).json()
        self.assertEqual(history['total'], 1)
        self.assertEqual(history['results'][0]['status'], 'success')
        self.assertNotIn('token', history['results'][0])

    def test_api_failure_returns_error_without_changes(self):
        c = Client()
        c.force_login(self.admin)
        with mock.patch('ai_boshqaruv.agent.call_model', side_effect=TimeoutError('timeout')):
            r = self.chat(c, "Testlarni körsat")
        self.assertEqual(r.status_code, 502)
        self.assertIn('error', r.json())

    def test_history_replay_is_valid_after_tool_calls(self):
        from .agent import _history
        responses = [tool_response(('get_courses', {})), text_response('Mana kurslar.')]
        c = Client()
        c.force_login(self.admin)
        with mock.patch('ai_boshqaruv.agent.call_model', side_effect=responses):
            self.chat(c, "Kurslar")
        conv = AIAdminMessage.objects.first().conversation
        hist = _history(conv)
        self.assertEqual([m['role'] for m in hist], ['user', 'assistant', 'tool', 'assistant'])

    @override_settings(OPENAI_API_KEY='')
    def test_missing_api_key_gives_clear_error(self):
        c = Client()
        c.force_login(self.admin)
        r = self.chat(c, "salom")
        self.assertEqual(r.status_code, 503)
        self.assertIn('OPENAI_API_KEY', r.json()['error'])
        r = c.get(reverse('ai_boshqaruv:index'))
        self.assertContains(r, 'AI sozlanmagan')

    def test_message_validation(self):
        c = Client()
        c.force_login(self.admin)
        self.assertEqual(self.chat(c, '   ').status_code, 400)
        self.assertEqual(self.chat(c, 'x' * 5000).status_code, 400)
        r = c.post(reverse('ai_boshqaruv:api_chat'), data='not-json', content_type='application/json')
        self.assertEqual(r.status_code, 400)
