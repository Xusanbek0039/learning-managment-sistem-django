import json
import math
import random
import time
import hashlib

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse, HttpResponse, Http404
from django.utils import timezone
from django.conf import settings
from django.db.models import Avg, Max, Count, Q, Subquery, OuterRef
from django.core.paginator import Paginator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from django.urls import reverse

from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from .models import Game, Prompt, Competition, GameAttempt, WordRound, WordGameAttempt, WordSuggestion, CipherAttempt
from . import jumanji
from accounts.alphabet import to_new_alphabet
from accounts.models import CustomUser
from accounts.premium_deco import deco_classes
from accounts.security import get_user_agent, is_mobile_device
from . import external_api


# ============== STUDENT VIEWS ==============

RAPID_REENTRY_GRACE_SECONDS = 5


def _is_rapid_competition_reentry(game_session, competition_id):
    """Bir xil musobaqa tugmasining ketma-ket bosilganini aniqlaydi."""
    if not game_session or game_session.get('used') or not competition_id:
        return False
    if str(game_session.get('competition_id') or '') != str(competition_id):
        return False
    try:
        elapsed = time.time() - float(game_session.get('started_at', 0))
    except (TypeError, ValueError):
        return False
    return 0 <= elapsed <= RAPID_REENTRY_GRACE_SECONDS

@login_required
def games_list(request):
    from django.urls import reverse

    games = Game.objects.filter(is_active=True)
    now = timezone.now()

    # Tugagan, ammo coin berilmagan musobaqalarga coin beriş
    # (öçirib qöyilgan ustoz musobaqasida ham bron turgan bölsa — hisob-kitob qilinadi)
    for comp in (Competition.objects
                 .filter(coins_awarded=False, end_time__lt=now, game__is_active=True)
                 .filter(Q(is_active=True) | Q(prize_reserved__gt=0))
                 .select_related('game')):
        comp.award_competition_coins()

    # Faol yoki tez orada boşlanadigan musobaqalar â€” sahifaning tepasida çiqadi
    # Faqat foydalanuvçi auditoriyasiga mos musobaqalar körsatiladi
    comps = (Competition.objects
             .filter(is_active=True, end_time__gte=now, game__is_active=True)
             .filter(Competition.visible_q(request.user))
             .select_related('game')
             .order_by('start_time')
             .distinct())

    active_competitions = []
    for comp in comps:
        comp.can_play = comp.can_user_play(request.user)
        comp.used_attempts = comp.user_attempts_count(request.user)
        comp.remaining_attempts = max(0, comp.max_attempts - comp.used_attempts)
        if comp.game.game_type == 'word_builder':
            comp.play_url = reverse('games:word_game_play_competition', args=[comp.game.slug, comp.pk])
            comp.leaderboard_url = reverse('games:word_game_leaderboard', args=[comp.pk])
        elif comp.game.game_type == 'cipher':
            comp.play_url = reverse('games:cipher_play_competition', args=[comp.game.slug, comp.pk])
            comp.leaderboard_url = reverse('games:competition_leaderboard', args=[comp.pk])
        elif comp.game.game_type == 'external':
            comp.play_url = reverse('games:game_launch', args=[comp.game.slug])
            comp.leaderboard_url = reverse('games:competition_leaderboard', args=[comp.pk])
        elif comp.game.game_type == 'jumanji':
            # Jumanji jonli öyin: lobby boşqaruvçi tomonidan oçiladi.
            live = comp.jumanji_live_session()
            comp.jumanji_live = live
            comp.play_url = reverse('games:jumanji_room', args=[live.pk]) if live else ''
            comp.can_play = bool(live) and comp.is_user_allowed(request.user)
            comp.leaderboard_url = ''
        else:
            # Typing: musobaqa yaratilganda tanlangan körinişda ötadi (klassik yoki 2.0 poyga)
            url_name = 'games:game_play_v2_competition' if comp.is_v2 else 'games:game_play_competition'
            comp.play_url = reverse(url_name, args=[comp.game.slug, comp.pk])
            comp.leaderboard_url = reverse('games:competition_leaderboard', args=[comp.pk])
        comp.detail_url = reverse('games:game_detail', args=[comp.game.slug])
        active_competitions.append(comp)

    return render(request, 'games/student/games_list.html', {
        'games': games,
        # "Yoziş maşqi 2.0" röyxatda alohida karta bölib çiqadi
        'typing_games': [g for g in games if g.game_type == 'typing'],
        'active_competitions': active_competitions,
        'active_comp_count': sum(1 for c in active_competitions if c.status == 'active'),
    })


@login_required
def game_detail(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True)

    # Taşqi (External) öyin → launch sahifaga yönaltiriş
    if game.game_type == 'external':
        return redirect('games:game_launch', slug=game.slug)

    competitions = (game.competitions.filter(is_active=True)
                    .filter(Competition.visible_q(request.user))
                    .order_by('-start_time')
                    .distinct())
    for comp in competitions:
        # Musobaqa tugagan bölsa, coin beriş
        if comp.status == 'ended' and not comp.coins_awarded:
            comp.award_competition_coins()
        comp.can_play = comp.can_user_play(request.user)
        comp.used_attempts = comp.user_attempts_count(request.user)
        comp.remaining_attempts = max(0, comp.max_attempts - comp.used_attempts)

    if game.game_type == 'jumanji':
        # Jumanji'da uriniş yozuvi yöq — öyin jonli sessiyada keçadi.
        for comp in competitions:
            comp.live_session = comp.jumanji_live_session()
        return render(request, 'games/student/jumanji_detail.html', {
            'game': game,
            'competitions': competitions,
            'can_control': jumanji.can_control(request.user),
        })

    if game.game_type == 'cipher':
        from . import cipher_views
        return cipher_views.detail(request, game, competitions)

    if game.game_type == 'word_builder':
        user_attempts = WordGameAttempt.objects.filter(user=request.user, game=game).select_related('word_round').order_by('-created_at')[:10]
        user_attempts_count = WordGameAttempt.objects.filter(user=request.user, game=game).count()
        practice_count = WordGameAttempt.objects.filter(user=request.user, game=game, competition__isnull=True).count()
        best_practice = WordGameAttempt.objects.filter(
            user=request.user, game=game, competition__isnull=True
        ).order_by('-total_score').first()
        latest_word_ids = WordGameAttempt.objects.filter(
            game=game, user=OuterRef('user')
        ).order_by('-created_at').values('pk')[:1]
        all_attempts = WordGameAttempt.objects.filter(
            game=game,
            pk__in=Subquery(latest_word_ids)
        ).select_related('user', 'word_round').order_by('-created_at')[:20]

        return render(request, 'games/student/word_game_detail.html', {
            'game': game,
            'competitions': competitions,
            'user_attempts': user_attempts,
            'user_attempts_count': user_attempts_count,
            'practice_count': practice_count,
            'best_practice': best_practice,
            'all_attempts': all_attempts,
        })

    user_attempts = GameAttempt.objects.filter(user=request.user, game=game).order_by('-created_at')[:10]
    user_attempts_count = GameAttempt.objects.filter(user=request.user, game=game).count()
    practice_count = GameAttempt.objects.filter(user=request.user, game=game, competition__isnull=True).count()

    best_practice = GameAttempt.objects.filter(
        user=request.user, game=game, competition__isnull=True
    ).order_by('-score').first()

    latest_typing_ids = GameAttempt.objects.filter(
        game=game, user=OuterRef('user')
    ).order_by('-created_at').values('pk')[:1]
    all_attempts = GameAttempt.objects.filter(
        game=game,
        pk__in=Subquery(latest_typing_ids)
    ).select_related('user').order_by('-created_at')[:20]

    return render(request, 'games/student/game_detail.html', {
        'game': game,
        'competitions': competitions,
        'user_attempts': user_attempts,
        'user_attempts_count': user_attempts_count,
        'practice_count': practice_count,
        'best_practice': best_practice,
        'all_attempts': all_attempts,
        'is_mobile': is_mobile_device(get_user_agent(request)),
    })


@login_required
def game_launch(request, slug):
    """
    Taşqi (external) tipidagi öyinni oçiş.

    URL aniqlaş tartibi:
      1. config.external_url      → taşqi serverdagi töliq URL (boşqa domain ham bölişi mumkin)
      2. config.builtin           → LMS'ning içki static papkasidagi öyin (masalan: 'şaşka')
                                    → /static/games/<builtin>/index.html
      3. slug nomi bilan papka    → /static/games/<slug>/index.html (avto-detect)

    HMAC-imzolangan launch token URL'ga qöşiladi, öyin uni
    `/api/v1/games/external/verify/` orqali tekşiradi va natijani
    `/api/v1/games/external/result/` orqali yuboradi.
    """
    from django.conf import settings as dj_settings
    from django.contrib.staticfiles import finders
    import os as _os

    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='external')

    cfg = game.config or {}

    external_url = (cfg.get('external_url') or '').strip()
    if not external_url:
        builtin = (cfg.get('builtin') or game.slug).strip()
        static_rel = f"games/{builtin}/index.html"
        # Static fayl mavjudligini tekşiriş:
        #   1) avval source 'static/' kataloglaridan (finders)
        #   2) keyin esa STATIC_ROOT'dan (collectstatic çiqişi — production)
        found = finders.find(static_rel)
        if not found:
            static_root_path = _os.path.join(str(dj_settings.STATIC_ROOT or ''), *static_rel.split('/'))
            if static_root_path and _os.path.exists(static_root_path):
                found = static_root_path
        if not found:
            messages.error(
                request,
                f"Öyin fayli topilmadi: static/{static_rel}. "
                f"Production'da 'python manage.py collectstatic --noinput' işga tuşiring "
                f"yoki config.external_url ga töliq URL körsating."
            )
            return redirect('games:games_list')
        # Nisbiy URL — http/https va host masalasini umuman tuğdirmaydi (reverse-proxy uçun xavfsiz)
        external_url = f"{dj_settings.STATIC_URL}{static_rel}"

    token = external_api.issue_launch_token(request.user, game)
    # Taşqi URL absolyut bölsa (boşqa domain), nisbiy api_base işlamaydi → absolyut beramiz
    is_absolute_ext = external_url.startswith('http://') or external_url.startswith('https://')
    if is_absolute_ext:
        host_base = f"{request.scheme}://{request.get_host()}"
        api_base = f"{host_base}/api/v1/games/external"
        return_url = f"{host_base}/games/"
    else:
        api_base = "/api/v1/games/external"
        return_url = "/games/"

    # Musobaqa (ixtiyoriy) — ?competition_id=... orqali
    competition_id = request.GET.get('competition_id', '').strip()

    # Musobaqada urinişlar tugaganini tekşiriş
    if competition_id:
        try:
            comp_check = game.competitions.filter(pk=int(competition_id), is_active=True).first()
        except (TypeError, ValueError):
            comp_check = None
        if comp_check and not comp_check.is_user_allowed(request.user):
            messages.warning(request, f"'{comp_check.title}' musobaqasi siz uçun möljallanmagan.")
            return redirect('games:game_detail', slug=slug)
        if comp_check:
            used = comp_check.user_attempts_count(request.user)
            if comp_check.status == 'ended':
                messages.info(request, f"'{comp_check.title}' musobaqasi tugagan.")
                return redirect('games:game_detail', slug=slug)
            if comp_check.status == 'upcoming':
                messages.info(request, f"'{comp_check.title}' musobaqasi hali boşlanmagan.")
                return redirect('games:game_detail', slug=slug)
            if not comp_check.can_user_play(request.user):
                messages.warning(
                    request,
                    f"'{comp_check.title}' musobaqasida urinişlar tugadi "
                    f"({used}/{comp_check.max_attempts})."
                )
                return redirect('games:game_detail', slug=slug)

    sep = '&' if '?' in external_url else '?'
    launch_url = (
        f"{external_url}{sep}token={token}"
        f"&game={game.slug}"
        f"&api_base={api_base}"
        f"&return_url={return_url}"
    )
    if competition_id:
        launch_url += f"&competition_id={competition_id}"
    # Döst taklifi: /games/<slug>/launch/?room=KOD — öyin oçilişi bilan xonaga qöşiliş taklif qilinadi
    room_code = (request.GET.get('room') or '').strip().upper()
    if room_code and room_code.isalnum() and len(room_code) <= 8:
        launch_url += f"&room={room_code}"

    embed_mode = (cfg.get('embed_mode') or 'iframe').lower()
    if embed_mode == 'redirect':
        return redirect(launch_url)

    # iframe rejimi (default)
    user_attempts = GameAttempt.objects.filter(
        user=request.user, game=game
    ).order_by('-created_at')[:10]
    best = GameAttempt.objects.filter(
        user=request.user, game=game
    ).order_by('-score').first()

    # Faol musobaqalar (board games uçun ham işlaydi)
    from django.utils import timezone
    active_competitions = game.competitions.filter(
        is_active=True, start_time__lte=timezone.now(), end_time__gte=timezone.now()
    ).filter(Competition.visible_q(request.user)).order_by('end_time').distinct()

    return render(request, 'games/student/external_game_embed.html', {
        'game': game,
        'launch_url': launch_url,
        'user_attempts': user_attempts,
        'best': best,
        'active_competitions': active_competitions,
        'current_competition_id': competition_id,
    })


TYPING_UI_TEMPLATES = {
    'classic': 'games/student/game_play.html',
    'v2': 'games/student/game_play_v2.html',
}
TYPING_LEVELS = ('easy', 'medium', 'hard')


