"""AI Foydalanuvçi Boşqaruvçisi (v2) — admin paneldagi "Foydalanuvçilar"
sahifasi uçun sun'iy intellekt yordamçisi.

Ikki rejimda işlaydi:

1. **OpenAI agent rejimi** (OPENAI_API_KEY sozlangan bölsa):
   GPT modeli function-calling orqali vositalarni özi tanlab çaqiradi:
   aqlli qidiruv (eski/yangi alifbo, xato yozilgan ismlar), töliq profil,
   kengaytirilgan statistika, murakkab filtrlar (guruh, yönaliş, faolsizlik,
   yoş, tuğilgan kun, şartnoma...), guruhlar röyxati, dublikat akkauntlarni
   topiş, ma'lumotlar sifati hisoboti hamda HARAKATLAR.

2. **Offline rejim** (API kalit yöq bölsa): eng köp uçraydigan savol va
   buyruqlarni qoidalar asosida bajaradi (filtr sözlarini taniydi:
   "guruhsiz öquvçilar", "30 kundan beri kirmaganlar", "tanlanganlarni
   blokla"...).

Ommaviy amallar XAVFSIZLIGI:
- Köp foydalanuvçiga ta'sir qiluvçi amal (bulk_action) DARHOL bajarilmaydi:
  server neçta foydalanuvçiga ta'sir qilişini hisoblab, imzolangan
  (django.core.signing) tasdiqlaş tokenini qaytaradi. UI "Tasdiqlaş"
  tugmasini körsatadi; faqat admin bosganda execute_pending() bajaradi.
  Token 15 daqiqa amal qiladi va faqat uni yaratgan adminga tegişli.
- Admin va superuser hisoblari bloklanmaydi/öçirilmaydi.
- Öçiriş faqat bitta foydalanuvçi uçun va ikki bosqiçli tasdiq bilan.
"""
import difflib
import json
import re
from datetime import date, timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from . import users_admin as ua
from .alphabet import to_new_alphabet

# ---------------------------------------------------------------------------
#  Konfiguratsiya
# ---------------------------------------------------------------------------
DEFAULT_MODEL = "gpt-4o-mini"   # settings.USERS_AI_MODEL bilan almaştirsa böladi
AI_MAX_TOKENS = 1800
AI_TEMPERATURE = 0.2
AGENT_MAX_STEPS = 10
MAX_LIST_RESULTS = 30
HISTORY_TURNS = 6
PENDING_MAX_AGE = 15 * 60
PENDING_SALT = 'accounts.users_ai.pending'

_PROTECTED_ROLES = ('admin',)


def _model_name():
    return (getattr(settings, 'USERS_AI_MODEL', '') or '').strip() or DEFAULT_MODEL


def _user_model():
    from .models import CustomUser
    return CustomUser


# ---------------------------------------------------------------------------
#  Kontekst: sahifa holati + bitta sörov davomida yiğiladigan natijalar
# ---------------------------------------------------------------------------
class AIContext:
    def __init__(self, admin=None, selected_ids=None, page_params=None):
        self.admin = admin
        self.selected_ids = ua.parse_ids(selected_ids or [])
        self.page_params = dict(page_params or {})
        self.links = []
        self.tools_used = []
        self.pending = None
        self.refresh = False

    def add_link(self, user):
        url = _user_url(user.pk)
        if url and all(l['url'] != url for l in self.links):
            self.links.append({'url': url, 'label': _user_name(user)})

    def result(self, answer, ok=True, mode='openai'):
        return {
            'answer': answer or "Javob olinmadi.",
            'links': self.links[:12],
            'mode': mode,
            'tools_used': self.tools_used,
            'pending': self.pending,
            'refresh': self.refresh,
            'ok': ok,
        }


# ---------------------------------------------------------------------------
#  Umumiy yordamçilar
# ---------------------------------------------------------------------------
def _norm(text):
    t = (text or '').lower()
    for a in "‘’ʻʼ`":
        t = t.replace(a, "'")
    return re.sub(r'\s+', ' ', to_new_alphabet(t)).strip()


def _role_label(user):
    return ua.ROLE_LABELS.get(user.role, user.role)


def _user_name(user):
    return (user.full_name or '').strip() or user.username


def _user_url(pk):
    try:
        return reverse('admin_user_view', args=[int(pk)])
    except Exception:
        return None


def _is_protected(user):
    return user.role in _PROTECTED_ROLES or user.is_superuser


