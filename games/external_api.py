"""
External Game Integration API
==============================

LMS bilan taşqi (3rd-party) öyinlar örtasidagi integratsiya uçun:
  1. SSO (Single Sign-On): LMS HMAC-imzolangan launch token yaratadi va
     foydalanuvçini taşqi öyin URL'iga yönaltiradi.
  2. Verify: Taşqi öyin token böyiça foydalanuvçi ma'lumotlarini oladi.
  3. Result: Taşqi öyin tugaganda natijani LMS'ga yuboradi
     (GameAttempt sifatida saqlanadi).

Token formati:
    base64url(payload).base64url(hmac_sha256(payload, secret))
"""
import json
import logging
import time
import hmac
import hashlib
import base64

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import Game, GameAttempt, BoardMatch
from .board_live import (
    CHAT_PHRASES, TIME_CONTROLS, after_move_clock, append_move, charge_clock, chat_payload,
    check_flag, clock_payload, finish_match, moves_slice, normalize_time_control, refund_waiting,
    setup_clock, timeout_winner,
)

logger = logging.getLogger(__name__)


# Launch token amal qiliş vaqti (sekund).
# MUHIM: multiplayer öyin (va uni sinxronlab turuvçi 2 soniyalik polling) 30
# daqiqadan uzoq davom etişi mumkin. Token muddati öyin davomida tugasa, barça
# mp/state va mp/move sörovlari 403 qaytaradi — natijada taxta "Raqib yurmoqda"da
# qotib qoladi (client 403 ni jimgina e'tiborsiz qoldiradi). Şu sabab TTL öyin
# seansidan ança uzun qilib belgilangan.
LAUNCH_TOKEN_TTL = 60 * 60 * 12  # 12 soat

# Replay attack himoyasi uçun used nonce cache prefiksi
NONCE_CACHE_PREFIX = 'ext_game_used_nonce:'

# Coin tikib öynalganda ğoliblikdan uşlab qolinadigan xizmat haqi (foizda).
# Har bir öyin uçun config.service_fee_percent orqali özgartirilişi mumkin.
SERVICE_FEE_PERCENT = 15

# Multiplayer matchda harakatsizlik çegarasi (daqiqa). Şu vaqtdan ortiq
# heç qanday yuriş bölmasa, match "zombie" hisoblanadi va avtomatik
# yakunlanadi — aks holda u "active" bölib qolib, jonli öyinlar
# röyxatida abadiy körinib turadi (aslida tugagan bölsa ham).
MP_INACTIVITY_MINUTES = 5
# Bot bilan öyin (tomoşa/tarix yozuvi) — öyinçi uzoq öylaşi mumkin, şuning uçun uzunroq.
AI_INACTIVITY_MINUTES = 15

# Bot (AI)ni yutganda beriladigan standart coin mukofoti (Game.config.ai_coin_rewards
# bilan özgartiriladi). Faqat şaxmatda, har bir daraja uçun kuniga 1 marta.
DEFAULT_AI_COIN_REWARDS = {'easy': 5000, 'medium': 7500, 'hard': 10000}

# AI'ni yutganda coin uçun minimal partiya uzunligi (yarim-yurişlar). Haqiqiy AI
# (eng past darajada ham 4 yarim-yuriş çuqurlikda hisoblaydi) bundan tez mat bölmaydi;
# config.min_coin_plies orqali özgartiriladi.
MIN_AI_COIN_PLIES = 30

# Eski (migratsiya qilinmagan) config qiymatlari — bular uçrasa yangi standart işlatiladi
_LEGACY_AI_COIN_REWARDS = (
    {'easy': 25, 'medium': 35, 'hard': 50},
    {'easy': 5000, 'medium': 8000, 'hard': 10000},
)


def _ai_coin_rewards(cfg):
    """Bot uçun coin mukofotlari. Config'da eski qiymat qolgan bölsa (migrate qilinmagan baza) —
    standart (5000 / 7500 / 10000) qaytariladi; admin özi qöygan boşqa qiymatlar hurmat qilinadi."""
    rewards = cfg.get('ai_coin_rewards')
    if not isinstance(rewards, dict) or not rewards or rewards in _LEGACY_AI_COIN_REWARDS:
        return dict(DEFAULT_AI_COIN_REWARDS)
    return rewards


AI_LEVEL_NAMES = {'easy': 'Havaskor', 'medium': 'Usta', 'hard': 'Grossmeyster'}


def _ai_coin_marker(difficulty):
    """GameAttempt.typed_text içida "şu daraja uçun coin berilgan" belgisi."""
    return json.dumps({'ai_coin': difficulty}, ensure_ascii=False)[1:-1]


def _get_secret(game: Game) -> bytes:
    """Öyin uçun HMAC kalit. Game.config'da 'secret' bölsa undan, aks holda
    settings.SECRET_KEY işlatiladi."""
    cfg = game.config or {}
    secret = cfg.get('secret') or settings.SECRET_KEY
    return str(secret).encode('utf-8')


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')


def _b64decode(s: str) -> bytes:
    pad = '=' * (-len(s) % 4)
    return base64.urlsafe_b64decode(s + pad)


def issue_launch_token(user, game: Game) -> str:
    """Foydalanuvçi uçun taşqi öyinga kiriş tokeni yaratadi."""
    now = int(time.time())
    nonce = hashlib.sha256(f'{user.pk}-{game.pk}-{now}-{settings.SECRET_KEY}'.encode()).hexdigest()[:16]

    # full_name xususiyat (property), profession FK
    try:
        full_name = user.full_name or user.username
    except Exception:
        full_name = user.username
    try:
        group_name = user.profession.name if getattr(user, 'profession', None) else ''
    except Exception:
        group_name = ''

    payload = {
        'uid': user.pk,
        'usr': user.username,
        'name': full_name,
        'grp': group_name,
        'role': getattr(user, 'role', 'student'),
        'game': game.slug,
        'iat': now,
        'exp': now + LAUNCH_TOKEN_TTL,
        'nonce': nonce,
    }
    payload_bytes = json.dumps(payload, separators=(',', ':')).encode('utf-8')
    payload_b64 = _b64encode(payload_bytes)

    sig = hmac.new(_get_secret(game), payload_b64.encode('ascii'), hashlib.sha256).digest()
    sig_b64 = _b64encode(sig)

    return f'{payload_b64}.{sig_b64}'


def verify_launch_token(token: str, game: Game) -> dict | None:
    """Token töğriligini tekşiradi. Töğri bölsa payload dict qaytaradi."""
    try:
        payload_b64, sig_b64 = token.split('.', 1)
    except ValueError:
        return None

    expected_sig = hmac.new(_get_secret(game), payload_b64.encode('ascii'), hashlib.sha256).digest()
    try:
        given_sig = _b64decode(sig_b64)
    except Exception:
        return None

    if not hmac.compare_digest(expected_sig, given_sig):
        return None

    try:
        payload = json.loads(_b64decode(payload_b64).decode('utf-8'))
    except Exception:
        return None

    if payload.get('game') != game.slug:
        return None
    if int(payload.get('exp', 0)) < int(time.time()):
        return None

    return payload


def _cors_headers(response, request):
    """CORS sarlavhalarini qöşadi (taşqi domendan sörovlar uçun)."""
    origin = request.META.get('HTTP_ORIGIN', '*')
    response['Access-Control-Allow-Origin'] = origin
    response['Access-Control-Allow-Methods'] = 'POST, OPTIONS'
    response['Access-Control-Allow-Headers'] = 'Content-Type, Authorization'
    response['Access-Control-Max-Age'] = '86400'
    return response


# ============== API ENDPOINTS ==============

