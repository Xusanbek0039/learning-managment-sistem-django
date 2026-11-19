"""Admin: Coin manbalari (audit).

Har bir foydalanuvçi coinni qayerdan olgani / qayerga sarflaganini butun vaqt
böyiça körsatadi, kategoriya va boşqa filtrlar bilan sahifalab beradi hamda
bug orqali paydo bölgan bölişi mumkin bölgan ("shubhali") coinlarni belgilaydi.

Manba — `CoinTransaction` jurnali. Jurnaldagi "sabab" matnlari kodning turli
joylarida yoziladi va eski (ch/sh/o'/g') hamda yangi (ç/ş/ö/ğ) imlo bilan
saqlangan, şuning uçun tasniflaşdan oldin matn normallaştiriladi.

Tahlil butun jurnal böyiça Python'da bir marta qilinadi va jurnal özgarmaguncha
(yozuvlar soni + oxirgi id) jarayon xotirasida saqlanadi.
"""
import re
import threading
from bisect import bisect_left
from collections import defaultdict, deque
from datetime import datetime, time, timedelta

from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache

from accounts.models import CustomUser, Message, TezCheckPaymentOrder
from .models import CoinTransaction, CoinTransfer


# =========================
# KATEGORIYALAR
# =========================
# (kalit, nom, ikonka, rang, yönaliş, normallaştirilgan kalit sözlar)
# Tartib muhim: birinçi mos kelgan kategoriya olinadi.
IN_CATEGORIES = [
    ('admin', "Admin berdi", 'bi-person-badge', '#6366f1', ()),
    ('payment', "Pulga sotib olindi", 'bi-credit-card', '#10b981',
     ('tanga xarid', 'orqali tanga', 'balansdan tanga')),
    ('transfer_in', "Ötkazma (qabul)", 'bi-arrow-down-left-circle', '#0ea5e9',
     ('coin qabul qilindi',)),
    ('refund', "Qaytarilgan coin", 'bi-arrow-counterclockwise', '#64748b',
     ('qaytarildi', 'qaytarish', 'bekor qilindi', 'durang')),
    ('promo', "Promo kod", 'bi-ticket-perforated', '#ec4899', ('promo',)),
    ('premium_bonus', "Premium bonus", 'bi-patch-check', '#f59e0b',
     ('premium bonus', 'kunlik bonus')),
    ('games', "Öyinlar", 'bi-controller', '#8b5cf6',
     ('golibi', 'oyin yakuni', 'shifrni och', 'jumanji', 'musobaqa', 'match',
      'xonasi', 'poyga', 'arena', 'shaxmat', 'shashka')),
    ('social', "Like / izoh", 'bi-heart', '#f43f5e', ('like', 'izoh', 'postga')),
    ('learning', "Öqiş (vazifa, test, video)", 'bi-mortarboard', '#14b8a6',
     ('vazifa', 'test', 'video', 'kun savoli', 'quiz', 'dars', 'speaking', 'versiya')),
    ('startup', "Startup", 'bi-rocket-takeoff', '#f97316', ('startup',)),
    ('gift', "Sovğa / bonus", 'bi-gift', '#d946ef',
     ('sovga', 'qorbobo', 'yangi yil', 'bonus', 'streak')),
    ('other_in', "Boşqa kirim", 'bi-question-circle', '#94a3b8', ()),
]
OUT_CATEGORIES = [
    ('admin_out', "Admin ayirdi", 'bi-person-badge', '#6366f1', ()),
    ('purchase', "Market xaridi", 'bi-bag', '#ef4444', ('mahsulot sotib',)),
    ('premium', "Premium", 'bi-patch-check', '#f59e0b', ('premium',)),
    ('transfer_out', "Ötkazma (yuborildi)", 'bi-arrow-up-right-circle', '#0ea5e9',
     ('coin otkazma',)),
    ('ai', "AI yordamçi", 'bi-robot', '#06b6d4', ('ai yordam',)),
    ('game_bet', "Öyin tikiliş", 'bi-dice-5', '#8b5cf6',
     ('tikilish', 'tikish', 'sovrin fondi', 'match', 'xonasi')),
    ('retry', "Qayta topşiriş", 'bi-arrow-repeat', '#14b8a6',
     ('qayta topshir', 'qayta urinish')),
    ('penalty', "Bekor qilingan mukofot / jarima", 'bi-exclamation-octagon', '#f43f5e',
     ('aldov', 'jarima', 'olib tashlandi', 'bekor qilindi', 'kursdan chiqish', 'izoh')),
    ('deploy', "Deploy", 'bi-cloud-upload', '#f97316', ('deploy',)),
    ('other_out', "Boşqa çiqim", 'bi-question-circle', '#94a3b8', ()),
]
CATEGORY_META = {
    key: {'key': key, 'label': label, 'icon': icon, 'color': color,
          'direction': 'in' if (key, label, icon, color, kw) in IN_CATEGORIES else 'out'}
    for key, label, icon, color, kw in IN_CATEGORIES + OUT_CATEGORIES
}

