/* =============================================================
 * ŞAXMAT — LMS içidagi öyin (app.js)
 * Rejimlar: AI (easy/medium/hard), Multiplayer (casual/coin)
 * ============================================================= */

const params = new URLSearchParams(window.location.search);
const TOKEN    = params.get('token') || '';
const GAME     = params.get('game')  || 'shaxmat';
const API_BASE = params.get('api_base') || '';
const RETURN_URL = params.get('return_url') || '/';
const COMPETITION_ID = params.get('competition_id') || null;

const URLS = {
    verify:  `${API_BASE}/verify/`,
    result:  `${API_BASE}/result/`,
    mpFind:  `${API_BASE}/mp/find/`,
    mpState: `${API_BASE}/mp/state/`,
    mpPing:  `${API_BASE}/mp/ping/`,
    mpMove:  `${API_BASE}/mp/move/`,
    mpResign:`${API_BASE}/mp/resign/`,
};

let LMS_USER = null;

// ============== TEMA TIZIMI ==============
const THEME_KEY = 'shaxmat_theme';
const THEMES = ['wood', 'walnut', 'emerald', 'ocean', 'marble'];

function applyTheme(theme) {
    if (!THEMES.includes(theme)) theme = 'wood';
    document.body.setAttribute('data-theme', theme);
    localStorage.setItem(THEME_KEY, theme);
    document.querySelectorAll('.theme-swatch').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.theme === theme);
    });
}

function initThemePicker() {
    const saved = localStorage.getItem(THEME_KEY) || 'wood';
    applyTheme(saved);
    document.querySelectorAll('.theme-swatch').forEach(btn => {
        btn.addEventListener('click', () => applyTheme(btn.dataset.theme));
    });
}

// Sahifa yuklanganda darhol tema qöllanilsin (flash oldini oliş)
(function() {
    let t = localStorage.getItem(THEME_KEY) || 'wood';
    if (!THEMES.includes(t)) t = 'wood';
    document.body.setAttribute('data-theme', t);
})();

const $ = (id) => document.getElementById(id);
// Screen-reader announcer — pushes short status text into the live region (#sr-announcer)
function announce(text) { const el = $('sr-announcer'); if (el) el.textContent = text; }

// Brauzer fetch söroviga özi timeout qöymaydi. Javobsiz qolgan bitta polling
// sörovi keyingi pollingni, yuriş sörovi esa barça server reconcile'larini
// çeksiz töxtatib qöymasligi uçun multiplayer sörovlarini bekor qilamiz.
async function fetchWithTimeout(url, options, timeoutMs = 6000) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
        return await fetch(url, { ...options, signal: controller.signal });
    } finally {
        clearTimeout(timer);
    }
}

// Appends a move <li>, keeping a single 'latest' highlight on the most recent entry
function appendMoveLi(li) {
    const list = $('moves-list');
    const prev = list.lastElementChild;
    if (prev) prev.classList.remove('latest');
    li.classList.add('latest');
    list.appendChild(li);
    list.scrollTop = list.scrollHeight;
}
// Copies the move history (PGN-like plain text) to the clipboard for export/sharing
function copyMoveHistory() {
    const items = Array.from($('moves-list').children).map(li => li.textContent);
    const lines = [];
    for (let i = 0; i < items.length; i += 2) lines.push(`${i / 2 + 1}. ${items[i]}${items[i + 1] ? ' ' + items[i + 1] : ''}`);
    const text = lines.join('\n') || 'Yurişlar yöq';
    const btn = $('btn-copy-moves');
    const flash = () => {
        if (!btn) return;
        btn.classList.add('copied');
        btn.innerHTML = '<i class="bi bi-check-lg"></i>';
        setTimeout(() => { btn.classList.remove('copied'); btn.innerHTML = '<i class="bi bi-clipboard"></i>'; }, 1200);
    };
    if (navigator.clipboard?.writeText) {
        navigator.clipboard.writeText(text).then(flash).catch(flash);
    } else {
        flash();
    }
}

// Consecutive failed mp-state polls before we tell the player their connection may have dropped
let mpPollFailCount = 0;
const MP_POLL_FAIL_THRESHOLD = 2;
function showReconnectOverlay() {
    const overlay = $('wait-overlay');
    if (!overlay) return;
    $('wait-text').innerHTML = '<i class="bi bi-wifi-off"></i> Aloqa uzildi, qayta ulanmoqda...';
    overlay.classList.remove('hidden');
    overlay.classList.add('reconnecting');
    announce('Aloqa uzildi, qayta ulanişga harakat qilinmoqda');
}
function hideReconnectOverlay() {
    const overlay = $('wait-overlay');
    if (!overlay) return;
    overlay.classList.add('hidden');
    overlay.classList.remove('reconnecting');
}
// Token muddati tugaganda (HTTP 403) — jimgina "Raqib yurmoqda"da qotib qoliş
// örniga pollingni töxtatib, aniq xabar beramiz. Sahifa yangilansa yangi token
// olinadi va öyin davom etadi.
let _sessionExpired = false;
// Öz yurişimiz serverga yuborilayotgan qisqa payt. Şu paytda polling
// serverdagi (hali yangilanmagan) holatga qarab optimistik yurişimizni
// qaytarib yubormasligi uçun reconcile'ni töxtatamiz.
let _localMovePending = false;
function showSessionExpired() {
    if (_sessionExpired) return;
    _sessionExpired = true;
    if (pollInterval) clearInterval(pollInterval);
    const overlay = $('wait-overlay');
    if (overlay) {
        $('wait-text').innerHTML = "<i class=\"bi bi-hourglass-bottom\"></i> Sessiya muddati tugadi. Davom etiş uçun sahifani yangilang.";
        overlay.classList.remove('hidden');
        overlay.classList.remove('reconnecting');
    }
    announce('Sessiya muddati tugadi, sahifani yangilang');
}

const screens = {
    auth:   $('auth-screen'),
    menu:   $('menu-screen'),
    mm:     $('matchmaking-screen'),
    game:   $('game-screen'),
    result: $('result-screen'),
};
function showScreen(name) {
    Object.values(screens).forEach(s => s.classList.add('hidden'));
    screens[name].classList.remove('hidden');
}

// ============== LIGHT / DARK MODE ==============
const MODE_KEY        = 'shaxmat_mode';
const MODE_MANUAL_KEY = 'shaxmat_mode_manual';

function systemPrefersDark() {
    return window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches;
}
function resolveMode() {
    const saved = localStorage.getItem(MODE_KEY);
    if (saved === 'light' || saved === 'dark') return saved;
    return systemPrefersDark() ? 'dark' : 'light';
}
function applyMode(mode, manual) {
    mode = mode === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-mode', mode);
    if (manual) {
        localStorage.setItem(MODE_KEY, mode);
        localStorage.setItem(MODE_MANUAL_KEY, '1');
    }
    updateModeBtn(mode);
}
function updateModeBtn(mode) {
    const b = document.getElementById('menu-mode');
    if (!b) return;
    b.innerHTML = mode === 'dark' ? '<i class="bi bi-moon-stars-fill"></i>' : '<i class="bi bi-sun-fill"></i>';
    b.title = mode === 'dark' ? "Yorug' rejim" : 'Tungi rejim';
}
function toggleMode() {
    const next = document.documentElement.getAttribute('data-mode') === 'dark' ? 'light' : 'dark';
    applyMode(next, true);
}
window.addEventListener('message', e => {
    if (e && e.data && e.data.type === 'lms-theme') {
        if (localStorage.getItem(MODE_MANUAL_KEY) !== '1') {
            applyMode(e.data.theme === 'light' ? 'light' : 'dark', false);
        }
    }
});
applyMode(resolveMode(), false);
try { if (window.parent && window.parent !== window) window.parent.postMessage({ type: 'request-theme' }, '*'); } catch (_) {}

// ============== SOUND (WebAudio, default OFF) ==============
const SOUND_KEY = 'shaxmat_sound';
let SOUND_ON = localStorage.getItem(SOUND_KEY) === '1';
let audioCtx = null;

function ensureAudio() {
    if (!audioCtx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (AC) audioCtx = new AC();
    }
    if (audioCtx && audioCtx.state === 'suspended') audioCtx.resume().catch(() => {});
}

function beep(freq, dur = 0.08, type = 'sine', vol = 0.06, when = 0) {
    if (!SOUND_ON || !audioCtx) return;
    const t0 = audioCtx.currentTime + when;
    const osc = audioCtx.createOscillator();
    const gain = audioCtx.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, t0);
    gain.gain.setValueAtTime(0.0001, t0);
    gain.gain.exponentialRampToValueAtTime(vol, t0 + 0.012);
    gain.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);
    osc.connect(gain).connect(audioCtx.destination);
    osc.start(t0);
    osc.stop(t0 + dur + 0.02);
}

function playMove()    { if (!SOUND_ON) return; ensureAudio(); beep(330, 0.06, 'triangle', 0.05); }
function playCapture() { if (!SOUND_ON) return; ensureAudio(); beep(220, 0.09, 'sawtooth', 0.05); beep(150, 0.11, 'sawtooth', 0.04, 0.05); }
function playCheck()   { if (!SOUND_ON) return; ensureAudio(); beep(880, 0.1, 'square', 0.045); beep(1100, 0.1, 'square', 0.04, 0.09); }
function playWin()     { if (!SOUND_ON) return; ensureAudio(); [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => beep(f, 0.18, 'sine', 0.06, i * 0.1)); }
function playLose()    { if (!SOUND_ON) return; ensureAudio(); beep(196, 0.28, 'sawtooth', 0.05); beep(146.83, 0.34, 'sawtooth', 0.05, 0.12); }

function updateSoundBtn() {
    const btn = $('menu-sound');
    if (!btn) return;
    btn.classList.toggle('active', SOUND_ON);
    btn.setAttribute('aria-pressed', SOUND_ON ? 'true' : 'false');
    btn.innerHTML = SOUND_ON ? '<i class="bi bi-volume-up-fill"></i>' : '<i class="bi bi-volume-mute"></i>';
}

function toggleSound() {
    SOUND_ON = !SOUND_ON;
    localStorage.setItem(SOUND_KEY, SOUND_ON ? '1' : '0');
    updateSoundBtn();
    if (SOUND_ON) { ensureAudio(); playMove(); }
}

// ============== AI THINKING INDICATOR ==============
// AI qidiruvi sinxron (asosiy thread) — qiyin darajada ~9s gaça. Şuning uçun
// hisoblaşdan OLDIN "öylayapti" badge'ini körsatib, brauzerga uni çizişga
// imkon beramiz (setTimeout orqali yield), keyin oğir qidiruvni işga tuşiramiz.
function setAiThinking(on) {
    const t = $('turn-indicator');
    if (!t) return;
    t.classList.toggle('thinking', on);
    if (on) {
        const lvl = DIFFICULTY === 'hard' ? '⚡ super-grandmaster ' : (DIFFICULTY === 'medium' ? 'çuqur ' : '');
        t.innerHTML = `<span class="ai-spinner"></span> AI ${lvl}öylayapti...`;
    }
}

// ============== STATE ==============
let MODE = 'ai';
let DIFFICULTY = 'medium';
let PLAYER_COLOR = 'white';
let MP_MODE = 'casual';
let MP_WAGER = 0;
let MP_ANNULLED = null;   // server juda tez g'alabani bekor qilgan bo'lsa — sabab
let SERVICE_FEE_PCT = 15;   // coin tikilganda ğoliblikdan uşlanadigan xizmat haqi (%)
let OPPONENT = { name: 'AI', meta: 'Kompyuter' };
let MATCH_ID = null;
let COMP_INFO = null;     // musobaqa urinişlari holati

let board = [];
let selected = null;          // {r,c}
let possibleMoves = [];       // [{from,to,...}]
let currentTurn = 'white';
let moveHistory = [];         // {color, from, to, piece, captured, ...}
let timerInterval = null;
let pollInterval = null;
let mmInterval = null;
let gameStartTs = 0;
let resultSubmitted = false;
let lastSeenMoveCount = 0;
let enPassantTarget = null;   // {r,c} or null
let capturedByWhite = []; // black pieces eaten
let capturedByBlack = [];

// Piece unicode
const GLYPH = {
    white: { k:'♔', q:'♕', r:'♖', b:'♗', n:'♘', p:'♙' },
    black: { k:'♚', q:'♛', r:'♜', b:'♝', n:'♞', p:'♟' },
};
const VAL = { p:1, n:3, b:3, r:5, q:9, k:1000 };
// Taxtadagi köriniş: ikkala rang uçun bir xil (töldirilgan) şakl, rang CSS bilan beriladi.
// U+FE0E — emoji emas, matn köriniş (telefonlarda ♟ emoji bölib qolmasin).
const SOLID = { k:'\u265A', q:'\u265B', r:'\u265C', b:'\u265D', n:'\u265E', p:'\u265F' };
const pieceGlyph = (type) => SOLID[type] + '\uFE0E';

// Centipawn material values (AI eval uçun)
const CVAL = { p: 100, n: 320, b: 335, r: 500, q: 950, k: 20000 };

