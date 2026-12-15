"""🎨 Bezaklar dökoni API (mantiq: coin/deco_shop.py)."""
from datetime import timedelta

from django.db.models import Count
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.permissions import IsNotBlocked
from coin import deco_assets as da
from coin import deco_shop
from coin.models import DecoItem, UserDeco
from coin.pricing import PREMIUM_DISCOUNT_PERCENT


def _classes(item):
    """Marketdagi namuna uçun ham saytdagi aynan şu klasslar."""
    if item.slot == 'frame':
        return da.frame_classes(item)
    if item.slot == 'anim':
        return da.frame_classes(None, item)
    if item.slot == 'name':
        return da.name_classes(item)
    if item.slot == 'banner':
        return da.banner_classes(item)
    if item.slot == 'chat':
        return da.chat_classes(item)
    if item.slot == 'theme':
        return da.theme_classes(item)
    if item.slot == 'title':
        p = item.params or {}
        return f"mk-tt mk-k-{item.key}" + (f" mk-tta-{p['an']}" if p.get('an') else '') + (' mk-ttm' if p.get('mono') else '')
    return ''


def _short_name(u):
    first = (u.first_name or u.username or '').strip()
    last = (u.last_name or '').strip()
    return f"{first} {last[:1]}." if last else first


def _ensure_catalog():
    """Bazada bezak yöq bölsa (seed migratsiyasi serverda işlamagan/--fake bölgan) — katalogdan yozadi."""
    if DecoItem.objects.exists():
        return
    from django.core.cache import cache
    from coin.deco_sync import sync_catalog
    if not cache.add('mk-deco-autoseed', 1, 120):   # bir vaqtda faqat bitta sörov yozsin
        return
    try:
        sync_catalog(DecoItem)
        da.invalidate()
    finally:
        cache.delete('mk-deco-autoseed')


def _state(user):
    return {
        'owned': sorted(deco_shop.owned_keys(user)),
        'equipped': deco_shop.equipped_map(user),
        'balance': user.coins,
    }


@api_view(['GET'])
@permission_classes([IsAuthenticated, IsNotBlocked])
def deco_catalog(request):
    user = request.user
    _ensure_catalog()
    items = list(DecoItem.objects.filter(is_active=True))
    by_key = {i.key: i for i in items}
    owned = deco_shop.owned_keys(user)
    owners = dict(UserDeco.objects.values('item_id').annotate(n=Count('id')).values_list('item_id', 'n'))
    now = timezone.now()

    data = []
    for i in items:
        parts = [by_key[k] for k in i.bundle_keys if k in by_key] if i.slot == 'bundle' else None
        row = {
            'key': i.key, 'slot': i.slot, 'name': i.name, 'price': i.price,
            'final_price': deco_shop.price_for(i, user, owned, parts),
            'rarity': i.rarity, 'params': i.params, 'cls': _classes(i),
            'owners': owners.get(i.id, 0),
            'stock': i.stock, 'left': i.left,
            'available_from': i.available_from.isoformat() if i.available_from and i.available_from > now else None,
        }
        if parts is not None:
            row['parts'] = [p.key for p in parts]
            row['parts_total'] = sum(p.price for p in parts)
        data.append(row)

    recent = (UserDeco.objects.filter(via_bundle__isnull=True, acquired_at__gte=now - timedelta(days=14))
              .select_related('user', 'item').order_by('-acquired_at')[:12])
    top = (UserDeco.objects.values('item__key').annotate(n=Count('id')).order_by('-n')[:8])
    today = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return Response({
        **_state(user),
        'items': data,
        'is_premium': bool(getattr(user, 'is_premium', False)),
        'discount_percent': PREMIUM_DISCOUNT_PERCENT,
        'stats': {
            'sold_today': UserDeco.objects.filter(acquired_at__gte=today, via_bundle__isnull=True).count(),
            'owners_total': UserDeco.objects.values('user_id').distinct().count(),
        },
        'top': [r['item__key'] for r in top],
        'recent': [{'name': _short_name(r.user), 'item': r.item.key, 'at': r.acquired_at.isoformat()} for r in recent],
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsNotBlocked])
def deco_buy(request, key):
    try:
        bought, price = deco_shop.buy(request.user, key)
    except deco_shop.DecoError as e:
        code = status.HTTP_404_NOT_FOUND if e.code == 'not_found' else (
            status.HTTP_403_FORBIDDEN if e.code == 'frozen' else status.HTTP_400_BAD_REQUEST)
        return Response({'error': e.message, 'code': e.code, **e.extra}, status=code)
    return Response({**_state(request.user), 'bought': [d.key for d in bought], 'paid': price},
                    status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated, IsNotBlocked])
def deco_equip(request, key):
    try:
        deco_shop.toggle_equip(request.user, key)
    except deco_shop.DecoError as e:
        return Response({'error': e.message, 'code': e.code}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_state(request.user))
