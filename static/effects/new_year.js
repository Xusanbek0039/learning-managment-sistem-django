/* IT Creative — Yangi yil bezagi: qor, girlyanda, sanoq va salyut.
   Ulaş: partials/new_year/_festive.html → <script data-target="ISO" data-year="2027" [data-page-garland]>.
   Bosqiç (sanoq / tabrik) [data-ny-root] elementlarining data-ny-phase atributida; 00:00 da şu yerda almaşadi.
   Premium ob-havo effekti (weather_effect.js) yoqilgan bölsa bayram qori qöşilmaydi. */
(function () {
  'use strict';
  var script = document.currentScript;
  var root = document.documentElement;
  var TARGET = Date.parse(script.getAttribute('data-target'));
  var YEAR = script.getAttribute('data-year');
  var SNOW_KEY = 'itcNewYearSnow';
  var mqReduce = matchMedia('(prefers-reduced-motion: reduce)');
  var TAU = Math.PI * 2;
  var SVG = 'http://www.w3.org/2000/svg';

  function rand(a, b) { return a + Math.random() * (b - a); }
  function isLight() { return root.getAttribute('data-theme') === 'light' || root.getAttribute('data-bs-theme') === 'light'; }
  function all(sel) { return [].slice.call(document.querySelectorAll(sel)); }
  function stored(store, key) { try { return store.getItem(key); } catch (e) { return null; } }
  function store(storeObj, key, value) { try { storeObj.setItem(key, value); } catch (e) {} }
  function fullCanvas(id) {
    var c = document.createElement('canvas');
    c.id = id;
    c.setAttribute('aria-hidden', 'true');
    document.body.appendChild(c);
    return c;
  }
  function fit(canvas) {
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    canvas.width = Math.round(innerWidth * dpr);
    canvas.height = Math.round(innerHeight * dpr);
    canvas.getContext('2d').setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  /* ───────── Girlyanda ───────── */
  var BULBS = ['#ff5a5f', '#ffc93c', '#3ddc84', '#4cc9f0', '#b388ff'];
  function el(name, attrs) {
    var node = document.createElementNS(SVG, name);
    for (var k in attrs) node.setAttribute(k, attrs[k]);
    return node;
  }
  function drawGarland(host) {
    var w = Math.round(host.clientWidth);
    if (!w || host._nyWidth === w) return;
    host._nyWidth = w;
    host.textContent = '';
    var k = host.hasAttribute('data-ny-small') ? 0.72 : 1;
    var svg = el('svg', { viewBox: '0 0 ' + w + ' ' + 46 * k, preserveAspectRatio: 'none' });
    var spans = Math.max(2, Math.round(w / (190 * k))), span = w / spans, sag = 15 * k, top = 3 * k;
    var d = 'M0 ' + top;
    for (var s = 0; s < spans; s++) d += ' Q ' + (s * span + span / 2) + ' ' + (top + sag * 2) + ' ' + ((s + 1) * span) + ' ' + top;
    svg.appendChild(el('path', { 'class': 'ny-wire', d: d }));
    var perSpan = Math.max(3, Math.round(span / (36 * k))), n = 0;
    for (s = 0; s < spans; s++) {
      for (var i = 0; i < perSpan; i++) {
        var t = (i + 0.5) / perSpan;
        var x = s * span + t * span, y = top + 4 * sag * t * (1 - t); // kvadratik egri çiziq ustidagi nuqta
        var color = BULBS[n % BULBS.length];
        var g = el('g', { 'class': 'ny-bulb', style: '--i:' + n });
        g.appendChild(el('circle', { 'class': 'ny-halo', cx: x, cy: y + 11 * k, r: 13 * k, fill: color }));
        g.appendChild(el('rect', { 'class': 'ny-cap', x: x - 2.5 * k, y: y - k, width: 5 * k, height: 5 * k, rx: 1 }));
        g.appendChild(el('ellipse', { 'class': 'ny-glass', cx: x, cy: y + 10.5 * k, rx: 4.6 * k, ry: 7 * k, fill: color }));
        svg.appendChild(g);
        n++;
      }
    }
    host.appendChild(svg);
  }
  function garlands() {
    if (script.hasAttribute('data-page-garland') && !document.querySelector('.ny-page-garland')) {
      var page = document.createElement('div');
      page.className = 'ny-page-garland';
      page.setAttribute('data-ny-garland', '');
      page.setAttribute('aria-hidden', 'true');
      document.body.insertBefore(page, document.body.firstChild);
    }
    // Tizim içidagi yuqori panel: girlyanda uning pastki çetiga osiladi (barça sahifalarda)
    var nav = document.getElementById('mainNavbar');
    if (nav && !nav.querySelector('.ny-nav-garland')) {
      var hang = document.createElement('div');
      hang.className = 'ny-nav-garland';
      hang.setAttribute('data-ny-garland', '');
      hang.setAttribute('data-ny-small', '');
      hang.setAttribute('aria-hidden', 'true');
      nav.appendChild(hang);
    }
    all('[data-ny-garland]').forEach(drawGarland);
  }

  /* ───────── Qor ───────── */
  var snow = null; // { canvas, ctx, flakes, raf, sprites, ... }
  function weatherActive() {
    var w = root.getAttribute('data-weather');
    return !!w && w !== 'off';
  }
  function snowWanted() { return !!document.querySelector('[data-ny-root]') && !mqReduce.matches && !weatherActive() && stored(localStorage, SNOW_KEY) !== 'off'; }
  /* Ikki xil zarra: yumşoq dona va olti qirrali uçqun (yoruğ mavzuda ham qor ekani bilinib turadi) */
  function flakeSprites() {
    var light = isLight(), edge = light ? '140,172,212' : '225,236,250';
    var soft = document.createElement('canvas');
    soft.width = soft.height = 32;
    var g = soft.getContext('2d'), grad = g.createRadialGradient(16, 16, 0, 16, 16, 16);
    grad.addColorStop(0, 'rgba(255,255,255,1)');
    grad.addColorStop(0.55, 'rgba(' + edge + ',.9)');
    grad.addColorStop(1, 'rgba(' + edge + ',0)');
    g.fillStyle = grad;
    g.fillRect(0, 0, 32, 32);

    var crystal = document.createElement('canvas');
    crystal.width = crystal.height = 64;
    g = crystal.getContext('2d');
    g.translate(32, 32);
    g.lineCap = 'round';
    g.lineWidth = 2.6;
    g.strokeStyle = light ? 'rgba(112,148,196,.95)' : 'rgba(255,255,255,.95)';
    for (var i = 0; i < 6; i++) {
      g.save();
      g.rotate(i * TAU / 6);
      g.beginPath();
      g.moveTo(0, 0); g.lineTo(0, -27);
      g.moveTo(0, -13); g.lineTo(-6, -19);
      g.moveTo(0, -13); g.lineTo(6, -19);
      g.moveTo(0, -21); g.lineTo(-4, -25);
      g.moveTo(0, -21); g.lineTo(4, -25);
      g.stroke();
      g.restore();
    }
    return { soft: soft, crystal: crystal };
  }
  function makeFlake(anywhere) {
    var depth = Math.random(); // 0 — uzoq (kiçik, sekin), 1 — yaqin
    var light = isLight();
    // Yoruğ fonda yumşoq donalar deyarli körinmaydi — u yerda uçqunlar köproq
    var crystal = Math.random() < (light ? 0.42 : 0.14);
    return {
      x: rand(0, innerWidth), y: anywhere ? rand(-20, innerHeight) : rand(-60, -10),
      crystal: crystal, r: crystal ? rand(light ? 5 : 6, light ? 10 : 11) : 1.6 + depth * (light ? 2.2 : 3.4),
      vy: crystal ? rand(34, 58) : 22 + depth * 46, sway: rand(8, 26), phase: rand(0, TAU), freq: rand(0.4, 1.1),
      rot: rand(0, TAU), spin: rand(-0.6, 0.6),
      alpha: crystal ? rand(0.55, 0.85) : (light ? 0.35 : 0.4) + depth * (light ? 0.3 : 0.5)
    };
  }
  function snowCount() { return Math.round(Math.min(130, innerWidth * innerHeight / 1e6 * 80) * (snow ? snow.quality : 1)); }
  function fillFlakes() {
    var want = snowCount();
    while (snow.flakes.length < want) snow.flakes.push(makeFlake(true));
    snow.flakes.length = want;
  }
  function snowFrame(now) {
    if (!snow) return;
    snow.raf = requestAnimationFrame(snowFrame);
    var raw = (now - snow.last) / 1000;
    snow.last = now;
    if (raw <= 0 || raw > 0.25) return; // tab qaytganda sakrab ketmasin
    var dt = Math.min(raw, 0.05), ctx = snow.ctx, wind = Math.sin(now / 5200) * 14;
    ctx.clearRect(0, 0, innerWidth, innerHeight);
    for (var i = 0; i < snow.flakes.length; i++) {
      var f = snow.flakes[i];
      f.phase += f.freq * dt;
      f.y += f.vy * dt;
      f.x += (Math.cos(f.phase) * f.sway + wind) * dt;
      if (f.y > innerHeight + 12) snow.flakes[i] = f = makeFlake(false);
      if (f.x < -12) f.x = innerWidth + 12; else if (f.x > innerWidth + 12) f.x = -12;
      ctx.globalAlpha = f.alpha;
      if (f.crystal) {
        f.rot += f.spin * dt;
        ctx.save();
        ctx.translate(f.x, f.y);
        ctx.rotate(f.rot);
        ctx.drawImage(snow.sprites.crystal, -f.r, -f.r, f.r * 2, f.r * 2);
        ctx.restore();
      } else {
        ctx.drawImage(snow.sprites.soft, f.x - f.r, f.y - f.r, f.r * 2, f.r * 2);
      }
    }
    ctx.globalAlpha = 1;
    // Zaif qurilmada qor siyraklaşadi
    snow.ema += (raw - snow.ema) * 0.05;
    if (++snow.frames > 180 && snow.ema > 1 / 40 && snow.quality > 0.3) {
      snow.frames = 0;
      snow.quality *= 0.6;
      fillFlakes();
    }
  }
  function startSnow() {
    if (snow) return;
    var canvas = fullCanvas('nySnow');
    fit(canvas);
    snow = { canvas: canvas, ctx: canvas.getContext('2d'), flakes: [], raf: 0, sprites: flakeSprites(), last: performance.now(), ema: 1 / 60, frames: 0, quality: 1 };
    fillFlakes();
    if (!document.hidden) snow.raf = requestAnimationFrame(snowFrame);
  }
  function stopSnow() {
    if (!snow) return;
    cancelAnimationFrame(snow.raf);
    snow.canvas.remove();
    snow = null;
  }
  function syncSnow() {
    if (snowWanted()) startSnow(); else stopSnow();
    if (sleighWanted()) startSleigh(); else stopSleigh();
    // Bitta tugma qor va çanani birga boşqaradi
    var on = effectsOn();
    all('[data-ny-snow]').forEach(function (btn) {
      btn.hidden = mqReduce.matches;
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      btn.title = on ? 'Qorni öçiriş' : 'Qorni yoqiş';
    });
  }

  /* ───────── Çanada uçayotgan Qorbobo ─────────
     Ekran böylab tölqinsimon yöl bilan uçib ötadi, navbat bilan ikki tomonga; har uçinçi
     ötişda uzoqroqda (kiçik va xira). Orqasidan uçqun izi qoladi. */
  var sleigh = null;
  function effectsOn() { return stored(localStorage, SNOW_KEY) !== 'off'; }
  function sleighWanted() { return !!document.querySelector('[data-ny-root]') && !mqReduce.matches && effectsOn(); }
  /* Sof siluet (kinodagidek): hamma narsa töq şakl, çetida oy yoruği; faqat soqol, qalpoq hoşiyasi va
     oltin bezaklar oçiq rangda. Ranglar CSS özgaruvçilaridan (--ny-sil, --ny-rim, ...) olinadi.
     Oyoqlar ikki böğimli (son + boldir): çopiş haqiqiyroq çiqadi. Aylaniş markazi — har g ning (0,0) nuqtasi. */
  function deerSvg(x, y, opts) {
    var leg = function (lx, ly, cls) {
      return '<g transform="translate(' + lx + ' ' + ly + ')"><g class="ny-leg ' + cls + '">' +
        '<path class="ny-sil" d="M-3.4 -1L3.4 -1L2.1 18L-2.1 18Z"/>' +
        '<g transform="translate(0 17)"><g class="ny-shin"><path class="ny-sil" d="M-2 0L2 0L1.3 16L2.8 19.5L-1.7 19.5L-1.3 16Z"/></g></g>' +
        '</g></g>';
    };
    return '<g transform="translate(' + x + ' ' + y + ') scale(' + (opts.scale || 1) + ')" opacity="' + (opts.opacity || 1) + '"><g class="ny-deer" style="--d:' + (opts.delay || 0) + 's">' +
      leg(-27, 2, 'ny-leg-h') + leg(-20, 3, 'ny-leg-h ny-leg-2') + leg(21, 3, 'ny-leg-f') + leg(27, 2, 'ny-leg-f ny-leg-2') +
      '<path class="ny-sil" d="M-34 -9l-9 -6l4 9z"/>' +
      '<path class="ny-sil" d="M-35 -5C-37 -16 -23 -20 -6 -18C8 -17 20 -22 30 -18C38 -14 40 -2 34 6C24 12 6 9 -8 9C-20 10 -33 8 -35 -5Z"/>' +
      '<g class="ny-neck"><path class="ny-sil" d="M21 -15C25 -30 31 -40 39 -46C44 -50 52 -50 58 -46L68 -42C70.5 -40 69.5 -36.5 66 -36.6L54 -36C48 -34 44 -25 41 -10Z"/>' +
      '<path class="ny-sil" d="M43 -47l-10 -5l9 -1z"/>' +
      '<path class="ny-antler" d="M45 -49C41 -62 31 -70 18 -72M39 -60C37 -68 39 -74 43 -78M32 -67C28 -73 28 -79 31 -85M24 -71C18 -75 14 -80 14 -87M47 -50C51 -58 57 -62 63 -62"/>' +
      (opts.lead ? '<circle cx="68.5" cy="-39.5" r="6" fill="#ff4d4d" opacity=".35"/><circle cx="68.5" cy="-39.5" r="2.6" fill="#ff5a5a"/>' : '') + '</g>' +
      (opts.plain ? '' : '<path class="ny-strap" d="M24 -17L36 -4"/><circle class="ny-bell" cx="33" cy="-3" r="2.2"/>') +
      '</g></g>';
  }
  function sleighSvg() {
    var deer = '', xs = [306, 408, 510];
    // Har juftning narigi buğusi: biroz orqada, kiçikroq va xiraroq — çuqurlik hissi
    xs.forEach(function (x, i) { deer += deerSvg(x + 17, 88 - i * 2, { scale: 0.9, opacity: 0.42, delay: -0.13 * i - 0.21, plain: true }); });
    xs.forEach(function (x, i) { deer += deerSvg(x, 98 - i * 2, { delay: -0.13 * i, lead: i === 2 }); });
    return '<svg viewBox="0 0 600 172" xmlns="' + SVG + '" aria-hidden="true"><g class="ny-rig">' +
      '<path class="ny-rein" d="M192 84C240 76 300 84 334 84S410 80 436 82S500 78 538 80"/>' +
      '<path class="ny-rein" d="M232 98C250 96 262 98 272 98"/>' +
      deer +
      // Sovğalar qopi va ustidagi qutilar
      '<path class="ny-sil" d="M74 30l13 -7l8 13l-13 7z"/><path class="ny-sil" d="M94 30l12 2l-2 13l-12 -2z"/>' +
      '<path class="ny-sil" d="M62 70C50 52 58 34 78 34C80 30 92 30 94 35C112 38 116 58 106 78Z"/>' +
      '<path class="ny-strap" d="M77 35q9 4 18 0"/>' +
      // Qorbobo: odam nisbatidagi siluet. Bir qöli jilovda (vaqti-vaqti bilan silkitadi), ikkinçisi bilan qöl silkiydi
      '<g transform="translate(133 73)"><g class="ny-arm-wave"><path class="ny-limb" d="M0 0L-5 -23" stroke-width="6.4"/><circle class="ny-sil" cx="-5.6" cy="-26" r="3.7"/></g></g>' +
      '<path class="ny-sil ny-coat" d="M122 104C116 84 123 67 137 63C150 60 161 68 163 84L165 104Z"/>' +
      '<g transform="translate(150 75)"><g class="ny-arm-rein"><path class="ny-limb" d="M0 0L38 9" stroke-width="6.4"/><circle class="ny-sil" cx="41" cy="9.6" r="3.7"/></g></g>' +
      '<g transform="translate(146 62)"><g class="ny-head">' +
      '<path class="ny-limb" d="M-5 -28C-12 -34 -20 -31 -23 -24" stroke-width="5"/><circle class="ny-fur" cx="-23.6" cy="-21.5" r="3.6"/>' +
      '<path class="ny-sil ny-coat" d="M-8 -16C-8 -28 2 -32 9 -25L10 -16Z"/>' +
      '<circle class="ny-sil" cx="1" cy="-12" r="8.4"/>' +
      '<path class="ny-fur" d="M-8.5 -16.5L10.5 -18.5" stroke-width="3.6" fill="none" stroke-linecap="round"/>' +
      '<path class="ny-fur" d="M-5 -9C-5 5 6 8 11 1C13 -3 12 -7 11 -10C7 -5 -1 -5 -5 -9Z"/>' +
      '</g></g>' +
      // Çana
      '<path class="ny-sil" d="M48 92C40 60 56 44 72 50C70 70 78 96 110 100L176 100C194 100 204 92 210 76C216 62 233 62 233 76C233 85 226 87 222 82C216 104 204 128 176 130L96 130C66 130 52 114 48 92Z"/>' +
      '<path class="ny-trim" d="M72 50C70 70 78 96 110 100L176 100C194 100 204 92 210 76C216 62 233 62 233 76"/>' +
      '<path class="ny-runner" d="M86 130L82 156M170 130L174 156"/>' +
      '<path class="ny-runner" d="M42 138C32 152 44 158 58 158L198 158C222 158 238 148 240 126C240 118 232 116 229 122"/>' +
      '</g></svg>';
  }

  /* Har ötişda bitta harakat: tekis uçiş, şöng'iş, halqa (loop) yoki tezlaniş. Uzoqdagi ötişlar doim tekis. */
  var SLEIGH_MOVES = ['cruise', 'loop', 'swoop', 'dash', 'cruise', 'loop'];
  function sleighPass(first) {
    var W = innerWidth, H = innerHeight, far = !first && sleigh.count % 3 === 2;
    sleigh.count++;
    sleigh.w = Math.max(250, Math.min(500, W * 0.36)) * (far ? 0.55 : 1);
    sleigh.h = sleigh.w * (sleigh.image ? sleigh.ratio : 172 / 600);
    sleigh.dir = first ? 1 : -sleigh.dir;
    sleigh.speed = (W < 700 ? 74 : 112) * (far ? 0.6 : 1);
    sleigh.travel = 0;
    sleigh.total = W + sleigh.w + 60;
    sleigh.move = far ? 'cruise' : (first ? 'cruise' : SLEIGH_MOVES[Math.floor(Math.random() * SLEIGH_MOVES.length)]);
    sleigh.radius = Math.min(H * 0.17, 130);
    sleigh.baseY = sleigh.move === 'loop' ? rand(H * 0.42, H * 0.58) : rand(H * 0.1, H * 0.46);
    sleigh.amp = (sleigh.move === 'swoop' ? rand(70, 110) : rand(16, 38)) * (far ? 0.55 : 1);
    sleigh.waves = sleigh.move === 'swoop' ? 1 : rand(1.2, 2.2);
    sleigh.phase = sleigh.move === 'swoop' ? Math.PI : rand(0, TAU);
    sleigh.at = rand(0.36, 0.5);       // loop yoki tezlaniş boşlanadigan joy (yölning ulushi)
    sleigh.loop = -1;                  // -1: boşlanmagan, 0..TAU: halqa içida, 9: tugagan
    sleigh.boost = 0;
    sleigh.wait = first ? 1.2 : rand(1.5, 4);
    sleigh.drop = rand(2.5, 6);
    sleigh.far = far;
    sleigh.node.style.width = sleigh.w + 'px';
    sleigh.node.style.opacity = far ? 0.55 : 1;
    sleigh.node.style.visibility = 'hidden';
  }
  function sleighSpark(x, y) {
    if (sleigh.layer.childElementCount > 34) return;
    var dot = document.createElement('i'), size = rand(4, 9) * (sleigh.far ? 0.6 : 1);
    dot.className = 'ny-trail';
    dot.style.cssText = 'left:' + (x + rand(-6, 6)) + 'px;top:' + (y + rand(-6, 6)) + 'px;width:' + size + 'px;height:' + size + 'px';
    dot.addEventListener('animationend', function () { dot.remove(); });
    sleigh.layer.appendChild(dot);
  }
  /* Qopdan sovğa tuşib ketadi: aylanib pastga tuşadi va sönib yöqoladi */
  function sleighDrop(x, y) {
    var box = document.createElement('i');
    box.className = 'ny-drop';
    box.style.cssText = 'left:' + x + 'px;top:' + y + 'px;--dx:' + (-sleigh.dir * rand(30, 90)).toFixed(0) + 'px;--dy:' + Math.round(innerHeight * rand(0.3, 0.5)) + 'px;--rot:' + (rand(300, 620) * (Math.random() < 0.5 ? -1 : 1)).toFixed(0) + 'deg';
    box.addEventListener('animationend', function () { box.remove(); });
    sleigh.layer.appendChild(box);
    for (var i = 0; i < 4; i++) sleighSpark(x, y);
  }
  function sleighFrame(now) {
    if (!sleigh) return;
    sleigh.raf = requestAnimationFrame(sleighFrame);
    var dt = Math.max(0, Math.min((now - sleigh.last) / 1000, 0.05));
    sleigh.last = now;
    if (sleigh.wait > 0) { sleigh.wait -= dt; return; }

    var progress = sleigh.travel / sleigh.total, lx = 0, ly = 0, extraRot = 0, speedMul = 1, trailEvery = 0.1;
    if (sleigh.move === 'loop' && sleigh.loop < TAU && progress >= sleigh.at) {
      // Halqa: oldinga harakat töxtaydi, çana aylana böylab bir marta aylanib çiqadi
      sleigh.loop = Math.max(0, sleigh.loop) + dt * TAU / 2.8;
      var th = Math.min(TAU, sleigh.loop);
      lx = sleigh.radius * Math.sin(th) * sleigh.dir;
      ly = -sleigh.radius * (1 - Math.cos(th));
      extraRot = -th * 57.3;
      speedMul = 0;
      trailEvery = 0.05;
      if (th >= TAU) sleigh.loop = 9;
    } else if (sleigh.move === 'dash' && progress >= sleigh.at && sleigh.boost < 1.3) {
      sleigh.boost += dt;
      speedMul = 2.4;
      trailEvery = 0.04;
    }
    sleigh.travel += sleigh.speed * speedMul * dt;
    if (sleigh.travel > sleigh.total) { sleighPass(false); return; }

    var angle = sleigh.travel / sleigh.total * sleigh.waves * TAU + sleigh.phase;
    var y = sleigh.baseY + Math.sin(angle) * sleigh.amp + ly;
    var slope = speedMul ? Math.cos(angle) * sleigh.amp * sleigh.waves * TAU / sleigh.total : 0;
    var x = (sleigh.dir > 0 ? sleigh.travel - sleigh.w - 30 : innerWidth + 30 - sleigh.travel) + lx;
    var rot = (Math.atan(slope) * 57.3 + extraRot) * sleigh.dir;
    sleigh.node.style.visibility = 'visible';
    sleigh.node.style.transform = 'translate3d(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px,0) rotate(' + rot.toFixed(2) + 'deg) scaleX(' + sleigh.dir + ')';

    sleigh.trail -= dt;
    if (sleigh.trail <= 0) {
      sleigh.trail = trailEvery;
      sleighSpark(x + sleigh.w * (sleigh.dir > 0 ? 0.08 : 0.92), y + sleigh.h * 0.86);
    }
    if (!sleigh.far && speedMul === 1) {
      sleigh.drop -= dt;
      if (sleigh.drop <= 0 && x > 40 && x < innerWidth - sleigh.w - 40) {
        sleigh.drop = rand(5, 10);
        sleighDrop(x + sleigh.w * (sleigh.dir > 0 ? 0.14 : 0.86), y + sleigh.h * 0.3);
      }
    }
  }
  function startSleigh() {
    if (sleigh) return;
    var layer = document.createElement('div');
    layer.id = 'nySleighLayer';
    layer.setAttribute('aria-hidden', 'true');
    // Landingda matn ortida (3D sahna ustida), tizim içida kontent ustidan, lekin bosişlarga xalaqit bermaydi
    if (document.getElementById('gl')) layer.className = 'ny-behind';
    var node = document.createElement('div');
    node.className = 'ny-sleigh';
    sleigh = { layer: layer, node: node, raf: 0, last: performance.now(), count: 0, dir: 1, trail: 0, image: false, ratio: 172 / 600 };
    // Tayyor rasm berilgan bölsa (static/effects/santa-sleigh.*) — çizilgan siluet örniga şu işlatiladi
    var src = script.getAttribute('data-sleigh-image');
    if (src) {
      var img = new Image();
      img.alt = '';
      img.decoding = 'async';
      img.onload = function () {
        if (!sleigh || sleigh.node !== node) return;
        sleigh.image = true;
        sleigh.ratio = img.naturalHeight / img.naturalWidth;
        node.textContent = '';
        node.classList.add('ny-sleigh-img');
        node.appendChild(img);
        sleigh.h = sleigh.w * sleigh.ratio;
      };
      img.src = src;
    }
    node.innerHTML = '<i class="ny-halo-moon"></i>' + sleighSvg();
    layer.appendChild(node);
    document.body.appendChild(layer);
    sleighPass(true);
    sleigh.raf = requestAnimationFrame(sleighFrame);
  }
  function stopSleigh() {
    if (!sleigh) return;
    cancelAnimationFrame(sleigh.raf);
    sleigh.layer.remove();
    sleigh = null;
  }

  /* ───────── Salyut ───────── */
  var fireworksOn = false;
  var FIRE = ['#fde68a', '#fbbf24', '#f472b6', '#a78bfa', '#22d3ee', '#a3e635', '#ff5a5f', '#ffffff'];
  function fireworks(rockets) {
    if (fireworksOn || mqReduce.matches) return;
    fireworksOn = true;
    var canvas = fullCanvas('nyFireworks'), ctx = canvas.getContext('2d');
    fit(canvas);
    var parts = [], shells = [], last = performance.now(), clock = 0, next = 0, left = rockets || 10;
    var small = innerWidth < 700;
    function launch() {
      var x = rand(innerWidth * 0.12, innerWidth * 0.88);
      shells.push({ x: x, y: innerHeight + 10, px: x, py: innerHeight + 10, vx: rand(-30, 30), vy: -rand(0.62, 0.86) * innerHeight * 1.25,
        top: rand(innerHeight * 0.14, innerHeight * 0.46), color: FIRE[Math.floor(Math.random() * FIRE.length)] });
    }
    function burst(shell) {
      var alt = FIRE[Math.floor(Math.random() * FIRE.length)];
      var count = small ? 60 : 110, power = rand(190, 320) * (small ? 0.7 : 1);
      for (var k = 0; k < count; k++) {
        var a = TAU * k / count + rand(-0.06, 0.06), v = power * (k % 2 ? rand(0.85, 1) : rand(0.4, 0.7));
        parts.push({ x: shell.x, y: shell.y, px: shell.x, py: shell.y, vx: Math.cos(a) * v, vy: Math.sin(a) * v,
          life: rand(1.3, 2.1), age: 0, color: k % 3 ? shell.color : alt });
      }
    }
    function stroke(p, alpha, width) {
      ctx.globalAlpha = alpha;
      ctx.strokeStyle = p.color;
      ctx.lineWidth = width;
      ctx.beginPath(); ctx.moveTo(p.px, p.py); ctx.lineTo(p.x, p.y); ctx.stroke();
    }
    function frame(now) {
      var dt = Math.max(0, Math.min((now - last) / 1000, 0.05));
      last = now;
      clock += dt;
      if (left > 0 && clock >= next) { left--; launch(); next = clock + rand(0.28, 0.62); }
      // Iz qoldirib söniş
      ctx.globalCompositeOperation = 'destination-out';
      ctx.globalAlpha = 1;
      ctx.fillStyle = 'rgba(0,0,0,.14)';
      ctx.fillRect(0, 0, innerWidth, innerHeight);
      ctx.globalCompositeOperation = isLight() ? 'source-over' : 'lighter';
      ctx.lineCap = 'round';
      var i, p;
      for (i = shells.length - 1; i >= 0; i--) {
        p = shells[i];
        p.px = p.x; p.py = p.y;
        p.vy += 260 * dt;
        p.x += p.vx * dt; p.y += p.vy * dt;
        stroke(p, 0.9, 2.4);
        if (p.y <= p.top || p.vy >= -40) { shells.splice(i, 1); burst(p); }
      }
      for (i = parts.length - 1; i >= 0; i--) {
        p = parts[i];
        p.age += dt;
        if (p.age >= p.life) { parts.splice(i, 1); continue; }
        p.px = p.x; p.py = p.y;
        p.vx *= 1 - 1.4 * dt; p.vy = p.vy * (1 - 1.4 * dt) + 130 * dt;
        p.x += p.vx * dt; p.y += p.vy * dt;
        var k = 1 - p.age / p.life;
        stroke(p, Math.min(1, k * 1.6), 1.4 + k * 2.4);
      }
      ctx.globalAlpha = 1;
      if (parts.length || shells.length || left > 0) requestAnimationFrame(frame);
      else { canvas.remove(); fireworksOn = false; }
    }
    requestAnimationFrame(frame);
  }

  /* ───────── Sanoq ───────── */
  var timer = 0;
  function pad(n) { return n < 10 ? '0' + n : '' + n; }
  function setPhase(phase) {
    all('[data-ny-root]').forEach(function (node) { node.setAttribute('data-ny-phase', phase); });
  }
  function put(key, value) {
    all('[data-ny="' + key + '"]').forEach(function (node) {
      if (node.textContent === value) return;
      node.textContent = value;
      if (key === 's' && !mqReduce.matches) {
        node.classList.remove('ny-tick');
        void node.offsetWidth; // animatsiyani qayta işga tuşiriş
        node.classList.add('ny-tick');
      }
    });
  }
  function tick() {
    clearTimeout(timer);
    var left = TARGET - Date.now();
    if (!(left > 0)) {
      var wasCounting = !!document.querySelector('[data-ny-root][data-ny-phase="before"]');
      setPhase('after');
      if (wasCounting) celebrate(true);
      return;
    }
    var sec = Math.floor(left / 1000);
    put('d', '' + Math.floor(sec / 86400));
    put('h', pad(Math.floor(sec % 86400 / 3600)));
    put('m', pad(Math.floor(sec % 3600 / 60)));
    put('s', pad(sec % 60));
    timer = setTimeout(tick, 1000 - (Date.now() % 1000) + 20);
  }
  function celebrate(now) {
    var key = 'itcNewYearFireworks' + YEAR;
    if (!now && stored(sessionStorage, key)) return;
    store(sessionStorage, key, '1');
    setTimeout(function () { fireworks(now ? 16 : 9); }, now ? 0 : 2600);
  }
  function countUp(node) {
    var to = parseInt(node.getAttribute('data-ny-count'), 10) || 0;
    if (mqReduce.matches || to < 2) return;
    var t0 = performance.now(), dur = 1300;
    (function step(now) {
      var p = Math.max(0, Math.min(1, (now - t0) / dur)), e = 1 - Math.pow(1 - p, 4);
      node.textContent = Math.round(to * e);
      if (p < 1) requestAnimationFrame(step);
    })(t0);
  }

  /* ───────── Qorbobo sovğasi ───────── */
  function gift() {
    var block = document.querySelector('[data-ny-gift]'), dialog = document.querySelector('[data-ny-santa]');
    if (!block || !dialog) return;
    var busy = false, lastFocus = null;
    // Oyna sahifa içidagi blokda emas, body'da turişi kerak: animatsiyali (transform) ota-element
    // position:fixed ni öz çegarasi bilan çeklab qöyadi
    document.body.appendChild(dialog);
    var error = dialog.querySelector('[data-ny-gift-error]');
    var seenKey = 'itcNewYearGiftSeen' + new Date().toDateString();

    function show() {
      if (!dialog.hidden) return;
      lastFocus = document.activeElement;
      dialog.hidden = false;
      store(sessionStorage, seenKey, '1');
      var go = dialog.querySelector(dialog.getAttribute('data-state') === 'open' ? '.ny-s-open .ny-santa-go' : '.ny-s-ready .ny-santa-go');
      if (go) go.focus();
    }
    function hide() {
      if (busy) return;
      dialog.hidden = true;
      if (lastFocus && lastFocus.focus && document.contains(lastFocus) && lastFocus.offsetParent) lastFocus.focus();
    }
    function reveal(data) {
      all('[data-ny-gift-coins]').forEach(function (node) { node.textContent = data.coins; });
      block.setAttribute('data-state', 'done');
      dialog.setAttribute('data-state', 'open');
      var num = dialog.querySelector('.ny-won [data-ny-gift-coins]');
      if (num && !mqReduce.matches) {
        var t0 = performance.now(), dur = 1500;
        (function step(now) {
          var p = Math.max(0, Math.min(1, (now - t0) / dur)), e = 1 - Math.pow(1 - p, 4);
          num.textContent = Math.round(data.coins * e);
          if (p < 1) requestAnimationFrame(step);
        })(t0);
        // Kadrlar töxtab qolsa ham (fon tab) yakuniy son albatta körinadi
        setTimeout(function () { num.textContent = data.coins; }, dur + 300);
      }
      all('.nr-coin .v').forEach(function (node) { node.textContent = data.balance; });
      if (data.kind === 'new_year') setTimeout(function () { fireworks(14); }, 500);
      var done = dialog.querySelector('.ny-s-open .ny-santa-go');
      if (done) done.focus();
    }
    function open() {
      if (busy || block.getAttribute('data-state') === 'done') { show(); return; }
      show();
      busy = true;
      error.hidden = true;
      dialog.setAttribute('data-state', 'opening');
      all('[data-ny-gift-open]').forEach(function (btn) { btn.disabled = true; });
      var started = performance.now();
      fetch(block.getAttribute('data-url'), {
        method: 'POST', credentials: 'same-origin',
        headers: { 'X-CSRFToken': block.getAttribute('data-csrf'), 'X-Requested-With': 'XMLHttpRequest' }
      }).then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      }).then(function (data) {
        if (!data.ok) throw new Error('unavailable');
        // Quti kamida bir oz silkinsin — sovğa oçilayotgani sezilsin
        var wait = mqReduce.matches ? 0 : Math.max(0, 1100 - (performance.now() - started));
        setTimeout(function () { busy = false; reveal(data); }, wait);
      }).catch(function () {
        busy = false;
        dialog.setAttribute('data-state', 'ready');
        error.hidden = false;
      }).then(function () {
        all('[data-ny-gift-open]').forEach(function (btn) { btn.disabled = false; });
      });
    }

    all('[data-ny-gift-open]').forEach(function (btn) { btn.addEventListener('click', open); });
    all('[data-ny-santa-close]').forEach(function (btn) { btn.addEventListener('click', hide); });
    dialog.addEventListener('click', function (e) { if (e.target === dialog) hide(); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !dialog.hidden) hide(); });

    // Sahifaga kirganda Qorbobo özi çiqadi: kuniga bir marta, tanişuv turi boşlanayotgan bölsa xalaqit bermaydi
    var tour = document.querySelector('#stTourBoot[data-auto]');
    if (block.getAttribute('data-state') === 'ready' && !tour && !stored(sessionStorage, seenKey)) setTimeout(show, 1100);
  }

  /* ───────── Işga tuşiriş ───────── */
  function init() {
    garlands();
    syncSnow();
    tick();
    if (document.querySelector('[data-ny-root][data-ny-phase="after"]')) celebrate(false);
    all('[data-ny-count]').forEach(countUp);
    gift();
    all('[data-ny-fire]').forEach(function (btn) {
      btn.hidden = mqReduce.matches;
      btn.addEventListener('click', function () { fireworks(8); });
    });
    all('[data-ny-snow]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        store(localStorage, SNOW_KEY, effectsOn() ? 'off' : 'on');
        syncSnow();
      });
    });

    var resizeTimer = 0;
    addEventListener('resize', function () {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(function () {
        garlands();
        if (snow) { fit(snow.canvas); fillFlakes(); }
      }, 160);
    });
    document.addEventListener('visibilitychange', function () {
      if (snow) cancelAnimationFrame(snow.raf);
      if (document.hidden) return;
      if (snow) { snow.last = performance.now(); snow.raf = requestAnimationFrame(snowFrame); }
      tick(); // fon tabda taymer keçikadi — qaytganda darhol töğrilanadi
    });
    document.addEventListener('itc:weatherchange', syncSnow);
    mqReduce.addEventListener('change', syncSnow);
    new MutationObserver(function () { if (snow) snow.sprites = flakeSprites(); })
      .observe(root, { attributes: true, attributeFilter: ['data-theme', 'data-bs-theme'] });
  }

  window.ITCNewYear = { fireworks: fireworks, snow: function () { return !!snow; } };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
