"""Online tölovlar: admin Tezcheck / inPAY ni öçirsa — u orqali tölov hamma joyda yopiladi."""
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.models import PaymentGatewaySettings
from accounts.payment_gateways import (
    INPAY, TEZCHECK, PaymentMethodError, any_gateway_ready, available_methods, gateway_ready, selected_method,
)
from teacher.tests import SKIP_SESSION_MIDDLEWARE, make_user

CONFIGURED = dict(
    TEZCHECK_API_TOKEN='tz', TEZCHECK_CASH_DESK_CODE='desk', TEZCHECK_WEBHOOK_SECRET='tz-secret',
    INPAY_SECRET_KEY='sk_test_key', INPAY_WEBHOOK_SECRET='in-secret',
)


def set_enabled(**kw):
    obj = PaymentGatewaySettings.load()
    for k, v in kw.items():
        setattr(obj, f'{k}_enabled', v)
    obj.save()


@override_settings(**CONFIGURED)
class GatewayToggleTests(TestCase):
    def setUp(self):
        cache.clear()
        self.rf = RequestFactory()

    def codes(self):
        return {m['code'] for m in available_methods()}

    def test_both_enabled_by_default_and_xazna_listed(self):
        self.assertTrue(gateway_ready(TEZCHECK) and gateway_ready(INPAY))
        self.assertIn('xazna', self.codes())
        self.assertIn('paynet', self.codes())

    def test_disabled_tezcheck_hides_its_buttons_and_rejects_post(self):
        set_enabled(tezcheck=False)
        self.assertFalse(gateway_ready(TEZCHECK))
        self.assertNotIn('click', self.codes())
        self.assertNotIn('xazna', self.codes())
        self.assertIn('paynet', self.codes())
        with self.assertRaises(PaymentMethodError):
            selected_method(self.rf.post('/', {'payment_method': 'click'}))
        # Usul yuborilmagan eski forma — inPAY ga ötadi, Tezcheck ga emas
        self.assertEqual(selected_method(self.rf.post('/', {})), ('', INPAY))

    def test_both_disabled_blocks_everything(self):
        set_enabled(tezcheck=False, inpay=False)
        self.assertFalse(any_gateway_ready())
        self.assertEqual(available_methods(), [])
        with self.assertRaises(PaymentMethodError):
            selected_method(self.rf.post('/', {}))

    def test_reenable(self):
        set_enabled(inpay=False)
        self.assertNotIn('paynet', self.codes())
        set_enabled(inpay=True)
        self.assertIn('paynet', self.codes())


@override_settings(**CONFIGURED)
@SKIP_SESSION_MIDDLEWARE
class GatewayToggleViewTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_admin_can_toggle(self):
        self.client.force_login(make_user('boss', role='admin'))
        url = reverse('admin_toggle_payment_gateway')
        self.client.post(url, {'gateway': 'tezcheck', 'enabled': '0'})
        self.assertFalse(gateway_ready(TEZCHECK))
        self.client.post(url, {'gateway': 'tezcheck', 'enabled': '1'})
        self.assertTrue(gateway_ready(TEZCHECK))
        page = self.client.get(reverse('admin_tezcheck_payments'))
        self.assertContains(page, 'gateway-toggle')

    def test_non_admin_cannot_toggle(self):
        self.client.force_login(make_user('stud'))
        self.client.post(reverse('admin_toggle_payment_gateway'), {'gateway': 'inpay', 'enabled': '0'})
        self.assertTrue(gateway_ready(INPAY))
