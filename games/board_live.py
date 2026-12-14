"""Taxta öyinlari (şaxmat/şaşka) uçun umumiy "jonli" mantiq.

  • Vaqt nazorati — soatni SERVER hisoblaydi (mijoz faqat körsatadi).
  • Matchni yakunlaş (sabab bilan) — bir joyda.
  • Tayyor iboralar çati (erkin matn yöq — moderatsiya kerak emas).
  • Durang taklifi holati.
  • Yurişlar tarixi → PGN (şaxmat) / PDN-matn (şaşka).

external_api.py (mp_*) va board_api.py (ai_*, mp_draw, mp_chat, mp_invite)
şu funksiyalardan foydalanadi.
"""
from django.utils import timezone

# ---------------------------------------------------------------------------
# Vaqt nazorati
# ---------------------------------------------------------------------------

# Ruxsat etilgan nazoratlar: (asosiy vaqt soniyada, har yurişga qöşimça soniya).
TIME_CONTROLS = (
    (0, 0),        # vaqtsiz
    (60, 0),       # 1+0  bullet
    (180, 0),      # 3+0  blits
    (180, 2),      # 3+2  blits
    (300, 0),      # 5+0  blits
    (300, 3),      # 5+3  blits
    (600, 0),      # 10+0 rapid
    (600, 5),      # 10+5 rapid
    (900, 10),     # 15+10 rapid
    (1800, 0),     # 30+0 klassik
)

# Tarmoq keçikişi uçun kiçik imtiyoz: soat 0 ga tuşgandan keyin ham şunça ms
# içida kelgan yuriş qabul qilinadi (aks holda sekin internetli öyinçi jazolanardi).
CLOCK_GRACE_MS = 800

MAX_MOVES = 1000


def normalize_time_control(base, inc):
    """Mijoz yuborgan qiymatni ruxsat etilganlardan biriga keltiradi; notöğri — vaqtsiz."""
    try:
        pair = (int(base or 0), int(inc or 0))
    except (TypeError, ValueError):
        return 0, 0
    return pair if pair in TIME_CONTROLS else (0, 0)


def setup_clock(match):
    """Match boşlanganda soatlarni töldiradi (save qilinmaydi)."""
    if match.time_base:
        match.white_ms = match.black_ms = match.time_base * 1000
    else:
        match.white_ms = match.black_ms = None
    match.turn_started_at = None


def running_side(match):
    """Hozir qaysi tomonning soati yurmoqda (None — heç biri).

    Har bir tomonning birinçi yurişi bepul (soat ikkinçi yarim-yurişdan keyin
    yura boşlaydi). Bot tomonining soati yöq — bot faqat öylaş vaqtida öynaydi.
    """
    if match.status != 'active' or not match.time_base or match.turn_started_at is None:
        return None
    role = match.current_turn
    if match.mode == 'ai' and role == match.ai_role:
        return None
    return role


def remaining_ms(match, role, now=None):
    base = match.white_ms if role == 'white' else match.black_ms
    if base is None:
        return None
    if running_side(match) == role:
        now = now or timezone.now()
        base -= int((now - match.turn_started_at).total_seconds() * 1000)
    return base


def clock_payload(match, now=None):
    """Mijoz soatni lokal sanaşi uçun: qolgan ms + qaysi tomon yurmoqda."""
    if not match.time_base:
        return None
    now = now or timezone.now()
    ai_role = match.ai_role

    def left(role):
        if role == ai_role:
            return None
        v = remaining_ms(match, role, now)
        return None if v is None else max(0, v)

    return {
        'base': match.time_base,
        'inc': match.time_increment,
        'white': left('white'),
        'black': left('black'),
        'running': running_side(match),
        'label': match.time_control_label,
    }


def charge_clock(match, role, now):
    """Yuriş qilgan tomon soatidan sarflangan vaqtni ayiradi (+ qöşimça).

    True qaytarsa — vaqt allaqaçon tugagan: yuriş QABUL QILINMAYDI.
    """
    if not match.time_base or running_side(match) != role:
        return False
    left = remaining_ms(match, role, now)
    if left is None:
        return False
    if left <= -CLOCK_GRACE_MS:
        return True
    left = max(0, left) + match.time_increment * 1000
    if role == 'white':
        match.white_ms = left
    else:
        match.black_ms = left
    return False


def after_move_clock(match, now):
    """Yuriş qayd etilgandan (move_count oşgan, navbat almaşgan) keyin çaqiriladi."""
    if match.time_base:
        match.turn_started_at = now if match.move_count >= 2 else None