// Piece-square tables (oq tomon nuqtai nazaridan; qora uçun rowni mirror qilamiz)
const PST = {
    p: [
        [  0,  0,  0,  0,  0,  0,  0,  0],
        [ 50, 50, 50, 50, 50, 50, 50, 50],
        [ 10, 10, 20, 30, 30, 20, 10, 10],
        [  5,  5, 10, 27, 27, 10,  5,  5],
        [  0,  0,  0, 25, 25,  0,  0,  0],
        [  5, -5,-10,  0,  0,-10, -5,  5],
        [  5, 10, 10,-25,-25, 10, 10,  5],
        [  0,  0,  0,  0,  0,  0,  0,  0],
    ],
    n: [
        [-50,-40,-30,-30,-30,-30,-40,-50],
        [-40,-20,  0,  5,  5,  0,-20,-40],
        [-30,  5, 10, 15, 15, 10,  5,-30],
        [-30,  0, 15, 20, 20, 15,  0,-30],
        [-30,  5, 15, 20, 20, 15,  5,-30],
        [-30,  0, 10, 15, 15, 10,  0,-30],
        [-40,-20,  0,  0,  0,  0,-20,-40],
        [-50,-40,-30,-30,-30,-30,-40,-50],
    ],
    b: [
        [-20,-10,-10,-10,-10,-10,-10,-20],
        [-10,  0,  0,  0,  0,  0,  0,-10],
        [-10,  0,  5, 10, 10,  5,  0,-10],
        [-10,  5,  5, 10, 10,  5,  5,-10],
        [-10,  0, 10, 10, 10, 10,  0,-10],
        [-10, 10, 10, 10, 10, 10, 10,-10],
        [-10,  5,  0,  0,  0,  0,  5,-10],
        [-20,-10,-10,-10,-10,-10,-10,-20],
    ],
    r: [
        [  0,  0,  0,  0,  0,  0,  0,  0],
        [  5, 10, 10, 10, 10, 10, 10,  5],
        [ -5,  0,  0,  0,  0,  0,  0, -5],
        [ -5,  0,  0,  0,  0,  0,  0, -5],
        [ -5,  0,  0,  0,  0,  0,  0, -5],
        [ -5,  0,  0,  0,  0,  0,  0, -5],
        [ -5,  0,  0,  0,  0,  0,  0, -5],
        [  0,  0,  0,  5,  5,  0,  0,  0],
    ],
    q: [
        [-20,-10,-10, -5, -5,-10,-10,-20],
        [-10,  0,  0,  0,  0,  0,  0,-10],
        [-10,  0,  5,  5,  5,  5,  0,-10],
        [ -5,  0,  5,  5,  5,  5,  0, -5],
        [  0,  0,  5,  5,  5,  5,  0, -5],
        [-10,  5,  5,  5,  5,  5,  0,-10],
        [-10,  0,  5,  0,  0,  0,  0,-10],
        [-20,-10,-10, -5, -5,-10,-10,-20],
    ],
    k: [
        [-30,-40,-40,-50,-50,-40,-40,-30],
        [-30,-40,-40,-50,-50,-40,-40,-30],
        [-30,-40,-40,-50,-50,-40,-40,-30],
        [-30,-40,-40,-50,-50,-40,-40,-30],
        [-20,-30,-30,-40,-40,-30,-30,-20],
        [-10,-20,-20,-20,-20,-20,-20,-10],
        [ 20, 20,  0,  0,  0,  0, 20, 20],
        [ 20, 30, 10,  0,  0, 10, 30, 20],
    ],
};

// ============== AUTH ==============
function updateCompetitionReplay(data) {
    if (!COMPETITION_ID) return;
    const used = data.attempts_used, max = data.max_attempts, left = data.attempts_left;
    const allowRetry = COMP_INFO && COMP_INFO.allow_retry;
    const exhausted = (data.can_play === false) || (!allowRetry && typeof left === 'number' && left <= 0);
    const st = $('submit-status');
    if (exhausted) {
        st.innerHTML += `<br><i class="bi bi-trophy-fill"></i> Musobaqa urinişlari tugadi (${used}/${max}).`;
    } else if (typeof left === 'number') {
        st.innerHTML += `<br><i class="bi bi-info-circle"></i> Qolgan urinişlar: ${left}/${max}. Yangi uriniş uçun öyinlar sahifasidan qayta kiring.`;
    }
}

async function authenticate() {
    if (!TOKEN || !URLS.verify) return showAuthError('<i class="bi bi-lock-fill"></i> Taşqi token topilmadi. LMS orqali kiring.');
    try {
        const res = await fetch(URLS.verify, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, competition_id: COMPETITION_ID })
        });
        const data = await res.json();
        if (!res.ok || !data.ok) return showAuthError('<i class="bi bi-x-octagon-fill"></i> Auth xatosi: ' + (data.error || ''));
        LMS_USER = data.user;
        if (data.game && data.game.service_fee_percent != null) SERVICE_FEE_PCT = data.game.service_fee_percent;
        renderUserHeader();
        // Musobaqa rejimi: avtomatik AI Qiyin bilan boşlanadi
        if (COMPETITION_ID) {
            COMP_INFO = data.competition || null;
            if (COMP_INFO && COMP_INFO.can_play === false) {
                return showAuthError(`<i class="bi bi-trophy-fill"></i> Musobaqada urinişlar tugadi (${COMP_INFO.attempts_used}/${COMP_INFO.max_attempts}).`);
            }
            MODE = 'ai';
            DIFFICULTY = 'hard';
            OPPONENT = { name: 'AI', meta: "Qiyin (Musobaqa)" };
            PLAYER_COLOR = 'white';
            startGame();
        } else {
            showScreen('menu');
            initThemePicker();
        }
    } catch (e) { showAuthError('<i class="bi bi-wifi-off"></i> Tarmoq xatosi: ' + e.message); }
}
function showAuthError(msg) {
    $('auth-status').textContent = "Ulanişda xato";
    $('auth-spinner').classList.add('hidden');
    $('auth-error').classList.remove('hidden');
    $('auth-error').innerHTML = msg + `<br><br><a href="${RETURN_URL}" target="_top" style="color:#a5b4fc"><i class="bi bi-arrow-left-circle"></i> Öyinlarga qaytiş</a>`;
}
function renderUserHeader() {
    $('menu-user-name').textContent = LMS_USER.name || LMS_USER.username;
    $('menu-user-group').textContent = LMS_USER.group || '';
    const initial = (LMS_USER.name || LMS_USER.username || '?')[0].toUpperCase();
    $('menu-avatar').textContent = initial;
}

// ============== MENU EVENTS ==============
document.querySelectorAll('.diff-btn[data-mode="ai"]').forEach(btn => {
    btn.onclick = () => {
        MODE = 'ai';
        DIFFICULTY = btn.dataset.diff;
        OPPONENT = { name: 'AI', meta: { easy:"Oson", medium:"Örta", hard:"Qiyin" }[DIFFICULTY] };
        PLAYER_COLOR = 'white';
        startGame();
    };
});

function showConfirm({ title = "Tasdiqlaş", text = "?", icon = "bi-exclamation-triangle-fill", yes = "Ha", no = "Bekor" } = {}) {
    return new Promise((resolve) => {
        $('confirm-icon').innerHTML = `<i class="bi ${icon}"></i>`;
        $('confirm-title').textContent = title;
        $('confirm-text').textContent = text;
        $('confirm-yes').textContent = yes;
        $('confirm-no').textContent = no;
        const modal = $('confirm-modal');
        modal.classList.remove('hidden');
        const cleanup = (v) => {
            modal.classList.add('hidden');
            $('confirm-yes').onclick = null;
            $('confirm-no').onclick = null;
            modal.onclick = null;
            resolve(v);
        };
        $('confirm-yes').onclick = () => cleanup(true);
        $('confirm-no').onclick  = () => cleanup(false);
        modal.onclick = (e) => { if (e.target === modal) cleanup(false); };
    });
}

$('btn-find-casual').onclick = () => findMultiplayerMatch('casual', 0);
$('btn-find-coin').onclick   = async () => {
    const w = await askWager();
    if (w == null) return;
    findMultiplayerMatch('coin', w);
};
$('menu-fullscreen').onclick = toggleFullscreen;
if ($('menu-sound')) { updateSoundBtn(); $('menu-sound').onclick = toggleSound; }
if ($('menu-mode')) { updateModeBtn(document.documentElement.getAttribute('data-mode') || 'dark'); $('menu-mode').onclick = toggleMode; }
$('btn-cancel-mm').onclick = cancelMatchmaking;
$('btn-fullscreen').onclick = toggleFullscreen;
$('btn-resign').onclick = resignGame;
if ($('btn-copy-moves')) $('btn-copy-moves').onclick = copyMoveHistory;
$('btn-menu').onclick = async () => {
    const ok = await showConfirm({
        icon: "bi-arrow-left-circle", title: "Menyuga qaytasizmi?",
        text: "Joriy öyin taşlab ketiladi va natija yöqoladi.",
        yes: "Ha, qaytiş", no: "Davom etiş",
    });
    if (!ok) return;
    leaveGame();
    showScreen('menu');
};
$('btn-play-again').onclick = () => startGame();
$('btn-result-menu').onclick = () => showScreen('menu');
if ($('btn-back')) $('btn-back').href = RETURN_URL;

function askWager() {
    return new Promise((resolve) => {
        const modal = $('wager-modal');
        const input = $('wager-input');
        $('wager-balance').textContent = (LMS_USER && LMS_USER.coins != null) ? LMS_USER.coins : '—';
        modal.classList.remove('hidden');
        const presets = document.querySelectorAll('.wager-preset');

        // 15% xizmat haqi hisob-kitobini körsatuvçi funksiya
        function updateFeeInfo() {
            const n = parseInt(input.value, 10);
            const feeBox = $('wager-fee-info');
            if (!n || n < 1) { feeBox.style.display = 'none'; return; }
            const pot = n * 2;
            const fee = Math.floor(pot * SERVICE_FEE_PCT / 100);
            const payout = pot - fee;
            const netWin = payout - n;
            $('fee-pot').textContent = pot + ' coin';
            $('fee-amount').textContent = '-' + fee + ' coin';
            $('fee-payout').textContent = payout + ' coin';
            $('fee-net').textContent = '+' + netWin + ' coin sof yutuq';
            feeBox.style.display = 'block';
        }

        presets.forEach(b => b.onclick = () => { input.value = b.dataset.amount; updateFeeInfo(); });
        input.oninput = updateFeeInfo;
        $('wager-fee-info').style.display = 'none';
        input.value = '';

        const cleanup = (v) => {
            modal.classList.add('hidden');
            $('wager-confirm').onclick = null;
            $('wager-cancel').onclick = null;
            modal.onclick = null;
            presets.forEach(b => b.onclick = null);
            resolve(v);
        };
        $('wager-confirm').onclick = () => {
            const n = parseInt(input.value, 10);
            if (!n || n < 1) { input.focus(); return; }
            cleanup(n);
        };
        $('wager-cancel').onclick = () => cleanup(null);
        modal.onclick = (e) => { if (e.target === modal) cleanup(null); };
        setTimeout(() => input.focus(), 50);
    });
}

// Öyin boşlanganda töliq ekranga avtomatik ötiş. Brauzer buni faqat foydalanuvçi
// bosganda ruxsat beradi: menyu tugmalari bosilganda darhol, aks holda (musobaqa,
// multiplayer avtomatik boşlanişi) taxtaga birinçi bosişda bir marta urinamiz.
let _autoFsPending = false;
function enterFullscreen() {
    const el = document.documentElement;
    if (document.fullscreenElement || document.webkitFullscreenElement) return true;
    const req = el.requestFullscreen || el.webkitRequestFullscreen;
    if (!req) return false;
    try {
        const r = req.call(el);
        if (r && typeof r.catch === 'function') r.catch(() => {});
    } catch (_) { return false; }
    return true;
}
function autoFullscreen() {
    _autoFsPending = true;
    if (navigator.userActivation && !navigator.userActivation.isActive) return;  // bosiş yöq — keyinroq
    if (enterFullscreen()) _autoFsPending = false;
}
document.addEventListener('fullscreenchange', () => { if (document.fullscreenElement) _autoFsPending = false; });
if ($('board')) $('board').addEventListener('pointerdown', () => {
    if (_autoFsPending) { _autoFsPending = false; enterFullscreen(); }
}, true);

function toggleFullscreen() {
    const el = document.documentElement;
    if (!document.fullscreenElement) (el.requestFullscreen || el.webkitRequestFullscreen)?.call(el);
    else (document.exitFullscreen || document.webkitExitFullscreen)?.call(document);
}

// ============== BOARD ==============
function initBoard() {
    const back = ['r','n','b','q','k','b','n','r'];
    board = Array.from({ length: 8 }, () => Array(8).fill(null));
    for (let c = 0; c < 8; c++) {
        board[0][c] = { color: 'black', type: back[c], moved: false };
        board[1][c] = { color: 'black', type: 'p', moved: false };
        board[6][c] = { color: 'white', type: 'p', moved: false };
        board[7][c] = { color: 'white', type: back[c], moved: false };
    }
    enPassantTarget = null;
}

function startGame(initialState = null) {
    autoFullscreen();
    if (!initialState) initBoard(); else board = initialState.map(r => r.map(c => c ? {...c} : null));
    selected = null;
    possibleMoves = [];
    currentTurn = 'white';
    moveHistory = [];
    capturedByWhite = [];
    capturedByBlack = [];
    enPassantTarget = null;
    resultSubmitted = false;
    _endPauseStarted = false;
    if (_endPauseTimer) { clearInterval(_endPauseTimer); _endPauseTimer = null; }
    const _ovl = document.getElementById('end-pause-overlay'); if (_ovl) _ovl.remove();
    gameStartTs = Date.now();
    _gameSerial++;
    positionKeys = [];
    recordPosition();
    resetClocks();
    // Rangga qarab öyinçi kartoçkalari (oq/qora doira)
    $('player-self')?.classList.toggle('is-black', PLAYER_COLOR === 'black');
    $('player-opp')?.classList.toggle('is-black', PLAYER_COLOR !== 'black');

    if (COMPETITION_ID) {
        $('mode-pill').innerHTML = `<i class="bi bi-trophy-fill"></i> Musobaqa — AI Qiyin`;
        $('mode-pill').classList.add('competition-mode');
        $('btn-menu').style.display = 'none';
        const _again = $('btn-play-again'); if (_again) _again.style.display = 'none';
        const _rmenu = $('btn-result-menu'); if (_rmenu) _rmenu.style.display = 'none';
    } else if (MODE === 'ai') {
        $('mode-pill').innerHTML = `<i class="bi bi-robot"></i> AI (${OPPONENT.meta})`;
    } else {
        $('mode-pill').innerHTML = MP_MODE === 'coin'
            ? `<i class="bi bi-coin"></i> ${MP_WAGER} coin`
            : `<i class="bi bi-controller"></i> Şunçaki`;
    }
    $('player-name').textContent = LMS_USER.name || LMS_USER.username;
    $('player-meta').textContent = LMS_USER.group || (MODE === 'ai' ? 'Siz' : "Öquvçi");
    $('opp-name').textContent = OPPONENT.name;
    $('opp-meta').textContent = OPPONENT.meta || '';
    $('role-self').innerHTML = PLAYER_COLOR === 'white' ? '<i class="bi bi-square"></i>' : '<i class="bi bi-square-fill"></i>';
    $('role-opp').innerHTML  = PLAYER_COLOR === 'white' ? '<i class="bi bi-square-fill"></i>' : '<i class="bi bi-square"></i>';
    $('move-counter').textContent = '0';
    $('moves-list').innerHTML = '';
    updateCapturedDisplay();
    renderCoords();
    renderBoard();
    updateTurnUI();
    startTimer();

    showScreen('game');

    if (MODE === 'mp') {
        mpPollFailCount = 0;
        hideReconnectOverlay();
        lastSeenMoveCount = 0;
        startPolling();
    } else if (PLAYER_COLOR === 'black') {
        setTimeout(aiMove, 500);
    }
}

