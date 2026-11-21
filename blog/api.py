"""
husanbek-coder.uz portfolio uçun blog API.

Portfolio server tomondan (X-API-Key sarlavhasi bilan) postning like va
izohlarini oladi va post tagida körsatadi. Kalit `PORTFOLIO_API_KEY`
sozlamasida; böş bölsa API yopiq (401).

Faqat post sahifasida allaqaçon ommaviy körinadigan ma'lumot qaytariladi:
ism-familiya va profil rasmi. Telefon, username va boşqa maydonlar YÖQ.
"""
import hmac
from urllib.parse import urljoin

from django.conf import settings
from django.db.models import Count
from django.http import JsonResponse
from django.views.decorators.http import require_GET

from .models import Post

MAX_LIKERS = 200
MAX_COMMENTS = 300

_USER_FIELDS = ('user__first_name', 'user__last_name', 'user__photo')


def _authorized(request) -> bool:
    expected = getattr(settings, 'PORTFOLIO_API_KEY', '')
    given = request.headers.get('X-API-Key', '')
    return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())


def _person(user) -> dict:
    return {
        'name': user.get_full_name() or "ITC o'quvçisi",
        'initials': user.get_initials() or '?',
        'photo': urljoin(settings.SEO_CANONICAL_ORIGIN + '/', user.photo.url) if user.photo else None,
    }


def _json(data, status=200):
    response = JsonResponse(data, status=status, json_dumps_params={'ensure_ascii': False})
    # Javob kalit bilan berilgan — oraliq keşlar (nginx/CDN) saqlamasin.
    response['Cache-Control'] = 'no-store'
    return response


@require_GET
def post_engagement(request, token):
    if not _authorized(request):
        return _json({'detail': 'Unauthorized'}, status=401)

    post = Post.objects.filter(token=token, is_published=True).only('pk', 'token').first()
    if post is None:
        return _json({'detail': 'Not found'}, status=404)

    likes = (
        post.likes.select_related('user')
        .only('created_at', *_USER_FIELDS)
        .order_by('-created_at', '-pk')[:MAX_LIKERS]
    )
    comments = (
        post.comments.select_related('user')
        .only('content', 'created_at', *_USER_FIELDS)
        .annotate(likes_total=Count('likes'))
        .order_by('-created_at', '-pk')[:MAX_COMMENTS]
    )

    return _json({
        'token': post.token,
        'likes_count': post.likes.count(),
        'likers': [_person(like.user) for like in likes],
        'comments_count': post.comments.count(),
        'comments': [
            {
                'id': c.pk,
                'author': _person(c.user),
                'text': c.content,
                'created_at': c.created_at.isoformat(),
                'likes': c.likes_total,
            }
            for c in comments
        ],
    })
