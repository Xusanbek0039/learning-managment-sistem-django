def ai_admin_nav(request):
    """Sidebar'da "AI Boşqariş" havolasini körsatiş uçun flag.

    Faqat körinişni boşqaradi — haqiqiy ruxsat har bir view'da alohida tekşiriladi.
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {}
    if not (user.is_superuser or getattr(user, 'role', None) in ('admin', 'assistant_admin')):
        return {}
    from .permissions import can_use_ai_admin
    return {'ai_admin_allowed': can_use_ai_admin(user)}
