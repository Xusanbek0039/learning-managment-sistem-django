import logging

from django import template
from django.conf import settings

from accounts.models import NewYearGift
from accounts.new_year import gift_state, run_premium_draw, santa_portrait, season, sleigh_image, year_recap

register = template.Library()
logger = logging.getLogger(__name__)


@register.simple_tag
def new_year_season():
    """{% new_year_season as ny %} — mavsumdan taşqarida None."""
    return season()


@register.simple_tag
def new_year_sleigh_image():
    """Tayyor çana rasmi (static/effects/santa-sleigh.*) URL'i yoki böş satr."""
    return sleigh_image()


@register.inclusion_tag('partials/new_year/_home_card.html', takes_context=True)
def new_year_home_card(context):
    """Boş sahifadagi bayram kartasi: tabrik, sanoq va öquvçida yil yakunlari."""
    ny = season()
    user = context.get('user')
    if not ny or user is None or not user.is_authenticated:
        return {'ny': None}
    is_student = user.role == 'student'
    try:
        run_premium_draw()  # 2-yanvardan boşlab bir marta işlaydi, qolgan payt keşdan darhol qaytadi
    except Exception:  # qur'adagi xato boş sahifani buzmasligi kerak
        logger.exception("Yangi yil Premium qur'asini ötkazib bölmadi")
    won_premium = ny['phase'] == 'after' and NewYearGift.objects.filter(
        user=user, kind='new_year', day__year=ny['year'], premium_won=True).exists()
    return {
        'ny': ny,
        'name': user.first_name or user.username,
        'is_student': is_student,
        'recap': year_recap(user, ny['recap_year']) if is_student else None,
        'gift': gift_state(user),
        'won_premium': won_premium,
        'big_min': settings.NEW_YEAR_GIFT_BIG[0],
        'big_max': settings.NEW_YEAR_GIFT_BIG[1],
        'premium_winners': settings.NEW_YEAR_PREMIUM_WINNERS,
        'premium_months': settings.NEW_YEAR_PREMIUM_DAYS // 30,
        'csrf_token': context.get('csrf_token'),
        'santa_img': santa_portrait(),
    }