@login_required
def game_play(request, slug, competition_id=None, ui='classic'):
    """Typing öyini. Ikki köriniş bir xil sessiya/token/submit kontraktiga ega:
    'classic' — eski maşq, 'v2' — "Yoziş maşqi 2.0" (lenta + poyga)."""
    game = get_object_or_404(Game, slug=slug, is_active=True)
    if ui not in TYPING_UI_TEMPLATES:
        ui = 'classic'

    if game.game_type == 'word_builder':
        if competition_id:
            return redirect('games:word_game_play_competition', slug=slug, competition_id=competition_id)
        return redirect('games:word_game_play', slug=slug)
    if game.game_type == 'cipher':
        if competition_id:
            return redirect('games:cipher_play_competition', slug=slug, competition_id=competition_id)
        return redirect('games:cipher_play', slug=slug)

    competition = None

    # AVVAL: taşlab ketilgan sessiyani saqlaş (orqaga tugmasi himoyasi)
    session_key = f'game_session_{game.slug}'
    old_session = request.session.get(session_key)
    rapid_reentry = _is_rapid_competition_reentry(old_session, competition_id)
    if (old_session and not old_session.get('used')
            and old_session.get('competition_id') and not rapid_reentry):
        old_prompt_id = old_session.get('prompt_id')
        old_comp_id = old_session.get('competition_id')
        old_started = old_session.get('started_at', 0)
        try:
            old_prompt = Prompt.objects.get(pk=old_prompt_id)
            old_comp = Competition.objects.get(pk=old_comp_id)
            GameAttempt.objects.create(
                user=request.user,
                game=game,
                competition=old_comp,
                prompt=old_prompt,
                typed_text='',
                time_spent=round(time.time() - old_started, 2),
                wpm=0,
                accuracy=0,
                score=0,
                ui_version=old_session.get('ui', 'classic'),
            )
        except (Prompt.DoesNotExist, Competition.DoesNotExist):
            pass
        old_session['used'] = True
        request.session[session_key] = old_session
        request.session.modified = True

    # KEYIN: tekşiriş
    if competition_id:
        competition = get_object_or_404(Competition, pk=competition_id, game=game)
        # Musobaqa faqat özining körinişida öynaladi — reyting bir xil şaroitda bölsin.
        expected_ui = 'v2' if competition.is_v2 else 'classic'
        if ui != expected_ui:
            url_name = 'games:game_play_v2_competition' if expected_ui == 'v2' else 'games:game_play_competition'
            return redirect(url_name, slug=slug, competition_id=competition.pk)
        if not competition.can_user_play(request.user):
            if not competition.is_user_allowed(request.user):
                messages.warning(request, "Bu musobaqa siz uçun möljallanmagan.")
            elif competition.status == 'upcoming':
                messages.info(request, "Musobaqa hali boşlanmagan!")
            elif competition.status == 'ended':
                messages.info(request, "Musobaqa tugagan!")
            else:
                messages.info(request, "Urinişlaringiz tugadi!")
            return redirect('games:game_detail', slug=slug)

        # 📵 Musobaqada faqat kompyuter/noutbukda qatnaşiş mumkin.
        # Telefon va planşet (mobil qurilma) taqiqlanadi; maşq rejimi oçiq.
        if is_mobile_device(get_user_agent(request)):
            messages.warning(
                request,
                "Musobaqada faqat kompyuter yoki noutbukda qatnaşiş mumkin. "
                "Telefon va planşetda musobaqa yopiq — maşq rejimidan foydalaning."
            )
            return redirect('games:game_detail', slug=slug)

    config = game.config or {}

    if rapid_reentry:
        # Tez qayta bosilganda öşa sessiya va matnni davom ettiramiz:
        # uriniş kamaymaydi va yangi matn tanlab oliş imkoni ham bölmaydi.
        prompt = get_object_or_404(Prompt, pk=old_session.get('prompt_id'), game=game)
        game_token = old_session.get('token', '')
        hmac_key = old_session.get('hmac_key', '')
    else:
        # Matn pooli: musobaqa — maxsus tanlangan yoki "Musobaqa" rejimidagi matnlar;
        # maşq — faqat "Maşq" yoki "Ikkalasi" rejimidagi matnlar.
        level = request.GET.get('level', '')
        if competition:
            prompts = list(competition.get_prompt_pool())
        else:
            prompts = list(game.practice_prompts())
            # Daraja tanlansa — şu darajadagi matnlar; bölmasa butun pool.
            if level in TYPING_LEVELS:
                prompts = [p for p in prompts if p.difficulty == level] or prompts

        if not prompts:
            if competition:
                messages.error(request, "Bu musobaqa uçun matnlar belgilanmagan. Administratorga murojaat qiling.")
            else:
                messages.error(request, "Bu öyin uçun maşq matnlari mavjud emas!")
            return redirect('games:game_detail', slug=slug)

        prompt = random.choice(prompts)
        game_token = hashlib.sha256(f'{request.user.pk}-{prompt.pk}-{time.time()}-{random.random()}'.encode()).hexdigest()[:32]

        # HMAC kalitini yaratiş (har bir sessiya uçun unikal)
        hmac_key = hashlib.sha256(f'{settings.SECRET_KEY[:16]}-{game_token}'.encode()).hexdigest()[:32]

        request.session[session_key] = {
            'token': game_token,
            'hmac_key': hmac_key,
            'prompt_id': prompt.pk,
            'prompt_word_count': len(prompt.text.split()),
            'competition_id': competition.pk if competition else None,
            'started_at': time.time(),
            'used': False,
            'ui': ui,
        }

    context = {
        'game': game,
        'prompt': prompt,
        'competition': competition,
        'config': json.dumps(config),
        'game_token': game_token,
        'hmac_key': hmac_key,
    }
    if ui == 'v2':
        best = (GameAttempt.objects
                .filter(user=request.user, game=game, competition__isnull=True)
                .aggregate(wpm=Max('wpm'))['wpm'])
        context.update({
            'best_wpm': round(best or 0),
            'practice_prompt_count': game.practice_prompts().count(),
            'level': prompt.difficulty,
        })
    return render(request, TYPING_UI_TEMPLATES[ui], context)


MAX_HUMAN_WPM = 180
MIN_SECONDS_PER_WORD = 0.15
MIN_GAME_SECONDS = 3


@login_required
@require_POST
def game_submit(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True)

    prompt_id = request.POST.get('prompt_id')
    competition_id = request.POST.get('competition_id')
    typed_text = request.POST.get('typed_text', '')
    game_token = request.POST.get('game_token', '')

    session_key = f'game_session_{game.slug}'
    game_session = request.session.get(session_key)

    if not game_session:
        return JsonResponse({'error': "Öyin sessiyasi topilmadi. Iltimos qaytadan boşlang."}, status=403)

    if game_session.get('used'):
        return JsonResponse({'error': "Bu öyin sessiyasi allaqaçon işlatilgan."}, status=403)

    # 🔒 Rate limiting - kamida 5 soniya oraliğida yuboriş mumkin
    rate_key = f'game_rate_{request.user.pk}'
    last_submit_time = request.session.get(rate_key, 0)
    if time.time() - last_submit_time < 5:
        return JsonResponse({'error': "Juda tez uriniş! Biroz kuting."}, status=429)

    if game_session.get('token') != game_token:
        return JsonResponse({'error': "Notöğri sessiya tokeni."}, status=403)

    if str(game_session.get('prompt_id')) != str(prompt_id):
        return JsonResponse({'error': "Topşiriq mos kelmadi."}, status=403)

    session_comp_id = game_session.get('competition_id')
    if str(session_comp_id or '') != str(competition_id or ''):
        return JsonResponse({'error': "Musobaqa mos kelmadi."}, status=403)

    server_started_at = game_session.get('started_at', 0)
    server_elapsed = time.time() - server_started_at
    time_spent = max(server_elapsed, MIN_GAME_SECONDS)

    game_session['used'] = True
    request.session[session_key] = game_session
    request.session.modified = True

    prompt = get_object_or_404(Prompt, pk=prompt_id, game=game)
    competition = None

    if competition_id:
        competition = get_object_or_404(Competition, pk=competition_id, game=game)
        if not competition.can_user_play(request.user):
            return JsonResponse({'error': "Siz bu musobaqada iştirok eta olmaysiz!"}, status=403)

        # 📵 Musobaqa telefon/planshetda taqiqlangan.
        # Server UA + mijoz sensori (iPad "desktop rejimi" UA'ni yaşiradi) böyiça bloklaymiz.
        client_touch = request.POST.get('is_touch') == '1'
        if is_mobile_device(get_user_agent(request)) or client_touch:
            return JsonResponse(
                {'error': "Musobaqada faqat kompyuter yoki noutbukda qatnaşiş mumkin."},
                status=403,
            )

    original_words = prompt.text.split()
    typed_words = typed_text.split()

    import re
    def _normalize_apostrophes(s):
        return re.sub(r"['\u2018\u2019\u02BC\u0027`]", '`', to_new_alphabet(s))

    correct = 0
    total = len(original_words)
    for i, word in enumerate(original_words):
        if i < len(typed_words) and _normalize_apostrophes(typed_words[i]) == _normalize_apostrophes(word):
            correct += 1

    accuracy = (correct / total * 100) if total > 0 else 0

    # 2.0 qat'iy rejimda xato söz ötkazilmaydi — söz aniqligi deyarli doim 100%.
    # Xatolarni tugmalar aniqligi körsatadi; ikkalasidan KIÇIGI olinadi, şuning uçun
    # yuqori raqam yuboriş ball bermaydi (söz aniqligi çegara bölib qoladi).
    if game_session.get('ui') == 'v2':
        try:
            key_accuracy = min(100.0, max(0.0, float(request.POST.get('key_accuracy', 100))))
        except (TypeError, ValueError):
            key_accuracy = 100.0
        accuracy = min(accuracy, key_accuracy)

    min_realistic_time = total * MIN_SECONDS_PER_WORD
    if time_spent < min_realistic_time:
        time_spent = min_realistic_time

    minutes = time_spent / 60 if time_spent > 0 else 0.01
    wpm = len(typed_words) / minutes if minutes > 0 else 0

    if wpm > MAX_HUMAN_WPM:
        wpm = MAX_HUMAN_WPM

    score = round(wpm * (accuracy / 100), 2)
    
    # Maksimal ball çegarasi
    max_possible = MAX_HUMAN_WPM * 1.0
    if score > max_possible:
        score = max_possible

    attempt = GameAttempt.objects.create(
        user=request.user,
        game=game,
        competition=competition,
        prompt=prompt,
        typed_text=typed_text,
        time_spent=round(time_spent, 2),
        wpm=round(wpm, 2),
        accuracy=round(accuracy, 2),
        score=score,
        ui_version=game_session.get('ui', 'classic'),
    )

    # 🔒 Rate limit vaqtini saqlaş
    request.session[rate_key] = time.time()
    request.session.modified = True

    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({
            'success': True,
            'wpm': attempt.wpm,
            'accuracy': attempt.accuracy,
            'score': attempt.score,
            'time_spent': attempt.time_spent,
            'attempt_id': attempt.id,
        })

    messages.success(request, f"Natija saqlandi! WPM: {attempt.wpm}, Aniqlik: {attempt.accuracy}%")
    return redirect('games:game_detail', slug=slug)


RESULT_MODES = (
    ('practice', 'Maşq'),
    ('competition', 'Musobaqa'),
    ('v2', 'Yoziş maşqi 2.0'),
    ('room', 'Şeriklar bilan'),
)


class _RoomResult:
    """Xona poygasi natijasini umumiy natijalar röyxatiga moslaş."""
    result_type = 'room'
    competition = None

    def __init__(self, entry):
        room = entry.room
        self.entry, self.room, self.user, self.game = entry, room, entry.user, room.game
        self.wpm, self.accuracy = entry.wpm, entry.accuracy
        self.time_spent = entry.finish_seconds or 0
        self.place, self.payout = entry.place, entry.payout
        self.score = f"{entry.place}-örin" if entry.place else '—'
        self.created_at = room.finished_at or room.created_at
        self.mode_label = f"Xona {room.code}"


def _collect_my_results(user, game_filter, mode_filter):
    from .models import TypingRoomPlayer

    typing_qs = GameAttempt.objects.filter(user=user).select_related('user', 'game', 'competition', 'prompt')
    word_qs = WordGameAttempt.objects.filter(user=user).select_related('user', 'game', 'competition', 'word_round')
    cipher_qs = CipherAttempt.objects.filter(user=user).select_related('user', 'game', 'competition', 'puzzle')
    room_qs = (TypingRoomPlayer.objects.filter(user=user, room__status='finished')
               .select_related('user', 'room', 'room__game'))

    if game_filter:
        typing_qs = typing_qs.filter(game_id=game_filter)
        word_qs = word_qs.filter(game_id=game_filter)
        cipher_qs = cipher_qs.filter(game_id=game_filter)
        room_qs = room_qs.filter(room__game_id=game_filter)
    if mode_filter == 'practice':
        typing_qs = typing_qs.filter(competition__isnull=True)
        word_qs = word_qs.filter(competition__isnull=True)
        cipher_qs = cipher_qs.filter(competition__isnull=True)
        room_qs = room_qs.none()
    elif mode_filter == 'competition':
        typing_qs = typing_qs.filter(competition__isnull=False)
        word_qs = word_qs.filter(competition__isnull=False)
        cipher_qs = cipher_qs.filter(competition__isnull=False)
        room_qs = room_qs.none()
    elif mode_filter == 'v2':
        typing_qs = typing_qs.filter(ui_version='v2')
        word_qs = word_qs.none()
        cipher_qs = cipher_qs.none()
        room_qs = room_qs.none()
    elif mode_filter == 'room':
        typing_qs = typing_qs.none()
        word_qs = word_qs.none()
        cipher_qs = cipher_qs.none()

    all_results = []
    for a in typing_qs:
        a.result_type = 'typing'
        all_results.append(a)
    for a in word_qs:
        a.result_type = 'word_builder'
        all_results.append(a)
    for a in cipher_qs:
        a.result_type = 'cipher'
        all_results.append(a)
    all_results.extend(_RoomResult(e) for e in room_qs)
    all_results.sort(key=lambda x: x.created_at, reverse=True)
    return all_results