function renderCoords() {
    const files = PLAYER_COLOR === 'white' ? ['a','b','c','d','e','f','g','h'] : ['h','g','f','e','d','c','b','a'];
    const ranks = PLAYER_COLOR === 'white' ? ['8','7','6','5','4','3','2','1'] : ['1','2','3','4','5','6','7','8'];
    $('coords-top').innerHTML    = files.map(f => `<span>${f}</span>`).join('');
    $('coords-bottom').innerHTML = files.map(f => `<span>${f}</span>`).join('');
    $('coords-left').innerHTML   = ranks.map(r => `<span>${r}</span>`).join('');
    $('coords-right').innerHTML  = ranks.map(r => `<span>${r}</span>`).join('');
}
// Turnir soati: har tomon öz navbatida sarflagan vaqt
let sideMs = { white: 0, black: 0 };
let turnStartTs = 0;
let clockTurn = 'white';
function resetClocks() { sideMs = { white: 0, black: 0 }; turnStartTs = Date.now(); clockTurn = 'white'; }
function switchClock() {
    if (clockTurn === currentTurn) return;
    const now = Date.now();
    sideMs[clockTurn] += now - turnStartTs;
    turnStartTs = now;
    clockTurn = currentTurn;
}
function fmtClock(ms) {
    const s = Math.floor(ms / 1000);
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}
function renderClocks() {
    const frozen = resultSubmitted || _endPauseStarted;
    const live = (c) => sideMs[c] + (!frozen && c === clockTurn ? Date.now() - turnStartTs : 0);
    const opp = PLAYER_COLOR === 'white' ? 'black' : 'white';
    if ($('clock-self')) $('clock-self').textContent = fmtClock(live(PLAYER_COLOR));
    if ($('clock-opp')) $('clock-opp').textContent = fmtClock(live(opp));
    $('player-self')?.classList.toggle('on', !frozen && currentTurn === PLAYER_COLOR);
    $('player-opp')?.classList.toggle('on', !frozen && currentTurn !== PLAYER_COLOR);
}
function startTimer() {
    clearInterval(timerInterval);
    timerInterval = setInterval(() => {
        const s = Math.floor((Date.now() - gameStartTs) / 1000);
        $('timer').textContent = `${String(Math.floor(s/60)).padStart(2,'0')}:${String(s%60).padStart(2,'0')}`;
        renderClocks();
    }, 500);
}

// Baho şkalasi: kim ustunligi (pastki tomon — öyinçining rangi)
const EVAL_KEY = 'shaxmat_eval';
function updateEvalBar() {
    const fill = $('eval-fill');
    if (!fill) return;
    let cp = 0;
    try { cp = evaluate(board); } catch (_) { cp = 0; }
    const mine = PLAYER_COLOR === 'white' ? cp : -cp;
    const clamped = Math.max(-1000, Math.min(1000, mine));
    fill.style.height = (50 + clamped / 20) + '%';
    $('eval-num').textContent = (Math.abs(cp) / 100).toFixed(1);
    $('eval-bar').classList.toggle('flipped', mine < 0);
}
function applyEvalPref(on) {
    document.body.classList.toggle('eval-off', !on);
    const b = $('btn-eval-toggle');
    if (b) b.setAttribute('aria-pressed', on ? 'true' : 'false');
}
applyEvalPref(localStorage.getItem(EVAL_KEY) !== '0');
if ($('btn-eval-toggle')) $('btn-eval-toggle').onclick = () => {
    const on = document.body.classList.contains('eval-off');
    localStorage.setItem(EVAL_KEY, on ? '1' : '0');
    applyEvalPref(on);
};

const PIECE_NAMES = { p: 'piyoda', n: 'ot', b: 'fil', r: 'ladya', q: 'vazir', k: 'şoh' };
function renderBoard() {
    const el = $('board');
    const checkCell = isInCheck(board, currentTurn) ? findKing(board, currentTurn) : null;
    const last = moveHistory[moveHistory.length - 1];
    const orient = PLAYER_COLOR === 'white' ? 'w' : 'b';

    // Build 64 cells once (or rebuild only when orientation changes)
    if (el.dataset.orient !== orient || el.children.length !== 64) {
        el.innerHTML = '';
        el.dataset.orient = orient;
        for (let dr = 0; dr < 8; dr++) {
            for (let dc = 0; dc < 8; dc++) {
                const r = PLAYER_COLOR === 'white' ? dr : (7 - dr);
                const c = PLAYER_COLOR === 'white' ? dc : (7 - dc);
                const cell = document.createElement('div');
                cell.className = 'cell ' + ((r + c) % 2 === 0 ? 'light' : 'dark');
                cell.dataset.r = r; cell.dataset.c = c;
                cell.dataset.piece = '';
                cell.tabIndex = 0;
                cell.setAttribute('role', 'gridcell');
                cell.onclick = () => onCellClick(r, c);
                cell.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onCellClick(r, c); }
                });
                el.appendChild(cell);
            }
        }
    }

    // Update each cell in place — no wipe, no flash
    for (const cell of el.children) {
        const r = +cell.dataset.r;
        const c = +cell.dataset.c;

        // Compute target classes
        let cls = 'cell ' + ((r + c) % 2 === 0 ? 'light' : 'dark');
        if (selected && selected.r === r && selected.c === c) cls += ' selected';
        if (possibleMoves.some(m => m.to.r === r && m.to.c === c)) cls += ' hint';
        if (last && ((last.from.r === r && last.from.c === c) || (last.to.r === r && last.to.c === c))) cls += ' last-move';
        if (checkCell && checkCell.r === r && checkCell.c === c) cls += ' in-check';
        if (cell.className !== cls) cell.className = cls;

        // Update piece only when it actually changed
        const pc = board[r][c];
        const pieceCode = pc ? (pc.color[0] + pc.type) : '';
        if (cell.dataset.piece !== pieceCode) {
            cell.dataset.piece = pieceCode;
            const square = 'abcdefgh'[c] + (8 - r);
            if (pc) {
                let span = cell.firstElementChild;
                if (!span) {
                    span = document.createElement('span');
                    cell.appendChild(span);
                }
                span.className = 'piece-wrap ' + pc.color;
                span.textContent = pieceGlyph(pc.type);
                const colorLabel = pc.color === 'white' ? 'oq' : 'qora';
                cell.setAttribute('aria-label', `${square}, ${colorLabel} ${PIECE_NAMES[pc.type]}`);
            } else {
                if (cell.firstElementChild) cell.removeChild(cell.firstElementChild);
                cell.setAttribute('aria-label', `${square}, böş`);
            }
        }
    }
}

function updateCapturedDisplay() {
    // Yegan figuralar öyinçi kartoçkasida, material farqi (+3) bilan
    const order = 'qrbnp';
    const sum = (list) => list.reduce((a, p) => a + (VAL[p] || 0), 0);
    const diff = sum(capturedByWhite) - sum(capturedByBlack);   // oq nuqtai nazaridan
    const html = (list, adv) => list.slice().sort((a, b) => order.indexOf(a) - order.indexOf(b))
        .map(p => pieceGlyph(p)).join('') + (adv > 0 ? `<span class="adv">+${adv}</span>` : '');
    const mineW = PLAYER_COLOR === 'white';
    const selfEl = $('caps-self'), oppEl = $('caps-opp');
    if (selfEl) selfEl.innerHTML = html(mineW ? capturedByWhite : capturedByBlack, mineW ? diff : -diff);
    if (oppEl) oppEl.innerHTML = html(mineW ? capturedByBlack : capturedByWhite, mineW ? -diff : diff);
}

function updateTurnUI() {
    const myTurn = currentTurn === PLAYER_COLOR;
    const inCheck = isInCheck(board, currentTurn);
    const turn = $('turn-indicator');
    if (myTurn) {
        const chip = PLAYER_COLOR === 'white' ? '<i class="bi bi-square"></i>' : '<i class="bi bi-square-fill"></i>';
        turn.innerHTML = `${chip} Sizning yuriş` + (inCheck ? ' (ŞOX!)' : '');
        turn.className = 'turn-pill your-turn';
        hideReconnectOverlay();
        announce('Sizning yurişingiz' + (inCheck ? ', şox!' : ''));
    } else {
        const pre = MODE === 'ai' ? '<i class="bi bi-robot"></i> AI' : '<i class="bi bi-person-fill"></i> Raqib';
        turn.innerHTML = pre + ' yurmoqda' + (inCheck ? ' (ŞOX!)' : '');
        turn.className = 'turn-pill opp-turn';
        // Reconnect banner (if any) is owned by pollMatchState; turn-pill itself shows opponent's-turn state
        announce((MODE === 'ai' ? 'AI öylayapti' : 'Raqib yurmoqda') + (inCheck ? ', şox!' : ''));
    }
    $('move-counter').textContent = moveHistory.length;
    switchClock();
    renderClocks();
    updateEvalBar();
}

// ============== CHESS RULES ==============
function inB(r, c) { return r >= 0 && r < 8 && c >= 0 && c < 8; }

function pseudoMoves(b, r, c, epTarget) {
    const pc = b[r][c];
    if (!pc) return [];
    const out = [];
    const dir = pc.color === 'white' ? -1 : 1;
    const enemy = pc.color === 'white' ? 'black' : 'white';

    const slide = (deltas) => {
        for (const [dr, dc] of deltas) {
            let nr = r + dr, nc = c + dc;
            while (inB(nr, nc)) {
                if (!b[nr][nc]) out.push({ from:{r,c}, to:{r:nr,c:nc} });
                else { if (b[nr][nc].color === enemy) out.push({ from:{r,c}, to:{r:nr,c:nc}, capture:true }); break; }
                nr += dr; nc += dc;
            }
        }
    };
    const step = (deltas) => {
        for (const [dr, dc] of deltas) {
            const nr = r+dr, nc = c+dc;
            if (!inB(nr,nc)) continue;
            const t = b[nr][nc];
            if (!t) out.push({ from:{r,c}, to:{r:nr,c:nc} });
            else if (t.color === enemy) out.push({ from:{r,c}, to:{r:nr,c:nc}, capture:true });
        }
    };

    if (pc.type === 'p') {
        if (inB(r+dir, c) && !b[r+dir][c]) {
            const promo = (r + dir === 0 || r + dir === 7);
            out.push({ from:{r,c}, to:{r:r+dir,c}, promotion: promo });
            const startRow = pc.color === 'white' ? 6 : 1;
            if (r === startRow && !b[r+2*dir][c]) out.push({ from:{r,c}, to:{r:r+2*dir,c}, doublePawn:true });
        }
        for (const dc of [-1, 1]) {
            const nr = r+dir, nc = c+dc;
            if (!inB(nr,nc)) continue;
            if (b[nr][nc] && b[nr][nc].color === enemy) {
                const promo = (nr === 0 || nr === 7);
                out.push({ from:{r,c}, to:{r:nr,c:nc}, capture:true, promotion: promo });
            } else if (epTarget && epTarget.r === nr && epTarget.c === nc) {
                out.push({ from:{r,c}, to:{r:nr,c:nc}, capture:true, enPassant:true });
            }
        }
    } else if (pc.type === 'n') {
        step([[1,2],[2,1],[-1,2],[2,-1],[-1,-2],[-2,-1],[1,-2],[-2,1]]);
    } else if (pc.type === 'b') {
        slide([[1,1],[1,-1],[-1,1],[-1,-1]]);
    } else if (pc.type === 'r') {
        slide([[1,0],[-1,0],[0,1],[0,-1]]);
    } else if (pc.type === 'q') {
        slide([[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]);
    } else if (pc.type === 'k') {
        step([[1,0],[-1,0],[0,1],[0,-1],[1,1],[1,-1],[-1,1],[-1,-1]]);
        // Castling
        if (!pc.moved && !isInCheck(b, pc.color)) {
            // Kingside
            const row = r;
            const rk = b[row][7];
            if (rk && rk.type === 'r' && !rk.moved && !b[row][5] && !b[row][6]) {
                // Squares king passes through cannot be attacked
                if (!squareAttacked(b, row, 5, enemy) && !squareAttacked(b, row, 6, enemy))
                    out.push({ from:{r,c}, to:{r:row,c:6}, castle:'k' });
            }
            const rq = b[row][0];
            if (rq && rq.type === 'r' && !rq.moved && !b[row][1] && !b[row][2] && !b[row][3]) {
                if (!squareAttacked(b, row, 3, enemy) && !squareAttacked(b, row, 2, enemy))
                    out.push({ from:{r,c}, to:{r:row,c:2}, castle:'q' });
            }
        }
    }
    return out;
}

function squareAttacked(b, r, c, byColor) {
    // Tezkor "hujum ostidami?" tekşiruvi: har bir donadan töğridan-töğri
    // nurlar (ray) böyiça, pseudoMoves generatsiyasisiz. Bu eng issiq funksiya,
    // tezligi AI ning çuqurroq qidirişiga bevosita ta'sir qiladi.

    // --- Piyoda hujumi ---
    const pawnRow = byColor === 'white' ? r + 1 : r - 1;
    if (pawnRow >= 0 && pawnRow < 8) {
        for (const dc of [-1, 1]) {
            const pcc = c + dc;
            if (pcc < 0 || pcc > 7) continue;
            const t = b[pawnRow][pcc];
            if (t && t.color === byColor && t.type === 'p') return true;
        }
    }

    // --- Ot (knight) hujumi ---
    const KN = [[1,2],[2,1],[-1,2],[2,-1],[-1,-2],[-2,-1],[1,-2],[-2,1]];
    for (const [dr, dc] of KN) {
        const nr = r + dr, nc = c + dc;
        if (nr < 0 || nr > 7 || nc < 0 || nc > 7) continue;
        const t = b[nr][nc];
        if (t && t.color === byColor && t.type === 'n') return true;
    }

    // --- Şoh (king) hujumi ---
    for (let dr = -1; dr <= 1; dr++) for (let dc = -1; dc <= 1; dc++) {
        if (!dr && !dc) continue;
        const nr = r + dr, nc = c + dc;
        if (nr < 0 || nr > 7 || nc < 0 || nc > 7) continue;
        const t = b[nr][nc];
        if (t && t.color === byColor && t.type === 'k') return true;
    }

    // --- Diagonal nurlar: fil (bishop) yoki farzin (queen) ---
    for (const [dr, dc] of [[1,1],[1,-1],[-1,1],[-1,-1]]) {
        let nr = r + dr, nc = c + dc;
        while (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
            const t = b[nr][nc];
            if (t) {
                if (t.color === byColor && (t.type === 'b' || t.type === 'q')) return true;
                break;
            }
            nr += dr; nc += dc;
        }
    }

    // --- Töğri nurlar: rux (rook) yoki farzin (queen) ---
    for (const [dr, dc] of [[1,0],[-1,0],[0,1],[0,-1]]) {
        let nr = r + dr, nc = c + dc;
        while (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
            const t = b[nr][nc];
            if (t) {
                if (t.color === byColor && (t.type === 'r' || t.type === 'q')) return true;
                break;
            }
            nr += dr; nc += dc;
        }
    }

    return false;
}

function findKing(b, color) {
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const pc = b[r][c];
        if (pc && pc.type === 'k' && pc.color === color) return { r, c };
    }
    return null;
}