@csrf_exempt
def verify(request):
    """
    POST /api/v1/games/external/verify/
    Body (JSON):
        {"token": "<launch_token>", "game": "<slug>"}
    Response:
        {"ok": true, "user": {"id":..., "username":..., "name":..., "group":...},
         "game": {"slug":..., "title":...}, "exp": <unix_ts>}
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    token = data.get('token', '')
    slug = data.get('game', '')
    if not token or not slug:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'token va game majburiy'}, status=400), request)

    try:
        game = Game.objects.get(slug=slug, game_type='external', is_active=True)
    except Game.DoesNotExist:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Öyin topilmadi"}, status=404), request)

    payload = verify_launch_token(token, game)
    if not payload:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Yaroqsiz yoki muddati ötgan token"}, status=403), request)

    # Foydalanuvçining joriy coin balansi (wager UI uçun)
    user_coins = 0
    user_ax = False
    _role = None
    try:
        from accounts.models import CustomUser
        user_coins, _role, _su = CustomUser.objects.values_list(
            'coins', 'role', 'is_superuser').get(pk=payload['uid'])
        # Faqat admin: şaxmatda coinsiz rejimlar uçun yordamçi (klient tomonda yaşirin)
        user_ax = bool(_role == 'admin' or _su)
    except Exception:
        user_coins = 0

    # Musobaqa (ixtiyoriy) — urinişlar holatini qaytaramiz, şunda klient
    # urinişlar tugagan bölsa öyinni boşlamaydi.
    competition_info = None
    comp_id = data.get('competition_id')
    if comp_id:
        try:
            from .models import Competition
            from accounts.models import CustomUser
            comp = Competition.objects.filter(pk=int(comp_id), game=game).first()
            user = CustomUser.objects.filter(pk=payload['uid']).first()
            if comp and user:
                used = comp.user_attempts_count(user)
                competition_info = {
                    'id': comp.id,
                    'title': comp.title,
                    'status': comp.status,
                    'can_play': comp.can_user_play(user),
                    'attempts_used': used,
                    'attempts_left': max(0, comp.max_attempts - used),
                    'max_attempts': comp.max_attempts,
                    'allow_retry': comp.allow_retry,
                }
        except (TypeError, ValueError):
            competition_info = None

    cfg = game.config or {}
    # Bugun qaysi darajalar uçun AI coin allaqaçon olingan (menyudagi xabar uçun)
    ai_coin_today = []
    if _is_chess_game(game):
        from django.utils import timezone
        texts = GameAttempt.objects.filter(
            user_id=payload['uid'], game=game, created_at__date=timezone.localdate(),
            typed_text__contains='"ai_coin": "').values_list('typed_text', flat=True)
        ai_coin_today = [lvl for lvl in DEFAULT_AI_COIN_REWARDS
                         if any(_ai_coin_marker(lvl) in t for t in texts)]
    return _cors_headers(JsonResponse({
        'ok': True,
        'user': {
            'id': payload['uid'],
            'username': payload['usr'],
            'name': payload.get('name', ''),
            'group': payload.get('grp', ''),
            'coins': user_coins,
            **({'ax': 1} if user_ax and _is_chess_game(game) else {}),
            **({'guest': 1} if _role == 'guest' else {}),
        },
        'game': {
            'slug': game.slug,
            'title': game.title,
            'min_wager': int(cfg.get('min_wager', 5)),
            'max_wager': int(cfg.get('max_wager', 5000)),
            'ai_coin_rewards': _ai_coin_rewards(cfg),
            'ai_coin_once_per_day': True,       # har bir daraja uçun kuniga 1 marta
            'ai_coin_today': ai_coin_today,
            'time_controls': [list(tc) for tc in TIME_CONTROLS],
            'chat_phrases': CHAT_PHRASES,
            'service_fee_percent': int(cfg.get('service_fee_percent', SERVICE_FEE_PERCENT)),
            # Coin (tikiliş / AI mukofoti) faqat şaxmatda yoqilgan
            'coin_enabled': _is_chess_game(game),
        },
        'competition': competition_info,
        'exp': payload['exp'],
    }), request)


@csrf_exempt
def submit_result(request):
    """
    POST /api/v1/games/external/result/
    Body (JSON):
        {
          "token": "<launch_token>",
          "game": "<slug>",
          "result": "win"|"lose"|"draw",
          "score": <number>,
          "time_spent": <seconds>,
          "meta": {... ixtiyoriy ...}
        }
    Response: {"ok": true, "attempt_id": ...}
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    token = data.get('token', '')
    slug = data.get('game', '')
    if not token or not slug:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'token va game majburiy'}, status=400), request)

    try:
        game = Game.objects.get(slug=slug, game_type='external', is_active=True)
    except Game.DoesNotExist:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Öyin topilmadi"}, status=404), request)

    payload = verify_launch_token(token, game)
    if not payload:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Yaroqsiz yoki muddati ötgan token"}, status=403), request)
    from .guest import GUEST_ROLE
    if payload.get('role') == GUEST_ROLE:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Mehmon natijalari saqlanmaydi", 'guest': True}, status=403), request)

    # Replay attack himoyasi: bitta nonce uçun faqat bitta natija.
    # Bitta sahifada (bitta token bilan) bir neçta bot partiyasi öynaladi — har bir
    # partiyaning öz server yozuvi (BoardMatch) bor, şuning uçun kalit "token + match".
    nonce = payload.get('nonce', '')
    _meta0 = data.get('meta') if isinstance(data.get('meta'), dict) else {}
    if nonce and _meta0.get('mode') == 'ai':
        _own_match = _user_ai_match(_meta0.get('match_id'), payload.get('uid'), game)
        if _own_match is not None:
            nonce = f'{nonce}:m{_own_match.pk}'
    cache_key = f'{NONCE_CACHE_PREFIX}{nonce}'
    if cache.get(cache_key):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Bu sessiya natijasi allaqaçon yuborilgan"}, status=409), request)

    # Foydalanuvçini topiş
    from accounts.models import CustomUser
    try:
        user = CustomUser.objects.get(pk=payload['uid'])
    except CustomUser.DoesNotExist:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Foydalanuvçi topilmadi"}, status=404), request)

    # Öçirilgan akkaunt token muddati tugaguniça natija yozişda davom
    # eta olmasin — token allaqaçon berilgan bölsa ham.
    if not user.is_active:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Akkaunt faol emas"}, status=403), request)

    # Natija validatsiyasi
    result = str(data.get('result', '')).lower()
    if result not in ('win', 'lose', 'draw'):
        return _cors_headers(JsonResponse({'ok': False, 'error': "result win|lose|draw bölişi kerak"}, status=400), request)

    try:
        score = float(data.get('score', 0))
        time_spent = float(data.get('time_spent', 0))
    except (TypeError, ValueError):
        return _cors_headers(JsonResponse({'ok': False, 'error': "score/time_spent raqam bölişi kerak"}, status=400), request)

    # Server tomonidan yana bir bor sanity check + çegaralaş
    cfg = game.config or {}
    max_score = float(cfg.get('max_score', 1000))
    min_time = float(cfg.get('min_time_seconds', 5))
    if score < 0:
        score = 0
    if score > max_score:
        score = max_score
    if time_spent < min_time:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Öyin juda tez tugadi (anti-cheat)"}, status=403), request)

    # Metadata (move history va boşqalar) — typed_text maydoniga JSON sifatida
    meta = data.get('meta') if isinstance(data.get('meta'), dict) else {}

    # 🛡 ANTI-CHEAT (şaxmat/şaşka): "yutdim" degan xabarga işonilmaydi. Mijoz butun partiyani
    # (yurişlar tarixini) yuboradi; server uni boşidan qayta öynaydi — har bir yuriş qonuniy
    # bölişi va partiya haqiqatan AI (qora) mati / donalari tugaşi bilan tugagan bölişi şart.
    board_kind = {'chess': 'chess', 'checkers': 'checkers'}.get(str(cfg.get('engine', '')).lower())
    ai_coin_block = ''   # böş bölmasa — natija saqlanadi, lekin coin berilmaydi
    ai_match = None      # bot öyini yozuvi (BoardMatch mode='ai'), bölsa
    bot_flagged = False  # server soatiga köra botning vaqti tugagan
    if board_kind:
        server_elapsed = time.time() - int(payload.get('iat') or 0)
        if server_elapsed < min_time:
            return _cors_headers(JsonResponse({'ok': False, 'error': "Öyin juda tez tugadi (anti-cheat)"}, status=403), request)
        time_spent = min(time_spent, server_elapsed)   # mijoz vaqtini öziniki bilan çeklaymiz
        history = meta.pop('history', None)
        # ⏱ 1 daqiqadan tez ğalaba — bot/skript belgisi: qabul qilinmaydi
        if result == 'win' and time_spent < min_win_seconds(game):
            logger.warning('submit_result: %.0fs da ğalaba rad etildi (user=%s game=%s)',
                           time_spent, payload.get('uid'), game.slug)
            return _cors_headers(JsonResponse({'ok': False, 'illegal': True, 'error': illegal_fast_win_message(game)},
                                              status=403), request)
        # Öyinçi qaysi rang bilan öynagan (bot qarşi tomonda). Eski mijozlar — doim oq.
        player_color = 'black' if str(meta.get('color', '')).lower() == 'black' else 'white'
        meta['color'] = player_color
        ai_match = _user_ai_match(meta.get('match_id'), payload.get('uid'), game) if meta.get('mode') == 'ai' else None
        if ai_match is not None:
            meta['match_id'] = ai_match.pk
            if ai_match.human_player and ai_match.player_role(ai_match.human_player) != player_color:
                return _cors_headers(JsonResponse({
                    'ok': False, 'error': "Natija tasdiqlanmadi: rang mos kelmadi.",
                }, status=403), request)
            # ⏱ Server soatiga köra vaqti tugagan öyinçi "yutdim" deya olmaydi.
            # Botning vaqti tugagan bölsa — ğalaba (yoki material yetmasa durang) qabul qilinadi.
            check_flag(ai_match)
            if ai_match.end_reason == 'timeout' and result in ('win', 'draw'):
                expected_tw = player_color if result == 'win' else 'draw'
                if ai_match.winner != expected_tw:
                    return _cors_headers(JsonResponse({
                        'ok': False, 'error': "Vaqtingiz tugagan — natija mağlubiyat sifatida hisoblanadi.",
                    }, status=403), request)
                bot_flagged = True
        else:
            meta.pop('match_id', None)
        if result in ('win', 'draw'):
            from .board_rules import replay_checkers, replay_chess
            replay = (replay_chess(history, _initial_chess_board()) if board_kind == 'chess'
                      else replay_checkers(history, _initial_shashka_board()))
            expected = player_color if result == 'win' else 'draw'
            draw_agreed = (result == 'draw' and bool(meta.get('draw_agreed')) and board_kind == 'chess'
                           and replay is not None and replay[0] is None)
            if draw_agreed:
                # 🤝 Bot bilan kelişilgan durang: partiya qonuniy, yetarlica uzun va material teng bölişi şart
                from .board_rules import chess_material_balance
                balance = chess_material_balance(history, _initial_chess_board())
                if replay[1] < 20 or balance is None or abs(balance) > 200:
                    return _cors_headers(JsonResponse({
                        'ok': False, 'error': "Durang tasdiqlanmadi: pozitsiya teng emas yoki partiya juda qisqa.",
                    }, status=403), request)
            elif bot_flagged:
                # Bot vaqti tugadi: partiya qonuniy bölişi kifoya (mat şart emas).
                # Bot yurişlarini mijoz hisoblaydi — bunday ğalabaga coin berilmaydi.
                if not replay or replay[0] is not None:
                    return _cors_headers(JsonResponse({
                        'ok': False, 'error': "Natija tasdiqlanmadi: partiya serverda qayta tekşirildi va mos kelmadi.",
                    }, status=403), request)
                if result == 'win':
                    ai_coin_block = "Bot vaqti tugadi — ğalaba yozildi, lekin coin berilmaydi"
            elif not replay or replay[0] != expected:
                logger.warning('submit_result: tasdiqlanmagan %s natija rad etildi (user=%s game=%s)',
                               result, payload.get('uid'), game.slug)
                return _cors_headers(JsonResponse({
                    'ok': False, 'error': "Natija tasdiqlanmadi: partiya serverda qayta tekşirildi va mos kelmadi.",
                }, status=403), request)
            meta['plies'] = replay[1]
            # 🛡 AI yurişlarini ham mijoz yuboradi — coin berişdan oldin partiya
            # haqiqiy AI'ga qarşi öynalganga öxşaşini tekşiramiz (DB qulfidan taşqarida).
            if board_kind == 'chess' and result == 'win' and meta.get('mode') == 'ai':
                from .board_rules import chess_ai_blunder_ply
                min_plies = int(cfg.get('min_coin_plies', MIN_AI_COIN_PLIES))
                if replay[1] < min_plies:
                    ai_coin_block = f"Partiya juda qisqa ({replay[1]} yarim-yuriş) — coin berilmadi"
                else:
                    ai_color = 'black' if player_color == 'white' else 'white'
                    blunder = chess_ai_blunder_ply(history, _initial_chess_board(), ai_color)
                    if blunder is not None:
                        ai_coin_block = "Partiya AI öyiniga mos kelmadi — coin berilmadi"
                        logger.warning('submit_result: AI yurişi soxta (ply=%s user=%s game=%s) — coin berilmadi',
                                       blunder, payload.get('uid'), game.slug)

    # Musobaqa (ixtiyoriy)
    competition = None
    comp_id = meta.get('competition_id') or data.get('competition_id')
    if comp_id:
        try:
            from .models import Competition
            competition = Competition.objects.filter(pk=int(comp_id), game=game).first()
        except (TypeError, ValueError):
            competition = None

    # Musobaqada urinişlar tugagan bölsa — natijani musobaqaga biriktirmaymiz
    # (uriniş hisoblanmasligi uçun va max_attempts çeklovini çetlab ötmaslik uçun)
    if competition and not competition.can_user_play(user):
        used = competition.user_attempts_count(user)
        return _cors_headers(JsonResponse({
            'ok': False,
            'error': f"Musobaqada urinişlar tugadi ({used}/{competition.max_attempts}). Natija saqlanmadi.",
            'attempts_used': used,
            'attempts_left': 0,
            'max_attempts': competition.max_attempts,
            'can_play': False,
        }, status=403), request)

    # 🛡 Replay/race himoyasi (DB darajasida). LocMem kesh har bir worker'da alohida,
    # va cache tekşiruvi bilan yoziş orasida oyna bor edi — bitta tokenni parallel
    # köp marta yuborib har biriga coin olinardi. SQLite 'IMMEDIATE' rejimida
    # atomic() yoziş qulfini darhol oladi, şuning uçun "nonce bormi?" tekşiruvi,
    # coin berilişi va GameAttempt yozilişi barça processlar orasida ketma-ket bajariladi.
    nonce_marker = json.dumps({'nonce': nonce})[1:-1]   # '"nonce": "<hex>"'
    with transaction.atomic():
        if nonce and GameAttempt.objects.filter(
                user=user, game=game, typed_text__contains=nonce_marker).exists():
            return _cors_headers(JsonResponse(
                {'ok': False, 'error': "Bu sessiya natijasi allaqaçon yuborilgan"}, status=409), request)

        # ===== AI bilan öynalganda ğalaba uçun COIN MUKOFOTI =====
        coins_awarded = 0
        coin_reason = ''
        engine = str(cfg.get('engine', '')).lower()

        # Faqat şaxmat (chess) AI ğalabasi uçun coin beriladi — boşqa barça
        # öyinlarda (şaşka va h.k.) coin umuman berilmaydi.
        if result == 'win' and meta.get('mode') == 'ai' and engine == 'chess':
            difficulty = str(meta.get('difficulty', 'medium')).lower()
            rewards = _ai_coin_rewards(cfg)
            coins_awarded = int(rewards.get(difficulty, DEFAULT_AI_COIN_REWARDS.get(difficulty, 0)) or 0)

            # Bloklangan (tölov qarzi bor) öquvçi öyin öynay oladi, lekin
            # coin işlab olmasin — coin marketda pul örnida işlatiladi.
            if getattr(user, 'is_blocked', False):
                coins_awarded = 0
                coin_reason = "Akkaunt bloklangan — coin berilmadi"
            elif ai_coin_block:
                coins_awarded = 0
                coin_reason = ai_coin_block

            # Har bir daraja (Havaskor / Usta / Grossmeyster) uçun kuniga faqat 1 marta
            if difficulty not in DEFAULT_AI_COIN_REWARDS:
                coins_awarded = 0
            if coins_awarded > 0:
                from django.utils import timezone
                if GameAttempt.objects.filter(
                        user=user, game=game, created_at__date=timezone.localdate(),
                        typed_text__contains=_ai_coin_marker(difficulty)).exists():
                    coins_awarded = 0
                    level_name = AI_LEVEL_NAMES.get(difficulty, difficulty)
                    coin_reason = f"Bugun {level_name} uçun coin allaqaçon olingan — ertaga yana yutsangiz beriladi"

            if coins_awarded > 0:
                coin_reason = f"{game.title} ({difficulty}) ğolibi"
                user.add_coins(coins_awarded, coin_reason)

        from accounts.security import get_client_ip

        meta_payload = {
            'nonce': nonce,   # birinçi kalit — typed_text 4000 belgiga kesilganda ham saqlanadi
            # ikkinçi kalit — kunlik coin cheklovi uçun (meta'dan oldin: kesilib ketmaydi)
            'ai_coin': (difficulty if coins_awarded > 0 else ''),
            'result': result,
            'meta': meta,
            'source': 'external',
            'coins_awarded': coins_awarded,
            'remote_ip': get_client_ip(request) or '',
        }

        attempt = GameAttempt.objects.create(
            user=user,
            game=game,
            competition=competition,
            prompt=None,
            typed_text=json.dumps(meta_payload, ensure_ascii=False)[:4000],
            time_spent=round(time_spent, 2),
            wpm=0,
            accuracy=100.0 if result == 'win' else (50.0 if result == 'draw' else 0.0),
            score=round(score, 2),
        )

    # Bot öyini yozuvini (tomoşa/tarix uçun) natija bilan yopamiz
    if board_kind and ai_match is not None and ai_match.status == 'active':
        ai_role = ai_match.ai_role
        final = {'win': player_color, 'lose': ai_role, 'draw': 'draw'}[result]
        reason = ai_match.end_reason or str(meta.get('end_reason') or '')
        if reason not in dict(BoardMatch.END_REASON_CHOICES):
            reason = 'resign' if result == 'lose' else ''
        finish_match(ai_match, final, reason)

    # Nonce'ni "işlatilgan" deb belgilaş
    ttl = max(60, int(payload.get('exp', 0)) - int(time.time()) + 60)
    cache.set(cache_key, 1, ttl)

    resp = {
        'ok': True,
        'attempt_id': attempt.id,
        'coins_awarded': coins_awarded,
        'coin_reason': coin_reason,
        'message': "Natija saqlandi",
    }
    if competition:
        used = competition.user_attempts_count(user)
        resp.update({
            'attempts_used': used,
            'attempts_left': max(0, competition.max_attempts - used),
            'max_attempts': competition.max_attempts,
            'can_play': competition.can_user_play(user),
        })
    return _cors_headers(JsonResponse(resp), request)


