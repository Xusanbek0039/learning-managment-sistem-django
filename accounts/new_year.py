"""Yangi yil bezagi: mavsum (qaçon körinadi) va öquvçining yil yakunlari.

Mavsum `settings.NEW_YEAR_START` (oy, kun) dan `settings.NEW_YEAR_END` gaça davom etadi
va yil almaşişini öz içiga oladi: 1-yanvargaça sanoq ('before'), keyin tabrik ('after').
`NEW_YEAR_ENABLED=False` bezakni butunlay öçiradi.
"""
import datetime

from django.conf import settings
from django.db.models import Sum
from django.utils import timezone

from .public_cache import get_performance_cache

RECAP_CACHE_SECONDS = 3600


def _today():
    return timezone.localdate()


def season():
    """Mavsumda: {'year', 'recap_year', 'phase', 'target_iso'}; mavsumdan taşqarida None."""
    if not getattr(settings, 'NEW_YEAR_ENABLED', True):
        return None
    today = _today()
    month_day = (today.month, today.day)
    if month_day >= tuple(settings.NEW_YEAR_START):
        year, phase = today.year + 1, 'before'
    elif month_day <= tuple(settings.NEW_YEAR_END):
        year, phase = today.year, 'after'
    else:
        return None
    target = timezone.make_aware(datetime.datetime(year, 1, 1))
    return {
        'year': year,
        'recap_year': year - 1,  # yakunlanayotgan (yoki endigina tugagan) yil
        'phase': phase,
        'target_iso': target.isoformat(),
    }


def effect_image(name):
    """Tayyor rasm URL'i: static/effects/<name>.(webp|png|gif) qöyilgan bölsa — çizilgan rasm örniga işlatiladi.

    Yöq bölsa böş satr. Natija 10 daqiqa keşlanadi (rasm qöyilgaç şunça vaqtda körinadi).
    """
    cache = get_performance_cache()
    key = f'new-year-image:{name}'
    url = cache.get(key)
    if url is None:
        from django.contrib.staticfiles import finders
        from django.templatetags.static import static

        url = ''
        for ext in ('webp', 'png', 'gif'):
            if finders.find(f'effects/{name}.{ext}'):
                url = static(f'effects/{name}.{ext}')
                break
        cache.set(key, url, 600)
    return url


def sleigh_image():
    """Uçayotgan çana: şaffof fonli, öngga qaragan rasm (santa-sleigh.*)."""
    return effect_image('santa-sleigh')


def santa_portrait():
    """Sovğa oynasidagi Qorbobo: şaffof fonli portret (santa-portrait.*)."""
    return effect_image('santa-portrait')


def year_recap(user, year):
    """Öquvçining `year` yildagi natijalari: körilgan darslar, yiğilgan coin, sertifikatlar."""
    cache = get_performance_cache()
    key = f'new-year-recap:{user.pk}:{year}'
    recap = cache.get(key)
    if recap is None:
        from coin.models import CoinTransaction
        from .models import Certificate, VideoProgress

        start = timezone.make_aware(datetime.datetime(year, 1, 1))
        end = timezone.make_aware(datetime.datetime(year + 1, 1, 1))
        recap = {
            'year': year,
            'lessons': VideoProgress.objects.filter(
                user=user, watched=True, watched_at__gte=start, watched_at__lt=end).count(),
            'coins': CoinTransaction.objects.filter(
                user=user, action='add', created_at__gte=start, created_at__lt=end,
            ).aggregate(total=Sum('amount'))['total'] or 0,
            'certificates': Certificate.objects.filter(
                student=user, issued_at__gte=start, issued_at__lt=end).count(),
        }
        recap['has_any'] = bool(recap['lessons'] or recap['coins'] or recap['certificates'])
        cache.set(key, recap, RECAP_CACHE_SECONDS)
    return recap


# ───────── Qorbobo sovğasi ─────────
# Mavsumning har kuni bir marta coin; 1-yanvarda katta sovğa. 1-yanvar sovğasini oçganlar
# orasidan kun tugagaç (2-yanvardan) tasodifiy ğoliblarga Premium beriladi.

DRAW_DONE_CACHE_SECONDS = 30 * 86400


def _rng():
    import random
    return random.SystemRandom()


def _gift_kind(day):
    return 'new_year' if (day.month, day.day) == (1, 1) else 'daily'


