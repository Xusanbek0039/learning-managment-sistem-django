"""🎨 Market bezaklari katalogi (yagona manba).

Migratsiya (`0014_seed_deco_items`) va `sync_deco_catalog` buyrug'i shu ro'yxatni bazaga
(`DecoItem`) yozadi. Narxni admin keyin paneldan özgartirsa ham, yangi bezak qöşiş uçun
şu yerga yozib `python manage.py sync_deco_catalog` ni işga tuşiriş kifoya.

Har bir bezak: (key, slot, nomi, narx, params). `params` — körinişni tasvirlaydi;
CSS/JS ham market, ham sayt böylab aynan şu parametrlardan quriladi (coin/deco_assets.py).
"""
from datetime import datetime

SLOTS = ('frame', 'name', 'banner', 'badge', 'title', 'bgfx', 'anim', 'cursor', 'theme', 'chat', 'bundle')
MIN_PRICE, MAX_PRICE = 5000, 50000


def _fr(key, name, price, colors, glow, speed='4s', fx=None, top=None):
    return (key, 'frame', name, price, {'c': colors, 'g': glow, 'sp': speed, 'fx': fx, 'top': top})


def _nm(key, name, price, a, g=None):
    return (key, 'name', name, price, {'a': a, 'g': g})


def _bn(key, name, price, bg, a=None, fx=None, txt=None):
    return (key, 'banner', name, price, {'bg': bg, 'a': a, 'fx': fx, 'txt': txt})


def _bd(key, name, price, e, a):
    return (key, 'badge', name, price, {'e': e, 'a': a})


def _tt(key, name, price, t, bg, fg='#ffffff', bd=None, an=None, mono=False):
    return (key, 'title', name, price, {'t': t, 'bg': bg, 'fg': fg, 'bd': bd, 'an': an, 'mono': mono})


def _fx(n, chars, motion, colors, size=(8, 14), dur=(3, 6), **extra):
    return {'n': n, 'chars': list(chars), 'motion': motion, 'colors': list(colors),
            'size': list(size), 'dur': list(dur), **extra}


def _bg(key, name, price, fx):
    return (key, 'bgfx', name, price, fx)


def _an(key, name, price, a):
    return (key, 'anim', name, price, {'a': a})


def _cu(key, name, price, chars, mode, colors=None, size=(8, 14), glow=False):
    return (key, 'cursor', name, price, {'chars': list(chars), 'mode': mode, 'colors': colors,
                                         'size': list(size), 'glow': glow})


def _th(key, name, price, bg, s, a, a2, t, cls=None):
    return (key, 'theme', name, price, {'bg': bg, 's': s, 'a': a, 'a2': a2, 't': t, 'cls': cls})


def _ch(key, name, price, bg, fg='#ffffff', bd=None, an=None, font=None):
    return (key, 'chat', name, price, {'bg': bg, 'fg': fg, 'bd': bd, 'an': an, 'font': font})


def _bu(key, name, price, refs):
    return (key, 'bundle', name, price, {'refs': refs})


RAINBOW = 'linear-gradient(90deg,#ef4444,#f59e0b,#10b981,#3b82f6,#a855f7,#ef4444)'
GOLD_SHINE = 'linear-gradient(110deg,#b45309 35%,#fff7d6 50%,#b45309 65%)'
TWINKLE = dict(chars=['✦', '•', '✧'], motion='twinkle')