# ============== MULTIPLAYER (Şaşka) ENDPOINTS ==============

def _initial_shashka_board():
    """8x8 şaşka dastlabki holati. None — böş, dict — donaça."""
    board = [[None] * 8 for _ in range(8)]
    for r in range(3):
        for c in range(8):
            if (r + c) % 2 == 1:
                board[r][c] = {'color': 'black', 'king': False}
    for r in range(5, 8):
        for c in range(8):
            if (r + c) % 2 == 1:
                board[r][c] = {'color': 'white', 'king': False}
    return board


def _initial_chess_board():
    """8x8 şaxmat dastlabki holati. type: 'p'/'r'/'n'/'b'/'q'/'k'."""
    back = ['r', 'n', 'b', 'q', 'k', 'b', 'n', 'r']
    board = [[None] * 8 for _ in range(8)]
    for c in range(8):
        board[0][c] = {'color': 'black', 'type': back[c], 'moved': False}
        board[1][c] = {'color': 'black', 'type': 'p', 'moved': False}
        board[6][c] = {'color': 'white', 'type': 'p', 'moved': False}
        board[7][c] = {'color': 'white', 'type': back[c], 'moved': False}
    return board


def _initial_board_for(game):
    """Game.config.engine ga qarab dastlabki taxta holatini qaytaradi."""
    engine = ((game.config or {}).get('engine') or game.slug).lower()
    if engine == 'xo' or game.slug == 'xo':
        return _initial_xo_board(3)
    if 'chess' in engine or 'shaxmat' in engine:
        return _initial_chess_board()
    return _initial_shashka_board()


