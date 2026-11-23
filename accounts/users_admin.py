"""Admin «Foydalanuvçilar» sahifasining umumiy mantiqi.

Sahifadagi röyxat, ommaviy amallar (bulk) endpointi va AI Foydalanuvçi
Boşqaruvçisi BIR XIL filtr va amal funksiyalaridan foydalanadi — şunda
"AI 37 ta topdi" bilan "sahifada 37 ta" har doim mos keladi.

Filtr parametrlari (GET yoki oddiy dict):
    q           — qidiruv: ism, familiya, username, telefon, email, #ID
                  (bir neçta söz — hammasi mos kelişi kerak; eski/yangi
                  alifbo farqi hisobga olinadi: "Shoxrux" == "Şoxrux")
    role        — student | teacher | admin | assistant_admin | staff
    profession  — yönaliş id
    status      — active | blocked
    group       — guruh id | none (guruhsiz öquvçilar)
    payment     — contract | balance
    dob         — has | missing
    flag        — online | new | inactive | finished | premium | no_telegram
    ids         — "1,2,3" (aniq foydalanuvçilar)
"""
import logging
import re
import threading
import time
from datetime import timedelta
from urllib.parse import urlencode

from django.db.models import Count, F, Q
from django.utils import timezone

from .alphabet import to_new_alphabet

logger = logging.getLogger(__name__)

ONLINE_WINDOW = timedelta(minutes=5)
INACTIVE_DAYS = 30
NEW_DAYS = 7
BULK_LIMIT = 5000
PER_PAGE_CHOICES = (25, 50, 100)
FILTER_KEYS = ('q', 'role', 'profession', 'status', 'group', 'payment', 'dob', 'flag')

ROLE_LABELS = {
    'student': "Öquvçi",
    'teacher': "Öqituvçi",
    'admin': "Admin",
    'assistant_admin': "Yordamçi admin",
    'staff': "Xodimlar",
}
FLAG_LABELS = {
    'online': "Hozir onlayn",
    'new': f"Yangi ({NEW_DAYS} kun)",
    'inactive': f"Faol emas ({INACTIVE_DAYS}+ kun)",
    'finished': "Kursni tugatgan",
    'premium': "Premium",
    'no_telegram': "Telegram ulanmagan",
}
SORT_LABELS = {
    'newest': "Yangi birinçi",
    'oldest': "Eski birinçi",
    'name': "Ism (A-Z)",
    'name_desc': "Ism (Z-A)",
    'activity': "Eng faol birinçi",
    'activity_asc': "Eng kam faol birinçi",
    'sid': "ID (ösiş)",
}
BULK_ACTIONS = {
    'block': "Bloklaş",
    'unblock': "Blokdan çiqariş",
    'finish': "Kursni tugatgan deb belgilaş",
    'unfinish': "Tugatgan belgisini olib taşlaş",
    'add_group': "Guruhga qöşiş",
    'remove_group': "Guruhdan çiqariş",
    'fix_names': "Ism-familiyani tuzatiş (Katta harf)",
}


def _user_model():
    from .models import CustomUser
    return CustomUser


# ---------------------------------------------------------------------------
#  Qidiruv
# ---------------------------------------------------------------------------
_OLD_LETTERS = (('ş', 'sh'), ('ç', 'ch'), ('ö', "o'"), ('ğ', "g'"))
_APOSTROPHES = "'‘’ʻʼ`"


def _variants(token):
    """Bitta söz uçun qidiruv variantlari: eski/yangi alifbo, apostrof turlari
    va boş harfi katta şakl (SQLite LIKE faqat ASCII uçun registrni farqlamaydi)."""
    t = token.lower()
    for a in _APOSTROPHES[1:]:
        t = t.replace(a, "'")
    new = to_new_alphabet(t)
    old = new
    for a, b in _OLD_LETTERS:
        old = old.replace(a, b)
    base = {t, new, old}
    out = set()
    for v in base:
        if not v:
            continue
        out.add(v)
        out.add(v.capitalize())
        if "'" in v:
            out.add(v.replace("'", "ʻ"))
            out.add(v.replace("'", "’"))
    return out


