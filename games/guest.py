"""Mehmon (loginsiz) öyinçilar: xona havolasi orqali şaxmat/şaşka öynaş.

Qanday işlaydi:
  - Xona oçgan öquvçi havolani ulaşadi: /games/<slug>/r/<KOD>/
  - Havolaga kirgan odam login qilmagan bölsa — faqat ismini söraymiz.
  - Unga mehmon akkaunti (role='guest') ajratiladi: LMS'ga KIRMAYDI (Django login yöq),
    faqat şu öyin uçun launch-token oladi. Token bilan öyin API'sining kiçik qismi işlaydi:
    xonaga qöşiliş, yuriş, durang, çat, taslim. Coin, XP, reyting, bot, tasodifiy raqib — yöq.
  - Bir brauzer = bitta mehmon (sessiyada saqlanadi), qayta kirsa ismi esda qoladi.
"""
import re
import secrets

from django.core.cache import cache

GUEST_ROLE = 'guest'
SESSION_KEY = 'board_guest_id'
NAME_MIN, NAME_MAX = 2, 30
# Bir IP dan soatiga eng köpi bilan şunça yangi mehmon (spamdan himoya)
CREATE_LIMIT, CREATE_WINDOW = 15, 3600
# Mehmon şu öyinlarda qatnaşa oladi
GUEST_GAMES = ('chess', 'checkers')

# Mehmon tokeni bilan çaqirilişi mumkin bölgan API'lar (url_name). Qolganlari — 403.
GUEST_ALLOWED_ENDPOINTS = {
    'external_game_verify',
    'external_game_mp_state', 'external_game_mp_ping', 'external_game_mp_move',
    'external_game_mp_resign', 'external_game_mp_room', 'external_game_mp_draw',
    'external_game_mp_chat', 'external_game_board_spectators',
}


def is_guest(user):
    return getattr(user, 'role', None) == GUEST_ROLE


def game_allows_guests(game):
    from .external_api import _is_chess_game
    if _is_chess_game(game):
        return True
    cfg = game.config or {}
    return cfg.get('engine') in GUEST_GAMES or game.slug in ('shaxmat', 'shashka')


_NAME_OK = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$", re.UNICODE)


def clean_name(raw):
    """Ismni tozalaydi. (ism, xato) qaytaradi."""
    name = re.sub(r'\s+', ' ', str(raw or '')).strip()
    if len(name) < NAME_MIN:
        return None, "Ismingizni kiriting (kamida 2 ta harf)"
    if len(name) > NAME_MAX:
        return None, f"Ism juda uzun (eng köpi {NAME_MAX} ta belgi)"
    if not _NAME_OK.match(name):
        return None, "Ismda faqat harflar bölsin"
    return name, None


def _client_ip(request):
    fwd = (request.META.get('HTTP_X_FORWARDED_FOR') or '').split(',')[0].strip()
    return fwd or request.META.get('REMOTE_ADDR', '')


def session_guest(request):
    """Şu brauzerning mehmon akkaunti (bölsa)."""
    from accounts.models import CustomUser
    gid = request.session.get(SESSION_KEY)
    if not gid:
        return None
    return CustomUser.objects.filter(pk=gid, role=GUEST_ROLE, is_active=True).first()


def get_or_create_guest(request, name):
    """Mehmon akkauntini qaytaradi (yangi yoki şu brauzerniki). (user, xato) qaytaradi."""
    from accounts.models import CustomUser

    user = session_guest(request)
    if user:
        if user.first_name != name:
            user.first_name = name
            user.save(update_fields=['first_name'])
        return user, None

    key = 'board-guest-create:' + _client_ip(request)
    count = cache.get(key, 0)
    if count >= CREATE_LIMIT:
        return None, "Juda köp urinish. Birozdan keyin qayta urinib köring."
    cache.set(key, count + 1, CREATE_WINDOW)

    for _ in range(5):
        tag = secrets.token_hex(5)
        if CustomUser.objects.filter(username='guest_' + tag).exists():
            continue
        user = CustomUser(
            username='guest_' + tag,
            first_name=name,
            last_name='',
            phone='guest-' + tag,            # phone unique — mehmonlarda soxta, lekin takrorlanmas
            role=GUEST_ROLE,
            is_active=True,
            is_profile_completed=True,
            # Öquvçilarning 5 xonali ID'lari soni cheklangan — mehmonlar ularni egallamasin
            student_id=-(secrets.randbelow(2_000_000_000) + 1),
        )
        user.set_unusable_password()          # parol bilan kiriş imkonsiz
        try:
            user.save()
        except Exception:
            continue
        request.session[SESSION_KEY] = user.pk
        return user, None
    return None, "Mehmon akkaunti yaratilmadi. Qayta urinib köring."
