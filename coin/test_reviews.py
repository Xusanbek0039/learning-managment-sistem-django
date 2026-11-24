"""⭐ Xaridor fikrlari: yetkazilgandan keyin majburiy fikr, API, guruhga e'lon, sahifadagi oyna."""
import io
import shutil
import tempfile
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, override_settings
from django.urls import reverse
from PIL import Image

from accounts.tests_premium_features import PremiumFeatureBase
from coin.context_processors import pending_product_review
from coin.models import Product, ProductPurchase, ProductReview

MEDIA = tempfile.mkdtemp(prefix='rv-media-')


def png(name='r.png', size=(20, 20)):
    buf = io.BytesIO()
    Image.new('RGB', size, (200, 80, 80)).save(buf, 'PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


@override_settings(MEDIA_ROOT=MEDIA, SITE_URL='https://example.test',
                   TELEGRAM_BOT_TOKEN='t', TELEGRAM_GROUP_CHAT_ID='-1')
class ProductReviewTests(PremiumFeatureBase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(MEDIA, ignore_errors=True)

    def setUp(self):
        super().setUp()
        patcher = patch('telegram_bot.utils.notify_group_photo')
        self.group_photo = patcher.start()
        self.addCleanup(patcher.stop)
        self.student = self.user('rv-student', coins=500)
        self.other = self.user('rv-other')
        self.admin = self.user('rv-admin', role='admin')
        self.product = Product.objects.create(name='Futbolka', description='Zör', image=png('p.png'),
                                              coin_price=300, stock=5)
        self.purchase = ProductPurchase.objects.create(product=self.product, user=self.student, coins_spent=300)

    def as_user(self, user):
        self.client.logout()
        self.login(user)

    def deliver(self):
        self.as_user(self.admin)
        self.client.get(reverse('coin:admin_mark_delivered', args=[self.purchase.pk]))
        self.client.logout()
        self.purchase.refresh_from_db()

    def submit(self, user=None, purchase=None, **data):
        self.as_user(user or self.student)
        payload = {'rating': 5, 'content': 'Juda zör mahsulot, rahmat!'}
        payload.update(data)
        payload = {k: v for k, v in payload.items() if v is not None}
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                reverse('api:coin_submit_review', args=[(purchase or self.purchase).pk]), payload)

    # ── Yetkaziş ──
    def test_mark_delivered_requests_review(self):
        self.deliver()
        self.assertEqual(self.purchase.status, 'delivered')
        self.assertIsNotNone(self.purchase.review_requested_at)
        self.assertTrue(self.purchase.needs_review)

    def test_cancelled_purchase_cannot_be_delivered(self):
        ProductPurchase.objects.filter(pk=self.purchase.pk).update(status='cancelled')
        self.deliver()
        self.assertEqual(self.purchase.status, 'cancelled')
        self.assertIsNone(self.purchase.review_requested_at)

    # ── Pending + yuboriş ──
    def test_pending_then_submit_with_photo(self):
        self.deliver()
        self.as_user(self.student)
        r = self.client.get(reverse('api:coin_pending_reviews'))
        self.assertEqual(r.json()['count'], 1)
        self.assertEqual(r.json()['results'][0]['purchase_id'], self.purchase.pk)

        r = self.submit(image=png())
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()['remaining'], 0)
        review = ProductReview.objects.get()
        self.assertEqual((review.rating, review.product), (5, self.product))
        self.assertTrue(review.image)

        self.group_photo.assert_called_once()
        photo_url, caption = self.group_photo.call_args[0][:2]
        self.assertTrue(photo_url.startswith('https://example.test/media/product_reviews/'))
        self.assertIn('Futbolka', caption)
        keyboard = self.group_photo.call_args[1]['inline_keyboard']
        self.assertIn(f'/market/{self.product.token}/', keyboard[0][0]['url'])

        self.assertEqual(self.client.get(reverse('api:coin_pending_reviews')).json()['count'], 0)

    def test_without_photo_uses_product_image(self):
        self.deliver()
        self.assertEqual(self.submit().status_code, 201)
        photo_url = self.group_photo.call_args[0][0]
        self.assertIn('/media/products/', photo_url)

    def test_caption_is_html_escaped(self):
        self.deliver()
        self.submit(content='<b>zör</b> <script>x</script> mahsulot')
        caption = self.group_photo.call_args[0][1]
        self.assertNotIn('<script>', caption)
        self.assertIn('&lt;script&gt;', caption)

    # ── Rad etiş ──
    def test_rejections(self):
        self.assertEqual(self.submit().status_code, 400)  # hali yetkazilmagan
        self.deliver()
        self.assertEqual(self.submit(user=self.other).status_code, 404)  # birovning xaridi
        self.assertEqual(self.submit(content='qisqa').status_code, 400)
        self.assertEqual(self.submit(content=None).status_code, 400)
        self.assertEqual(self.submit(rating=0).status_code, 400)
        self.assertEqual(self.submit(rating=6).status_code, 400)
        self.assertEqual(self.submit(rating='abc').status_code, 400)
        bad = SimpleUploadedFile('x.png', b'not an image', content_type='image/png')
        self.assertEqual(self.submit(image=bad).status_code, 400)
        self.assertEqual(ProductReview.objects.count(), 0)
        self.assertEqual(self.submit().status_code, 201)
        self.assertEqual(self.submit().status_code, 400)  # ikkinçi marta
        self.assertEqual(ProductReview.objects.count(), 1)

    def test_oversized_image_rejected(self):
        self.deliver()
        with patch('coin.reviews.MAX_REVIEW_IMAGE', 10):
            self.assertEqual(self.submit(image=png()).status_code, 400)

    # ── Mahsulot sahifasi ──
    def test_product_reviews_list_and_stats(self):
        self.deliver()
        self.submit(rating=4)
        hidden_purchase = ProductPurchase.objects.create(product=self.product, user=self.other, coins_spent=1,
                                                         status='delivered')
        ProductReview.objects.create(purchase=hidden_purchase, product=self.product, user=self.other,
                                     rating=1, content='spam spam spam', is_hidden=True)
        self.as_user(self.other)
        d = self.client.get(reverse('api:coin_product_reviews', args=[self.product.pk])).json()
        self.assertEqual(d['count'], 1)
        self.assertEqual(d['stats']['avg'], 4.0)
        self.assertEqual(d['stats']['distribution']['4'], 1)

    def test_my_purchases_review_state(self):
        self.as_user(self.student)
        url = reverse('api:coin_my_purchases')
        self.assertIsNone(self.client.get(url).json()['results'][0]['review_state'])
        self.deliver()
        self.as_user(self.student)
        self.assertEqual(self.client.get(url).json()['results'][0]['review_state'], 'pending')
        self.submit()
        self.assertEqual(self.client.get(url).json()['results'][0]['review_state'], 'done')

    # ── Majburiy oyna ──
    def ctx(self, user, path='/dashboard/'):
        req = RequestFactory().get(path)
        req.user = user
        return pending_product_review(req)

    def test_context_processor(self):
        self.assertEqual(self.ctx(self.student), {})
        # Eski yetkazilgan (fikr söralmagan) xaridlar bloklamaydi
        old = ProductPurchase.objects.create(product=self.product, user=self.student, coins_spent=1,
                                             status='delivered', is_delivered=True)
        self.assertEqual(self.ctx(self.student), {})
        self.deliver()
        self.assertNotEqual(self.ctx(self.student)['pending_review'], old)
        self.assertEqual(self.ctx(self.student)['pending_review'], self.purchase)
        self.assertEqual(self.ctx(self.student, '/api/v1/coin/summary/'), {})
        self.assertEqual(self.ctx(self.admin), {})

    def test_modal_rendered_on_pages(self):
        self.deliver()
        self.as_user(self.student)
        html = self.client.get(reverse('coin:market_list')).content.decode()
        self.assertIn('id="rvpOverlay"', html)
        self.submit()
        html = self.client.get(reverse('coin:market_list')).content.decode()
        self.assertNotIn('id="rvpOverlay"', html)