@login_required
def my_results(request):
    game_filter = request.GET.get('game')
    mode_filter = request.GET.get('mode')
    all_results = _collect_my_results(request.user, game_filter, mode_filter)

    paginator = Paginator(all_results, 20)
    attempts_page = paginator.get_page(request.GET.get('page'))

    return render(request, 'games/student/my_results.html', {
        'attempts': attempts_page,
        'games': Game.objects.filter(is_active=True),
        'game_filter': game_filter,
        'mode_filter': mode_filter,
        'result_modes': RESULT_MODES,
    })


@login_required
def competition_leaderboard(request, competition_id):
    competition = get_object_or_404(Competition, pk=competition_id)

    # Musobaqa tugagan bölsa, coin beriş
    if competition.status == 'ended' and not competition.coins_awarded:
        competition.award_competition_coins()

    # Board game (shaxmat/shashka) — agregat reyting
    engine = (competition.game.config or {}).get('engine', '')
    is_board = competition.game.game_type == 'external' and engine in ('chess', 'checkers')

    if is_board:
        all_attempts = GameAttempt.objects.filter(
            competition=competition
        ).select_related('user').order_by('user_id', '-created_at')

        # Foydalanuvçi böyiça agregatsiya: ğalaba/durang/mağlubiyat + ball + vaqt
        agg = {}
        for a in all_attempts:
            u = agg.setdefault(a.user_id, {
                'user': a.user,
                'played': 0, 'wins': 0, 'draws': 0, 'losses': 0,
                'score': 0.0, 'time_spent': 0.0, 'last_at': None,
            })
            u['played'] += 1
            if a.accuracy >= 100:
                u['wins'] += 1
            elif a.accuracy <= 0:
                u['losses'] += 1
            else:
                u['draws'] += 1
            u['score'] += float(a.score or 0)
            u['time_spent'] += float(a.time_spent or 0)
            if not u['last_at'] or a.created_at > u['last_at']:
                u['last_at'] = a.created_at

        # Reyting: ğalabalar > umumiy ball > durang > kam vaqt
        ranked_list = sorted(
            agg.values(),
            key=lambda x: (-x['wins'], -x['score'], -x['draws'], x['time_spent'])
        )

        # Template bilan moslaş uçun har bir yozuvni "attempt-like" obyektga aylantiramiz
        class _Row:
            __slots__ = ('user', 'rank', 'score', 'wins', 'losses', 'draws', 'played', 'time_spent', 'win_rate', 'accuracy')
            def __init__(self, **kw):
                for k, v in kw.items(): setattr(self, k, v)

        ranked = []
        for i, r in enumerate(ranked_list, start=1):
            wr = round((r['wins'] / r['played']) * 100, 1) if r['played'] else 0
            ranked.append(_Row(
                user=r['user'], rank=i,
                score=round(r['score'], 1),
                wins=r['wins'], losses=r['losses'], draws=r['draws'],
                played=r['played'], time_spent=round(r['time_spent'], 1),
                win_rate=wr, accuracy=wr,  # accuracy = win_rate (template uçun)
            ))

        return render(request, 'games/student/leaderboard.html', {
            'competition': competition,
            'attempts': ranked,
            'is_board': True,
        })

    all_attempts = GameAttempt.objects.filter(competition=competition).select_related('user').order_by('-score', '-accuracy', 'time_spent')

    seen_users = set()
    ranked = []
    for attempt in all_attempts:
        if attempt.user_id not in seen_users:
            seen_users.add(attempt.user_id)
            attempt.rank = len(ranked) + 1
            ranked.append(attempt)

    return render(request, 'games/student/leaderboard.html', {
        'competition': competition,
        'attempts': ranked,
        'is_board': False,
    })


@login_required
def competition_leaderboard_api(request, competition_id):
    """Live JSON API for competition leaderboard — returns ranked participants.

    Handles all three modes:
      - Board games (chess/checkers): aggregated wins/draws/losses
      - Word Builder: total_score / found_count / time
      - Typing (default): score / wpm / accuracy
    """
    competition = get_object_or_404(Competition, pk=competition_id)

    if competition.status == 'ended' and not competition.coins_awarded:
        competition.award_competition_coins()

    engine = (competition.game.config or {}).get('engine', '')
    is_board = competition.game.game_type == 'external' and engine in ('chess', 'checkers')
    is_word = competition.game.game_type == 'word_builder'
    is_cipher = competition.game.game_type == 'cipher'

    participants = []

    if is_board:
        all_attempts = GameAttempt.objects.filter(
            competition=competition
        ).select_related('user').order_by('user_id', '-created_at')

        agg = {}
        for a in all_attempts:
            u = agg.setdefault(a.user_id, {
                'user': a.user,
                'played': 0, 'wins': 0, 'draws': 0, 'losses': 0,
                'score': 0.0, 'time_spent': 0.0, 'last_at': None,
            })
            u['played'] += 1
            if a.accuracy >= 100:
                u['wins'] += 1
            elif a.accuracy <= 0:
                u['losses'] += 1
            else:
                u['draws'] += 1
            u['score'] += float(a.score or 0)
            u['time_spent'] += float(a.time_spent or 0)
            if not u['last_at'] or a.created_at > u['last_at']:
                u['last_at'] = a.created_at

        ranked_list = sorted(
            agg.values(),
            key=lambda x: (-x['wins'], -x['score'], -x['draws'], x['time_spent'])
        )
        for i, r in enumerate(ranked_list, start=1):
            u = r['user']
            wr = round((r['wins'] / r['played']) * 100, 1) if r['played'] else 0
            participants.append({
                'rank': i,
                'user_id': u.pk,
                'is_you': u.pk == request.user.pk,
                'full_name': u.full_name,
                'username': u.username,
                'initials': u.get_initials(),
                'photo': u.photo.url if u.photo else None,
                'is_premium': getattr(u, 'is_premium', False),
                'deco': deco_classes(u),
                'primary': round(r['score'], 1),
                'stats': {
                    'wins': r['wins'],
                    'draws': r['draws'],
                    'losses': r['losses'],
                    'played': r['played'],
                    'win_rate': wr,
                    'time_spent': round(r['time_spent'], 1),
                },
                'last_at': r['last_at'].isoformat() if r['last_at'] else None,
            })

    elif is_word:
        all_attempts = WordGameAttempt.objects.filter(
            competition=competition
        ).select_related('user').order_by('-total_score', 'time_spent')

        seen = set()
        rank = 0
        for a in all_attempts:
            if a.user_id in seen:
                continue
            seen.add(a.user_id)
            rank += 1
            u = a.user
            participants.append({
                'rank': rank,
                'user_id': u.pk,
                'is_you': u.pk == request.user.pk,
                'full_name': u.full_name,
                'username': u.username,
                'initials': u.get_initials(),
                'photo': u.photo.url if u.photo else None,
                'is_premium': getattr(u, 'is_premium', False),
                'deco': deco_classes(u),
                'primary': round(float(a.total_score or 0), 1),
                'stats': {
                    'words': a.found_count,
                    'time_spent': round(float(a.time_spent or 0), 1),
                },
                'last_at': a.created_at.isoformat() if a.created_at else None,
            })

    elif is_cipher:
        for rank, a in enumerate(competition.ranked_attempts(), start=1):
            u = a.user
            participants.append({
                'rank': rank,
                'user_id': u.pk,
                'is_you': u.pk == request.user.pk,
                'full_name': u.full_name,
                'username': u.username,
                'initials': u.get_initials(),
                'photo': u.photo.url if u.photo else None,
                'is_premium': getattr(u, 'is_premium', False),
                'deco': deco_classes(u),
                'primary': round(float(a.score or 0), 1),
                'stats': {
                    'solved': a.solved,
                    'hints': a.hints_used,
                    'time_spent': round(float(a.time_spent or 0), 1),
                },
                'last_at': a.created_at.isoformat() if a.created_at else None,
            })

    else:
        all_attempts = GameAttempt.objects.filter(
            competition=competition
        ).select_related('user').order_by('-score', '-accuracy', 'time_spent')

        seen = set()
        rank = 0
        for a in all_attempts:
            if a.user_id in seen:
                continue
            seen.add(a.user_id)
            rank += 1
            u = a.user
            participants.append({
                'rank': rank,
                'user_id': u.pk,
                'is_you': u.pk == request.user.pk,
                'full_name': u.full_name,
                'username': u.username,
                'initials': u.get_initials(),
                'photo': u.photo.url if u.photo else None,
                'is_premium': getattr(u, 'is_premium', False),
                'deco': deco_classes(u),
                'primary': round(float(a.score or 0), 1),
                'stats': {
                    'wpm': round(float(a.wpm or 0), 1),
                    'accuracy': round(float(a.accuracy or 0), 1),
                    'time_spent': round(float(a.time_spent or 0), 1),
                },
                'last_at': a.created_at.isoformat() if a.created_at else None,
            })

    if is_board:
        mode = 'board'
        primary_label = 'Ball'
    elif is_word:
        mode = 'word'
        primary_label = 'Ball'
    elif is_cipher:
        mode = 'cipher'
        primary_label = 'Ball'
    else:
        mode = 'typing'
        primary_label = 'Ball'

    your_rank = None
    for p in participants:
        if p['is_you']:
            your_rank = p['rank']
            break

    now = timezone.now()
    if competition.status == 'upcoming':
        seconds_remaining = int((competition.start_time - now).total_seconds())
    elif competition.status == 'active':
        seconds_remaining = int((competition.end_time - now).total_seconds())
    else:
        seconds_remaining = 0

    return JsonResponse({
        'competition': {
            'id': competition.pk,
            'title': competition.title,
            'game_title': competition.game.title,
            'game_slug': competition.game.slug,
            'status': competition.status,
            'status_display': competition.status_display,
            'start_time': competition.start_time.isoformat(),
            'end_time': competition.end_time.isoformat(),
            'seconds_remaining': max(0, seconds_remaining),
            'coin_1st': competition.coin_1st,
            'coin_2nd': competition.coin_2nd,
            'coin_3rd': competition.coin_3rd,
        },
        'mode': mode,
        'primary_label': primary_label,
        'total_participants': len(participants),
        'your_rank': your_rank,
        'participants': participants,
        'server_time': now.isoformat(),
    })


# ============== ADMIN VIEWS ==============

@login_required
def admin_games(request):
    if not request.user.is_admin:
        return redirect('home')
    games = Game.objects.all()
    return render(request, 'games/admin/games_list.html', {'games': games})


@login_required
def admin_game_add(request):
    if not request.user.is_admin:
        return redirect('home')

    if request.method == 'POST':
        title = request.POST.get('title')
        slug = request.POST.get('slug')
        description = request.POST.get('description', '')
        game_type = request.POST.get('game_type', 'typing')
        icon = request.POST.get('icon', 'bi-controller')
        config_str = request.POST.get('config', '{}')
        is_active = 'is_active' in request.POST

        try:
            config = json.loads(config_str) if config_str.strip() else {}
        except json.JSONDecodeError:
            config = {}

        if title and slug:
            Game.objects.create(
                title=title, slug=slug, description=description,
                game_type=game_type, icon=icon, config=config, is_active=is_active,
            )
            messages.success(request, "Öyin qöşildi!")
            return redirect('games:admin_games')
        else:
            messages.error(request, "Barça maydonlarni töldiring!")

    return render(request, 'games/admin/game_form.html', {'title_page': "Öyin qöşiş"})


@login_required
def admin_game_edit(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=pk)

    if request.method == 'POST':
        game.title = request.POST.get('title', game.title)
        game.slug = request.POST.get('slug', game.slug)
        game.description = request.POST.get('description', '')
        game.game_type = request.POST.get('game_type', 'typing')
        game.icon = request.POST.get('icon', 'bi-controller')
        game.is_active = 'is_active' in request.POST

        config_str = request.POST.get('config', '{}')
        try:
            game.config = json.loads(config_str) if config_str.strip() else {}
        except json.JSONDecodeError:
            game.config = {}

        game.save()
        messages.success(request, "Öyin yangilandi!")
        return redirect('games:admin_games')

    return render(request, 'games/admin/game_form.html', {'title_page': "Öyinni tahrirlaş", 'game': game})


@login_required
def admin_game_delete(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=pk)
    if request.method == 'POST':
        game.delete()
        messages.success(request, "Öyin öçirildi!")
        return redirect('games:admin_games')

    return render(request, 'games/admin/game_delete.html', {'game': game})