function isInCheck(b, color) {
    const k = findKing(b, color);
    if (!k) return false;
    return squareAttacked(b, k.r, k.c, color === 'white' ? 'black' : 'white');
}

function legalMovesForPiece(b, r, c, epTarget) {
    const pseudos = pseudoMoves(b, r, c, epTarget);
    const color = b[r][c].color;
    return pseudos.filter(m => {
        const sim = simulateMove(b, m);
        return !isInCheck(sim, color);
    });
}

function allLegalMoves(b, color, epTarget) {
    const all = [];
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        if (b[r][c] && b[r][c].color === color)
            for (const m of legalMovesForPiece(b, r, c, epTarget)) all.push(m);
    }
    return all;
}

function simulateMove(b, m) {
    const nb = b.map(row => row.map(c => c ? {...c} : null));
    const pc = nb[m.from.r][m.from.c];
    nb[m.from.r][m.from.c] = null;
    if (m.enPassant) {
        nb[m.from.r][m.to.c] = null;
    }
    if (m.castle === 'k') { nb[m.from.r][5] = nb[m.from.r][7]; nb[m.from.r][7] = null; if (nb[m.from.r][5]) nb[m.from.r][5].moved = true; }
    if (m.castle === 'q') { nb[m.from.r][3] = nb[m.from.r][0]; nb[m.from.r][0] = null; if (nb[m.from.r][3]) nb[m.from.r][3].moved = true; }
    pc.moved = true;
    if (m.promotion) pc.type = m.promoTo || 'q';
    nb[m.to.r][m.to.c] = pc;
    return nb;
}

// ============== SUDRAB YURIŞ ==============
// Bosib-bosib yuriş (onCellClick) saqlanadi; sudraş — qöşimça qulaylik (sichqonça va barmoq).
(function initDrag() {
    const boardEl = $('board');
    if (!boardEl || !window.PointerEvent) return;
    let drag = null, suppressClick = false;
    const cellAt = (x, y) => {
        const el = document.elementFromPoint(x, y);
        const cell = el && el.closest && el.closest('.cell');
        return cell && boardEl.contains(cell) ? cell : null;
    };
    boardEl.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        const cell = e.target.closest('.cell');
        if (!cell) return;
        const r = +cell.dataset.r, c = +cell.dataset.c;
        const pc = board[r] && board[r][c];
        if (!pc || pc.color !== PLAYER_COLOR || currentTurn !== PLAYER_COLOR || resultSubmitted || _endPauseStarted) return;
        drag = { r, c, cell, x: e.clientX, y: e.clientY, ghost: null, id: e.pointerId };
    });
    boardEl.addEventListener('pointermove', (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        if (!drag.ghost) {
            if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
            if (!selected || selected.r !== drag.r || selected.c !== drag.c) onCellClick(drag.r, drag.c);
            const span = drag.cell.querySelector('.piece-wrap');
            if (!span) { drag = null; return; }
            const rect = drag.cell.getBoundingClientRect();
            // Taxta kengligidagi konteyner — CSS ölçamlari (cqw) taxtadagidek qolsin
            const g = document.createElement('div');
            g.className = 'drag-ghost-wrap';
            g.style.width = boardEl.clientWidth + 'px';
            const clone = span.cloneNode(true);
            clone.classList.add('drag-ghost');
            clone.style.width = rect.width + 'px'; clone.style.height = rect.height + 'px';
            g.appendChild(clone);
            g._w = rect.width; g._h = rect.height;
            document.body.appendChild(g);
            drag.ghost = g;
            drag.cell.classList.add('dragging');
            try { boardEl.setPointerCapture(e.pointerId); } catch (_) {}
        }
        drag.ghost.style.left = (e.clientX - drag.ghost._w / 2) + 'px';
        drag.ghost.style.top = (e.clientY - drag.ghost._h / 2) + 'px';
        e.preventDefault();
    });
    const finish = (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        const d = drag; drag = null;
        if (!d.ghost) return;                 // oddiy bosiş — click özi işlaydi
        d.ghost.remove();
        d.cell.classList.remove('dragging');
        suppressClick = true;
        setTimeout(() => { suppressClick = false; }, 0);
        const target = e.type === 'pointerup' ? cellAt(e.clientX, e.clientY) : null;
        if (target && (+target.dataset.r !== d.r || +target.dataset.c !== d.c)) onCellClick(+target.dataset.r, +target.dataset.c);
    };
    boardEl.addEventListener('pointerup', finish);
    boardEl.addEventListener('pointercancel', finish);
    // Sudraşdan keyingi "click" tanlovni bekor qilib qöymasin
    boardEl.addEventListener('click', (e) => { if (suppressClick) { e.stopPropagation(); e.preventDefault(); } }, true);
})();

// ============== INTERACTION ==============
async function onCellClick(r, c) {
    if (currentTurn !== PLAYER_COLOR) return;
    if (resultSubmitted || _endPauseStarted) return;
    const pc = board[r][c];

    if (selected) {
        const mv = possibleMoves.find(m => m.to.r === r && m.to.c === c);
        if (mv) {
            if (mv.promotion) {
                const t = await askPromotion(PLAYER_COLOR);
                if (!t) return;
                mv.promoTo = t;
            }
            await applyMove(mv);
            return;
        }
        if (pc && pc.color === PLAYER_COLOR) {
            selected = { r, c };
            possibleMoves = legalMovesForPiece(board, r, c, enPassantTarget);
            renderBoard();
            return;
        }
        selected = null; possibleMoves = []; renderBoard(); return;
    }
    if (pc && pc.color === PLAYER_COLOR) {
        selected = { r, c };
        possibleMoves = legalMovesForPiece(board, r, c, enPassantTarget);
        renderBoard();
    }
}

function askPromotion(color) {
    return new Promise((resolve) => {
        const modal = $('promo-modal');
        const list = $('promo-choices');
        list.innerHTML = '';
        for (const t of ['q','r','b','n']) {
            const b = document.createElement('button');
            b.innerHTML = `<span class="piece-wrap ${color}">${pieceGlyph(t)}</span>`;
            b.setAttribute('aria-label', PIECE_NAMES[t]);
            b.onclick = () => { modal.classList.add('hidden'); resolve(t); };
            list.appendChild(b);
        }
        modal.classList.remove('hidden');
        modal.onclick = (e) => { if (e.target === modal) { modal.classList.add('hidden'); resolve(null); } };
    });
}

async function applyMove(m) {
    const piece = board[m.from.r][m.from.c];
    const target = board[m.to.r][m.to.c];
    const captured = m.enPassant ? board[m.from.r][m.to.c] : target;

    if (captured) {
        if (piece.color === 'white') capturedByWhite.push(captured.type);
        else capturedByBlack.push(captured.type);
    }

    board = simulateMove(board, m);
    moveHistory.push({ ...m, color: piece.color, piece: piece.type, captured: captured?.type || null });

    // En passant target update
    if (m.doublePawn) enPassantTarget = { r: (m.from.r + m.to.r) / 2, c: m.to.c };
    else enPassantTarget = null;

    selected = null; possibleMoves = [];
    currentTurn = piece.color === 'white' ? 'black' : 'white';
    recordPosition();

    logMove(m, piece);
    updateCapturedDisplay();
    renderBoard();
    updateTurnUI();

    // Ovoz: şox > yutiş > oddiy yuriş
    if (isInCheck(board, currentTurn)) playCheck();
    else if (captured) playCapture();
    else playMove();

    // Öyin tugaganini tekşiriş (winner: 'white'|'black'|'draw'|null)
    const winner = checkGameEnd();

    if (MODE === 'mp') {
        let match = null;
        _localMovePending = true;
        try {
            match = await sendMpMove(winner);
            if (winner) scheduleEndGameDisplay((match && match.winner) || winner, 30);
        } finally {
            _localMovePending = false;
        }
        // Timeout yoki 409 javobida birinçi sörov serverda saqlangan bölişi
        // mumkin. Saqlanmagan bölsa optimistik yurişni qaytaramiz; saqlangan
        // bölsa serverdagi navbat/count bilan aniq moslaşamiz. Buni pending=false
        // bölgandan keyin qilamiz, aks holda poll reconcile'ni ataylab ötkazadi.
        if (!match && !_sessionExpired) await pollMatchState();
    } else if (MODE === 'ai' && !winner && currentTurn !== PLAYER_COLOR) {
        // Faqat AI yuriş navbati bölganda — özini çeksiz çaqirmasin
        setTimeout(aiMove, 350);
    }
}

function logMove(m, piece) {
    const file = ['a','b','c','d','e','f','g','h'];
    let notation;
    if (m.castle) notation = m.castle === 'k' ? 'O-O' : 'O-O-O';
    else {
        const pieceLetter = piece.type === 'p' ? '' : piece.type.toUpperCase();
        notation = `${pieceLetter}${file[m.from.c]}${8-m.from.r}${m.capture ? 'x' : '-'}${file[m.to.c]}${8-m.to.r}${m.promotion ? '='+(m.promoTo||'q').toUpperCase() : ''}`;
    }
    const li = document.createElement('li');
    if (piece.color !== PLAYER_COLOR) li.classList.add('opp');
    li.textContent = notation;
    appendMoveLi(li);
}

function checkGameEnd() {
    // Qaytaradi: 'white' | 'black' | 'draw' | null (öyin davom etadi)
    let winner = null;
    const legals = allLegalMoves(board, currentTurn, enPassantTarget);
    if (legals.length === 0) {
        // Mat: oldingi yuruvçi yutadi; pat: durang
        winner = isInCheck(board, currentTurn) ? (currentTurn === 'white' ? 'black' : 'white') : 'draw';
    } else if (moveHistory.length >= 100) {
        // 50-yurish qoidasi (oddiylaştirilgan)
        const recent = moveHistory.slice(-100);
        if (!recent.some(m => m.capture || m.piece === 'p')) winner = 'draw';
    }
    if (!winner) return null;
    // AI/lokal öyinda ham (mot/pat) oxirgi yurişni 30s körsatamiz,
    // şaşka kabi; multiplayerda sendMpMove/pollMatchState schedule qiladi.
    if (MODE !== 'mp') scheduleEndGameDisplay(winner, 30);
    return winner;
}

// ============== AI ==============
// Material + PST + pawn structure + passed pawns + rook files + king safety
function evaluate(b) {
    let s = 0;
    let bishopsW = 0, bishopsB = 0;

    // Pawn counts per file for structure analysis
    const whitePawns = Array(8).fill(0);
    const blackPawns = Array(8).fill(0);
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const pc = b[r][c];
        if (pc && pc.type === 'p') {
            if (pc.color === 'white') whitePawns[c]++;
            else blackPawns[c]++;
        }
    }

    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const pc = b[r][c];
        if (!pc) continue;
        const pstRow = pc.color === 'white' ? 7 - r : r;
        const pstVal = PST[pc.type][pstRow][c];
        const matVal = CVAL[pc.type];
        const sign = pc.color === 'white' ? 1 : -1;
        s += sign * (matVal + pstVal);

        if (pc.type === 'b') {
            if (pc.color === 'white') bishopsW++;
            else bishopsB++;
        }

        if (pc.type === 'p') {
            const myPawns  = pc.color === 'white' ? whitePawns : blackPawns;
            const oppPawns = pc.color === 'white' ? blackPawns : whitePawns;

            // Doubled pawn penalty
            if (myPawns[c] > 1) s -= sign * 20;

            // Isolated pawn penalty
            const noLeft  = c === 0 || myPawns[c - 1] === 0;
            const noRight = c === 7 || myPawns[c + 1] === 0;
            if (noLeft && noRight) s -= sign * 25;

            // Passed pawn bonus (no opposing pawn on same/adjacent files ahead)
            let passed = true;
            for (let fc = Math.max(0, c - 1); fc <= Math.min(7, c + 1) && passed; fc++) {
                for (let fr = 0; fr < 8; fr++) {
                    const op = b[fr][fc];
                    if (op && op.type === 'p' && op.color !== pc.color) {
                        const ahead = pc.color === 'white' ? fr < r : fr > r;
                        if (ahead) { passed = false; break; }
                    }
                }
            }
            if (passed) {
                // Bonus scales with how far advanced the pawn is
                const advance = pc.color === 'white' ? (7 - r) : r; // 0=start, 6=7th rank
                s += sign * (15 + advance * 12);
            }
        }

        if (pc.type === 'r') {
            const myPawns  = pc.color === 'white' ? whitePawns : blackPawns;
            const oppPawns = pc.color === 'white' ? blackPawns : whitePawns;
            if (myPawns[c] === 0 && oppPawns[c] === 0) s += sign * 20; // open file
            else if (myPawns[c] === 0)                  s += sign * 10; // semi-open file
        }

        // King safety: penalize exposed king (no pawns nearby)
        if (pc.type === 'k') {
            let shieldCount = 0;
            const shieldRow = pc.color === 'white' ? r - 1 : r + 1;
            if (shieldRow >= 0 && shieldRow < 8) {
                for (let fc = Math.max(0, c - 1); fc <= Math.min(7, c + 1); fc++) {
                    const sh = b[shieldRow][fc];
                    if (sh && sh.type === 'p' && sh.color === pc.color) shieldCount++;
                }
            }
            s += sign * (shieldCount * 8); // +8 per shield pawn
        }
    }

    // Bishop pair bonus
    if (bishopsW >= 2) s += 30;
    if (bishopsB >= 2) s -= 30;

    return s; // > 0 = oq foydali
}

