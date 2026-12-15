"""Marketda xarid cheklovi: har bir foydalanuvçi 30 kunda faqat 1 ta mahsulot oladi.

Hisob oxirgi (bekor qilinmagan) xariddan boşlanadi: masalan 20-dekabrda olsa, keyingisi
19-yanvardan mumkin. Bekor qilingan xarid (coin qaytarilgan) hisobga kirmaydi.
"""
from datetime import timedelta

from django.utils import timezone

PURCHASE_LIMIT_DAYS = 30


def last_active_purchase(user):
    from .models import ProductPurchase
    return (ProductPurchase.objects.filter(user=user).exclude(status='cancelled')
            .select_related('product').order_by('-purchased_at').first())


def next_purchase_at(user, now=None):
    """Keyingi xarid mumkin bölgan vaqt yoki None (hozir xarid qiliş mumkin)."""
    last = last_active_purchase(user)
    if last is None:
        return None
    available = last.purchased_at + timedelta(days=PURCHASE_LIMIT_DAYS)
    return available if available > (now or timezone.now()) else None


def limit_message(available_at):
    local = timezone.localtime(available_at)
    return (f"Marketdan {PURCHASE_LIMIT_DAYS} kunda faqat 1 ta mahsulot oliş mumkin. "
            f"Keyingi xarid: {local:%d.%m.%Y} soat {local:%H:%M} dan keyin.")