@login_required
@require_POST
def admin_game_toggle(request, pk):
    """Öyinni bir bosişda yoqish/öchirish.

    Öçirilgan öyin (is_active=False) öquvçilarga butunlay yopiladi:
    röyxatda çiqmaydi, detail/launch/play/submit sahifalari 404 qaytaradi.
    """
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=pk)
    game.is_active = not game.is_active
    game.save(update_fields=['is_active'])

    if game.is_active:
        messages.success(request, f"«{game.title}» yoqildi — öquvçilarga oçiq.")
    else:
        messages.warning(request, f"«{game.title}» öçirildi — öquvçilar kira olmaydi.")
    return redirect('games:admin_games')


# ---- Prompts ----

VALID_PROMPT_USAGES = {'practice', 'competition', 'both'}
VALID_PROMPT_DIFFICULTIES = {'easy', 'medium', 'hard'}


@login_required
def admin_prompts(request, game_pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)
    prompts = game.prompts.all()

    # Filtrlar
    usage = request.GET.get('usage', '')
    difficulty = request.GET.get('difficulty', '')
    q = request.GET.get('q', '').strip()

    if usage in VALID_PROMPT_USAGES:
        prompts = prompts.filter(usage=usage)
    if difficulty in VALID_PROMPT_DIFFICULTIES:
        prompts = prompts.filter(difficulty=difficulty)
    if q:
        prompts = prompts.filter(text__icontains=q)

    stats = {
        'total': game.prompts.count(),
        'practice': game.prompts.filter(usage__in=['practice', 'both']).count(),
        'competition': game.prompts.filter(usage__in=['competition', 'both']).count(),
        'active': game.prompts.filter(is_active=True).count(),
    }

    return render(request, 'games/admin/prompts_list.html', {
        'game': game,
        'prompts': prompts,
        'stats': stats,
        'current_usage': usage,
        'current_difficulty': difficulty,
        'search_query': q,
    })


@login_required
def admin_prompt_add(request, game_pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)

    if request.method == 'POST':
        text = request.POST.get('text', '').strip()
        difficulty = request.POST.get('difficulty', 'medium')
        usage = request.POST.get('usage', 'practice')
        order = request.POST.get('order', 0)
        is_active = 'is_active' in request.POST

        if usage not in VALID_PROMPT_USAGES:
            usage = 'practice'
        if difficulty not in VALID_PROMPT_DIFFICULTIES:
            difficulty = 'medium'

        if text:
            try:
                order = int(order)
            except (TypeError, ValueError):
                order = 0
            Prompt.objects.create(
                game=game, text=text, difficulty=difficulty,
                usage=usage, order=order, is_active=is_active,
            )
            messages.success(request, "Topşiriq qöşildi!")
            return redirect('games:admin_prompts', game_pk=game.pk)
        else:
            messages.error(request, "Matn kiritiş şart!")

    return render(request, 'games/admin/prompt_form.html', {'game': game, 'title_page': "Topşiriq qöşiş"})


@login_required
def admin_prompt_edit(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    prompt = get_object_or_404(Prompt, pk=pk)

    if request.method == 'POST':
        prompt.text = request.POST.get('text', prompt.text).strip() or prompt.text
        difficulty = request.POST.get('difficulty', 'medium')
        usage = request.POST.get('usage', prompt.usage)
        prompt.difficulty = difficulty if difficulty in VALID_PROMPT_DIFFICULTIES else 'medium'
        prompt.usage = usage if usage in VALID_PROMPT_USAGES else prompt.usage
        try:
            prompt.order = int(request.POST.get('order', 0))
        except (TypeError, ValueError):
            prompt.order = 0
        prompt.is_active = 'is_active' in request.POST
        prompt.save()
        messages.success(request, "Topşiriq yangilandi!")
        return redirect('games:admin_prompts', game_pk=prompt.game.pk)

    return render(request, 'games/admin/prompt_form.html', {
        'game': prompt.game, 'prompt': prompt, 'title_page': "Topşiriqni tahrirlaş"
    })


# ---- Prompts: Excel import / export ----

PROMPT_XLSX_HEADERS = ['Matn', 'Qiyinlik', 'Rejim', 'Faol', 'Tartib']
PROMPT_DIFFICULTY_MAP = {'oson': 'easy', "örta": 'medium', 'orta': 'medium', "örta": 'medium', 'qiyin': 'hard'}
PROMPT_USAGE_MAP = {'maşq': 'practice', 'mashq': 'practice', 'musobaqa': 'competition', 'ikkalasi': 'both'}
PROMPT_DIFFICULTY_LABELS = {'easy': 'Oson', 'medium': "Örta", 'hard': 'Qiyin'}
PROMPT_USAGE_LABELS = {'practice': 'Maşq', 'competition': 'Musobaqa', 'both': 'Ikkalasi'}


def _prompt_xlsx_workbook(title):
    """Sarlavha va ustun stillari bilan yangi workbook."""
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.utils import get_column_letter

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = title[:31] if title else 'Matnlar'

    header_fill = PatternFill(start_color='6366F1', end_color='6366F1', fill_type='solid')
    header_font = Font(color='FFFFFF', bold=True, size=11)

    for col, header in enumerate(PROMPT_XLSX_HEADERS, start=1):
        cell = ws.cell(row=1, column=col, value=header)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center')

    widths = [80, 14, 14, 10, 10]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = 'A2'
    return wb, ws


def _add_prompt_sheet_validation(ws, max_row=1000):
    """Qiyinlik / Rejim / Faol ustunlariga dropdown validatsiya."""
    from openpyxl.worksheet.datavalidation import DataValidation

    dv_diff = DataValidation(type='list', formula1='"Oson,Örta,Qiyin"', allow_blank=True, showDropDown=False)
    dv_usage = DataValidation(type='list', formula1='"Maşq,Musobaqa,Ikkalasi"', allow_blank=True, showDropDown=False)
    dv_active = DataValidation(type='list', formula1='"Ha,Yöq"', allow_blank=True, showDropDown=False)
    ws.add_data_validation(dv_diff)
    ws.add_data_validation(dv_usage)
    ws.add_data_validation(dv_active)
    dv_diff.add(f'B2:B{max_row}')
    dv_usage.add(f'C2:C{max_row}')
    dv_active.add(f'D2:D{max_row}')


def _xlsx_response(wb, filename):
    from io import BytesIO
    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def admin_prompts_export(request, game_pk):
    """Öyin matnlarini Excel (.xlsx) faylga eksport qiliş."""
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)
    wb, ws = _prompt_xlsx_workbook(game.title)

    for row, p in enumerate(game.prompts.all(), start=2):
        ws.cell(row=row, column=1, value=p.text)
        ws.cell(row=row, column=2, value=PROMPT_DIFFICULTY_LABELS.get(p.difficulty, "Örta"))
        ws.cell(row=row, column=3, value=PROMPT_USAGE_LABELS.get(p.usage, 'Ikkalasi'))
        ws.cell(row=row, column=4, value='Ha' if p.is_active else "Yöq")
        ws.cell(row=row, column=5, value=p.order)

    _add_prompt_sheet_validation(ws, max_row=max(1000, game.prompts.count() + 100))
    return _xlsx_response(wb, f'matnlar_{game.slug}.xlsx')


@login_required
def admin_prompts_template(request, game_pk):
    """Böş import şabloni (.xlsx) — namunaviy qatorlar bilan."""
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)
    wb, ws = _prompt_xlsx_workbook('Şablon')

    samples = [
        ("Bu yerga yoziladigan matn kiritiladi. Har bir qator — bitta topşiriq.", 'Oson', 'Maşq', 'Ha', 1),
        ("Musobaqa uçun möljallangan matnlar Rejim ustunida Musobaqa deb belgilanadi.", "Örta", 'Musobaqa', 'Ha', 2),
        ("Ikkalasi rejimidagi matn ham maşqda, ham musobaqada çiqadi.", 'Qiyin', 'Ikkalasi', 'Ha', 3),
    ]
    from openpyxl.styles import Font
    for row, sample in enumerate(samples, start=2):
        for col, value in enumerate(sample, start=1):
            cell = ws.cell(row=row, column=col, value=value)
            cell.font = Font(italic=True, color='94A3B8')

    _add_prompt_sheet_validation(ws)
    return _xlsx_response(wb, f'matnlar_shablon_{game.slug}.xlsx')


@login_required
@require_POST
def admin_prompts_import(request, game_pk):
    """Excel (.xlsx) fayldan matnlarni import qiliş.

    Ustunlar: Matn | Qiyinlik (Oson/Örta/Qiyin) | Rejim (Mashq/Musobaqa/Ikkalasi) | Faol (Ha/Yöq) | Tartib
    Faqat 'Matn' majburiy — qolganlari böş bölsa standart qiymat olinadi.
    """
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)
    file = request.FILES.get('file')
    replace_all = 'replace_all' in request.POST

    if not file:
        messages.error(request, "Fayl tanlanmadi!")
        return redirect('games:admin_prompts', game_pk=game.pk)

    if not file.name.lower().endswith('.xlsx'):
        messages.error(request, "Faqat .xlsx formatdagi fayl qabul qilinadi!")
        return redirect('games:admin_prompts', game_pk=game.pk)

    if file.size > 5 * 1024 * 1024:
        messages.error(request, "Fayl hajmi 5 MB dan oşmasligi kerak!")
        return redirect('games:admin_prompts', game_pk=game.pk)

    import openpyxl
    try:
        wb = openpyxl.load_workbook(file, read_only=True, data_only=True)
        ws = wb.active
    except Exception:
        messages.error(request, "Faylni öqib bölmadi. Töğri .xlsx fayl ekanligiga işonç hosil qiling.")
        return redirect('games:admin_prompts', game_pk=game.pk)

    def _norm(value):
        return str(value).strip() if value is not None else ''

    new_prompts = []
    errors = []
    existing_texts = set(
        game.prompts.values_list('text', flat=True)
    ) if not replace_all else set()
    seen_in_file = set()

    for i, row in enumerate(ws.iter_rows(min_row=2, max_col=5, values_only=True), start=2):
        text = _norm(row[0] if len(row) > 0 else '')
        if not text:
            continue  # böş qator — ötkazib yuboriladi

        if len(text) > 5000:
            errors.append(f"{i}-qator: matn juda uzun (maks. 5000 belgi)")
            continue

        if text in seen_in_file or text in existing_texts:
            errors.append(f"{i}-qator: takroriy matn — ötkazib yuborildi")
            continue
        seen_in_file.add(text)

        difficulty = PROMPT_DIFFICULTY_MAP.get(to_new_alphabet(_norm(row[1] if len(row) > 1 else '').lower()), 'medium')
        usage = PROMPT_USAGE_MAP.get(to_new_alphabet(_norm(row[2] if len(row) > 2 else '').lower()), 'both')
        active_raw = _norm(row[3] if len(row) > 3 else '').lower()
        is_active = to_new_alphabet(active_raw) not in ("yöq", 'yoq', 'no', '0', 'false')
        try:
            order = int(float(_norm(row[4] if len(row) > 4 else '') or 0))
        except (TypeError, ValueError):
            order = 0

        new_prompts.append(Prompt(
            game=game, text=text, difficulty=difficulty,
            usage=usage, is_active=is_active, order=order,
        ))

        if len(new_prompts) >= 2000:
            errors.append("Limit: bir importda maksimal 2000 ta matn qabul qilinadi")
            break

    wb.close()

    if not new_prompts:
        messages.warning(request, "Faylda import qilinadigan yangi matn topilmadi. " + (errors[0] if errors else ''))
        return redirect('games:admin_prompts', game_pk=game.pk)

    if replace_all:
        game.prompts.all().delete()
    Prompt.objects.bulk_create(new_prompts)

    msg = f"{len(new_prompts)} ta matn import qilindi!"
    if replace_all:
        msg += " (eski matnlar öçirildi)"
    if errors:
        msg += f" Ogohlantirişlar: {len(errors)} ta qator ötkazib yuborildi."
    messages.success(request, msg)
    return redirect('games:admin_prompts', game_pk=game.pk)


