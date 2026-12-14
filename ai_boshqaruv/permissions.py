"""AI Boşqariş ruxsatlari.

Kiriş huquqi:
  * superuser (``is_superuser``) yoki asosiy admin (``role == 'admin'``);
  * yordamçi admin — faqat superuser/admin unga ``ai_admin.use`` ruxsatini
    AÇIQ bergan bölsa (rol permission röyxatida yozilgan bölişi şart;
    ``super_admin`` rolining "hammasi" qoidasi bu ruxsatni avtomatik bermaydi).
Öqituvçi, öquvçi, ota-ona — heç qaçon.
"""
from functools import wraps

from django.http import JsonResponse
from django.shortcuts import redirect
from django.contrib import messages

AI_ADMIN_PERMISSION = 'ai_admin.use'


def can_use_ai_admin(user) -> bool:
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if not getattr(user, 'is_active', False) or getattr(user, 'is_blocked', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    role = getattr(user, 'role', None)
    if role == 'admin':
        return True
    if role == 'assistant_admin':
        assistant_role = getattr(user, 'assistant_role', None)
        if assistant_role is None or not assistant_role.is_active:
            return False
        stored = assistant_role.permissions if isinstance(assistant_role.permissions, list) else []
        return AI_ADMIN_PERMISSION in stored
    return False


def ai_admin_required(json_response=False):
    """View dekoratori — har bir sörovda server tomonda tekşiradi."""
    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                if json_response:
                    return JsonResponse({'error': "Tizimga kiring."}, status=401)
                from django.contrib.auth.views import redirect_to_login
                return redirect_to_login(request.get_full_path())
            if not can_use_ai_admin(user):
                if json_response:
                    return JsonResponse({'error': "AI Boşqariş bölimiga ruxsatingiz yöq."}, status=403)
                messages.error(request, "AI Boşqariş bölimiga ruxsatingiz yöq.")
                return redirect('home')
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