def _ago(dt):
    if not dt:
        return None
    days = (timezone.now() - dt).days
    if days <= 0:
        mins = int((timezone.now() - dt).total_seconds() // 60)
        return f"{mins} daqiqa oldin" if mins < 60 else f"{mins // 60} soat oldin"
    return f"{days} kun oldin"


def _row(u, groups=False):
    row = {
        'user_id': u.pk,
        'name': _user_name(u),
        'username': u.username,
        'role': _role_label(u),
        'blocked': bool(u.is_blocked),
        'profile_url': _user_url(u.pk),
    }
    if u.student_id:
        row['student_id'] = u.student_id
    if u.phone:
        row['phone'] = u.phone
    if u.is_finished:
        row['finished'] = True
    row['last_activity'] = _ago(u.last_activity) or "heç qaçon"
    if groups:
        row['groups'] = [g.name for g in u.study_groups.all()][:4]
    return row


def _find_users(query, limit=8, fuzzy=True):
    """Aqlli qidiruv: 1) barça sözlar mos (AND), 2) birorta söz (OR),
    3) xato yozilgan ismlar (fuzzy). Natija: (users, match_type)."""
    CustomUser = _user_model()
    query = (query or '').strip()
    if not query:
        return [], 'none'
    nq = _norm(query)

    def rank(u):
        full = _norm(f"{u.first_name} {u.last_name}")
        rev = _norm(f"{u.last_name} {u.first_name}")
        if nq in (full, rev, _norm(u.username)):
            return (0, full)
        if full.startswith(nq) or rev.startswith(nq):
            return (1, full)
        if any(nq == _norm(x) for x in (u.first_name, u.last_name)):
            return (2, full)
        return (3, full)

    sq = ua.search_q(query)
    users = list(CustomUser.objects.filter(sq)[:200]) if sq is not None else []
    match = 'exact'
    if not users:
        tokens = [t for t in query.split() if len(t) >= 3]
        or_q = Q()
        for tok in tokens:
            tq = ua.search_q(tok)
            if tq is not None:
                or_q |= tq
        if or_q:
            users = list(CustomUser.objects.filter(or_q)[:200])
            match = 'partial'
    if not users and fuzzy and len(nq) >= 3:
        rows = list(CustomUser.objects.values_list('pk', 'first_name', 'last_name')[:30000])
        keys = {}
        for pk, fn, ln in rows:
            for key in (_norm(f"{fn} {ln}"), _norm(f"{ln} {fn}"), _norm(fn), _norm(ln)):
                if key:
                    keys.setdefault(key, set()).add(pk)
        close = difflib.get_close_matches(nq, list(keys), n=6, cutoff=0.72)
        pks = []
        for key in close:
            pks.extend(p for p in keys[key] if p not in pks)
        users = list(CustomUser.objects.filter(pk__in=pks[:40]))
        match = 'fuzzy' if users else 'none'
    users.sort(key=rank)
    return users[:limit], (match if users else 'none')


def _find_groups(name):
    from .models import StudyGroup
    name = (name or '').strip()
    if not name:
        return []
    q = Q()
    for v in ua._variants(name):
        q |= Q(name__icontains=v)
    groups = list(StudyGroup.objects.filter(q).select_related('profession')[:10])
    exact = [g for g in groups if _norm(g.name) == _norm(name)]
    return exact or groups


def _find_profession(name):
    from .models import Profession
    q = Q()
    for v in ua._variants((name or '').strip()):
        q |= Q(name__icontains=v)
    return list(Profession.objects.filter(q)[:5]) if q else []


# ---------------------------------------------------------------------------
#  Kriteriyalar -> queryset (filter_users va bulk_action uçun umumiy)
# ---------------------------------------------------------------------------
_PAGE_KEYS = ('q', 'role', 'status', 'payment', 'flag')


def _criteria_queryset(ctx, criteria):
    """Qaytaradi: (queryset | None, tavsif röyxati, sahifa parametrlari | None, xato | None)."""
    CustomUser = _user_model()
    c = dict(criteria or {})
    params, extra, desc = {}, Q(), []
    names_by_id = {'group': {}, 'profession': {}}
    page_ok = True

    if c.get('page_filters') and ctx.page_params:
        for k, v in ctx.page_params.items():
            if k in ua.FILTER_KEYS and v:
                params[k] = v
        desc.append("sahifadagi joriy filtrlar")

    for key in _PAGE_KEYS:
        val = c.get(key)
        if val not in (None, ''):
            params[key] = str(val)

    if c.get('group_id'):
        params['group'] = str(int(c['group_id']))
    elif c.get('group_name'):
        groups = _find_groups(c['group_name'])
        if not groups:
            return None, desc, None, f"'{c['group_name']}' nomli guruh topilmadi."
        if len(groups) > 1:
            names = ', '.join(f"{g.name} (id={g.pk})" for g in groups[:6])
            return None, desc, None, f"Bir neçta guruh mos keldi: {names}. Qaysi biri?"
        params['group'] = str(groups[0].pk)
    if params.get('group', '').isdigit():
        from .models import StudyGroup
        grp = StudyGroup.objects.filter(pk=int(params['group'])).only('name').first()
        if grp is None:
            return None, desc, None, "Guruh topilmadi."
        names_by_id['group'][params['group']] = f"guruh: {grp.name}"
    if c.get('no_group'):
        params['group'] = 'none'

    if c.get('profession_name'):
        profs = _find_profession(c['profession_name'])
        if not profs:
            return None, desc, None, f"'{c['profession_name']}' yönaliş topilmadi."
        params['profession'] = str(profs[0].pk)
        names_by_id['profession'][params['profession']] = f"yönaliş: {profs[0].name}"

    if c.get('dob_missing'):
        params['dob'] = 'missing'

    now = timezone.now()
    today = timezone.localdate()
    if c.get('inactive_days'):
        days = max(1, int(c['inactive_days']))
        cutoff = now - timedelta(days=days)
        extra &= Q(is_blocked=False, date_joined__lt=cutoff) & (
            Q(last_activity__lt=cutoff) | Q(last_activity__isnull=True))
        page_ok = page_ok and days == ua.INACTIVE_DAYS
        if days == ua.INACTIVE_DAYS:
            params['flag'] = 'inactive'      # tavsifi describe_filters'dan keladi
        else:
            desc.append(f"{days}+ kun faol bölmagan")
    if c.get('joined_within_days'):
        days = max(1, int(c['joined_within_days']))
        extra &= Q(date_joined__gte=now - timedelta(days=days))
        desc.append(f"oxirgi {days} kunda qöşilgan")
        page_ok = False
    for key, op in (('joined_from', 'gte'), ('joined_to', 'lte')):
        if c.get(key):
            try:
                d = date.fromisoformat(str(c[key])[:10])
            except ValueError:
                return None, desc, None, f"{key} sanasi notöğri (YYYY-MM-DD kerak)."
            extra &= Q(**{f'date_joined__date__{op}': d})
            page_ok = False
    if c.get('age_min') is not None or c.get('age_max') is not None:
        if c.get('age_min') is not None:   # yoşi >= N  =>  tuğilgan <= bugun - N yil
            n = int(c['age_min'])
            extra &= Q(birth_date__lte=_years_ago(today, n))
        if c.get('age_max') is not None:   # yoşi <= N  =>  tuğilgan > bugun - (N+1) yil
            n = int(c['age_max'])
            extra &= Q(birth_date__gt=_years_ago(today, n + 1))
        page_ok = False
    if c.get('birthday_this_month'):
        extra &= Q(birth_date__month=today.month)
        page_ok = False
    if c.get('gender') in ('male', 'female'):
        extra &= Q(gender=c['gender'])
        page_ok = False

    ids = []
    if c.get('selected'):
        if not ctx.selected_ids:
            return None, desc, None, "Sahifada heç kim belgilanmagan (checkbox)."
        ids = list(ctx.selected_ids)
        desc.append(f"belgilangan {len(ids)} ta")
        page_ok = False
    if c.get('user_ids'):
        given = ua.parse_ids(c['user_ids'])
        ids = [i for i in ids if i in given] if ids else given
        page_ok = False

    qs = ua.filter_users(CustomUser.objects.all(), params)
    if extra:
        qs = qs.filter(extra)
    if ids:
        qs = qs.filter(pk__in=ids)
    labels = ua.describe_filters(params, names_by_id['group'], names_by_id['profession'])
    desc = [label for _k, label in labels] + [d for d in desc if d != "sahifadagi joriy filtrlar"]
    return qs, desc, (params if page_ok and params else None), None


def _years_ago(today, years):
    try:
        return today.replace(year=today.year - years)
    except ValueError:  # 29-fevral
        return today.replace(year=today.year - years, day=28)


# ---------------------------------------------------------------------------
#  TOOL implementatsiyalari — har biri dict qaytaradi (LLM ga JSON böladi)
# ---------------------------------------------------------------------------
def tool_search_users(ctx, query, limit=8):
    users, match = _find_users(query, limit=min(int(limit or 8), MAX_LIST_RESULTS))
    if not users:
        return {'found': [], 'note': "Bunday foydalanuvçi topilmadi."}
    for u in users:
        ctx.add_link(u)
    note = {
        'exact': None,
        'partial': "Barça sözlar birga mos kelmadi — qisman mos kelganlar.",
        'fuzzy': "Aniq mos kelmadi — ismi öxşaş foydalanuvçilar (yozuvda xato bölişi mumkin).",
    }.get(match)
    out = {'match': match, 'found': [_row(u) for u in users]}
    if note:
        out['note'] = note
    return out


def tool_get_user_profile(ctx, user_id):
    CustomUser = _user_model()
    try:
        u = CustomUser.objects.select_related('profession').get(pk=int(user_id))
    except (CustomUser.DoesNotExist, ValueError, TypeError):
        return {'error': "Foydalanuvçi topilmadi."}
    from .models import StudentBalance
    groups = [
        {'id': g.pk, 'name': g.name, 'teacher': g.teacher.full_name if g.teacher else None}
        for g in u.study_groups.select_related('teacher').all()[:6]
    ]
    bal = StudentBalance.objects.filter(user_id=u.pk).first()
    balance = None
    if bal:
        balance = {
            'contract': bal.is_contract,
            'contract_name': bal.contract_name or None,
            'amount_som': int(bal.amount or 0),
            'next_payment_date': bal.next_payment_date.strftime('%d.%m.%Y') if bal.next_payment_date else None,
        }
    ctx.add_link(u)
    return {'profile': {
        'user_id': u.pk,
        'name': _user_name(u),
        'first_name': u.first_name,
        'last_name': u.last_name,
        'username': u.username,
        'student_id': u.student_id,
        'phone': u.phone,
        'parent_phone': u.parent_phone or None,
        'email': u.email or None,
        'role': _role_label(u),
        'blocked': bool(u.is_blocked),
        'finished_course': bool(u.is_finished),
        'premium': bool(u.is_premium),
        'coins': u.coins,
        'streak_days': u.streak_days,
        'telegram': u.telegram_username or ("ulangan" if u.telegram_id else None),
        'profession': u.profession.name if u.profession else None,
        'groups': groups,
        'balance': balance,
        'birth_date': u.birth_date.strftime('%d.%m.%Y') if u.birth_date else None,
        'age': u.age,
        'gender': u.get_gender_display() if u.gender else None,
        'address': u.address or None,
        'profile_completed': bool(u.is_profile_completed),
        'joined_at': timezone.localtime(u.date_joined).strftime('%d.%m.%Y %H:%M'),
        'last_activity': (timezone.localtime(u.last_activity).strftime('%d.%m.%Y %H:%M')
                          if u.last_activity else None),
        'last_activity_ago': _ago(u.last_activity),
        'total_online_minutes': u.total_online_time,
        'online_now': bool(u.is_online),
        'profile_url': _user_url(u.pk),
    }}


def tool_get_user_stats(ctx):
    from django.db.models.functions import TruncDate
    CustomUser = _user_model()
    now = timezone.now()
    today_start = timezone.localtime(now).replace(hour=0, minute=0, second=0, microsecond=0)
    counts = ua.segment_counts(now)
    extra = CustomUser.objects.aggregate(
        admins=Count('id', filter=Q(role='admin')),
        assistants=Count('id', filter=Q(role='assistant_admin')),
        new_today=Count('id', filter=Q(date_joined__gte=today_start)),
        new_month=Count('id', filter=Q(date_joined__gte=now - timedelta(days=30))),
        active_today=Count('id', filter=Q(last_activity__gte=today_start)),
        active_7d=Count('id', filter=Q(last_activity__gte=now - timedelta(days=7))),
        active_30d=Count('id', filter=Q(last_activity__gte=now - timedelta(days=30))),
        no_telegram=Count('id', filter=Q(telegram_id__isnull=True)),
    )
    by_day = (
        CustomUser.objects.filter(date_joined__gte=now - timedelta(days=14))
        .annotate(d=TruncDate('date_joined')).values('d').annotate(n=Count('id')).order_by('d')
    )
    return {'stats': {
        'total': counts['all'], 'students': counts['students'], 'teachers': counts['teachers'],
        'admins': extra['admins'], 'assistant_admins': extra['assistants'],
        'blocked': counts['blocked'], 'premium': counts['premium'], 'finished': counts['finished'],
        'online_now': counts['online'],
        'new_today': extra['new_today'], f'new_{ua.NEW_DAYS}d': counts['new'], 'new_30d': extra['new_month'],
        'active_today': extra['active_today'], 'active_7d': extra['active_7d'], 'active_30d': extra['active_30d'],
        f'inactive_{ua.INACTIVE_DAYS}d_plus': counts['inactive'],
        'students_without_group': counts['no_group'],
        'students_without_birth_date': counts['dob_missing'],
        'contract': counts['contract'],
        'telegram_not_linked': extra['no_telegram'],
        'signups_last_14_days': {r['d'].strftime('%d.%m'): r['n'] for r in by_day if r['d']},
    }}


def tool_filter_users(ctx, criteria=None, limit=15, order='newest'):
    qs, desc, page_params, err = _criteria_queryset(ctx, criteria)
    if err:
        return {'error': err}
    total = qs.count()
    limit = max(0, min(int(limit if limit is not None else 15), MAX_LIST_RESULTS))
    users = list(ua.apply_sort(qs, order).prefetch_related('study_groups')[:limit]) if limit else []
    for u in users[:10]:
        ctx.add_link(u)
    out = {'total': total, 'filters': desc or ["filtrsiz (barça foydalanuvçilar)"],
           'shown': len(users), 'users': [_row(u, groups=True) for u in users]}
    if page_params:
        out['page_url'] = ua.users_page_url(page_params)
    if total > len(users) and limit:
        out['note'] = f"Yana {total - len(users)} ta bor — page_url orqali töliq röyxatni oçiş mumkin."
    return out


def tool_get_online_users(ctx, limit=10):
    return tool_filter_users(ctx, {'flag': 'online'}, limit=limit, order='activity')


def tool_list_groups(ctx, name=None, limit=20):
    from .models import StudyGroup
    qs = StudyGroup.objects.select_related('teacher', 'profession').annotate(
        student_count=Count('students', distinct=True))
    if name:
        q = Q()
        for v in ua._variants(name):
            q |= Q(name__icontains=v) | Q(profession__name__icontains=v)
        qs = qs.filter(q)
    groups = list(qs.order_by('-is_active', 'profession__name', 'name')[:min(int(limit or 20), 40)])
    if not groups:
        return {'groups': [], 'note': "Guruh topilmadi."}
    return {'groups': [{
        'group_id': g.pk, 'name': g.name,
        'course': g.profession.name if g.profession else None,
        'teacher': g.teacher.full_name if g.teacher else None,
        'students': g.student_count, 'active': g.is_active,
        'time': f"{g.start_time:%H:%M}-{g.end_time:%H:%M}" if g.start_time and g.end_time else None,
        'members_url': ua.users_page_url({'group': str(g.pk)}),
    } for g in groups]}


def tool_find_duplicates(ctx, kind='name', limit=15):
    """Bir xil ism-familiyali (tartibi farq qilsa ham) yoki ism + tuğilgan
    sanasi bir xil akkauntlar — dublikat röyxatdan ötganlarni topiş."""
    CustomUser = _user_model()
    buckets = {}
    for pk, fn, ln, bd in CustomUser.objects.values_list('pk', 'first_name', 'last_name', 'birth_date').iterator(chunk_size=2000):
        tokens = sorted(_norm(f"{fn} {ln}").replace("'", '').split())
        if len(tokens) < 2:
            continue
        key = ' '.join(tokens)
        if kind == 'name_birth':
            if not bd:
                continue
            key += f'|{bd.isoformat()}'
        buckets.setdefault(key, []).append(pk)
    dup = [pks for pks in buckets.values() if len(pks) > 1]
    dup.sort(key=len, reverse=True)
    out_groups = []
    for pks in dup[:min(int(limit or 15), 30)]:
        members = list(CustomUser.objects.filter(pk__in=pks).order_by('date_joined'))
        for u in members[:3]:
            ctx.add_link(u)
        out_groups.append([{
            'user_id': u.pk, 'name': _user_name(u), 'username': u.username, 'role': _role_label(u),
            'phone': u.phone, 'joined': timezone.localtime(u.date_joined).strftime('%d.%m.%Y'),
            'last_activity': _ago(u.last_activity) or "heç qaçon", 'profile_url': _user_url(u.pk),
        } for u in members])
    return {'kind': kind, 'duplicate_sets': len(dup), 'shown': out_groups,
            'note': "Bir xil ism har doim ham dublikat emas — telefon va faollikni soliştirib qaror qiling."
            if dup else "Dublikat topilmadi."}


_ODD_NAME_RE = re.compile(r"[0-9_@#$%^&*()=+<>/\\|!?\"]")
_PHONE_RE = re.compile(r"^\+?998\d{9}$")


def tool_data_quality_report(ctx):
    """Ma'lumotlar sifati: töldirilmagan maydonlar, notöğri ismlar va h.k."""
    CustomUser = _user_model()
    need_fix, odd, bad_phone = [], [], []
    for pk, fn, ln, ph in CustomUser.objects.values_list('pk', 'first_name', 'last_name', 'phone').iterator(chunk_size=2000):
        full = f"{fn or ''} {ln or ''}".strip()
        if (ua.fix_name(fn) != (fn or '') or ua.fix_name(ln) != (ln or '')):
            need_fix.append(f"{full} → {ua.fix_name(fn)} {ua.fix_name(ln)}".strip())
        if _ODD_NAME_RE.search(full) or not full:
            odd.append(full or f"(ismsiz, id={pk})")
        if ph and not _PHONE_RE.match(re.sub(r'[\s\-()]', '', ph)):
            bad_phone.append(ph)
    students = CustomUser.objects.filter(role='student')
    rep = students.aggregate(
        no_birth_date=Count('id', filter=Q(birth_date__isnull=True)),
        no_profession=Count('id', filter=Q(profession__isnull=True)),
        no_gender=Count('id', filter=Q(gender__isnull=True) | Q(gender='')),
        profile_incomplete=Count('id', filter=Q(is_profile_completed=False)),
    )
    rep['no_group'] = students.filter(study_groups__isnull=True).count()
    rep['telegram_not_linked'] = CustomUser.objects.filter(is_blocked=False, telegram_id__isnull=True).count()
    return {
        'students': rep,
        'names_need_capitalization': {'count': len(need_fix), 'samples': need_fix[:6],
                                      'fix_with': "bulk_action(action='fix_names')"},
        'names_with_odd_characters': {'count': len(odd), 'samples': odd[:6]},
        'phones_not_uz_format': {'count': len(bad_phone), 'samples': bad_phone[:6]},
        'links': {
            'no_birth_date': ua.users_page_url({'role': 'student', 'dob': 'missing'}),
            'no_group': ua.users_page_url({'group': 'none'}),
            'telegram_not_linked': ua.users_page_url({'flag': 'no_telegram'}),
        },
    }


# ── BITTA FOYDALANUVÇI UÇUN HARAKATLAR (darhol bajariladi) ──────────────────
def _get_user(user_id):
    CustomUser = _user_model()
    try:
        return CustomUser.objects.get(pk=int(user_id))
    except (CustomUser.DoesNotExist, ValueError, TypeError):
        return None


def tool_block_user(ctx, user_id):
    u = _get_user(user_id)
    if not u:
        return {'error': "Foydalanuvçi topilmadi."}
    if _is_protected(u):
        return {'error': "Admin hisobini bloklaş mumkin emas."}
    if u.is_blocked:
        return {'success': True, 'already': True, 'user': _user_name(u), 'note': "Allaqaçon bloklangan."}
    ua.run_bulk('block', [u.pk])
    ctx.refresh = True
    ctx.add_link(u)
    return {'success': True, 'action': 'blocked', 'user': _user_name(u), 'user_id': u.pk}


def tool_unblock_user(ctx, user_id):
    u = _get_user(user_id)
    if not u:
        return {'error': "Foydalanuvçi topilmadi."}
    if not u.is_blocked:
        return {'success': True, 'already': True, 'user': _user_name(u), 'note': "Bloklangan emas edi."}
    ua.run_bulk('unblock', [u.pk])
    ctx.refresh = True
    ctx.add_link(u)
    return {'success': True, 'action': 'unblocked', 'user': _user_name(u), 'user_id': u.pk}


def tool_set_finished(ctx, user_id, finished=True):
    u = _get_user(user_id)
    if not u:
        return {'error': "Foydalanuvçi topilmadi."}
    if u.role != 'student':
        return {'error': "Faqat öquvçini 'tugatgan' deb belgilaş mumkin."}
    res = ua.run_bulk('finish' if finished else 'unfinish', [u.pk])
    ctx.refresh = ctx.refresh or bool(res['done'])
    ctx.add_link(u)
    return {'success': True, 'changed': bool(res['done']), 'user': _user_name(u),
            'finished': bool(finished)}


def tool_update_user_names(ctx, user_id, first_name=None, last_name=None):
    CustomUser = _user_model()
    u = _get_user(user_id)
    if not u:
        return {'error': "Foydalanuvçi topilmadi."}
    old = f"{u.first_name} {u.last_name}".strip()
    updates = {}
    if first_name:
        updates['first_name'] = str(first_name).strip()[:100]
    if last_name:
        updates['last_name'] = str(last_name).strip()[:100]
    if not updates:
        return {'error': "Yangi ism yoki familiya berilmadi."}
    CustomUser.objects.filter(pk=u.pk).update(**updates)
    u.refresh_from_db()
    ctx.refresh = True
    ctx.add_link(u)
    return {'success': True, 'old_name': old, 'new_name': _user_name(u), 'user_id': u.pk}


def tool_delete_user(ctx, user_id, confirm=False):
    u = _get_user(user_id)
    if not u:
        return {'error': "Foydalanuvçi topilmadi."}
    if _is_protected(u):
        return {'error': "Admin hisobini öçiriş mumkin emas."}
    if not confirm:
        return {'needs_confirmation': True, 'user': _user_name(u),
                'note': "Qaytarib bölmaydigan amal. Admin aniq tasdiqlaganda confirm=true bilan çaqiring."}
    name = _user_name(u)
    u.delete()
    ctx.refresh = True
    return {'success': True, 'action': 'deleted', 'user': name}


# ── OMMAVIY HARAKAT (faqat tasdiqlaş tugmasi orqali bajariladi) ─────────────
def tool_bulk_action(ctx, action, criteria=None, group_id=None, group_name=None):
    if action not in ua.BULK_ACTIONS:
        return {'error': f"Noma'lum amal: {action}"}
    group = None
    if action in ('add_group', 'remove_group'):
        from .models import StudyGroup
        if group_id:
            group = StudyGroup.objects.filter(pk=int(group_id)).first()
        elif group_name:
            found = _find_groups(group_name)
            if len(found) > 1:
                return {'error': "Bir neçta guruh mos keldi: "
                        + ', '.join(f"{g.name} (id={g.pk})" for g in found[:6]) + ". Qaysi biri?"}
            group = found[0] if found else None
        if group is None:
            return {'error': "Guruh topilmadi — group_id yoki aniq group_name bering."}

    criteria = criteria or {}
    if action == 'fix_names' and not criteria:
        qs = _user_model().objects.all()
        desc = ["barça foydalanuvçilar"]
    else:
        if not criteria:
            return {'error': "Kimlarga qöllaş kerakligi (criteria) berilmadi."}
        qs, desc, _page, err = _criteria_queryset(ctx, criteria)
        if err:
            return {'error': err}
    ids = list(qs.values_list('pk', flat=True)[:ua.BULK_LIMIT])
    info = ua.preview_bulk(action, ids, group)
    label = ua.BULK_ACTIONS[action] + (f": {group.name}" if group else '')
    if not info['count']:
        return {'count': 0, 'note': "Bu amal heç kimga ta'sir qilmaydi (hammasi allaqaçon şu holatda "
                                    "yoki amalga mos emas). Tasdiq kerak emas."}
    token = signing.dumps({
        'a': action, 'ids': info['ids'], 'g': group.pk if group else None,
        'u': ctx.admin.pk if ctx.admin else None,
    }, salt=PENDING_SALT, compress=True)
    ctx.pending = {
        'token': token, 'action': action, 'label': label, 'count': info['count'],
        'filters': desc, 'samples': info['samples'],
        'danger': action in ('block', 'fix_names', 'remove_group'),
        'notify_option': action in ('block', 'unblock', 'finish'),
    }
    return {'needs_confirmation': True, 'count': info['count'], 'filters': desc,
            'samples': info['samples'],
            'note': "Adminga TASDIQLAŞ tugmasi körsatildi. Amal admin tugmani bosgandagina bajariladi — "
                    "javobda nima bölişini qisqa tuşuntiring, 'bajarildi' DEMANG."}


def execute_pending(token, admin, notify=True):
    """UI dagi "Tasdiqlaş" tugmasi: imzolangan tokendagi amalni bajaradi."""
    try:
        data = signing.loads(token, salt=PENDING_SALT, max_age=PENDING_MAX_AGE)
    except signing.SignatureExpired:
        return {'ok': False, 'answer': "⌛ Tasdiqlaş muddati tugagan (15 daqiqa). Buyruqni qayta yozing.",
                'links': [], 'mode': 'action', 'refresh': False}
    except signing.BadSignature:
        return {'ok': False, 'answer': "⚠️ Notöğri tasdiqlaş tokeni.", 'links': [], 'mode': 'action',
                'refresh': False}
    if data.get('u') and admin is not None and data['u'] != admin.pk:
        return {'ok': False, 'answer': "⚠️ Bu amal boşqa admin uçun tayyorlangan.", 'links': [],
                'mode': 'action', 'refresh': False}
    action = data.get('a')
    if action not in ua.BULK_ACTIONS:
        return {'ok': False, 'answer': "⚠️ Noma'lum amal.", 'links': [], 'mode': 'action', 'refresh': False}
    group = None
    if data.get('g'):
        from .models import StudyGroup
        group = StudyGroup.objects.filter(pk=data['g']).first()
        if group is None:
            return {'ok': False, 'answer': "⚠️ Guruh topilmadi (öçirilgan bölişi mumkin).", 'links': [],
                    'mode': 'action', 'refresh': False}
    with transaction.atomic():
        res = ua.run_bulk(action, data.get('ids') or [], group=group, notify=notify)
    label = ua.BULK_ACTIONS[action] + (f": {group.name}" if group else '')
    if res['done']:
        answer = f"✅ **{label}** — {res['done']} ta foydalanuvçi uçun bajarildi."
        if res['names']:
            answer += "\n\n" + '\n'.join(f"- {n}" for n in res['names'][:8])
            if res['done'] > len(res['names'][:8]):
                answer += f"\n- … va yana {res['done'] - len(res['names'][:8])} ta"
        if res['skipped']:
            answer += f"\n\n*{res['skipped']} tasi ötkazib yuborildi (allaqaçon şu holatda edi).*"
    else:
        answer = f"ℹ️ {label}: özgariş bölmadi — hammasi allaqaçon şu holatda."
    return {'ok': True, 'answer': answer, 'links': [], 'mode': 'action', 'tools_used': ['bulk_action'],
            'refresh': bool(res['done'])}


# ---------------------------------------------------------------------------
#  Tool sxemalari
# ---------------------------------------------------------------------------
_CRITERIA_SCHEMA = {
    "type": "object",
    "description": "Filtr şartlari (barçasi ixtiyoriy, birgalikda AND).",
    "properties": {
        "q": {"type": "string", "description": "Ism/familiya/username/telefon/#ID qidiruvi"},
        "role": {"type": "string", "enum": ["student", "teacher", "admin", "assistant_admin", "staff"]},
        "status": {"type": "string", "enum": ["active", "blocked"]},
        "group_id": {"type": "integer"},
        "group_name": {"type": "string", "description": "Guruh nomi (qisman ham böladi)"},
        "no_group": {"type": "boolean", "description": "Heç qaysi guruhda yöq öquvçilar"},
        "profession_name": {"type": "string", "description": "Yönaliş / kurs nomi"},
        "payment": {"type": "string", "enum": ["contract", "balance"]},
        "dob_missing": {"type": "boolean", "description": "Tuğilgan sanasi kiritilmagan"},
        "flag": {"type": "string",
                 "enum": ["online", "new", "inactive", "finished", "premium", "no_telegram"],
                 "description": f"online=5 daqiqada faol, new={ua.NEW_DAYS} kunda qöşilgan, "
                                f"inactive={ua.INACTIVE_DAYS}+ kun kirmagan"},
        "inactive_days": {"type": "integer", "description": "N kundan beri kirmagan (bloklanmagan)"},
        "joined_within_days": {"type": "integer", "description": "Oxirgi N kunda qöşilgan"},
        "joined_from": {"type": "string", "description": "YYYY-MM-DD"},
        "joined_to": {"type": "string", "description": "YYYY-MM-DD"},
        "age_min": {"type": "integer"},
        "age_max": {"type": "integer"},
        "gender": {"type": "string", "enum": ["male", "female"]},
        "birthday_this_month": {"type": "boolean"},
        "selected": {"type": "boolean",
                     "description": "true = admin sahifada checkbox bilan BELGILAGAN foydalanuvçilar"},
        "page_filters": {"type": "boolean",
                         "description": "true = sahifada hozir qöllangan filtrlar (\"şu röyxat\")"},
        "user_ids": {"type": "array", "items": {"type": "integer"}},
    },
}


def _fn(name, description, properties=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties or {}, **({"required": required} if required else {})},
    }}


