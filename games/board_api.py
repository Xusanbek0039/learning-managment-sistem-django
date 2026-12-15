"""Taxta öyinlari uçun qöşimça API (token bilan, iframe içidagi öyindan çaqiriladi).

  POST /api/v1/games/external/ai/start/   — bot bilan öyin yozuvini oçiş (tomoşa + tarix uçun)
  POST /api/v1/games/external/ai/move/    — bot öyinidagi har bir yuriş (server qoidalarni tekşiradi)
  POST /api/v1/games/external/mp/draw/    — durang taklifi: offer | accept | decline | cancel
  POST /api/v1/games/external/mp/chat/    — tayyor iboralar çati
  POST /api/v1/games/external/mp/invite/  — döstga taklif: search | send | list | accept | decline

Hammasi external_api._mp_resolve_user_and_game orqali launch-token bilan himoyalangan.
Bot öyinida natija/coin baribir submit_result (partiyani qayta öynab tekşiriş) orqali
hisoblanadi — bu yozuvlar faqat jonli tomoşa, tarix va server soati uçun.
"""
import json
import logging
import random
from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from .board_live import (
    spectators_payload,
    add_chat, after_move_clock, append_move, charge_clock, finish_match, normalize_time_control,
    refund_waiting, setup_clock, timeout_winner,
)
from .board_rules import validate_transition
from .external_api import (
    _cors_headers, _initial_board_for, _is_chess_game, _is_xo_game, _mp_resolve_user_and_game,
    _player_json, _save_match_retry, _serialize_match, create_room, join_room,
)
from .models import BoardMatch

logger = logging.getLogger(__name__)

AI_LEVELS = ('easy', 'medium', 'hard')
INVITE_TTL_MINUTES = 15
INVITE_RATE_LIMIT = 12          # 10 daqiqada eng köpi bilan şunça taklif
INVITE_RATE_WINDOW = 600


def _json_body(request):
    try:
        data = json.loads(request.body or b'{}')
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _err(request, message, status=400, **extra):
    return _cors_headers(JsonResponse(dict({'ok': False, 'error': message}, **extra), status=status), request)


def _ok(request, **payload):
    return _cors_headers(JsonResponse(dict({'ok': True}, **payload)), request)


def _prelude(request):
    """Umumiy: OPTIONS/POST, JSON, token → (data, user, game, error_response)."""
    if request.method == 'OPTIONS':
        return None, None, None, _cors_headers(JsonResponse({}), request)
    if request.method != 'POST':
        return None, None, None, _cors_headers(JsonResponse({'error': 'Method not allowed'}, status=405), request)
    data = _json_body(request)
    if data is None:
        return None, None, None, _err(request, 'Invalid JSON')
    user, game, err = _mp_resolve_user_and_game(request, data)
    if err:
        return None, None, None, err
    if not user.is_active:
        return None, None, None, _err(request, "Akkaunt faol emas", 403)
    return data, user, game, None


def _board_game_only(request, game):
    if _is_xo_game(game):
        return _err(request, "Bu amal faqat şaxmat va şaşka uçun")
    return None


def _get_match(request, data, game, user, select_related=True):
    try:
        qs = BoardMatch.objects.filter(game=game)
        if select_related:
            qs = qs.select_related('game', 'white_player', 'black_player', 'invited_user')
        match = qs.get(pk=int(data.get('match_id')))
    except (BoardMatch.DoesNotExist, TypeError, ValueError):
        return None, None, _err(request, "Match topilmadi", 404)
    role = match.player_role(user)
    if not role:
        return None, None, _err(request, "Siz bu öyin iştirokçisi emassiz", 403)
    return match, role, None


# ---------------------------------------------------------------------------
# Bot bilan öyin
# ---------------------------------------------------------------------------

