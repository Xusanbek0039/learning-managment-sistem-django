"""Market: har bir foydalanuvçi 30 kunda faqat 1 ta mahsulot oladi."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.tests_security import login_with_session, make_user, set_coins
from coin.models import Product, ProductPurchase


@override_settings(SECURE_SSL_REDIRECT=False)
class MonthlyPurchaseLimitTest(TestCase):
    def setUp(self):
        self.user = make_user('limit-buyer', is_profile_completed=True)
        set_coins(self.user, 1000)
        self.a = Product.objects.create(name='A', description='.', image='products/a.png', coin_price=100, stock=5, is_active=True)
        self.b = Product.objects.create(name='B', description='.', image='products/b.png', coin_price=100, stock=5, is_active=True)
        login_with_session(self.client, self.user)

    def buy(self, product):
        return self.client.post(reverse('api:coin_purchase_product', args=[product.pk]))

    def test_second_product_within_30_days_rejected(self):
        self.assertEqual(self.buy(self.a).status_code, 201)
        resp = self.buy(self.b)
        self.assertEqual(resp.status_code, 400)
        self.assertIn('30 kunda faqat 1 ta', resp.json()['error'])
        self.assertTrue(resp.json()['next_purchase_at'])
        self.assertEqual(ProductPurchase.objects.filter(user=self.user).count(), 1)
        self.assertEqual(Product.objects.get(pk=self.b.pk).stock, 5)   # zaxira band qilinmadi

    def test_allowed_again_after_30_days(self):
        self.assertEqual(self.buy(self.a).status_code, 201)
        ProductPurchase.objects.filter(user=self.user).update(purchased_at=timezone.now() - timedelta(days=30, minutes=1))
        self.assertEqual(self.buy(self.b).status_code, 201)

    def test_still_blocked_on_day_29(self):
        self.assertEqual(self.buy(self.a).status_code, 201)
        ProductPurchase.objects.filter(user=self.user).update(purchased_at=timezone.now() - timedelta(days=29))
        self.assertEqual(self.buy(self.b).status_code, 400)

    def test_cancelled_purchase_does_not_count(self):
        first = self.buy(self.a)
        self.assertEqual(first.status_code, 201)
        cancel = self.client.post(reverse('api:coin_cancel_purchase', args=[first.json()['id']]))
        self.assertEqual(cancel.status_code, 200)
        self.assertEqual(self.buy(self.b).status_code, 201)

    def test_applies_to_staff_too(self):
        staff = make_user('limit-staff', is_profile_completed=True, is_staff=True)
        set_coins(staff, 1000)
        login_with_session(self.client, staff)
        self.assertEqual(self.buy(self.a).status_code, 201)
        self.assertEqual(self.buy(self.b).status_code, 400)

    def test_detail_reports_next_purchase_time(self):
        url = f'/api/v1/coin/products/{self.b.pk}/'
        self.assertIsNone(self.client.get(url).json()['next_purchase_at'])
        self.buy(self.a)
        self.assertTrue(self.client.get(url).json()['next_purchase_at'])
