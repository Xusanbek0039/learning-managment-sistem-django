from datetime import date, timedelta

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser, UserSession

from .forms import CommentForm
from .models import CommentLike, Post, PostComment, PostLike


class CommentFormTests(TestCase):
    def test_accepts_meaningful_comment(self):
        form = CommentForm({'content': "  Juda   foydali post, rahmat ustoz!  "})

        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['content'], "Juda foydali post, rahmat ustoz!")

    def test_rejects_random_letter_comments(self):
        invalid_comments = (
            'fdvjhbf sdfjvhfdsjv',
            'ş sj ai dk dl dc edf',
            'aaaa bbbb cccc',
        )

        for content in invalid_comments:
            with self.subTest(content=content):
                form = CommentForm({'content': content})
                self.assertFalse(form.is_valid())
                self.assertIn('content', form.errors)


@override_settings(
    CACHES={'default': {
        'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
        'LOCATION': 'blog-comment-tests',
    }},
    SESSION_ENGINE='django.contrib.sessions.backends.db',
)
class PostDetailCommentTests(TestCase):
    def setUp(self):
        self.author = CustomUser.objects.create_user(
            username='teacher',
            password='test-password',
            phone='+998900000001',
            first_name='Test',
            last_name='Teacher',
            role='teacher',
        )
        self.student = CustomUser.objects.create_user(
            username='student',
            password='test-password',
            phone='+998900000002',
            first_name='Test',
            last_name='Student',
            role='student',
            birth_date=date(2010, 1, 1),
            is_profile_completed=True,
        )
        self.post = Post.objects.create(
            title='Test post',
            content='Test post matni',
            author=self.author,
        )
        self.client.force_login(self.student)
        UserSession.objects.create(
            user=self.student,
            session_key=self.client.session.session_key,
            ip_address='127.0.0.1',
            expires_at=timezone.now() + timedelta(hours=2),
            is_active=True,
        )
        cache.delete(f'active_session_{self.student.pk}')

    def test_random_comment_is_not_saved_and_error_is_shown(self):
        response = self.client.post(
            reverse('blog:post_detail', args=[self.post.token]),
            {'content': 'fdvjhbf sdfjvhfdsjv'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(PostComment.objects.exists())
        self.assertContains(response, "kamida ikki tuşunarli söz", html=False)


@override_settings(PORTFOLIO_API_KEY='test-portfolio-key')
class PostEngagementApiTests(TestCase):
    def setUp(self):
        self.author = CustomUser.objects.create_user(
            username='teacher', password='test-password', phone='+998900000011',
            first_name='Husan', last_name='Suyunov', role='teacher',
        )
        self.alice = CustomUser.objects.create_user(
            username='alice', password='test-password', phone='+998900000012',
            first_name='Ali', last_name='Valiyev', role='student',
            photo='profiles/ali.jpg',
        )
        self.bob = CustomUser.objects.create_user(
            username='bob', password='test-password', phone='+998900000013',
            first_name='Zohida', last_name='Boriboyeva', role='student',
        )
        self.post = Post.objects.create(title='Test post', content='Matn', author=self.author)
        PostLike.objects.create(post=self.post, user=self.alice)
        PostLike.objects.create(post=self.post, user=self.bob)
        self.comment = PostComment.objects.create(post=self.post, user=self.bob, content='Juda zo\'r post')
        CommentLike.objects.create(comment=self.comment, user=self.alice)
        self.url = reverse('blog_post_engagement', args=[self.post.token])

    def get(self, url=None, key='test-portfolio-key'):
        headers = {'HTTP_X_API_KEY': key} if key is not None else {}
        return self.client.get(url or self.url, **headers)

    def test_requires_api_key(self):
        self.assertEqual(self.get(key=None).status_code, 401)
        self.assertEqual(self.get(key='wrong').status_code, 401)
        self.assertEqual(self.get(key='kalit-ş').status_code, 401)

    @override_settings(PORTFOLIO_API_KEY='')
    def test_closed_when_key_not_configured(self):
        self.assertEqual(self.get(key='').status_code, 401)

    def test_unpublished_or_missing_post_is_404(self):
        self.post.is_published = False
        self.post.save(update_fields=['is_published'])
        self.assertEqual(self.get().status_code, 404)
        self.assertEqual(self.get(reverse('blog_post_engagement', args=['nope'])).status_code, 404)

    def test_returns_likers_and_comments_without_private_fields(self):
        response = self.get()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Cache-Control'], 'no-store')
        data = response.json()
        self.assertEqual(data['likes_count'], 2)
        self.assertEqual(
            [p['name'] for p in data['likers']], ['Zohida Boriboyeva', 'Ali Valiyev'],
        )
        ali = data['likers'][1]
        self.assertEqual(ali['initials'], 'AV')
        self.assertTrue(ali['photo'].endswith('/media/profiles/ali.jpg'))
        self.assertIsNone(data['likers'][0]['photo'])

        self.assertEqual(data['comments_count'], 1)
        comment = data['comments'][0]
        self.assertEqual(comment['text'], "Juda zo'r post")
        self.assertEqual(comment['author']['name'], 'Zohida Boriboyeva')
        self.assertEqual(comment['likes'], 1)

        body = response.content.decode()
        for private in ('+99890', 'alice', 'bob', 'password'):
            self.assertNotIn(private, body)