// Move ordering uçun MVV-LVA
function _moveScore(b, m) {
    let s = 0;
    const target = b[m.to.r][m.to.c];
    const mover = b[m.from.r][m.from.c];
    if (m.enPassant) s += 10 * CVAL.p - CVAL.p;
    else if (target) s += 10 * CVAL[target.type] - (mover ? CVAL[mover.type] : 0);
    if (m.promotion) s += 800;
    if (m.castle) s += 60;
    return s;
}

function _orderMoves(b, moves) {
    const scored = moves.map(m => ({ m, s: _moveScore(b, m) }));
    scored.sort((a, b) => b.s - a.s);
    return scored.map(x => x.m);
}

// Quiescence search: faqat captures/promotions çuqurroq baholanadi
function _quiescence(b, alpha, beta, sideToMove, ep, qDepth) {
    if (_searchAborted) return alpha;
    const sign = sideToMove === 'white' ? 1 : -1;
    const standPat = sign * evaluate(b);
    if (standPat >= beta) return beta;
    if (standPat > alpha) alpha = standPat;
    if (qDepth <= 0) return alpha;

    const moves = allLegalMoves(b, sideToMove, ep);
    const captures = moves.filter(m => b[m.to.r][m.to.c] || m.enPassant || m.promotion);
    if (captures.length === 0) return alpha;

    const ordered = _orderMoves(b, captures);
    const oppColor = sideToMove === 'white' ? 'black' : 'white';
    for (const m of ordered) {
        const nb = simulateMove(b, m);
        const newEp = m.doublePawn ? { r: (m.from.r + m.to.r) / 2, c: m.to.c } : null;
        const v = -_quiescence(nb, -beta, -alpha, oppColor, newEp, qDepth - 1);
        if (v >= beta) return beta;
        if (v > alpha) alpha = v;
    }
    return alpha;
}

// Vaqt byudjeti bilan töxtatiş (iterative deepening uçun)
let _searchDeadline = 0;
let _searchAborted = false;
let _nodeCount = 0;
let _qSearchDepth = 4; // quiescence çuqurligi (qiyinlik böyiça özgaradi)

// ===== Transposition Table (TT) =====
// Bir xil pozitsiyani qayta hisoblamaslik uçun
const _TT = new Map();
const _TT_MAX = 400000; // Xotira çegarasi
const TT_EXACT = 0, TT_LOWER = 1, TT_UPPER = 2;

function _ttKey(b, color, ep) {
    // Tez compact board key: ~66 belgi
    let k = color[0];
    k += ep ? String.fromCharCode(65 + ep.r * 8 + ep.c) : '_';
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = b[r][c];
        if (!p) { k += '.'; continue; }
        // color+type+moved — castling rights ham saqlanadi
        k += (p.color === 'white' ? p.type.toUpperCase() : p.type) + (p.moved ? '1' : '0');
    }
    return k;
}

// ===== Killer moves =====
// Alpha-beta kesişini keltirib çiqargan "qotil" yurişlarni saqlaymiz
const _killers = Array.from({ length: 32 }, () => [null, null]);

function _sameMove(a, b) {
    return a && b &&
        a.from.r === b.from.r && a.from.c === b.from.c &&
        a.to.r   === b.to.r   && a.to.c   === b.to.c;
}

function _orderMovesAdvanced(b, moves, ttBest, ply) {
    return moves.map(m => {
        let s = _moveScore(b, m);
        if (ttBest && _sameMove(m, ttBest)) s += 20000;          // TT eng yaxşi yuriş
        else if (!m.capture && ply < _killers.length) {
            if (_sameMove(m, _killers[ply][0])) s += 900;        // birinçi killer
            else if (_sameMove(m, _killers[ply][1])) s += 800;   // ikkinçi killer
        }
        return { m, s };
    }).sort((a, x) => x.s - a.s).map(x => x.m);
}

// Negamax + alpha-beta + TT + killer moves + null-move + LMR (Late Move Reductions)
function _negamax(b, depth, alpha, beta, sideToMove, ep, ply) {
    if ((++_nodeCount & 1023) === 0 && Date.now() > _searchDeadline) _searchAborted = true;
    if (_searchAborted) return 0;

    const origAlpha = alpha;
    const oppColor  = sideToMove === 'white' ? 'black' : 'white';
    const inCheck   = isInCheck(b, sideToMove);

    // --- Check extension: şox bölsa çuqurlikni 1 ga oşiramiz ---
    if (inCheck) depth++;

    // --- Transposition table lookup ---
    const ttKey = _ttKey(b, sideToMove, ep);
    const tte = _TT.get(ttKey);
    if (tte && tte.depth >= depth) {
        if (tte.flag === TT_EXACT) return tte.score;
        if (tte.flag === TT_LOWER && tte.score > alpha) alpha = tte.score;
        if (tte.flag === TT_UPPER && tte.score < beta)  beta  = tte.score;
        if (alpha >= beta) return tte.score;
    }

    if (depth === 0) return _quiescence(b, alpha, beta, sideToMove, ep, _qSearchDepth);

    const moves = allLegalMoves(b, sideToMove, ep);
    if (moves.length === 0)
        return inCheck ? -100000 + ply : 0;

    // --- Null-move pruning (qöşimça kesiş) ---
    if (depth >= 3 && !inCheck) {
        let pieces = 0;
        for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
            const p = b[r][c];
            if (p && p.color === sideToMove && p.type !== 'p' && p.type !== 'k') pieces++;
        }
        if (pieces >= 2) {
            const R = depth >= 7 ? 4 : depth >= 5 ? 3 : 2;
            const v = -_negamax(b, depth - 1 - R, -beta, -beta + 1, oppColor, null, ply + 1);
            if (!_searchAborted && v >= beta) return beta;
        }
    }

    // --- Move ordering: TT best → killers → MVV-LVA ---
    const ordered = _orderMovesAdvanced(b, moves, tte?.bestMove, ply);

    let best = -Infinity, bestMove = null, moveIdx = 0;
    for (const m of ordered) {
        const nb = simulateMove(b, m);
        const newEp = m.doublePawn ? { r: (m.from.r + m.to.r) / 2, c: m.to.c } : null;
        const oppInCheck = isInCheck(nb, oppColor);

        let v;
        // --- Late Move Reductions (LMR) ---
        // Birinçi 4 yurişni töliq çuqurlikda köramiz;
        // keyingilarni avval kamaytirilgan çuqurlikda sinamiz,
        // agar alpha'dan yuqori çiqsa — töliq qidiriş.
        if (
            moveIdx >= 4 && depth >= 3 &&
            !m.capture && !m.promotion &&
            !inCheck && !oppInCheck
        ) {
            const R = moveIdx >= 8 ? 2 : 1;
            // Null-window at reduced depth
            v = -_negamax(nb, depth - 1 - R, -alpha - 1, -alpha, oppColor, newEp, ply + 1);
            // Promising — re-search at full depth
            if (!_searchAborted && v > alpha) {
                v = -_negamax(nb, depth - 1, -beta, -alpha, oppColor, newEp, ply + 1);
            }
        } else {
            v = -_negamax(nb, depth - 1, -beta, -alpha, oppColor, newEp, ply + 1);
        }

        if (_searchAborted) break;
        if (v > best) { best = v; bestMove = m; }
        if (best > alpha) alpha = best;
        if (alpha >= beta) {
            if (!m.capture && ply < _killers.length) {
                if (!_sameMove(_killers[ply][0], m)) {
                    _killers[ply][1] = _killers[ply][0];
                    _killers[ply][0] = m;
                }
            }
            break;
        }
        moveIdx++;
    }

    // --- TT yoziş ---
    if (!_searchAborted && _TT.size < _TT_MAX) {
        const flag = best <= origAlpha ? TT_UPPER : best >= beta ? TT_LOWER : TT_EXACT;
        _TT.set(ttKey, { depth, score: best, flag, bestMove });
    }

    return best;
}

// ============== AI: engine.js (Web Worker) ==============
// Kuçli dvigatel alohida oqimda işlaydi — AI öylayotganda sahifa qotmaydi.
// Worker işlamasa (eski brauzer) — xuddi şu dvigatel asosiy oqimda çaqiriladi.
const AI_LEVELS = {
    easy:   { timeMs: 600,  maxDepth: 4,  noise: 45 },  // Havaskor: kuçli, lekin yengsa böladi
    medium: { timeMs: 2500, maxDepth: 64, noise: 0 },   // Usta: töliq kuç, 2.5 s
    hard:   { timeMs: 6000, maxDepth: 64, noise: 0 },   // Grossmeyster: töliq kuç, 6 s
};
let _engineWorker = null, _engineReqId = 0, _gameSerial = 0;
const _enginePending = new Map();
function _initEngineWorker() {
    if (_engineWorker || !window.Worker) return;
    try {
        _engineWorker = new Worker('engine.js?v=2');
        _engineWorker.onmessage = (e) => {
            const { id, result, error } = e.data || {};
            const cb = _enginePending.get(id);
            if (!cb) return;
            _enginePending.delete(id);
            cb(error ? null : result, error);
        };
        _engineWorker.onerror = () => {
            // Worker yuklanmadi — kutayotganlarni asosiy oqimga ötkazamiz
            _engineWorker = null;
            const pending = Array.from(_enginePending.values());
            _enginePending.clear();
            pending.forEach(cb => cb(null, 'worker'));
        };
    } catch (_) { _engineWorker = null; }
}
_initEngineWorker();

// Takrorlaniş va 50 yuriş qoidasi uçun pozitsiyalar tarixi
let positionKeys = [];
function recordPosition() {
    try {
        if (window.ChessEngine) positionKeys.push(ChessEngine.positionKey(board, currentTurn, enPassantTarget));
    } catch (_) {}
}
function halfmoveClock() {
    let n = 0;
    for (let i = moveHistory.length - 1; i >= 0; i--) {
        const m = moveHistory[i];
        if (m.piece === 'p' || m.captured || m.capture) break;
        n++;
    }
    return n;
}

function _engineRequest(req, cb) {
    if (_engineWorker) {
        const id = ++_engineReqId;
        _enginePending.set(id, (res, err) => {
            if (err === 'worker') return _engineSync(req, cb);
            cb(res);
        });
        _engineWorker.postMessage({ id, req });
        return id;
    }
    _engineSync(req, cb);
    return 0;
}
// Uzoq tahlilni bekor qiliş: worker başqa işni kutmayotgan bölsa — qayta işga tuşiriladi
function _engineCancel(id) {
    if (!id || !_engineWorker || !_enginePending.has(id)) return;
    _enginePending.delete(id);
    if (_enginePending.size) return;
    try { _engineWorker.terminate(); } catch (_) {}
    _engineWorker = null;
    _initEngineWorker();
}
function _engineSync(req, cb) {
    setTimeout(() => {
        let res = null;
        try {
            if (window.ChessEngine) {
                // Asosiy oqimda sahifa qotmasin — tahlil qisqaroq
                res = req.mode === 'analyze'
                    ? ChessEngine.analyze({ ...req, timeMs: Math.min(req.timeMs || 2500, 2500) })
                    : ChessEngine.bestMove(req);
            }
        } catch (_) { res = null; }
        cb(res);
    }, 30);
}

function aiMove() {
    if (resultSubmitted || _endPauseStarted) return;
    const color = PLAYER_COLOR === 'white' ? 'black' : 'white';
    const moves = allLegalMoves(board, color, enPassantTarget);
    if (moves.length === 0) { checkGameEnd(); return; }
    setAiThinking(true);
    const serial = _gameSerial;
    const startedAt = Date.now();
    const lvl = AI_LEVELS[DIFFICULTY] || AI_LEVELS.medium;
    const req = {
        board, turn: color, ep: enPassantTarget,
        history: positionKeys.slice(0, -1), halfmove: halfmoveClock(),
        timeMs: lvl.timeMs, maxDepth: lvl.maxDepth, noise: lvl.noise,
    };
    _engineRequest(req, (res) => {
        // Öyin almaşgan / tugagan bölsa — javobni taşlab yuboramiz
        if (serial !== _gameSerial || resultSubmitted || _endPauseStarted) { setAiThinking(false); return; }
        let chosen = null;
        if (res) {
            chosen = moves.find(m => m.from.r === res.from.r && m.from.c === res.from.c &&
                                     m.to.r === res.to.r && m.to.c === res.to.c);
            if (chosen && chosen.promotion) chosen = { ...chosen, promoTo: res.promo || 'q' };
        }
        if (!chosen) {
            // Zaxira: eski ichki qidiruv (qisqa)
            _qSearchDepth = 4;
            chosen = _searchBestMove(board, color, enPassantTarget, { maxDepth: 4, timeMs: 800, window: 0 }) || _orderMoves(board, moves)[0];
            if (chosen.promotion) chosen.promoTo = 'q';
        }
        // Juda tez javob insonga ğalati körinmasin — kamida ~0.4 s
        const wait = Math.max(0, 400 - (Date.now() - startedAt));
        setTimeout(() => {
            setAiThinking(false);
            if (serial !== _gameSerial || resultSubmitted || _endPauseStarted) return;
            applyMove(chosen);
        }, wait);
    });
}