@csrf_exempt
def ai_start(request):
    """Body: {token, game, difficulty, color: white|black|random, tc_base, tc_inc}"""
    data, user, game, err = _prelude(request)
    if err:
        return err
    err = _board_game_only(request, game)
    if err:
        return err

    level = str(data.get('difficulty') or 'medium').lower()
    if level not in AI_LEVELS:
        level = 'medium'
    color = str(data.get('color') or 'white').lower()
    if color not in ('white', 'black'):
        color = random.choice(('white', 'black'))
    tc_base, tc_inc = normalize_time_control(data.get('tc_base'), data.get('tc_inc'))

    now = timezone.now()
    # Foydalanuvçining şu öyindagi eski (tugallanmagan) bot öyinlari yopiladi
    for old in BoardMatch.objects.filter(game=game, mode='ai', status='active').filter(
            Q(white_player=user) | Q(black_player=user)).select_related('game'):
        finish_match(old, None, 'abandoned', now=now, settle=False)
        old.status = 'abandoned'
        old.save(update_fields=['status'])

    match = BoardMatch(
        game=game,
        white_player=user if color == 'white' else None,
        black_player=user if color == 'black' else None,
        mode='ai',
        ai_level=level,
        board_state=_initial_board_for(game),
        current_turn='white',
        status='active',
        started_at=now,
        time_base=tc_base,
        time_increment=tc_inc,
        last_move={},
    )
    setup_clock(match)
    match.save()
    return _ok(request, match=_serialize_match(match, color))


def _last_move_view(kind, record):
    """Eski tomoşa sahifasi/mijozlar tuşunadigan last_move (oxirgi yuriş katağini yoritiş uçun)."""
    if kind == 'chess':
        f, t = record['f'], record['t']
        return {'from': {'r': f[0], 'c': f[1]}, 'to': {'r': t[0], 'c': t[1]},
                'notation': record.get('san'), 'san': record.get('san')}
    f = record['f']
    last = record['p'][-1] if record.get('p') else f
    return {'fromR': f[0], 'fromC': f[1], 'r': last[0], 'c': last[1],
            'notation': record.get('san'), 'san': record.get('san')}


@csrf_exempt
def ai_move(request):
    """Body: {token, game, match_id, board, great?}

    Bot öyinidagi navbatdagi yuriş (öyinçiniki ham, botniki ham — botni brauzer
    hisoblaydi). Server yurişni qoidalar böyiça tekşiradi, tarixga yozadi va öyinçi
    va botning soatini hisoblaydi. Natija/coin bu yerda berilmaydi.
    """
    data, user, game, err = _prelude(request)
    if err:
        return err
    match, role, err = _get_match(request, data, game, user)
    if err:
        return err
    if match.mode != 'ai':
        return _err(request, "Bu bot öyini emas")
    if match.status != 'active':
        return _err(request, "Öyin tugagan", 409, match=_serialize_match(match, role))

    now = timezone.now()
    mover = match.current_turn
    if charge_clock(match, mover, now):
        finish_match(match, timeout_winner(match, mover), 'timeout', now=now)
        msg = "Vaqtingiz tugadi" if mover == role else "Botning vaqti tugadi"
        return _err(request, msg, 409, match=_serialize_match(match, role))

    kind = 'chess' if _is_chess_game(game) else 'checkers'
    prev = match.last_move if isinstance(match.last_move, dict) else {}
    checked = validate_transition(kind, match.board_state or _initial_board_for(game), data.get('board'),
                                  mover, int(prev.get('_quiet') or 0),
                                  ep=prev.get('_ep') if kind == 'chess' else None)
    if checked is None:
        logger.info('ai_move: mos kelmagan yuriş (match=%s ply=%s)', match.pk, match.move_count)
        return _err(request, "Yuriş serverdagi holatga mos kelmadi", 400,
                    match=_serialize_match(match, role))

    think_ms = int((now - match.turn_started_at).total_seconds() * 1000) if match.turn_started_at else None
    record = checked['record']
    last = _last_move_view(kind, record)
    last['_quiet'] = checked['quiet']
    if checked.get('ep'):
        last['_ep'] = checked['ep']
    match.board_state = checked['board']
    match.last_move = last
    append_move(match, record, now=now, think_ms=think_ms,
                great=bool(data.get('great')) and mover == role)
    match.move_count += 1
    match.current_turn = 'black' if mover == 'white' else 'white'
    after_move_clock(match, now)
    _save_match_retry(match)
    if checked['status']:
        finish_match(match, checked['status'], checked.get('reason') or '', now=now, settle=False)
    return _ok(request, match=_serialize_match(match, role))