TOOLS = {
    'search_users': (tool_search_users, _fn(
        'search_users',
        "Foydalanuvçini ism, familiya, username, telefon yoki #ID böyiça qidiradi (eski/yangi alifbo va "
        "xato yozilgan ismlarni ham topadi). Ismni user_id ga aylantiriş uçun avval şuni çaqiring.",
        {"query": {"type": "string"}, "limit": {"type": "integer", "description": "max 30"}},
        ["query"])),
    'get_user_profile': (tool_get_user_profile, _fn(
        'get_user_profile',
        "Foydalanuvçining TÖLIQ profili: telefon, rol, status, guruhlar (öqituvçisi bilan), balans/şartnoma, "
        "yoş, coin, streak, telegram, oxirgi faollik va h.k.",
        {"user_id": {"type": "integer"}}, ["user_id"])),
    'get_user_stats': (tool_get_user_stats, _fn(
        'get_user_stats',
        "Kengaytirilgan statistika: rollar, bloklangan, onlayn, bugun/7/30 kunda faol, yangi qöşilganlar, "
        "faolsizlar, guruhsiz, tuğilgan sanasiz, şartnoma, telegram ulanmagan, 14 kunlik röyxatdan ötiş dinamikasi.")),
    'filter_users': (tool_filter_users, _fn(
        'filter_users',
        "Murakkab şartlar böyiça foydalanuvçilarni sanaydi va röyxatini qaytaradi (total + users + page_url). "
        "'Neçta...', '...lar röyxati', 'kimlar...' savollari uçun. Faqat son kerak bölsa limit=0.",
        {"criteria": _CRITERIA_SCHEMA,
         "limit": {"type": "integer", "description": "0..30 (standart 15)"},
         "order": {"type": "string", "enum": list(ua.SORT_LABELS)}})),
    'get_online_users': (tool_get_online_users, _fn(
        'get_online_users', "Hozir onlayn foydalanuvçilar (oxirgi 5 daqiqa).",
        {"limit": {"type": "integer"}})),
    'list_groups': (tool_list_groups, _fn(
        'list_groups',
        "Öquv guruhlari: öquvçilar soni, öqituvçi, kurs, vaqt, faolligi va a'zolar röyxati havolasi.",
        {"name": {"type": "string", "description": "Guruh yoki kurs nomi böyiça filtr (ixtiyoriy)"},
         "limit": {"type": "integer"}})),
    'find_duplicates': (tool_find_duplicates, _fn(
        'find_duplicates',
        "Dublikat akkauntlarni topadi: kind='name' — bir xil ism-familiya (tartibi farq qilsa ham), "
        "kind='name_birth' — ism + tuğilgan sana ham bir xil (aniqroq).",
        {"kind": {"type": "string", "enum": ["name", "name_birth"]}, "limit": {"type": "integer"}})),
    'data_quality_report': (tool_data_quality_report, _fn(
        'data_quality_report',
        "Ma'lumotlar sifati hisoboti: töldirilmagan maydonlar, katta harf bilan yozilmagan ismlar, "
        "notöğri belgili ismlar, formati notöğri telefonlar, guruhsiz/yönalişsiz öquvçilar.")),
    'block_user': (tool_block_user, _fn(
        'block_user', "BITTA foydalanuvçini bloklaydi (darhol). Admin aniq 'blokla' deganda.",
        {"user_id": {"type": "integer"}}, ["user_id"])),
    'unblock_user': (tool_unblock_user, _fn(
        'unblock_user', "BITTA foydalanuvçini blokdan çiqaradi (darhol).",
        {"user_id": {"type": "integer"}}, ["user_id"])),
    'set_finished': (tool_set_finished, _fn(
        'set_finished', "BITTA öquvçini 'kursni tugatgan' deb belgilaydi (finished=true) yoki belgini oladi.",
        {"user_id": {"type": "integer"}, "finished": {"type": "boolean"}}, ["user_id"])),
    'update_user_names': (tool_update_user_names, _fn(
        'update_user_names', "BITTA foydalanuvçining ism va/yoki familiyasini özgartiradi (darhol).",
        {"user_id": {"type": "integer"}, "first_name": {"type": "string"}, "last_name": {"type": "string"}},
        ["user_id"])),
    'delete_user': (tool_delete_user, _fn(
        'delete_user',
        "BITTA foydalanuvçini butunlay öçiradi (qaytarilmas). Avval confirm=false bilan çaqirib "
        "adminga eslating; admin aniq tasdiqlasa confirm=true.",
        {"user_id": {"type": "integer"}, "confirm": {"type": "boolean"}}, ["user_id"])),
    'bulk_action': (tool_bulk_action, _fn(
        'bulk_action',
        "BIR NEÇTA foydalanuvçiga ommaviy amal: block, unblock, finish, unfinish, add_group, remove_group, "
        "fix_names (ism-familiyani Katta harf bilan tuzatiş). Darhol BAJARILMAYDI — adminga tasdiqlaş "
        "tugmasi körsatiladi. criteria — kimlarga (filter_users bilan bir xil).",
        {"action": {"type": "string", "enum": list(ua.BULK_ACTIONS)},
         "criteria": _CRITERIA_SCHEMA,
         "group_id": {"type": "integer", "description": "add_group/remove_group uçun"},
         "group_name": {"type": "string", "description": "add_group/remove_group uçun (id nomalum bölsa)"}},
        ["action"])),
}