def _is_xo_game(game):
    engine = ((game.config or {}).get('engine') or game.slug).lower()
    return engine == 'xo' or game.slug == 'xo'


def _is_chess_game(game):
    """Faqat şaxmat (chess) öyini coin tikilişiga ruxsat etiladi."""
    engine = ((game.config or {}).get('engine') or game.slug).lower()
    return 'chess' in engine or 'shaxmat' in engine


def _normalize_xo_size(value):
    try:
        size = int(value)
    except (TypeError, ValueError):
        size = 3
    return min(max(size, 3), 5)


def _xo_win_length(size):
    return 3 if size == 3 else 4


def _initial_xo_board(size):
    return [''] * (size * size)


def _xo_match_size(match):
    board = match.board_state or []
    if isinstance(board, list):
        root = int(len(board) ** 0.5)
        if root * root == len(board):
            return _normalize_xo_size(root)
    return _normalize_xo_size((match.last_move or {}).get('board_size'))


def _xo_check_winner(board, size):
    win_len = _xo_win_length(size)
    directions = ((0, 1), (1, 0), (1, 1), (1, -1))
    for r in range(size):
        for c in range(size):
            sym = board[r * size + c]
            if not sym:
                continue
            for dr, dc in directions:
                line = []
                for step in range(win_len):
                    nr = r + dr * step
                    nc = c + dc * step
                    if not (0 <= nr < size and 0 <= nc < size):
                        break
                    idx = nr * size + nc
                    if board[idx] != sym:
                        break
                    line.append(idx)
                if len(line) == win_len:
                    return 'white' if sym == 'X' else 'black'
    if all(board):
        return 'draw'
    return None


def _count_pieces(board):
    """Şaşka uçun oq/qora dona sonlari (chess uçun ham foydali)."""
    w = b = 0
    for row in board:
        for cell in row:
            if cell:
                if cell['color'] == 'white':
                    w += 1
                else:
                    b += 1
    return w, b


def _mp_resolve_user_and_game(request, data):
    """Token va öyindan user/game ni topib qaytaradi yoki xato dict."""
    token = (data.get('token') or '').strip()
    slug = (data.get('game') or '').strip()
    if not token or not slug:
        return None, None, _cors_headers(JsonResponse({'ok': False, 'error': 'token va game majburiy'}, status=400), request)
    try:
        game = Game.objects.get(slug=slug, game_type='external', is_active=True)
    except Game.DoesNotExist:
        return None, None, _cors_headers(JsonResponse({'ok': False, 'error': "Öyin topilmadi"}, status=404), request)
    payload = verify_launch_token(token, game)
    if not payload:
        return None, None, _cors_headers(JsonResponse({'ok': False, 'error': "Yaroqsiz token"}, status=403), request)
    from accounts.models import CustomUser
    try:
        user = CustomUser.objects.get(pk=payload['uid'])
    except CustomUser.DoesNotExist:
        return None, None, _cors_headers(JsonResponse({'ok': False, 'error': "Foydalanuvçi topilmadi"}, status=404), request)
    from .guest import GUEST_ALLOWED_ENDPOINTS, is_guest
    if is_guest(user):
        url_name = getattr(getattr(request, 'resolver_match', None), 'url_name', '') or ''
        if url_name not in GUEST_ALLOWED_ENDPOINTS:
            return None, None, _cors_headers(JsonResponse(
                {'ok': False, 'error': "Mehmonlar uçun bu imkoniyat yöq. Ro'yxatdan öting.", 'guest': True},
                status=403), request)
    return user, game, None


DEFAULT_MIN_WIN_SECONDS = 60


def min_win_seconds(game):
    """Şaxmat/şaşkada eng qisqa ruxsat etilgan ğalaba vaqti (Game.config.min_win_seconds, standart 60s)."""
    try:
        return max(0, int((game.config or {}).get('min_win_seconds', DEFAULT_MIN_WIN_SECONDS)))
    except (TypeError, ValueError):
        return DEFAULT_MIN_WIN_SECONDS


def illegal_fast_win_message(game):
    return (f"Siz noqonuniy öynadingiz: {min_win_seconds(game)} soniyadan "
            f"({min_win_seconds(game) // 60 or 1} daqiqadan) kam vaqtda ğalaba qayd etib bölmaydi. Natija hisoblanmadi.")


def _user_ai_match(match_id, user_id, game):
    """Foydalanuvçining şu öyindagi bot matchi (mode='ai') yoki None."""
    try:
        match_id = int(match_id)
    except (TypeError, ValueError):
        return None
    from django.db.models import Q
    return BoardMatch.objects.filter(pk=match_id, game=game, mode='ai').filter(
        Q(white_player_id=user_id) | Q(black_player_id=user_id)).first()


def _player_json(user):
    if user is None:
        return None
    from .guest import is_guest
    if is_guest(user):
        return {'id': user.pk, 'username': 'mehmon', 'name': user.first_name or 'Mehmon', 'guest': True}
    return {'id': user.pk, 'username': user.username, 'name': user.full_name or user.username}


def _serialize_match(match: BoardMatch, viewer_role: str | None = None, moves_from=None):
    """Match ma'lumotini JSON şakliga aylantiradi.

    moves_from: berilsa — yurişlar tarixining şu indeksdan keyingi qismi qaytariladi
    (polling'da faqat yangi yurişlar keladi).
    """
    board_size = _xo_match_size(match) if _is_xo_game(match.game) else None
    data = _serialize_match_base(match, viewer_role, board_size)
    data.update({
        'ai_level': match.ai_level or None,
        'ai_role': match.ai_role,
        'time_control': [match.time_base, match.time_increment] if match.time_base else None,
        'clock': clock_payload(match),
        'draw_offer_by': match.draw_offer_by or None,
        'end_reason': match.end_reason or None,
        'chat': chat_payload(match),
        'chat_count': len(match.chat or []),
        'moves_total': len(match.moves or []),
        'invited': _player_json(match.invited_user) if match.invited_user_id else None,
        'color_flexible': match.color_flexible,
    })
    if moves_from is not None:
        data['moves_from'] = max(0, int(moves_from or 0))
        data['moves'] = moves_slice(match, moves_from)
    return data


def _serialize_match_base(match, viewer_role, board_size):
    return {
        'id': match.id,
        'status': match.status,
        'current_turn': match.current_turn,
        'winner': match.winner,
        'move_count': match.move_count,
        'board': match.board_state or _initial_board_for(match.game),
        'last_move': match.last_move or None,
        'mode': match.mode,
        'wager_coins': match.wager_coins,
        'white_player': _player_json(match.white_player) if match.white_player_id else None,
        'black_player': _player_json(match.black_player) if match.black_player_id else None,
        'your_role': viewer_role,
        'room_code': match.room_code or None,
        'board_size': board_size,
        'win_length': _xo_win_length(board_size) if board_size else None,
        'started_at': match.started_at.isoformat() if match.started_at else None,
        'ended_at': match.ended_at.isoformat() if match.ended_at else None,
        # ⏱ Juda tez ğalaba bekor qilingan bölsa — sabab (ikkala öyinçiga körsatiladi)
        'annulled': (match.last_move or {}).get('_annulled') if isinstance(match.last_move, dict) else None,
    }


def expire_stale_match(match: 'BoardMatch') -> bool:
    """Agar match 'active' bölsa va MP_INACTIVITY_MINUTES'dan ortiq vaqt
    davomida heç qanday harakat bölmasa — uni avtomatik "durang" bilan
    yakunlaydi (coinlar bölsa qaytariladi, GameAttempt yoziladi).

    Bu funksiya çaqirilmasa, ikkala öyinçi ham sahifani yopib ketganda
    match doim "active" bölib qolaveradi — chunki holatni faqat
    öyinçilarning özi polling qilganda tekşiramiz. Natijada bunday
    "zombie" matchlar jonli öyinlar röyxatida tugamagandek körinib
    turadi. Şu sabab bu tekşiruv röyxat/spectate sahifalarida ham
    proaktiv çaqiriladi (faqat iştirokçi poll qilgandagina emas).

    Qaytaradi: True — match şu çaqiruvda yakunlangan bölsa.
    """
    if match.status != 'active':
        return False
    if match.move_count <= 0 and match.mode != 'ai':
        return False

    from django.utils import timezone
    from datetime import timedelta

    minutes = AI_INACTIVITY_MINUTES if match.mode == 'ai' else MP_INACTIVITY_MINUTES
    cutoff = timezone.now() - timedelta(minutes=minutes)
    if match.last_activity_at >= cutoff:
        # Soatli öyinda vaqt tugagan bölsa — harakatsizlikni kutmasdan yakunlaymiz
        return check_flag(match)

    if match.mode == 'ai':
        # Bot öyini taşlab ketilgan — natija yöq (coin/uriniş yozilmaydi)
        finish_match(match, None, 'inactivity')
        match.status = 'abandoned'
        match.save(update_fields=['status'])
        return True

    # Soatli öyinda: vaqti tugagan tomon yutqazadi (harakatsizlik — durang emas)
    if check_flag(match):
        return True

    finish_match(match, 'draw', 'inactivity')

    if match.mode == 'coin' and match.wager_coins > 0 and not match.coins_settled:
        try:
            for p in (match.white_player, match.black_player):
                if p is not None:
                    p.add_coins(match.wager_coins, f"{match.game.title}: 5 daqiqa harakatsizlik — durang, coin qaytarildi")
            match.coins_settled = True
            match.save(update_fields=['coins_settled'])
        except Exception:
            pass

    return True