def search_q(query):
    """Q obyekt: har bir söz ism/familiya/username/telefon/email/ID dan biriga
    mos kelişi kerak (AND). Böş bölsa None."""
    query = (query or '').strip()
    if not query:
        return None
    if query.startswith('#') and query[1:].strip().isdigit():   # "#123" — aniq öquvçi ID
        n = query[1:].strip()
        return Q(student_id=int(n)) if len(n) <= 9 else Q(pk__in=[])
    # Telefon raqami böşliq/tire bilan yozilgan bölsa: "90 123-45-67"
    compact = re.sub(r'[\s()+\-]', '', query).lstrip('#')
    if compact.isdigit() and len(compact) >= 3:
        cond = Q(phone__icontains=compact)
        if len(compact) <= 9:
            cond |= Q(student_id=int(compact))
        return cond

    cond = Q()
    for raw in query.split()[:5]:
        tok = raw.strip(',.;')
        if tok.startswith('@'):
            tok = tok[1:]
        if not tok:
            continue
        if tok.startswith('#') and tok[1:].isdigit():
            cond &= Q(student_id=int(tok[1:]))
            continue
        tq = Q()
        for v in _variants(tok):
            tq |= (Q(first_name__icontains=v) | Q(last_name__icontains=v)
                   | Q(username__icontains=v))
        if tok.isdigit():
            tq |= Q(phone__icontains=tok)
            if len(tok) <= 9:
                tq |= Q(student_id=int(tok))
        elif '@' in tok or '.' in tok:
            tq |= Q(email__icontains=tok)
        cond &= tq
    return cond if cond else None


# ---------------------------------------------------------------------------
#  Filtr
# ---------------------------------------------------------------------------
def parse_ids(raw, limit=BULK_LIMIT):
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        items = raw
    else:
        items = str(raw).replace(';', ',').split(',')
    out = []
    for item in items:
        try:
            n = int(str(item).strip())
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in out:
            out.append(n)
        if len(out) >= limit:
            break
    return out


def filter_users(qs, params, now=None):
    """GET parametrlari (yoki dict) böyiça queryset'ni filtrlaydi."""
    now = now or timezone.now()

    def g(key):
        val = params.get(key) if hasattr(params, 'get') else None
        return str(val).strip() if val is not None else ''

    sq = search_q(g('q'))
    if sq is not None:
        qs = qs.filter(sq)

    role = g('role')
    if role == 'staff':
        qs = qs.filter(role__in=('admin', 'assistant_admin'))
    elif role in ('student', 'teacher', 'admin', 'assistant_admin'):
        qs = qs.filter(role=role)

    prof = g('profession')
    if prof.isdigit():
        qs = qs.filter(profession_id=int(prof))

    status = g('status')
    if status == 'blocked':
        qs = qs.filter(is_blocked=True)
    elif status == 'active':
        qs = qs.filter(is_blocked=False)

    need_distinct = False
    group = g('group')
    if group == 'none':
        qs = qs.filter(role='student', study_groups__isnull=True)
    elif group.isdigit():
        qs = qs.filter(study_groups__id=int(group))
        need_distinct = True

    payment = g('payment')
    if payment == 'contract':
        qs = qs.filter(student_balance__is_contract=True)
    elif payment == 'balance':
        qs = qs.filter(role='student').exclude(student_balance__is_contract=True)

    dob = g('dob')
    if dob == 'missing':
        qs = qs.filter(birth_date__isnull=True)
    elif dob == 'has':
        qs = qs.filter(birth_date__isnull=False)

    flag = g('flag')
    if flag == 'online':
        qs = qs.filter(last_activity__gte=now - ONLINE_WINDOW)
    elif flag == 'new':
        qs = qs.filter(date_joined__gte=now - timedelta(days=NEW_DAYS))
    elif flag == 'inactive':
        cutoff = now - timedelta(days=INACTIVE_DAYS)
        qs = qs.filter(is_blocked=False, date_joined__lt=cutoff).filter(
            Q(last_activity__lt=cutoff) | Q(last_activity__isnull=True))
    elif flag == 'finished':
        qs = qs.filter(is_finished=True)
    elif flag == 'premium':
        qs = qs.filter(is_premium=True)
    elif flag == 'no_telegram':
        qs = qs.filter(telegram_id__isnull=True)

    ids = parse_ids(params.get('ids') if hasattr(params, 'get') else None)
    if ids:
        qs = qs.filter(pk__in=ids)

    return qs.distinct() if need_distinct else qs