def _dispatch_tool(ctx, name, args):
    """Tool çaqiruvini xavfsiz bajaradi; JSON matn qaytaradi."""
    entry = TOOLS.get(name)
    if not entry:
        return json.dumps({'error': f"Noma'lum vosita: {name}"}, ensure_ascii=False)
    try:
        result = entry[0](ctx, **(args if isinstance(args, dict) else {}))
    except Exception as e:  # tool xatosi agent'ni töxtatmasligi kerak
        # Xato matni OpenAI ga qaytib yuboriladi — DB jadval/ustun nomlari
        # uçinçi tomonga çiqib ketmasin. Töliq izoh server jurnalida qoladi.
        from .security import safe_error
        result = {'error': safe_error(e, f'users_ai_tool:{name}', 'Içki xatolik')}
    return json.dumps(result, ensure_ascii=False, default=str)


# ---------------------------------------------------------------------------
#  OpenAI agent
# ---------------------------------------------------------------------------
def _get_client():
    api_key = getattr(settings, 'OPENAI_API_KEY', None)
    if not api_key or not api_key.strip():
        return None
    try:
        from openai import OpenAI
        return OpenAI(api_key=api_key.strip(), timeout=60)
    except Exception as e:
        print(f"Users AI: OpenAI client yaratib bölmadi: {e}")
        return None