def expire_stale_matches(game=None):
    """Barça 'active' deb belgilangan, lekin aslida harakatsiz qolgan
    (zombie) matchlarni topib yakunlaydi. Jonli öyinlar röyxati va
    matchmaking har safar işlatilişidan oldin çaqiriladi — şunda
    foydalanuvçilarga faqat haqiqatan davom etayotgan öyinlar
    körsatiladi."""
    from django.utils import timezone
    from datetime import timedelta

    from django.db.models import Q
    now = timezone.now()
    qs = BoardMatch.objects.filter(status='active').filter(
        Q(mode__in=('casual', 'coin'), move_count__gt=0,
          last_activity_at__lt=now - timedelta(minutes=MP_INACTIVITY_MINUTES))
        | Q(mode='ai', last_activity_at__lt=now - timedelta(minutes=AI_INACTIVITY_MINUTES))
        | Q(time_base__gt=0, turn_started_at__isnull=False)   # soati yurayotganlar (vaqt tugaganini tekşiramiz)
    ).select_related('white_player', 'black_player', 'game')
    if game is not None:
        qs = qs.filter(game=game)
    for m in qs:
        expire_stale_match(m)


@csrf_exempt
def mp_find(request):
    """
    POST /api/v1/games/external/mp/find/
    Body: {token, game}
    Logika:
      - Faol kutayotgan match topilsa (boşqa user oçgan) → unga BLACK bölib qöşiladi
      - Yöq bölsa → yangi match yaratiladi, WHITE böladi va kutadi
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    # Musobaqa (ixtiyoriy)
    competition = None
    comp_id = data.get('competition_id')
    if comp_id:
        try:
            from .models import Competition
            competition = Competition.objects.filter(pk=int(comp_id), game=game).first()
        except (TypeError, ValueError):
            competition = None

    # Musobaqada urinişlar tugaganini tekşiriş
    if competition and not competition.can_user_play(user):
        used = competition.user_attempts_count(user)
        return _cors_headers(JsonResponse({
            'ok': False,
            'error': f"Musobaqada urinişlar tugadi ({used}/{competition.max_attempts}). Yangi öyin boşlay olmaysiz."
        }, status=403), request)

    # Rejim va wager
    mode, wager, verr = _resolve_mode_wager(data, game, user)
    if verr is not None:
        return _cors_headers(verr, request)

    is_xo = _is_xo_game(game)
    board_size = _normalize_xo_size(data.get('board_size')) if is_xo else None
    color_pref = _color_pref(data.get('color'))
    tc_base, tc_inc = (0, 0) if is_xo else normalize_time_control(data.get('tc_base'), data.get('tc_inc'))

    # Initial board (XO, şaşka yoki şaxmat)
    init_board = _initial_xo_board(board_size) if is_xo else _initial_board_for(game)

    from django.db.models import Q
    from django.db import transaction
    from django.utils import timezone
    from datetime import timedelta

    # Avval şu öyin böyiça "zombie" (texnik faol, aslida taşlab
    # ketilgan) matchlarni yakunlaymiz. Aks holda quyidagi "öz matchi"
    # qidiruvi eski, allaqaçon taşlab ketilgan matchni topib, foydalanuvçini
    # yangi öyin örniga eski/raqibsiz matchga qaytarib yuborişi mumkin —
    # aynan şu narsa öyinlarni "çalkaştirib yuboriş" hissini beradi.
    expire_stale_matches(game=game)

    # 1. Foydalanuvçining hali tugamagan öz matchi bormi? (bot öyinlari va şaxsiy xonalar hisobga olinmaydi)
    own = BoardMatch.objects.filter(
        game=game, status__in=['waiting', 'active'], mode__in=('casual', 'coin'),
    ).filter(Q(white_player=user) | Q(black_player=user)).order_by('-created_at').first()

    if own and own.status == 'active':
        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(own, own.player_role(user), moves_from=0)
        }), request)

    if own and own.status == 'waiting':
        own_pref = 'random' if own.color_flexible else own.player_role(user)
        same = (own.room_code is None and own.mode == mode and own.wager_coins == wager
                and own.time_base == tc_base and own.time_increment == tc_inc and own_pref == color_pref
                and (not is_xo or _xo_match_size(own) == board_size))
        if not same and own.room_code is None:
            # Boşqa parametrlar bilan qayta qidirilyapti — eski kutişni bekor qilamiz
            refund_waiting(own, f"{game.title} matchi bekor qilindi — coin qaytarildi")
            own.status = 'abandoned'
            own.end_reason = 'abandoned'
            own.ended_at = timezone.now()
            own.save(update_fields=['status', 'end_reason', 'ended_at', 'coins_settled'])
            own = None
        elif own.room_code is not None:
            own = None   # şaxsiy xona özi kutib turadi — random qidiruvga aralaşmaydi

    # Eski waiting'larni tozalaş
    cutoff = timezone.now() - timedelta(minutes=5)
    abandoned = BoardMatch.objects.filter(
        game=game, status='waiting', last_activity_at__lt=cutoff
    ).select_related('white_player', 'black_player')
    for m in abandoned:
        if m.mode == 'coin' and m.wager_coins > 0 and not m.coins_settled:
            refund_waiting(m, f"Taşlab ketilgan {game.title} matchi — coin qaytarildi")
            m.save(update_fields=['coins_settled'])
    abandoned.update(status='abandoned', end_reason='abandoned')

    # 2. Mos kutayotgan match topiş — mode/wager/vaqt nazorati va rang mos kelişi kerak
    with transaction.atomic():
        waiting_qs = BoardMatch.objects.select_for_update().filter(
            game=game, status='waiting', room_code__isnull=True,
            mode=mode, wager_coins=wager, time_base=tc_base, time_increment=tc_inc,
        ).filter(
            Q(white_player__isnull=True) | Q(black_player__isnull=True)
        ).exclude(Q(white_player=user) | Q(black_player=user)).order_by('created_at')
        waiting, join_role = None, None
        for candidate in waiting_qs:
            if is_xo and _xo_match_size(candidate) != board_size:
                continue
            role = _compatible_role(candidate, color_pref)
            if role:
                waiting, join_role = candidate, role
                break

        if waiting:
            if mode == 'coin':
                user.refresh_from_db()
                if user.coins < wager:
                    return _cors_headers(JsonResponse({'ok': False, 'error': "Coinlaringiz yetarli emas"}, status=400), request)
                user.remove_coins(wager, f"{game.title} matchi (tikiliş)")
            _seat_joiner(waiting, user, join_role)
            return _cors_headers(JsonResponse({
                'ok': True, 'match': _serialize_match(waiting, join_role, moves_from=0)
            }), request)

        # 3. Foydalanuvçining özining (aynan şu parametrli) waiting matchi bölsa — qaytaramiz
        if own and own.status == 'waiting':
            return _cors_headers(JsonResponse({
                'ok': True, 'match': _serialize_match(own, own.player_role(user))
            }), request)

        # 4. Yangi match yaratiş (yaratuvçi tanlagan rangda; "tasodifiy" — oq, lekin erkin)
        if mode == 'coin':
            user.refresh_from_db()
            if user.coins < wager:
                return _cors_headers(JsonResponse({'ok': False, 'error': "Coinlaringiz yetarli emas"}, status=400), request)
            user.remove_coins(wager, f"{game.title} matchi (tikiliş)")

        my_role = 'black' if color_pref == 'black' else 'white'
        new_match = BoardMatch.objects.create(
            game=game,
            white_player=user if my_role == 'white' else None,
            black_player=user if my_role == 'black' else None,
            color_flexible=(color_pref == 'random'),
            board_state=init_board,
            current_turn='white',
            status='waiting',
            mode=mode,
            wager_coins=wager,
            competition=competition,
            time_base=tc_base,
            time_increment=tc_inc,
            last_move={'board_size': board_size, 'win_length': _xo_win_length(board_size)} if is_xo else {},
        )
        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(new_match, my_role)
        }), request)


def _color_pref(value):
    value = str(value or 'random').lower()
    return value if value in ('white', 'black') else 'random'


def _compatible_role(match, pref):
    """Kutayotgan matchga `pref` rangini xohlagan öyinçi qaysi rang bilan qöşila oladi (yoki None)."""
    open_role = match.open_role
    if not open_role:
        return None
    if pref in ('random', open_role):
        return open_role
    if match.color_flexible:
        return pref   # yaratuvçi rangni tasodifiy tanlagan — uni qarşi rangga ötkazamiz
    return None


def _seat_joiner(match, user, role):
    """Raqibni matchga ötqazadi va öyinni boşlaydi (save qiladi)."""
    from django.utils import timezone
    creator = match.creator
    if role == match.open_role:
        if role == 'white':
            match.white_player = user
        else:
            match.black_player = user
    else:
        # Erkin rangli yaratuvçini qarşi rangga suramiz
        if role == 'white':
            match.white_player, match.black_player = user, creator
        else:
            match.white_player, match.black_player = creator, user
    match.color_flexible = False
    match.status = 'active'
    match.started_at = timezone.now()
    setup_clock(match)
    match.save()


@csrf_exempt
def mp_state(request):
    """
    POST /api/v1/games/external/mp/state/
    Body: {token, game, match_id}
    Polling endpoint — joriy state'ni qaytaradi.
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    match_id = data.get('match_id')
    try:
        match = BoardMatch.objects.get(pk=match_id, game=game)
    except (BoardMatch.DoesNotExist, ValueError, TypeError):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Match topilmadi"}, status=404), request)

    role = match.player_role(user)
    if not role:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Siz bu öyin iştirokçisi emassiz"}, status=403), request)

    # ── Inactivity timeout / soat: harakatsiz qolgan yoki vaqti tugagan matchni yakunlaş ──
    expire_stale_match(match)

    return _cors_headers(JsonResponse({
        'ok': True, 'match': _serialize_match(match, role, moves_from=data.get('moves_from') or 0)
    }), request)