// Iterative deepening: vaqt tugagunça tobora çuqurroq qidiradi.
// TT + killer moves + null-move pruning bilan kuçaytirilgan.
function _searchBestMove(b, color, ep, cfg) {
    const rootMoves = _orderMoves(b, allLegalMoves(b, color, ep));
    if (rootMoves.length === 0) return null;
    if (rootMoves.length === 1) return rootMoves[0];

    const oppColor = color === 'white' ? 'black' : 'white';
    _searchDeadline = Date.now() + cfg.timeMs;
    _searchAborted = false;
    _nodeCount = 0;

    // Har yangi yuriş uçun TT va killer'larni tozalaymiz
    if (_TT.size > _TT_MAX * 0.9) _TT.clear();
    _killers.forEach(k => { k[0] = null; k[1] = null; });

    let bestMove = rootMoves[0];
    let bestCandidates = [bestMove];

    for (let depth = 1; depth <= cfg.maxDepth; depth++) {
        // Oldingi iteratsiya eng yaxşi yurişi birinçi (TT ham şu işni qiladi)
        const ordered = [bestMove, ...rootMoves.filter(m => m !== bestMove)];
        let alpha = -Infinity;
        const beta = Infinity;
        let localBest = -Infinity;
        const candidates = [];
        let completed = true;

        for (const m of ordered) {
            const nb = simulateMove(b, m);
            const newEp = m.doublePawn ? { r: (m.from.r + m.to.r) / 2, c: m.to.c } : null;
            // ply=1 (root=0, bu qatlam=1)
            const v = -_negamax(nb, depth - 1, -beta, -alpha, oppColor, newEp, 1);
            if (_searchAborted) { completed = false; break; }
            if (v > localBest) {
                localBest = v;
                candidates.length = 0;
                candidates.push(m);
            } else if (cfg.window > 0 && v >= localBest - cfg.window) {
                candidates.push(m); // kiçik tasodifiylik (medium uçun)
            }
            if (localBest > alpha) alpha = localBest;
        }

        if (completed && candidates.length) {
            bestCandidates = candidates;
            bestMove = candidates[0];
        }
        if (!completed || Date.now() > _searchDeadline) break;
    }

    return bestCandidates[Math.floor(Math.random() * bestCandidates.length)] || bestMove;
}

// ============== END GAME ==============
function endGame(winner) {
    if (resultSubmitted) return;
    resultSubmitted = true;
    clearInterval(timerInterval);
    clearInterval(pollInterval);

    let result;
    if (winner === 'draw') result = 'draw';
    else result = winner === PLAYER_COLOR ? 'win' : 'lose';

    const elapsed = (Date.now() - gameStartTs) / 1000;
    const mat = evaluate(board);
    const mine = PLAYER_COLOR === 'white' ? Math.max(0, mat) : Math.max(0, -mat);

    let score = 0;
    if (result === 'win') score = 200 + mine * 5 + Math.max(0, 300 - Math.floor(elapsed));
    else if (result === 'draw') score = 80 + mine * 2;
    else score = Math.max(0, mine * 3);

    if (MODE === 'ai') {
        if (DIFFICULTY === 'medium') score = Math.round(score * 1.15);
        if (DIFFICULTY === 'hard')   score = Math.round(score * 1.35);
    }
    if (MODE === 'mp') score = Math.round(score * 1.5);

    if (result === 'win') playWin();
    else if (result === 'lose') playLose();

    if (window.Gamify) Gamify.onResult(result, score, MODE === 'ai' ? 'ai' : 'mp');

    announce(result === 'win' ? 'Öyin tugadi: siz ğalaba qozondingiz!' : result === 'lose' ? 'Öyin tugadi: siz mağlub böldingiz' : 'Öyin tugadi: durang');
    showResult(result, score, elapsed);

    if (MODE === 'ai') submitAiResult(result, score, elapsed);
    else {
        $('submit-status').className = 'submit-status success';
        let coinMsg = '';
        if (MP_MODE === 'coin' && MP_WAGER > 0) {
            const pot = MP_WAGER * 2;
            const fee = Math.floor(pot * SERVICE_FEE_PCT / 100);
            const netWin = pot - fee - MP_WAGER;   // xizmat haqidan keyingi sof yutuq
            if (result === 'win')       coinMsg = `  +${netWin} coin (yutuq, ${SERVICE_FEE_PCT}% xizmat haqi: -${fee})`;
            else if (result === 'lose') coinMsg = `  -${MP_WAGER} coin (tikiliş yöqoldi)`;
            else                        coinMsg = `  ${MP_WAGER} coin qaytarildi (durang)`;
        }
        $('submit-status').innerHTML = '<i class="bi bi-check-circle-fill"></i> Natija LMS\'ga avtomatik saqlandi' + coinMsg;
    }
}

function showResult(result, score, elapsed) {
    $('result-bg').className = `result-bg ${result}`;
    const icons  = { win:'bi-trophy-fill', lose:'bi-emoji-frown', draw:'bi-handshake' };
    const titles = { win:"Ğalaba!", lose:"Mağlubiyat", draw:"Durang" };
    const subs = {
        win:  MODE === 'mp' ? `${OPPONENT.name}'ni mağlub etdingiz!` : `AI (${OPPONENT.meta})ni mağlub etdingiz!`,
        lose: MODE === 'mp' ? `${OPPONENT.name} ğalaba qozondi` : `${OPPONENT.meta} darajadagi AI yutdi`,
        draw: 'Heç kim yutmadi',
    };
    $('result-emoji').innerHTML = `<i class="bi ${icons[result]}"></i>`;
    $('result-title').textContent = titles[result];
    $('result-subtitle').textContent = subs[result];
    $('result-score').textContent = score;
    $('result-time').textContent = Math.floor(elapsed) + 's';
    $('result-moves').textContent = moveHistory.length;
    const starsEl = $('result-stars');
    if (starsEl) {
        starsEl.innerHTML = '';
        if (result === 'win') {
            const colors = ['#c9a227','#fde68a','#818cf8','#fbbf24','#a5b4fc'];
            for (let i = 0; i < 22; i++) {
                const s = document.createElement('span');
                const angle = (i / 22) * 360;
                const dist = 80 + Math.random() * 120;
                const tx = Math.cos(angle * Math.PI/180) * dist + 'px';
                const ty = Math.sin(angle * Math.PI/180) * dist - 60 + 'px';
                s.style.cssText = `left:${20+Math.random()*60}%;top:${20+Math.random()*60}%;background:${colors[i%colors.length]};width:${3+Math.random()*4}px;height:${3+Math.random()*4}px;--tx:${tx};--ty:${ty};animation-delay:${Math.random()*0.6}s;animation-duration:${1.5+Math.random()}s`;
                starsEl.appendChild(s);
            }
        }
    }
    if (MODE === 'mp' && MP_ANNULLED) showIllegalResult(MP_ANNULLED);
    showScreen('result');
}

// ⏱ Server g'alabani 1 daqiqadan tez deb rad etsa / bekor qilsa — natija ekrani "noqonuniy" ko'rinishga o'tadi.
function showIllegalResult(msg) {
    $('result-bg').className = 'result-bg lose';
    $('result-emoji').innerHTML = '<i class="bi bi-shield-exclamation"></i>';
    $('result-title').textContent = "Noqonuniy öyin";
    $('result-subtitle').textContent = msg || "Siz noqonuniy öynadingiz.";
    const starsEl = $('result-stars');
    if (starsEl) starsEl.innerHTML = '';
    const st = $('submit-status');
    if (st) { st.className = 'submit-status error'; st.innerHTML = '<i class="bi bi-shield-exclamation"></i> ' + (msg || "Siz noqonuniy öynadingiz."); }
}

async function submitAiResult(result, score, time) {
    if (!URLS.result || !TOKEN) { $('submit-status').className='submit-status error'; $('submit-status').innerHTML='<i class="bi bi-exclamation-triangle"></i> API yöq'; return; }
    try {
        const res = await fetch(URLS.result, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                token: TOKEN, game: GAME, result, score, time_spent: time,
                meta: { mode:'ai', difficulty: DIFFICULTY, moves: moveHistory.length, competition_id: COMPETITION_ID,
                        // Server partiyani qayta öynab tekşiradi (anti-cheat): [fromR, fromC, toR, toC, promo]
                        history: moveHistory.map(m => [m.from.r, m.from.c, m.to.r, m.to.c, m.promoTo || '']) },
            })
        });
        const data = await res.json();
        if (data.illegal) { showIllegalResult(data.error); return; }
        if (res.ok && data.ok) {
            $('submit-status').className = 'submit-status success';
            const coinMsg = data.coins_awarded ? `  +${data.coins_awarded} coin` : '';
            $('submit-status').innerHTML = `<i class="bi bi-check-circle-fill"></i> Saqlandi (ID: ${data.attempt_id})${coinMsg}`;
            updateCompetitionReplay(data);
        } else {
            $('submit-status').className = 'submit-status error';
            $('submit-status').innerHTML = '<i class="bi bi-exclamation-triangle"></i> ' + (data.error || 'Xato');
            updateCompetitionReplay(data);
        }
    } catch (e) {
        $('submit-status').className = 'submit-status error';
        $('submit-status').innerHTML = '<i class="bi bi-wifi-off"></i> Tarmoq xatosi';
    }
}

async function resignGame() {
    if (resultSubmitted || _endPauseStarted) return;
    const ok = await showConfirm({
        icon:"bi-flag-fill", title:"Taslim bölasizmi?",
        text:"Bu mağlubiyat sifatida yoziladi. Davom etasizmi?",
        yes:"Ha, taslim", no:"Davom etiş",
    });
    if (!ok) return;
    if (MODE === 'mp' && MATCH_ID) {
        fetch(URLS.mpResign, {
            method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        }).catch(()=>{});
    }
    endGame(PLAYER_COLOR === 'white' ? 'black' : 'white');
}

function leaveGame() {
    clearInterval(timerInterval);
    clearInterval(pollInterval);
    mpPollFailCount = 0;
    hideReconnectOverlay();
    if (MODE === 'mp' && MATCH_ID && !resultSubmitted && !_endPauseStarted) {
        fetch(URLS.mpResign, {
            method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        }).catch(()=>{});
    }
    MATCH_ID = null;
}

// ============== MULTIPLAYER ==============
let mmStart = 0;
async function findMultiplayerMatch(mpMode = 'casual', wager = 0) {
    MODE = 'mp';
    MP_MODE = mpMode;
    MP_WAGER = wager;
    MATCH_ID = null;
    showScreen('mm');
    $('mm-title').innerHTML = mpMode === 'coin'
        ? `<i class="bi bi-coin"></i> ${wager} coin — raqib qidirilmoqda...`
        : '<i class="bi bi-controller"></i> Şunçaki — raqib qidirilmoqda...';
    mmStart = Date.now();
    if (mmInterval) clearInterval(mmInterval);
    mmInterval = setInterval(() => {
        const s = Math.floor((Date.now() - mmStart) / 1000);
        $('mm-timer').textContent = s + 's';
    }, 500);

    // BUG FIX: guard against overlapping calls — without it, a slow tryFind()
    // still in-flight when the 3s mmPoll interval fires again could trigger a
    // second concurrent mpFind request before MATCH_ID is set.
    let mmFindInFlight = false;
    async function tryFind() {
        if (mmFindInFlight) return;
        mmFindInFlight = true;
        try {
            const res = await fetch(URLS.mpFind, {
                method:'POST', headers:{'Content-Type':'application/json'},
                body: JSON.stringify({ token: TOKEN, game: GAME, mode: mpMode, wager: wager, competition_id: COMPETITION_ID })
            });
            const data = await res.json();
            if (!res.ok || !data.ok) { $('mm-status').innerHTML = '<i class="bi bi-exclamation-triangle"></i> ' + (data.error || 'Xato'); return; }
            const m = data.match;
            if (m && m.annulled) MP_ANNULLED = m.annulled;
        if (m && m.annulled) MP_ANNULLED = m.annulled;
            MATCH_ID = m.id;
            PLAYER_COLOR = m.your_role;
            if (m.status === 'active') {
                clearInterval(mmInterval);
                const opp = PLAYER_COLOR === 'white' ? m.black_player : m.white_player;
                OPPONENT = { name: opp.name, meta: '@' + opp.username };
                startGame(m.board);
            } else {
                $('mm-status').innerHTML = `Sizning rolingiz: ${PLAYER_COLOR === 'white' ? '<i class="bi bi-square"></i> Oq' : '<i class="bi bi-square-fill"></i> Qora'}. Raqib kutilmoqda...`;
            }
        } catch (e) { $('mm-status').innerHTML = '<i class="bi bi-wifi-off"></i> Tarmoq xatosi'; } finally { mmFindInFlight = false; }
    }
    tryFind();
    const mmPoll = setInterval(async () => {
        if (screens.mm.classList.contains('hidden')) { clearInterval(mmPoll); return; }
        if (MATCH_ID) {
            try {
                const res = await fetch(URLS.mpState, {
                    method:'POST', headers:{'Content-Type':'application/json'},
                    body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
                });
                const data = await res.json();
                if (data.ok && data.match.status === 'active') {
                    clearInterval(mmPoll);
                    clearInterval(mmInterval);
                    const opp = PLAYER_COLOR === 'white' ? data.match.black_player : data.match.white_player;
                    OPPONENT = { name: opp.name, meta: '@' + opp.username };
                    startGame(data.match.board);
                }
            } catch (e) {}
        } else if (!mmFindInFlight) tryFind();
    }, 3000);
}

function cancelMatchmaking() {
    clearInterval(mmInterval);
    if (MATCH_ID) {
        fetch(URLS.mpResign, {
            method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        }).catch(()=>{});
        MATCH_ID = null;
    }
    showScreen('menu');
}