def _context_text(ctx):
    lines = []
    chips = ua.describe_filters(ctx.page_params)
    lines.append("- Sahifadagi joriy filtrlar: " + (', '.join(l for _k, l in chips) if chips else "yöq (barça foydalanuvçilar)"))
    if ctx.selected_ids:
        CustomUser = _user_model()
        sample = CustomUser.objects.filter(pk__in=ctx.selected_ids[:10]).only('first_name', 'last_name', 'username')
        names = ', '.join(f"{_user_name(u)} (id={u.pk})" for u in sample)
        lines.append(f"- Admin checkbox bilan BELGILAGAN foydalanuvçilar: {len(ctx.selected_ids)} ta — {names}"
                     + (" …" if len(ctx.selected_ids) > 10 else ""))
    else:
        lines.append("- Belgilangan (checkbox) foydalanuvçilar: yöq")
    return '\n'.join(lines)


def _system_prompt(ctx):
    now = timezone.localtime()
    weekdays = ['Duşanba', 'Seşanba', 'Çorşanba', 'Payşanba', 'Juma', 'Şanba', 'Yakşanba']
    return f"""Siz LMS admin panelining "AI Foydalanuvçi Boşqaruvçisi"siz — tajribali, aniq va ehtiyotkor
yordamçi. Vazifangiz: admin savollariga FOYDALANUVÇILAR bazasiga tayanib javob beriş va adminning
buyruqlarini vositalar (tools) orqali bajariş. Har doim ÖZBEK tilida (yangi alifbo: ş, ç, ö, ğ) javob bering.

BUGUN: {now.strftime('%Y-%m-%d')} ({weekdays[now.weekday()]}), soat {now.strftime('%H:%M')}.

SAHIFA KONTEKSTI:
{_context_text(ctx)}

ATAMALAR:
- "onlayn" = oxirgi 5 daqiqada faol; "yangi" = oxirgi {ua.NEW_DAYS} kunda qöşilgan;
  "faol emas / kirmagan" = {ua.INACTIVE_DAYS}+ kun faol bölmagan (yoki inactive_days bilan aniq son).
- "tanlanganlar / belgilanganlar / şularni" (checkbox) → criteria.selected=true.
- "şu röyxat / filtrdagilar / sahifadagilar" → criteria.page_filters=true.

QOIDALAR:
1. FAQAT vositalar qaytargan ma'lumotlarga tayaning. Heç narsani öylab çiqarmang, sonlarni taxmin qilmang.
2. Ism tilga olinsa — avval search_users. Bir neçta mos kelsa va buyruq HARAKAT bölsa, kimligini
   aniqlaştirib sörang (ID, telefon, guruh bilan farqlab körsating). match='fuzzy' bölsa:
   "Aniq topilmadi, balki ... nazarda tutgandirsiz?" deb sörang, harakat qilmang.
3. Son/röyxat savollari → filter_users (faqat son kerak bölsa limit=0). Bir neça şartni birlaştiring.
4. BITTA aniq foydalanuvçiga harakat (blokla, blokdan çiqar, tugatgan, ismini özgartir) → tegişli
   bitta-foydalanuvçi vositasi, ruxsat söramasdan darhol bajaring.
5. BIR NEÇTA foydalanuvçiga harakat ("guruhsizlarni blokla", "tanlanganlarni X guruhga qöş",
   "barça ismlarni tuzat") → FAQAT bulk_action. U darhol bajarilmaydi: adminga tasdiqlaş tugmasi
   çiqadi. Javobda neçta kişiga nima bölişini yozing va "Pastdagi **Tasdiqlaş** tugmasini bosing" deng.
   Heç qaçon "bajarildi" demang.
6. delete_user — faqat admin aniq "öçir" desa; avval confirm=false, keyin tasdiq bilan confirm=true.
   Admin hisoblarini bloklaş/öçiriş mumkin emas.
7. Javob tuzilişi: 1-2 gaplik xulosa (asosiy son **qalin**), keyin qisqa röyxat (10-12 tadan oşmasin,
   "yana N ta bor" deb yozing). Vosita page_url / members_url qaytarsa oxirida qöşing:
   [📋 Röyxatda oçiş](page_url). Profil havolasi: [Ism](profile_url) — FAQAT vositadan olingan URL.
8. Kerak bölsa foydali keyingi qadamni BITTA qisqa gap bilan taklif qiling (masalan: "Ularni guruhga
   qöşaymi?"). Ma'lumot sifati muammolarini körsangiz qisqa eslatib öting.
9. Telefon, manzil kabi şaxsiy ma'lumotlarni faqat söralganda yoki aniqlaştiriş uçun körsating.
10. Qisqa, aniq, rasmiy-döstona ohang. Emoji — me'yorida (📊 ✅ ⚠️ 🚫 🟢).
"""