@login_required
def admin_prompt_delete(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    prompt = get_object_or_404(Prompt, pk=pk)
    game_pk = prompt.game.pk
    if request.method == 'POST':
        prompt.delete()
        messages.success(request, "Topşiriq öçirildi!")
        return redirect('games:admin_prompts', game_pk=game_pk)

    return render(request, 'games/admin/prompt_delete.html', {'prompt': prompt})


# ---- Competitions ----

def parse_game_choice(value, games_qs=None):
    """Formadagi öyin tanlovi: "<id>" yoki "<id>:v2" (Yoziş maşqi 2.0 poygasi).

    Qaytaradi: (game | None, play_ui). 2.0 faqat typing öyinlari uçun.
    """
    raw, _, ui = str(value or '').partition(':')
    game = (games_qs if games_qs is not None else Game.objects).filter(pk=_int_or(raw, 0)).first()
    if not game:
        return None, 'classic'
    return game, ('v2' if ui == 'v2' and game.game_type == 'typing' else 'classic')


def _int_or(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _competition_prompts_data(games):
    """Musobaqa formasidagi matn tanlaş paneli uçun ma'lumot.

    {game_id: [{id, text, difficulty, usage, words}, ...]}
    Template'da json_script orqali xavfsiz embed qilinadi.
    """
    data = {}
    for g in games:
        data[str(g.pk)] = [
            {
                'id': p.pk,
                'text': (p.text[:120] + '…') if len(p.text) > 120 else p.text,
                'difficulty': p.get_difficulty_display(),
                'usage': p.get_usage_display(),
                'usage_code': p.usage,
                'words': p.word_count,
            }
            for p in g.prompts.filter(is_active=True)
        ]
    return data


def _save_competition_prompts(competition, request):
    """Formdan tanlangan matnlarni (faqat öz öyiniga tegişlilarini) saqlaş."""
    prompt_ids = [pid for pid in request.POST.getlist('prompt_ids') if pid.isdigit()]
    valid_prompts = Prompt.objects.filter(pk__in=prompt_ids, game=competition.game)
    competition.prompts.set(valid_prompts)


def _clean_audience(request):
    """Formdan auditoriya ma'lumotlarini öqiş va validatsiya qiliş.

    Qaytaradi: (audience_type, group_ids, student_ids, error_message)
    """
    from accounts.models import StudyGroup

    audience_type = request.POST.get('audience_type', 'all')
    # 'courses' — ustoz musobaqasi rejimi (admin formasida kurs tanlovi yöq)
    if audience_type not in ('all', 'groups', 'students'):
        audience_type = 'all'

    group_ids = [gid for gid in request.POST.getlist('group_ids') if gid.isdigit()]
    student_ids = [sid for sid in request.POST.getlist('student_ids') if sid.isdigit()]

    if audience_type == 'groups':
        group_ids = list(
            StudyGroup.objects.filter(pk__in=group_ids).values_list('pk', flat=True)
        )
        if not group_ids:
            return audience_type, [], [], "Kamida bitta guruh tanlang!"
    elif audience_type == 'students':
        student_ids = list(
            CustomUser.objects.filter(pk__in=student_ids, role='student')
            .values_list('pk', flat=True)
        )
        if not student_ids:
            return audience_type, [], [], "Kamida bitta öquvçi tanlang!"

    return audience_type, group_ids, student_ids, None


def _save_competition_audience(competition, audience_type, group_ids, student_ids):
    """Auditoriya turini va tegişli M2M boğlamalarni saqlaş.

    Tanlanmagan rejimdagi boğlamalar tozalanadi — eski tanlovlar
    çalkaşlik keltirmasligi uçun.
    """
    competition.audience_type = audience_type
    competition.save(update_fields=['audience_type'])
    competition.groups.set(group_ids if audience_type == 'groups' else [])
    competition.participants.set(student_ids if audience_type == 'students' else [])


def _audience_form_context():
    """Musobaqa formasi uçun guruhlar va öquvçilar röyxati."""
    from accounts.models import StudyGroup

    groups = (
        StudyGroup.objects.filter(is_active=True)
        .select_related('profession')
        .annotate(student_count=Count('students', distinct=True))
        .order_by('name')
    )
    students_data = [
        {'id': s.pk, 'name': s.full_name or s.username, 'username': s.username}
        for s in CustomUser.objects.filter(role='student', is_active=True).order_by('first_name', 'last_name')
    ]
    return {'study_groups': groups, 'students_data': students_data}


@login_required
def admin_competitions(request):
    if not request.user.is_admin:
        return redirect('home')

    competitions = Competition.objects.all().select_related('game', 'created_by').prefetch_related('groups').annotate(
        selected_prompts_count=Count('prompts', distinct=True),
        typing_participants=Count('attempts__user', distinct=True),
        word_participants=Count('word_attempts__user', distinct=True),
    )
    for comp in competitions:
        if comp.game.game_type == 'jumanji':
            comp.live_session = comp.jumanji_live_session()

    from accounts.models import Profession
    return render(request, 'games/admin/competitions_list.html', {
        'competitions': competitions,
        'professions': Profession.objects.all(),
    })


@login_required
def admin_competition_add(request):
    if not request.user.is_admin:
        return redirect('home')

    games = Game.objects.filter(is_active=True).prefetch_related('prompts')

    if request.method == 'POST':
        game_id = request.POST.get('game')
        title = request.POST.get('title', '').strip()
        start_time = request.POST.get('start_time')
        end_time = request.POST.get('end_time')
        max_attempts = _int_or(request.POST.get('max_attempts'), 1)
        allow_retry = 'allow_retry' in request.POST
        is_active = 'is_active' in request.POST

        audience_type, group_ids, student_ids, audience_error = _clean_audience(request)

        if not (game_id and title and start_time and end_time):
            messages.error(request, "Barça maydonlarni töldiring!")
        elif audience_error:
            messages.error(request, audience_error)
        else:
            game, play_ui = parse_game_choice(game_id)
            if not game:
                raise Http404("Öyin topilmadi")
            comp = Competition.objects.create(
                game=game, play_ui=play_ui, title=title, start_time=start_time,
                end_time=end_time, max_attempts=max(1, max_attempts),
                allow_retry=allow_retry, is_active=is_active,
                audience_type=audience_type,
                coin_1st=_int_or(request.POST.get('coin_1st')),
                coin_2nd=_int_or(request.POST.get('coin_2nd')),
                coin_3rd=_int_or(request.POST.get('coin_3rd')),
            )
            _save_competition_prompts(comp, request)
            _save_competition_audience(comp, audience_type, group_ids, student_ids)
            # Telegram xabar: hammaga — guruh kanaliga, çeklangan — şaxsiy DM
            if is_active:
                # objects.create() POST qiymatlarini instance'da str holida qoldiradi.
                # Xabarnomada strftime işlatilişi uçun vaqtlarni datetime qilib qayta yuklaymiz.
                comp.refresh_from_db(fields=['start_time', 'end_time'])
                from telegram_bot.utils import notify_competition_started
                notify_competition_started(comp)
            messages.success(request, "Musobaqa qöşildi!")
            return redirect('games:admin_competitions')

    return render(request, 'games/admin/competition_form.html', {
        'title_page': "Musobaqa qöşiş",
        'games': games,
        'prompts_data': _competition_prompts_data(games),
        'selected_prompt_ids': [],
        'selected_group_ids': [],
        'selected_student_ids': [],
        **_audience_form_context(),
    })


@login_required
def admin_competition_edit(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    competition = get_object_or_404(Competition, pk=pk)
    games = Game.objects.filter(is_active=True).prefetch_related('prompts')

    if request.method == 'POST':
        audience_type, group_ids, student_ids, audience_error = _clean_audience(request)

        if audience_error:
            messages.error(request, audience_error)
        else:
            game, play_ui = parse_game_choice(request.POST.get('game'))
            if not game:
                raise Http404("Öyin topilmadi")
            competition.game, competition.play_ui = game, play_ui
            competition.title = request.POST.get('title', competition.title).strip() or competition.title
            competition.start_time = request.POST.get('start_time')
            competition.end_time = request.POST.get('end_time')
            competition.max_attempts = max(1, _int_or(request.POST.get('max_attempts'), 1))
            competition.allow_retry = 'allow_retry' in request.POST
            competition.is_active = 'is_active' in request.POST
            # Ustoz hisobidan sovrinli musobaqada fond ustoz coinlari bilan
            # ta'minlangan — admin formasidan özgartirilsa bron bilan mos
            # kelmay qoladi, şuning uçun bu yerda tegilmaydi.
            if not competition.is_teacher_funded:
                competition.coin_1st = _int_or(request.POST.get('coin_1st'))
                competition.coin_2nd = _int_or(request.POST.get('coin_2nd'))
                competition.coin_3rd = _int_or(request.POST.get('coin_3rd'))
            competition.save()
            _save_competition_prompts(competition, request)
            _save_competition_audience(competition, audience_type, group_ids, student_ids)
            messages.success(request, "Musobaqa yangilandi!")
            return redirect('games:admin_competitions')

    return render(request, 'games/admin/competition_form.html', {
        'title_page': "Musobaqani tahrirlaş",
        'competition': competition,
        'games': games,
        'prompts_data': _competition_prompts_data(games),
        'selected_prompt_ids': list(competition.prompts.values_list('pk', flat=True)),
        'selected_group_ids': list(competition.groups.values_list('pk', flat=True)),
        'selected_student_ids': list(competition.participants.values_list('pk', flat=True)),
        **_audience_form_context(),
    })


@login_required
def admin_competition_delete(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    competition = get_object_or_404(Competition, pk=pk)
    if request.method == 'POST':
        competition.delete()
        messages.success(request, "Musobaqa öçirildi!")
        return redirect('games:admin_competitions')

    return render(request, 'games/admin/competition_delete.html', {'competition': competition})


@login_required
@require_POST
def admin_competition_end(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    competition = get_object_or_404(Competition, pk=pk)

    if competition.status == 'ended':
        messages.info(request, "Bu musobaqa allaqaçon tugagan!")
        return redirect('games:admin_competitions')

    # 1 soniya oldin: soat aniqligi past tizimlarda `status` darhol 'ended' bölişi uçun
    # (aks holda end_time == now bölib, coinlar berilmay qolardi).
    competition.end_time = timezone.now() - timezone.timedelta(seconds=1)
    competition.save(update_fields=['end_time'])

    competition.award_competition_coins()

    messages.success(request, f'"{competition.title}" musobaqasi tugatildi va coinlar berildi!')
    return redirect('games:admin_competitions')


# ---- Results ----

@login_required
def admin_results(request):
    if not request.user.is_admin:
        return redirect('home')

    game_filter = request.GET.get('game')
    competition_filter = request.GET.get('competition')
    user_filter = request.GET.get('user')

    typing_qs = GameAttempt.objects.all().select_related('user', 'game', 'competition')
    word_qs = WordGameAttempt.objects.all().select_related('user', 'game', 'word_round', 'competition')
    cipher_qs = CipherAttempt.objects.all().select_related('user', 'game', 'puzzle', 'competition')

    if game_filter:
        typing_qs = typing_qs.filter(game_id=game_filter)
        word_qs = word_qs.filter(game_id=game_filter)
        cipher_qs = cipher_qs.filter(game_id=game_filter)
    if competition_filter:
        typing_qs = typing_qs.filter(competition_id=competition_filter)
        word_qs = word_qs.filter(competition_id=competition_filter)
        cipher_qs = cipher_qs.filter(competition_id=competition_filter)
    if user_filter:
        typing_qs = typing_qs.filter(user_id=user_filter)
        word_qs = word_qs.filter(user_id=user_filter)
        cipher_qs = cipher_qs.filter(user_id=user_filter)

    combined = []
    for a in typing_qs:
        a.result_type = 'typing'
        combined.append(a)
    for a in word_qs:
        a.result_type = 'word_builder'
        a.score = a.total_score
        a.wpm = None
        a.accuracy = None
        combined.append(a)
    for a in cipher_qs:
        a.result_type = 'cipher'
        combined.append(a)

    combined.sort(key=lambda x: x.created_at, reverse=True)

    paginator = Paginator(combined, 30)
    page = request.GET.get('page')
    attempts_page = paginator.get_page(page)

    games = Game.objects.all()
    competitions = Competition.objects.all()
    users = CustomUser.objects.filter(role='student')

    return render(request, 'games/admin/results_list.html', {
        'attempts': attempts_page,
        'games': games,
        'competitions': competitions,
        'users': users,
        'game_filter': game_filter,
        'competition_filter': competition_filter,
        'user_filter': user_filter,
    })


def _build_results_pdf(attempts, title):
    response = HttpResponse(content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="natijalar.pdf"'

    doc = SimpleDocTemplate(response, pagesize=landscape(A4),
                            leftMargin=15*mm, rightMargin=15*mm,
                            topMargin=15*mm, bottomMargin=15*mm)

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle('PDFTitle', parent=styles['Title'], fontSize=16,
                                  spaceAfter=12, alignment=1)

    elements = []
    elements.append(Paragraph(title, title_style))
    elements.append(Spacer(1, 6*mm))

    data = [['№', 'Foydalanuvçi', "Öyin", 'Rejim', 'WPM/Sözlar', 'Aniqlik', 'Ball', 'Vaqt', 'Sana']]
    for i, a in enumerate(attempts, 1):
        try:
            mode = a.competition.title if a.competition else 'Practice'
        except Exception:
            mode = 'Practice'
        mode = getattr(a, 'mode_label', None) or (
            f"{mode} (2.0)" if getattr(a, 'ui_version', '') == 'v2' else mode)
        rtype = getattr(a, 'result_type', 'typing')
        if rtype == 'word_builder':
            found = getattr(a, 'found_count', 0) or 0
            col_wpm = f"{found} söz"
            col_acc = '—'
            col_score = str(getattr(a, 'total_score', 0))
        elif rtype == 'cipher':
            col_wpm = "Yeçildi" if a.solved else "Yeçilmadi"
            col_acc = f"{a.hints_used} ishora"
            col_score = str(a.score)
        else:
            col_wpm = str(getattr(a, 'wpm', 0))
            col_acc = f'{getattr(a, "accuracy", 0)}%'
            col_score = str(getattr(a, 'score', 0))
        try:
            user_name = a.user.full_name
        except Exception:
            user_name = str(a.user)
        data.append([
            str(i),
            user_name,
            a.game.title,
            mode,
            col_wpm,
            col_acc,
            col_score,
            f'{a.time_spent:.1f}s',
            a.created_at.strftime('%d.%m.%Y %H:%M'),
        ])

    col_widths = [25, 120, 100, 90, 60, 55, 50, 50, 100]
    table = Table(data, colWidths=col_widths)
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#6366f1')),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTSIZE', (0, 0), (-1, 0), 9),
        ('FONTSIZE', (0, 1), (-1, -1), 8),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('ALIGN', (1, 1), (1, -1), 'LEFT'),
        ('ALIGN', (2, 1), (2, -1), 'LEFT'),
        ('ALIGN', (3, 1), (3, -1), 'LEFT'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#e2e8f0')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#f8fafc')]),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))

    elements.append(table)
    doc.build(elements)
    return response


@login_required
def admin_results_pdf(request):
    if not request.user.is_admin:
        return redirect('home')

    game_filter = request.GET.get('game')
    competition_filter = request.GET.get('competition')
    user_filter = request.GET.get('user')

    typing_qs = GameAttempt.objects.all().select_related('user', 'game', 'competition')
    word_qs = WordGameAttempt.objects.all().select_related('user', 'game', 'competition', 'word_round')
    cipher_qs = CipherAttempt.objects.all().select_related('user', 'game', 'puzzle', 'competition')

    if game_filter:
        typing_qs = typing_qs.filter(game_id=game_filter)
        word_qs = word_qs.filter(game_id=game_filter)
        cipher_qs = cipher_qs.filter(game_id=game_filter)
    if competition_filter:
        typing_qs = typing_qs.filter(competition_id=competition_filter)
        word_qs = word_qs.filter(competition_id=competition_filter)
        cipher_qs = cipher_qs.filter(competition_id=competition_filter)
    if user_filter:
        typing_qs = typing_qs.filter(user_id=user_filter)
        word_qs = word_qs.filter(user_id=user_filter)
        cipher_qs = cipher_qs.filter(user_id=user_filter)

    all_results = []
    for a in typing_qs:
        a.result_type = 'typing'
        all_results.append(a)
    for a in word_qs:
        a.result_type = 'word_builder'
        all_results.append(a)
    for a in cipher_qs:
        a.result_type = 'cipher'
        all_results.append(a)

    all_results.sort(key=lambda x: x.created_at, reverse=True)

    return _build_results_pdf(all_results[:500], "Öyin natijalari")


@login_required
def my_results_pdf(request):
    all_results = _collect_my_results(request.user, request.GET.get('game'), request.GET.get('mode'))
    return _build_results_pdf(all_results[:500], f"Natijalarim - {request.user.full_name}")


# ============== WORD BUILDER VIEWS ==============

@login_required
def word_game_play(request, slug, competition_id=None):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')
    competition = None

    if competition_id:
        competition = get_object_or_404(Competition, pk=competition_id, game=game)
        if not competition.can_user_play(request.user):
            if not competition.is_user_allowed(request.user):
                messages.warning(request, "Bu musobaqa siz uçun möljallanmagan.")
            elif competition.status == 'upcoming':
                messages.info(request, "Musobaqa hali boşlanmagan!")
            elif competition.status == 'ended':
                messages.info(request, "Musobaqa tugagan!")
            else:
                messages.info(request, "Siz allaqaçon iştirok etgansiz!")
            return redirect('games:game_detail', slug=slug)

    rounds = list(game.word_rounds.filter(is_active=True))
    if not rounds:
        messages.error(request, "Bu öyin uçun raundlar mavjud emas!")
        return redirect('games:game_detail', slug=slug)

    word_round = random.choice(rounds)

    session_key = f'word_game_session_{game.slug}'
    game_token = hashlib.sha256(
        f'{request.user.pk}-{word_round.pk}-{time.time()}-{random.random()}'.encode()
    ).hexdigest()[:32]

    request.session[session_key] = {
        'token': game_token,
        'round_id': word_round.pk,
        'competition_id': competition.pk if competition else None,
        'started_at': time.time(),
        'found_words': [],
        'used': False,
    }

    letters_list = list(word_round.letters.upper())
    random.shuffle(letters_list)

    context = {
        'game': game,
        'word_round': word_round,
        'competition': competition,
        'letters': json.dumps(letters_list),
        'game_token': game_token,
        'time_limit': word_round.time_limit,
        'total_words': word_round.word_count,
    }

    if competition:
        used = competition.user_attempts_count(request.user)
        context['max_attempts'] = competition.max_attempts
        context['remaining_attempts'] = max(competition.max_attempts - used - 1, 0)

    return render(request, 'games/student/word_game_play.html', context)


@login_required
@require_POST
def word_game_check(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')

    session_key = f'word_game_session_{game.slug}'
    game_session = request.session.get(session_key)

    if not game_session:
        return JsonResponse({'error': "Sessiya topilmadi."}, status=403)

    if game_session.get('used'):
        return JsonResponse({'error': "Sessiya işlatilgan."}, status=403)

    game_token = request.POST.get('game_token', '')
    if game_session.get('token') != game_token:
        return JsonResponse({'error': "Notöğri token."}, status=403)

    word = request.POST.get('word', '').strip().lower()
    if not word or len(word) < 3:
        return JsonResponse({'valid': False, 'message': "Kamida 3 harf kerak!"})

    round_id = game_session.get('round_id')
    word_round = get_object_or_404(WordRound, pk=round_id, game=game)

    found_words = game_session.get('found_words', [])

    if word in found_words:
        return JsonResponse({'valid': False, 'message': "Bu söz allaqaçon topilgan!"})

    valid_words = [w.lower() for w in (word_round.valid_words or [])]

    if word in valid_words:
        points = len(word) ** 2
        found_words.append(word)
        game_session['found_words'] = found_words
        request.session[session_key] = game_session
        request.session.modified = True

        return JsonResponse({
            'valid': True,
            'word': word,
            'points': points,
            'total_found': len(found_words),
            'total_score': sum(len(w) ** 2 for w in found_words),
        })

    # Söz bazada yöq - taklif qiliş imkoniyatini beriş
    try:
        already_suggested = WordSuggestion.objects.filter(
            user=request.user, word_round=word_round, word=word.upper()
        ).exists()
    except Exception:
        already_suggested = False

    return JsonResponse({
        'valid': False,
        'not_in_system': True,
        'already_suggested': already_suggested,
        'message': "Bu söz tizimda yöq!",
    })


@login_required
@require_POST
def word_game_finish(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')

    session_key = f'word_game_session_{game.slug}'
    game_session = request.session.get(session_key)

    if not game_session:
        return JsonResponse({'error': "Sessiya topilmadi."}, status=403)

    if game_session.get('used'):
        return JsonResponse({'error': "Sessiya allaqaçon işlatilgan."}, status=403)

    game_token = request.POST.get('game_token', '')
    if game_session.get('token') != game_token:
        return JsonResponse({'error': "Notöğri token."}, status=403)

    game_session['used'] = True
    request.session[session_key] = game_session
    request.session.modified = True

    round_id = game_session.get('round_id')
    word_round = get_object_or_404(WordRound, pk=round_id, game=game)

    found_words = game_session.get('found_words', [])
    total_score = sum(len(w) ** 2 for w in found_words)
    server_elapsed = time.time() - game_session.get('started_at', time.time())
    time_spent = min(server_elapsed, word_round.time_limit + 5)

    competition = None
    competition_id = game_session.get('competition_id')
    if competition_id:
        competition = get_object_or_404(Competition, pk=competition_id, game=game)
        if not competition.can_user_play(request.user):
            return JsonResponse({'error': "Musobaqada iştirok eta olmaysiz!"}, status=403)

    attempt = WordGameAttempt.objects.create(
        user=request.user,
        game=game,
        word_round=word_round,
        competition=competition,
        found_words=found_words,
        total_score=total_score,
        time_spent=round(time_spent, 2),
    )

    return JsonResponse({
        'success': True,
        'total_score': attempt.total_score,
        'found_count': attempt.found_count,
        'total_words': word_round.word_count,
        'time_spent': attempt.time_spent,
        'found_words': found_words,
        'attempt_id': attempt.id,
    })


@login_required
def word_game_leaderboard(request, competition_id):
    # Unified live leaderboard handles word_builder mode too.
    return redirect('games:competition_leaderboard', competition_id=competition_id)


# ---- Söz taklifi ----

@login_required
@require_POST
def word_game_suggest(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')

    session_key = f'word_game_session_{game.slug}'
    game_session = request.session.get(session_key)

    if not game_session:
        return JsonResponse({'error': "Sessiya topilmadi."}, status=403)

    game_token = request.POST.get('game_token', '')
    if game_session.get('token') != game_token:
        return JsonResponse({'error': "Notöğri token."}, status=403)

    word = request.POST.get('word', '').strip().upper()
    if not word or len(word) < 3:
        return JsonResponse({'error': "Söz kamida 3 harfdan iborat bölişi kerak."}, status=400)

    round_id = game_session.get('round_id')
    word_round = get_object_or_404(WordRound, pk=round_id, game=game)

    valid_words = [w.upper() for w in (word_round.valid_words or [])]
    if word in valid_words:
        return JsonResponse({'error': "Bu söz allaqaçon mavjud."}, status=400)

    existing = WordSuggestion.objects.filter(
        user=request.user, word_round=word_round, word=word
    ).first()
    if existing:
        return JsonResponse({'error': "Bu söz allaqaçon taklif qilingan."}, status=400)

    WordSuggestion.objects.create(
        user=request.user,
        word_round=word_round,
        word=word,
    )

    return JsonResponse({'success': True, 'message': "Taklif yuborildi! Admin körib çiqadi. ✅"})


# ---- Admin: Söz takliflari ----

@login_required
def admin_word_suggestions(request):
    if not request.user.is_admin:
        return redirect('home')

    suggestions = WordSuggestion.objects.filter(
        status='pending'
    ).select_related('user', 'word_round', 'word_round__game').order_by('-created_at')

    return render(request, 'games/admin/word_suggestions.html', {
        'suggestions': suggestions,
    })


@login_required
@require_POST
def admin_word_suggestion_action(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    suggestion = get_object_or_404(WordSuggestion, pk=pk)
    action = request.POST.get('action')

    if action == 'accept':
        word_round = suggestion.word_round
        valid_words = word_round.valid_words or []
        word_upper = suggestion.word.upper()
        if word_upper not in [w.upper() for w in valid_words]:
            valid_words.append(word_upper)
            word_round.valid_words = valid_words
            word_round.save()
        suggestion.status = 'accepted'
        suggestion.reviewed_at = timezone.now()
        suggestion.reviewed_by = request.user
        suggestion.save()
        messages.success(request, f"'{suggestion.word}' sözi qabul qilindi va raundga qöşildi!")
    elif action == 'reject':
        suggestion.status = 'rejected'
        suggestion.reviewed_at = timezone.now()
        suggestion.reviewed_by = request.user
        suggestion.save()
        messages.info(request, f"'{suggestion.word}' sözi rad etildi.")

    return redirect('games:admin_word_suggestions')


# ---- Admin: Natijalarni tahrirlaş va öçiriş ----

def _admin_result_or_404(pk, result_type):
    if result_type == 'typing':
        return get_object_or_404(GameAttempt, pk=pk), 'score'
    if result_type in ('word', 'word_builder'):
        return get_object_or_404(WordGameAttempt, pk=pk), 'total_score'
    if result_type == 'cipher':
        return get_object_or_404(CipherAttempt, pk=pk), 'score'
    return None, None


def _admin_results_redirect(request):
    next_url = request.POST.get('next', '')
    if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure()):
        return redirect(next_url)
    return redirect('games:admin_results')


@login_required
@require_POST
def admin_result_edit(request, pk, result_type):
    if not request.user.is_admin:
        return redirect('home')

    attempt, score_field = _admin_result_or_404(pk, result_type)
    if attempt is None:
        messages.error(request, "Notöğri natija turi!")
        return _admin_results_redirect(request)

    try:
        score = float(request.POST.get('score', ''))
    except (TypeError, ValueError):
        score = None

    if score is None or not math.isfinite(score) or score < 0:
        messages.error(request, "Ball 0 yoki undan katta son bölişi kerak!")
        return _admin_results_redirect(request)

    setattr(attempt, score_field, round(score, 2))
    attempt.save(update_fields=[score_field])
    messages.success(
        request,
        f"{attempt.user.full_name} uçun ball {getattr(attempt, score_field)} ga özgartirildi!",
    )
    return _admin_results_redirect(request)

@login_required
@require_POST
def admin_result_delete(request, pk, result_type):
    if not request.user.is_admin:
        return redirect('home')

    attempt, _ = _admin_result_or_404(pk, result_type)
    if attempt is None:
        messages.error(request, "Notöğri tur!")
        return _admin_results_redirect(request)

    attempt.delete()
    messages.success(request, "Natija öçirildi!")
    return _admin_results_redirect(request)


# ---- Admin: Word Rounds ----

@login_required
def admin_word_rounds(request, game_pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)
    rounds = game.word_rounds.all()
    return render(request, 'games/admin/word_rounds_list.html', {'game': game, 'rounds': rounds})


@login_required
def admin_word_round_add(request, game_pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)

    if request.method == 'POST':
        letters = request.POST.get('letters', '').upper().strip()
        valid_words_str = request.POST.get('valid_words', '')
        difficulty = request.POST.get('difficulty', 'medium')
        time_limit = int(request.POST.get('time_limit', 60))
        order = int(request.POST.get('order', 0))
        is_active = 'is_active' in request.POST

        # Vergul bilan ajratilgan formatni parse qiliş
        cleaned = valid_words_str.replace('[', '').replace(']', '').replace('"', '').replace("'", '')
        valid_words = [w.strip().upper() for w in cleaned.split(',') if w.strip()]

        if letters and valid_words:
            WordRound.objects.create(
                game=game, letters=letters, valid_words=valid_words,
                difficulty=difficulty, time_limit=time_limit,
                order=order, is_active=is_active,
            )
            messages.success(request, "Raund qöşildi!")
            return redirect('games:admin_word_rounds', game_pk=game.pk)
        else:
            messages.error(request, "Harflar va sözlar kiritiş şart!")

    return render(request, 'games/admin/word_round_form.html', {
        'game': game, 'title_page': "Raund qöşiş"
    })


@login_required
def admin_word_round_edit(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    word_round = get_object_or_404(WordRound, pk=pk)

    if request.method == 'POST':
        word_round.letters = request.POST.get('letters', word_round.letters).upper().strip()
        word_round.difficulty = request.POST.get('difficulty', 'medium')
        word_round.time_limit = int(request.POST.get('time_limit', 60))
        word_round.order = int(request.POST.get('order', 0))
        word_round.is_active = 'is_active' in request.POST

        valid_words_str = request.POST.get('valid_words', '')
        # Vergul bilan ajratilgan formatni parse qiliş
        cleaned = valid_words_str.replace('[', '').replace(']', '').replace('"', '').replace("'", '')
        valid_words = [w.strip().upper() for w in cleaned.split(',') if w.strip()]

        word_round.valid_words = valid_words
        word_round.save()
        messages.success(request, "Raund yangilandi!")
        return redirect('games:admin_word_rounds', game_pk=word_round.game.pk)

    return render(request, 'games/admin/word_round_form.html', {
        'game': word_round.game, 'word_round': word_round, 'title_page': "Raundni tahrirlaş"
    })


@login_required
def admin_word_round_delete(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    word_round = get_object_or_404(WordRound, pk=pk)
    game_pk = word_round.game.pk
    if request.method == 'POST':
        word_round.delete()
        messages.success(request, "Raund öçirildi!")
        return redirect('games:admin_word_rounds', game_pk=game_pk)

    return render(request, 'games/admin/word_round_delete.html', {'word_round': word_round})


# ============== WORD BUILDER VIEWS ==============

@login_required
def word_game_play(request, slug, competition_id=None):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')
    competition = None

    # AVVAL: taşlab ketilgan sessiyani saqlaş (orqaga tugmasi himoyasi)
    session_key = f'word_game_session_{game.slug}'
    old_session = request.session.get(session_key)
    rapid_reentry = _is_rapid_competition_reentry(old_session, competition_id)
    if (old_session and not old_session.get('used')
            and old_session.get('competition_id') and not rapid_reentry):
        old_round_id = old_session.get('round_id')
        old_comp_id = old_session.get('competition_id')
        old_started = old_session.get('started_at', 0)
        old_found = old_session.get('found_words', [])
        try:
            old_round = WordRound.objects.get(pk=old_round_id)
            old_comp = Competition.objects.get(pk=old_comp_id)
            WordGameAttempt.objects.create(
                user=request.user,
                game=game,
                word_round=old_round,
                competition=old_comp,
                found_words=old_found,
                total_score=sum(len(w) ** 2 for w in old_found),
                time_spent=round(min(time.time() - old_started, old_round.time_limit + 5), 2),
            )
        except (WordRound.DoesNotExist, Competition.DoesNotExist):
            pass
        # Sessiyani tozalaş
        old_session['used'] = True
        request.session[session_key] = old_session
        request.session.modified = True

    # KEYIN: tekşiriş (uriniş allaqaçon saqlanganidan keyin)
    if competition_id:
        competition = get_object_or_404(Competition, pk=competition_id, game=game)
        if not competition.can_user_play(request.user):
            if not competition.is_user_allowed(request.user):
                messages.warning(request, "Bu musobaqa siz uçun möljallanmagan.")
            elif competition.status == 'upcoming':
                messages.info(request, "Musobaqa hali boşlanmagan!")
            elif competition.status == 'ended':
                messages.info(request, "Musobaqa tugagan!")
            else:
                messages.info(request, "Urinişlaringiz tugadi!")
            return redirect('games:game_detail', slug=slug)

    if rapid_reentry:
        word_round = get_object_or_404(WordRound, pk=old_session.get('round_id'), game=game, is_active=True)
        game_token = old_session.get('token', '')
        hmac_key = old_session.get('hmac_key', '')
    else:
        rounds = list(game.word_rounds.filter(is_active=True))
        if not rounds:
            messages.error(request, "Bu öyin uçun raundlar mavjud emas!")
            return redirect('games:game_detail', slug=slug)

        word_round = random.choice(rounds)
        game_token = hashlib.sha256(f'{request.user.pk}-{word_round.pk}-{time.time()}-{random.random()}'.encode()).hexdigest()[:32]
        hmac_key = hashlib.sha256(f'{settings.SECRET_KEY[:16]}-{game_token}'.encode()).hexdigest()[:32]

        request.session[session_key] = {
            'token': game_token,
            'hmac_key': hmac_key,
            'round_id': word_round.pk,
            'competition_id': competition.pk if competition else None,
            'started_at': time.time(),
            'used': False,
            'found_words': [],
        }

    letters = list(word_round.letters.upper())
    random.shuffle(letters)

    return render(request, 'games/student/word_game_play.html', {
        'game': game,
        'word_round': word_round,
        'letters': json.dumps(letters),
        'competition': competition,
        'game_token': game_token,
        'hmac_key': hmac_key,
        'time_limit': word_round.time_limit,
        'total_words': word_round.word_count,
    })


@login_required
@require_POST
def word_game_check(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')

    session_key = f'word_game_session_{game.slug}'
    game_session = request.session.get(session_key)

    if not game_session:
        return JsonResponse({'error': "Sessiya topilmadi."}, status=403)

    if game_session.get('used'):
        return JsonResponse({'error': "Sessiya tugagan."}, status=403)

    word = request.POST.get('word', '').strip().upper()
    game_token = request.POST.get('game_token', '')

    if game_session.get('token') != game_token:
        return JsonResponse({'error': "Notöğri token."}, status=403)

    # Anti-cheat: sörovlar orasida minimum interval tekşiruvi
    now = time.time()
    last_check = game_session.get('last_check_time', 0)
    if last_check and (now - last_check) < 0.5:
        return JsonResponse({'valid': False, 'message': "Juda tez! Biroz kuting."})
    game_session['last_check_time'] = now
    request.session[session_key] = game_session
    request.session.modified = True

    started_at = game_session.get('started_at', 0)
    elapsed = now - started_at

    round_id = game_session.get('round_id')
    word_round = get_object_or_404(WordRound, pk=round_id, game=game)

    if elapsed > word_round.time_limit + 5:
        # Sessiyani avtomatik tugatiş
        if not game_session.get('used'):
            game_session['used'] = True
            request.session[session_key] = game_session
            request.session.modified = True
            found_words = game_session.get('found_words', [])
            total_score = sum(len(w) ** 2 for w in found_words)
            competition = None
            comp_id = game_session.get('competition_id')
            if comp_id:
                try:
                    competition = Competition.objects.get(pk=comp_id, game=game)
                except Competition.DoesNotExist:
                    pass
            WordGameAttempt.objects.create(
                user=request.user,
                game=game,
                word_round=word_round,
                competition=competition,
                found_words=found_words,
                total_score=total_score,
                time_spent=round(min(elapsed, word_round.time_limit + 5), 2),
            )
        return JsonResponse({'error': "Vaqt tugadi!", 'time_up': True}, status=400)

    if not word or len(word) < 3:
        return JsonResponse({'valid': False, 'message': "Kamida 3 harf bölişi kerak!"})

    found_words = game_session.get('found_words', [])

    if word in found_words:
        return JsonResponse({'valid': False, 'message': "Bu söz allaqaçon topilgan!"})

    valid_words = [w.upper() for w in (word_round.valid_words or [])]

    if word in valid_words:
        points = len(word) ** 2
        found_words.append(word)
        game_session['found_words'] = found_words
        request.session[session_key] = game_session
        request.session.modified = True

        return JsonResponse({
            'valid': True,
            'word': word,
            'points': points,
            'found_count': len(found_words),
            'total_score': sum(len(w) ** 2 for w in found_words),
        })

    return JsonResponse({'valid': False, 'message': "Bu söz töğri emas!"})


@login_required
@require_POST
def word_game_submit(request, slug):
    game = get_object_or_404(Game, slug=slug, is_active=True, game_type='word_builder')

    session_key = f'word_game_session_{game.slug}'
    game_session = request.session.get(session_key)

    if not game_session:
        return JsonResponse({'error': "Sessiya topilmadi."}, status=403)

    if game_session.get('used'):
        return JsonResponse({'error': "Bu sessiya allaqaçon işlatilgan."}, status=403)

    game_token = request.POST.get('game_token', '')
    if game_session.get('token') != game_token:
        return JsonResponse({'error': "Notöğri token."}, status=403)

    game_session['used'] = True
    request.session[session_key] = game_session
    request.session.modified = True

    round_id = game_session.get('round_id')
    word_round = get_object_or_404(WordRound, pk=round_id, game=game)

    found_words = game_session.get('found_words', [])
    total_score = sum(len(w) ** 2 for w in found_words)

    started_at = game_session.get('started_at', 0)
    time_spent = min(time.time() - started_at, word_round.time_limit + 5)

    competition = None
    competition_id = game_session.get('competition_id')
    if competition_id:
        competition = get_object_or_404(Competition, pk=competition_id, game=game)

    attempt = WordGameAttempt.objects.create(
        user=request.user,
        game=game,
        word_round=word_round,
        competition=competition,
        found_words=found_words,
        total_score=total_score,
        time_spent=round(time_spent, 2),
    )

    return JsonResponse({
        'success': True,
        'found_words': found_words,
        'found_count': len(found_words),
        'total_words': word_round.word_count,
        'total_score': total_score,
        'max_score': word_round.max_possible_score,
        'time_spent': round(time_spent, 2),
        'attempt_id': attempt.id,
    })


@login_required
def word_game_leaderboard(request, competition_id):
    # Unified live leaderboard handles word_builder mode too.
    return redirect('games:competition_leaderboard', competition_id=competition_id)


# ============== WORD BUILDER ADMIN VIEWS ==============

@login_required
def admin_word_rounds(request, game_pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)
    rounds = game.word_rounds.all()
    return render(request, 'games/admin/word_rounds_list.html', {'game': game, 'rounds': rounds})


@login_required
def admin_word_round_add(request, game_pk):
    if not request.user.is_admin:
        return redirect('home')

    game = get_object_or_404(Game, pk=game_pk)

    if request.method == 'POST':
        letters = request.POST.get('letters', '').upper().strip()
        valid_words_str = request.POST.get('valid_words', '[]')
        difficulty = request.POST.get('difficulty', 'medium')
        time_limit = int(request.POST.get('time_limit', 60))
        order = int(request.POST.get('order', 0))
        is_active = 'is_active' in request.POST

        try:
            valid_words = json.loads(valid_words_str)
            if isinstance(valid_words, str):
                valid_words = [w.strip().upper() for w in valid_words.split(',') if w.strip()]
            elif isinstance(valid_words, list):
                valid_words = [w.strip().upper() for w in valid_words if isinstance(w, str) and w.strip()]
        except json.JSONDecodeError:
            valid_words = [w.strip().upper() for w in valid_words_str.split(',') if w.strip()]

        if letters and valid_words:
            WordRound.objects.create(
                game=game, letters=letters, valid_words=valid_words,
                difficulty=difficulty, time_limit=time_limit,
                order=order, is_active=is_active,
            )
            messages.success(request, "Raund qöşildi!")
            return redirect('games:admin_word_rounds', game_pk=game.pk)
        else:
            messages.error(request, "Harflar va sözlar kiritiş şart!")

    return render(request, 'games/admin/word_round_form.html', {'game': game, 'title_page': "Raund qöşiş"})


@login_required
def admin_word_round_edit(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    word_round = get_object_or_404(WordRound, pk=pk)

    if request.method == 'POST':
        word_round.letters = request.POST.get('letters', word_round.letters).upper().strip()
        word_round.difficulty = request.POST.get('difficulty', 'medium')
        word_round.time_limit = int(request.POST.get('time_limit', 60))
        word_round.order = int(request.POST.get('order', 0))
        word_round.is_active = 'is_active' in request.POST

        valid_words_str = request.POST.get('valid_words', '[]')
        try:
            valid_words = json.loads(valid_words_str)
            if isinstance(valid_words, str):
                valid_words = [w.strip().upper() for w in valid_words.split(',') if w.strip()]
            elif isinstance(valid_words, list):
                valid_words = [w.strip().upper() for w in valid_words if isinstance(w, str) and w.strip()]
        except json.JSONDecodeError:
            valid_words = [w.strip().upper() for w in valid_words_str.split(',') if w.strip()]

        word_round.valid_words = valid_words
        word_round.save()
        messages.success(request, "Raund yangilandi!")
        return redirect('games:admin_word_rounds', game_pk=word_round.game.pk)

    return render(request, 'games/admin/word_round_form.html', {
        'game': word_round.game, 'word_round': word_round, 'title_page': "Raundni tahrirlaş"
    })


@login_required
def admin_word_round_delete(request, pk):
    if not request.user.is_admin:
        return redirect('home')

    word_round = get_object_or_404(WordRound, pk=pk)
    game_pk = word_round.game.pk
    if request.method == 'POST':
        word_round.delete()
        messages.success(request, "Raund öçirildi!")
        return redirect('games:admin_word_rounds', game_pk=game_pk)

    return render(request, 'games/admin/word_round_delete.html', {'word_round': word_round})


# ============== SPECTATING VIEWS ==============

LIVE_BOARD_INACTIVITY_MINUTES = 5


def _is_spectatable_board_match(match):
    """Live tomoşa sahifasi faqat shaxmat/shashka matchlarini körsatadi."""
    engine = ((match.game.config or {}).get('engine') or match.game.slug).lower()
    return (
        match.game.game_type == 'external'
        and (
            engine in ('chess', 'checkers')
            or 'shaxmat' in engine
            or 'shashka' in engine
        )
    )


def _board_kind(match):
    from .board_live import board_kind
    return board_kind(match)


def _finish_stale_live_matches(matches):
    """Polling töxtab qolsa ham eski active matchlar live sahifada osilib qolmasin
    (vaqti tugagan soatli öyinlar ham şu yerda yakunlanadi)."""
    for match in matches:
        if match.status == 'active':
            external_api.expire_stale_match(match)


def _side_json(match, role):
    player = match.player_for(role)
    if player is not None:
        name = player.get_full_name() or player.username
        return {'id': player.pk, 'username': player.username, 'name': name,
                'initial': (name[:1] or '?').upper(), 'bot': False}
    if match.mode == 'ai':
        return {'id': None, 'username': '', 'name': match.side_name(role), 'initial': '🤖', 'bot': True}
    return None


def _live_card_json(match):
    from .board_live import clock_payload
    moves = match.moves or []
    return {
        'id': match.id,
        'kind': _board_kind(match),
        'game': match.game.title,
        'mode': match.mode,
        'ai_level': match.ai_level or None,
        'ai_level_label': match.ai_level_label or None,
        'wager': match.wager_coins if match.mode == 'coin' else 0,
        'white': _side_json(match, 'white'),
        'black': _side_json(match, 'black'),
        'turn': match.current_turn,
        'move_count': match.move_count,
        'board': match.board_state,
        'last': moves[-1] if moves else None,
        'clock': clock_payload(match),
        'spectators': match.spectator_count,
        'started_at': (match.started_at or match.created_at).isoformat(),
        'url': reverse('games:spectate_match', args=[match.id]),
    }


def _live_matches_qs():
    from .models import BoardMatch
    return (
        BoardMatch.objects
        .filter(status='active', game__game_type='external', game__is_active=True, ended_at__isnull=True)
        .filter(Q(mode='ai') | Q(white_player__isnull=False, black_player__isnull=False))
        .select_related('white_player', 'black_player', 'game')
        .order_by('-last_activity_at')
    )


def _collect_live_matches():
    matches = [m for m in _live_matches_qs()[:120] if _is_spectatable_board_match(m)]
    _finish_stale_live_matches(matches)
    return [m for m in matches if m.status == 'active']


@login_required
def live_games(request):
    """Hozir öynalayotgan barça taxta öyinlari (şaxmat + şaşka; odam–odam va bot bilan).

    Körsatişdan oldin "zombie" matchlarni (texnik holati "active",
    lekin haqiqatda harakatsiz qolib ketgan) va vaqti tugagan soatli
    öyinlarni avtomatik yakunlaymiz. Sahifa keyin live_games_api orqali
    qayta yuklanmasdan yangilanib turadi.
    """
    from .models import BoardMatch
    active_matches = _collect_live_matches()
    from .board_live import TERMINATION_TEXT
    recent = []
    for m in BoardMatch.objects.filter(
            status='ended', game__game_type='external', ended_at__isnull=False,
    ).exclude(moves=[]).select_related('white_player', 'black_player', 'game').order_by('-ended_at')[:30]:
        if not _is_spectatable_board_match(m):
            continue
        recent.append({
            'id': m.id, 'kind': _board_kind(m), 'white': m.side_name('white'), 'black': m.side_name('black'),
            'result': {'white': '1–0', 'black': '0–1', 'draw': '½–½'}.get(m.winner, '*'),
            'reason': TERMINATION_TEXT.get(m.end_reason, ''), 'moves': len(m.moves or []),
            'ended_at': m.ended_at, 'is_ai': m.mode == 'ai',
        })
        if len(recent) >= 8:
            break
    cards = [_live_card_json(m) for m in active_matches]
    # Efir böş bölganda "tez boşlaş" tugmalari uçun — faol şaxmat/şaşka öyinlari
    play_games = []
    for g in Game.objects.filter(game_type='external', is_active=True).order_by('title'):
        engine = str((g.config or {}).get('engine') or g.slug).lower()
        if 'chess' in engine or 'shaxmat' in engine:
            play_games.append({'slug': g.slug, 'title': g.title, 'kind': 'chess'})
        elif 'checkers' in engine or 'shashka' in engine:
            play_games.append({'slug': g.slug, 'title': g.title, 'kind': 'checkers'})
    return render(request, 'games/student/live_games.html', {
        'cards': cards,
        'recent': recent,
        'stats': _live_stats(cards),
        'play_games': play_games,
    })


def _live_stats(cards):
    return {
        'total': len(cards),
        'chess': sum(1 for c in cards if c['kind'] == 'chess'),
        'checkers': sum(1 for c in cards if c['kind'] == 'checkers'),
        'ai': sum(1 for c in cards if c['mode'] == 'ai'),
        'coin': sum(1 for c in cards if c['mode'] == 'coin' and c['wager']),
        'spectators': sum(c['spectators'] for c in cards),
    }


@login_required
def live_games_api(request):
    """Jonli öyinlar röyxati (JSON) — sahifa har bir neça soniyada şuni söraydi."""
    cards = [_live_card_json(m) for m in _collect_live_matches()]
    return JsonResponse({'ok': True, 'cards': cards, 'stats': _live_stats(cards)})


@login_required
def spectate_match(request, match_id):
    """Bitta öyinni tomoşa qiliş sahifasi (read-only, polling). Tugagan öyin — qayta köriş sahifasiga."""
    from .models import BoardMatch
    match = get_object_or_404(BoardMatch.objects.select_related('white_player', 'black_player', 'game'), pk=match_id)
    if not _is_spectatable_board_match(match):
        messages.info(request, "Bu live tomoşa sahifasi faqat şaxmat va şaşka öyinlari uçun.")
        return redirect('games:live_games')

    _finish_stale_live_matches([match])
    if match.status != 'active':
        if match.status == 'ended' and match.moves:
            return redirect('games:board_replay', match_id=match.id)
        messages.info(request, "Bu öyin tugagan, live röyxatdan olib taşlandi.")
        return redirect('games:live_games')

    # Tomoşabinni qöşiş (öyinçilar "hozir tomoşa qilmoqda" röyxatida körinadi)
    is_player = match.player_role(request.user) is not None
    if not is_player:
        match.touch_spectator(request.user.id)

    return render(request, 'games/student/spectate.html', {
        'match': match,
        'kind': _board_kind(match),
        'is_player': is_player,
        'state': _spectate_payload(match, 0),
    })


def _spectate_payload(match, moves_from=0):
    from .board_live import chat_payload, clock_payload, moves_slice, spectators_payload
    spectators = spectators_payload(match)
    try:
        moves_from = max(0, int(moves_from or 0))
    except (TypeError, ValueError):
        moves_from = 0
    return {
        'ok': True,
        'id': match.id,
        'kind': _board_kind(match),
        'status': match.status,
        'current_turn': match.current_turn,
        'winner': match.winner,
        'end_reason': match.end_reason or None,
        'move_count': match.move_count,
        'board': match.board_state,
        'last_move': match.last_move or None,
        'game_slug': match.game.slug,
        'white': _side_json(match, 'white'),
        'black': _side_json(match, 'black'),
        # Eski mijozlar uçun (white_player/black_player)
        'white_player': _side_json(match, 'white'),
        'black_player': _side_json(match, 'black'),
        'mode': match.mode,
        'ai_level': match.ai_level or None,
        'ai_level_label': match.ai_level_label or None,
        'wager_coins': match.wager_coins,
        'clock': clock_payload(match),
        'draw_offer_by': match.draw_offer_by or None,
        'chat': chat_payload(match),
        'moves_from': moves_from,
        'moves': moves_slice(match, moves_from),
        'moves_total': len(match.moves or []),
        'spectator_count': len(spectators),
        'spectators': spectators,
        'replay_url': reverse('games:board_replay', args=[match.id]),
    }


@login_required
def spectate_state(request, match_id):
    """AJAX polling endpoint — match holati (taxta, soat, yangi yurişlar, çat)."""
    from .models import BoardMatch
    try:
        match = BoardMatch.objects.select_related('white_player', 'black_player', 'game').get(pk=match_id)
    except BoardMatch.DoesNotExist:
        return JsonResponse({'ok': False, 'error': 'Match topilmadi'}, status=404)

    if not _is_spectatable_board_match(match):
        return JsonResponse({'ok': False, 'error': "Bu öyinni live tomoşa qiliş qöllab-quvvatlanmaydi"}, status=400)

    _finish_stale_live_matches([match])
    if match.status == 'active' and match.player_role(request.user) is None:
        match.touch_spectator(request.user.id)
    return JsonResponse(_spectate_payload(match, request.GET.get('moves_from')))


@login_required
@require_POST
def spectate_leave(request, match_id):
    """Tomoşabin sahifani yopdi (navigator.sendBeacon) — öyinçilar röyxatidan darhol çiqadi."""
    from .models import BoardMatch
    match = BoardMatch.objects.filter(pk=match_id).only('id', 'spectator_seen').first()
    if match:
        match.leave_spectator(request.user.id)
    return JsonResponse({'ok': True})


# ============== TAXTA ÖYINLARI TARIXI / QAYTA KÖRIŞ / PGN ==============

def _can_view_board_match(user, match):
    """Tugagan partiyani (tarix) köriş: jonli tomoşa kabi — tizimga kirgan har kim.
    Kutayotgan/taşlab ketilgan xonalar faqat iştirokçilarga."""
    if match.status == 'ended' or match.status == 'active':
        return True
    return match.player_role(user) is not None or getattr(user, 'is_admin', False) or user.is_superuser


@login_required
def board_history(request):
    """Foydalanuvçining şaxmat/şaşka partiyalari (odam bilan ham, bot bilan ham)."""
    from .models import BoardMatch
    user = request.user
    qs = (
        BoardMatch.objects.filter(status='ended', game__game_type='external')
        .filter(Q(white_player=user) | Q(black_player=user))
        .select_related('white_player', 'black_player', 'game')
        .order_by('-ended_at', '-created_at')
    )
    kind = request.GET.get('kind') or ''
    if kind == 'chess':
        qs = qs.filter(Q(game__slug__icontains='shaxmat') | Q(game__config__engine='chess'))
    elif kind == 'checkers':
        qs = qs.filter(Q(game__slug__icontains='shashka') | Q(game__config__engine='checkers'))
    opp = request.GET.get('opp') or ''
    if opp == 'ai':
        qs = qs.filter(mode='ai')
    elif opp == 'human':
        qs = qs.exclude(mode='ai')

    page = Paginator(qs, 20).get_page(request.GET.get('page'))
    rows = []
    wins = losses = draws = 0
    for m in page.object_list:
        role = m.player_role(user)
        other = 'black' if role == 'white' else 'white'
        if m.winner == role:
            outcome = 'win'
        elif m.winner == 'draw':
            outcome = 'draw'
        elif m.winner in ('white', 'black'):
            outcome = 'lose'
        else:
            outcome = 'none'
        rows.append({'m': m, 'role': role, 'opponent': m.side_name(other), 'outcome': outcome,
                     'kind': _board_kind(m)})

    totals = qs.aggregate(
        total=Count('id'),
        w=Count('id', filter=(Q(white_player=user, winner='white') | Q(black_player=user, winner='black'))),
        d=Count('id', filter=Q(winner='draw')),
    )
    wins, draws = totals['w'], totals['d']
    losses = max(0, totals['total'] - wins - draws)
    return render(request, 'games/student/board_history.html', {
        'page': page, 'rows': rows, 'kind': kind, 'opp': opp,
        'totals': {'total': totals['total'], 'wins': wins, 'draws': draws, 'losses': losses},
    })


@login_required
def board_replay(request, match_id):
    """Partiyani boşidan oxirigaça qayta köriş (yurişma-yuriş)."""
    from .models import BoardMatch
    from .board_live import TERMINATION_TEXT, export_text
    match = get_object_or_404(BoardMatch.objects.select_related('white_player', 'black_player', 'game'), pk=match_id)
    if not _is_spectatable_board_match(match) or not _can_view_board_match(request.user, match):
        raise Http404
    if match.status == 'active':
        return redirect('games:spectate_match', match_id=match.id)
    kind = _board_kind(match)
    _name, text, _mime = export_text(match)
    return render(request, 'games/student/board_replay.html', {
        'match': match,
        'kind': kind,
        'role': match.player_role(request.user),
        'data': {
            'id': match.id,
            'kind': kind,
            'moves': match.moves or [],
            'white': _side_json(match, 'white'),
            'black': _side_json(match, 'black'),
            'winner': match.winner,
            'end_reason': match.end_reason or None,
            'end_reason_text': TERMINATION_TEXT.get(match.end_reason, ''),
            'time_control': match.time_control_label or None,
            'mode': match.mode,
            'wager': match.wager_coins if match.mode == 'coin' else 0,
            'my_role': match.player_role(request.user),
            'export_text': text,
        },
    })


@login_required
def board_pgn(request, match_id):
    """PGN (şaxmat) yoki PDN (şaşka) faylini yuklab oliş."""
    from .models import BoardMatch
    from .board_live import export_text
    match = get_object_or_404(BoardMatch.objects.select_related('white_player', 'black_player', 'game'), pk=match_id)
    if not _is_spectatable_board_match(match) or not _can_view_board_match(request.user, match):
        raise Http404
    name, text, mime = export_text(match)
    response = HttpResponse(text, content_type=f'{mime}; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{name}"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