# ---------------------------------------------------------------------------
# Durang taklifi
# ---------------------------------------------------------------------------

@csrf_exempt
def mp_draw(request):
    """Body: {token, game, match_id, action: offer|accept|decline|cancel}"""
    data, user, game, err = _prelude(request)
    if err:
        return err
    action = str(data.get('action') or '').lower()
    if action not in ('offer', 'accept', 'decline', 'cancel'):
        return _err(request, "Noma'lum amal")

    with transaction.atomic():
        match, role, err = _get_match(request, data, game, user)
        if err:
            return err
        match = BoardMatch.objects.select_for_update().select_related(
            'game', 'white_player', 'black_player').get(pk=match.pk)
        if match.mode == 'ai':
            return _err(request, "Bot bilan durang mijoz tomonda kelişiladi")
        if match.status != 'active':
            return _err(request, "Öyin faol emas", 409, match=_serialize_match(match, role))
        other = 'black' if role == 'white' else 'white'

        if action == 'offer':
            if match.draw_offer_by == role:
                return _ok(request, match=_serialize_match(match, role))
            if match.draw_offer_by == other:
                action = 'accept'   # ikkalasi ham taklif qildi — kelişildi
            else:
                if match.move_count < 2:
                    return _err(request, "Durangni kamida bitta yurişdan keyin taklif qiliş mumkin")
                if match.draw_offer_move == match.move_count:
                    return _err(request, "Şu yurişda durang allaqaçon taklif qilingan — raqib yurişini kuting")
                match.draw_offer_by = role
                match.draw_offer_move = match.move_count
                match.save(update_fields=['draw_offer_by', 'draw_offer_move', 'last_activity_at'])
                return _ok(request, match=_serialize_match(match, role))

        if action == 'accept':
            if match.draw_offer_by != other:
                return _err(request, "Raqib durang taklif qilmagan", 409, match=_serialize_match(match, role))
            finish_match(match, 'draw', 'draw_agreed')
            return _ok(request, match=_serialize_match(match, role))

        if action == 'decline' and match.draw_offer_by == other:
            match.draw_offer_by = ''
            match.save(update_fields=['draw_offer_by', 'last_activity_at'])
        elif action == 'cancel' and match.draw_offer_by == role:
            match.draw_offer_by = ''
            match.save(update_fields=['draw_offer_by', 'last_activity_at'])
        return _ok(request, match=_serialize_match(match, role))


# ---------------------------------------------------------------------------
# Tayyor iboralar çati
# ---------------------------------------------------------------------------

@csrf_exempt
def mp_chat(request):
    """Body: {token, game, match_id, key}  — key: board_live.CHAT_PHRASES kalitlaridan biri."""
    data, user, game, err = _prelude(request)
    if err:
        return err
    with transaction.atomic():
        match, role, err = _get_match(request, data, game, user)
        if err:
            return err
        match = BoardMatch.objects.select_for_update().get(pk=match.pk)
        if match.mode == 'ai':
            return _err(request, "Bot bilan çat yöq")
        if match.status not in ('active', 'ended'):
            return _err(request, "Öyin faol emas", 409)
        if match.status == 'ended' and match.ended_at and timezone.now() - match.ended_at > timedelta(minutes=2):
            return _err(request, "Öyin tugaganiga ancha böldi", 409)
        problem = add_chat(match, role, str(data.get('key') or ''))
        if problem:
            return _err(request, problem, 429 if 'tez' in problem or 'limit' in problem else 400)
        match.save(update_fields=['chat', 'last_activity_at'])
    from .board_live import chat_payload
    return _ok(request, chat=chat_payload(match))


