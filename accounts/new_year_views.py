from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from . import new_year


@login_required
@require_POST
def claim_gift(request):
    """Bugungi Qorbobo sovğasini oçiş. Kuniga bir marta; qayta bosilsa oldingi natija qaytadi."""
    gift, created = new_year.claim_gift(request.user)
    if gift is None:
        return JsonResponse({'ok': False, 'error': 'unavailable'}, status=400)
    request.user.refresh_from_db(fields=['coins'])
    return JsonResponse({
        'ok': True,
        'created': created,
        'kind': gift.kind,
        'coins': gift.coins,
        'balance': request.user.coins,
    })