# Yuqori darajadagi xavf bayroqlari (qolganlari — örta)
FLAG_META = {
    'duplicate': ('high', "Dublikat", "Bir xil sabab va miqdor bilan bir neça soniya içida qayta yozilgan (parallel sörov / double-click bugi)"),
    'burst': ('high', "Juda tez", "1 daqiqa içida juda köp coin kirimi (skript yoki bug)"),
    'daily_twice': ('high', "Kunlik 2 marta", "Kuniga 1 marta beriladigan mukofot bir kunda bir neça marta olingan"),
    'transfer_unmatched': ('high', "Ötkazma topilmadi", "Coin qabul qilingan, lekin mos 'bajarilgan' ötkazma yozuvi yöq"),
    'payment_unlinked': ('high', "Tölov topilmadi", "Onlayn tölov orqali tanga yozilgan, lekin unga bağlangan tölov buyurtmasi yöq"),
    'repeat': ('medium', "Takroriy mukofot", "Bir martalik mukofot (like, izoh, vazifa...) bir xil sabab bilan qayta-qayta olingan"),
    'big': ('medium', "Katta miqdor", "Avtomatik mukofot uçun odatdan taşqari katta miqdor"),
}

DUPLICATE_SECONDS = 5
BURST_WINDOW_SECONDS = 60
BURST_MIN_COUNT = 15
BIG_AMOUNT = 1000
DAILY_ONCE_MARKERS = ('kunlik bonus', 'kun savoli')
ONE_TIME_CATEGORIES = {'social', 'learning', 'startup'}
# Bu kategoriyalardagi katta miqdor — odatiy hol (admin, pul, ötkazma, qaytariş)
BIG_EXEMPT = {'admin', 'payment', 'transfer_in', 'refund', 'promo'}

_TRANS = str.maketrans({
    'ç': 'ch', 'Ç': 'ch', 'ş': 'sh', 'Ş': 'sh', 'ö': 'o', 'Ö': 'o',
    'ğ': 'g', 'Ğ': 'g', "'": '', '’': '', '‘': '', 'ʻ': '', 'ʼ': '', '`': '',
})


def normalize_reason(text):
    return (text or '').translate(_TRANS).lower()


def classify(action, norm_reason, admin_linked):
    if action == 'add':
        if admin_linked:
            return 'admin'
        cats = IN_CATEGORIES
    else:
        if admin_linked:
            return 'admin_out'
        if action == 'purchase':
            return 'purchase'
        cats = OUT_CATEGORIES
    for key, _label, _icon, _color, keywords in cats:
        if keywords and any(k in norm_reason for k in keywords):
            return key
    if 'admin tomonidan' in norm_reason:
        return 'admin' if action == 'add' else 'admin_out'
    return cats[-1][0]


# =========================
# TAHLIL (keşlanadi)
# =========================

_cache_lock = threading.Lock()
_cache = {'sig': None, 'data': None}


def _signature():
    agg = CoinTransaction.objects.aggregate(n=Count('id'), last=Max('id'))
    return (agg['n'], agg['last'])


def _admin_links():
    """Admin "Coin beriş" sahifasi har bir tranzaksiyadan keyin foydalanuvçiga
    tizim xabari yuboradi. Şu xabar orqali (öz sababi bilan berilgan) admin
    tranzaksiyalarini va kim berganini aniqlaymiz.

    Natija: {user_id: [(created_at, sender_name, 'add'|'remove'), ...]}
    """
    msgs = (Message.objects
            .filter(recipient__isnull=False)
            .filter(Q(title__istartswith='Coin rağ') | Q(title__istartswith='Coin rag')
                    | Q(title__iexact='Coin ayirildi'))
            .values_list('recipient_id', 'created_at', 'title',
                         'sender__first_name', 'sender__last_name', 'sender__username'))
    out = defaultdict(list)
    for rid, created, title, fn, ln, un in msgs:
        name = (f"{fn or ''} {ln or ''}".strip() or un or 'Admin')
        kind = 'remove' if 'ayirildi' in title.lower() else 'add'
        out[rid].append((created, name, kind))
    for lst in out.values():
        lst.sort(key=lambda x: x[0])
    return out