def apply_sort(qs, sort_by):
    if sort_by == 'name':
        return qs.order_by('first_name', 'last_name', 'pk')
    if sort_by == 'name_desc':
        return qs.order_by('-first_name', '-last_name', '-pk')
    if sort_by == 'oldest':
        return qs.order_by('date_joined', 'pk')
    if sort_by == 'activity':
        return qs.order_by(F('last_activity').desc(nulls_last=True), '-pk')
    if sort_by == 'activity_asc':
        return qs.order_by(F('last_activity').asc(nulls_first=True), 'pk')
    if sort_by == 'sid':
        return qs.order_by(F('student_id').asc(nulls_last=True), 'pk')
    return qs.order_by('-date_joined', '-pk')


def segment_counts(now=None):
    """Tezkor tab/çiplar uçun sonlar (2 ta sörov)."""
    CustomUser = _user_model()
    now = now or timezone.now()
    cutoff = now - timedelta(days=INACTIVE_DAYS)
    counts = CustomUser.objects.aggregate(
        all=Count('id'),
        students=Count('id', filter=Q(role='student')),
        teachers=Count('id', filter=Q(role='teacher')),
        staff=Count('id', filter=Q(role__in=('admin', 'assistant_admin'))),
        blocked=Count('id', filter=Q(is_blocked=True)),
        online=Count('id', filter=Q(last_activity__gte=now - ONLINE_WINDOW)),
        new=Count('id', filter=Q(date_joined__gte=now - timedelta(days=NEW_DAYS))),
        inactive=Count('id', filter=Q(is_blocked=False, date_joined__lt=cutoff) & (
            Q(last_activity__lt=cutoff) | Q(last_activity__isnull=True))),
        finished=Count('id', filter=Q(is_finished=True)),
        premium=Count('id', filter=Q(is_premium=True)),
        dob_missing=Count('id', filter=Q(role='student', birth_date__isnull=True)),
        contract=Count('id', filter=Q(student_balance__is_contract=True)),
    )
    counts['no_group'] = CustomUser.objects.filter(
        role='student', study_groups__isnull=True).count()
    return counts


def query_string(params, drop=('page',), **changes):
    """Joriy GET parametrlaridan yangi querystring (böş qiymatlar taşlanadi)."""
    data = {}
    for key in FILTER_KEYS + ('sort', 'per_page'):
        val = params.get(key) if hasattr(params, 'get') else None
        if val:
            data[key] = val
    for key in drop:
        data.pop(key, None)
    for key, val in changes.items():
        if val in (None, ''):
            data.pop(key, None)
        else:
            data[key] = val
    return urlencode(data)


def users_page_url(params):
    """Admin röyxat sahifasiga filtrlangan havola (AI javoblari uçun)."""
    from django.urls import reverse
    qs = query_string(params, drop=('page', 'ids'))
    return reverse('admin_users') + (f'?{qs}' if qs else '')


