"""🎨 Bezaklar → CSS/JS (sayt böylab va marketda bir xil körinadi).

Umumiy effektlar (animatsiyalar) static/css/market_deco.css da; bu yerda faqat har bir
bezakning öz qiymatlari (ranglar, gradient, emoji) CSS özgaruvçilari sifatida yasaladi.
Zarrachali effektlar (banner, fon, sichqoncha izi) sozlamalari `window.MKDECO` ga beriladi.
"""
import hashlib
import json
import re

from django.core.cache import cache

CACHE_KEY = 'mk-deco-assets-v1'
CACHE_TTL = 300
_SAFE_VAL = re.compile(r'^[#()%.,\-\w\s:/\'"]*$')
_EMOJI_SAFE = re.compile(r'^[^"\\<>{};]*$')


def _v(value):
    """CSS qiymati faqat katalogdan keladi; baribir `}` / `;` / `<` kabi belgilarni rad etamiz."""
    value = str(value or '')
    if not _SAFE_VAL.match(value) or '</' in value:
        return 'transparent'
    return value


def _str(value):
    value = str(value or '')
    return f'"{value}"' if _EMOJI_SAFE.match(value) else '""'


def _rgb(hex_color):
    h = str(hex_color or '').lstrip('#')
    if len(h) == 3:
        h = ''.join(c * 2 for c in h)
    try:
        return f'{int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}'
    except (ValueError, IndexError):
        return '99, 102, 241'


def _bg_css(bg):
    return _v(bg)


def _rule(item):
    k, p, slot = item.key, item.params or {}, item.slot
    sel = f'.mk-k-{k}'
    if slot == 'frame':
        c = (list(p.get('c') or []) + ['#94a3b8'] * 3)[:3]
        top = f';--top:{_str(p["top"])}' if p.get('top') else ''
        return f'{sel}{{--c1:{_v(c[0])};--c2:{_v(c[1])};--c3:{_v(c[2])};--g:{_v(p.get("g"))};--sp:{_v(p.get("sp") or "4s")}{top}}}'
    if slot == 'name' and p.get('g'):
        return f'{sel}{{--g:{_v(p["g"])}}}'
    if slot == 'banner':
        return f'{sel}{{--mkbg:{_bg_css(p.get("bg"))}}}'
    if slot == 'title':
        return f'{sel}{{--tb:{_v(p.get("bg"))};--tf:{_v(p.get("fg") or "#fff")};--tbd:{_v(p.get("bd") or "transparent")}}}'
    if slot == 'chat':
        return (f'{sel}{{--cb:{_v(p.get("bg"))};--cf:{_v(p.get("fg") or "#fff")};'
                f'--cbd:{_v(p.get("bd") or "transparent")}}}')
    if slot == 'theme':
        return (f'{sel}{{--ta:{_v(p.get("a"))};--ta2:{_v(p.get("a2"))};--ta-rgb:{_rgb(p.get("a"))};'
                f'--tbg:{_v(p.get("bg"))};--ts:{_v(p.get("s"))};--tt:{_v(p.get("t"))}}}')
    return ''


def _build():
    from .models import DecoItem

    items = list(DecoItem.objects.all())
    css = '\n'.join(r for r in (_rule(i) for i in items) if r)
    fx, cursor = {}, {}
    for i in items:
        p = i.params or {}
        if i.slot == 'banner' and (p.get('fx') or p.get('a') or p.get('txt')):
            fx[i.key] = {'fx': p.get('fx'), 'a': p.get('a'), 'txt': p.get('txt')}
        elif i.slot == 'bgfx':
            fx[i.key] = {'fx': p}
        elif i.slot == 'cursor':
            cursor[i.key] = p
    js = 'window.MKDECO=' + json.dumps({'fx': fx, 'cursor': cursor}, ensure_ascii=False, separators=(',', ':')) + ';'
    version = hashlib.md5((css + js).encode()).hexdigest()[:10]
    return {'css': '/* 🎨 Bezaklar (coin/deco_assets.py) */\n' + css, 'js': js, 'v': version}


def assets():
    data = cache.get(CACHE_KEY)
    if data is None:
        data = _build()
        cache.set(CACHE_KEY, data, CACHE_TTL)
    return data


def invalidate():
    cache.delete(CACHE_KEY)


# ── Klasslar (sayt böylab ham, marketda ham aynan şular işlatiladi) ──

def frame_classes(frame=None, anim=None):
    cls = []
    if frame is not None:
        p = frame.params or {}
        cls += ['mk-fr', f'mk-k-{frame.key}']
        if p.get('fx'):
            cls.append(f'mk-ff-{p["fx"]}')
        if p.get('top'):
            cls.append('mk-top')
    if anim is not None:
        cls += ['mk-an', f'mk-aa-{(anim.params or {}).get("a", "pulse")}']
    return ' '.join(cls)


def name_classes(item):
    p = item.params or {}
    cls = ['mk-nm', f'mk-na-{p.get("a", "plain")}', f'mk-k-{item.key}']
    if p.get('g'):
        cls.append('mk-g')
    return ' '.join(cls)


def banner_classes(item):
    p = item.params or {}
    cls = ['mk-bn', f'mk-k-{item.key}']
    if p.get('a'):
        cls.append(f'mk-ba-{p["a"]}')
    if p.get('fx') or p.get('a') or p.get('txt'):
        cls.append('mk-bnfx')
    return ' '.join(cls)


def chat_classes(item):
    p = item.params or {}
    cls = ['mk-ch', f'mk-k-{item.key}']
    if p.get('an'):
        cls.append(f'mk-cha-{p["an"]}')
    if p.get('font'):
        cls.append(f'mk-chf-{p["font"]}')
    return ' '.join(cls)


def theme_classes(item):
    p = item.params or {}
    cls = ['mk-th', f'mk-k-{item.key}']
    if p.get('cls'):
        cls.append(f'mk-thc-{p["cls"]}')
    return ' '.join(cls)
