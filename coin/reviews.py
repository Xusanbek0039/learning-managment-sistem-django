"""Xaridor fikrlari: admin "yetkazildi" deb belgilagandan keyin öquvçidan majburiy fikr.

- pending_reviews(user)  — fikr kutilayotgan xaridlar
- review_stats(product)  — örtaça baho, soni, taqsimot
- create_review(...)     — tekşiruv + yaratiş + guruhga e'lon
"""
from html import escape

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count

from .models import ActivityLog, ProductPurchase, ProductReview

MIN_REVIEW_LENGTH = 10
MAX_REVIEW_LENGTH = 1000
MAX_REVIEW_IMAGE = 5 * 1024 * 1024
RATING_LABELS = {1: "Yomon", 2: "Ortaça emas", 3: "Yaxşi", 4: "Juda yaxşi", 5: "Ajoyib"}


def pending_reviews(user):
    """Yetkazilgan, fikr söralgan va hali fikr qoldirilmagan xaridlar (eng eskisi birinçi)."""
    if not user or not user.is_authenticated:
        return ProductPurchase.objects.none()
    return (ProductPurchase.objects
            .filter(user=user, status='delivered', review_requested_at__isnull=False, review__isnull=True)
            .select_related('product')
            .order_by('review_requested_at'))


def review_stats(product_id):
    rows = (ProductReview.objects.filter(product_id=product_id, is_hidden=False)
            .values('rating').annotate(n=Count('id')))
    distribution = {str(i): 0 for i in range(1, 6)}
    total = weighted = 0
    for row in rows:
        if 1 <= row['rating'] <= 5:
            distribution[str(row['rating'])] = row['n']
            total += row['n']
            weighted += row['rating'] * row['n']
    return {
        'avg': round(weighted / total, 1) if total else 0,
        'count': total,
        'distribution': distribution,
    }


def _clean(purchase, user, rating, content, image):
    if purchase.user_id != user.pk:
        raise ValidationError("Bu xarid sizga tegişli emas.")
    if purchase.status != 'delivered':
        raise ValidationError("Mahsulot hali yetkazilmagan.")
    if ProductReview.objects.filter(purchase=purchase).exists():
        raise ValidationError("Bu xarid uçun fikr allaqaçon qoldirilgan.")
    try:
        rating = int(rating)
    except (TypeError, ValueError):
        raise ValidationError("Iltimos, 1 dan 5 gaça baho tanlang ⭐")
    if not 1 <= rating <= 5:
        raise ValidationError("Iltimos, 1 dan 5 gaça baho tanlang ⭐")
    content = (content or '').strip()
    if len(content) < MIN_REVIEW_LENGTH:
        raise ValidationError(f"Fikringizni kamida {MIN_REVIEW_LENGTH} ta belgi bilan yozing ✍️")
    if len(content) > MAX_REVIEW_LENGTH:
        raise ValidationError(f"Fikr {MAX_REVIEW_LENGTH} belgidan oşmasin.")
    if image:
        from accounts.security import validate_image_file
        validate_image_file(image, max_size=MAX_REVIEW_IMAGE)
        if image.name.lower().endswith(('.svg', '.svgz', '.gif')):
            raise ValidationError("Faqat JPG, PNG yoki WEBP rasm yuklang.")
    return rating, content


def create_review(purchase, user, rating, content, image=None):
    """Fikrni yaratadi. Xato bölsa ValidationError (xabar öquvçiga körsatiladi)."""
    rating, content = _clean(purchase, user, rating, content, image)
    try:
        with transaction.atomic():
            review = ProductReview.objects.create(
                purchase=purchase, product=purchase.product, user=user,
                rating=rating, content=content, image=image or '',
            )
            ActivityLog.objects.create(
                user=user, action_type='comment_product',
                description=f"Xaridor fikri qoldirdi ({rating}★): {purchase.product.name}",
            )
            transaction.on_commit(lambda: announce_review(review))
    except IntegrityError:
        raise ValidationError("Bu xarid uçun fikr allaqaçon qoldirilgan.")
    return review


def announce_review(review):
    """Boşqalarni qiziqtiriş uçun guruhga rasmli xabar."""
    from telegram_bot.utils import notify_group_photo

    product = review.product
    name = escape(review.user.full_name or review.user.username)
    text = review.content if len(review.content) <= 300 else review.content[:300].rstrip() + '…'
    stars = '⭐️' * review.rating
    caption = (
        f"{stars} <b>Yangi xaridor fikri!</b>\n\n"
        f"👤 <b>{name}</b> market'dan <b>«{escape(product.name)}»</b> ni coin evaziga oldi.\n\n"
        f"💬 <i>«{escape(text)}»</i>\n\n"
        f"🪙 Narxi: <b>{product.coin_price}</b> coin\n"
        f"🚀 Siz ham coin töplang va öz sovğangizni oling!"
    )
    site = getattr(settings, 'SITE_URL', '') or ''
    keyboard = None
    if site:
        keyboard = [[{'text': "🛍 Mahsulotni körish", 'url': f"{site}/market/{product.token}/"}]]
    photo_url = ''
    if review.image and site:
        photo_url = f"{site}{review.image.url}"
    elif product.image and site:
        photo_url = f"{site}{product.image.url}"
    notify_group_photo(photo_url, caption, inline_keyboard=keyboard)
