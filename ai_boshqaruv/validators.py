"""AI tool argumentlari uçun qat'iy tekşiruvçilar.

AI qaytargan argumentlarga heç qaçon işonilmaydi: har bir qiymat turi,
uzunligi va çegarasi şu yerda tekşiriladi. Xato bölsa ``ToolError``
kötariladi — u AI'ga tuşunarli xabar sifatida qaytariladi (DB'ga heç narsa
yozilmaydi).
"""
import re
from datetime import datetime

from django.utils import timezone


class ToolError(Exception):
    """AI'ga qaytariladigan, foydalanuvçi tuşunadigan validatsiya xatosi."""


def get_int(args, key, *, required=False, minimum=None, maximum=None, default=None):
    value = args.get(key, None)
    if value is None or value == '':
        if required:
            raise ToolError(f"'{key}' majburiy (butun son).")
        return default
    if isinstance(value, bool):
        raise ToolError(f"'{key}' butun son bölişi kerak.")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str) and re.fullmatch(r'\s*-?\d+\s*', value):
        value = int(value)
    if not isinstance(value, int):
        raise ToolError(f"'{key}' butun son bölişi kerak.")
    if minimum is not None and value < minimum:
        raise ToolError(f"'{key}' kamida {minimum} bölişi kerak.")
    if maximum is not None and value > maximum:
        raise ToolError(f"'{key}' köpi bilan {maximum} bölişi mumkin.")
    return value


def get_str(args, key, *, required=False, max_len=300, min_len=0, default=''):
    value = args.get(key, None)
    if value is None:
        if required:
            raise ToolError(f"'{key}' majburiy (matn).")
        return default
    if not isinstance(value, str):
        raise ToolError(f"'{key}' matn bölişi kerak.")
    value = value.strip()
    if required and not value:
        raise ToolError(f"'{key}' böş bölmasligi kerak.")
    if value and len(value) < min_len:
        raise ToolError(f"'{key}' kamida {min_len} belgi bölsin.")
    if len(value) > max_len:
        raise ToolError(f"'{key}' köpi bilan {max_len} belgi bölişi mumkin.")
    return value


def get_bool(args, key, *, default=None):
    value = args.get(key, None)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ('true', 'false'):
        return value.lower() == 'true'
    raise ToolError(f"'{key}' true/false bölişi kerak.")


def get_enum(args, key, choices, *, required=False, default=None):
    value = args.get(key, None)
    if value is None or value == '':
        if required:
            raise ToolError(f"'{key}' majburiy. Ruxsat etilgan: {', '.join(choices)}.")
        return default
    if value not in choices:
        raise ToolError(f"'{key}' notöğri. Ruxsat etilgan: {', '.join(choices)}.")
    return value


def get_id_list(args, key, *, required=True, max_items=50):
    value = args.get(key, None)
    if value is None:
        if required:
            raise ToolError(f"'{key}' majburiy (ID röyxati).")
        return []
    if not isinstance(value, list) or not value:
        raise ToolError(f"'{key}' böş bölmagan röyxat bölişi kerak.")
    if len(value) > max_items:
        raise ToolError(f"'{key}' da köpi bilan {max_items} ta element bölişi mumkin.")
    out = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            if isinstance(item, str) and item.isdigit():
                item = int(item)
            else:
                raise ToolError(f"'{key}' faqat musbat butun sonlardan iborat bölsin.")
        if item not in out:
            out.append(item)
    return out


_TS_RE = re.compile(r'^\s*(?:(\d{1,2}):)?(\d{1,3}):(\d{2})\s*$')


def parse_timestamp(value, key='at'):
    """'02:30', '1:02:30' yoki 150 → soniya (int)."""
    if isinstance(value, bool):
        raise ToolError(f"'{key}' vaqt notöğri.")
    if isinstance(value, (int, float)):
        if value < 0:
            raise ToolError(f"'{key}' manfiy bölmasin.")
        return int(value)
    if isinstance(value, str):
        s = value.strip()
        if s.isdigit():
            return int(s)
        m = _TS_RE.match(s)
        if m:
            hours = int(m.group(1) or 0)
            minutes = int(m.group(2))
            seconds = int(m.group(3))
            if seconds >= 60:
                raise ToolError(f"'{key}' soniya qismi 60 dan kiçik bölsin.")
            return hours * 3600 + minutes * 60 + seconds
    raise ToolError(f"'{key}' vaqti 'MM:SS' yoki soniya körinişida bölsin (masalan '02:30').")


def format_seconds(seconds):
    seconds = int(seconds or 0)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def parse_datetime_arg(args, key):
    """ISO sana ('2026-12-31' yoki '2026-12-31T18:00') → aware datetime yoki None."""
    value = args.get(key, None)
    if value in (None, ''):
        return None
    if not isinstance(value, str):
        raise ToolError(f"'{key}' ISO sana bölsin (YYYY-MM-DD yoki YYYY-MM-DDTHH:MM).")
    s = value.strip()
    dt = None
    for fmt in ('%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d'):
        try:
            dt = datetime.strptime(s, fmt)
            break
        except ValueError:
            continue
    if dt is None:
        raise ToolError(f"'{key}' ISO sana bölsin (YYYY-MM-DD yoki YYYY-MM-DDTHH:MM).")
    if len(s) == 10:
        dt = dt.replace(hour=23, minute=59)
    aware = timezone.make_aware(dt, timezone.get_current_timezone())
    if aware < timezone.now():
        raise ToolError(f"'{key}' ötib ketgan sana bölmasin.")
    return aware


# ── Matnni normallaştiriş (kurs/bölim nomini qidiriş uçun) ─────────────────

_CYR = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'j',
    'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o',
    'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'x', 'ц': 'ts',
    'ч': 'ch', 'ш': 'sh', 'щ': 'sh', 'ъ': '', 'ы': 'i', 'ь': '', 'э': 'e', 'ю': 'yu',
    'я': 'ya', 'ў': 'o', 'қ': 'q', 'ғ': 'g', 'ҳ': 'h',
}
_LAT = {'ö': 'o', 'ğ': 'g', 'ş': 'sh', 'ç': 'ch'}


def normalize_text(text):
    text = (text or '').lower()
    out = []
    for ch in text:
        if ch in _CYR:
            out.append(_CYR[ch])
        elif ch in _LAT:
            out.append(_LAT[ch])
        elif ch in "'‘’ʻʼ`":
            continue
        else:
            out.append(ch)
    return re.sub(r'\s+', ' ', ''.join(out)).strip()


def fuzzy_match(query, *candidates):
    """Qidiruv söziga mos kelişini baholaydi (0 = mos emas)."""
    q = normalize_text(query)
    if not q:
        return 1
    best = 0
    for cand in candidates:
        c = normalize_text(cand)
        if not c:
            continue
        if q == c:
            best = max(best, 100)
        elif q in c:
            best = max(best, 80)
        else:
            words = [w for w in q.split() if len(w) >= 2]
            if words and all(w in c for w in words):
                best = max(best, 60)
            elif words and any(w in c for w in words if len(w) >= 3):
                best = max(best, 30)
    return best
