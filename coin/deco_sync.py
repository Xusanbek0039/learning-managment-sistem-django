"""Katalogni (coin/deco_catalog.py) bazaga yoziş: yangilarini qöşadi, mavjudlarini yangilaydi.

Admin özgartirgan narx/faollik saqlanadi (`keep_admin_edits=True`), faqat körinişi (params),
nomi, cheklangan soni va tartibi katalogdan olinadi.
"""
from django.utils import timezone

from .deco_catalog import iter_catalog


def sync_catalog(DecoItem, keep_admin_edits=True):
    created = updated = 0
    tz = timezone.get_default_timezone()
    for order, (key, slot, name, price, params, extra) in enumerate(iter_catalog()):
        avail = extra.get('available_from')
        if avail is not None and timezone.is_naive(avail):
            avail = timezone.make_aware(avail, tz)
        fields = {'slot': slot, 'name': name, 'params': params, 'sort_order': order,
                  'stock': extra.get('stock'), 'available_from': avail}
        obj = DecoItem.objects.filter(key=key).first()
        if obj is None:
            DecoItem.objects.create(key=key, price=price, **fields)
            created += 1
            continue
        if not keep_admin_edits:
            fields['price'] = price
        for k, v in fields.items():
            setattr(obj, k, v)
        obj.save()
        updated += 1
    return created, updated