def _build():
    rows = list(CoinTransaction.objects.order_by('user_id', 'created_at', 'id')
                .values_list('id', 'user_id', 'action', 'amount', 'reason', 'created_at'))
    admin_msgs = _admin_links()
    linked_payment_tx = set(TezCheckPaymentOrder.objects
                            .filter(coin_transaction__isnull=False)
                            .values_list('coin_transaction_id', flat=True))
    transfers = defaultdict(list)  # (receiver_id, amount) -> [vaqtlar]
    for rid, amount, done, created in (CoinTransfer.objects.filter(status='completed')
                                       .values_list('receiver_id', 'amount', 'completed_at', 'created_at')):
        transfers[(rid, amount)].append(done or created)

    tx = {}            # id -> dict
    order = []         # id lar, yangidan eskiga
    users = {}         # user_id -> umumiy statistika

    by_user = defaultdict(list)
    for r in rows:
        by_user[r[1]].append(r)

    for uid, urows in by_user.items():
        stat = users[uid] = {
            'in': 0, 'out': 0, 'n': 0, 'flag_n': 0, 'flag_high': 0, 'flag_coins': 0,
            'cats': defaultdict(int), 'first': urows[0][5], 'last': urows[-1][5],
        }
        msgs = admin_msgs.get(uid, [])
        msg_times = [m[0] for m in msgs]
        last_same = {}              # (action, amount, reason) -> oxirgi vaqt
        reward_adds = defaultdict(int)       # (obyekt turi, obyekt) -> mukofotlar
        reward_reversals = defaultdict(int)  # ... -> qaytarib olinganlar
        daily_seen = set()
        recent_adds = deque()       # burst oynasi uçun

        for tid, _uid, action, amount, reason, created in urows:
            norm = normalize_reason(reason)
            is_add = action == 'add'

            # Admin xabari bilan bağlaş (tranzaksiyadan keyin 0..10 soniya)
            admin_by = None
            if msgs:
                i = bisect_left(msg_times, created - timedelta(seconds=1))
                want = 'add' if is_add else 'remove'
                while i < len(msgs) and msg_times[i] <= created + timedelta(seconds=10):
                    if msgs[i][2] == want:
                        admin_by = msgs[i][1]
                        break
                    i += 1

            cat = classify(action, norm, admin_by is not None)
            flags = []

            key = (action, amount, norm)
            prev = last_same.get(key)
            if is_add and prev is not None and cat != 'admin' \
                    and (created - prev).total_seconds() <= DUPLICATE_SECONDS:
                flags.append('duplicate')
            last_same[key] = created

            # "Postga like bosildi: X" va "Postga like olib taşlandi: X" bitta
            # obyektga tegişli: (birinçi söz, ':' dan keyingi qism)
            obj_key = None
            if ':' in norm:
                head, _, obj = norm.partition(':')
                words = head.split()
                obj_key = (words[0] if words else '', obj.strip())
            if not is_add and cat == 'penalty' and obj_key:
                reward_reversals[obj_key] += 1

            if is_add:
                if any(m in norm for m in DAILY_ONCE_MARKERS):
                    dkey = (norm, timezone.localtime(created).date())
                    if dkey in daily_seen:
                        flags.append('daily_twice')
                    daily_seen.add(dkey)

                # Faqat aniq obyektli sabablar ("Postga like bosildi: X") —
                # umumiy "Izohga like olindi" kabilar har doim takrorlanadi.
                # Qaytarib olinganlarni hisobga olib: bitta obyekt uçun bir
                # vaqtda 1 tadan ortiq mukofot "ustida" turgan bölsa.
                if cat in ONE_TIME_CATEGORIES and obj_key:
                    reward_adds[obj_key] += 1
                    if reward_adds[obj_key] - reward_reversals[obj_key] > 1 \
                            and 'duplicate' not in flags:
                        flags.append('repeat')

                if amount >= BIG_AMOUNT and cat not in BIG_EXEMPT:
                    flags.append('big')

                if cat == 'transfer_in':
                    cands = transfers.get((uid, amount), [])
                    if not any(t and abs((t - created).total_seconds()) <= 600 for t in cands):
                        flags.append('transfer_unmatched')

                if cat == 'payment' and 'balansdan' not in norm and tid not in linked_payment_tx:
                    flags.append('payment_unlinked')

                recent_adds.append((created, tid))
                while (created - recent_adds[0][0]).total_seconds() > BURST_WINDOW_SECONDS:
                    recent_adds.popleft()
                if len(recent_adds) >= BURST_MIN_COUNT:
                    # Oynadagi hali belgilanmaganlarni belgilaymiz (öngdan çapga,
                    # birinçi belgilanganida töxtaymiz — aks holda O(n²)).
                    for _t, other in reversed(recent_adds):
                        o = tx.get(other)
                        if o is None:
                            continue
                        if 'burst' in o['flags']:
                            break
                        o['flags'].append('burst')
                    flags.append('burst')

                stat['in'] += amount
            else:
                stat['out'] += amount
            stat['cats'][cat] += amount
            stat['n'] += 1

            tx[tid] = {'id': tid, 'user_id': uid, 'action': action, 'amount': amount,
                       'reason': reason or '', 'norm': norm, 'created': created,
                       'cat': cat, 'flags': flags, 'admin_by': admin_by}

    # Bayroq statistikasi (burst keyinroq qöşilişi mumkin — şuning uçun oxirida)
    for t in tx.values():
        if t['flags']:
            s = users[t['user_id']]
            s['flag_n'] += 1
            if t['action'] == 'add':
                s['flag_coins'] += t['amount']
            if any(FLAG_META[f][0] == 'high' for f in t['flags']):
                s['flag_high'] += 1

    order = sorted(tx, key=lambda i: (tx[i]['created'], i), reverse=True)
    for s in users.values():
        s['cats'] = dict(s['cats'])
    ledger_start = min((t['created'] for t in tx.values()), default=None)
    return {'tx': tx, 'order': order, 'users': users,
            'ledger_start': ledger_start, 'built_at': timezone.now()}