def describe_filters(params, groups_by_id=None, professions_by_id=None):
    """Faol filtrlar: [(kalit, matn)] — çiplar va AI xulosasi uçun."""
    out = []

    def g(key):
        return str(params.get(key) or '').strip()

    if g('q'):
        out.append(('q', f'"{g("q")}"'))
    if g('role') in ROLE_LABELS:
        out.append(('role', ROLE_LABELS[g('role')]))
    if g('profession'):
        name = (professions_by_id or {}).get(g('profession'), "Yönaliş")
        out.append(('profession', name))
    if g('status') == 'blocked':
        out.append(('status', "Bloklangan"))
    elif g('status') == 'active':
        out.append(('status', "Faol"))
    if g('group') == 'none':
        out.append(('group', "Guruhsiz öquvçilar"))
    elif g('group'):
        out.append(('group', (groups_by_id or {}).get(g('group'), "Guruh")))
    if g('payment') == 'contract':
        out.append(('payment', "Şartnoma"))
    elif g('payment') == 'balance':
        out.append(('payment', "Oddiy (balans)"))
    if g('dob') == 'missing':
        out.append(('dob', "Tuğilgan sana yöq"))
    elif g('dob') == 'has':
        out.append(('dob', "Tuğilgan sana bor"))
    if g('flag') in FLAG_LABELS:
        out.append(('flag', FLAG_LABELS[g('flag')]))
    return out


# ---------------------------------------------------------------------------
#  Ommaviy amallar
# ---------------------------------------------------------------------------
def fix_name(value):
    """"ali  VALIYEV" -> "Ali Valiyev"; "abdu-RAHMON" -> "Abdu-Rahmon";
    "o'g'li" -> "O'g'li" (apostrofdan keyingi harf kiçik qoladi)."""
    def cap(word):
        return '-'.join(p[:1].upper() + p[1:].lower() for p in word.split('-'))
    return ' '.join(cap(w) for w in (value or '').split() if w)


def eligible_queryset(action, qs, group=None):
    """Amal ma'noli bölgan foydalanuvçilar (allaqaçon bloklanganni qayta
    bloklamaymiz, adminlarga tegmaymiz va h.k.)."""
    if action == 'block':
        return qs.exclude(role='admin').exclude(is_superuser=True).filter(is_blocked=False)
    if action == 'unblock':
        return qs.filter(is_blocked=True)
    if action == 'finish':
        return qs.filter(role='student', is_finished=False)
    if action == 'unfinish':
        return qs.filter(role='student', is_finished=True)
    if action == 'add_group':
        return qs.filter(role='student').exclude(study_groups=group) if group else qs.none()
    if action == 'remove_group':
        return qs.filter(study_groups=group) if group else qs.none()
    if action == 'fix_names':
        return qs
    return qs.none()


def preview_bulk(action, ids, group=None):
    """Amal bajarilmasdan oldin: neçta foydalanuvçiga ta'sir qiladi + namunalar."""
    CustomUser = _user_model()
    base = CustomUser.objects.filter(pk__in=ids[:BULK_LIMIT])
    qs = eligible_queryset(action, base, group)
    if action == 'fix_names':
        changes = []
        for u in qs.only('id', 'first_name', 'last_name').iterator(chunk_size=500):
            nf, nl = fix_name(u.first_name), fix_name(u.last_name)
            if nf != (u.first_name or '') or nl != (u.last_name or ''):
                changes.append((u.pk, f"{u.first_name} {u.last_name}".strip(), f"{nf} {nl}".strip()))
        return {
            'count': len(changes),
            'ids': [c[0] for c in changes],
            'samples': [f"{old} → {new}" for _pk, old, new in changes[:6]],
        }
    eligible_ids = list(qs.values_list('pk', flat=True)[:BULK_LIMIT])
    samples = [
        f"{(u.first_name + ' ' + u.last_name).strip() or u.username}"
        for u in CustomUser.objects.filter(pk__in=eligible_ids[:6]).only('first_name', 'last_name', 'username')
    ]
    return {'count': len(eligible_ids), 'ids': eligible_ids, 'samples': samples}