def _run_openai_agent(client, ctx, question, history=None):
    messages = [{"role": "system", "content": _system_prompt(ctx)}]
    for item in (history or [])[-HISTORY_TURNS:]:
        if not isinstance(item, dict):
            continue
        q = str(item.get('q') or '').strip()
        a = str(item.get('a') or '').strip()
        if q:
            messages.append({"role": "user", "content": q[:500]})
        if a:
            messages.append({"role": "assistant", "content": a[:1500]})
    messages.append({"role": "user", "content": question})

    tool_specs = [spec for _fn_, spec in TOOLS.values()]
    for _step in range(AGENT_MAX_STEPS):
        try:
            resp = client.chat.completions.create(
                model=_model_name(),
                messages=messages,
                tools=tool_specs,
                tool_choice="auto",
                temperature=AI_TEMPERATURE,
                max_tokens=AI_MAX_TOKENS,
            )
        except Exception as e:
            # OpenAI SDK xatoligi sörov URL i, model va taşkilot ID sini
            # öz içiga oladi — brauzerga çiqarilmasin.
            from .security import safe_error
            return ctx.result("⚠️ " + safe_error(
                e, 'users_ai_openai', "AI xizmatiga ulanişda xatolik. Keyinroq urinib köring."), ok=False)

        msg = resp.choices[0].message
        if getattr(msg, 'tool_calls', None):
            messages.append(msg)
            for call in msg.tool_calls:
                name = call.function.name
                try:
                    args = json.loads(call.function.arguments or '{}')
                except ValueError:
                    args = {}
                ctx.tools_used.append(name)
                messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": _dispatch_tool(ctx, name, args)[:12000],
                })
            continue
        return ctx.result((msg.content or '').strip())

    return ctx.result("⚠️ Agent juda köp qadam bajardi — savolni soddaroq qilib qayta yozing.", ok=False)


# ---------------------------------------------------------------------------
#  Offline rejim (API kalit bölmasa) — qoidaviy yordamçi
# ---------------------------------------------------------------------------
_STOP_WORDS = {
    'neçta', 'neççi', 'qança', 'kim', 'kimlar', 'bor', 'bormi', 'hamma', 'hammasi', 'barça',
    'barçasi', 'barisi', 'röyxat', 'röyxati', 'röyxatini', 'körsat', 'körib', 'çiqar', 'çiqarib',
    'çiq', 'qilib', 'qil', 'bilan', 'haqida', "ma'lumot", 'malumot', "ma'lumotlar", 'ber', 'menda',
    'tizimda', 'bazada', 'hozir', 'bugun', 'keça', 'şu', 'uşbu', "öçir", 'öçiriş', 'blok',
    'blokla', 'bloklangan', 'bloklanganlar', 'bloklanganlarni', 'blokdan', 'faol', 'faollar',
    'onlayn', 'online', 'admin', 'ai', 'yordamçi', 'iltimos', 'va', 'ham', 'edi', 'mikan', 'mikin',
    'öquvçi', 'öquvçilar', 'öquvçilarni', 'öqituvçi', 'öqituvçilar', 'foydalanuvçi', 'foydalanuvçilar',
    'tanlangan', 'tanlanganlar', 'tanlanganlarni', 'belgilangan', 'belgilanganlarni', 'guruh',
    'guruhga', 'guruhdan', 'guruhsiz', 'guruhsizlar', 'qöş', 'qöşilgan', 'tugatgan', 'deb',
    'belgila', 'statistika', 'yangi', 'eng', 'ta', 'kun', 'kundan', 'beri', 'kirmagan', 'ism',
    'ismlar', 'ismlarni', 'familiya', 'boş', 'harf', 'harfini', 'katta', 'tuzat', 'premium',
    'şartnoma', 'tuğilgan', 'sana', 'sanasi', 'yöq', 'emas', 'profil', 'profili', 'qani', 'nima',
}


_SUFFIX_RE = re.compile(r"(ning|larni|lari|ni|ga|dan|da)$")


def _extract_names(question):
    """Savoldagi ehtimoliy ism sözlari: [(asl söz, qöşimçasiz şakl)]."""
    tokens = re.findall(r"[#A-Za-zÀ-žʼ’'0-9]+", question)
    out = []
    for t in tokens:
        n = _norm(t)
        if t.startswith('#') and t[1:].isdigit():
            out.append((t, t))
            continue
        if len(n) < 3 or n in _STOP_WORDS or n.isdigit():
            continue
        base = _SUFFIX_RE.sub('', n)
        if base in _STOP_WORDS:
            continue
        out.append((t, base if len(base) >= 3 else n))
    return out[:3]


def _lookup_by_names(names):
    """Avval sözlar asl holida ("Hamida"), topilmasa qöşimçasiz ("Axmatni" → "axmat")."""
    if not names:
        return [], 'none', ''
    queries = (' '.join(o for o, _b in names), ' '.join(b for _o, b in names))
    # Avval aniq/qisman (ikkala şakl), faqat keyin öxşaşlik (fuzzy) böyiça
    for fuzzy in (False, True):
        for query in queries:
            users, match = _find_users(query, limit=5, fuzzy=fuzzy)
            if users:
                return users, match, query
    return [], 'none', ' '.join(o for o, _b in names)


def _pick_single(users, match, query):
    """Bitta aniq foydalanuvçi bölsa uni qaytaradi, aks holda None (söraş kerak)."""
    target = _norm(query.lstrip('#'))
    exact = [u for u in users if target in (
        _norm(f"{u.first_name} {u.last_name}"), _norm(f"{u.last_name} {u.first_name}"),
        _norm(u.username), str(u.student_id or ''))]
    if len(exact) == 1:
        return exact[0]
    if len(users) == 1 and match != 'fuzzy' and not exact:
        return users[0]
    return None