def get_analysis(force=False):
    sig = _signature()
    with _cache_lock:
        if not force and _cache['sig'] == sig and _cache['data'] is not None:
            return _cache['data']
    data = _build()
    with _cache_lock:
        _cache['sig'] = sig
        _cache['data'] = data
    return data


# =========================
# VIEW
# =========================

def _parse_date(value):
    try:
        return datetime.strptime(value, '%Y-%m-%d').date()
    except (TypeError, ValueError):
        return None


def _parse_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _user_ids_matching(q):
    qs = CustomUser.objects.all()
    for part in q.split():
        qs = qs.filter(Q(first_name__icontains=part) | Q(last_name__icontains=part)
                       | Q(username__icontains=part) | Q(phone__icontains=part)
                       | Q(student_id__icontains=part))
    return set(qs.values_list('id', flat=True))


def _category_list(totals, direction):
    src = IN_CATEGORIES if direction == 'in' else OUT_CATEGORIES
    total = sum(totals.get(c[0], 0) for c in src) or 1
    out = []
    for key, *_ in src:
        amount = totals.get(key, 0)
        if amount:
            m = dict(CATEGORY_META[key])
            m['amount'] = amount
            m['pct'] = round(amount * 100 / total, 1)
            out.append(m)
    out.sort(key=lambda m: -m['amount'])
    return out


