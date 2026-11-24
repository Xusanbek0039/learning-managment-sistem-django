def pending_product_review(request):
    """Yetkazilgan, lekin fikr qoldirilmagan xarid bölsa — base.html majburiy fikr oynasini körsatadi."""
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated or getattr(user, 'is_admin', False):
        return {}
    path = request.path or ''
    if path.startswith(('/api/', '/admin/', '/logout')):
        return {}
    from .reviews import pending_reviews, RATING_LABELS
    qs = pending_reviews(user)
    purchase = qs.first()
    if purchase is None:
        return {}
    return {
        'pending_review': purchase,
        'pending_review_count': qs.count(),
        'review_rating_labels': RATING_LABELS,
    }
