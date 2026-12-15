"""Xona havolasi: /games/<slug>/r/<KOD>/ — login qilgan ham, qilmagan ham kiradi (games/guest.py)."""
from urllib.parse import urlencode

from django.conf import settings
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods

from . import external_api
from .guest import game_allows_guests, get_or_create_guest, is_guest, session_guest, clean_name, NAME_MAX
from .models import BoardMatch, Game


def _room_link(request, game, code):
    return request.build_absolute_uri(reverse('games:board_room_link', args=[game.slug, code]))


def _launch_url(game, token, code, return_url):
    cfg = game.config or {}
    builtin = (cfg.get('builtin') or game.slug).strip()
    query = urlencode({
        'token': token, 'game': game.slug, 'api_base': '/api/v1/games/external',
        'return_url': return_url, 'room': code, 'guest': '1',
    })
    return f"{settings.STATIC_URL}games/{builtin}/index.html?{query}"


@require_http_methods(['GET', 'POST'])
def board_room_link(request, slug, code):
    code = ''.join(ch for ch in str(code).upper() if ch.isalnum())[:12]
    game = Game.objects.filter(slug=slug, game_type='external', is_active=True).first()
    ctx = {'game': game, 'code': code, 'name_max': NAME_MAX}

    if game is None or not game_allows_guests(game):
        ctx['error'] = "Bunday öyin topilmadi."
        return render(request, 'games/guest/room_link.html', ctx, status=404)

    # Ro'yxatdan ötgan foydalanuvçi — odatdagi öyin sahifasi orqali (u yerda ham ?room= avtomatik qöşadi)
    if request.user.is_authenticated and not is_guest(request.user):
        return redirect(reverse('games:game_launch', args=[slug]) + f'?room={code}')

    match = BoardMatch.objects.filter(game=game, room_code=code, status__in=['waiting', 'active']) \
        .select_related('white_player', 'black_player').first()
    guest = session_guest(request)
    seated = bool(match and guest and match.player_role(guest))
    host = None
    if match:
        host = match.white_player if match.white_player_id and match.white_player != guest else match.black_player
    ctx.update({
        'match': match, 'guest': guest, 'host': host,
        'login_url': reverse('login') + '?' + urlencode({'next': reverse('games:game_launch', args=[slug]) + f'?room={code}'}),
        'register_url': reverse('register'),
    })

    if match is None:
        ctx['error'] = "Bu xona topilmadi yoki öyin allaqaçon tugagan. Döstingizdan yangi havola oling."
        return render(request, 'games/guest/room_link.html', ctx, status=404)
    if match.mode == 'coin' or match.wager_coins > 0:
        ctx['error'] = "Bu xona coin bilan öynaladi — unga faqat ro'yxatdan ötgan öquvçilar kira oladi."
        return render(request, 'games/guest/room_link.html', ctx, status=403)
    if match.invited_user_id:
        ctx['error'] = "Bu xona boşqa öyinçi uçun ataylab oçilgan."
        return render(request, 'games/guest/room_link.html', ctx, status=403)
    if match.status == 'active' and not seated:
        ctx['error'] = "Bu xonada öyin allaqaçon boşlangan — ikkala joy ham band."
        return render(request, 'games/guest/room_link.html', ctx, status=409)

    if request.method == 'POST':
        name, err = clean_name(request.POST.get('name'))
        if err:
            ctx['form_error'] = err
            ctx['name_value'] = request.POST.get('name', '')[:NAME_MAX]
            return render(request, 'games/guest/room_link.html', ctx, status=400)
        guest, err = get_or_create_guest(request, name)
        if err:
            ctx['form_error'] = err
            ctx['name_value'] = name
            return render(request, 'games/guest/room_link.html', ctx, status=429)
    elif not seated:
        ctx['name_value'] = guest.first_name if guest else ''
        return render(request, 'games/guest/room_link.html', ctx)

    # Öyinga: token faqat şu mehmon va şu öyin uçun
    token = external_api.issue_launch_token(guest, game)
    resp = redirect(_launch_url(game, token, code, _room_link(request, game, code)))
    resp['Cache-Control'] = 'no-store'
    return resp