# ---------------------------------------------------------------------------
# Döstga taklif
# ---------------------------------------------------------------------------

def _invite_payload(match, viewer):
    creator = match.creator
    role_for_invitee = match.open_role
    return {
        'match_id': match.pk,
        'code': match.room_code,
        'from': _player_json(creator),
        'to': _player_json(match.invited_user) if match.invited_user_id else None,
        'mode': match.mode,
        'wager': match.wager_coins,
        'time_control': [match.time_base, match.time_increment] if match.time_base else None,
        'your_color': role_for_invitee if (viewer and match.invited_user_id == viewer.pk) else None,
        'created_at': match.created_at.isoformat(),
    }


def _search_players(user, game, q):
    from accounts.models import CustomUser
    q = (q or '').strip()[:40]
    base = CustomUser.objects.filter(is_active=True).exclude(pk=user.pk).exclude(role='parent')
    if len(q) >= 2:
        parts = q.split()
        cond = Q()
        for part in parts[:3]:
            cond &= (Q(first_name__icontains=part) | Q(last_name__icontains=part) | Q(username__icontains=part))
        users = list(base.filter(cond).order_by('first_name', 'last_name')[:10])
    else:
        # Qidiruvsiz — oxirgi raqiblar
        ids = []
        for w, b in BoardMatch.objects.filter(game=game).filter(
                Q(white_player=user) | Q(black_player=user)).exclude(mode='ai').order_by(
                '-created_at').values_list('white_player_id', 'black_player_id')[:40]:
            other = b if w == user.pk else w
            if other and other not in ids:
                ids.append(other)
            if len(ids) >= 8:
                break
        found = {u.pk: u for u in base.filter(pk__in=ids)}
        users = [found[i] for i in ids if i in found]
    out = []
    for u in users:
        group = ''
        try:
            group = u.profession.name if getattr(u, 'profession', None) else ''
        except Exception:
            group = ''
        out.append({'id': u.pk, 'username': u.username, 'name': u.full_name or u.username, 'group': group})
    return out


def _notify_invite(match, sender, invitee):
    """LMS ichki xabari — taklif qilingan öyinçi bildirişnomada köradi."""
    try:
        from accounts.models import Message
        from django.urls import reverse
        link = reverse('games:game_launch', args=[match.game.slug]) + f'?room={match.room_code}'
        tc = f", vaqt: {match.time_control_label}" if match.time_base else ''
        coin = f", tikiliş: {match.wager_coins} coin" if match.mode == 'coin' and match.wager_coins else ''
        Message.objects.create(
            title=f"♟ {match.game.title}ga taklif",
            content=(f"{sender.full_name or sender.username} sizni {match.game.title} partiyasiga taklif qildi"
                     f"{tc}{coin}.\nXona kodi: {match.room_code}\nQöşiliş: {link}\n"
                     f"Taklif {INVITE_TTL_MINUTES} daqiqa amal qiladi."),
            message_type='personal',
            recipient=invitee,
            sender=sender,
        )
    except Exception:
        logger.exception('Taklif bildirişnomasini yuborib bölmadi (match=%s)', match.pk)