@never_cache
@login_required
def admin_coin_audit(request):
    if not request.user.is_admin:
        return redirect('home')

    data = get_analysis(force=request.GET.get('refresh') == '1')
    txs, users_stat = data['tx'], data['users']
    view_type = request.GET.get('view', 'tx')
    if view_type not in ('tx', 'users'):
        view_type = 'tx'

    g = request.GET
    q = g.get('q', '').strip()
    user_id = _parse_int(g.get('user'))
    category = g.get('cat', '')
    direction = g.get('dir', '')
    date_from = _parse_date(g.get('date_from'))
    date_to = _parse_date(g.get('date_to'))
    min_amount = _parse_int(g.get('min'))
    reason_q = g.get('reason', '').strip()
    susp = g.get('susp', '')
    sort = g.get('sort', '')

    # ---- Umumiy statistika ----
    cat_totals = defaultdict(int)
    flag_counts = defaultdict(int)
    total_in = total_out = flagged_n = flagged_coins = 0
    for t in txs.values():
        cat_totals[t['cat']] += t['amount']
        if t['action'] == 'add':
            total_in += t['amount']
        else:
            total_out += t['amount']
        if t['flags']:
            flagged_n += 1
            if t['action'] == 'add':
                flagged_coins += t['amount']
            for f in t['flags']:
                flag_counts[f] += 1

    # Joriy balanslar (keşlanmaydi — har doim yangi)
    balances = dict(CustomUser.objects.exclude(coins=0).values_list('id', 'coins'))
    discrepancy_users = 0
    for uid in set(balances) | set(users_stat):
        s = users_stat.get(uid)
        net = (s['in'] - s['out']) if s else 0
        if balances.get(uid, 0) != net:
            discrepancy_users += 1

    ctx = {
        'view_type': view_type,
        'q': q, 'user_id': user_id, 'category': category, 'direction': direction,
        'date_from': g.get('date_from', ''), 'date_to': g.get('date_to', ''),
        'min_amount': g.get('min', ''), 'reason_q': reason_q, 'susp': susp, 'sort': sort,
        'total_tx': len(txs), 'total_in': total_in, 'total_out': total_out,
        'flagged_n': flagged_n, 'flagged_coins': flagged_coins,
        'discrepancy_users': discrepancy_users,
        'in_categories': _category_list(cat_totals, 'in'),
        'out_categories': _category_list(cat_totals, 'out'),
        'all_in_categories': [CATEGORY_META[c[0]] for c in IN_CATEGORIES],
        'all_out_categories': [CATEGORY_META[c[0]] for c in OUT_CATEGORIES],
        'flag_choices': [
            {'key': k, 'level': v[0], 'label': v[1], 'help': v[2], 'count': flag_counts.get(k, 0)}
            for k, v in FLAG_META.items()
        ],
        'built_at': data['built_at'],
        'ledger_start': data['ledger_start'],
        'thresholds': {'dup': DUPLICATE_SECONDS, 'burst_n': BURST_MIN_COUNT,
                       'burst_s': BURST_WINDOW_SECONDS, 'big': BIG_AMOUNT},
    }

    params = g.copy()
    params.pop('page', None)
    params.pop('refresh', None)
    ctx['qs'] = params.urlencode()

    matched_ids = _user_ids_matching(q) if q else None

    if view_type == 'tx':
        _tx_view(ctx, data, balances, matched_ids, user_id, category, direction,
                 date_from, date_to, min_amount, reason_q, susp, sort, g.get('page'))
    else:
        _users_view(ctx, data, balances, matched_ids, susp, sort, g.get('page'))

    return render(request, 'coin/admin/coin_audit.html', ctx)


