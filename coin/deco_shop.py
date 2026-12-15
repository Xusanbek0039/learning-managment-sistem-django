"""🎨 Bezaklar dökoni: narx, sotib oliş va kiyiş qoidalari.

- Bezak abadiy foydalanuvçida qoladi (Premium tugasa ham).
- "30 kunda 1 ta mahsulot" cheklovi faqat jismoniy mahsulotlarga — bezaklarga tegmaydi.
- Premium a'zolarga 5% çegirma (marketdagi boşqa mahsulotlar bilan bir xil qoida).
- Töplam: sizda bor bezaklar narxdan proporsional ayiriladi; hammasi bor bölsa sotilmaydi.
- Cheklangan nashr: `stock` dona, tugagaç abadiy yopiladi; `available_from` gaça sotilmaydi.
"""
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import ActivityLog, DecoItem, UserDeco
from .pricing import PREMIUM_DISCOUNT_PERCENT


class DecoError(Exception):
    def __init__(self, message, code='error', **extra):
        super().__init__(message)
        self.message, self.code, self.extra = message, code, extra


def apply_discount(price, user):
    if getattr(user, 'is_premium', False):
        return max(1, price * (100 - PREMIUM_DISCOUNT_PERCENT) // 100)
    return price


def owned_keys(user):
    return set(UserDeco.objects.filter(user=user).values_list('item__key', flat=True))


def bundle_parts(item):
    keys = item.bundle_keys
    parts = {d.key: d for d in DecoItem.objects.filter(key__in=keys)}
    return [parts[k] for k in keys if k in parts]


def price_for(item, user, owned=None, parts=None):
    """Foydalanuvçi tölaydigan narx (töplamda bor bezaklar ayiriladi, Premium çegirmasi bilan)."""
    base = item.price
    if item.slot == 'bundle':
        owned = owned_keys(user) if owned is None else owned
        parts = bundle_parts(item) if parts is None else parts
        total = sum(p.price for p in parts) or 1
        missing = sum(p.price for p in parts if p.key not in owned)
        base = item.price if missing == total else max(1, round(item.price * missing / total))
    return apply_discount(base, user)


def equipped_map(user):
    rows = UserDeco.objects.filter(user=user, is_equipped=True).select_related('item')
    return {r.item.slot: r.item.key for r in rows}


def _equip(user, deco):
    UserDeco.objects.filter(user=user, is_equipped=True, item__slot=deco.item.slot).exclude(pk=deco.pk).update(is_equipped=False)
    if not deco.is_equipped:
        deco.is_equipped = True
        deco.save(update_fields=['is_equipped'])


def buy(user, key):
    """Bezakni sotib oladi va darhol kiydiradi. Qaytaradi: (sotib olingan DecoItem'lar, tölangan narx)."""
    from accounts.models import CustomUser

    if getattr(user, 'is_finished', False):
        raise DecoError("Hisobingiz muzlatilgan. Kursni tugatgan öquvçilar marketdan xarid qila olmaydi.", 'frozen')
    item = DecoItem.objects.filter(key=key, is_active=True).first()
    if item is None:
        raise DecoError("Bezak topilmadi.", 'not_found')
    now = timezone.now()
    if item.available_from and item.available_from > now:
        local = timezone.localtime(item.available_from)
        raise DecoError(f"Sotuv {local:%d.%m.%Y} dan boşlanadi.", 'not_yet')

    with transaction.atomic():
        # Bir vaqtda kelgan ikki sörov bir bezakni ikki marta sotib olmasin
        CustomUser.objects.select_for_update().filter(pk=user.pk).first()
        owned = owned_keys(user)
        if item.slot == 'bundle':
            parts = bundle_parts(item)
            new_items = [p for p in parts if p.key not in owned]
            if not new_items:
                raise DecoError("Bu töplamdagi barça bezaklar sizda allaqaçon bor.", 'owned')
            price = price_for(item, user, owned, parts)
        else:
            if item.key in owned:
                raise DecoError("Bu bezak sizda allaqaçon bor.", 'owned')
            new_items = [item]
            price = price_for(item, user, owned)

        if item.stock is not None:
            if not DecoItem.objects.filter(pk=item.pk, sold__lt=F('stock')).update(sold=F('sold') + 1):
                raise DecoError("Afsus, bu cheklangan nashr tugadi.", 'sold_out')
        else:
            DecoItem.objects.filter(pk=item.pk).update(sold=F('sold') + 1)

        if not user.try_spend_coins(price, f"Bezak sotib olindi: {item.name}"):
            # Istisno atomic blokni orqaga qaytaradi (sotilgan soni ham tiklanadi)
            balance = CustomUser.objects.values_list('coins', flat=True).get(pk=user.pk)
            raise DecoError("Coinlaringiz yetarli emas!", 'no_coins', need=max(0, price - balance), price=price)

        for d in new_items:
            ud = UserDeco.objects.create(
                user=user, item=d, price_paid=price if d is item else 0,
                via_bundle=item if item.slot == 'bundle' else None,
            )
            _equip(user, ud)
        ActivityLog.objects.create(
            user=user, action_type='purchase_product',
            description=f"Bezak sotib oldi: {item.name} ({price} coin)",
        )
    user.refresh_from_db(fields=['coins'])
    return new_items, price


def toggle_equip(user, key):
    deco = UserDeco.objects.filter(user=user, item__key=key).select_related('item').first()
    if deco is None:
        raise DecoError("Bu bezak sizda yöq.", 'not_owned')
    if deco.item.slot == 'bundle':
        raise DecoError("Töplamni kiyib bölmaydi — uning içidagi bezaklarni kiying.", 'bundle')
    with transaction.atomic():
        if deco.is_equipped:
            deco.is_equipped = False
            deco.save(update_fields=['is_equipped'])
        else:
            _equip(user, deco)
    return equipped_map(user)