@csrf_exempt
def mp_invite(request):
    """Body: {token, game, action, ...}

      search  {q}                                   → öyinçilar (yoki oxirgi raqiblar)
      send    {user_id, color, mode, wager, tc_base, tc_inc}  → şaxsiy xona + bildirişnoma
      list                                          → menga kelgan va men yuborgan faol takliflar
      accept  {match_id}                            → taklifni qabul qiliş (xonaga qöşiliş)
      decline {match_id}                            → rad etiş (yaratuvçiga coin qaytadi)
    """
    data, user, game, err = _prelude(request)
    if err:
        return err
    err = _board_game_only(request, game)
    if err:
        return err
    action = str(data.get('action') or '').lower()
    now = timezone.now()
    fresh = now - timedelta(minutes=INVITE_TTL_MINUTES)

    if action == 'search':
        return _ok(request, players=_search_players(user, game, data.get('q')))

    if action == 'list':
        incoming = BoardMatch.objects.filter(
            game=game, status='waiting', invited_user=user, created_at__gte=fresh,
        ).select_related('white_player', 'black_player', 'invited_user').order_by('-created_at')[:10]
        outgoing = BoardMatch.objects.filter(
            game=game, status='waiting', invited_user__isnull=False, created_at__gte=fresh,
        ).filter(Q(white_player=user) | Q(black_player=user)).select_related(
            'white_player', 'black_player', 'invited_user').order_by('-created_at')[:5]
        return _ok(request, incoming=[_invite_payload(m, user) for m in incoming],
                   outgoing=[_invite_payload(m, user) for m in outgoing])

    if action == 'send':
        from accounts.models import CustomUser
        try:
            invitee = CustomUser.objects.get(pk=int(data.get('user_id')), is_active=True)
        except (CustomUser.DoesNotExist, TypeError, ValueError):
            return _err(request, "Öyinçi topilmadi", 404)
        if invitee.pk == user.pk:
            return _err(request, "Özingizni taklif qila olmaysiz")
        if getattr(invitee, 'role', '') == 'parent':
            return _err(request, "Bu foydalanuvçini taklif qilib bölmaydi")
        rl_key = f'board_invite_rl:{user.pk}'
        sent = cache.get(rl_key, 0)
        if sent >= INVITE_RATE_LIMIT:
            return _err(request, "Juda köp taklif yuborildi — birozdan keyin urinib köring", 429)
        cache.set(rl_key, sent + 1, INVITE_RATE_WINDOW)
        match, verr = create_room(user, game, data, invited_user=invitee)
        if verr is not None:
            return _cors_headers(verr, request)
        _notify_invite(match, user, invitee)
        return _ok(request, match=_serialize_match(match, match.player_role(user)),
                   invite=_invite_payload(match, user))

    if action in ('accept', 'decline'):
        try:
            match = BoardMatch.objects.select_related('game', 'white_player', 'black_player').get(
                pk=int(data.get('match_id')), game=game, invited_user=user)
        except (BoardMatch.DoesNotExist, TypeError, ValueError):
            return _err(request, "Taklif topilmadi", 404)
        if match.status != 'waiting' or match.created_at < fresh:
            return _err(request, "Taklif muddati tugagan yoki bekor qilingan", 409)
        if action == 'accept':
            joined, verr = join_room(user, game, match.room_code)
            if verr is not None:
                return _cors_headers(verr, request)
            return _ok(request, match=_serialize_match(joined, joined.player_role(user), moves_from=0))
        with transaction.atomic():
            match = BoardMatch.objects.select_for_update().select_related(
                'white_player', 'black_player').get(pk=match.pk)
            if match.status == 'waiting':
                refund_waiting(match, f"{game.title}: taklif rad etildi — coin qaytarildi")
                match.status = 'abandoned'
                match.end_reason = 'abandoned'
                match.ended_at = now
                match.save(update_fields=['status', 'end_reason', 'ended_at', 'coins_settled'])
        return _ok(request)

    return _err(request, "Noma'lum amal")


# ---------------------------------------------------------------------------
# Kim tomoşa qilmoqda (öyinçi uçun)
# ---------------------------------------------------------------------------

@csrf_exempt
def board_spectators(request):
    """Body: {token, game, match_id} → hozir şu partiyani tomoşa qilayotganlar.

    Faqat partiya iştirokçisiga beriladi (bot bilan ham, odam bilan ham).
    """
    data, user, game, err = _prelude(request)
    if err:
        return err
    err = _board_game_only(request, game)
    if err:
        return err
    match, role, err = _get_match(request, data, game, user, select_related=False)
    if err:
        return err
    if match.status != 'active':
        return _ok(request, count=0, spectators=[], status=match.status)
    spectators = spectators_payload(match)
    return _ok(request, count=len(spectators), spectators=spectators, status=match.status)
