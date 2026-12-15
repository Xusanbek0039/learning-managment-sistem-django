"""🎨 Bezaklar dökoni: katalog, sotib oliş, töplam, cheklangan nashr, kiyiş va saytda körinişi."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser
from accounts.tests_security import db_coins, login_with_session, make_user, set_coins
from coin.deco_catalog import MAX_PRICE, MIN_PRICE
from coin.models import ActivityLog, DecoItem, Product, ProductPurchase, UserDeco


@override_settings(SECURE_SSL_REDIRECT=False)
class DecoShopTest(TestCase):
    def setUp(self):
        self.user = make_user('deco-buyer', is_profile_completed=True, birth_date=timezone.now().date() - timedelta(days=6000))
        set_coins(self.user, 200000)
        login_with_session(self.client, self.user)

    def buy(self, key):
        return self.client.post(reverse('api:coin_deco_buy', args=[key]))

    def equip(self, key):
        return self.client.post(reverse('api:coin_deco_equip', args=[key]))

    # ── Katalog ──
    def test_catalog_seeded_with_all_items_in_price_range(self):
        self.assertGreaterEqual(DecoItem.objects.count(), 200)
        self.assertFalse(DecoItem.objects.exclude(price__gte=MIN_PRICE, price__lte=MAX_PRICE).exists())
        data = self.client.get(reverse('api:coin_deco_catalog')).json()
        self.assertEqual(len(data['items']), DecoItem.objects.filter(is_active=True).count())
        frame = next(i for i in data['items'] if i['key'] == 'fr-crown')
        self.assertIn('mk-fr', frame['cls'])
        self.assertEqual(frame['rarity'], 4)

    def test_empty_catalog_is_seeded_on_first_request(self):
        # Serverda seed migratsiyasi işlamagan holat (masalan, --fake)
        DecoItem.objects.all().delete()
        data = self.client.get(reverse('api:coin_deco_catalog')).json()
        self.assertGreaterEqual(len(data['items']), 200)
        self.assertEqual(self.buy('fr-ice').status_code, 201)

    # ── Sotib oliş ──
    def test_buy_charges_coins_and_equips(self):
        resp = self.buy('fr-ice')
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(db_coins(self.user), 200000 - 6000)
        self.assertEqual(resp.json()['equipped'], {'frame': 'fr-ice'})
        self.assertTrue(ActivityLog.objects.filter(user=self.user, description__contains='Muz kristali').exists())
        self.assertEqual(DecoItem.objects.get(key='fr-ice').sold, 1)

    def test_cannot_buy_twice(self):
        self.buy('bd-star')
        resp = self.buy('bd-star')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['code'], 'owned')
        self.assertEqual(db_coins(self.user), 200000 - 5000)

    def test_premium_gets_5_percent_off(self):
        CustomUser.objects.filter(pk=self.user.pk).update(is_premium=True, premium_expires_at=timezone.now() + timedelta(days=5))
        self.buy('fr-crown')
        self.assertEqual(db_coins(self.user), 200000 - 47500)

    def test_not_enough_coins(self):
        set_coins(self.user, 1000)
        resp = self.buy('fr-crown')
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(resp.json()['code'], 'no_coins')
        self.assertEqual(resp.json()['need'], 49000)
        self.assertEqual(db_coins(self.user), 1000)
        self.assertFalse(UserDeco.objects.filter(user=self.user).exists())
        self.assertEqual(DecoItem.objects.get(key='fr-crown').sold, 0)

    def test_frozen_account_cannot_buy(self):
        CustomUser.objects.filter(pk=self.user.pk).update(is_finished=True)
        self.assertEqual(self.buy('bd-star').status_code, 403)

    def test_monthly_physical_limit_does_not_block_decos(self):
        product = Product.objects.create(name='Daftar', description='.', image='products/x.png', coin_price=100, stock=5)
        self.assertEqual(self.client.post(reverse('api:coin_purchase_product', args=[product.pk])).status_code, 201)
        self.assertEqual(self.buy('bd-star').status_code, 201)
        self.assertEqual(self.buy('bd-bolt').status_code, 201)
        self.assertEqual(ProductPurchase.objects.filter(user=self.user).count(), 1)

    # ── Töplam ──
    def test_bundle_gives_all_parts(self):
        resp = self.buy('bu-fire')
        self.assertEqual(resp.status_code, 201, resp.content)
        self.assertEqual(db_coins(self.user), 200000 - 40000)
        owned = set(resp.json()['owned'])
        self.assertTrue({'fr-lava', 'nm-fire', 'bd-fire', 'cu-fire'} <= owned)
        self.assertEqual(resp.json()['equipped']['frame'], 'fr-lava')

    def test_bundle_price_reduced_for_owned_parts(self):
        self.buy('fr-lava')                  # 18 000 / 50 000 qismi bor
        before = db_coins(self.user)
        self.buy('bu-fire')
        self.assertEqual(before - db_coins(self.user), round(40000 * 32000 / 50000))

    def test_bundle_fully_owned_rejected(self):
        for k in ('fr-lava', 'nm-fire', 'bd-fire', 'cu-fire'):
            self.buy(k)
        self.assertEqual(self.buy('bu-fire').json()['code'], 'owned')

    # ── Cheklangan nashr ──
    def test_limited_edition_sells_out(self):
        DecoItem.objects.filter(key='lt-first50').update(stock=1, sold=0)
        self.assertEqual(self.buy('lt-first50').status_code, 201)
        other = make_user('deco-other', is_profile_completed=True)
        set_coins(other, 100000)
        login_with_session(self.client, other)
        resp = self.buy('lt-first50')
        self.assertEqual(resp.json()['code'], 'sold_out')
        self.assertEqual(db_coins(other), 100000)

    def test_not_yet_available(self):
        DecoItem.objects.filter(key='lt-navruz27').update(available_from=timezone.now() + timedelta(days=3))
        self.assertEqual(self.buy('lt-navruz27').json()['code'], 'not_yet')

    # ── Kiyiş ──
    def test_equip_toggle_and_slot_exclusive(self):
        self.buy('fr-ice')
        self.buy('fr-ruby')                  # yangisi kiyiladi, eskisi yeçiladi
        self.assertEqual(UserDeco.objects.filter(user=self.user, is_equipped=True).count(), 1)
        resp = self.equip('fr-ice')
        self.assertEqual(resp.json()['equipped'], {'frame': 'fr-ice'})
        resp = self.equip('fr-ice')
        self.assertEqual(resp.json()['equipped'], {})

    def test_cannot_equip_not_owned(self):
        self.assertEqual(self.equip('fr-crown').status_code, 400)

    # ── Saytda körinişi ──
    def test_decorations_render_without_premium(self):
        from accounts.premium_deco import deco_class
        from accounts.templatetags.custom_filters import premium_name
        set_coins(self.user, 400000)
        for k in ('fr-crown', 'an-float', 'nm-legend', 'bn-galaxy', 'bd-dragon', 'tt-gm', 'th-cyber'):
            self.assertEqual(self.buy(k).status_code, 201, k)
        user = CustomUser.objects.get(pk=self.user.pk)
        self.assertIn('mk-k-fr-crown', deco_class(user, 'frame'))
        self.assertIn('mk-aa-float', deco_class(user, 'frame'))
        self.assertIn('mk-na-legend', deco_class(user, 'name'))
        self.assertIn('mk-bnfx', deco_class(user, 'banner'))
        self.assertIn('🐉', premium_name(user))
        page = self.client.get(reverse('profile')).content.decode()
        self.assertIn('mk-k-fr-crown', page)
        self.assertIn('Grossmeyster', page)
        self.assertIn('mk-k-th-cyber', page)

    def test_assets_contain_item_variables(self):
        css = self.client.get(reverse('coin:deco_assets_css')).content.decode()
        self.assertIn('.mk-k-fr-crown{', css)
        self.assertIn('--top:"👑"', css)
        js = self.client.get(reverse('coin:deco_assets_js')).content.decode()
        self.assertTrue(js.startswith('window.MKDECO='))
        self.assertIn('cu-comet', js)