def _choices_md(ctx, users, prefix):
    for u in users:
        ctx.add_link(u)
    lines = '\n'.join(
        f"- [{_user_name(u)}]({_user_url(u.pk)}) — {_role_label(u)}"
        + (f" — #{u.student_id}" if u.student_id else '') + (f" — {u.phone}" if u.phone else '')
        for u in users)
    return f"{prefix}\n\n{lines}\n\n*Aniqroq yozing yoki #ID ni körsating.*"


def _detect_criteria(q, ctx):
    """Savoldagi kalit sözlardan filtr kriteriyalari."""
    c = {}
    if re.search(r'\b(tanlangan|belgilangan)', q):
        c['selected'] = True
    if re.search(r'(şu röyxat|filtrdagi|sahifadagi)', q):
        c['page_filters'] = True
    if 'bloklangan' in q:
        c['status'] = 'blocked'
    if 'onlayn' in q or 'online' in q:
        c['flag'] = 'online'
    if 'guruhsiz' in q:
        c['no_group'] = True
    if 'şartnoma' in q:
        c['payment'] = 'contract'
    if 'premium' in q:
        c['flag'] = 'premium'
    if 'telegram' in q and re.search(r'(ulanmagan|ulamagan|yöq)', q):
        c['flag'] = 'no_telegram'
    if 'tuğilgan' in q and re.search(r'(yöq|kiritilmagan|sanasiz|böş)', q):
        c['dob_missing'] = True
    if 'tuğilgan kun' in q and 'bu oy' in q:
        c['birthday_this_month'] = True
    if re.search(r'tugatgan(lar|larni)?\b', q) and not re.search(r'tugatgan deb', q):
        c['flag'] = 'finished'
    m = re.search(r'(\d+)\s*kun(dan)?\s*(beri|davomida)?\s*(kirmagan|faol emas|faolsiz|nofaol)', q)
    if m:
        c['inactive_days'] = int(m.group(1))
    elif re.search(r'(kirmagan|faol emas|faolsiz|nofaol)', q):
        c['inactive_days'] = ua.INACTIVE_DAYS
    m = re.search(r'oxirgi\s*(\d+)\s*kun', q)
    if m and 'inactive_days' not in c:
        c['joined_within_days'] = int(m.group(1))
    elif re.search(r'bugun (qöşilgan|röyxatdan)', q):
        c['joined_within_days'] = 1
    elif re.search(r'(yangi|bu hafta).*(qöşilgan|foydalanuvçi|öquvçi|röyxatdan)', q):
        c['flag'] = c.get('flag') or 'new'
    if re.search(r'öqituvçi', q):
        c['role'] = 'teacher'
    elif re.search(r'öquvçi', q):
        c['role'] = 'student'
    elif re.search(r'xodim', q):
        c['role'] = 'staff'
    # Savolda guruh nomi bormi? (faqat "guruh" sözi işlatilganda)
    if 'guruh' in q:
        from .models import StudyGroup
        best = None
        for g in StudyGroup.objects.only('id', 'name')[:1000]:
            gn = _norm(g.name)
            if len(gn) >= 2 and re.search(r'(^|[\s"«])' + re.escape(gn) + r'($|[\s"»\-]|\w*\s*guruh)', q):
                if best is None or len(gn) > len(_norm(best.name)):
                    best = g
        if best is not None:
            c['group_id'] = best.pk
    return c


def _detect_action(q):
    if re.search(r'blokdan (çiqar|oç|ozod)', q):
        return 'unblock'
    if re.search(r'\bblokla(?!ngan)|\bblok qil', q):
        return 'block'
    if re.search(r'tugatgan.*(olib taşla|bekor|oliş)', q):
        return 'unfinish'
    if re.search(r'tugatgan deb|tugatganga', q):
        return 'finish'
    if re.search(r'guruh(i)?dan (çiqar|olib taşla|öçir)', q):
        return 'remove_group'
    if re.search(r'guruh(i)?ga (qöş|biriktir|kirit)', q):
        return 'add_group'
    if re.search(r'(ism|familiya)', q) and (
            re.search(r'(boş harf|katta harf|kapital)', q)
            or (re.search(r'tuzat', q) and re.search(r'(barça|hamma|ismlar)', q))):
        return 'fix_names'
    return None


def _md_rows(rows):
    lines = []
    for r in rows:
        url = r.get('profile_url')
        line = f"- [{r['name']}]({url})" if url else f"- {r['name']}"
        line += f" — {r.get('role', '')}"
        if r.get('blocked'):
            line += " — 🚫"
        if r.get('groups'):
            line += f" — {', '.join(r['groups'][:2])}"
        lines.append(line)
    return lines