// ============== END-GAME 30s PAUSE OVERLAY ==============
let _endPauseStarted = false;
let _endPauseTimer = null;
function scheduleEndGameDisplay(winner, seconds = 30) {
    if (resultSubmitted || _endPauseStarted) return;
    _endPauseStarted = true;
    selected = null; possibleMoves = [];
    if (pollInterval) clearInterval(pollInterval);
    hideReconnectOverlay();

    const overlay = document.createElement('div');
    overlay.id = 'end-pause-overlay';
    overlay.style.cssText = 'position:fixed;top:16px;left:50%;transform:translateX(-50%);background:rgba(15,23,42,0.95);color:#fff;padding:0.85rem 1.2rem;border-radius:14px;z-index:9999;backdrop-filter:blur(12px);display:flex;align-items:center;gap:0.85rem;box-shadow:0 12px 32px rgba(0,0,0,0.5);border:1px solid rgba(255,255,255,0.1);font-family:-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif;max-width:92vw;';
    let remaining = seconds;
    const isWin = winner === PLAYER_COLOR;
    const isDraw = winner === 'draw';
    const wIcon = isWin ? 'bi-trophy-fill' : (isDraw ? 'bi-handshake' : 'bi-emoji-frown');
    const wColor = isWin ? '#10b981' : (isDraw ? '#f59e0b' : '#ef4444');
    overlay.innerHTML = `
        <i class="bi ${wIcon}" style="color:${wColor};font-size:1.4rem"></i>
        <div style="line-height:1.3">
            <div style="font-weight:700;font-size:0.95rem">Öyin tugadi</div>
            <div style="font-size:0.78rem;opacity:0.85">Oxirgi yurişni körib çiqing — <span id="end-pause-timer">${remaining}</span>s</div>
        </div>
        <button id="end-pause-skip" style="background:#6366f1;border:0;color:#fff;padding:0.5rem 0.85rem;border-radius:10px;cursor:pointer;font-weight:600;font-size:0.82rem;white-space:nowrap">
            <i class="bi bi-fast-forward-fill"></i> Ötkazib yuboriş
        </button>`;
    document.body.appendChild(overlay);

    // Urgency styling for the countdown (last 10s) — injected once, reused by every review overlay
    if (!document.getElementById('eg-urgent-style')) {
        const urgentStyle = document.createElement('style');
        urgentStyle.id = 'eg-urgent-style';
        urgentStyle.textContent = `
            @keyframes egUrgentPulse { 0%, 100% { transform: scale(1); } 50% { transform: scale(1.18); } }
            #end-pause-timer.eg-urgent { color: #f87171; font-weight: 800; display: inline-block; animation: egUrgentPulse 0.6s ease-in-out infinite; }
            #end-pause-overlay.eg-urgent { border-color: rgba(239,68,68,0.55) !important; box-shadow: 0 12px 32px rgba(239,68,68,0.3) !important; }
        `;
        document.head.appendChild(urgentStyle);
    }

    const timerEl = overlay.querySelector('#end-pause-timer');
    const finalize = () => {
        if (_endPauseTimer) { clearInterval(_endPauseTimer); _endPauseTimer = null; }
        if (overlay.parentNode) overlay.remove();
        endGame(winner);
    };
    _endPauseTimer = setInterval(() => {
        remaining--;
        if (timerEl) timerEl.textContent = remaining;
        const urgent = remaining <= 10 && remaining > 0;
        if (timerEl) timerEl.classList.toggle('eg-urgent', urgent);
        overlay.classList.toggle('eg-urgent', urgent);
        if (remaining <= 0) finalize();
    }, 1000);
    overlay.querySelector('#end-pause-skip').onclick = finalize;
}

// ===== VERSIYAGA ASOSLANGAN MOSLAŞUVÇAN POLLING =====
// Har safar ARZON `mp/ping` (bitta qator: mc/status/turn) söraladi. Faqat
// biror narsa özgarsa — BIR MARTA töliq pollMatchState() (taxta + reconcile)
// çaqiriladi. Köp öyinçi bir vaqtda öynaganda serverni engillaştiradi.
// Raqib yurişini kutayotganda tez (~1s), öz navbatimizda sekin (~3s).
function _pollDelay() {
    if (MODE !== 'mp' || resultSubmitted || _endPauseStarted) return 3000;
    return (currentTurn !== PLAYER_COLOR) ? 1000 : 3000;
}
async function mpPingTick() {
    if (!MATCH_ID || resultSubmitted || _endPauseStarted) return;
    try {
        const res = await fetchWithTimeout(URLS.mpPing, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        });
        const d = await res.json();
        if (!d.ok) {
            if (res.status === 403) { showSessionExpired(); return; }
            throw new Error(`Polling xatosi: HTTP ${res.status}`);
        }
        mpPollFailCount = 0; hideReconnectOverlay();
        if (d.mc !== lastSeenMoveCount || d.st === 'ended' || d.ct !== currentTurn) {
            await pollMatchState();
        }
    } catch (e) {
        mpPollFailCount++;
        if (mpPollFailCount >= MP_POLL_FAIL_THRESHOLD) showReconnectOverlay();
    }
}
function startPolling() {
    if (pollInterval) clearInterval(pollInterval);
    (function loop() {
        pollInterval = setTimeout(async function() {
            if (resultSubmitted || _endPauseStarted) return;
            await mpPingTick();
            if (!resultSubmitted && !_endPauseStarted) loop();
        }, _pollDelay());
    })();
    mpPingTick();   // darhol sinxronlaymiz (kutmasdan)
}

async function pollMatchState() {
    if (!MATCH_ID || resultSubmitted || _endPauseStarted) return;
    // Eslatma: navbat özimizda bölsa ham sörab turamiz — raqib taslim bölsa
    // yoki match yopilsa tugaşni aniqlaş uçun (taxta move_count bilan himoyalangan).
    try {
        const res = await fetchWithTimeout(URLS.mpState, {
            method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        });
        const data = await res.json();
        if (!data.ok) {
            if (res.status === 403) { showSessionExpired(); return; }
            throw new Error(`State xatosi: HTTP ${res.status}`);
        }
        // Faqat yaroqli state kelganda ulaniş tiklangan deb hisoblaymiz.
        mpPollFailCount = 0;
        hideReconnectOverlay();
        const m = data.match;
        if (m && m.annulled) MP_ANNULLED = m.annulled;
        const isEnded = m.status === 'ended';
        // Yangi yurish(lar) — raqib yurdi.
        const hasNewMove = m.move_count > lastSeenMoveCount;
        // Server bilan client holati farq qilyaptimi? FAQAT `>` emas, `!=` bilan
        // tekşiramiz. Sabab: agar lastSeenMoveCount qandaydir yöl bilan serverdan
        // OŞIB ketgan bölsa (oldingi match qoldiği yoki poll/send poygasi),
        // eski kodda `>` heç qaçon işlamay, raqib yurişlari butunlay
        // e'tiborsiz qolardi va taxta "Raqib yurmoqda"da qotib qolardi (faqat
        // sahifani yangilaş yordam berardi). Endi har qanday farqda serverga
        // moslaşamiz va lastSeenMoveCount'ni server qiymatiga tenglaymiz —
        // şu bilan drift öz-özidan tuzaladi (2 soniyada), sahifani
        // yangilaşsiz. `_localMovePending` — öz yurişimiz ketayotgan payt.
        const diverged = (m.move_count !== lastSeenMoveCount) || (m.current_turn !== currentTurn);
        if (!_localMovePending && (diverged || isEnded)) {
            board = m.board;
            currentTurn = m.current_turn;
            if (hasNewMove && m.last_move?.notation) {
                const li = document.createElement('li');
                li.classList.add('opp');
                li.textContent = String(m.last_move.notation).replace(/^[OX]:?\s+/, '');
                appendMoveLi(li);
                moveHistory.push({ ...m.last_move });
                // BUG FIX: opponent's captured piece must be recorded here too —
                // applyMove() only runs for our own local moves, so without this
                // the captured-pieces panel never reflects pieces the opponent took.
                if (m.last_move.captured) {
                    if (m.last_move.color === 'white') capturedByWhite.push(m.last_move.captured);
                    else capturedByBlack.push(m.last_move.captured);
                }
            }
            lastSeenMoveCount = m.move_count || 0;   // serverga işonamiz (drift'ni tuzatadi)
            if (hasNewMove) recordPosition();
            // En passant target reconstruction not critical client-side after server roundtrip
            enPassantTarget = null;
            selected = null;
            possibleMoves = [];
            updateCapturedDisplay();
            renderBoard();
            updateTurnUI();
        }
        if (isEnded) {
            // Oldin taxta DOM yangilansin, keyin 30s pauza oynasi çiqsin
            requestAnimationFrame(() => scheduleEndGameDisplay(m.winner, 30));
        }
    } catch (e) {
        // Network/parse failure — after a couple of consecutive misses, warn the player
        mpPollFailCount++;
        if (mpPollFailCount >= MP_POLL_FAIL_THRESHOLD) showReconnectOverlay();
    }
}

async function sendMpMove(winner = null) {
    if (!MATCH_ID) return null;
    const last = moveHistory[moveHistory.length - 1];
    const file = ['a','b','c','d','e','f','g','h'];
    const sym = last.color === 'white' ? 'O' : 'X';
    const pieceLetter = last.piece === 'p' ? '' : last.piece.toUpperCase();
    let notation;
    if (last.castle) notation = (last.color === 'white' ? 'O: ' : 'X: ') + (last.castle === 'k' ? 'O-O' : 'O-O-O');
    else notation = `${sym} ${pieceLetter}${file[last.from.c]}${8-last.from.r}${last.capture ? 'x' : '-'}${file[last.to.c]}${8-last.to.r}${last.promotion ? '='+(last.promoTo||'q').toUpperCase() : ''}`;

    // Yurişni serverga IŞONÇLI yetkazamiz: qulf/tarmoq xatosida qayta urinamiz.
    // Aks holda yuriş yöqolib, raqib "Raqib yurmoqda"da qotib qolardi.
    for (var attempt = 0; attempt < 3; attempt++) {
        try {
            const res = await fetchWithTimeout(URLS.mpMove, {
                method:'POST', headers:{'Content-Type':'application/json'},
                body: JSON.stringify({
                    token: TOKEN, game: GAME, match_id: MATCH_ID,
                    board: board,
                    last_move: { ...last, notation },
                    game_over: !!winner,
                    winner: winner || null,
                })
            }, 8000);
            const data = await res.json();
            if (data.ok) {
                lastSeenMoveCount = data.match.move_count;
                if (data.match.annulled) MP_ANNULLED = data.match.annulled;
                if (data.match.status === 'ended') scheduleEndGameDisplay(data.match.winner, 30);
                return data.match;
            }
            if (res.status === 403) { showSessionExpired(); return null; }
            if (res.status === 409) return null;   // navbat/holat — qayta uriniş foydasiz
            // boşqa (5xx / qulf) — quyida qayta urinamiz
        } catch (e) { /* tarmoq xatosi — qayta urinamiz */ }
        await new Promise(function (r) { setTimeout(r, 250 * (attempt + 1)); });
    }
    showReconnectOverlay();   // 3 marta ham bölmadi — ogohlantiramiz
    return null;
}

