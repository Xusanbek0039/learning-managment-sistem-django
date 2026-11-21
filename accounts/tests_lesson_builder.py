"""Kurs kontentini tez qöşiş: ketma-ket oqim, sahifadagi test savollari,
bir neçta video va darslarni bölimga ötkaziş (accounts/lesson_builder.py)."""
import itertools
import json
from unittest import mock

from django.test import TestCase, modify_settings
from django.urls import reverse

from accounts.models import CustomUser, Lesson, Profession, Section
from quiz.models import Quiz

_phone = itertools.count(100)
SKIP_SESSION_MIDDLEWARE = modify_settings(MIDDLEWARE={'remove': [
    'accounts.middleware.DeviceLimitMiddleware',
    'accounts.middleware.ProfileCompletionMiddleware',
]})


def make_user(username, role):
    return CustomUser.objects.create_user(
        username=username, password='x', role=role, first_name=username.title(),
        phone=f'+9989{next(_phone):07d}',
    )


def question(text, options, correct):
    return {'text': text, 'options': [{'text': o, 'is_correct': i in correct} for i, o in enumerate(options)]}


@SKIP_SESSION_MIDDLEWARE
@mock.patch('accounts.lesson_builder._generate_articles')
@mock.patch('accounts.views.send_course_notification')
class LessonBuilderTests(TestCase):
    def setUp(self):
        self.teacher = make_user('ustoz', 'teacher')
        self.course = Profession.objects.create(name='Python', photo='p.jpg', description='-')
        self.teacher.teaching_professions.add(self.course)
        self.s1 = Section.objects.create(profession=self.course, title='1-bölim', order=1)
        self.s2 = Section.objects.create(profession=self.course, title='2-bölim', order=2)
        self.client.force_login(self.teacher)

    def add_url(self, lesson_type, section=None):
        url = f"{reverse('add_lesson', args=[self.course.pk])}?type={lesson_type}"
        return url + (f"&section={section.pk}" if section else '')

    # ── Ketma-ket oqim ──
    def test_new_section_asks_for_video(self, *_):
        resp = self.client.post(reverse('add_section', args=[self.course.pk]), {'title': 'Kiriş', 'order': 3})
        section = Section.objects.get(title='Kiriş')
        self.assertEqual(resp.status_code, 302)
        for part in ('type=video', f'section={section.pk}', 'flow=section'):
            self.assertIn(part, resp['Location'])
        page = self.client.get(resp['Location'])
        self.assertContains(page, 'Şu bölimga video dars qöşasizmi?')
        self.assertContains(page, '«Kiriş» bölimi yaratildi')

    def test_add_section_prefills_next_order(self, *_):
        resp = self.client.get(reverse('add_section', args=[self.course.pk]))
        self.assertContains(resp, 'value="3"')

    def test_video_then_homework_then_test_chain(self, *_):
        resp = self.client.post(self.add_url('video', self.s1), {
            'section': self.s1.pk, 'title': 'Kiriş videosi', 'youtube_url': 'https://youtu.be/abc123',
        })
        video = Lesson.objects.get(title='Kiriş videosi')
        self.assertEqual(video.section, self.s1)
        self.assertIn('type=homework', resp['Location'])
        self.assertIn('flow=video', resp['Location'])
        page = self.client.get(resp['Location'])
        self.assertContains(page, 'Şu bölimga uyga vazifa qöşasizmi?')

        resp = self.client.post(self.add_url('homework', self.s1), {
            'section': self.s1.pk, 'title': 'Vazifa 1', 'description': '<p>Yozing</p>',
        })
        self.assertIn('type=test', resp['Location'])
        page = self.client.get(resp['Location'])
        self.assertContains(page, 'Şu bölimga test qöşasizmi?')

    def test_new_lessons_go_to_end_of_section(self, *_):
        for title in ('A', 'B'):
            self.client.post(self.add_url('video', self.s1), {
                'section': self.s1.pk, 'title': title, 'youtube_url': 'https://youtu.be/x' + title,
            })
        self.assertEqual(list(self.s1.lessons.values_list('title', flat=True)), ['A', 'B'])
        self.assertEqual(list(self.s1.lessons.values_list('order', flat=True)), [1, 2])

    def test_choosing_no_section_overrides_query_section(self, *_):
        self.client.post(self.add_url('video', self.s1), {
            'section': '', 'title': 'Bölimsiz', 'youtube_url': 'https://youtu.be/zzz',
        })
        self.assertIsNone(Lesson.objects.get(title='Bölimsiz').section)

    # ── Test savollari şu sahifada ──
    def test_inline_questions_create_published_quiz_without_panel(self, *_):
        questions = [
            question('2+2?', ['3', '4', '5'], {1}),
            question('Juft sonlar?', ['2', '3', '4'], {0, 2}),
            question('', ['', ''], set()),   # böş karta — e'tiborsiz qoladi
        ]
        resp = self.client.post(self.add_url('test', self.s1), {
            'section': self.s1.pk, 'title': 'Test 1', 'test_type': 'lesson',
            'time_limit': 20, 'passing_score': 60, 'question_count': 0,
            'questions_json': json.dumps(questions), 'publish_now': '1',
        })
        self.assertNotIn('quiz', resp['Location'])
        self.assertIn('flow=test', resp['Location'])
        quiz = Quiz.objects.get(lesson__title='Test 1')
        self.assertEqual(quiz.status, Quiz.Status.PUBLISHED)
        links = list(quiz.quiz_questions.select_related('question').order_by('order'))
        self.assertEqual([link.question.text for link in links], ['2+2?', 'Juft sonlar?'])
        self.assertEqual(links[0].question.type, 'single_choice')
        self.assertEqual(links[1].question.type, 'multiple_choice')
        self.assertEqual(
            list(links[0].question.options.order_by('order').values_list('text', 'is_correct')),
            [('3', False), ('4', True), ('5', False)],
        )
        page = self.client.get(resp['Location'])
        self.assertContains(page, 'Keyingi bölimni qöşasizmi?')
        self.assertContains(page, '2 ta savol')

    def test_invalid_inline_question_keeps_form_and_creates_nothing(self, *_):
        resp = self.client.post(self.add_url('test', self.s1), {
            'section': self.s1.pk, 'title': 'Xato test', 'test_type': 'lesson',
            'time_limit': 20, 'passing_score': 60,
            'questions_json': json.dumps([question('Javobsiz?', ['a', 'b'], set())]),
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Heç qaysi variant töğri deb belgilanmagan')
        self.assertContains(resp, 'Javobsiz?')   # kiritilgan savol yöqolmaydi
        self.assertFalse(Lesson.objects.filter(title='Xato test').exists())

    def test_test_without_questions_is_draft(self, *_):
        self.client.post(self.add_url('test', self.s1), {
            'section': self.s1.pk, 'title': 'Böş test', 'test_type': 'lesson',
            'time_limit': 20, 'passing_score': 60, 'questions_json': '[]',
        })
        self.assertEqual(Quiz.objects.get(lesson__title='Böş test').status, Quiz.Status.DRAFT)

    def test_publish_toggle_off_keeps_draft(self, *_):
        self.client.post(self.add_url('test', self.s1), {
            'section': self.s1.pk, 'title': 'Qoralama', 'test_type': 'lesson',
            'time_limit': 20, 'passing_score': 60, 'publish_now': '0',
            'questions_json': json.dumps([question('1?', ['a', 'b'], {0})]),
        })
        quiz = Quiz.objects.get(lesson__title='Qoralama')
        self.assertEqual(quiz.status, Quiz.Status.DRAFT)
        self.assertEqual(quiz.quiz_questions.count(), 1)

    # ── Bir neçta video ──
    def test_bulk_add_videos(self, *_):
        resp = self.client.post(reverse('bulk_add_videos', args=[self.course.pk]), {
            'section': self.s2.pk,
            'title': ['1-dars', '2-dars', ''],
            'url': ['https://youtu.be/aaa', 'https://vimeo.com/123456', ''],
        })
        self.assertIn('type=homework', resp['Location'])
        self.assertIn('n=2', resp['Location'])
        lessons = list(self.s2.lessons.select_related('video'))
        self.assertEqual([lesson.title for lesson in lessons], ['1-dars', '2-dars'])
        self.assertEqual(lessons[0].video.youtube_url, 'https://youtu.be/aaa')
        self.assertEqual(lessons[1].video.video_url, 'https://vimeo.com/123456')
        page = self.client.get(resp['Location'])
        self.assertContains(page, '2 ta video dars saqlandi')

    def test_bulk_add_rejects_bad_rows(self, *_):
        resp = self.client.post(reverse('bulk_add_videos', args=[self.course.pk]), {
            'section': '', 'title': ['Yaxşi', 'Yomon'], 'url': ['https://youtu.be/ok', 'https://example.com/v'],
        })
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, '2-qator: havola YouTube yoki Vimeo havolasi bölişi kerak.')
        self.assertFalse(Lesson.objects.filter(title='Yaxşi').exists())

    def test_bulk_add_respects_topic_limit(self, *_):
        Profession.objects.filter(pk=self.course.pk).update(topic_count=1)
        resp = self.client.post(reverse('bulk_add_videos', args=[self.course.pk]), {
            'title': ['a', 'b'], 'url': ['https://youtu.be/1', 'https://youtu.be/2'],
        })
        self.assertContains(resp, 'yana faqat 1 ta dars qöşiş mumkin')
        self.assertFalse(Lesson.objects.exists())

    # ── Bölimga ötkaziş ──
    def test_move_lessons_to_section_appends_to_end(self, *_):
        existing = Lesson.objects.create(profession=self.course, section=self.s1, title='Bor', lesson_type='video', order=5)
        stray1 = Lesson.objects.create(profession=self.course, title='Adaşgan 1', lesson_type='video')
        stray2 = Lesson.objects.create(profession=self.course, title='Adaşgan 2', lesson_type='homework')
        resp = self.client.post(reverse('move_lessons', args=[self.course.pk]), {
            'lesson_ids': [stray2.pk, stray1.pk], 'target_section': self.s1.pk,
        })
        self.assertRedirects(resp, reverse('manage_lessons', args=[self.course.pk]) + f'#section-{self.s1.pk}',
                             fetch_redirect_response=False)
        self.assertEqual(list(self.s1.lessons.values_list('title', flat=True)), ['Bor', 'Adaşgan 1', 'Adaşgan 2'])
        existing.refresh_from_db()
        self.assertEqual(existing.order, 5)

    def test_move_lesson_back_to_no_section(self, *_):
        lesson = Lesson.objects.create(profession=self.course, section=self.s1, title='X', lesson_type='video')
        self.client.post(reverse('move_lessons', args=[self.course.pk]), {
            'lesson_ids': [lesson.pk], 'target_section': 'none',
        })
        lesson.refresh_from_db()
        self.assertIsNone(lesson.section)

    def test_cannot_move_into_foreign_course(self, *_):
        other = Profession.objects.create(name='Boşqa', photo='p.jpg', description='-')
        foreign_section = Section.objects.create(profession=other, title='Begona')
        lesson = Lesson.objects.create(profession=self.course, title='X', lesson_type='video')
        resp = self.client.post(reverse('move_lessons', args=[self.course.pk]), {
            'lesson_ids': [lesson.pk], 'target_section': foreign_section.pk,
        })
        self.assertEqual(resp.status_code, 404)
        lesson.refresh_from_db()
        self.assertIsNone(lesson.section)

    def test_teacher_cannot_touch_foreign_course(self, *_):
        other = Profession.objects.create(name='Boşqa', photo='p.jpg', description='-')
        lesson = Lesson.objects.create(profession=other, title='Y', lesson_type='video')
        resp = self.client.post(reverse('move_lessons', args=[other.pk]), {
            'lesson_ids': [lesson.pk], 'target_section': 'none',
        })
        self.assertRedirects(resp, reverse('professions'), fetch_redirect_response=False)
        resp = self.client.get(reverse('bulk_add_videos', args=[other.pk]))
        self.assertRedirects(resp, reverse('professions'), fetch_redirect_response=False)

    def test_manage_page_renders_move_controls(self, *_):
        Lesson.objects.create(profession=self.course, title='Adaşgan', lesson_type='video')
        resp = self.client.get(reverse('manage_lessons', args=[self.course.pk]))
        self.assertContains(resp, 'data-move=')
        self.assertContains(resp, reverse('move_lessons', args=[self.course.pk]))
        self.assertContains(resp, reverse('bulk_add_videos', args=[self.course.pk]))