def flag_fallen(match, now=None):
    """Navbatdagi tomonning vaqti tugaganmi?"""
    side = running_side(match)
    if not side:
        return None
    left = remaining_ms(match, side, now)
    return side if (left is not None and left <= -CLOCK_GRACE_MS) else None


def timeout_winner(match, loser):
    """Vaqti tugagan tomon yutqazadi — agar raqibda mat qöyiş uçun kuç bölmasa, durang."""
    winner = 'black' if loser == 'white' else 'white'
    if _is_chess(match):
        from .board_rules import has_mating_material, normalize_chess
        board = match.board_state
        if normalize_chess(board) is not None and not has_mating_material(board, winner):
            return 'draw'
    return winner


def check_flag(match, now=None):
    """Soat tekşiruvi (polling/yuriş paytida). Vaqt tugagan bölsa matchni yakunlaydi.

    Qaytaradi: True — match şu çaqiruvda yakunlangan bölsa.
    """
    if match.status != 'active':
        return False
    now = now or timezone.now()
    loser = flag_fallen(match, now)
    if not loser:
        return False
    finish_match(match, timeout_winner(match, loser), 'timeout', now=now)
    return True


# ---------------------------------------------------------------------------
# Yakunlaş
# ---------------------------------------------------------------------------

def _is_chess(match):
    engine = ((match.game.config or {}).get('engine') or match.game.slug).lower()
    return 'chess' in engine or 'shaxmat' in engine


def spectators_payload(match, limit=30):
    """Hozir tomoşa qilayotganlar: [{id, name, username, initial}] (öyinçilarning özi kirmaydi)."""
    from accounts.models import CustomUser
    ids = match.active_spectator_ids()
    players = {match.white_player_id, match.black_player_id}
    ids = [i for i in ids if i not in players][:limit]
    if not ids:
        return []
    users = {u.id: u for u in CustomUser.objects.filter(id__in=ids, is_active=True).only(
        'id', 'first_name', 'last_name', 'username')}
    out = []
    for uid in ids:
        u = users.get(uid)
        if not u:
            continue
        name = u.get_full_name() or u.username
        out.append({'id': u.id, 'name': name, 'username': u.username, 'initial': (name[:1] or '?').upper()})
    return out


def board_kind(match):
    return 'chess' if _is_chess(match) else 'checkers'


def finish_match(match, winner, reason, now=None, settle=True):
    """Matchni yakunlaydi: holat, ğolib, sabab, soatni muzlataş, saqlaş va (MP'da) hisob-kitob."""
    now = now or timezone.now()
    side = running_side(match)
    if side:
        left = remaining_ms(match, side, now)
        if side == 'white':
            match.white_ms = max(0, left)
        else:
            match.black_ms = max(0, left)
    match.status = 'ended'
    match.winner = winner
    match.end_reason = reason or ''
    match.ended_at = now
    match.turn_started_at = None
    match.draw_offer_by = ''
    match.save()
    if settle and match.mode != 'ai':
        from .external_api import _save_mp_attempts
        _save_mp_attempts(match)


def refund_waiting(match, reason_text):
    """Kutayotgan (raqibsiz) coin matchi bekor qilinganda tikilişni qaytaradi."""
    if match.mode == 'coin' and match.wager_coins > 0 and not match.coins_settled:
        owner = match.creator
        if owner is not None:
            owner.add_coins(match.wager_coins, reason_text)
        match.coins_settled = True


# ---------------------------------------------------------------------------
# Yuriş tarixi
# ---------------------------------------------------------------------------

def append_move(match, record, now=None, think_ms=None, great=False):
    """Yuriş yozuvini tarixga qöşadi (save qilinmaydi)."""
    if not isinstance(record, dict):
        return
    rec = dict(record)
    now = now or timezone.now()
    rec['ts'] = int(now.timestamp() * 1000)
    if think_ms is not None:
        rec['ms'] = max(0, int(think_ms))
    if great:
        rec['g'] = 1
    moves = list(match.moves or [])
    if len(moves) < MAX_MOVES:
        moves.append(rec)
    match.moves = moves


def moves_slice(match, start=0):
    moves = match.moves or []
    try:
        start = max(0, int(start or 0))
    except (TypeError, ValueError):
        start = 0
    return moves[start:]


# ---------------------------------------------------------------------------
# Tayyor iboralar çati
# ---------------------------------------------------------------------------