def gift_state(user):
    """Bugungi sovğa holati; mavsumdan taşqarida yoki coin ololmaydigan foydalanuvçida None."""
    if season() is None or not user.is_authenticated or getattr(user, 'is_finished', False):
        return None
    from .models import NewYearGift

    today = _today()
    gift = NewYearGift.objects.filter(user=user, day=today).first()
    return {'kind': _gift_kind(today), 'gift': gift, 'available': gift is None}


def claim_gift(user):
    """Bugungi sovğani beradi. Qaytaradi: (gift, yangi_berildimi); sovğa yöq bölsa (None, False)."""
    from django.db import IntegrityError, transaction
    from .models import NewYearGift

    state = gift_state(user)
    if state is None:
        return None, False
    if state['gift']:
        return state['gift'], False

    today, kind = _today(), state['kind']
    if kind == 'new_year':
        low, high = settings.NEW_YEAR_GIFT_BIG
        coins = _rng().randrange(low, high + 1, 50)
    else:
        low, high = settings.NEW_YEAR_GIFT_DAILY
        coins = _rng().randrange(low, high + 1, 5)
    try:
        with transaction.atomic():
            # Unikal çeklov (user, day): parallel ikki sörovdan faqat biri coin beradi
            gift = NewYearGift.objects.create(user=user, day=today, kind=kind, coins=coins)
            user.add_coins(coins, "🎄 Yangi yil sovğasi" if kind == 'new_year' else "🎅 Qorbobo sovğasi")
    except IntegrityError:
        return NewYearGift.objects.get(user=user, day=today), False
    return gift, True


def run_premium_draw(year=None):
    """1-yanvar sovğasini oçganlar orasida Premium qur'asi. Faqat bir marta; ğoliblar röyxatini qaytaradi.

    `year` berilmasa joriy mavsumdan olinadi va faqat 1-yanvar tugagaç (2-yanvardan) işlaydi.
    Qur'a allaqaçon ötkazilgan yoki hali erta bölsa None.
    """
    from django.db import IntegrityError, transaction
    from .models import CustomUser, Message, NewYearDraw, NewYearGift

    if year is None:
        current = season()
        if not current or current['phase'] != 'after' or _today() <= datetime.date(current['year'], 1, 1):
            return None
        year = current['year']
    cache = get_performance_cache()
    done_key = f'new-year-draw-done:{year}'
    if cache.get(done_key):
        return None
    if NewYearDraw.objects.filter(year=year).exists():
        cache.set(done_key, True, DRAW_DONE_CACHE_SECONDS)
        return None

    days = settings.NEW_YEAR_PREMIUM_DAYS
    try:
        with transaction.atomic():
            draw = NewYearDraw.objects.create(year=year)  # unikal: parallel ikkinçi çaqiruv şu yerda töxtaydi
            entries = list(NewYearGift.objects.filter(kind='new_year', day=datetime.date(year, 1, 1)))
            winners = _rng().sample(entries, min(settings.NEW_YEAR_PREMIUM_WINNERS, len(entries)))
            now = timezone.now()
            for gift in winners:
                user = CustomUser.objects.select_for_update().get(pk=gift.user_id)
                if user.is_premium and user.premium_expires_at and user.premium_expires_at > now:
                    user.premium_expires_at += datetime.timedelta(days=days)
                else:
                    user.is_premium = True
                    user.premium_purchased_at = now
                    user.premium_expires_at = now + datetime.timedelta(days=days)
                user.save(update_fields=['is_premium', 'premium_purchased_at', 'premium_expires_at'])
                gift.premium_won = True
                gift.save(update_fields=['premium_won'])
                until = timezone.localtime(user.premium_expires_at).strftime('%d.%m.%Y')
                Message.objects.create(
                    recipient=user, message_type='achievement',
                    title="🎉 Yangi yil qur'asida Premium yutdingiz!",
                    content=(f"Tabriklaymiz! 1-yanvar kuni sovğasini oçganlar orasidagi qur'ada siz {days} kunlik "
                             f"Premium yutdingiz. Premium {until} gaça amal qiladi."),
                )
            draw.winners = len(winners)
            draw.save(update_fields=['winners'])
    except IntegrityError:
        return None
    cache.set(done_key, True, DRAW_DONE_CACHE_SECONDS)
    return winners