def _save_match_retry(match, attempts=4):
    """SQLite qulflanganda (köp öyinçi bir vaqtda yozganda) yozuvni bir neça
    marta qayta urinadi. Aks holda yuriş saqlanmay qolib, raqib 'Raqib yurmoqda'da
    qotib qolardi. busy_timeout allaqaçon kutadi; bu esa qulf darrov 'locked'
    bersa qöşimça himoya."""
    import time as _t
    from django.db import OperationalError
    for i in range(attempts):
        try:
            match.save()
            return
        except OperationalError as e:
            if i < attempts - 1 and 'lock' in str(e).lower():
                _t.sleep(0.12 * (i + 1))
                continue
            raise


@csrf_exempt
def mp_ping(request):
    """
    POST /api/v1/games/external/mp/ping/
    Body: {token, game, match_id}

    Ultra-yengil holat tekşiruvi — faqat move_count/status/turn/winner qaytaradi
    (töliq taxta YÖQ, JOIN yöq). Client tez-tez şuni söraydi; biror narsa
    özgarsa (mc/status/turn), keyin BIR MARTA töliq mp_state oladi. Bu SQLite
    öqiş qulfini juda qisqartiradi → köp öyinçi bir vaqtda öynaganda ham
    yozuvlar (yurişlar) tez tarqaladi.
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)
    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    row = BoardMatch.objects.filter(pk=data.get('match_id'), game=game).values(
        'move_count', 'status', 'current_turn', 'winner',
        'white_player_id', 'black_player_id', 'time_base', 'turn_started_at',
        'draw_offer_by', 'chat',
    ).first()
    if not row:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Match topilmadi"}, status=404), request)
    if user.pk not in (row['white_player_id'], row['black_player_id']):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Ruxsat yöq"}, status=403), request)

    # ⏱ Soatli öyin: raqibning vaqti tugaganini server şu yerda aniqlaydi
    if row['status'] == 'active' and row['time_base'] and row['turn_started_at']:
        match = BoardMatch.objects.select_related('game', 'white_player', 'black_player').get(pk=data.get('match_id'))
        if check_flag(match):
            row.update(status=match.status, winner=match.winner)

    return _cors_headers(JsonResponse({
        'ok': True,
        'mc': row['move_count'],
        'st': row['status'],
        'ct': row['current_turn'],
        'w': row['winner'],
        'do': row['draw_offer_by'] or '',
        'cc': len(row['chat'] or []),
    }), request)


@csrf_exempt
def mp_move(request):
    """
    POST /api/v1/games/external/mp/move/
    Body: {token, game, match_id, board, last_move, captured, became_king}
    Client köp yeyiş (multi-jump) sodir bölganda butun ketma-ketlikning OXIRGI
    board holatini yuboradi. Server turn'ni almaştiradi.
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    match_id = data.get('match_id')
    try:
        match = BoardMatch.objects.get(pk=match_id, game=game)
    except (BoardMatch.DoesNotExist, ValueError, TypeError):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Match topilmadi"}, status=404), request)

    role = match.player_role(user)
    if not role:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Siz bu öyin iştirokçisi emassiz"}, status=403), request)
    if match.mode == 'ai':
        return _cors_headers(JsonResponse({'ok': False, 'error': "Bot öyini yurişlari ai/move orqali yuboriladi"}, status=400), request)
    if match.status != 'active':
        return _cors_headers(JsonResponse({'ok': False, 'error': f"Öyin holati: {match.status}"}, status=409), request)
    if match.current_turn != role:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Bu sizning yurişingiz emas"}, status=409), request)

    if _is_xo_game(game):
        size = _xo_match_size(match)
        board = list(match.board_state or _initial_xo_board(size))
        position = (data.get('move') or {}).get('position')
        try:
            position = int(position)
        except (TypeError, ValueError):
            return _cors_headers(JsonResponse({'ok': False, 'error': "Yaroqsiz katak"}, status=400), request)
        if position < 0 or position >= len(board):
            return _cors_headers(JsonResponse({'ok': False, 'error': "Katak çegaradan taşqarida"}, status=400), request)
        if board[position]:
            return _cors_headers(JsonResponse({'ok': False, 'error': "Bu katak band"}, status=409), request)

        symbol = 'X' if role == 'white' else 'O'
        board[position] = symbol

        match.board_state = board
        match.last_move = {
            'board_size': size,
            'win_length': _xo_win_length(size),
            'position': position,
            'symbol': symbol,
        }
        match.move_count += 1
        match.current_turn = 'black' if role == 'white' else 'white'

        winner = _xo_check_winner(board, size)
        if winner:
            from django.utils import timezone
            match.status = 'ended'
            match.winner = winner
            match.ended_at = timezone.now()

        _save_match_retry(match)
        if match.status == 'ended':
            _save_mp_attempts(match)

        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(match, role)
        }), request)

    new_board = data.get('board')
    if not isinstance(new_board, list) or len(new_board) != 8 or any(len(row) != 8 for row in new_board):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Yaroqsiz board formati (8x8 bölişi kerak)"}, status=400), request)

    # 🛡 ANTI-CHEAT: mijoz yuborgan taxtaga ham, "game_over/winner" ga ham işonilmaydi.
    # Server eski holatdan barça qonuniy yurişlarni özi hosil qiladi; yangi taxta ulardan
    # biriga aynan mos kelmasa — yuriş rad etiladi. Öyin natijasini ham server aniqlaydi.
    from django.utils import timezone
    from .board_rules import validate_transition

    kind = 'chess' if _is_chess_game(game) else 'checkers'
    old_board = match.board_state or _initial_board_for(game)
    prev_last = match.last_move if isinstance(match.last_move, dict) else {}
    checked = validate_transition(kind, old_board, new_board, role, int(prev_last.get('_quiet') or 0))
    if checked is None:
        logger.warning('mp_move: noqonuniy yuriş rad etildi (match=%s user=%s role=%s)', match.pk, user.pk, role)
        return _cors_headers(JsonResponse({'ok': False, 'error': "Noqonuniy yuriş — qabul qilinmadi."}, status=400), request)

    # ⏱ Soat: vaqti tugagan bölsa yuriş qabul qilinmaydi — öyin vaqt bilan yakunlanadi
    now = timezone.now()
    think_ms = None
    if match.turn_started_at:
        think_ms = int((now - match.turn_started_at).total_seconds() * 1000)
    if charge_clock(match, role, now):
        finish_match(match, timeout_winner(match, role), 'timeout', now=now)
        return _cors_headers(JsonResponse({
            'ok': False, 'error': "Vaqtingiz tugadi.", 'match': _serialize_match(match, role)
        }, status=409), request)

    last_move = data.get('last_move') if isinstance(data.get('last_move'), dict) else {}
    if len(json.dumps(last_move, default=str)) > 2000:   # faqat körsatiş uçun; katta/axlat ma'lumot saqlanmaydi
        last_move = {}
    last_move = {k: v for k, v in last_move.items() if not str(k).startswith('_')}
    last_move['_quiet'] = checked['quiet']
    # Server yozgan aniq yozuv (SAN) — körsatiş uçun mijoz yozuvidan işonçliroq
    last_move['san'] = checked['record'].get('san')

    match.board_state = checked['board']
    match.last_move = last_move
    append_move(match, checked['record'], now=now, think_ms=think_ms, great=bool(data.get('great')))
    match.move_count += 1
    match.current_turn = 'black' if role == 'white' else 'white'
    if match.draw_offer_by and match.draw_offer_by != role:
        match.draw_offer_by = ''   # raqib taklifiga javob örniga yuriş qilindi — taklif rad etilgan hisoblanadi
    after_move_clock(match, now)
    if checked['status']:
        winner, reason = checked['status'], checked.get('reason') or ''
        # ⏱ 1 daqiqadan tez ğalaba — bot/skript belgisi: ğalaba hisoblanmaydi, match bekor
        # (durang sifatida yopiladi — coin matchida tikilişlar ikkalasiga qaytariladi).
        started = match.started_at or match.created_at
        if winner in ('white', 'black') and (now - started).total_seconds() < min_win_seconds(game):
            logger.warning('mp_move: %ss dan tez ğalaba bekor qilindi (match=%s winner=%s)',
                           min_win_seconds(game), match.pk, winner)
            winner, reason = 'draw', 'annulled'
            last_move['_annulled'] = illegal_fast_win_message(game)
        _save_match_retry(match)
        # Tugadi — ikkala öyinçi uçun GameAttempt va coin hisob-kitobi
        finish_match(match, winner, reason, now=now)
    else:
        _save_match_retry(match)

    return _cors_headers(JsonResponse({
        'ok': True, 'match': _serialize_match(match, role)
    }), request)