CHAT_PHRASES = {
    'hi': "Salom! 👋",
    'gl': "Omad! 🍀",
    'gg': "Yaxşi öyin! 🤝",
    'thx': "Rahmat! 🙏",
    'nice': "Ajoyib yuriş! 🔥",
    'wow': "Zör! 😮",
    'oops': "Voy! 😅",
    'think': "Öylab olay... 🤔",
    'hurry': "Tezroq öynaymiz ⏱",
    'again': "Yana öynaymizmi? 🔁",
    'sorry': "Uzr 🙂",
    'bye': "Xayr! 👋",
}
CHAT_KEEP = 60
CHAT_PER_PLAYER = 40
CHAT_MIN_INTERVAL_MS = 1500


def chat_payload(match, limit=30):
    out = []
    for item in (match.chat or [])[-limit:]:
        key = item.get('k')
        if key in CHAT_PHRASES:
            out.append({'r': item.get('r'), 'k': key, 'text': CHAT_PHRASES[key], 't': item.get('t')})
    return out


def add_chat(match, role, key, now=None):
    """Iborani qöşadi. Xato bölsa matn (sabab) qaytaradi, aks holda None."""
    if key not in CHAT_PHRASES:
        return "Noma'lum ibora"
    now = now or timezone.now()
    ts = int(now.timestamp() * 1000)
    chat = list(match.chat or [])
    mine = [c for c in chat if c.get('r') == role]
    if len(mine) >= CHAT_PER_PLAYER:
        return "Xabarlar limiti tugadi"
    if mine and ts - int(mine[-1].get('t') or 0) < CHAT_MIN_INTERVAL_MS:
        return "Juda tez — biroz kuting"
    chat.append({'r': role, 'k': key, 't': ts})
    match.chat = chat[-CHAT_KEEP:]
    return None


# ---------------------------------------------------------------------------
# Eksport: PGN (şaxmat) va PDN-matn (şaşka)
# ---------------------------------------------------------------------------

def _pgn_escape(text):
    return str(text or '').replace('\\', '\\\\').replace('"', "'")


def _result_token(winner):
    return {'white': '1-0', 'black': '0-1', 'draw': '1/2-1/2'}.get(winner or '', '*')


TERMINATION_TEXT = {
    'checkmate': 'Mat', 'stalemate': 'Pat', 'resign': 'Taslim', 'timeout': 'Vaqt tugadi',
    'draw_agreed': 'Kelişilgan durang', 'fifty_moves': '50 yuriş qoidasi',
    'insufficient': 'Mat uçun kuç yetmaydi', 'inactivity': 'Harakatsizlik',
    'no_pieces': 'Donalar tugadi', 'no_moves': 'Yuriş qolmadi', 'annulled': 'Bekor qilingan',
    'abandoned': 'Taşlab ketilgan',
}


def export_text(match):
    """(fayl nomi, matn, mime) — şaxmat uçun PGN, şaşka uçun PDN."""
    chess = _is_chess(match)
    started = match.started_at or match.created_at
    result = _result_token(match.winner) if match.status == 'ended' else '*'
    headers = [
        ('Event', 'IT Creative LMS — ' + ('bot bilan öyin' if match.mode == 'ai' else 'onlayn partiya')),
        ('Site', 'IT Creative Academy LMS'),
        ('Date', started.strftime('%Y.%m.%d') if started else '????.??.??'),
        ('Round', '-'),
        ('White', match.side_name('white')),
        ('Black', match.side_name('black')),
        ('Result', result),
    ]
    if match.time_base:
        headers.append(('TimeControl', f'{match.time_base}+{match.time_increment}'))
    else:
        headers.append(('TimeControl', '-'))
    if match.end_reason:
        headers.append(('Termination', TERMINATION_TEXT.get(match.end_reason, match.end_reason)))
    if not chess:
        headers.insert(0, ('GameType', '20'))   # PDN: rus şaşkasi
    lines = [f'[{k} "{_pgn_escape(v)}"]' for k, v in headers]

    tokens = []
    for i, mv in enumerate(match.moves or []):
        if i % 2 == 0:
            tokens.append(f'{i // 2 + 1}.')
        tokens.append(str(mv.get('san') if chess else (mv.get('pdn') or mv.get('san')) or '?'))
    tokens.append(result)
    body, line = [], ''
    for tok in tokens:
        if len(line) + len(tok) + 1 > 79:
            body.append(line)
            line = tok
        else:
            line = f'{line} {tok}' if line else tok
    if line:
        body.append(line)
    text = '\n'.join(lines) + '\n\n' + '\n'.join(body) + '\n'
    ext = 'pgn' if chess else 'pdn'
    name = f'{match.game.slug}-{match.pk}.{ext}'
    mime = 'application/x-chess-pgn' if chess else 'text/plain'
    return name, text, mime
