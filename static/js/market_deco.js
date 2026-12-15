/* 🎨 Marketdan olingan bezaklar: zarrachali effektlar (banner, profil foni, sichqoncha izi).
   Sozlamalar window.MKDECO da (/market/deco-assets.js, coin/deco_assets.py). Market sahifasi ham
   window.MKFX orqali aynan şu funksiyalardan foydalanadi — körinişi bir xil bölişi uçun. */
(function () {
    'use strict';
    var MK = window.MKDECO || { fx: {}, cursor: {} };
    var REDUCED = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;

    function rand(r) { return r[0] + Math.random() * (r[1] - r[0]); }
    function pick(a) { return a[Math.floor(Math.random() * a.length)]; }

    function spawn(el, c, scale) {
        if (!c) return;
        var n = Math.round((c.n || 12) * (scale || 1));
        for (var i = 0; i < n; i++) {
            var s = document.createElement('span'), dur = rand(c.dur || [3, 6]);
            if (c.motion === 'meteor') {
                s.className = 'mk-pt met';
                s.style.left = rand([25, 125]) + '%';
                s.style.top = rand([-35, 35]) + '%';
            } else {
                s.className = 'mk-pt';
                s.textContent = pick(c.chars || ['•']);
                s.style.color = pick(c.colors || ['#fff']);
                s.style.fontSize = rand(c.size || [8, 14]) + 'px';
                if (c.mono) s.style.fontFamily = 'Consolas,monospace';
                if (c.motion === 'twinkle') { s.style.left = rand([2, 96]) + '%'; s.style.top = rand(c.top || [3, 92]) + '%'; }
                else if (c.motion === 'drift') s.style.top = rand([10, 75]) + '%';
                else s.style.left = rand([0, 96]) + '%';
            }
            var name = c.motion === 'fall' && c.norot ? 'mk-fall2' : 'mk-' + c.motion;
            s.style.animation = name + ' ' + dur + 's ' + (c.motion === 'twinkle' ? 'ease-in-out' : 'linear') + ' ' + (-Math.random() * dur) + 's infinite';
            el.appendChild(s);
        }
    }

    function keyOf(el) {
        var m = /(?:^|\s)mk-k-([\w-]+)/.exec(typeof el.className === 'string' ? el.className : '');
        return m && m[1];
    }

    // Banner: effekt qatlami kontent tagiga (mk-bn = isolation:isolate, qatlam z-index:-1)
    function initBanner(el, cfgOverride) {
        if (el._mkDone) return;
        var cfg = cfgOverride || MK.fx[keyOf(el)];
        if (!cfg) return;
        el._mkDone = true;
        if (getComputedStyle(el).position === 'static') el.style.position = 'relative';
        var l = document.createElement('span');
        l.className = 'mk-bnl' + (cfg.a ? ' mk-bl-' + cfg.a : '');
        l.setAttribute('aria-hidden', 'true');
        if (cfg.txt) { var t = document.createElement('b'); t.className = 'mk-btxt'; t.textContent = cfg.txt; l.appendChild(t); }
        if (cfg.fx && !REDUCED) spawn(l, cfg.fx);
        el.insertBefore(l, el.firstChild);
    }

    // Profil fon effekti: butun sahifa böylab (bitta qatlam)
    var pageLayer = null;
    function initPageFx(el) {
        if (el._mkDone || REDUCED) return;
        el._mkDone = true;
        var cfg = MK.fx[el.getAttribute('data-k')];
        if (!cfg || !cfg.fx || pageLayer) return;
        pageLayer = document.createElement('div');
        pageLayer.className = 'mk-pagefx-layer';
        pageLayer.setAttribute('aria-hidden', 'true');
        spawn(pageLayer, cfg.fx, 1.6);
        document.body.appendChild(pageLayer);
    }

    function scan(root) {
        if (!root || !root.querySelectorAll) return;
        if (root.classList && root.classList.contains('mk-bnfx')) initBanner(root);
        root.querySelectorAll('.mk-bnfx').forEach(function (el) { initBanner(el); });
        root.querySelectorAll('.mk-pagefx').forEach(initPageFx);
    }

    // Sichqoncha izi
    var hue = 0;
    function trail(layer, x, y, p) {
        var s = document.createElement('span');
        s.className = 'mk-tr';
        var col = p.colors ? pick(p.colors) : '#fff';
        if (p.mode === 'rainbow') { hue = (hue + 14) % 360; col = 'hsl(' + hue + ',95%,62%)'; }
        s.textContent = pick(p.chars || ['•']);
        var anim = p.mode === 'rainbow' ? 'fade' : p.mode;
        s.style.cssText = 'left:' + x + 'px;top:' + y + 'px;color:' + col + ';font-size:' + rand(p.size || [8, 14]) + 'px;animation:mk-tr-' + anim + ' ' +
            (p.mode === 'comet' ? .45 : .9) + 's ease-out forwards;' + (p.glow ? 'text-shadow:0 0 ' + (p.mode === 'comet' ? 14 : 8) + 'px ' + col : '');
        s.addEventListener('animationend', function () { s.remove(); });
        layer.appendChild(s);
    }

    var cursorCfg = null, cursorLayer = null, lastT = 0;
    function setCursor(key) {
        cursorCfg = key && !REDUCED ? (MK.cursor[key] || null) : null;
        if (cursorCfg && !cursorLayer) {
            cursorLayer = document.createElement('div');
            cursorLayer.id = 'mkTrail';
            document.body.appendChild(cursorLayer);
        }
    }
    document.addEventListener('mousemove', function (e) {
        if (!cursorCfg) return;
        var now = performance.now();
        if (now - lastT < 22) return;
        lastT = now;
        trail(cursorLayer, e.clientX, e.clientY, cursorCfg);
    }, { passive: true });

    function boot() {
        scan(document);
        if (window.matchMedia && matchMedia('(pointer: fine)').matches) setCursor(document.body.getAttribute('data-mk-cursor'));
        // Keyin qöşilgan elementlar (reyting, çat röyxatlari) ham bezalsin
        if ('MutationObserver' in window) {
            var pending = [], scheduled = false;
            new MutationObserver(function (muts) {
                muts.forEach(function (m) { m.addedNodes.forEach(function (n) { if (n.nodeType === 1 && !/(^|\s)mk-(tr|pt|bnl)(\s|$)/.test(n.className || '')) pending.push(n); }); });
                if (!scheduled && pending.length) {
                    scheduled = true;
                    requestAnimationFrame(function () { var list = pending; pending = []; scheduled = false; list.forEach(scan); });
                }
            }).observe(document.body, { childList: true, subtree: true });
        }
    }

    window.MKFX = { spawn: spawn, trail: trail, scan: scan, initBanner: initBanner, keyOf: keyOf, setCursor: setCursor, cfg: MK, reduced: REDUCED };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