CATALOG = [
    # ── Avatar ramkalari (30) ──
    _fr('fr-silver', 'Kumush halqa', 5000, ['#e2e8f0', '#94a3b8', '#f8fafc'], '#cbd5e1', '6s'),
    _fr('fr-bronze', 'Bronza', 5000, ['#b45309', '#d97706', '#fcd34d'], '#d97706', '5s'),
    _fr('fr-ice', 'Muz kristali', 6000, ['#e0f2fe', '#7dd3fc', '#38bdf8'], '#7dd3fc', '5s', top='❄️'),
    _fr('fr-ruby', 'Yoqut', 6000, ['#be123c', '#f43f5e', '#fda4af'], '#f43f5e'),
    _fr('fr-emerald', 'Zumrad', 6000, ['#047857', '#10b981', '#6ee7b7'], '#10b981'),
    _fr('fr-sapphire', 'Sapfir', 7000, ['#1e3a8a', '#3b82f6', '#93c5fd'], '#3b82f6'),
    _fr('fr-amethyst', 'Ametist', 7000, ['#6b21a8', '#a855f7', '#d8b4fe'], '#a855f7'),
    _fr('fr-forest', "Yashil o'rmon", 7000, ['#14532d', '#22c55e', '#a3e635'], '#22c55e', '6s', top='🍃'),
    _fr('fr-ocean', "Okean to'lqini", 8000, ['#0ea5e9', '#1e3a8a', '#06b6d4'], '#0ea5e9', '3s', top='🫧'),
    _fr('fr-spring', 'Bahor', 8000, ['#86efac', '#f9a8d4', '#fde68a'], '#86efac', top='🌼'),
    _fr('fr-autumn', 'Kuz', 8000, ['#c2410c', '#f59e0b', '#7c2d12'], '#f59e0b', top='🍁'),
    _fr('fr-rose', 'Atirgul', 9000, ['#e11d48', '#fb7185', '#fecdd3'], '#fb7185', '3s', top='🌹'),
    _fr('fr-sakura', 'Sakura gullari', 10000, ['#fbcfe8', '#f472b6', '#ec4899'], '#f472b6', '5s', top='🌸'),
    _fr('fr-moon', 'Oy nuri', 11000, ['#e2e8f0', '#818cf8', '#1e1b4b'], '#a5b4fc', '5s', 'pulse', '🌙'),
    _fr('fr-sun', 'Quyosh', 11000, ['#fde047', '#f97316', '#facc15'], '#facc15', '3s', 'pulse', '☀️'),
    _fr('fr-electric', 'Elektr chaqmoq', 12000, ['#facc15', '#3b82f6', '#fde047'], '#facc15', '1.2s', 'flicker', '⚡'),
    _fr('fr-neon', 'Neon puls', 12000, ['#22d3ee', '#a855f7', '#22d3ee'], '#a855f7', '2.5s', 'pulse'),
    _fr('fr-pixel', 'Pixel', 13000, ['#22c55e', '#3b82f6', '#ef4444'], '#22c55e', '1s', 'flicker', '👾'),
    _fr('fr-rainbow', 'Kamalak', 14000, ['#ef4444', '#f59e0b', '#10b981'], '#a855f7', '2s', 'hue'),
    _fr('fr-holo', 'Gologramma', 15000, ['#f0abfc', '#93c5fd', '#86efac'], '#c4b5fd', '3s', 'hue'),
    _fr('fr-wind', 'Shamol', 16000, ['#cffafe', '#67e8f9', '#a5f3fc'], '#67e8f9', '2s', top='🌪️'),
    _fr('fr-lava', 'Oqayotgan lava', 18000, ['#ef4444', '#f97316', '#facc15'], '#f97316', '2s', 'pulse', '🌋'),
    _fr('fr-matrix', 'Matrix kod', 20000, ['#22c55e', '#052e16', '#4ade80'], '#22c55e', '1.5s', 'flicker', '💾'),
    _fr('fr-platinum', 'Platina', 22000, ['#f8fafc', '#cbd5e1', '#e0e7ff'], '#e0e7ff', '3s', 'sparkle'),
    _fr('fr-orbit', 'Kosmik orbita', 25000, ['#6366f1', '#c4b5fd', '#1e1b4b'], '#6366f1', '5s', 'pulse', '🪐'),
    _fr('fr-blackhole', 'Qora tuynuk', 30000, ['#000000', '#7c3aed', '#db2777'], '#7c3aed', '1.6s', 'suck'),
    _fr('fr-phoenix', 'Feniks qanotlari', 35000, ['#f97316', '#facc15', '#ef4444'], '#f97316', '1.8s', 'pulse', '🔥'),
    _fr('fr-unicorn', 'Yagona shox', 38000, ['#f0abfc', '#a5f3fc', '#fde68a'], '#f0abfc', '2s', 'hue', '🦄'),
    _fr('fr-dragon', 'Ajdar', 40000, ['#065f46', '#facc15', '#10b981'], '#10b981', '3s', 'pulse', '🐉'),
    _fr('fr-crown', 'Olmos toj', 50000, ['#e0f2fe', '#a5f3fc', '#c4b5fd'], '#a5f3fc', '2.5s', 'sparkle', '👑'),

    # ── Ism effektlari (25) ──
    _nm('nm-silver', 'Kumush', 5000, 'shift', 'linear-gradient(90deg,#94a3b8,#f8fafc,#94a3b8)'),
    _nm('nm-bronze', 'Bronza', 5000, 'plain', 'linear-gradient(90deg,#b45309,#fbbf24)'),
    _nm('nm-lavender', 'Lavanda', 5000, 'plain', 'linear-gradient(90deg,#a78bfa,#f0abfc)'),
    _nm('nm-peach', 'Shaftoli', 5000, 'plain', 'linear-gradient(90deg,#fb923c,#fda4af)'),
    _nm('nm-ruby', 'Yoqut', 6000, 'plain', 'linear-gradient(90deg,#be123c,#fb7185)'),
    _nm('nm-emerald', 'Zumrad', 6000, 'plain', 'linear-gradient(90deg,#059669,#6ee7b7)'),
    _nm('nm-sapphire', 'Sapfir', 6000, 'plain', 'linear-gradient(90deg,#1d4ed8,#7dd3fc)'),
    _nm('nm-amethyst', 'Ametist', 7000, 'shift', 'linear-gradient(90deg,#7e22ce,#e879f9,#7e22ce)'),
    _nm('nm-sunset', 'Quyosh botishi', 7000, 'shift', 'linear-gradient(90deg,#f97316,#ec4899,#8b5cf6,#f97316)'),
    _nm('nm-ocean', 'Okean', 7000, 'shift', 'linear-gradient(90deg,#0ea5e9,#22d3ee,#3b82f6,#0ea5e9)'),
    _nm('nm-candy', 'Konfet', 8000, 'shift', 'linear-gradient(90deg,#f472b6,#a78bfa,#60a5fa,#f472b6)'),
    _nm('nm-fire', 'Olovli ism', 8000, 'fire', 'linear-gradient(0deg,#ef4444,#f97316,#facc15,#f97316)'),
    _nm('nm-ice', 'Muzlagan ism', 8000, 'ice', 'linear-gradient(90deg,#e0f2fe,#38bdf8,#e0f2fe)'),
    _nm('nm-moon', 'Oy nuri', 9000, 'shine', 'linear-gradient(110deg,#64748b 35%,#f1f5f9 50%,#64748b 65%)'),
    _nm('nm-neon', 'Neon miltillash', 10000, 'neon'),
    _nm('nm-shine', 'Yaltiroq nur', 12000, 'shine', GOLD_SHINE),
    _nm('nm-pixel', 'Pixel', 13000, 'pixel'),
    _nm('nm-lava', 'Lava', 14000, 'fire', 'linear-gradient(0deg,#7f1d1d,#ef4444,#f97316,#facc15)'),
    _nm('nm-glitch', 'Glitch', 15000, 'glitch'),
    _nm('nm-matrix', 'Matrix', 18000, 'matrix'),
    _nm('nm-rainbow', 'Kamalak oqimi', 20000, 'shift', RAINBOW),
    _nm('nm-wave', "Harflar to'lqini", 22000, 'wave', RAINBOW),
    _nm('nm-holo', 'Gologramma', 25000, 'holo', 'linear-gradient(90deg,#f0abfc,#93c5fd,#86efac,#fde68a,#f0abfc)'),
    _nm('nm-galaxy', 'Galaktika', 30000, 'glow', 'linear-gradient(90deg,#c4b5fd,#f0abfc,#67e8f9,#c4b5fd)'),
    _nm('nm-legend', 'Afsonaviy oltin', 40000, 'legend',
        'linear-gradient(110deg,#b45309 30%,#fff7d6 48%,#f59e0b 58%,#b45309 75%)'),

    # ── Profil bannerlari (25) ──
    _bn('bn-dawn', 'Tong', 5000, 'linear-gradient(135deg,#fde68a,#fca5a5,#c4b5fd)'),
    _bn('bn-mint', 'Yalpiz', 5000, 'linear-gradient(135deg,#a7f3d0,#5eead4,#93c5fd)'),
    _bn('bn-peach', 'Shaftoli', 5000, 'linear-gradient(135deg,#fed7aa,#fecdd3,#fbcfe8)'),
    _bn('bn-violet', 'Binafsha tun', 6000, 'linear-gradient(135deg,#1e1b4b,#581c87,#312e81,#1e1b4b)', 'shift'),
    _bn('bn-desert', "Cho'l", 6000, 'linear-gradient(180deg,#fde68a,#f59e0b 60%,#b45309)'),
    _bn('bn-mountain', "Tog'lar", 7000, 'linear-gradient(180deg,#93c5fd,#e0e7ff)', 'mountain'),
    _bn('bn-rainbow', 'Kamalak', 7000, 'linear-gradient(90deg,#fca5a5,#fde68a,#86efac,#93c5fd,#c4b5fd,#fca5a5)', 'shift'),
    _bn('bn-autumn', "Kuzgi o'rmon", 8000, 'linear-gradient(180deg,#fde68a,#c2410c)', None,
        _fx(10, ['🍂', '🍁'], 'fall', ['#fff'], (10, 16), (4, 8))),
    _bn('bn-ocean', "Okean to'lqinlari", 9000, 'linear-gradient(180deg,#38bdf8,#1e3a8a)', 'waves',
        _fx(8, ['◯'], 'rise', ['rgba(255,255,255,.75)'], (6, 12), (3, 6))),
    _bn('bn-sunset', 'Quyosh botishi', 9000, 'linear-gradient(180deg,#7c3aed,#ec4899 50%,#f97316,#7c3aed)', 'shift'),
    _bn('bn-winter', 'Qishki tun', 10000, 'linear-gradient(180deg,#0f172a,#1e3a8a)', None,
        _fx(18, ['❄', '•', '❅'], 'fall', ['#fff', '#e0f2fe'], (6, 12), (4, 8))),
    _bn('bn-deepsea', 'Okean tubi', 11000, 'linear-gradient(180deg,#0e7490,#082f49)', None,
        _fx(6, ['🐟', '🐠'], 'drift', ['#fff'], (14, 20), (7, 12))),
    _bn('bn-stars', 'Yulduzli osmon', 12000, 'radial-gradient(ellipse at 50% 130%,#1e3a8a,#0b1026 70%)', None,
        _fx(28, TWINKLE['chars'], 'twinkle', ['#fff', '#fde68a', '#bfdbfe'], (5, 11), (1.5, 3.5))),
    _bn('bn-bamboo', 'Bambuk', 12000, 'linear-gradient(90deg,#14532d,#16a34a,#14532d)', None,
        _fx(10, ['🍃'], 'fall', ['#fff'], (10, 15), (4, 8))),
    _bn('bn-storm', 'Momaqaldiroq', 14000, 'linear-gradient(180deg,#1e293b,#475569)', 'storm',
        _fx(24, ['│'], 'fall', ['rgba(191,219,254,.7)'], (8, 14), (.7, 1.4), norot=True)),
    _bn('bn-aurora', "Shimoliy yog'du", 15000, '#04121f', 'aurora',
        _fx(14, ['•'], 'twinkle', ['#fff'], (3, 6), (2, 4))),
    _bn('bn-pixel', 'Pixel dunyo', 16000, '#1e1b4b', None,
        _fx(26, ['▪'], 'fall', ['#22c55e', '#3b82f6', '#ef4444', '#facc15', '#a855f7'], (6, 10), (2, 4), norot=True)),
    _bn('bn-sakura', 'Sakura yaproqlari', 18000, 'linear-gradient(180deg,#fdf2f8,#fbcfe8)', None,
        _fx(14, ['🌸', '🌸', '❀'], 'fall', ['#f472b6'], (10, 16), (4, 8))),
    _bn('bn-city', 'Neon shahar', 20000, 'linear-gradient(180deg,#0f172a,#4c1d95 70%,#db2777)', 'city',
        _fx(22, ['▪'], 'twinkle', ['#facc15', '#f0abfc', '#67e8f9'], (4, 6), (1, 3), top=[58, 95])),
    _bn('bn-polar', 'Shimoliy qutb', 22000, 'linear-gradient(180deg,#082f49,#0c4a6e)', 'aurora',
        _fx(16, ['❄', '•'], 'fall', ['#fff'], (5, 10), (4, 8))),
    _bn('bn-matrix', "Matrix yomg'iri", 25000, '#020604', None,
        _fx(28, list('01アイウエオカキクケコ'), 'fall', ['#22c55e', '#4ade80', '#86efac'], (9, 14), (1.5, 3.5),
            mono=True, norot=True)),
    _bn('bn-volcano', 'Vulqon', 28000, 'linear-gradient(180deg,#1c1917,#431407 60%,#7c2d12)', 'volcano',
        _fx(22, ['•'], 'rise', ['#f97316', '#facc15', '#ef4444'], (4, 9), (1.5, 3))),
    _bn('bn-desertstars', 'Sahro yulduzlari', 30000, 'linear-gradient(180deg,#0b1026 55%,#78350f)', None,
        _fx(24, TWINKLE['chars'], 'twinkle', ['#fff', '#fde68a'], (4, 9), (1.5, 3.5), top=[3, 55])),
    _bn('bn-nebula', 'Kosmik tumanlik', 35000,
        'radial-gradient(circle at 20% 30%,rgba(236,72,153,.6),transparent 45%),'
        'radial-gradient(circle at 75% 60%,rgba(59,130,246,.6),transparent 50%),'
        'radial-gradient(circle at 50% 95%,rgba(168,85,247,.55),transparent 50%),#0b0620', 'nebula',
        _fx(26, ['✦', '•'], 'twinkle', ['#fff', '#fbcfe8', '#bfdbfe'], (4, 9), (1.5, 3.5))),
    _bn('bn-galaxy', 'Aylanuvchi galaktika', 45000, '#05030f', 'galaxy',
        _fx(30, ['✦', '•'], 'twinkle', ['#fff', '#c4b5fd'], (3, 8), (1.5, 3.5))),

    # ── Nishonlar (30) ──
    _bd('bd-star', 'Yulduz', 5000, '⭐', 'spin'), _bd('bd-bolt', 'Chaqmoq', 5000, '⚡', 'flick'),
    _bd('bd-clover', 'Omad', 5000, '🍀', 'bob'), _bd('bd-coffee', 'Kofe sevar', 5000, '☕', 'bob'),
    _bd('bd-target', 'Mergan', 6000, '🎯', 'pulse'), _bd('bd-books', 'Bilimdon', 6000, '📚', 'bob'),
    _bd('bd-music', 'Musiqachi', 6000, '🎵', 'wiggle'), _bd('bd-art', 'Rassom', 6000, '🎨', 'tilt'),
    _bd('bd-ball', 'Sportchi', 7000, '⚽', 'spin'), _bd('bd-gamer', "O'yinchi", 7000, '🎮', 'wiggle'),
    _bd('bd-cat', 'Mushuk', 7000, '🐱', 'tilt'), _bd('bd-panda', 'Panda', 7000, '🐼', 'bob'),
    _bd('bd-coder', 'Dasturchi', 8000, '💻', 'bob'), _bd('bd-fox', 'Tulki', 8000, '🦊', 'tilt'),
    _bd('bd-brain', 'Aqlli', 9000, '🧠', 'pulse'), _bd('bd-lab', 'Olim', 9000, '🧪', 'wiggle'),
    _bd('bd-robot', 'Robot', 10000, '🤖', 'bob'), _bd('bd-rocket', 'Raketa', 10000, '🚀', 'launch'),
    _bd('bd-retro', 'Retro', 11000, '👾', 'flick'), _bd('bd-fire', 'Olov', 12000, '🔥', 'flame'),
    _bd('bd-rainbow', 'Kamalak', 12000, '🌈', 'bob'), _bd('bd-grad', 'Bitiruvchi', 14000, '🎓', 'bob'),
    _bd('bd-owl', 'Donishmand', 15000, '🦉', 'tilt'), _bd('bd-shield', 'Himoyachi', 16000, '🛡️', 'glow'),
    _bd('bd-lion', 'Sher', 18000, '🦁', 'glow'), _bd('bd-trophy', 'Chempion', 22000, '🏆', 'glow'),
    _bd('bd-king', 'Shoh', 25000, '👑', 'glow'), _bd('bd-unicorn', 'Yagona shox', 30000, '🦄', 'spin3d'),
    _bd('bd-diamond', 'Olmos', 35000, '💎', 'spin3d'), _bd('bd-dragon', 'Ajdar', 50000, '🐉', 'dragon'),

    # ── Unvonlar (25) ──
    _tt('tt-seeker', 'Izlanuvchi', 5000, 'Izlanuvchi', '#334155', '#e2e8f0'),
    _tt('tt-young', 'Yosh dasturchi', 5000, '🌱 Yosh dasturchi', '#0f766e', '#ccfbf1'),
    _tt('tt-reader', 'Kitobxon', 5000, '📖 Kitobxon', '#78350f', '#fde68a'),
    _tt('tt-early', 'Erta turuvchi', 6000, '🌅 Erta turuvchi', '#f59e0b', '#1c1917'),
    _tt('tt-night', 'Tun qushi', 6000, '🌙 Tun qushi', '#1e1b4b', '#c7d2fe'),
    _tt('tt-coder', 'Kod ustasi', 8000, '</> Kod ustasi', '#1e3a8a', '#bfdbfe', mono=True),
    _tt('tt-bughunter', 'Bug ovchisi', 8000, '🐞 Bug ovchisi', '#14532d', '#bbf7d0'),
    _tt('tt-math', 'Matematik', 8000, '∑ Matematik', '#312e81', '#e0e7ff'),
    _tt('tt-designer', 'Dizayner', 9000, '🎨 Dizayner', 'linear-gradient(90deg,#ec4899,#8b5cf6)'),
    _tt('tt-fast', 'Tezkor', 10000, '⚡ Tezkor', 'linear-gradient(90deg,#f97316,#facc15,#f97316)', '#1c1917', an='shift'),
    _tt('tt-front', 'Frontend ustasi', 11000, '🖼️ Frontend ustasi', 'linear-gradient(90deg,#0ea5e9,#6366f1)'),
    _tt('tt-back', 'Backend ustasi', 11000, '⚙️ Backend ustasi', 'linear-gradient(90deg,#059669,#0f766e)'),
    _tt('tt-python', 'Python ustasi', 12000, '🐍 Python ustasi', 'linear-gradient(90deg,#1d4ed8,#ca8a04)'),
    _tt('tt-js', 'JavaScript ninjasi', 12000, '🥷 JS ninjasi', '#facc15', '#111827'),
    _tt('tt-explorer', 'Kashfiyotchi', 13000, '🧭 Kashfiyotchi', 'linear-gradient(90deg,#0d9488,#22c55e)'),
    _tt('tt-creative', 'Ijodkor', 14000, '✨ Ijodkor', 'linear-gradient(90deg,#f43f5e,#f59e0b,#f43f5e)', an='shift'),
    _tt('tt-logic', 'Mantiq ustasi', 15000, '🧩 Mantiq ustasi', 'linear-gradient(90deg,#7c3aed,#c026d3)'),
    _tt('tt-algo', 'Algoritm qiroli', 15000, '👑 Algoritm qiroli', 'linear-gradient(90deg,#b45309,#facc15,#b45309)',
        '#1c1917', an='shift'),
    _tt('tt-debug', 'Debug qiroli', 16000, '🛠 Debug qiroli', '#0f172a', '#4ade80', '#22c55e', 'glow', True),
    _tt('tt-mentor', 'Mentor', 18000, '🤝 Mentor', 'linear-gradient(110deg,#0891b2 35%,#a5f3fc 50%,#7c3aed 65%)', an='shine'),
    _tt('tt-chess', 'Shaxmat dahosi', 20000, '♛ Shaxmat dahosi', '#0f172a', '#f8fafc', '#64748b'),
    _tt('tt-winner', "Musobaqa g'olibi", 22000, "🏆 Musobaqa g'olibi", GOLD_SHINE.replace('#fff7d6', '#fde68a'),
        '#1c1917', an='shine'),
    _tt('tt-star', 'Akademiya yulduzi', 25000, '★ Akademiya yulduzi',
        'linear-gradient(110deg,#1d4ed8 35%,#93c5fd 50%,#1d4ed8 65%)', an='shine'),
    _tt('tt-gm', 'Grossmeyster', 30000, '♚ Grossmeyster', '#1c1917', '#fde68a', '#f59e0b', 'glow'),
    _tt('tt-legend', 'Afsona', 50000, '✦ Afsona ✦', RAINBOW, an='rainbow'),

    # ── Profil fon effektlari (18) ──
    _bg('fx-snow', 'Qor', 5000, _fx(16, ['❄', '•', '❅'], 'fall', ['#fff', '#e0f2fe'], (7, 14), (4, 8))),
    _bg('fx-rain', "Yomg'ir", 5000, _fx(22, ['│'], 'fall', ['rgba(147,197,253,.8)'], (8, 14), (.8, 1.6), norot=True)),
    _bg('fx-bubbles', 'Pufakchalar', 6000, _fx(12, ['◯'], 'rise', ['#7dd3fc', '#bae6fd'], (8, 18), (3, 6))),
    _bg('fx-leaves', 'Barglar', 7000, _fx(10, ['🍂', '🍁', '🍃'], 'fall', ['#fff'], (12, 18), (4, 8))),
    _bg('fx-notes', 'Musiqa notalari', 7000, _fx(12, ['♪', '♫', '♬'], 'rise', ['#c084fc', '#f472b6', '#60a5fa'], (10, 16), (3, 6))),
    _bg('fx-hearts', 'Yurakchalar', 8000, _fx(10, ['💖', '💗', '❤️'], 'rise', ['#fff'], (10, 16), (3, 6))),
    _bg('fx-confetti', 'Konfetti', 9000, _fx(24, ['■', '▲', '●', '◆'], 'fall',
                                                ['#ef4444', '#f59e0b', '#10b981', '#3b82f6', '#a855f7', '#ec4899'], (6, 10), (2.5, 5))),
    _bg('fx-coins', 'Oltin tangalar', 10000, _fx(10, ['🪙'], 'fall', ['#fff'], (12, 18), (3, 6))),
    _bg('fx-twinkle', 'Miltillovchi yulduzlar', 10000, _fx(24, ['✦', '✧'], 'twinkle', ['#fde68a', '#fff'], (6, 12), (1.2, 3))),
    _bg('fx-stars', "Yulduz yog'ishi", 12000, _fx(12, ['⭐', '✨', '✦'], 'fall', ['#fde68a', '#facc15'], (8, 14), (3, 6))),
    _bg('fx-fish', 'Baliqlar', 13000, _fx(6, ['🐟', '🐠'], 'drift', ['#fff'], (14, 20), (7, 12))),
    _bg('fx-butterflies', 'Kapalaklar', 15000, _fx(6, ['🦋'], 'drift', ['#fff'], (14, 20), (6, 10))),
    _bg('fx-pixels', "Pixel yomg'ir", 16000, _fx(24, ['▪'], 'fall', ['#22c55e', '#3b82f6', '#ef4444', '#facc15'],
                                                 (6, 10), (2, 4), norot=True)),
    _bg('fx-diamonds', 'Olmoslar', 17000, _fx(8, ['💎'], 'fall', ['#fff'], (10, 16), (4, 7))),
    _bg('fx-sparks', 'Olovli uchqunlar', 18000, _fx(24, ['•'], 'rise', ['#f97316', '#facc15', '#ef4444'], (4, 8), (1.5, 3))),
    _bg('fx-sakura', 'Sakura', 20000, _fx(14, ['🌸', '❀'], 'fall', ['#f9a8d4'], (10, 16), (4, 8))),
    _bg('fx-rockets', 'Raketalar', 22000, _fx(6, ['🚀'], 'rise', ['#fff'], (14, 20), (3, 6))),
    _bg('fx-meteors', "Meteor yomg'iri", 30000, {'n': 7, 'motion': 'meteor', 'dur': [2, 4]}),

    # ── Avatar animatsiyalari (12) ──
    _an('an-pulse', 'Puls', 5000, 'pulse'), _an('an-bounce', 'Sakrash', 6000, 'bounce'),
    _an('an-shake', 'Tebranish', 6000, 'shake'), _an('an-blink', "Yonib-o'chish", 7000, 'blink'),
    _an('an-shadow', 'Aylanuvchi soya', 8000, 'shadow'), _an('an-jelly', 'Jele', 9000, 'jelly'),
    _an('an-spin', 'Sekin aylanish', 10000, 'spin'), _an('an-flip', '3D aylanish', 12000, 'flip'),
    _an('an-glitch', 'Raqamli glitch', 15000, 'glitch'), _an('an-heart', 'Yurak urishi', 16000, 'heart'),
    _an('an-portal', 'Portal', 25000, 'portal'), _an('an-float', 'Kosmosda suzish', 30000, 'float'),

    # ── Sichqoncha izlari (14) ──
    _cu('cu-dots', 'Nuqtalar', 5000, ['•'], 'fade', ['#94a3b8', '#cbd5e1'], (8, 12)),
    _cu('cu-hearts', 'Yurakchalar', 5000, ['❤'], 'rise', ['#f472b6', '#fb7185'], (8, 13)),
    _cu('cu-snow', 'Qor', 6000, ['❄', '❅'], 'fall', ['#e0f2fe', '#ffffff'], (8, 13)),
    _cu('cu-stars', 'Yulduzchalar', 6000, ['✦', '✧'], 'fade', ['#fde68a', '#facc15'], (9, 14), True),
    _cu('cu-bubbles', 'Pufakchalar', 7000, ['◯'], 'rise', ['#7dd3fc', '#bae6fd'], (8, 14)),
    _cu('cu-leaves', 'Barglar', 7000, ['🍃', '🍂'], 'fall', None, (10, 14)),
    _cu('cu-notes', 'Notalar', 8000, ['♪', '♫'], 'rise', ['#c084fc', '#f472b6'], (10, 15)),
    _cu('cu-coins', 'Tangalar', 9000, ['🪙'], 'fall', None, (10, 14)),
    _cu('cu-rainbow', 'Kamalak', 10000, ['●'], 'rainbow', None, (8, 12), True),
    _cu('cu-pixel', 'Pixel', 11000, ['▪'], 'rainbow', None, (8, 12)),
    _cu('cu-fire', 'Olov', 12000, ['●'], 'rise', ['#f97316', '#ef4444', '#facc15'], (6, 12), True),
    _cu('cu-electric', 'Elektr', 15000, ['⚡', '✦'], 'jitter', ['#facc15', '#93c5fd'], (9, 14), True),
    _cu('cu-magic', 'Sehrli chang', 18000, ['✧', '·', '✦'], 'fall', ['#c084fc', '#f0abfc', '#ffffff'], (8, 14), True),
    _cu('cu-comet', 'Kometa', 22000, ['●'], 'comet', ['#ffffff', '#e0f2fe'], (10, 16), True),

    # ── Sayt mavzulari (12) ──
    _th('th-ocean', "Okean ko'k", 10000, '#e0f2fe', '#ffffff', '#0284c7', '#06b6d4', '#0c4a6e'),
    _th('th-forest', "O'rmon yashil", 12000, '#ecfdf5', '#ffffff', '#059669', '#84cc16', '#064e3b'),
    _th('th-sakura', 'Sakura pushti', 12000, '#fdf2f8', '#ffffff', '#db2777', '#f472b6', '#831843'),
    _th('th-lavender', 'Lavanda', 12000, '#f5f3ff', '#ffffff', '#7c3aed', '#c4b5fd', '#4c1d95'),
    _th('th-sun', 'Quyosh sariq', 12000, '#fefce8', '#ffffff', '#ca8a04', '#facc15', '#713f12'),
    _th('th-ruby', 'Qizil yoqut', 14000, '#fff1f2', '#ffffff', '#be123c', '#fb7185', '#881337'),
    _th('th-teal', 'Firuza', 14000, '#f0fdfa', '#ffffff', '#0d9488', '#2dd4bf', '#134e4a'),
    _th('th-silver', 'Kumush', 15000, '#f1f5f9', '#ffffff', '#475569', '#94a3b8', '#0f172a'),
    _th('th-night', 'Tungi binafsha', 15000, '#1e1b4b', '#312e81', '#a78bfa', '#f0abfc', '#e0e7ff'),
    _th('th-choco', 'Shokolad', 16000, '#fef3c7', '#ffffff', '#92400e', '#d97706', '#451a03'),
    _th('th-cyber', 'Cyberpunk', 20000, '#09090b', '#18181b', '#f0abfc', '#22d3ee', '#fef08a', 'cyber'),
    _th('th-gold', 'Oltin hashamat', 35000, '#1c1917', '#292524', '#f59e0b', '#fde68a', '#fde68a', 'gold'),

    # ── Chat xabar uslublari (12) ──
    _ch('ch-paper', "Qog'oz", 6000, '#fef9c3 repeating-linear-gradient(transparent 0 15px,#e7e5e4 15px 16px)',
        '#44403c', font='serif'),
    _ch('ch-mint', 'Yalpiz', 6000, 'linear-gradient(135deg,#34d399,#06b6d4)'),
    _ch('ch-grad', 'Gradient', 7000, 'linear-gradient(135deg,#7c3aed,#ec4899)'),
    _ch('ch-cloud', 'Pushti bulut', 7000, 'linear-gradient(135deg,#fbcfe8,#e9d5ff)', '#581c87'),
    _ch('ch-glass', 'Shisha', 9000, 'rgba(255,255,255,.16)', '#ffffff', 'rgba(255,255,255,.4)', 'glass'),
    _ch('ch-terminal', 'Terminal', 10000, '#0b0f0b', '#4ade80', '#14532d', font='mono'),
    _ch('ch-ice', 'Muz', 11000, 'linear-gradient(135deg,#e0f2fe,#bae6fd)', '#0c4a6e', '#7dd3fc'),
    _ch('ch-neon', 'Neon', 12000, '#0b1020', '#a5f3fc', '#22d3ee', 'neon'),
    _ch('ch-rainbow', 'Kamalak', 14000, RAINBOW, an='shift'),
    _ch('ch-lava', 'Lava', 16000, 'linear-gradient(135deg,#7f1d1d,#ef4444,#f97316,#7f1d1d)', an='shift'),
    _ch('ch-cosmos', 'Kosmik', 18000,
        'radial-gradient(circle at 20% 30%,#fff 0 1px,transparent 2px),radial-gradient(circle at 70% 60%,#fff 0 1px,transparent 2px),'
        'radial-gradient(circle at 45% 80%,#c4b5fd 0 1px,transparent 2px),radial-gradient(circle at 90% 25%,#fde68a 0 1px,transparent 2px),'
        'radial-gradient(circle at 85% 20%,#7c3aed,transparent 65%),#0b1026'),
    _ch('ch-gold', 'Oltin', 30000, 'linear-gradient(110deg,#b45309 30%,#fde68a 50%,#b45309 70%)', '#1c1917', an='shine'),

    # ── To'plamlar (10) — alohida olgandan 20–33% arzon ──
    _bu('bu-winter', "Qish to'plami", 30000, ['fr-ice', 'nm-ice', 'bn-winter', 'fx-snow', 'bd-star', 'cu-snow']),
    _bu('bu-spring', "Bahor to'plami", 30000, ['fr-spring', 'nm-candy', 'bn-dawn', 'fx-butterflies', 'bd-clover']),
    _bu('bu-animals', "Hayvonlar to'plami", 30000, ['bd-cat', 'bd-panda', 'bd-fox', 'bd-lion']),
    _bu('bu-ocean', "Okean to'plami", 35000, ['fr-ocean', 'nm-ocean', 'bn-deepsea', 'fx-fish', 'ch-mint']),
    _bu('bu-fire', "Olov to'plami", 40000, ['fr-lava', 'nm-fire', 'bd-fire', 'cu-fire']),
    _bu('bu-retro', "Retro pixel to'plami", 40000, ['fr-pixel', 'nm-pixel', 'bn-pixel', 'bd-retro']),
    _bu('bu-sakura', "Sakura to'plami", 45000, ['fr-sakura', 'bn-sakura', 'fx-sakura', 'th-sakura', 'nm-lavender']),
    _bu('bu-space', "Kosmos to'plami", 45000, ['fr-orbit', 'bd-rocket', 'ch-cosmos', 'fx-twinkle']),
    _bu('bu-matrix', "Matrix to'plami", 45000, ['fr-matrix', 'nm-matrix', 'ch-terminal', 'bd-coder']),
    _bu('bu-legend', "Afsonaviy to'plam", 50000, ['fr-phoenix', 'nm-legend']),
]