def run_bulk(action, ids, group=None, notify=True):
    """Ommaviy amalni bajaradi. Qaytaradi: {'done', 'skipped', 'names', 'action'}.

    Bloklaş/tugatiş har bir foydalanuvçi uçun save(update_fields=...) bilan —
    email-bildiriş signallari (email_signals.py) xuddi bitta tugma bilan
    bajarilgandagidek işlaydi."""
    CustomUser = _user_model()
    ids = parse_ids(ids)
    base = CustomUser.objects.filter(pk__in=ids)
    qs = eligible_queryset(action, base, group)
    done, names, tg = 0, [], []

    if action in ('block', 'unblock', 'finish', 'unfinish'):
        field, value = {
            'block': ('is_blocked', True), 'unblock': ('is_blocked', False),
            'finish': ('is_finished', True), 'unfinish': ('is_finished', False),
        }[action]
        for u in qs.only('id', 'first_name', 'last_name', 'username', 'role',
                         'is_blocked', 'is_finished', 'telegram_id'):
            setattr(u, field, value)
            u.save(update_fields=[field])
            done += 1
            if len(names) < 8:
                names.append(u.full_name or u.username)
            if notify and u.telegram_id:
                text = _notify_text(action, u)
                if text:
                    tg.append((u.telegram_id, text))
    elif action == 'add_group' and group is not None:
        users = list(qs.only('id', 'first_name', 'last_name', 'username'))
        group.students.add(*users)
        done = len(users)
        names = [u.full_name or u.username for u in users[:8]]
    elif action == 'remove_group' and group is not None:
        users = list(qs.only('id', 'first_name', 'last_name', 'username'))
        group.students.remove(*users)
        done = len(users)
        names = [u.full_name or u.username for u in users[:8]]
    elif action == 'fix_names':
        for u in qs.only('id', 'first_name', 'last_name').iterator(chunk_size=500):
            nf, nl = fix_name(u.first_name), fix_name(u.last_name)
            if nf != (u.first_name or '') or nl != (u.last_name or ''):
                CustomUser.objects.filter(pk=u.pk).update(first_name=nf, last_name=nl)
                done += 1
                if len(names) < 8:
                    names.append(f"{u.first_name} {u.last_name}".strip() + f" → {nf} {nl}".rstrip())

    if tg:
        notify_users_bulk(tg)
    return {'action': action, 'done': done, 'skipped': max(0, len(ids) - done), 'names': names}


def _notify_text(action, u):
    name = u.full_name or u.username
    if action == 'block':
        return (f"🚫 <b>Hisobingiz bloklandi!</b>\n\n👤 {name}\n\n"
                f"❌ Sizning hisobingiz admin tomonidan bloklandi.\n"
                f"📞 Qöşimça ma'lumot uçun adminstratsiya bilan boğlaning.")
    if action == 'unblock':
        return (f"✅ <b>Hisobingiz blokdan çiqarildi!</b>\n\n👤 {name}\n\n"
                f"🎉 Hisobingiz oçildi. Endi tizimdan foydalanişingiz mumkin.")
    if action == 'finish':
        return (f"🎓 <b>Kursni tugatgan deb belgilandingiz!</b>\n\n👤 {name}\n\n"
                f"✅ Tabriklaymiz! Endi siz yangi kurslarga yozila olmaysiz va "
                f"tölovlar röyxatidan çiqarildingiz.")
    return None


def notify_users_bulk(pairs):
    """[(telegram_id, matn)] — bitta fon oqimida ketma-ket yuboradi
    (Telegram limiti: soniyasiga ~30 xabar)."""
    from django.conf import settings
    token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    if not token or not pairs:
        return

    def _send():
        from telegram_bot import premium
        for chat_id, text in pairs:
            try:
                premium.send_message(token, chat_id, text)
            except Exception:
                logger.exception("users bulk notify: xatolik (telegram_id=%s)", chat_id)
            time.sleep(0.05)

    threading.Thread(target=_send, daemon=True).start()
