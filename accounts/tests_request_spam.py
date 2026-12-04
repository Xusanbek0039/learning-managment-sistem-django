"""Admin "Sörovlar" sahifasi: kiriş/çiqiş tablari va spam bloklaş."""
from unittest import mock

from django.test import TestCase
from django.urls import reverse

from accounts.models import (
    CourseEnrollment, CourseEnrollmentRequest, CourseUnenrollRequest, Profession, RequestSpamBlock,
)
from teacher.tests import SKIP_SESSION_MIDDLEWARE, make_user


@SKIP_SESSION_MIDDLEWARE
@mock.patch('telegram_bot.utils.notify_admins')
@mock.patch('telegram_bot.utils.notify_user')
class RequestSpamTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', role='admin')
        self.student = make_user('spammer')
        self.paid = Profession.objects.create(name='Pullik', photo='p.jpg', description='-', is_paid=True)
        self.free = Profession.objects.create(name='Bepul', photo='p.jpg', description='-', is_paid=False)
        CourseEnrollment.objects.create(user=self.student, profession=self.free)

    def test_page_tabs_render(self, *_):
        CourseEnrollmentRequest.objects.create(user=self.student, profession=self.paid, reason='olay')
        CourseUnenrollRequest.objects.create(user=self.student, profession=self.free, reason='ketaman')
        self.client.force_login(self.admin)
        url = reverse('admin_enrollment_requests')
        self.assertContains(self.client.get(url), 'olay')
        self.assertContains(self.client.get(url + '?tab=unenroll'), 'ketaman')
        self.assertContains(self.client.get(url + '?tab=spam'), 'Spam röyxati böş')

    def test_old_unenroll_page_redirects_to_tab(self, *_):
        self.client.force_login(self.admin)
        resp = self.client.get(reverse('admin_unenroll_requests'))
        self.assertRedirects(resp, reverse('admin_enrollment_requests') + '?tab=unenroll',
                             fetch_redirect_response=False)

    def test_block_rejects_pending_and_stops_new_requests(self, *_):
        req = CourseEnrollmentRequest.objects.create(user=self.student, profession=self.paid, reason='x')
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_request_spam_block', args=[self.student.pk]),
                         {'reason': 'spam', 'reject_pending': '1'})
        self.assertTrue(RequestSpamBlock.is_blocked(self.student))
        req.refresh_from_db()
        self.assertEqual(req.status, 'rejected')

        self.client.force_login(self.student)
        self.client.post(reverse('enroll_course', args=[self.paid.pk]), {'reason': 'yana'})
        self.client.post(reverse('unenroll_course', args=[self.free.pk]), {'reason': 'yana'})
        self.assertFalse(CourseEnrollmentRequest.objects.filter(user=self.student, status='pending').exists())
        self.assertFalse(CourseUnenrollRequest.objects.filter(user=self.student).exists())

    def test_unblock_allows_requests_again(self, *_):
        RequestSpamBlock.objects.create(user=self.student, blocked_by=self.admin)
        self.client.force_login(self.admin)
        self.client.post(reverse('admin_request_spam_unblock', args=[self.student.pk]))
        self.assertFalse(RequestSpamBlock.is_blocked(self.student))

        self.client.force_login(self.student)
        self.client.post(reverse('enroll_course', args=[self.paid.pk]), {'reason': 'iltimos'})
        self.assertTrue(CourseEnrollmentRequest.objects.filter(user=self.student, status='pending').exists())

    def test_non_admin_cannot_block(self, *_):
        other = make_user('other')
        self.client.force_login(other)
        self.client.post(reverse('admin_request_spam_block', args=[self.student.pk]))
        self.assertFalse(RequestSpamBlock.is_blocked(self.student))
