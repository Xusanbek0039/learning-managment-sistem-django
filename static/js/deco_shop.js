/* 🎨 Bezaklar dökoni (coin/templates/coin/market/_deco_shop.html).
   Namunalar saytdagi aynan şu klasslar bilan çiziladi (market_deco.css + /market/deco-assets.css) —
   marketda nima körsangiz, profilda ham şu çiqadi. API: /api/v1/coin/decos/ */
(function () {
    'use strict';
    var root = document.getElementById('bezaklar');
    if (!root) return;
    var API = '/api/v1/coin/decos/';
    var FX = null; // market_deco.js (window.MKFX) start() da olinadi — skriptlar tartibi kafolatlanmagan
    var REDUCED = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
    var PAGE = 36;

    var SLOTS = [
        ['frame', 'Ramkalar', 'Ramka', 'bi-circle'],
        ['name', 'Ism effektlari', 'Ism effekti', 'bi-fonts'],
        ['banner', 'Bannerlar', 'Banner', 'bi-image'],
        ['badge', 'Nishonlar', 'Nishon', 'bi-patch-check'],
        ['title', 'Unvonlar', 'Unvon', 'bi-award'],
        ['anim', 'Avatar animatsiyasi', 'Avatar animatsiyasi', 'bi-magic'],
        ['bgfx', 'Fon effektlari', 'Fon effekti', 'bi-snow'],
        ['cursor', 'Kursor izlari', 'Kursor izi', 'bi-cursor'],
        ['theme', 'Sayt mavzulari', 'Sayt mavzusi', 'bi-palette'],
        ['chat', 'Chat uslublari', 'Chat uslubi', 'bi-chat-heart'],
        ['bundle', 'Töplamlar', 'Töplam', 'bi-box2-heart'],
    ];
    var SLOT_ONE = {}; SLOTS.forEach(function (s) { SLOT_ONE[s[0]] = s[2]; });
    var RAR = { 1: 'Oddiy', 2: 'Noyob', 3: 'Epik', 4: 'Afsonaviy' };

    var me = {
        name: root.dataset.name || 'Siz', initials: root.dataset.initials || '?',
        photo: root.dataset.photo || '', profile: root.dataset.profile || '/profile/',
    };
    var S = {
        items: [], byKey: {}, owned: {}, equipped: {}, balance: 0, premium: false, top: [], recent: [], stats: {},
        tab: 'all', q: '', rar: 0, sort: 'pop', afford: false, shown: PAGE, tryon: {},
    };

    // ── Yordamçilar ──
    function $(id) { return document.getElementById(id); }
    function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
    function cls(s) { return String(s || '').replace(/[^\w\s-]/g, ''); }
    function num(n) { return Math.round(n || 0).toLocaleString('en-US').replace(/,/g, ' '); }
    function csrf() { var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/); return m ? decodeURIComponent(m[1]) : ''; }
    function api(url, method) {
        return fetch(url, {
            method: method || 'GET', credentials: 'same-origin',
            headers: method === 'POST' ? { 'X-CSRFToken': csrf(), 'Content-Type': 'application/json' } : {},
        }).then(function (r) { return r.json().catch(function () { return {}; }).then(function (d) { d._ok = r.ok; return d; }); });
    }
    function ago(iso) {
        var s = Math.max(1, (Date.now() - new Date(iso).getTime()) / 1000);
        if (s < 60) return 'hozirgina';
        if (s < 3600) return Math.floor(s / 60) + ' daqiqa oldin';
        if (s < 86400) return Math.floor(s / 3600) + ' soat oldin';
        return Math.floor(s / 86400) + ' kun oldin';
    }
    function dateUz(iso) { var d = new Date(iso); return ('0' + d.getDate()).slice(-2) + '.' + ('0' + (d.getMonth() + 1)).slice(-2) + '.' + d.getFullYear(); }
    function isOwned(it) {
        if (it.slot === 'bundle') return (it.parts || []).every(function (k) { return S.owned[k]; });
        return !!S.owned[it.key];
    }
    function isEquipped(it) { return S.equipped[it.slot] === it.key; }
    function soldOut(it) { return it.left === 0; }
    function cost(it) { return isOwned(it) ? 0 : it.final_price; }

    var toastT;
    function toast(html, err) {
        var t = $('dsToast');
        t.innerHTML = html; t.className = 'dz-toast on' + (err ? ' err' : '');
        clearTimeout(toastT); toastT = setTimeout(function () { t.className = 'dz-toast' + (err ? ' err' : ''); }, 4200);
    }
    function setBalance(v) {
        S.balance = v;
        document.querySelectorAll('[id="mkBalanceValue"]').forEach(function (el) { el.textContent = num(v); });
        var ct = $('ct-balance'); if (ct) { ct.dataset.value = v; ct.textContent = num(v); }
    }

    // ── Namunalar ──
    function avatar(extra) {
        return '<div class="dz-av ' + cls(extra) + '">' + (me.photo ? '<img src="' + esc(me.photo) + '" alt="">' : esc(me.initials)) + '</div>';
    }
    function badgeHtml(it) { var p = it.params || {}; return '<span class="mk-bd mk-bda-' + cls(p.a || 'bob') + '">' + esc(p.e) + '</span>'; }
    function titleHtml(it) { return '<span class="' + cls(it.cls) + '">' + esc((it.params || {}).t || it.name) + '</span>'; }

    function preview(it) {
        var p = it.params || {}, c = 'dz-pv mk-dark', inner = '', attrs = '';
        switch (it.slot) {
            case 'frame': inner = avatar(it.cls + ' mk-av-lg'); break;
            case 'anim': inner = avatar(it.cls + ' plain'); break;
            case 'name': inner = '<div class="dz-pv-name"><span class="' + cls(it.cls) + '">' + esc(me.name) + '</span></div>'; break;
            case 'banner': c += ' ' + cls(it.cls); inner = avatar(''); break;
            case 'badge': inner = '<div class="dz-pv-badge">' + badgeHtml(it) + '</div>'; break;
            case 'title': inner = titleHtml(it); break;
            case 'bgfx': attrs = ' data-bgfx="' + esc(it.key) + '"'; inner = avatar('plain'); break;
            case 'cursor':
                attrs = ' data-cur="' + esc(it.key) + '"';
                inner = '<div class="dz-pv-cur"><b>' + esc((p.chars || []).slice(0, 3).join('')) + '</b>Sichqonçani şu yerda yurgizing</div>';
                break;
            case 'theme':
                c += ' mk-k-' + cls(it.key);
                inner = '<div class="dz-pv-theme"><div class="sb"><i></i><i></i><i></i><i></i></div><div class="mn"><i></i><i></i><b></b></div></div>';
                break;
            case 'chat':
                inner = '<div class="dz-pv-chat"><div class="them">Salom! Vazifa tayyormi? 📚</div><div class="me ' + cls(it.cls) + '">Allaqaçon tayyor 😎</div></div>';
                break;
            case 'bundle': inner = bundlePreview(it); break;
        }
        return { cls: c, inner: inner, attrs: attrs };
    }
    function partsOf(it) { return (it.parts || []).map(function (k) { return S.byKey[k]; }).filter(Boolean); }
    function comboOf(list) { var o = {}; list.forEach(function (x) { if (x) o[x.slot] = x; }); return o; }
    function bundlePreview(it) {
        var c = comboOf(partsOf(it));
        var av = [c.frame && c.frame.cls, c.anim && c.anim.cls].filter(Boolean).join(' ');
        return '<div class="dz-pv-bundle">' + avatar(av || 'plain') +
            '<div class="dz-pv-name"><span class="' + cls(c.name ? c.name.cls : '') + '">' + esc(me.name.split(' ')[0]) + '</span>' + (c.badge ? badgeHtml(c.badge) : '') + '</div>' +
            (c.title ? titleHtml(c.title) : '') + '</div>';
    }

    // Profil kartasi: kiyilgan + sinab körilayotgan bezaklar birgalikda
    function profileCard(combo, caption) {
        var th = combo.theme, av = [combo.frame && combo.frame.cls, combo.anim && combo.anim.cls].filter(Boolean).join(' ');
        var h = '<div class="dz-pc' + (th ? ' mk-dark mk-k-' + cls(th.key) + '" style="background:var(--tbg);color:var(--tt)' : '') + '">';
        h += '<div class="dz-pc-bn ' + cls(combo.banner ? combo.banner.cls : '') + '"></div>';
        h += '<div class="dz-pc-av mk-av-lg ' + cls(av) + '">' + (me.photo ? '<img src="' + esc(me.photo) + '" alt="">' : esc(me.initials)) + '</div>';
        h += '<div class="dz-pc-name"><span class="' + cls(combo.name ? combo.name.cls : '') + '">' + esc(me.name) + '</span>' + (combo.badge ? badgeHtml(combo.badge) : '') + '</div>';
        h += '<div class="dz-pc-title">' + (combo.title ? titleHtml(combo.title) : '') + '</div>';
        h += '<div class="dz-pc-meta"><span' + (th ? ' class="dz-pc-acc"' : '') + '>Öquvçi</span><span>' + esc(caption || 'Profil') + '</span></div>';
        if (combo.chat) h += '<div class="dz-pc-msg ' + cls(combo.chat.cls) + '">Bugun 3 ta vazifa bajardim 🚀</div>';
        if (combo.bgfx) h += '<div class="dz-pc-fx" data-bgfx="' + esc(combo.bgfx.key) + '"></div>';
        return h + '</div>';
    }

    // Çizilgandan keyin: banner zarrachalari, fon effektlari, kursor namunalari
    function activate(el) {
        if (!FX) return;
        FX.scan(el);
        el.querySelectorAll('[data-bgfx]').forEach(function (b) {
            if (b._ds) return; b._ds = 1;
            var c = FX.cfg.fx[b.getAttribute('data-bgfx')];
            if (c && c.fx && !REDUCED) FX.spawn(b, c.fx, b.classList.contains('dz-pc-fx') ? .7 : .5);
        });
        el.querySelectorAll('[data-cur]').forEach(function (b) { curWatch(b); });
    }

    // Kursor namunasi: köringanda öz-özidan çiziladi, sichqonça bilan ham
    var curVisible = new Set(), curIO = null, curTimer = null, curT = 0;
    function curWatch(b) {
        if (b._ds || !FX) return; b._ds = 1;
        var cfg = FX.cfg.cursor[b.getAttribute('data-cur')]; if (!cfg) return;
        b._cfg = cfg;
        var last = 0;
        b.addEventListener('mousemove', function (e) {
            b._hover = Date.now();
            var now = performance.now(); if (now - last < 22) return; last = now;
            var r = b.getBoundingClientRect(); FX.trail(b, e.clientX - r.left, e.clientY - r.top, cfg);
        });
        if (REDUCED || !('IntersectionObserver' in window)) return;
        if (!curIO) curIO = new IntersectionObserver(function (es) {
            es.forEach(function (e) { if (e.isIntersecting) curVisible.add(e.target); else curVisible.delete(e.target); });
            if (curVisible.size && !curTimer) curTimer = setInterval(curTick, 50);
            if (!curVisible.size && curTimer) { clearInterval(curTimer); curTimer = null; }
        });
        curIO.observe(b);
    }
    function curTick() {
        if (document.hidden) return;
        curT += 0.09;
        curVisible.forEach(function (b) {
            if (!b.isConnected) { curVisible.delete(b); return; }
            if (b._hover && Date.now() - b._hover < 1500) return;
            var w = b.clientWidth, h = b.clientHeight;
            FX.trail(b, w / 2 + Math.sin(curT * 1.3) * w * .34, h / 2 + Math.sin(curT * 2.1) * h * .28, b._cfg);
        });
    }

    // ── Kartalar ──
    function card(it) {
        var owned = isOwned(it), eq = isEquipped(it), pv = preview(it), tag = '', p = it.params || {};
        if (it.available_from) tag = '<span class="dz-tag ltd">Tez kunda</span>';
        else if (it.stock != null) tag = '<span class="dz-tag ltd">' + (soldOut(it) ? 'Tugadi' : 'Cheklangan') + '</span>';
        else if (owned) tag = '<span class="dz-tag owned"><i class="bi bi-check2"></i> Sizda bor</span>';
        else if (it.slot === 'bundle' && it.parts_total) tag = '<span class="dz-tag save">−' + Math.round(100 - it.price * 100 / it.parts_total) + '%</span>';
        else if (S.top.indexOf(it.key) > -1 && S.top.indexOf(it.key) < 5) tag = '<span class="dz-tag hit">🔥 Xit</span>';

        var h = '<article class="dz-card r' + it.rarity + (owned ? ' own' : '') + '" data-k="' + esc(it.key) + '">';
        h += '<div class="' + cls(pv.cls) + '"' + pv.attrs + ' data-act="try">' + pv.inner + '<span class="dz-rib">' + RAR[it.rarity] + '</span>' + tag +
            (it.slot === 'cursor' ? '' : '<span class="dz-try-hint"><i class="bi bi-eye"></i> Sinab köriş</span>') + '</div>';
        h += '<div class="dz-body"><span class="dz-kind">' + esc(SLOT_ONE[it.slot] || '') + '</span><h4 class="dz-name">' + esc(it.name) + '</h4>';
        if (it.slot === 'bundle') {
            h += '<div class="dz-parts">' + partsOf(it).map(function (x) { return '<span class="' + (S.owned[x.key] ? 'have' : '') + '">' + esc(x.name) + '</span>'; }).join('') + '</div>';
        }
        if (it.stock != null) {
            h += '<div class="dz-stock" title="' + it.left + ' / ' + it.stock + '"><i style="width:' + Math.max(3, it.left * 100 / it.stock) + '%"></i></div>';
        }
        var meta = it.owners ? '<span>👥 ' + num(it.owners) + ' kişida bor</span>' : (it.rarity >= 3 ? '<span>✨ Hali heç kimda yöq</span>' : '<span></span>');
        var right = it.stock != null ? '<span><b>' + it.left + '</b> / ' + it.stock + ' qoldi</span>' : (it.available_from ? '<span>' + dateUz(it.available_from) + '</span>' : '');
        h += '<div class="dz-meta">' + meta + right + '</div>';

        // Narx
        var old = it.slot === 'bundle' ? it.parts_total : (it.final_price < it.price ? it.price : 0);
        if (!owned) {
            h += '<div class="dz-price"><b><i class="bi bi-coin"></i>' + num(it.final_price) + '</b>' + (old && old > it.final_price ? '<del>' + num(old) + '</del>' : '') +
                (S.premium && it.slot !== 'bundle' ? '<span class="pct">Premium −5%</span>' : '') + '</div>';
        } else h += '<div class="dz-price"></div>';
        h += '<div class="dz-acts"><button type="button" class="dz-btn dz-btn-soft dz-btn-sm dz-try-btn" data-act="try" title="Sinab köriş" aria-label="Sinab köriş"><i class="bi bi-eye"></i></button>' + mainBtn(it) + '</div>';
        return h + '</div></article>';
    }
    function mainBtn(it) {
        if (isOwned(it)) {
            if (it.slot === 'bundle') return '<button type="button" class="dz-btn dz-btn-soft dz-btn-sm" disabled><i class="bi bi-check2-all"></i> Hammasi sizda</button>';
            return isEquipped(it)
                ? '<button type="button" class="dz-btn dz-btn-ok dz-btn-sm" data-act="equip"><i class="bi bi-check2-circle"></i> Kiyilgan</button>'
                : '<button type="button" class="dz-btn dz-btn-soft dz-btn-sm" data-act="equip"><i class="bi bi-person-check"></i> Kiyiş</button>';
        }
        if (it.available_from) return '<button type="button" class="dz-btn dz-btn-soft dz-btn-sm" disabled><i class="bi bi-calendar-event"></i> ' + dateUz(it.available_from) + '</button>';
        if (soldOut(it)) return '<button type="button" class="dz-btn dz-btn-soft dz-btn-sm" disabled>Sotilib bölgan</button>';
        if (S.balance < it.final_price) return '<button type="button" class="dz-btn dz-btn-sm dz-need" data-act="buy" title="Coin yetmaydi">Yana ' + num(it.final_price - S.balance) + ' coin</button>';
        return '<button type="button" class="dz-btn dz-btn-pri dz-btn-sm" data-act="buy"><i class="bi bi-bag-plus"></i> Sotib oliş</button>';
    }

    // ── Filtrlar ──
    function inTab(it, tab) {
        if (tab === 'all') return true;
        if (tab === 'ltd') return it.stock != null || !!it.available_from;
        if (tab === 'mine') return it.slot !== 'bundle' && !!S.owned[it.key];
        return it.slot === tab;
    }
    function filtered() {
        var q = S.q.trim().toLowerCase();
        var list = S.items.filter(function (it) {
            if (!inTab(it, S.tab)) return false;
            if (S.rar && it.rarity !== S.rar) return false;
            if (S.afford && (isOwned(it) || it.final_price > S.balance)) return false;
            if (q && (it.name + ' ' + (SLOT_ONE[it.slot] || '')).toLowerCase().indexOf(q) < 0) return false;
            return true;
        });
        var idx = {}; S.items.forEach(function (it, i) { idx[it.key] = i; });
        var by = {
            pop: function (a, b) { return (b.owners - a.owners) || (idx[a.key] - idx[b.key]); },
            rar: function (a, b) { return (b.rarity - a.rarity) || (b.price - a.price); },
            cheap: function (a, b) { return a.final_price - b.final_price; },
            exp: function (a, b) { return b.final_price - a.final_price; },
        }[S.sort];
        return list.sort(by);
    }

    function renderTabs() {
        var counts = { all: S.items.length, ltd: 0, mine: 0 };
        S.items.forEach(function (it) {
            counts[it.slot] = (counts[it.slot] || 0) + 1;
            if (inTab(it, 'ltd')) counts.ltd++;
            if (inTab(it, 'mine')) counts.mine++;
        });
        var tabs = [['all', 'Hammasi', 'bi-grid'], ['ltd', 'Cheklangan', 'bi-fire']].concat(SLOTS.map(function (s) { return [s[0], s[1], s[3]]; }));
        tabs.push(['mine', 'Mening bezaklarim', 'bi-person-heart']);
        $('dsTabs').innerHTML = tabs.filter(function (t) { return counts[t[0]] || t[0] === 'mine'; }).map(function (t) {
            return '<button type="button" role="tab" class="dz-tab' + (t[0] === S.tab ? ' on' : '') + (t[0] === 'ltd' ? ' hot' : '') + '" data-tab="' + t[0] + '" aria-selected="' + (t[0] === S.tab) + '">' +
                '<i class="bi ' + t[2] + '"></i>' + t[1] + ' <span class="n">' + (counts[t[0]] || 0) + '</span></button>';
        }).join('');
        var tabs = $('dsTabs'), on = tabs.querySelector('.on');
        if (on) tabs.scrollLeft = on.offsetLeft - (tabs.clientWidth - on.offsetWidth) / 2;
    }
    function renderRarity() {
        var cols = { 1: 'var(--r1)', 2: 'var(--r2)', 3: 'var(--r3)', 4: 'var(--r4)' };
        $('dsRarity').innerHTML = [1, 2, 3, 4].map(function (r) {
            return '<button type="button" class="dz-chip' + (S.rar === r ? ' on' : '') + '" data-rar="' + r + '" style="--rc:' + cols[r] + '">' + RAR[r] + '</button>';
        }).join('');
    }

    function strip(title, sub, list, link) {
        if (!list.length) return '';
        return '<div class="dz-row"><div class="dz-row-h"><div><h3>' + title + '</h3><p>' + sub + '</p></div>' +
            (link ? '<a data-tab="' + link + '">Barçasi <i class="bi bi-arrow-right"></i></a>' : '') + '</div><div class="dz-strip">' + list.map(card).join('') + '</div></div>';
    }
    function renderFeatured() {
        var box = $('dsFeatured');
        if (S.tab !== 'all' || S.q || S.rar || S.afford) { box.innerHTML = ''; return; }
        var bundles = S.items.filter(function (i) { return i.slot === 'bundle' && !isOwned(i); });
        var ltd = S.items.filter(function (i) { return inTab(i, 'ltd') && !soldOut(i) && !isOwned(i); });
        var top = S.top.map(function (k) { return S.byKey[k]; }).filter(function (i) { return i && !isOwned(i); }).slice(0, 8);
        var legend = S.items.filter(function (i) { return i.rarity === 4 && i.slot !== 'bundle' && !isOwned(i) && i.stock == null; }).slice(0, 10);
        var maxSave = 0;
        S.items.forEach(function (i) { if (i.slot === 'bundle' && i.parts_total) maxSave = Math.max(maxSave, Math.round(100 - i.price * 100 / i.parts_total)); });
        box.innerHTML =
            strip('⏳ Cheklangan nashr', 'Soni cheklangan — tugagaç qayta sotilmaydi.', ltd, 'ltd') +
            strip('🎁 Töplamlar — ' + maxSave + '% gaça tejang', 'Bir-biriga mos bezaklar bitta narxda. Sizda bor qismlar narxdan ayiriladi.', bundles, 'bundle') +
            (top.length >= 3 ? strip('🔥 Eng ommabop', 'Öquvçilar eng köp tanlagan bezaklar.', top) : '') +
            strip('👑 Afsonaviy kolleksiya', 'Eng nodir bezaklar — profilingiz hammadan ajralib turadi.', legend) +
            '<div class="dz-row-h"><div><h3>Barça bezaklar</h3><p>Kartani bosing — bezak sizning profilingizda qanday körinişini darhol köring.</p></div></div>';
        activate(box);
    }
    function renderGrid() {
        var list = filtered(), grid = $('dsGrid');
        if (!list.length) {
            var filtersOn = S.q || S.rar || S.afford || S.tab !== 'all';
            grid.innerHTML = !S.items.length
                ? '<div class="dz-empty"><i class="bi bi-hourglass-split"></i><h4>Bezaklar katalogi hali yuklanmagan</h4><p>Administrator serverda <code>python manage.py sync_deco_catalog</code> buyrugini işga tuşirişi kerak.</p></div>'
                : S.tab === 'mine'
                ? '<div class="dz-empty"><i class="bi bi-stars"></i><h4>Hali bezaklaringiz yöq</h4><p>Birinçi bezagingizni tanlang — profilingiz darhol özgaradi.</p></div>'
                : '<div class="dz-empty"><i class="bi bi-search"></i><h4>Heç narsa topilmadi</h4><p>Filtrlarni özgartirib köring.</p>' +
                  (filtersOn ? '<button type="button" class="dz-btn dz-btn-soft dz-btn-sm" data-reset>Filtrlarni tozalaş</button>' : '') + '</div>';
            $('dsMore').hidden = true; return;
        }
        grid.innerHTML = list.slice(0, S.shown).map(card).join('');
        $('dsMore').hidden = list.length <= S.shown;
        $('dsMore').textContent = 'Yana körsatiş (' + (list.length - S.shown) + ')';
        activate(grid);
    }
    function renderAll() { renderTabs(); renderRarity(); renderFeatured(); renderGrid(); renderTry(); }

    // ── Hero ──
    var demoI = 0, demoT = null, demoList = [];
    function renderDemo() {
        var d = $('dsDemo'), b = demoList[demoI % demoList.length]; if (!b) return;
        d.classList.add('out');
        setTimeout(function () {
            d.innerHTML = profileCard(comboOf(partsOf(b)), b.name);
            d.dataset.k = b.key;
            d.classList.remove('out');
            activate(d);
        }, demoT ? 300 : 0);
        $('dsDemoDots').innerHTML = demoList.map(function (_, i) { return '<i class="' + (i === demoI % demoList.length ? 'on' : '') + '"></i>'; }).join('');
    }
    function startDemo() {
        demoList = S.items.filter(function (i) { return i.slot === 'bundle'; }).slice(0, 6);
        if (!demoList.length) return;
        renderDemo();
        if (!REDUCED) demoT = setInterval(function () { if (!document.hidden) { demoI++; renderDemo(); } }, 4200);
        $('dsDemo').style.cursor = 'pointer';
        $('dsDemo').addEventListener('click', function () { var it = S.byKey[this.dataset.k]; if (it) tryItem(it, true); });
    }

    var feedI = 0;
    function renderProof() {
        $('dsCount').textContent = S.items.length;
        $('dsStatItems').textContent = num(S.items.length);
        $('dsStatOwners').textContent = num(S.stats.owners_total || 0);
        $('dsStatToday').textContent = num(S.stats.sold_today || 0);
        var feed = S.recent.filter(function (r) { return S.byKey[r.item]; });
        $('dsFeed').hidden = !feed.length;
        if (!feed.length) return;
        function show() {
            var r = feed[feedI++ % feed.length], it = S.byKey[r.item];
            $('dsFeedTrack').innerHTML = '<span><b>' + esc(r.name) + '</b> «' + esc(it.name) + '» ' + esc((SLOT_ONE[it.slot] || '').toLowerCase()) + 'ni oldi · ' + ago(r.at) + '</span>';
        }
        show();
        if (feed.length > 1 && !REDUCED && !renderProof._t) renderProof._t = setInterval(function () { if (!document.hidden) show(); }, 3800);
    }

    // ── Sinab köriş (butun sahifada ham: mavzu va kursor) ──
    var bodyBase = null;
    function stripTheme(c) { return c.split(/\s+/).filter(function (x) { return x && !/^mk-(th|k-th-|thc-)/.test(x) && x !== 'mk-th'; }).join(' '); }
    function equippedItem(slot) { return S.byKey[S.equipped[slot]]; }
    function applyPageTry() {
        var th = S.byKey[S.tryon.theme] || equippedItem('theme');
        if (bodyBase === null) bodyBase = stripTheme(document.body.className);
        document.body.className = bodyBase + (th ? ' ' + cls(th.cls) : '');
        if (FX && FX.setCursor) {
            var cu = S.tryon.cursor || S.equipped.cursor || '';
            if (window.matchMedia && matchMedia('(pointer: fine)').matches) FX.setCursor(cu);
        }
    }
    function tryItem(it, open) {
        if (it.slot === 'bundle') partsOf(it).forEach(function (p) { S.tryon[p.slot] = p.key; });
        else if (S.tryon[it.slot] === it.key && !open) delete S.tryon[it.slot];
        else S.tryon[it.slot] = it.key;
        S.tryOpen = true;
        renderTry(); applyPageTry();
        if (it.slot === 'theme') toast('🎨 Mavzu butun sahifada sinab körilmoqda');
        else if (it.slot === 'cursor') toast('✨ Sichqonçani yurgizib köring — iz butun sahifada');
    }
    function renderTry() {
        var keys = Object.keys(S.tryon), panel = $('dsTry'), fab = $('dsTryFab');
        panel.hidden = !keys.length || !S.tryOpen;
        fab.hidden = !keys.length || S.tryOpen;
        $('dsTryN').textContent = keys.length;
        if (!keys.length) return;
        var combo = {};
        SLOTS.forEach(function (s) { var e = equippedItem(s[0]); if (e) combo[s[0]] = e; });
        keys.forEach(function (k) { combo[k] = S.byKey[S.tryon[k]]; });
        if (!panel.hidden) {
            $('dsTryCard').innerHTML = profileCard(combo, 'Sinov');
            activate($('dsTryCard'));
        }
        var total = 0;
        $('dsTryList').innerHTML = keys.map(function (slot) {
            var it = S.byKey[S.tryon[slot]], c = cost(it); total += c;
            return '<div class="dz-try-item"><span>' + esc(it.name) + ' <small>· ' + esc(SLOT_ONE[it.slot]) + '</small></span><b>' + (c ? num(c) : '<small>bor</small>') + '</b>' +
                '<button type="button" data-untry="' + slot + '" aria-label="Olib taşlaş"><i class="bi bi-x"></i></button></div>';
        }).join('');
        $('dsTryTotal').innerHTML = '<i class="bi bi-coin" style="color:#f59e0b;font-size:.9rem"></i> ' + num(total);
        var buyBtn = $('dsTryBuy');
        buyBtn.disabled = !total;
        buyBtn.textContent = total ? (total > S.balance ? 'Yana ' + num(total - S.balance) + ' coin kerak' : 'Hammasini oliş') : 'Hammasi sizda bor';
    }

    // ── Xarid oynasi ──
    function closeModal() { $('dsModal').hidden = true; document.body.style.overflow = ''; }
    function openModal(html) {
        $('dsModalBox').innerHTML = '<button type="button" class="dz-x" data-close aria-label="Yopiş"><i class="bi bi-x-lg"></i></button>' + html;
        $('dsModal').hidden = false; document.body.style.overflow = 'hidden';
        activate($('dsModalBox'));
        var f = $('dsModalBox').querySelector('[data-confirm], [data-topup]'); if (f) f.focus();
    }
    function openBuy(list) {
        list = list.filter(function (i) { return !isOwned(i) && !soldOut(i) && !i.available_from; });
        if (!list.length) return;
        var total = list.reduce(function (s, i) { return s + i.final_price; }, 0), after = S.balance - total, one = list.length === 1 ? list[0] : null;
        var pv = one ? preview(one) : null;
        var h = one
            ? '<div class="' + cls(pv.cls) + ' r' + one.rarity + '"' + pv.attrs + ' style="--rc:var(--r' + one.rarity + ')">' + pv.inner + '<span class="dz-rib">' + RAR[one.rarity] + '</span></div>'
            : profileCard(comboOf(list), 'Yangi körinişingiz');
        h += '<h3 id="dsMTitle">' + (one ? esc(one.name) : list.length + ' ta bezak') + '</h3><p class="sub">' +
            (one ? esc(SLOT_ONE[one.slot]) + ' · abadiy sizniki, xariddan keyin darhol kiyiladi' : 'Hammasi abadiy sizniki va darhol kiyiladi') + '</p>';
        h += '<div class="dz-sum">';
        if (!one) list.forEach(function (i) { h += '<div><span>' + esc(i.name) + '</span><b>' + num(i.final_price) + '</b></div>'; });
        if (one && one.slot === 'bundle' && one.parts_total) h += '<div><span>Alohida olinsa</span><b><del>' + num(one.parts_total) + '</del></b></div>';
        if (S.premium) h += '<div><span>Premium çegirmasi</span><b style="color:#16a34a">−5% hisoblangan</b></div>';
        h += '<div class="tot"><span>Jami</span><b><i class="bi bi-coin" style="color:#f59e0b"></i> ' + num(total) + '</b></div>';
        h += '<div><span>Balansingiz</span><b>' + num(S.balance) + '</b></div>';
        h += '<div><span>Xariddan keyin</span><b class="' + (after < 0 ? 'neg' : '') + '">' + num(after) + '</b></div></div>';
        if (after < 0) {
            h += '<div class="dz-modal-acts"><button type="button" class="dz-btn dz-btn-soft" data-close>Keyinroq</button>' +
                '<button type="button" class="dz-btn dz-btn-pri" data-topup><i class="bi bi-coin"></i> Yana ' + num(-after) + ' coin oliş</button></div>' +
                '<p class="dz-note">Darslarni bajarib, testlardan ötib va o‘yinlarda yutib ham coin yiğasiz.</p>';
        } else {
            h += '<div class="dz-modal-acts"><button type="button" class="dz-btn dz-btn-soft" data-close>Bekor qiliş</button>' +
                '<button type="button" class="dz-btn dz-btn-pri" data-confirm><i class="bi bi-bag-check"></i> Sotib oliş va kiyiş</button></div>' +
                '<p class="dz-note">Bezaklar oylik xarid limitiga kirmaydi.</p>';
        }
        openModal(h);
        var btn = $('dsModalBox').querySelector('[data-confirm]');
        if (btn) btn.addEventListener('click', function () { doBuy(list, btn); });
    }
    function doBuy(list, btn) {
        btn.disabled = true; btn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> Sotib olinmoqda...';
        var bought = [], i = 0;
        (function next() {
            if (i >= list.length) return finish();
            var it = list[i++];
            api(API + encodeURIComponent(it.key) + '/buy/', 'POST').then(function (d) {
                if (!d._ok) { fail(d.error || 'Xatolik yuz berdi', it); return; }
                applyState(d); bought.push(it); next();
            }).catch(function () { fail('Internet bilan bog‘lanib bölmadi', it); });
        })();
        function fail(msg, it) {
            if (bought.length) finish(msg);
            else { closeModal(); toast('⚠️ ' + esc(msg) + (it ? ' — «' + esc(it.name) + '»' : ''), true); refresh(); }
        }
        function finish(partialErr) {
            bought.forEach(function (it) { delete S.tryon[it.slot]; if (it.slot === 'bundle') partsOf(it).forEach(function (p) { delete S.tryon[p.slot]; }); });
            if (!Object.keys(S.tryon).length) S.tryOpen = false;
            var combo = {};
            SLOTS.forEach(function (s) { var e = equippedItem(s[0]); if (e) combo[s[0]] = e; });
            openModal('<div class="dz-win"><div class="big">🎉</div><h3 id="dsMTitle">Tabriklaymiz!</h3><p class="sub">' +
                (bought.length === 1 ? '«' + esc(bought[0].name) + '» endi sizniki va kiyildi.' : bought.length + ' ta bezak sizniki va kiyildi.') +
                (partialErr ? '<br><span style="color:#dc2626">' + esc(partialErr) + '</span>' : '') + '</p></div>' +
                profileCard(combo, 'Yangi profilingiz') +
                '<div class="dz-modal-acts" style="margin-top:1rem"><button type="button" class="dz-btn dz-btn-soft" data-close>Davom etiş</button>' +
                '<a class="dz-btn dz-btn-pri" href="' + esc(me.profile) + '"><i class="bi bi-person-circle"></i> Profilda köriş</a></div>');
            confetti();
            applyPageTry(); renderAll(); refresh();
        }
    }
    function confetti() {
        if (REDUCED) return;
        var c = document.createElement('div'); c.className = 'dz-confetti';
        var ch = ['🎉', '✨', '⭐', '💎', '🪙', '🎊'];
        for (var i = 0; i < 46; i++) {
            var e = document.createElement('i');
            e.textContent = ch[i % ch.length];
            e.style.left = Math.random() * 100 + '%';
            e.style.fontSize = (14 + Math.random() * 16) + 'px';
            e.style.setProperty('--dx', (Math.random() * 200 - 100) + 'px');
            e.style.setProperty('--rot', (Math.random() * 720 - 360) + 'deg');
            e.style.animationDuration = (1.8 + Math.random() * 1.6) + 's';
            e.style.animationDelay = (Math.random() * .4) + 's';
            c.appendChild(e);
        }
        document.body.appendChild(c);
        setTimeout(function () { c.remove(); }, 4200);
    }

    function equip(it, btn) {
        if (btn) btn.disabled = true;
        api(API + encodeURIComponent(it.key) + '/equip/', 'POST').then(function (d) {
            if (!d._ok) { toast('⚠️ ' + esc(d.error || 'Xatolik'), true); if (btn) btn.disabled = false; return; }
            var on = d.equipped && d.equipped[it.slot] === it.key;
            applyState(d); applyPageTry(); renderAll();
            toast(on ? '✅ «' + esc(it.name) + '» kiyildi<a href="' + esc(me.profile) + '">Profilni köriş →</a>' : '«' + esc(it.name) + '» yeçildi');
        });
    }

    // ── Holat ──
    function applyState(d) {
        if (d.owned) { S.owned = {}; d.owned.forEach(function (k) { S.owned[k] = 1; }); }
        if (d.equipped) S.equipped = d.equipped;
        if (d.balance != null) setBalance(d.balance);
    }
    function load(d) {
        S.items = d.items || []; S.byKey = {};
        S.items.forEach(function (it) { S.byKey[it.key] = it; });
        S.premium = !!d.is_premium; S.top = d.top || []; S.recent = d.recent || []; S.stats = d.stats || {};
        applyState(d);
    }
    function refresh() {
        api(API).then(function (d) { if (d._ok) { load(d); renderAll(); renderProof(); } });
    }

    // ── Hodisalar ──
    root.addEventListener('click', function (e) {
        var t;
        if ((t = e.target.closest('[data-tab]'))) {
            S.tab = t.dataset.tab; S.shown = PAGE; renderAll();
            if (t.tagName === 'A') $('dsShop').scrollIntoView({ behavior: REDUCED ? 'auto' : 'smooth' });
            return;
        }
        if ((t = e.target.closest('[data-rar]'))) { var r = +t.dataset.rar; S.rar = S.rar === r ? 0 : r; S.shown = PAGE; renderRarity(); renderFeatured(); renderGrid(); return; }
        if (e.target.closest('[data-reset]')) { resetFilters(); renderAll(); return; }
        if ((t = e.target.closest('[data-untry]'))) { delete S.tryon[t.dataset.untry]; renderTry(); applyPageTry(); return; }
        if (e.target.closest('[data-close]') || e.target.id === 'dsModal') { closeModal(); return; }
        if (e.target.closest('[data-topup]')) {
            closeModal();
            var tp = $('coin-topup');
            if (tp) tp.scrollIntoView({ behavior: REDUCED ? 'auto' : 'smooth', block: 'start' });
            return;
        }
        var cardEl = e.target.closest('.dz-card'); if (!cardEl) return;
        var it = S.byKey[cardEl.dataset.k]; if (!it) return;
        var act = e.target.closest('[data-act]');
        if (!act) return;
        if (act.dataset.act === 'try') tryItem(it, true);
        else if (act.dataset.act === 'buy') openBuy([it]);
        else if (act.dataset.act === 'equip') equip(it, act);
    });
    $('dsSearch').addEventListener('input', function () {
        clearTimeout(this._t); var v = this.value;
        this._t = setTimeout(function () { S.q = v; S.shown = PAGE; renderFeatured(); renderGrid(); }, 180);
    });
    $('dsSort').addEventListener('change', function () { S.sort = this.value; renderGrid(); });
    $('dsAfford').addEventListener('change', function () { S.afford = this.checked; S.shown = PAGE; renderFeatured(); renderGrid(); });
    $('dsMore').addEventListener('click', function () { S.shown += PAGE; renderGrid(); });
    $('dsTryClose').addEventListener('click', function () { S.tryOpen = false; renderTry(); });
    $('dsTryFab').addEventListener('click', function () { S.tryOpen = true; renderTry(); });
    $('dsTryBuy').addEventListener('click', function () {
        openBuy(Object.keys(S.tryon).map(function (s) { return S.byKey[S.tryon[s]]; }).filter(Boolean));
    });
    $('dsRandom').addEventListener('click', function () {
        ['frame', 'name', 'banner', 'badge', 'title'].forEach(function (slot) {
            var pool = S.items.filter(function (i) { return i.slot === slot && i.rarity >= 2 && !i.available_from && !soldOut(i); });
            if (pool.length) S.tryon[slot] = pool[Math.floor(Math.random() * pool.length)].key;
        });
        S.tryOpen = true; renderTry(); applyPageTry();
    });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !$('dsModal').hidden) closeModal(); });
    // Sahifadan çiqişda sinov mavzusi/kursori qolmasin (bfcache)
    window.addEventListener('pagehide', function () { S.tryon = {}; applyPageTry(); });

    // Brauzer sahifani qayta yuklaganda forma qiymatlarini (qidiruv, belgilar) tiklab qöyadi —
    // ekranda körinadigan holat bilan filtr holati har doim bir xil bölsin.
    function resetFilters() {
        S.tab = 'all'; S.q = ''; S.rar = 0; S.afford = false; S.sort = 'pop'; S.shown = PAGE;
        $('dsSearch').value = ''; $('dsAfford').checked = false; $('dsSort').value = 'pop';
    }

    var started = false;
    function start() {
      if (started) return; started = true;
      FX = window.MKFX || null;
      resetFilters();
      api(API).then(function (d) {
        if (!d._ok) { $('dsGrid').innerHTML = '<div class="dz-empty"><i class="bi bi-exclamation-triangle"></i><h4>Bezaklarni yuklab bölmadi</h4></div>'; return; }
        load(d); renderAll(); renderProof(); startDemo();
        if (location.hash === '#bezaklar') root.scrollIntoView();
    }).catch(function () {
        $('dsGrid').innerHTML = '<div class="dz-empty"><i class="bi bi-wifi-off"></i><h4>Internet bilan bog‘lanib bölmadi</h4></div>';
      });
    }
    if (window.MKFX || document.readyState === 'complete') start();
    else { document.addEventListener('DOMContentLoaded', start); window.addEventListener('load', start); }
})();