@csrf_exempt
def mp_resign(request):
    """POST /api/v1/games/external/mp/resign/  Body: {token, game, match_id}"""
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    match_id = data.get('match_id')
    try:
        match = BoardMatch.objects.get(pk=match_id, game=game)
    except (BoardMatch.DoesNotExist, ValueError, TypeError):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Match topilmadi"}, status=404), request)

    role = match.player_role(user)
    if not role:
        return _cors_headers(JsonResponse({'ok': False, 'error': "Siz bu öyin iştirokçisi emassiz"}, status=403), request)
    if match.status not in ('waiting', 'active'):
        return _cors_headers(JsonResponse({'ok': False, 'error': "Öyin allaqaçon tugagan"}, status=409), request)

    from django.utils import timezone
    if match.status == 'waiting':
        # Heç kim qöşilmagan — wager bölsa, yaratuvçiga qaytariş
        refund_waiting(match, f"{game.title} matchi bekor qilindi — coin qaytarildi")
        match.status = 'abandoned'
        match.end_reason = 'abandoned'
        match.ended_at = timezone.now()
    elif match.mode == 'ai':
        finish_match(match, match.ai_role, 'resign')
        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(match, role)
        }), request)
    else:
        # Taslim bölişdan oldin soatni tekşiramiz: vaqt allaqaçon tugagan bölsa — sabab "vaqt"
        if not check_flag(match):
            finish_match(match, 'black' if role == 'white' else 'white', 'resign')
        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(match, role)
        }), request)
    match.save()
    return _cors_headers(JsonResponse({
        'ok': True, 'match': _serialize_match(match, role)
    }), request)


# ============== PRIVATE ROOM (kod orqali döst bilan öynaş) ==============

# Çalkaşmaydigan belgilar (0/O, 1/I/L olib taşlangan)
_ROOM_CODE_ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
_ROOM_CODE_LEN = 5


def _generate_room_code():
    """Faol/kutayotgan matchlar orasida takrorlanmaydigan xona kodi yaratadi."""
    import random as _random
    for _ in range(12):
        code = ''.join(_random.choice(_ROOM_CODE_ALPHABET) for _ in range(_ROOM_CODE_LEN))
        if not BoardMatch.objects.filter(room_code=code, status__in=['waiting', 'active']).exists():
            return code
    return ''.join(_random.choice(_ROOM_CODE_ALPHABET) for _ in range(_ROOM_CODE_LEN + 2))


def _resolve_mode_wager(data, game, user):
    """mp_find bilan bir xil mode/wager validatsiyasi. (mode, wager, error_response) qaytaradi."""
    mode = str(data.get('mode', 'casual')).lower()
    if mode not in ('casual', 'coin'):
        mode = 'casual'
    # Coin tikiliş faqat şaxmatda ruxsat etiladi — boşqa öyinlar casual'ga ötadi
    if mode == 'coin' and not _is_chess_game(game):
        mode = 'casual'
    try:
        wager = int(data.get('wager', 0))
    except (TypeError, ValueError):
        wager = 0
    if mode != 'coin':
        wager = 0
    if wager < 0:
        wager = 0

    cfg = game.config or {}
    max_wager = int(cfg.get('max_wager', 5000))
    min_wager = int(cfg.get('min_wager', 5))
    if mode == 'coin':
        if wager < min_wager:
            return None, None, JsonResponse({'ok': False, 'error': f"Minimal tikiliş: {min_wager} coin"}, status=400)
        if wager > max_wager:
            return None, None, JsonResponse({'ok': False, 'error': f"Maksimal tikiliş: {max_wager} coin"}, status=400)
        if user.coins < wager:
            return None, None, JsonResponse({'ok': False, 'error': f"Coinlaringiz yetarli emas (sizda: {user.coins})"}, status=400)
    return mode, wager, None


@csrf_exempt
def mp_room(request):
    """
    POST /api/v1/games/external/mp/room/
    Body: {token, game, action: 'create'|'join', code?, board_size?, mode?, wager?}

      - action='create' -> yangi şaxsiy xona (waiting) yaratadi, user WHITE böladi,
        takrorlanmaydigan room_code qaytaradi. Raqib kod orqali qöşilgunça kutadi.
      - action='join'   -> kod böyiça kutayotgan xonani topadi, user BLACK bölib
        qöşiladi va match 'active' holatga ötadi.
    """
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)

    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)

    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    action = str(data.get('action', '')).lower()
    from .guest import is_guest
    if is_guest(user) and action != 'join':
        return _cors_headers(JsonResponse({'ok': False, 'error': "Mehmonlar faqat havola orqali xonaga qöşila oladi"}, status=403), request)

    if action == 'create':
        match, verr = create_room(user, game, data)
        if verr is not None:
            return _cors_headers(verr, request)
        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(match, match.player_role(user))
        }), request)

    if action == 'join':
        match, verr = join_room(user, game, data.get('code'))
        if verr is not None:
            return _cors_headers(verr, request)
        return _cors_headers(JsonResponse({
            'ok': True, 'match': _serialize_match(match, match.player_role(user), moves_from=0)
        }), request)

    return _cors_headers(JsonResponse({'ok': False, 'error': "Noma'lum amal (create/join)"}, status=400), request)


def create_room(user, game, data, invited_user=None):
    """Şaxsiy xona (waiting + room_code) yaratadi. (match, error_response) qaytaradi.

    Yaratuvçi tanlagan rangda öltiradi ("tasodifiy" — hoziroq tanlanadi).
    Foydalanuvçining eski kutayotgan xonasi bekor qilinadi (coin qaytariladi).
    """
    import random as _random
    from django.db.models import Q
    from django.utils import timezone

    mode, wager, verr = _resolve_mode_wager(data, game, user)
    if verr is not None:
        return None, verr
    is_xo = _is_xo_game(game)
    board_size = _normalize_xo_size(data.get('board_size')) if is_xo else None
    tc_base, tc_inc = (0, 0) if is_xo else normalize_time_control(data.get('tc_base'), data.get('tc_inc'))
    pref = _color_pref(data.get('color'))
    my_role = pref if pref in ('white', 'black') else _random.choice(('white', 'black'))
    if is_xo:
        my_role = 'white'

    for old in BoardMatch.objects.filter(game=game, status='waiting', room_code__isnull=False).filter(
            Q(white_player=user) | Q(black_player=user)):
        refund_waiting(old, f"{game.title} xonasi yopildi — coin qaytarildi")
        old.status = 'abandoned'
        old.end_reason = 'abandoned'
        old.ended_at = timezone.now()
        old.save(update_fields=['status', 'end_reason', 'ended_at', 'coins_settled'])

    if mode == 'coin':
        user.refresh_from_db()
        if user.coins < wager:
            return None, JsonResponse({'ok': False, 'error': "Coinlaringiz yetarli emas"}, status=400)
        user.remove_coins(wager, f"{game.title} xonasi (tikiliş)")

    init_board = _initial_xo_board(board_size) if is_xo else _initial_board_for(game)
    match = BoardMatch.objects.create(
        game=game,
        white_player=user if my_role == 'white' else None,
        black_player=user if my_role == 'black' else None,
        board_state=init_board,
        current_turn='white',
        status='waiting',
        mode=mode,
        wager_coins=wager,
        room_code=_generate_room_code(),
        invited_user=invited_user,
        time_base=tc_base,
        time_increment=tc_inc,
        last_move={'board_size': board_size, 'win_length': _xo_win_length(board_size)} if is_xo else {},
    )
    return match, None


def join_room(user, game, code):
    """Kod böyiça kutayotgan xonaga qöşiladi. (match, error_response) qaytaradi."""
    from django.db import transaction

    code = str(code or '').strip().upper()[:12]
    if not code:
        return None, JsonResponse({'ok': False, 'error': "Xona kodi kiriting"}, status=400)

    with transaction.atomic():
        match = BoardMatch.objects.select_for_update().filter(
            game=game, room_code=code, status='waiting',
        ).first()
        if not match:
            active = BoardMatch.objects.filter(game=game, room_code=code, status='active').first()
            if active and active.player_role(user):
                return active, None
            return None, JsonResponse({'ok': False, 'error': "Bunday xona topilmadi yoki allaqaçon tölgan"}, status=404)

        if match.player_role(user):
            return match, None
        if match.invited_user_id and match.invited_user_id != user.pk:
            return None, JsonResponse({'ok': False, 'error': "Bu xona boşqa öyinçi uçun ataylab oçilgan"}, status=403)
        role = match.open_role
        if not role:
            return None, JsonResponse({'ok': False, 'error': "Xona tölgan"}, status=409)

        from .guest import is_guest
        if is_guest(user) and (match.mode == 'coin' or match.wager_coins > 0):
            return None, JsonResponse({'ok': False, 'error': "Coin bilan öynaladigan xonaga faqat ro'yxatdan ötganlar kiradi"}, status=403)
        if match.mode == 'coin' and match.wager_coins > 0:
            user.refresh_from_db()
            if user.coins < match.wager_coins:
                return None, JsonResponse({'ok': False, 'error': f"Coinlaringiz yetarli emas (kerak: {match.wager_coins})"}, status=400)
            user.remove_coins(match.wager_coins, f"{game.title} xonasi (tikiliş)")

        _seat_joiner(match, user, role)
        return match, None


