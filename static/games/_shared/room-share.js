/* =============================================================
 * Xona havolasi va mehmon rejimi (şaxmat, şaşka uçun umumiy)
 *
 *   RoomShare.link(code)            -> https://sayt/games/<öyin>/r/<KOD>/
 *   RoomShare.render(el, code)      -> havola + "Yuboriş" / "Nusxalaş" / Telegram tugmalari
 *   RoomShare.guest                 -> true: öyinçi login qilmagan mehmon (?guest=1)
 *   RoomShare.guestMenu(menuEl, o)  -> mehmon uçun soddalaştirilgan menyu
 *   RoomShare.guestResult(statusEl) -> öyin oxirida "ro'yxatdan öting" taklifi
 *
 * Havolani olgan odam login qilmagan bölsa ham kiradi: faqat ismini yozadi
 * (server: games/guest_views.py, games/guest.py).
 * ============================================================= */
(function () {
  'use strict';
  const P = new URLSearchParams(location.search);
  const GAME = (P.get('game') || '').replace(/[^a-z0-9_-]/gi, '');
  const API = P.get('api_base') || '';
  let ORIGIN = location.origin;
  try { ORIGIN = new URL(API || '/', location.href).origin; } catch (_) {}
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const isGuest = P.get('guest') === '1';

  const css = `
  .rs-box { width: 100%; margin: 12px 0 4px; display: flex; flex-direction: column; gap: 8px; }
  .rs-link { display: flex; align-items: center; gap: 8px; padding: 10px 12px; border-radius: 12px; background: var(--surface-2, rgba(255,255,255,.06));
    border: 1px dashed var(--line-2, rgba(255,255,255,.18)); font: 600 13px/1.3 "JetBrains Mono", ui-monospace, monospace; text-align: left; cursor: pointer; }
  .rs-box .rs-link span { text-transform: none; letter-spacing: 0; font-size: 13px; font-weight: 600; color: var(--text, #e2e8f0); }
  .rs-link span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; flex: 1; }
  .rs-link i { color: var(--gold, #d9a24c); font-size: 18px; flex: none; }
  .rs-btns { display: grid; grid-template-columns: 1fr auto auto; gap: 8px; }
  .rs-btns .btn { min-height: 46px; }
  .rs-tg { background: #229ed9 !important; border-color: #229ed9 !important; color: #fff !important; padding: 0 14px; }
  .rs-note { font-size: 12.5px; color: var(--muted, #94a3b8); }
  .rs-note i { color: #22c55e; }
  body.guest-mode .mode-grid, body.guest-mode .quick-links, body.guest-mode #invites-box,
  body.guest-mode #gamify-slot, body.guest-mode .menu-hero > h1, body.guest-mode .menu-hero > p,
  body.guest-mode #result-links, body.guest-mode #btn-play-again, body.guest-mode .coin-banner { display: none !important; }
  .guest-card { padding: 22px 18px; border-radius: 20px; text-align: center; background: var(--surface, #111827); border: 1px solid var(--line, rgba(255,255,255,.08)); box-shadow: var(--shadow, none); }
  .guest-card .gc-ico { width: 64px; height: 64px; margin: 0 auto 10px; border-radius: 18px; display: grid; place-items: center; font-size: 30px; background: var(--gold-soft, rgba(217,162,76,.14)); color: var(--gold, #d9a24c); }
  .guest-card h2 { margin: 0 0 6px; font-size: 20px; }
  .guest-card p { margin: 0 0 14px; color: var(--muted, #94a3b8); font-size: 14px; }
  .guest-card .gc-err { margin: 0 0 12px; padding: 10px 12px; border-radius: 12px; background: var(--danger-soft, rgba(239,68,68,.12)); color: var(--danger, #f87171); font-size: 13.5px; }
  .guest-card a.btn, .guest-card a.btn:hover { color: var(--text, #e2e8f0); }
  .guest-card .btn-gold { color: #2a170a; }
  .guest-card .btn { width: 100%; min-height: 50px; margin-top: 8px; text-decoration: none; }
  .guest-cta { display: block; margin-top: 8px; font-weight: 700; color: var(--gold, #d9a24c); }
  `;
  const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);

  function link(code) { return `${ORIGIN}/games/${encodeURIComponent(GAME)}/r/${encodeURIComponent(code)}/`; }
  function shortLink(code) { return link(code).replace(/^https?:\/\//, ''); }

  function toastMsg(msg, icon) {
    if (typeof window.toast === 'function') return window.toast(msg, icon);
    const t = document.createElement('div');
    t.textContent = msg;
    t.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9999;padding:10px 16px;border-radius:12px;background:rgba(15,23,42,.94);color:#fff;font-weight:600;font-size:14px;max-width:92vw';
    document.body.appendChild(t); setTimeout(() => t.remove(), 2200);
  }

  function copy(text) {
    if (navigator.clipboard && window.isSecureContext !== false) {
      return navigator.clipboard.writeText(text).then(() => true, () => legacyCopy(text));
    }
    return Promise.resolve(legacyCopy(text));
  }
  function legacyCopy(text) {
    try {
      const ta = document.createElement('textarea');
      ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;opacity:0;top:0';
      document.body.appendChild(ta); ta.select(); ta.setSelectionRange(0, text.length);
      const ok = document.execCommand('copy'); ta.remove(); return ok;
    } catch (_) { return false; }
  }

  function inviteText(gameTitle) {
    return `Keling, ${gameTitle || 'öyin'} öynaymiz! Havolani oçing — ro'yxatdan ötiş şart emas, faqat ismingizni yozasiz:`;
  }

  async function share(code, gameTitle) {
    const url = link(code);
    if (navigator.share) {
      try { await navigator.share({ title: gameTitle || 'Öyin', text: inviteText(gameTitle), url }); return; }
      catch (e) { if (e && e.name === 'AbortError') return; }
    }
    const ok = await copy(url);
    toastMsg(ok ? 'Havola nusxalandi — döstingizga yuboring' : url, ok ? 'bi-clipboard-check' : 'bi-link-45deg');
  }

  function render(el, code, gameTitle) {
    if (!el) return;
    if (!code) { el.innerHTML = ''; el.classList.add('hidden'); return; }
    el.classList.remove('hidden');
    el.classList.add('rs-box');
    const url = link(code);
    const tg = `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent(inviteText(gameTitle))}`;
    el.innerHTML = `
      <div class="rs-link" role="button" tabindex="0" title="Nusxalaş"><i class="bi bi-link-45deg"></i><span>${esc(shortLink(code))}</span></div>
      <div class="rs-btns">
        <button class="btn btn-gold rs-share" type="button"><i class="bi bi-share-fill"></i> Havolani yuboriş</button>
        <button class="btn btn-ghost rs-copy" type="button" aria-label="Havolani nusxalaş" title="Nusxalaş"><i class="bi bi-clipboard"></i></button>
        <a class="btn rs-tg" href="${esc(tg)}" target="_blank" rel="noopener" aria-label="Telegram orqali yuboriş" title="Telegram"><i class="bi bi-telegram"></i></a>
      </div>
      <div class="rs-note"><i class="bi bi-check-circle-fill"></i> Döstingiz login qilmasdan ham kira oladi — faqat ismini yozadi.</div>`;
    const doCopy = () => copy(url).then(ok => toastMsg(ok ? 'Havola nusxalandi' : url, 'bi-clipboard-check'));
    el.querySelector('.rs-share').onclick = () => share(code, gameTitle);
    el.querySelector('.rs-copy').onclick = doCopy;
    const lk = el.querySelector('.rs-link');
    lk.onclick = doCopy;
    lk.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); doCopy(); } };
  }

  // Mehmon menyusi: faqat "xonaga qaytiş" va "ro'yxatdan ötiş"
  function guestMenu(menuEl, opts) {
    if (!menuEl) return null;
    opts = opts || {};
    let card = menuEl.querySelector('.guest-card');
    if (!card) {
      card = document.createElement('section');
      card.className = 'guest-card';
      const hero = menuEl.querySelector('.menu-hero');
      if (hero && hero.nextSibling) hero.parentNode.insertBefore(card, hero.nextSibling); else menuEl.prepend(card);
    }
    card.innerHTML = `
      <div class="gc-ico"><i class="bi bi-person-badge"></i></div>
      <h2>Mehmon sifatida öynayapsiz</h2>
      <p>Döstingiz bergan havola orqali kirdingiz. Bot bilan öynaş, reyting va coin — faqat ro'yxatdan ötganlarga.</p>
      ${opts.error ? `<div class="gc-err"><i class="bi bi-exclamation-circle"></i> ${esc(opts.error)}</div>` : ''}
      ${opts.code ? `<button class="btn btn-gold gc-rejoin" type="button"><i class="bi bi-door-open-fill"></i> Xonaga qaytiş</button>` : ''}
      <a class="btn btn-ghost" href="${esc(ORIGIN)}/register/" target="_top"><i class="bi bi-person-plus-fill"></i> Ro'yxatdan ötiş — bepul</a>
      <a class="btn btn-ghost" href="${esc(ORIGIN)}/login/" target="_top"><i class="bi bi-box-arrow-in-right"></i> Akkauntga kiriş</a>`;
    const rj = card.querySelector('.gc-rejoin');
    if (rj && opts.onRejoin) rj.onclick = async () => {
      rj.disabled = true;
      const err = await opts.onRejoin();
      rj.disabled = false;
      if (err) guestMenu(menuEl, Object.assign({}, opts, { error: err }));
    };
    return card;
  }

  function guestResult(statusEl) {
    if (!statusEl) return;
    statusEl.className = 'submit-status';
    statusEl.innerHTML = `<i class="bi bi-person-badge"></i> Mehmon rejimi: natija saqlanmaydi.
      <a class="guest-cta" href="${esc(ORIGIN)}/register/" target="_top"><i class="bi bi-person-plus-fill"></i> Ro'yxatdan öting — ğalabalar, reyting va coin sizniki böladi</a>`;
  }

  if (isGuest) {
    const mark = () => document.body && document.body.classList.add('guest-mode');
    if (document.body) mark(); else document.addEventListener('DOMContentLoaded', mark);
  }

  window.RoomShare = { link, share, render, copy, guest: isGuest, guestMenu, guestResult, origin: ORIGIN };
})();
