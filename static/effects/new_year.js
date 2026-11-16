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
      if (scene && f.y > innerHeight - groundAt(f.x) + 2) { landFlake(f.x, f.r * 1.3); snow.flakes[i] = f = makeFlake(false); }
      else if (f.y > innerHeight + 12) snow.flakes[i] = f = makeFlake(false);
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
    if (scene) { drawDrift(ctx, dt); stepScene(dt); }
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
    startScene();
    if (!document.hidden) snow.raf = requestAnimationFrame(snowFrame);
  }
  function stopSnow() {
    if (!snow) return;
    cancelAnimationFrame(snow.raf);
    snow.canvas.remove();
    snow = null;
    stopScene();
  }

  /* ───────── Qişki manzara (ssenariy) ─────────
     1. Yoğgan qor pastda töplanadi — uyum sahifalar orasida saqlanadi (sessionStorage).
     2. Uyum ustida bolalar bir-biriga qor otişadi; yonida qor odam va çiroqli arça.
     3. Çana tepadan ötayotganda bolalar qöl silkiydi, Qorbobo ularga sovğa taşlaydi.
     4. Sovğa qorga tuşadi, uçqun soçadi, bolalar sakrab xursand böladi, yuraklar kötariladi. */
  var scene = null;
  var LEVEL_KEY = 'itcNySnowLevel', STEP = 6, GRAVITY = 380;
  var KID_COLORS = [
    { coat: '#d9283b', hat: '#1f6f4a', brim: '#f4f1e8', scarf: '#f2c53d', pants: '#27324d' },
    { coat: '#2f6fd1', hat: '#d9283b', brim: '#ffffff', scarf: '#e9eef8', pants: '#3a2c25' },
    { coat: '#f2a33a', hat: '#6d3fc2', brim: '#f4f1e8', scarf: '#d9283b', pants: '#2b3a2f' }
  ];
  function kidSvg(c) {
    return '<svg viewBox="0 0 60 90" aria-hidden="true">' +
      '<ellipse cx="30" cy="87" rx="15" ry="3" fill="#0b1830" opacity=".18"/>' +
      '<g class="k-body">' +
      '<path d="M22 62h7v19h-7z" fill="' + c.pants + '"/><path d="M31 62h7v19h-7z" fill="' + c.pants + '"/>' +
      '<path d="M19 80h11v6H18z" fill="#2b2118"/><path d="M30 80h11l2 6H30z" fill="#2b2118"/>' +
      '<g class="k-arm-b"><path d="M24 40L16 57" stroke="' + c.coat + '" stroke-width="7" stroke-linecap="round"/><circle cx="15.6" cy="58.5" r="3.6" fill="' + c.scarf + '"/></g>' +
      '<path d="M18 41C18 34 23 31 30 31C37 31 42 34 42 41L44 66H16Z" fill="' + c.coat + '"/>' +
      '<path d="M36 33C40 36 42 40 42 44L44 66H34Z" fill="#000" opacity=".16"/>' +
      '<path d="M30 38V64" stroke="#000" stroke-width="1" opacity=".2"/>' +
      '<path d="M16 64H44" stroke="#fff" stroke-width="3" opacity=".75" stroke-linecap="round"/>' +
      '<path d="M21 32C26 35 34 35 39 32L39 37C34 39 26 39 21 37Z" fill="' + c.scarf + '"/>' +
      '<path class="k-scarf" d="M34 36L40 49L35 50L31 37Z" fill="' + c.scarf + '"/>' +
      '<g class="k-head">' +
      '<circle cx="30" cy="22" r="10" fill="#f4c6a4"/><path d="M36 15C40 19 40 26 36 30" stroke="#d99a78" stroke-width="2" fill="none" opacity=".6"/>' +
      '<circle cx="25" cy="25.5" r="2.6" fill="#ef7f7f" opacity=".55"/><circle cx="35" cy="25.5" r="2.6" fill="#ef7f7f" opacity=".55"/>' +
      '<circle class="k-eye" cx="27" cy="21.5" r="1.25" fill="#1d140d"/><circle class="k-eye" cx="33.5" cy="21.5" r="1.25" fill="#1d140d"/>' +
      '<path class="k-smile" d="M27.3 26.4Q30 29 32.7 26.4" stroke="#7a2a24" stroke-width="1.4" fill="none" stroke-linecap="round"/>' +
      '<ellipse class="k-oh" cx="30" cy="27.3" rx="1.7" ry="2.1" fill="#7a2a24"/>' +
      '<path d="M19.6 20C19 10 24 5.5 30 5.5C36 5.5 41 10 40.4 20Z" fill="' + c.hat + '"/>' +
      '<path d="M24 8C26 13 26 17 25 20M30 6V20M36 8C34 13 34 17 35 20" stroke="#000" stroke-width="1" opacity=".18" fill="none"/>' +
      '<rect x="18.6" y="16.6" width="22.8" height="5.4" rx="2.7" fill="' + c.brim + '"/>' +
      '<circle class="k-pom" cx="30" cy="4.6" r="4.2" fill="' + c.brim + '"/>' +
      '</g>' +
      '<g class="k-arm"><path d="M36 40L44 56" stroke="' + c.coat + '" stroke-width="7" stroke-linecap="round"/><circle cx="44.6" cy="57.4" r="3.6" fill="' + c.scarf + '"/><circle class="k-ball" cx="46.5" cy="60.5" r="3.3" fill="#f7fbff" stroke="#c8d5ea" stroke-width=".8"/></g>' +
      '</g></svg>';
  }
  function snowmanSvg() {
    return '<svg viewBox="0 0 70 100" aria-hidden="true"><defs><radialGradient id="nySnowBall" cx=".38" cy=".32" r=".75"><stop offset="0" stop-color="#ffffff"/><stop offset=".7" stop-color="#e2eaf6"/><stop offset="1" stop-color="#a9bad6"/></radialGradient></defs>' +
      '<g class="sm-arm-l"><path d="M20 46L4 36M10 40L6 32" stroke="#5b3a21" stroke-width="2.4" stroke-linecap="round" fill="none"/></g>' +
      '<g class="sm-arm-r"><path d="M50 46L66 36M60 40L64 32" stroke="#5b3a21" stroke-width="2.4" stroke-linecap="round" fill="none"/></g>' +
      '<circle cx="35" cy="78" r="21" fill="url(#nySnowBall)"/><circle cx="35" cy="49" r="15.5" fill="url(#nySnowBall)"/><circle cx="35" cy="25" r="12" fill="url(#nySnowBall)"/>' +
      '<circle cx="35" cy="45" r="1.8" fill="#1b1b22"/><circle cx="35" cy="52" r="1.8" fill="#1b1b22"/><circle cx="35" cy="73" r="2" fill="#1b1b22"/>' +
      '<circle cx="31" cy="22.5" r="1.6" fill="#1b1b22"/><circle cx="39" cy="22.5" r="1.6" fill="#1b1b22"/>' +
      '<path d="M35 26L48 28.5L35 29.6Z" fill="#f08a24"/>' +
      '<path d="M30 31Q35 34 40 31" stroke="#1b1b22" stroke-width="1.4" fill="none" stroke-dasharray="1.2 2.2" stroke-linecap="round"/>' +
      '<path d="M23 35C30 39 40 39 47 35L47 40C40 43 30 43 23 40Z" fill="#d9283b"/><path class="sm-scarf" d="M41 39L46 52L41 53L38 40Z" fill="#d9283b"/>' +
      '<rect x="24" y="11" width="22" height="3.6" rx="1.4" fill="#1c1c24"/><rect x="28" y="0" width="14" height="12" rx="1.5" fill="#1c1c24"/><rect x="28" y="8" width="14" height="2.6" fill="#b3121f"/>' +
      '</svg>';
  }
  function treeSvg() {
    var lights = '', pts = [[24, 40], [36, 46], [28, 58], [40, 64], [20, 70], [32, 78], [44, 84], [18, 88], [30, 92]];
    var cols = ['#ff5a5f', '#ffc93c', '#4cc9f0', '#b388ff', '#3ddc84'];
    pts.forEach(function (pt, i) { lights += '<circle class="tr-light" style="--i:' + i + '" cx="' + pt[0] + '" cy="' + pt[1] + '" r="2.2" fill="' + cols[i % cols.length] + '"/>'; });
    return '<svg viewBox="0 0 60 112" aria-hidden="true"><defs><linearGradient id="nyTreeG" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#1f6b45"/><stop offset=".6" stop-color="#155234"/><stop offset="1" stop-color="#0b3320"/></linearGradient></defs>' +
      '<rect x="26" y="96" width="8" height="14" fill="#5b3a21"/>' +
      '<path d="M30 14L46 46H14Z" fill="url(#nyTreeG)"/><path d="M30 32L52 74H8Z" fill="url(#nyTreeG)"/><path d="M30 54L58 100H2Z" fill="url(#nyTreeG)"/>' +
      '<path d="M30 14L38 30C34 28 26 28 22 30Z" fill="#f4f8ff" opacity=".9"/><path d="M14 46C20 42 26 44 30 42C34 44 40 42 46 46" stroke="#f4f8ff" stroke-width="3" fill="none" stroke-linecap="round" opacity=".85"/>' +
      '<path d="M8 74C16 69 24 72 30 69C36 72 44 69 52 74M2 100C12 94 22 98 30 94C38 98 48 94 58 100" stroke="#f4f8ff" stroke-width="3.4" fill="none" stroke-linecap="round" opacity=".85"/>' +
      lights +
      '<g class="tr-star"><circle cx="30" cy="11" r="9" fill="#ffd76a" opacity=".35"/><path d="M30 3l2.4 5.2 5.6.6-4.2 3.8 1.2 5.6-5-2.9-5 2.9 1.2-5.6-4.2-3.8 5.6-.6z" fill="#ffd34d"/></g>' +
      '</svg>';
  }
  function sceneMax() { return innerWidth < 640 ? 34 : Math.min(76, innerHeight * 0.1); }
  function groundAt(x) {
    var h = scene.h, i = Math.max(0, Math.min(h.length - 1, Math.round(x / STEP)));
    return h[i];
  }
  function buildHeights(level) {
    var n = Math.ceil(innerWidth / STEP) + 2, h = new Array(n), seed = rand(0, 10);
    for (var i = 0; i < n; i++) {
      h[i] = Math.max(4, level + Math.sin(i * 0.09 + seed) * level * 0.2 + Math.sin(i * 0.027 + seed * 2) * level * 0.28);
    }
    return h;
  }
  function avgLevel() {
    var sum = 0;
    for (var i = 0; i < scene.h.length; i++) sum += scene.h[i];
    return sum / scene.h.length;
  }
  function landFlake(x, size) {
    var h = scene.h, i = Math.round(x / STEP), w = [0.12, 0.3, 0.55, 0.3, 0.12];
    for (var k = -2; k <= 2; k++) {
      var j = i + k;
      if (j >= 0 && j < h.length && h[j] < scene.max) h[j] += size * w[k + 2];
    }
  }
  function drawDrift(ctx, dt) {
    var h = scene.h, H = innerHeight, W = innerWidth, light = isLight(), i;
    scene.smooth -= dt;
    if (scene.smooth <= 0) {
      scene.smooth = 0.4;
      for (i = 1; i < h.length - 1; i++) h[i] = h[i] * 0.8 + (h[i - 1] + h[i + 1]) * 0.1;
    }
    ctx.beginPath();
    ctx.moveTo(-STEP, H + 4);
    ctx.lineTo(0, H - h[0]);
    for (i = 1; i < h.length; i++) {
      var px = (i - 1) * STEP, py = H - h[i - 1];
      ctx.quadraticCurveTo(px, py, (px + i * STEP) / 2, (py + H - h[i]) / 2);
    }
    ctx.lineTo(W + STEP, H + 4);
    ctx.closePath();
    var g = ctx.createLinearGradient(0, H - scene.max - 12, 0, H);
    g.addColorStop(0, '#ffffff');
    g.addColorStop(0.4, light ? '#eef3fb' : '#dbe5f5');
    g.addColorStop(1, light ? '#c4d2e8' : '#8496b8');
    ctx.save();
    ctx.shadowColor = light ? 'rgba(70,100,150,.35)' : 'rgba(190,215,255,.4)';
    ctx.shadowBlur = 16;
    ctx.fillStyle = g;
    ctx.fill();
    ctx.restore();
    ctx.strokeStyle = light ? 'rgba(110,140,190,.55)' : 'rgba(255,255,255,.95)';
    ctx.lineWidth = 1.4;
    ctx.stroke();
    // Koptok tuşgan joydagi çuqurçalar va tyubing izi
    for (i = 0; i < scene.marks.length; i++) {
      var mk = scene.marks[i], my = H - groundAt(mk.x) + 2;
      ctx.globalAlpha = Math.min(1, mk.life / 3) * 0.55;
      ctx.fillStyle = light ? '#9fb2d3' : '#7f93b8';
      ctx.beginPath(); ctx.ellipse(mk.x, my, mk.r, mk.r * 0.32, 0, 0, TAU); ctx.fill();
      ctx.globalAlpha *= 0.9; ctx.fillStyle = '#ffffff';
      ctx.beginPath(); ctx.ellipse(mk.x, my - mk.r * 0.25, mk.r * 0.8, mk.r * 0.18, 0, 0, TAU); ctx.fill();
    }
    ctx.globalAlpha = 1;
    // Qor ustidagi yiltiraşlar
    scene.clock += dt;
    for (i = 0; i < scene.glints.length; i++) {
      var gl = scene.glints[i], a = Math.max(0, Math.sin(scene.clock * gl.speed + gl.phase));
      if (a < 0.15) continue;
      var gx = gl.f * W, gy = H - groundAt(gx) + gl.d, r = 1.2 + a * 2.2;
      ctx.globalAlpha = a;
      ctx.fillStyle = light ? '#9fc3ff' : '#ffffff';
      ctx.beginPath();
      ctx.moveTo(gx, gy - r * 2); ctx.lineTo(gx + r * 0.4, gy); ctx.lineTo(gx, gy + r * 2); ctx.lineTo(gx - r * 0.4, gy); ctx.closePath();
      ctx.moveTo(gx - r * 2, gy); ctx.lineTo(gx, gy + r * 0.4); ctx.lineTo(gx + r * 2, gy); ctx.lineTo(gx, gy - r * 0.4); ctx.closePath();
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }
  function actor(kind, fx, w, h, html, sink) {
    var el = document.createElement('div');
    el.className = 'ny-actor ny-' + kind;
    el.style.width = w + 'px';
    el.style.height = h + 'px';
    el.innerHTML = html;
    scene.layer.appendChild(el);
    var a = { el: el, fx: fx, w: w, h: h, sink: sink, busy: 0, kind: kind };
    scene.actors.push(a);
    return a;
  }
  function act(a, cls, sec) {
    if (!a) return;
    a.el.classList.remove('throw', 'hit', 'wave', 'cheer', 'scoop', 'duck');
    void a.el.offsetWidth;
    a.el.classList.add(cls);
    a.busy = sec;
    clearTimeout(a.timer);
    a.timer = setTimeout(function () { a.el.classList.remove(cls); }, sec * 1000);
  }
  function actorX(a) { return a.fx * innerWidth; }
  function actorTop(a) { return innerHeight - groundAt(actorX(a)) - a.h + a.sink; }
  function puff(x, y, n, cls) {
    for (var i = 0; i < n; i++) {
      var p = document.createElement('i');
      p.className = cls;
      var ang = rand(0, TAU), dist = rand(10, cls === 'ny-spark' ? 46 : 18);
      p.style.cssText = 'left:' + x + 'px;top:' + y + 'px;--x:' + (Math.cos(ang) * dist).toFixed(1) + 'px;--y:' + (Math.sin(ang) * dist - (cls === 'ny-spark' ? 14 : 4)).toFixed(1) + 'px';
      p.addEventListener('animationend', function () { this.remove(); });
      scene.layer.appendChild(p);
    }
  }
  function hearts(x, y) {
    for (var i = 0; i < 4; i++) {
      var hrt = document.createElement('i');
      hrt.className = 'ny-heart';
      hrt.textContent = '♥';
      hrt.style.cssText = 'left:' + (x + rand(-30, 30)) + 'px;top:' + y + 'px;animation-delay:' + (i * 0.22).toFixed(2) + 's;--x:' + rand(-18, 18).toFixed(0) + 'px';
      hrt.addEventListener('animationend', function () { this.remove(); });
      scene.layer.appendChild(hrt);
    }
  }
  function throwBall() {
    var a = scene.kids[0], b = scene.kids[1];
    if (!a || !b) return;
    var from = Math.random() < 0.5 ? a : b, to = from === a ? b : a;
    if (from.busy > 0 || to.busy > 0) return;
    act(from, 'throw', 0.75);
    setTimeout(function () {
      if (!scene) return;
      var dir = actorX(to) > actorX(from) ? 1 : -1;
      var el = document.createElement('i');
      el.className = 'ny-ball';
      scene.layer.appendChild(el);
      // Har uçinçi-törtinçi koptok tegmaydi: nişon çetga og'ib qoçadi, koptok qorga tuşadi
      var miss = Math.random() < 0.32;
      if (miss) act(to, 'duck', 0.7);
      var hx = from.hand ? actorX(from) - from.w / 2 + from.hand[0] * from.w : actorX(from) + dir * 14;
      var hy = from.hand ? actorTop(from) + from.hand[1] * from.h : actorTop(from) + 30;
      scene.balls.push({ el: el, to: to, t: 0, dur: rand(0.7, 0.9), arc: rand(40, 70),
        x0: hx, y0: hy, miss: miss,
        x1: miss ? actorX(to) + dir * rand(30, 70) : actorX(to) - dir * to.w * 0.15,
        y1: miss ? innerHeight - groundAt(actorX(to) + dir * 50) + 2 : actorTop(to) + to.h * 0.32 });
    }, 380);
  }
  function stepScene(dt) {
    var H = innerHeight, i, a;
    for (i = 0; i < scene.actors.length; i++) {
      a = scene.actors[i];
      if (a.busy > 0) a.busy -= dt;
      if (a.roam) {
        // Qor otgaç joyini özgartiradi — çapdastlik bilan qoçadi
        a.roamIn -= dt;
        if (a.roamIn <= 0 && a.busy <= 0) { a.roamIn = rand(2.5, 5); a.tx = rand(a.roam[0], a.roam[1]); }
        var gap = a.tx - a.fx, stepX = Math.sign(gap) * Math.min(Math.abs(gap), dt * 0.035);
        a.fx += stepX;
        a.el.classList.toggle('walk', Math.abs(gap) > 0.002);
      }
      if (a.scoop) {
        a.scoopIn -= dt;
        if (a.scoopIn <= 0 && a.busy <= 0) {
          a.scoopIn = rand(1.6, 3);
          act(a, 'scoop', 0.9);
          (function (who) { setTimeout(function () { if (scene) puff(actorX(who) - who.w / 2 + who.hand[0] * who.w, actorTop(who) + who.h * 0.92, 6, 'ny-puff'); }, 350); })(a);
        }
      }
      if (a.slide) continue;
      if (a.dog) stepDog(a, dt);
      a.el.style.transform = 'translate3d(' + (actorX(a) - a.w / 2).toFixed(1) + 'px,' + (actorTop(a) - (a.hop || 0)).toFixed(1) + 'px,0)' + (a.flip ? ' scaleX(-1)' : '');
    }
    if (scene.kids.length > 1) {
      scene.throwIn -= dt;
      if (scene.throwIn <= 0) { scene.throwIn = rand(1.8, 3.6); throwBall(); }
    }
    for (i = scene.balls.length - 1; i >= 0; i--) {
      var bl = scene.balls[i];
      bl.t += dt / bl.dur;
      var k = Math.min(1, bl.t), bx = bl.x0 + (bl.x1 - bl.x0) * k, by = bl.y0 + (bl.y1 - bl.y0) * k - Math.sin(k * Math.PI) * bl.arc;
      bl.el.style.transform = 'translate3d(' + bx.toFixed(1) + 'px,' + by.toFixed(1) + 'px,0)';
      if (k >= 1) {
        bl.el.remove();
        scene.balls.splice(i, 1);
        puff(bx, by, 7, 'ny-puff');
        if (bl.miss) { addMark(bx, 9); if (scene.dog) chase(scene.dog, bx); }
        else act(bl.to, 'hit', 0.6);
      }
    }
    stepTube(dt);
    for (i = scene.marks.length - 1; i >= 0; i--) { scene.marks[i].life -= dt; if (scene.marks[i].life <= 0) scene.marks.splice(i, 1); }
    for (i = scene.gifts.length - 1; i >= 0; i--) {
      var gf = scene.gifts[i];
      if (!gf.landed) {
        gf.vy += GRAVITY * dt;
        gf.x += gf.vx * dt;
        gf.y += gf.vy * dt;
        gf.rot += gf.spin * dt;
        var floor = H - groundAt(gf.x) - gf.size * 0.55;
        if (gf.y >= floor) {
          gf.y = floor;
          if (gf.vy > 140 && !gf.bounced) { gf.vy = -gf.vy * 0.28; gf.vx *= 0.4; gf.spin *= 0.3; gf.bounced = true; }
          else { gf.landed = true; gf.rot = rand(-14, 14); landedGift(gf); }
        }
      } else {
        gf.y = H - groundAt(gf.x) - gf.size * 0.55 + gf.buried;
        gf.buried = Math.min(gf.size * 0.45, gf.buried + dt * 0.4);
      }
      gf.el.style.transform = 'translate3d(' + (gf.x - gf.size / 2).toFixed(1) + 'px,' + (gf.y - gf.size / 2).toFixed(1) + 'px,0) rotate(' + gf.rot.toFixed(1) + 'deg)';
    }
    scene.saveIn -= dt;
    if (scene.saveIn <= 0) { scene.saveIn = 3; store(sessionStorage, LEVEL_KEY, avgLevel().toFixed(1)); }
  }
  function addMark(x, r) { scene.marks.push({ x: x, r: r, life: 9 }); if (scene.marks.length > 40) scene.marks.shift(); }
  /* It: bolalar orasida yuguradi, tegmagan koptok yoki sovğa ortidan çopadi, vaqti-vaqti bilan sakraydi */
  function chase(d, x) { d.tx = Math.max(0.02, Math.min(0.32, x / innerWidth)); d.pause = 0; d.chasing = true; }
  function stepDog(d, dt) {
    var gap = d.tx - d.fx, speed = d.chasing ? 0.16 : 0.075;
    if (Math.abs(gap) > 0.004) {
      d.fx += Math.sign(gap) * Math.min(Math.abs(gap), dt * speed);
      d.flip = gap < 0;
      d.el.classList.add('run');
      d.kick -= dt;
      if (d.kick <= 0) { d.kick = 0.12; puff(actorX(d) - (d.flip ? -1 : 1) * d.w * 0.35, innerHeight - groundAt(actorX(d)) - 2, 2, 'ny-puff'); }
    } else {
      d.el.classList.remove('run');
      d.chasing = false;
      d.pause -= dt;
      if (d.pause <= 0) { d.pause = rand(0.4, 1.6); d.tx = rand(0.02, 0.3); }
    }
    // Sakraş (sovğa tuşganda yoki tasodifan)
    if (d.jumpT > 0) { d.jumpT += dt; d.hop = Math.max(0, Math.sin(d.jumpT / 0.5 * Math.PI)) * 34; if (d.jumpT > 0.5) { d.jumpT = 0; d.hop = 0; } }
    else if (Math.random() < dt * 0.06) d.jumpT = 0.01;
  }
  /* Tyubing: qizça qor uyumi böylab öngdan çapga sirpanib ötadi, orqasidan qor saçraydi */
  function stepTube(dt) {
    var tb = scene.tube;
    if (!tb) return;
    if (!tb.on) {
      tb.wait -= dt;
      if (tb.wait > 0) return;
      tb.on = true; tb.fx = 1.08; tb.el.style.display = ''; tb.waved = false;
    }
    tb.fx -= dt * tb.v;
    var x = actorX(tb), dx = 14, slope = (groundAt(x - dx) - groundAt(x + dx)) / (2 * dx);
    tb.spin += dt * 1.4;
    var rot = Math.atan(slope) * 57.3 + Math.sin(tb.spin) * 6;
    var bob = Math.abs(Math.sin(tb.spin * 2.2)) * 4;
    tb.el.style.transform = 'translate3d(' + (x - tb.w / 2).toFixed(1) + 'px,' + (actorTop(tb) - bob).toFixed(1) + 'px,0) rotate(' + rot.toFixed(1) + 'deg)';
    tb.spray -= dt;
    if (tb.spray <= 0) { tb.spray = 0.05; puff(x + tb.w * 0.4, innerHeight - groundAt(x) - 3, 2, 'ny-puff'); if (Math.random() < 0.3) addMark(x + tb.w * 0.2, 6); }
    if (!tb.waved && scene.kids.length && Math.abs(x - kidsCenter()) < 200) {
      tb.waved = true;
      scene.kids.forEach(function (k) { if (k.busy <= 0) act(k, 'wave', 1.6); });
    }
    if (tb.fx < -0.12) { tb.on = false; tb.wait = rand(16, 30); tb.el.style.display = 'none'; }
  }
  function kidsCenter() {
    if (!scene.kids.length) return innerWidth / 2;
    var sum = 0;
    scene.kids.forEach(function (k) { sum += actorX(k); });
    return sum / scene.kids.length;
  }
  function landedGift(gf) {
    puff(gf.x, gf.y, 12, 'ny-spark');
    puff(gf.x, gf.y + gf.size * 0.3, 8, 'ny-puff');
    if (scene.kids.length && Math.abs(gf.x - kidsCenter()) < 160) {
      scene.kids.forEach(function (k, n) { setTimeout(function () { if (scene) act(k, 'cheer', 2.6); }, n * 140); });
      if (scene.snowman) act(scene.snowman, 'cheer', 2.6);
      scene.extras.forEach(function (x) { act(x, 'cheer', 2.6); });
      if (scene.dog) { chase(scene.dog, gf.x); scene.dog.jumpT = 0.01; }
      hearts(gf.x, gf.y - 50);
    }
  }
  function makeSceneGift(x, y, vx) {
    var el = document.createElement('i'), size = innerWidth < 640 ? 16 : 20;
    el.className = 'ny-gbox ny-gbox-' + Math.floor(rand(0, 4));
    el.style.width = el.style.height = size + 'px';
    scene.layer.appendChild(el);
    scene.gifts.push({ el: el, x: x, y: y, vx: vx, vy: -40, rot: 0, spin: rand(-260, 260), size: size, landed: false, buried: 0 });
    // Uyumda köpi bilan 4 ta sovğa qoladi — eskisi sekin sönadi
    var landed = scene.gifts.filter(function (g) { return g.landed; });
    if (landed.length > 3) {
      var old = landed[0];
      old.el.classList.add('ny-gone');
      setTimeout(function () { old.el.remove(); }, 900);
      scene.gifts.splice(scene.gifts.indexOf(old), 1);
    }
  }
  var scenePublic = {
    // Çana sovğa taşlaşi kerakmi (qop x nuqtasida)
    wantsGift: function (sx) {
      if (!scene) return false;
      var c = scene.kids.length ? kidsCenter() : innerWidth / 2;
      return Math.abs(sx - c) < (scene.kids.length ? 190 : innerWidth * 0.2);
    },
    dropGift: function (sx, sy) {
      if (!scene) return;
      var tx = scene.kids.length ? kidsCenter() + rand(-36, 36) : sx + rand(-60, 60);
      var fall = Math.max(60, innerHeight - groundAt(tx) - sy);
      var t = (40 + Math.sqrt(1600 + 2 * GRAVITY * fall)) / GRAVITY;
      makeSceneGift(sx, sy, Math.max(-260, Math.min(260, (tx - sx) / t)));
      for (var i = 0; i < 5; i++) sleighSpark(sx, sy);
    },
    overhead: function (cx) {
      if (!scene || !scene.kids.length || scene.waved) return;
      if (Math.abs(cx - kidsCenter()) < 260) {
        scene.waved = true;
        scene.kids.forEach(function (k) { if (k.busy <= 0) act(k, 'wave', 1.8); });
      }
    },
    newPass: function () { if (scene) scene.waved = false; }
  };
  /* Haqiqiy fotosuratdagi bolalar va qor odam (static/effects/*.webp). hand — qöl joyi (ramkaga nisbatan ulush),
     face — qaysi tomonga qaragan (1 öngga, -1 çapga). */
  var ASSET_BASE = (script.src || '').replace(/new_year\.js.*$/, '');
  function photo(name) { return '<img src="' + ASSET_BASE + name + '.webp" alt="" draggable="false">'; }
  function photoActor(name, fx, h, ratio, sink, face, hand) {
    var a = actor('photo ny-' + name + (face < 0 ? ' ny-face-l' : ''), fx, h * ratio, h, photo(name), sink);
    a.face = face;
    a.hand = hand;
    return a;
  }
  function placeActors() {
    scene.actors.forEach(function (a) { a.el.remove(); clearTimeout(a.timer); });
    scene.actors = [];
    scene.kids = [];
    scene.snowman = null;
    scene.extras = [];
    scene.dog = null;
    scene.tube = null;
    var W = innerWidth, big = W >= 1200 ? 1.25 : 1;
    if (W >= 640) {
      var girl = photoActor('kid-girl', 0.045, 86 * big, 0.867, 7, 1, [0.5, 0.35]);
      var crouch = photoActor('kid-crouch', 0.115, 72 * big, 0.676, 6, 1, [0.82, 0.6]);
      var thrower = photoActor('kid-thrower', 0.235, 100 * big, 0.571, 7, -1, [0.06, 0.3]);
      thrower.roam = [0.205, 0.27]; thrower.tx = 0.235; thrower.roamIn = 3;
      crouch.scoop = true; crouch.scoopIn = 1.2;
      scene.kids = [crouch, thrower, girl];
      scene.snowman = photoActor('snowman', 0.895, 84 * big, 0.91, 9, 1, [0.5, 0.5]);
      scene.extras = [photoActor('kid-toddler', 0.845, 70 * big, 0.594, 6, 1, [0.5, 0.5])];
      var dog = photoActor('dog', 0.17, 54 * big, 0.856, 6, 1, [0.5, 0.5]);
      dog.dog = true; dog.tx = 0.17; dog.pause = 1; dog.kick = 0; dog.jumpT = 0; dog.hop = 0;
      scene.dog = dog;
      var tube = photoActor('kid-tube', 1.1, 66 * big, 1.157, 8, -1, [0.5, 0.5]);
      tube.slide = true; tube.on = false; tube.wait = 6; tube.v = 0.11; tube.spin = 0; tube.spray = 0;
      tube.el.style.display = 'none';
      scene.tube = tube;
      if (W >= 900) actor('tree', 0.965, 52 * big * 1.2, 98 * big * 1.2, treeSvg(), 10);
    } else {
      scene.snowman = photoActor('snowman', 0.84, 58, 0.91, 6, 1, [0.5, 0.5]);
    }
  }
  function startScene() {
    if (scene) return;
    var layer = document.createElement('div');
    layer.id = 'nyScene';
    layer.setAttribute('aria-hidden', 'true');
    document.body.appendChild(layer);
    var max = sceneMax(), saved = parseFloat(stored(sessionStorage, LEVEL_KEY)) || 0;
    scene = { layer: layer, actors: [], kids: [], snowman: null, balls: [], gifts: [], max: max,
      h: buildHeights(Math.max(12, Math.min(max * 0.92, saved || 12))), glints: [], clock: 0, smooth: 0,
      throwIn: 2.5, saveIn: 3, waved: false, marks: [], extras: [] };
    for (var i = 0; i < 26; i++) scene.glints.push({ f: rand(0, 1), d: rand(3, 14), phase: rand(0, TAU), speed: rand(0.8, 2.2) });
    placeActors();
  }
  function stopScene() {
    if (!scene) return;
    store(sessionStorage, LEVEL_KEY, avgLevel().toFixed(1));
    scene.actors.forEach(function (a) { clearTimeout(a.timer); });
    scene.layer.remove();
    scene = null;
  }
  function resizeScene() {
    if (!scene) return;
    var lvl = avgLevel();
    scene.max = sceneMax();
    scene.h = buildHeights(Math.min(scene.max * 0.92, lvl));
    placeActors();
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
  /* Rangli, soya-yoruğli çana (sovğa oynasidagi Qorbobo uslubida). Ranglar gradientlar bilan:
     baxmal qizil, oltin bezaklar, jigarrang buğular. Oyoqlar ikki böğimli (son + boldir) — çopiş haqiqiyroq.
     Aylaniş markazi — har g ning (0,0) nuqtasi (CSS: .ny-leg, .ny-shin, ...). */
  var SLEIGH_DEFS = '<defs>' +
    '<linearGradient id="nyDeerG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#b98351"/><stop offset=".55" stop-color="#8a5a33"/><stop offset="1" stop-color="#5a3a20"/></linearGradient>' +
    '<linearGradient id="nyDeerLeg" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#5e3d22"/><stop offset=".5" stop-color="#8a5a33"/><stop offset="1" stop-color="#4d321c"/></linearGradient>' +
    '<linearGradient id="nyBelly" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e8d2b0" stop-opacity="0"/><stop offset="1" stop-color="#ecd9bb"/></linearGradient>' +
    '<linearGradient id="nyAntler" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#a88a64"/><stop offset="1" stop-color="#efe1c4"/></linearGradient>' +
    '<linearGradient id="nySledRed" x1=".2" y1="0" x2=".8" y2="1"><stop offset="0" stop-color="#ff5a60"/><stop offset=".35" stop-color="#d21f2c"/><stop offset=".8" stop-color="#8e0d18"/><stop offset="1" stop-color="#5e0710"/></linearGradient>' +
    '<linearGradient id="nyGoldG" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#fff3b8"/><stop offset=".45" stop-color="#f1bf3a"/><stop offset="1" stop-color="#a06c0c"/></linearGradient>' +
    '<linearGradient id="nyCoatG" x1=".2" y1="0" x2=".8" y2="1"><stop offset="0" stop-color="#ff5d63"/><stop offset=".5" stop-color="#cf1d2a"/><stop offset="1" stop-color="#7a0a14"/></linearGradient>' +
    '<linearGradient id="nyFurG" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff"/><stop offset="1" stop-color="#c7d0e2"/></linearGradient>' +
    '<radialGradient id="nySkinG" cx=".45" cy=".4" r=".7"><stop offset="0" stop-color="#ffe0c8"/><stop offset="1" stop-color="#d9906d"/></radialGradient>' +
    '<radialGradient id="nySackG" cx=".35" cy=".3" r=".8"><stop offset="0" stop-color="#b98a5a"/><stop offset=".6" stop-color="#7e5530"/><stop offset="1" stop-color="#4c3019"/></radialGradient>' +
    '<radialGradient id="nyNoseG" cx=".4" cy=".35" r=".7"><stop offset="0" stop-color="#ffd0c8"/><stop offset=".45" stop-color="#ff3b3b"/><stop offset="1" stop-color="#a50e0e"/></radialGradient>' +
    '</defs>';
  function deerSvg(x, y, opts) {
    var leg = function (lx, ly, cls) {
      return '<g transform="translate(' + lx + ' ' + ly + ')"><g class="ny-leg ' + cls + '">' +
        '<path fill="url(#nyDeerLeg)" d="M-3.6 -2L3.6 -2L2.2 18L-2.2 18Z"/>' +
        '<g transform="translate(0 17)"><g class="ny-shin"><path fill="url(#nyDeerLeg)" d="M-2 0L2 0L1.3 15L-1.3 15Z"/>' +
        '<path fill="#2a1a0e" d="M-1.9 14.5L1.9 14.5L3 19.5L-2 19.5Z"/></g></g>' +
        '</g></g>';
    };
    return '<g transform="translate(' + x + ' ' + y + ') scale(' + (opts.scale || 1) + ')" opacity="' + (opts.opacity || 1) + '"><g class="ny-deer" style="--d:' + (opts.delay || 0) + 's">' +
      leg(-27, 2, 'ny-leg-h') + leg(-20, 3, 'ny-leg-h ny-leg-2') + leg(21, 3, 'ny-leg-f') + leg(27, 2, 'ny-leg-f ny-leg-2') +
      '<path fill="#f4ead8" d="M-34 -9l-9 -6l4 9z"/>' +
      '<path fill="url(#nyDeerG)" d="M-35 -5C-37 -16 -23 -20 -6 -18C8 -17 20 -22 30 -18C38 -14 40 -2 34 6C24 12 6 9 -8 9C-20 10 -33 8 -35 -5Z"/>' +
      '<path fill="url(#nyBelly)" d="M-30 2C-18 9 8 10 30 4C24 11 6 10 -8 10C-20 10 -28 7 -30 2Z"/>' +
      '<path d="M-28 -12C-14 -17 10 -17 26 -18" stroke="#d9a571" stroke-width="2" fill="none" opacity=".55" stroke-linecap="round"/>' +
      '<g class="ny-neck"><path fill="url(#nyDeerG)" d="M21 -15C25 -30 31 -40 39 -46C44 -50 52 -50 58 -46L68 -42C70.5 -40 69.5 -36.5 66 -36.6L54 -36C48 -34 44 -25 41 -10Z"/>' +
      '<path fill="#efe1c4" d="M27 -14C31 -24 36 -32 41 -36C40 -28 40 -20 41 -10Z" opacity=".55"/>' +
      '<path fill="#6e4628" d="M43 -47l-10 -5l9 -1z"/>' +
      '<path d="M45 -49C41 -62 31 -70 18 -72M39 -60C37 -68 39 -74 43 -78M32 -67C28 -73 28 -79 31 -85M24 -71C18 -75 14 -80 14 -87M47 -50C51 -58 57 -62 63 -62" stroke="url(#nyAntler)" stroke-width="2.8" fill="none" stroke-linecap="round" stroke-linejoin="round"/>' +
      '<circle cx="54" cy="-43.5" r="1.9" fill="#1a1006"/><circle cx="53.4" cy="-44.1" r=".6" fill="#fff"/>' +
      (opts.lead ? '<circle class="ny-nose-glow" cx="68.5" cy="-39.5" r="8" fill="#ff4d4d" opacity=".4"/><circle cx="68.5" cy="-39.5" r="3.2" fill="url(#nyNoseG)"/>' : '<circle cx="68" cy="-39.5" r="2.4" fill="#2a1a0e"/>') + '</g>' +
      // Abzal: qizil tasma va oltin qöngiroqlar
      '<path d="M24 -18L37 -3" stroke="#b3121f" stroke-width="5" stroke-linecap="round"/>' +
      '<path d="M-10 -18C-8 -6 -8 2 -10 9" stroke="#b3121f" stroke-width="4.5" stroke-linecap="round" fill="none"/>' +
      '<circle cx="31" cy="-10" r="2.4" fill="url(#nyGoldG)"/><circle cx="35" cy="-5" r="2.4" fill="url(#nyGoldG)"/><circle cx="-9" cy="-6" r="2.2" fill="url(#nyGoldG)"/>' +
      '</g></g>';
  }
  function sleighSvg() {
    var deer = '', xs = [306, 408, 510];
    // Har juftning narigi buğusi: biroz orqada, kiçikroq va xiraroq — çuqurlik hissi
    xs.forEach(function (x, i) { deer += deerSvg(x + 17, 88 - i * 2, { scale: 0.9, opacity: 0.55, delay: -0.13 * i - 0.21 }); });
    xs.forEach(function (x, i) { deer += deerSvg(x, 98 - i * 2, { delay: -0.13 * i, lead: i === 2 }); });
    return '<svg viewBox="0 0 600 172" xmlns="' + SVG + '" aria-hidden="true">' + SLEIGH_DEFS + '<g class="ny-rig">' +
      '<path d="M192 84C240 76 300 84 334 84S410 80 436 82S500 78 538 80" stroke="#7a1a1a" stroke-width="1.6" fill="none"/>' +
      '<path d="M232 98C250 96 262 98 272 98" stroke="#7a1a1a" stroke-width="1.6" fill="none"/>' +
      deer +
      // Sovğalar qopi va qutilar
      '<g transform="rotate(-12 80 30)"><rect x="70" y="20" width="18" height="16" rx="2" fill="#16a34a"/><rect x="77" y="20" width="4" height="16" fill="#fde68a"/></g>' +
      '<g transform="rotate(10 99 33)"><rect x="92" y="25" width="15" height="15" rx="2" fill="#2563eb"/><rect x="92" y="31" width="15" height="3.5" fill="#fde68a"/></g>' +
      '<path fill="url(#nySackG)" d="M62 70C50 52 58 34 78 34C80 30 92 30 94 35C112 38 116 58 106 78Z"/>' +
      '<path d="M70 50C74 60 76 68 74 76M88 42C92 54 94 66 92 78" stroke="#4c3019" stroke-width="1.6" opacity=".45" fill="none" stroke-linecap="round"/>' +
      '<path d="M77 35q9 4 18 0" stroke="#c99a3b" stroke-width="3" fill="none" stroke-linecap="round"/>' +
      // Qorbobo
      '<g transform="translate(133 73)"><g class="ny-arm-wave"><path d="M0 0L-5 -23" stroke="url(#nyCoatG)" stroke-width="7" stroke-linecap="round"/><circle cx="-5.2" cy="-22" r="3.6" fill="url(#nyFurG)"/><circle cx="-5.6" cy="-26.5" r="3.8" fill="#14532d"/></g></g>' +
      '<path fill="url(#nyCoatG)" d="M122 104C116 84 123 67 137 63C150 60 161 68 163 84L165 104Z"/>' +
      '<rect x="138" y="64" width="6" height="40" fill="url(#nyFurG)"/>' +
      '<g transform="translate(150 75)"><g class="ny-arm-rein"><path d="M0 0L38 9" stroke="url(#nyCoatG)" stroke-width="7" stroke-linecap="round"/><circle cx="36" cy="8.6" r="3.6" fill="url(#nyFurG)"/><circle cx="41" cy="9.6" r="3.8" fill="#14532d"/></g></g>' +
      '<g transform="translate(146 62)"><g class="ny-head">' +
      '<path d="M-5 -28C-12 -34 -20 -31 -23 -24" stroke="url(#nyCoatG)" stroke-width="5" fill="none" stroke-linecap="round"/><circle cx="-23.6" cy="-21.5" r="3.8" fill="url(#nyFurG)"/>' +
      '<path fill="url(#nyCoatG)" d="M-8 -16C-8 -28 2 -32 9 -25L10 -16Z"/>' +
      '<circle cx="1" cy="-12" r="8.4" fill="url(#nySkinG)"/>' +
      '<path d="M-8.5 -16.5L10.5 -18.5" stroke="url(#nyFurG)" stroke-width="4" fill="none" stroke-linecap="round"/>' +
      '<path fill="url(#nyFurG)" d="M-5 -9C-5 5 6 8 11 1C13 -3 12 -7 11 -10C7 -5 -1 -5 -5 -9Z"/>' +
      '<circle cx="5" cy="-13" r="1.1" fill="#1a1006"/><circle cx="8.6" cy="-9.6" r="2" fill="#e88a74"/>' +
      '</g></g>' +
      // Çana: baxmal qizil, oltin naqş va tagliklar
      '<path fill="url(#nySledRed)" d="M48 92C40 60 56 44 72 50C70 70 78 96 110 100L176 100C194 100 204 92 210 76C216 62 233 62 233 76C233 85 226 87 222 82C216 104 204 128 176 130L96 130C66 130 52 114 48 92Z"/>' +
      '<path d="M58 96C58 112 74 120 96 121L176 121C196 120 208 108 212 94" stroke="#5e0710" stroke-width="3" opacity=".45" fill="none" stroke-linecap="round"/>' +
      '<path d="M54 74C56 62 62 56 68 55" stroke="#ff8a8f" stroke-width="3" opacity=".5" fill="none" stroke-linecap="round"/>' +
      '<path d="M120 110c6 -8 14 -8 18 0c4 -8 12 -8 18 0M150 110c4 6 0 10 -6 8" stroke="url(#nyGoldG)" stroke-width="2" fill="none" stroke-linecap="round"/>' +
      '<path d="M72 50C70 70 78 96 110 100L176 100C194 100 204 92 210 76C216 62 233 62 233 76" stroke="url(#nyGoldG)" stroke-width="3" fill="none" stroke-linecap="round"/>' +
      '<path d="M86 130L82 156M170 130L174 156" stroke="url(#nyGoldG)" stroke-width="4" stroke-linecap="round"/>' +
      '<path d="M42 138C32 152 44 158 58 158L198 158C222 158 238 148 240 126C240 118 232 116 229 122" stroke="url(#nyGoldG)" stroke-width="4.5" fill="none" stroke-linecap="round"/>' +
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
    sleigh.gave = false;
    scenePublic.newPass();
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
      var sackX = x + sleigh.w * (sleigh.dir > 0 ? 0.14 : 0.86), sackY = y + sleigh.h * 0.3;
      if (scene) {
        scenePublic.overhead(x + sleigh.w / 2);
        if (!sleigh.gave && scenePublic.wantsGift(sackX)) { sleigh.gave = true; scenePublic.dropGift(sackX, sackY); }
      } else {
        sleigh.drop -= dt;
        if (sleigh.drop <= 0 && x > 40 && x < innerWidth - sleigh.w - 40) {
          sleigh.drop = rand(5, 10);
          sleighDrop(sackX, sackY);
        }
      }
    }
  }
  /* Haqiqiy çana surati (santa-sleigh.webp, 612×251) bölaklarga bölinadi: çana bilan Qorbobo va
     4 juft buğu. Har juft çopiş maromida navbat bilan kötarilib-tuşadi — surat "jonlanadi".
     Boşqa ölçamdagi rasm qöyilsa butunligiça işlatiladi. */
  var SLEIGH_CUT_W = 612, SLEIGH_CUT_H = 251;
  /* Bölaklar (asl rasm pikselida). Har juft buğu: tana + old oyoqlar + orqa oyoqlar (legY — qorin çizigi).
     Çana bölagidan Qorboboning kötarilgan qöli qirqib olinadi va yelkasi atrofida silkinadi. */
  var SLEIGH_PAIRS = [[138, 222, 186], [222, 345, 182], [345, 440, 166], [440, 612, 136]];
  var SANTA_HAND = [34, 80, 74, 130];   // x0, y0, x1, y1 — qöl va bilak
  function cropPiece(src, cls, x0, y0, x1, y1, box) {
    // box: bölak joylaşadigan ota-element (asl piksellarda) — foizlar şunga nisbatan
    var w = x1 - x0, h = y1 - y0, el = document.createElement('i');
    el.className = 'ny-cut ' + cls;
    el.style.cssText = 'left:' + ((x0 - box[0]) / (box[2] - box[0]) * 100).toFixed(3) + '%;top:' + ((y0 - box[1]) / (box[3] - box[1]) * 100).toFixed(3) + '%;' +
      'width:' + (w / (box[2] - box[0]) * 100).toFixed(3) + '%;height:' + (h / (box[3] - box[1]) * 100).toFixed(3) + '%;' +
      'background-image:url("' + src + '");background-size:' + (SLEIGH_CUT_W / w * 100).toFixed(3) + '% ' + (SLEIGH_CUT_H / h * 100).toFixed(3) + '%;' +
      'background-position:' + (SLEIGH_CUT_W === w ? 0 : x0 / (SLEIGH_CUT_W - w) * 100).toFixed(3) + '% ' + (SLEIGH_CUT_H === h ? 0 : y0 / (SLEIGH_CUT_H - h) * 100).toFixed(3) + '%';
    return el;
  }
  function sleighCut(src) {
    var stage = document.createElement('div'), full = [0, 0, SLEIGH_CUT_W, SLEIGH_CUT_H];
    stage.className = 'ny-sleigh-cut';
    // Çana va Qorbobo; qöl joyi kesib taşlanadi (clip-path) va alohida bölak bölib silkinadi
    var sled = document.createElement('div'), sledBox = [0, 0, SLEIGH_PAIRS[0][0], SLEIGH_CUT_H];
    sled.className = 'ny-cut-group ny-cut-sleigh';
    sled.style.cssText = 'left:0;width:' + (sledBox[2] / SLEIGH_CUT_W * 100).toFixed(3) + '%';
    var body = cropPiece(src, 'ny-cut-sled', 0, 0, sledBox[2], SLEIGH_CUT_H, sledBox);
    var hx0 = SANTA_HAND[0] / sledBox[2] * 100, hx1 = SANTA_HAND[2] / sledBox[2] * 100, hy0 = SANTA_HAND[1] / SLEIGH_CUT_H * 100, hy1 = SANTA_HAND[3] / SLEIGH_CUT_H * 100;
    body.style.clipPath = 'polygon(0 0,100% 0,100% 100%,0 100%,0 ' + hy1 + '%,' + hx0 + '% ' + hy1 + '%,' + hx0 + '% ' + hy0 + '%,' + hx1 + '% ' + hy0 + '%,' + hx1 + '% ' + hy1 + '%,0 ' + hy1 + '%)';
    sled.appendChild(body);
    sled.appendChild(cropPiece(src, 'ny-cut-hand', SANTA_HAND[0], SANTA_HAND[1], SANTA_HAND[2], SANTA_HAND[3], sledBox));
    stage.appendChild(sled);
    SLEIGH_PAIRS.forEach(function (pr, k) {
      var g = document.createElement('div'), box = [pr[0], 0, pr[1], SLEIGH_CUT_H], mid = Math.round((pr[0] + pr[1]) / 2);
      g.className = 'ny-cut-group ny-cut-deer';
      g.style.cssText = 'left:' + (pr[0] / SLEIGH_CUT_W * 100).toFixed(3) + '%;width:' + ((pr[1] - pr[0]) / SLEIGH_CUT_W * 100).toFixed(3) + '%;--d:' + (-0.07 * (SLEIGH_PAIRS.length - k)).toFixed(2) + 's';
      // Oyoq bölaklari qöşnisiga 10px kirib turadi — qiyşayganda tirqiş oçilmaydi
      g.appendChild(cropPiece(src, 'ny-leg-hind', Math.max(0, pr[0] - 10), pr[2] - 3, mid + 6, SLEIGH_CUT_H, box));
      g.appendChild(cropPiece(src, 'ny-leg-front', mid - 6, pr[2] - 3, Math.min(SLEIGH_CUT_W, pr[1] + 10), SLEIGH_CUT_H, box));
      g.appendChild(cropPiece(src, 'ny-deer-top', pr[0], 0, pr[1], pr[2], box));
      stage.appendChild(g);
    });
    return stage;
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
        node.appendChild(img.naturalWidth === SLEIGH_CUT_W ? sleighCut(src) : img);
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
    // Yopiş: X, "Rahmat" tugmasi yoki fon. Bitta tinglovçi — ustida nima turganidan qat'i nazar işlaydi
    dialog.addEventListener('click', function (e) {
      if (e.target === dialog || (e.target.closest && e.target.closest('[data-ny-santa-close]'))) hide();
    });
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
        if (snow) { fit(snow.canvas); fillFlakes(); resizeScene(); }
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

  window.ITCNewYear = { fireworks: fireworks, snow: function () { return !!snow; }, scene: scenePublic };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