def _save_mp_attempts(match: BoardMatch):
    """Multiplayer match tugagaç: coin transferi (wager bölsa) va GameAttempt'lar."""
    if match.mode == 'ai' or not (match.white_player_id and match.black_player_id) or match.coins_settled:
        return

    duration = 0
    if match.started_at and match.ended_at:
        duration = (match.ended_at - match.started_at).total_seconds()

    is_xo = _is_xo_game(match.game)
    if is_xo:
        flat_board = match.board_state or []
        w_count = sum(1 for cell in flat_board if cell == 'X')
        b_count = sum(1 for cell in flat_board if cell == 'O')
    else:
        w_count, b_count = _count_pieces(match.board_state or [])

    # ===== COIN TRANSFER (wager rejimida) =====
    coin_delta = {'white': 0, 'black': 0}
    if match.mode == 'coin' and match.wager_coins > 0:
        wager = match.wager_coins
        pot = wager * 2
        # Xizmat haqi (service fee): ğoliblikdan uşlab qolinadi (default 15%)
        fee_percent = int((match.game.config or {}).get('service_fee_percent', SERVICE_FEE_PERCENT))
        fee = (pot * fee_percent) // 100
        payout = pot - fee  # ğolibga beriladigan summa (öz tikilişi + yutuq - xizmat haqi)
        if match.winner == 'white':
            # Black'ning tikilişi white'ga ötadi, lekin {fee_percent}% xizmat haqi uşlab qolinadi
            match.white_player.add_coins(payout, f"Match #{match.id} ğolibi (tikiliş: {wager}, xizmat haqi {fee_percent}%: -{fee})")
            coin_delta = {'white': payout - wager, 'black': -wager}
        elif match.winner == 'black':
            match.black_player.add_coins(payout, f"Match #{match.id} ğolibi (tikiliş: {wager}, xizmat haqi {fee_percent}%: -{fee})")
            coin_delta = {'white': -wager, 'black': payout - wager}
        else:
            # Durang yoki abandoned — ikkalasiga qaytariladi
            match.white_player.add_coins(wager, f"Match #{match.id} durang — tikiliş qaytarildi")
            match.black_player.add_coins(wager, f"Match #{match.id} durang — tikiliş qaytarildi")

    def _score(role):
        if is_xo:
            if match.winner == 'draw':
                return 50
            return 100 if match.winner == role else 10
        pieces = w_count if role == 'white' else b_count
        bonus = 0
        if match.mode == 'coin':
            bonus = match.wager_coins  # tikiliş köp bölsa ball ham köp
        if match.winner == 'draw':
            return 50 + pieces * 3 + bonus // 2
        if match.winner == role:
            return 150 + pieces * 5 + bonus
        return max(0, pieces * 2)

    def _acc(role):
        if match.winner == 'draw':
            return 50.0
        return 100.0 if match.winner == role else 0.0

    from .guest import is_guest
    for player, role in ((match.white_player, 'white'), (match.black_player, 'black')):
        if is_guest(player):
            continue   # mehmon natijasi reyting va tarixga kirmaydi
        meta = {
            'mode': 'multiplayer',
            'match_mode': match.mode,
            'wager_coins': match.wager_coins,
            'coin_delta': coin_delta.get(role, 0),
            'match_id': match.id,
            'role': role,
            'opponent': (match.black_player if role == 'white' else match.white_player).username,
            'opponent_guest': is_guest(match.black_player if role == 'white' else match.white_player),
            'result': match.winner if match.winner in ('white', 'black', 'draw') else 'unknown',
            'won': match.winner == role,
            'pieces_left': w_count if role == 'white' else b_count,
            'moves': match.move_count,
            'end_reason': match.end_reason or '',
            'time_control': match.time_control_label,
        }
        GameAttempt.objects.create(
            user=player,
            game=match.game,
            competition=match.competition,
            prompt=None,
            typed_text=json.dumps(meta, ensure_ascii=False)[:4000],
            time_spent=round(duration, 2),
            wpm=0,
            accuracy=_acc(role),
            score=round(_score(role), 2),
        )

    match.coins_settled = True
    match.save(update_fields=['coins_settled'])


# ============================================================
# GAMIFICATION ENDPOINTS — XP / level / streak / achievements / leaderboard
# Token bilan himoyalangan (iframe içidagi öyin uçun).
# ============================================================

_XP_MODE_MULT = {
    # HTML Builder
    'beginner': 1.0, 'intermediate': 1.25, 'advanced': 1.6, 'challenge': 2.0,
    # Memory game
    'classic': 1.0, 'speed': 1.4, 'learning': 1.2, 'daily': 1.3,
    # Bilim Arena (mission turlari)
    'quiz': 1.0, 'dragdrop': 1.2, 'error': 1.3,
    # X/O Arena
    'ai': 0.8, 'casual': 1.0, 'ranked': 1.6,
}


def _gx_profile_payload(user, game):
    from .models import GameProgress, UserAchievement, xp_to_level
    prog, _ = GameProgress.objects.get_or_create(user=user, game=game)
    lvl, into, need = xp_to_level(prog.total_xp)
    codes = list(UserAchievement.objects.filter(user=user, game=game).values_list('code', flat=True))
    return {
        'xp': prog.total_xp,
        'level': lvl,
        'xp_into_level': into,
        'xp_for_next': need,
        'best_score': prog.best_score,
        'plays': prog.plays,
        'levels_completed': prog.levels_completed or {},
        'streak_days': getattr(user, 'streak_days', 0) or 0,
        'coins': getattr(user, 'coins', 0) or 0,
        'achievements': codes,
    }


@csrf_exempt
def gx_profile(request):
    """POST {token, game} -> foydalanuvçining gamifikatsiya profili."""
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)
    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)
    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err
    return _cors_headers(JsonResponse({'ok': True, 'profile': _gx_profile_payload(user, game)}), request)


@csrf_exempt
def gx_complete(request):
    """POST {token, game, score, mode, level_id, time_spent, achievements:[codes]}
    XP qöşadi, streak'ni yangilaydi, yutuqlarni saqlaydi. Coin BERMAYDI —
    coin faqat şaxmatda submit_result() orqali beriladi.
    XP server tomonda hisoblanadi (clientga işonilmaydi)."""
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)
    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)
    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    from .models import GameProgress, UserAchievement, xp_to_level
    from django.utils import timezone as _tz

    try:
        score = max(0, min(1000, int(float(data.get('score', 0)))))
    except (TypeError, ValueError):
        score = 0
    mode = str(data.get('mode', 'beginner')).lower()
    mult = _XP_MODE_MULT.get(mode, 1.0)
    level_id = str(data.get('level_id', '') or '')[:64]
    xp_earned = int(round(score * mult))

    prog, _ = GameProgress.objects.get_or_create(user=user, game=game)
    level_before = xp_to_level(prog.total_xp)[0]
    prog.total_xp = (prog.total_xp or 0) + xp_earned
    if score > prog.best_score:
        prog.best_score = score
    prog.plays = (prog.plays or 0) + 1
    if level_id and score >= 50:
        lc = prog.levels_completed or {}
        arr = list(lc.get(mode, []))
        if level_id not in arr:
            arr.append(level_id)
        lc[mode] = arr
        prog.levels_completed = lc
    prog.last_played_at = _tz.now()
    prog.save()
    level_after = xp_to_level(prog.total_xp)[0]

    try:
        if hasattr(user, 'update_streak'):
            user.update_streak()
    except Exception:
        pass

    # Coin faqat şaxmatda (AI ğalabasi, submit_result orqali) beriladi.
    # gx_complete har qanday "external" öyin uçun çaqirilişi mumkin
    # (xo, memory-card, html-builder, bilim-arena, shashka/shaxmat — Gamify.onResult
    # orqali har bir öyin tugaganda), şuning uçun bu yerda coin UMUMAN berilmaydi —
    # faqat XP/streak/achievements hisoblanadi.
    coins_earned = 0

    newly = []
    claimed = data.get('achievements') or []
    if isinstance(claimed, list):
        for code in claimed[:30]:
            code = str(code)[:64]
            if not code:
                continue
            obj, created = UserAchievement.objects.get_or_create(user=user, game=game, code=code)
            if created:
                newly.append(code)

    return _cors_headers(JsonResponse({
        'ok': True,
        'xp_earned': xp_earned,
        'coins_earned': coins_earned,
        'leveled_up': level_after > level_before,
        'level_before': level_before,
        'level_after': level_after,
        'newly_unlocked': newly,
        'profile': _gx_profile_payload(user, game),
    }), request)


@csrf_exempt
def gx_leaderboard(request):
    """POST {token, game, limit?} -> XP böyiça top öyinçilar + joriy foydalanuvçi örni."""
    if request.method == 'OPTIONS':
        return _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)
    try:
        data = json.loads(request.body or b'{}')
    except json.JSONDecodeError:
        return _cors_headers(JsonResponse({'ok': False, 'error': 'Invalid JSON'}, status=400), request)
    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return err

    from .models import GameProgress, xp_to_level
    try:
        limit = max(1, min(100, int(data.get('limit', 20))))
    except (TypeError, ValueError):
        limit = 20

    qs = GameProgress.objects.filter(game=game, total_xp__gt=0).select_related('user').order_by('-total_xp', 'updated_at')
    top = []
    for i, p in enumerate(qs[:limit], start=1):
        try:
            nm = p.user.full_name or p.user.username
        except Exception:
            nm = p.user.username
        top.append({
            'rank': i,
            'name': nm,
            'username': p.user.username,
            'xp': p.total_xp,
            'level': xp_to_level(p.total_xp)[0],
            'is_me': p.user_id == user.pk,
        })

    me_prog = GameProgress.objects.filter(game=game, user=user).first()
    me_xp = me_prog.total_xp if me_prog else 0
    me_rank = (GameProgress.objects.filter(game=game, total_xp__gt=me_xp).count() + 1) if me_xp > 0 else None

    return _cors_headers(JsonResponse({
        'ok': True,
        'leaderboard': top,
        'me': {'rank': me_rank, 'xp': me_xp, 'level': xp_to_level(me_xp)[0]},
    }), request)
