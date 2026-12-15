"""💎 Premium profil bezaklari → CSS klasslari (static/css/premium_deco.css).

Premium faol bölmasa böş klass qaytadi, ya'ni muddat tugaşi bilan bezak
avtomatik yöqoladi (tanlov saqlanadi). Şablon filtrlari ham, reyting API'si
ham şu funksiyalardan foydalanadi.
"""
from django.utils.html import format_html

from .premium_bonus import is_active_premium
from .wallpaper import get_banner

# (maydon, "bezaksiz" qiymati, klass prefiksi)
_DECO = {
    'frame': ('profile_frame', 'none', 'pd-frame pd-frame-'),
    'name': ('name_color', 'default', 'pd-name pd-name-'),
    'banner': ('profile_banner', 'none', 'pd-bnr pd-bnr-'),
}

# Reyting so'rovlarida `.only(...)` ga qöşiladigan maydonlar
DECO_FIELDS = ('is_premium', 'premium_expires_at', 'profile_frame', 'name_color', 'profile_banner',
               'role', 'banner_image', 'banner_style')

BANNER_IMG_CLASS = 'pd-bnr pd-bnr-img'


def equipped(user):
    """Marketdan sotib olingan va kiyilgan bezaklar: {slot: DecoItem}. Foydalanuvçi obyektida keşlanadi."""
    if user is None or not getattr(user, 'pk', None):
        return {}
    cached = getattr(user, '_mk_equipped', None)
    if cached is None:
        from coin.models import UserDeco
        rows = UserDeco.objects.filter(user_id=user.pk, is_equipped=True).select_related('item')
        cached = {r.item.slot: r.item for r in rows}
        try:
            user._mk_equipped = cached
        except AttributeError:
            pass
    return cached


def prefetch_equipped(users):
    """Röyxatlar (reyting, sinfdoşlar) uçun: hammasining kiyilgan bezaklarini bitta sörovda yuklaydi."""
    from coin.models import UserDeco
    users = [u for u in users if getattr(u, 'pk', None)]
    if not users:
        return
    by_user = {u.pk: {} for u in users}
    for r in UserDeco.objects.filter(user_id__in=by_user, is_equipped=True).select_related('item'):
        by_user[r.user_id][r.item.slot] = r.item
    for u in users:
        u._mk_equipped = by_user[u.pk]


def deco_class(user, kind, active=None):
    from coin import deco_assets as da

    eq = equipped(user)
    if kind == 'frame' and ('frame' in eq or 'anim' in eq):
        if 'frame' in eq:
            return da.frame_classes(eq['frame'], eq.get('anim'))
        base = _premium_class(user, kind, active)
        return f"{base} {da.frame_classes(None, eq['anim'])}".strip()
    if kind == 'banner' and get_banner(user):
        return BANNER_IMG_CLASS  # öz rasmi tayyor bannerdan ustun
    if kind == 'name' and 'name' in eq:
        return da.name_classes(eq['name'])
    if kind == 'banner' and 'banner' in eq:
        return da.banner_classes(eq['banner'])
    return _premium_class(user, kind, active)


def _premium_class(user, kind, active=None):
    field, default, prefix = _DECO[kind]
    value = getattr(user, field, default) or default
    if value == default:
        return ''
    if active is None:
        active = is_active_premium(user)
    return f'{prefix}{value}' if active else ''


def deco_classes(user):
    """API uçun: {'frame': ..., 'name': ..., 'banner': ..., 'banner_img': {url, filter, ...} | None}."""
    active = is_active_premium(user)
    classes = {kind: deco_class(user, kind, active) for kind in _DECO}
    classes['banner_img'] = get_banner(user)
    return classes


def badge_html(user):
    item = equipped(user).get('badge')
    if not item:
        return ''
    p = item.params or {}
    return format_html('<span class="mk-bd mk-bda-{}" title="{}" aria-hidden="true">{}</span>',
                       p.get('a', 'bob'), item.name, p.get('e', ''))


def title_html(user):
    item = equipped(user).get('title')
    if not item:
        return ''
    p = item.params or {}
    cls = f"mk-tt mk-k-{item.key}" + (f" mk-tta-{p['an']}" if p.get('an') else '') + (' mk-ttm' if p.get('mono') else '')
    return format_html('<span class="{}">{}</span>', cls, p.get('t', item.name))


def bgfx_layer(user):
    """Profil sahifasida fon effekti (zarrachalar static/js/market_deco.js da çiziladi)."""
    item = equipped(user).get('bgfx')
    if not item:
        return ''
    return format_html('<div class="mk-pagefx" data-k="{}" aria-hidden="true"></div>', item.key)


def theme_class(user):
    from coin import deco_assets as da
    item = equipped(user).get('theme')
    return da.theme_classes(item) if item else ''


def cursor_key(user):
    item = equipped(user).get('cursor')
    return item.key if item else ''


def chat_class(user):
    from coin import deco_assets as da
    item = equipped(user).get('chat')
    return da.chat_classes(item) if item else ''


def banner_layer(user):
    """Banner rasmi qatlami (pd-bnr-img klassli element içiga qöyiladi); rasm bölmasa böş."""
    b = get_banner(user)
    if not b:
        return ''
    return format_html(
        '<span class="pd-bimg" aria-hidden="true" style="--wp-dim:{}"><span style="background-image:url(&quot;{}&quot;);'
        'background-position:{};filter:{};transform:{}"></span></span>',
        b['dim'], b['url'], b['position'], b['filter'], b['transform'],
    )