// ============== AX — Grossmeyster murabbiy (faqat admin, coinsiz rejimlar) ==============
// Shift+Tab: dvigatel ~8 s çuqur öylaydi, keyin eng yaxşi yurişni körsatadi va
// NEGA aynan şu yuriş ekanini tuşuntiradi: taktika, tahdid, asosiy variant, muqobillar.
(function () {
    const COACH_MS = 8000;
    let busy = false, shownAt = -1, svg = null, panel = null, progTimer = null, reqSerial = 0, reqId = 0;

    function allowed() {
        if (!LMS_USER || !LMS_USER.ax) return false;
        if (COMPETITION_ID) return false;                         // musobaqada yöq
        if (MODE === 'mp' && (MP_MODE !== 'casual' || MP_WAGER > 0)) return false; // coinli PvP'da yöq
        if (resultSubmitted || _endPauseStarted) return false;
        return currentTurn === PLAYER_COLOR;
    }

    // ---------- Matn yordamçilari ----------
    const esc = (s) => String(s).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
    const pname = (t) => PIECE_NAMES[t] || t;
    const isVowelEnd = (w) => /[aeiouö]$/i.test(w);
    const possAcc = (t) => { const w = pname(t); return w + (isVowelEnd(w) ? 'sini' : 'ini'); }; // vazirini, ladyasini
    const dat = (t) => pname(t) + 'ga';                                                           // vazirga
    const cap1 = (s) => s.charAt(0).toUpperCase() + s.slice(1);

    function fmtScore(sc) {
        if (Math.abs(sc) > 29000) {
            const n = Math.ceil((30000 - Math.abs(sc)) / 2);
            return (sc > 0 ? '#' : '-#') + n;
        }
        return (sc >= 0 ? '+' : '−') + Math.abs(sc / 100).toFixed(2);
    }
    function verdict(sc) {
        if (sc > 29000) return { cls: 'win', txt: `Majburiy mat ${Math.ceil((30000 - sc) / 2)} yurişda` };
        if (sc < -29000) return { cls: 'lose', txt: `Raqibda majburiy mat bor (${Math.ceil((30000 + sc) / 2)} yuriş)` };
        if (sc > 300) return { cls: 'win', txt: 'Siz hal qiluvçi ustunsiz' };
        if (sc > 120) return { cls: 'good', txt: 'Siz aniq ustunsiz' };
        if (sc > 40) return { cls: 'good', txt: 'Sizda kiçik ustunlik' };
        if (sc >= -40) return { cls: 'eq', txt: 'Pozitsiya teng' };
        if (sc >= -120) return { cls: 'bad', txt: 'Raqibda kiçik ustunlik' };
        if (sc >= -300) return { cls: 'bad', txt: 'Raqib aniq ustun' };
        return { cls: 'lose', txt: 'Holat juda qiyin' };
    }

    function reasons(res) {
        const w = res.why || {}, out = [];
        if (w.mate) { out.push(['bi-trophy-fill', '<b>Bu mat!</b> Raqib şohi qoça olmaydi — öyin tugaydi.']); return out; }
        if (w.promo) out.push(['bi-arrow-up-circle-fill', `Piyoda oxirgi qatorga yetib, <b>${dat(w.promo)}</b> aylanadi.`]);
        if (w.fork) {
            const list = (w.targets || []).map(t => `${pname(t.piece)} (${t.sq})`);
            if (w.check) list.unshift('şoh');
            out.push(['bi-diagram-3-fill', `<b>Vilka!</b> ${cap1(pname(w.piece))} bir vaqtda ${esc(list.join(', '))}ga hujum qiladi — raqib hammasini qutqara olmaydi.`]);
        } else if (w.check) {
            out.push(['bi-lightning-charge-fill', '<b>Şax</b> — raqibni şohini himoya qilişga majbur qiladi, taşabbus sizda qoladi.']);
        }
        if (w.capture) out.push(['bi-bullseye', `Raqibning <b>${possAcc(w.capture)}</b> oladi.`]);
        if (w.sacrifice && res.score > -40) out.push(['bi-fire', `<b>Qurbonlik:</b> ${pname(w.piece)} ataylab hujum ostiga qöyiladi — çuqur hisob-kitob buni oqlaydi.`]);
        if (!w.fork && w.targets && w.targets.length) {
            const t = w.targets[0];
            out.push(['bi-crosshair', `${t.sq}'dagi ${dat(t.piece)} hujum qiladi — raqib unga javob berişga majbur.`]);
        }
        if (w.escapes) out.push(['bi-shield-fill-check', `${cap1(pname(w.piece))} xavf ostida edi (unga ${pname(w.escapes)} hujum qilayotgan edi) — uni xavfsiz joyga olib çiqadi.`]);
        if (w.castle) out.push(['bi-house-lock-fill', `<b>Rokirovka</b> (${w.castle === 'short' ? 'qisqa' : 'uzun'}): şoh panaga kiradi, ladya esa öyinga qöşiladi.`]);
        if (w.develop) out.push(['bi-box-arrow-up-right', '<b>Rivojlaniş:</b> yengil figura boşlanğiç qatordan faol katakka çiqadi.']);
        if (w.center) out.push(['bi-bullseye', '<b>Markaz</b> (d4/e4/d5/e5) nazoratini kuçaytiradi.']);
        if (w.passed) out.push(['bi-flag-fill', '<b>Ötib ketgan piyoda</b> — oldida uni töxtatadigan raqib piyodasi yöq, endşpilda bu katta kuç.']);
        if (!out.length) out.push(['bi-compass-fill', '<b>Pozitsion yuriş:</b> figuralar faolligini oşiradi va raqibning eng yaxşi rejasiga qarşi turadi.']);
        return out;
    }

    function advice(res) {
        const sc = res.score, ph = res.phase;
        if (sc > 29000) return 'Har bir şax va urişni aniq hisoblang — matni boy bermang.';
        if (sc > 300) return 'Ustunlikni soddalaştiring: figuralarni almaştiring, qarşi hujum imkoniyatlarini yöqoting. Ortiqça material endşpilda ğalaba keltiradi.';
        if (sc > 60) return 'Bosimni saqlang: himoyasiz figura va zaif piyodalarni nişonga oling, yangi zaifliklar yaratmang.';
        if (sc < -300) return 'Qiyin holatda taktik imkoniyat (şax, uriş, tahdid) qidiring va pozitsiyani murakkablaştiring — raqibni xato qilişga majburlang.';
        if (sc < -60) return 'Aniq himoyalaning, keraksiz almaşuvlardan qoçing va qarşi öyin uçun imkoniyat kuting.';
        if (ph >= 20) return 'Debyut qoidasi: otlar va fillarni rivojlantiring, markazni egallang, tezroq rokirovka qiling, vazirni erta çiqarmang.';
        if (ph <= 8) return 'Endşpil: şohni faollaştiring — u endi kuçli figura. Ötib ketgan piyodalarni oldinga suring.';
        return 'Teng pozitsiyada reja muhim: eng yomon turgan figurangizni yaxşilang va oçiq liniyalarni egallang.';
    }

    function pvLine(pv) {
        let ply = moveHistory.length, html = '';
        pv.forEach((m, i) => {
            const white = ply % 2 === 0, num = Math.floor(ply / 2) + 1;
            if (white) html += `<span class="cn">${num}.</span>`;
            else if (i === 0) html += `<span class="cn">${num}…</span>`;
            html += `<span class="cm${i === 0 ? ' first' : ''}">${esc(m.san)}</span> `;
            ply++;
        });
        return html;
    }

    function altLabel(d) {
        if (d <= 15) return ['eq', 'deyarli teng'];
        if (d <= 50) return ['ok', 'biroz zaifroq'];
        if (d <= 150) return ['bad', 'noaniqlik'];
        return ['lose', 'xato'];
    }

    // ---------- Panel ----------
    function ensurePanel() {
        if (panel && document.body.contains(panel)) return panel;
        panel = document.createElement('div');
        panel.className = 'panel coach-panel';
        panel.setAttribute('role', 'region');
        panel.setAttribute('aria-label', 'Grossmeyster murabbiy');
        const desk = document.querySelector('.desk');
        const pill = $('turn-indicator');
        if (desk && pill && pill.parentElement === desk) pill.after(panel);
        else if (desk) desk.prepend(panel);
        else document.body.appendChild(panel);
        return panel;
    }

    function showThinking() {
        const p = ensurePanel();
        p.innerHTML = `
            <div class="coach-head"><i class="bi bi-mortarboard-fill"></i><span>Grossmeyster öylayapti…</span></div>
            <div class="coach-prog"><i></i></div>
            <div class="coach-sub">Minglab variantlar hisoblanmoqda. Siz ham öylab köring: qaysi figura eng yomon turibdi? Raqib nimani tahdid qilyapti?</div>`;
        const bar = p.querySelector('.coach-prog i'), start = Date.now();
        clearInterval(progTimer);
        progTimer = setInterval(() => {
            const k = Math.min(1, (Date.now() - start) / COACH_MS);
            if (bar) bar.style.width = (k * 100).toFixed(1) + '%';
            if (k >= 1) clearInterval(progTimer);
        }, 100);
    }

    function showResultPanel(res) {
        clearInterval(progTimer);
        const p = ensurePanel(), v = verdict(res.score);
        const why = reasons(res).map(([ic, t]) => `<li><i class="bi ${ic}"></i><span>${t}</span></li>`).join('');
        let threat = '';
        if (res.threat) {
            const what = res.threat.mate ? 'mat qilişni' : `taxminan ${(res.threat.gain / 100).toFixed(1)} piyoda yutişni`;
            threat = `<div class="coach-threat"><i class="bi bi-exclamation-triangle-fill"></i><span><b>Raqib tahdidi:</b> ${esc(res.threat.san)} — ${what} rejalaştirmoqda (qizil strelka). Tavsiya etilgan yuriş buni hisobga olgan.</span></div>`;
        }
        const reply = res.pv && res.pv[1] ? `<div class="coach-sub">Kutilayotgan javob: <b>${esc(res.pv[1].san)}</b> (sariq strelka).</div>` : '';
        const alts = (res.alts || []).map(a => {
            const d = res.score - a.score, [cls, lbl] = altLabel(d);
            return `<li><b>${esc(a.san)}</b><span class="ce">${fmtScore(a.score)}</span><span class="tag ${cls}">${lbl}</span></li>`;
        }).join('');
        const secs = ((res.ms || 0) / 1000).toFixed(1);
        const nodes = res.nodes >= 1e6 ? (res.nodes / 1e6).toFixed(1) + ' mln' : Math.round((res.nodes || 0) / 1000) + ' ming';
        p.innerHTML = `
            <div class="coach-head"><i class="bi bi-mortarboard-fill"></i><span>Grossmeyster maslahati</span>
                <button class="mini-btn coach-x" title="Yopiş (Shift+Tab)" aria-label="Yopiş"><i class="bi bi-x-lg"></i></button></div>
            <div class="coach-best"><span class="cb-move">${esc(res.why && res.why.san || '')}</span>
                <span class="cb-eval ${v.cls}">${fmtScore(res.score)}</span></div>
            <div class="coach-verdict ${v.cls}">${v.txt}</div>
            <div class="coach-h">Nega aynan şu yuriş?</div>
            <ul class="coach-why">${why}</ul>
            ${threat}
            ${reply}
            ${res.pv && res.pv.length > 1 ? `<div class="coach-h">Asosiy variant</div><div class="coach-pv">${pvLine(res.pv)}</div>` : ''}
            ${alts ? `<div class="coach-h">Boşqa nomzodlar</div><ul class="coach-alts">${alts}</ul>` : ''}
            <div class="coach-h">Reja</div>
            <div class="coach-sub">${advice(res)}</div>
            <div class="coach-foot">Çuqurlik ${res.depth} yarim-yuriş · ${nodes} pozitsiya · ${secs} s</div>`;
        const x = p.querySelector('.coach-x');
        if (x) x.addEventListener('click', clear);
        announce(`Grossmeyster maslahati: ${res.why && res.why.san || ''}. ${v.txt}.`);
    }

    // ---------- Strelkalar ----------
    function cellCenter(boardEl, r, c) {
        const dr = PLAYER_COLOR === 'white' ? r : 7 - r;
        const dc = PLAYER_COLOR === 'white' ? c : 7 - c;
        const s = boardEl.clientWidth / 8;
        return { x: (dc + 0.5) * s, y: (dr + 0.5) * s, s };
    }

    function arrow(ns, boardEl, mv, color, opacity, dashed, thin) {
        const a = cellCenter(boardEl, mv.from.r, mv.from.c);
        const b = cellCenter(boardEl, mv.to.r, mv.to.c);
        const g = document.createElementNS(ns, 'g');
        g.setAttribute('opacity', opacity);
        const w = a.s * (thin ? 0.1 : 0.16);
        const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
        const ux = dx / len, uy = dy / len, head = a.s * (thin ? 0.3 : 0.38);
        const ex = b.x - ux * head, ey = b.y - uy * head;
        const line = document.createElementNS(ns, 'line');
        line.setAttribute('x1', a.x); line.setAttribute('y1', a.y);
        line.setAttribute('x2', ex); line.setAttribute('y2', ey);
        line.setAttribute('stroke', color); line.setAttribute('stroke-width', w);
        line.setAttribute('stroke-linecap', 'round');
        if (dashed) line.setAttribute('stroke-dasharray', `${w * 1.2} ${w * 1.1}`);
        const px = -uy * head * 0.6, py = ux * head * 0.6;
        const poly = document.createElementNS(ns, 'polygon');
        poly.setAttribute('points', `${b.x},${b.y} ${ex + px},${ey + py} ${ex - px},${ey - py}`);
        poly.setAttribute('fill', color);
        g.appendChild(line); g.appendChild(poly);
        return g;
    }

    function draw(res) {
        if (svg) { svg.remove(); svg = null; }
        const boardEl = $('board');
        const frame = boardEl && boardEl.parentElement;
        if (!frame) return;
        const ns = 'http://www.w3.org/2000/svg';
        svg = document.createElementNS(ns, 'svg');
        svg.setAttribute('width', boardEl.clientWidth);
        svg.setAttribute('height', boardEl.clientHeight);
        svg.style.cssText = `position:absolute;left:${boardEl.offsetLeft}px;top:${boardEl.offsetTop}px;pointer-events:none;z-index:20`;
        if (res.threat) svg.appendChild(arrow(ns, boardEl, res.threat, '#ef4444', 0.55, true, true));
        if (res.pv && res.pv[1]) svg.appendChild(arrow(ns, boardEl, res.pv[1], '#f59e0b', 0.5, false, true));
        svg.appendChild(arrow(ns, boardEl, res, '#22c55e', 0.7, false, false));

        const s = boardEl.clientWidth / 8;
        const t = document.createElementNS(ns, 'text');
        t.setAttribute('x', 4); t.setAttribute('y', s * 0.28);
        t.setAttribute('fill', '#22c55e'); t.setAttribute('font-size', Math.max(10, s * 0.22));
        t.setAttribute('font-family', 'monospace'); t.setAttribute('font-weight', '700');
        t.textContent = fmtScore(res.score).replace('−', '-');
        svg.appendChild(t);
        frame.appendChild(svg);
    }

    function clear() {
        reqSerial++;                       // kutilayotgan javob kelsa — taşlanadi
        if (busy) _engineCancel(reqId);    // dvigatel AI yurişini kutib qolmasin
        busy = false; reqId = 0;
        clearInterval(progTimer);
        if (svg) { svg.remove(); svg = null; }
        if (panel) { panel.remove(); panel = null; }
        shownAt = -1;
    }

    // Yuriş qilinganda / taxta yangilanganda maslahatni olib taşlaymiz
    const _render = renderBoard;
    renderBoard = function () {
        _render.apply(this, arguments);
        if ((svg || panel) && shownAt !== -1 && moveHistory.length !== shownAt) clear();
    };

    document.addEventListener('keydown', (e) => {
        if (e.key === 'Escape' && (svg || panel)) { clear(); return; }
        if (!(e.key === 'Tab' && e.shiftKey)) return;
        if (!allowed()) return;                 // ruxsat yöq — oddiy Shift+Tab işlayveradi
        e.preventDefault();
        e.stopPropagation();
        if (svg || panel || busy) { clear(); return; }   // qayta bosilsa — yopiladi / bekor qilinadi
        busy = true;
        const serial = _gameSerial, mc = moveHistory.length, my = ++reqSerial;
        shownAt = mc;
        showThinking();
        reqId = _engineRequest({
            mode: 'analyze',
            board, turn: PLAYER_COLOR, ep: enPassantTarget,
            history: positionKeys.slice(0, -1), halfmove: halfmoveClock(),
            timeMs: COACH_MS, maxDepth: 64,
        }, (res) => {
            if (my !== reqSerial) return;       // bekor qilingan
            busy = false; reqId = 0;
            if (!res || serial !== _gameSerial || mc !== moveHistory.length || !allowed()) { clear(); return; }
            draw(res);
            showResultPanel(res);
        });
    }, true);
})();

// ============== INIT ==============
authenticate();