def _run_fallback(ctx, question):
    q = _norm(question)
    crit = _detect_criteria(q, ctx)
    action = _detect_action(q)
    names = _extract_names(question)

    # Ism tilga olingan va faqat "rol" sözi bor bölsa ("Axmat öquvçini blokla") —
    # bu bitta foydalanuvçi, butun rol emas.
    set_crit = {k: v for k, v in crit.items() if k != 'role'}
    single_users, single_match, single_query = ([], 'none', '')
    if names and action in ('block', 'unblock', 'finish', 'unfinish') and not set_crit:
        single_users, single_match, single_query = _lookup_by_names(names)

    # 1) Ommaviy amal: kriteriya (yoki "barça ismlar") + harakat → tasdiqlaş
    if action and (set_crit or (crit and not names) or action == 'fix_names'):
        crit_for_action = dict(crit)
        kwargs = {}
        if action in ('add_group', 'remove_group'):
            if not crit.get('group_id'):
                return ctx.result("Qaysi guruh? Guruh nomini aniq yozing (masalan: *tanlanganlarni Python-1 guruhga qöş*).",
                                  mode='fallback')
            kwargs['group_id'] = crit_for_action.pop('group_id')
            if not crit_for_action:
                return ctx.result("Kimlarni? Masalan: *tanlanganlarni ... guruhga qöş* yoki *guruhsiz öquvçilarni ...*",
                                  mode='fallback')
        ctx.tools_used.append('bulk_action')
        res = tool_bulk_action(ctx, action, crit_for_action, **kwargs)
        if res.get('error'):
            return ctx.result(f"⚠️ {res['error']}", mode='fallback')
        if not res.get('count'):
            return ctx.result(f"ℹ️ {res.get('note')}", mode='fallback')
        p = ctx.pending
        answer = (f"⚡ **{p['label']}** — **{p['count']} ta** foydalanuvçiga ta'sir qiladi"
                  + (f" ({', '.join(p['filters'])})" if p['filters'] else '') + ".\n\n"
                  + '\n'.join(f"- {s}" for s in p['samples'][:5])
                  + ("\n- …" if p['count'] > 5 else '')
                  + "\n\nBajariş uçun pastdagi **Tasdiqlaş** tugmasini bosing.")
        return ctx.result(answer, mode='fallback')

    # 2) Bitta foydalanuvçi: blokla / blokdan çiqar / tugatgan
    if action in ('block', 'unblock', 'finish', 'unfinish') and names:
        if not single_users:
            return ctx.result(f"\"{single_query}\" topilmadi. Ism yoki #ID ni tekşirib qayta yozing.",
                              mode='fallback')
        u = _pick_single(single_users, single_match, single_query)
        if u is None:
            prefix = ("Aniq topilmadi — balki şulardan biri?" if single_match == 'fuzzy'
                      else "Bir neçta mos foydalanuvçi bor — qaysi biri?")
            return ctx.result(_choices_md(ctx, single_users, prefix), mode='fallback')
        fn = {'block': tool_block_user, 'unblock': tool_unblock_user}.get(action)
        res = fn(ctx, u.pk) if fn else tool_set_finished(ctx, u.pk, finished=(action == 'finish'))
        if res.get('error'):
            return ctx.result(f"⚠️ {res['error']}", mode='fallback')
        verb = {'block': 'bloklandi', 'unblock': 'blokdan çiqarildi',
                'finish': "'tugatgan' deb belgilandi", 'unfinish': "'tugatgan' belgisi olindi"}[action]
        if res.get('already') or res.get('changed') is False:
            return ctx.result(f"ℹ️ **{_user_name(u)}** — özgariş yöq ({res.get('note') or 'allaqaçon şu holatda'}).",
                              mode='fallback')
        return ctx.result(f"✅ **{_user_name(u)}** {verb}.", mode='fallback')

    # 3) Dublikatlar
    if re.search(r'(dublikat|takror|ikki marta|bir xil ism)', q):
        ctx.tools_used.append('find_duplicates')
        res = tool_find_duplicates(ctx, 'name_birth' if 'tuğilgan' in q else 'name', limit=8)
        if not res['duplicate_sets']:
            return ctx.result("✅ Dublikat akkauntlar topilmadi.", mode='fallback')
        parts = [f"🔁 **{res['duplicate_sets']} ta** dublikat ehtimoli bor guruh topildi:\n"]
        for grp in res['shown']:
            parts.append('- ' + ' | '.join(f"[{m['name']}]({m['profile_url']}) ({m['phone']}, {m['joined']})" for m in grp))
        parts.append("\n*Bir xil ism har doim ham dublikat emas — telefon va faollikni solişting.*")
        return ctx.result('\n'.join(parts), mode='fallback')

    # 4) Ma'lumotlar sifati
    if re.search(r"(sifat|muammo|xato ma'lumot|töliq emas|tekşir|audit)", q):
        ctx.tools_used.append('data_quality_report')
        r = tool_data_quality_report(ctx)
        s = r['students']
        answer = (
            "🩺 **Ma'lumotlar sifati hisoboti**\n\n"
            f"- Tuğilgan sanasi yöq öquvçilar: **{s['no_birth_date']}** — [köriş]({r['links']['no_birth_date']})\n"
            f"- Guruhsiz öquvçilar: **{s['no_group']}** — [köriş]({r['links']['no_group']})\n"
            f"- Yönalişi yöq öquvçilar: **{s['no_profession']}**\n"
            f"- Jinsi kiritilmagan: **{s['no_gender']}** | Profil töliq emas: **{s['profile_incomplete']}**\n"
            f"- Telegram ulanmagan (faol): **{s['telegram_not_linked']}** — [köriş]({r['links']['telegram_not_linked']})\n"
            f"- Katta harf bilan yozilmagan ismlar: **{r['names_need_capitalization']['count']}**\n"
            f"- Notöğri belgili ismlar: **{r['names_with_odd_characters']['count']}**\n"
            f"- Formati notöğri telefonlar: **{r['phones_not_uz_format']['count']}**"
        )
        if r['names_need_capitalization']['count']:
            answer += "\n\n💡 Ismlarni tuzatiş uçun: *Barça ismlarni boş harfini katta qilib çiq*"
        return ctx.result(answer, mode='fallback')

    # 5) Guruhlar
    if re.search(r'\bguruhlar\b|guruhlar(ni|i)? (röyxat|körsat)', q) and not crit.get('no_group'):
        ctx.tools_used.append('list_groups')
        res = tool_list_groups(ctx, limit=20)
        if not res['groups']:
            return ctx.result("Guruhlar topilmadi.", mode='fallback')
        lines = [f"- [{g['name']}]({g['members_url']}) — {g['course'] or ''} — 👥 {g['students']}"
                 + (f" — {g['teacher']}" if g['teacher'] else '') + ('' if g['active'] else ' — (nofaol)')
                 for g in res['groups']]
        return ctx.result(f"👥 **Guruhlar ({len(lines)}):**\n\n" + '\n'.join(lines), mode='fallback')

    # 6) Filtrlangan röyxat / son
    if crit:
        ctx.tools_used.append('filter_users')
        res = tool_filter_users(ctx, crit, limit=12, order='activity' if crit.get('flag') == 'online' else 'newest')
        if res.get('error'):
            return ctx.result(f"⚠️ {res['error']}", mode='fallback')
        head = f"🔎 **{res['total']} ta** foydalanuvçi topildi ({', '.join(res['filters'])})."
        if not res['total']:
            return ctx.result(head.replace('🔎', 'ℹ️'), mode='fallback')
        body = '\n'.join(_md_rows(res['users']))
        more = f"\n- … va yana {res['total'] - res['shown']} ta" if res['total'] > res['shown'] else ''
        link = f"\n\n[📋 Röyxatda oçiş]({res['page_url']})" if res.get('page_url') else ''
        return ctx.result(f"{head}\n\n{body}{more}{link}", mode='fallback')

    # 7) Statistika
    if re.search(r'(neçta|neççi|qança|statistika|hisobot)', q):
        ctx.tools_used.append('get_user_stats')
        s = tool_get_user_stats(ctx)['stats']
        answer = (
            "📊 **Foydalanuvçilar statistikasi**\n\n"
            f"- Jami: **{s['total']}** (öquvçi {s['students']}, öqituvçi {s['teachers']}, "
            f"admin {s['admins']}, yordamçi {s['assistant_admins']})\n"
            f"- 🟢 Hozir onlayn: **{s['online_now']}** | Bugun faol: **{s['active_today']}** | "
            f"7 kunda: **{s['active_7d']}** | 30 kunda: **{s['active_30d']}**\n"
            f"- 🆕 Bugun qöşilgan: **{s['new_today']}** | 7 kunda: {s[f'new_{ua.NEW_DAYS}d']} | 30 kunda: {s['new_30d']}\n"
            f"- 🚫 Bloklangan: **{s['blocked']}** | 😴 {ua.INACTIVE_DAYS}+ kun kirmagan: **{s[f'inactive_{ua.INACTIVE_DAYS}d_plus']}**\n"
            f"- ⭐ Premium: {s['premium']} | 🎓 Tugatgan: {s['finished']} | 📄 Şartnoma: {s['contract']}\n"
            f"- ⚠️ Guruhsiz öquvçi: {s['students_without_group']} | Tuğilgan sanasiz: {s['students_without_birth_date']}"
        )
        return ctx.result(answer, mode='fallback')

    # 8) Ism böyiça profil
    if names:
        users, match, query = _lookup_by_names(names)
        if users:
            u = _pick_single(users, match, query)
            if u is None and len(users) > 1:
                prefix = "Aniq topilmadi — balki şulardan biri?" if match == 'fuzzy' else "Bir neçta mos keldi:"
                return ctx.result(_choices_md(ctx, users, prefix), mode='fallback')
            u = u or users[0]
            ctx.tools_used.append('get_user_profile')
            p = tool_get_user_profile(ctx, u.pk).get('profile', {})
            groups = ', '.join(g['name'] for g in p.get('groups', [])) or "—"
            bal = p.get('balance') or {}
            answer = (
                f"👤 **[{p['name']}]({p['profile_url']})** ({p['role']})"
                + (" — *ismi öxşaş, tekşiring*" if match == 'fuzzy' else '') + "\n\n"
                f"- @{p['username']}" + (f" | #{p['student_id']}" if p.get('student_id') else '') + "\n"
                + (f"- Telefon: {p['phone']}\n" if p.get('phone') else '')
                + f"- Status: {'🚫 Bloklangan' if p['blocked'] else '✅ Faol'}"
                + (" | 🎓 Tugatgan" if p.get('finished_course') else '')
                + (" | 🟢 onlayn" if p.get('online_now') else '') + "\n"
                + f"- Guruhlar: {groups}\n"
                + (f"- Tölov: {'Şartnoma' if bal.get('contract') else str(bal.get('amount_som', 0)) + ' söm'}\n" if bal else '')
                + (f"- Tuğilgan: {p['birth_date']} ({p['age']} yoş)\n" if p.get('birth_date') else "- Tuğilgan sana: ❌ kiritilmagan\n")
                + f"- Oxirgi faollik: {p.get('last_activity_ago') or 'heç qaçon'}"
            )
            return ctx.result(answer, mode='fallback')

    # 9) Yordam
    return ctx.result(
        "Savolingizni tuşunmadim. Masalan, şunday yozing:\n"
        "- *Statistika* yoki *Neçta bloklangan foydalanuvçi bor?*\n"
        "- *30 kundan beri kirmagan öquvçilar*\n"
        "- *Guruhsiz öquvçilar röyxati*\n"
        "- *Tanlanganlarni blokla* (checkbox bilan belgilang)\n"
        "- *Dublikat akkauntlarni top* · *Ma'lumotlar sifatini tekşir*\n"
        "- *Axmatni blokdan çiqar* · *Madina haqida ma'lumot*\n\n"
        "ℹ️ Töliq AI rejimi uçun OPENAI_API_KEY sozlanişi kerak.",
        mode='fallback',
    )


# ---------------------------------------------------------------------------
#  Kiriş nuqtalari
# ---------------------------------------------------------------------------
def analyze_users(question, history=None, admin=None, selected_ids=None, page_params=None):
    """Admin savoliga javob qaytaradi.

    Qaytaradi: {'answer': markdown, 'links': [{'url','label'}], 'mode': 'openai'|'fallback',
                'tools_used': [...], 'pending': {...}|None, 'refresh': bool, 'ok': bool}
    """
    question = (question or '').strip()
    ctx = AIContext(admin=admin, selected_ids=selected_ids, page_params=page_params)
    if not question:
        return ctx.result("Savol böş.", ok=False, mode='none')
    client = _get_client()
    if client:
        return _run_openai_agent(client, ctx, question, history)
    return _run_fallback(ctx, question)


def ai_available():
    """OpenAI kaliti sozlanganmi — UI'da badge körsatiş uçun."""
    return bool((getattr(settings, 'OPENAI_API_KEY', '') or '').strip())