def _tx_view(ctx, data, balances, matched_ids, user_id, category, direction,
             date_from, date_to, min_amount, reason_q, susp, sort, page):
    txs = data['tx']
    tz = timezone.get_current_timezone()
    dt_from = timezone.make_aware(datetime.combine(date_from, time.min), tz) if date_from else None
    dt_to = timezone.make_aware(datetime.combine(date_to, time.max), tz) if date_to else None
    reason_norm = normalize_reason(reason_q) if reason_q else ''

    result = []
    for tid in data['order']:
        t = txs[tid]
        if user_id and t['user_id'] != user_id:
            continue
        if matched_ids is not None and t['user_id'] not in matched_ids:
            continue
        if category and t['cat'] != category:
            continue
        if direction == 'in' and t['action'] != 'add':
            continue
        if direction == 'out' and t['action'] == 'add':
            continue
        if dt_from and t['created'] < dt_from:
            continue
        if dt_to and t['created'] > dt_to:
            continue
        if min_amount and t['amount'] < min_amount:
            continue
        if reason_norm and reason_norm not in t['norm']:
            continue
        if susp:
            if not t['flags']:
                continue
            if susp == 'high' and not any(FLAG_META[f][0] == 'high' for f in t['flags']):
                continue
            if susp in FLAG_META and susp not in t['flags']:
                continue
        result.append(t)

    if sort == 'amount':
        result.sort(key=lambda t: (-t['amount'], -t['id']))
    elif sort == 'old':
        result.reverse()

    ctx['filtered_in'] = sum(t['amount'] for t in result if t['action'] == 'add')
    ctx['filtered_out'] = sum(t['amount'] for t in result if t['action'] != 'add')
    ctx['filtered_count'] = len(result)

    page_obj = Paginator(result, 50).get_page(page)
    ids = {t['user_id'] for t in page_obj.object_list}
    if user_id:
        ids.add(user_id)
    umap = {u.id: u for u in CustomUser.objects.filter(id__in=ids).only(
        'id', 'first_name', 'last_name', 'username', 'photo', 'role', 'coins', 'is_finished', 'date_joined')}
    rows = []
    for t in page_obj.object_list:
        levels = {FLAG_META[f][0] for f in t['flags']}
        rows.append({
            **t,
            'level': 'high' if 'high' in levels else ('medium' if levels else ''),
            'user': umap.get(t['user_id']),
            'cat_meta': CATEGORY_META[t['cat']],
            'flag_list': [{'key': f, 'level': FLAG_META[f][0], 'label': FLAG_META[f][1],
                           'help': FLAG_META[f][2]} for f in t['flags']],
        })
    ctx['page_obj'] = page_obj
    ctx['rows'] = rows

    # Bitta foydalanuvçi tanlangan bölsa — uning manbalari kartasi
    if user_id:
        u = umap.get(user_id) or CustomUser.objects.filter(id=user_id).first()
        s = data['users'].get(user_id)
        if u:
            net = (s['in'] - s['out']) if s else 0
            ctx['focus'] = {
                'user': u,
                'balance': u.coins,
                'in': s['in'] if s else 0,
                'out': s['out'] if s else 0,
                'net': net,
                'diff': u.coins - net,
                'diff_abs': abs(u.coins - net),
                'flag_n': s['flag_n'] if s else 0,
                'flag_coins': s['flag_coins'] if s else 0,
                'first': s['first'] if s else None,
                'in_cats': _category_list(s['cats'], 'in') if s else [],
                'out_cats': _category_list(s['cats'], 'out') if s else [],
                'joined_before_ledger': bool(data['ledger_start'] and u.date_joined
                                             and u.date_joined < data['ledger_start']),
            }


def _users_view(ctx, data, balances, matched_ids, susp, sort, page):
    users_stat = data['users']
    uids = set(users_stat) | set(balances)
    if matched_ids is not None:
        uids &= matched_ids

    rows = []
    for uid in uids:
        s = users_stat.get(uid)
        bal = balances.get(uid, 0)
        net = (s['in'] - s['out']) if s else 0
        diff = bal - net
        r = {
            'user_id': uid, 'balance': bal,
            'in': s['in'] if s else 0, 'out': s['out'] if s else 0,
            'net': net, 'diff': diff,
            'flag_n': s['flag_n'] if s else 0,
            'flag_high': s['flag_high'] if s else 0,
            'flag_coins': s['flag_coins'] if s else 0,
            'n': s['n'] if s else 0,
            'last': s['last'] if s else None,
            'top_in': _category_list(s['cats'], 'in')[:3] if s else [],
        }
        r['suspicious'] = bool(r['flag_n'] or diff != 0 or bal < 0)
        r['score'] = r['flag_high'] * 3 + r['flag_n'] + (5 if diff > 0 else 0) + (5 if bal < 0 else 0)
        if susp and not r['suspicious']:
            continue
        if susp == 'high' and not (r['flag_high'] or diff > 0 or bal < 0):
            continue
        if susp == 'diff' and diff == 0:
            continue
        rows.append(r)

    if sort == 'balance':
        rows.sort(key=lambda r: (-r['balance'], r['user_id']))
    elif sort == 'in':
        rows.sort(key=lambda r: (-r['in'], r['user_id']))
    elif sort == 'diff':
        rows.sort(key=lambda r: (-abs(r['diff']), r['user_id']))
    else:  # shubhalilik böyiça
        rows.sort(key=lambda r: (-r['score'], -abs(r['diff']), -r['balance'], r['user_id']))

    ctx['filtered_count'] = len(rows)
    page_obj = Paginator(rows, 30).get_page(page)
    umap = {u.id: u for u in CustomUser.objects.filter(
        id__in=[r['user_id'] for r in page_obj.object_list]).only(
        'id', 'first_name', 'last_name', 'username', 'photo', 'role', 'is_finished')}
    for r in page_obj.object_list:
        r['user'] = umap.get(r['user_id'])
    ctx['page_obj'] = page_obj
    ctx['rows'] = page_obj.object_list