# ── Cheklangan nashr: faqat `stock` dona, keyin abadiy yopiladi ──
LIMITED = [
    (*_fr('lt-winter26', '“Qish 2026” ramkasi', 30000, ['#ffffff', '#ef4444', '#22c55e'], '#93c5fd', '3s', 'sparkle', '🎄'),
     {'stock': 100}),
    (*_bn('lt-newyear27', '“Yangi yil 2027” banneri', 25000, 'linear-gradient(180deg,#020617,#1e1b4b)', None,
          _fx(20, ['✸', '✦', '✺'], 'twinkle', ['#f87171', '#facc15', '#4ade80', '#60a5fa', '#f472b6'], (8, 16), (1, 2.5)),
          '2027'), {'stock': 100}),
    (*_bd('lt-navruz27', '“Navro‘z 2027” nishoni', 30000, '🌷', 'bloom'),
     {'stock': 100, 'available_from': datetime(2027, 3, 21)}),
    (*_tt('lt-grad27', '“Bitiruvchi 2027” unvoni', 40000, '🎓 Bitiruvchi 2027', GOLD_SHINE.replace('#fff7d6', '#fde68a'),
          '#1c1917', '#f59e0b', 'shine'), {'stock': 100}),
    (*_fr('lt-astro', '“Kosmonavt” ramkasi', 45000, ['#1e1b4b', '#38bdf8', '#e0e7ff'], '#38bdf8', '2s', 'sparkle', '🧑‍🚀'),
     {'stock': 30}),
    (*_bd('lt-first50', '“Birinchi 50” nishoni', 50000, '🏅', 'glow'), {'stock': 50}),
]


def iter_catalog():
    """(key, slot, name, price, params, extra) — bazaga yoziş tartibida."""
    for row in CATALOG:
        yield (*row, {})
    for row in LIMITED:
        yield row
