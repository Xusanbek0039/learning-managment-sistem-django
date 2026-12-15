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
    mpRoom:  `${API_BASE}/mp/room/`,
    mpDraw:  `${API_BASE}/mp/draw/`,
    mpChat:  `${API_BASE}/mp/chat/`,
    mpInvite:`${API_BASE}/mp/invite/`,
    aiStart: `${API_BASE}/ai/start/`,
    aiMove:  `${API_BASE}/ai/move/`,
    spectators: `${API_BASE}/board/spectators/`,
};
// LMS sahifalari (tarix, qayta köriş, jonli) — API manzilidan hosil qilinadi
const LMS_HOST = API_BASE.replace(/\/api\/v1\/games\/external\/?$/, '');
const ROOM_FROM_URL = (params.get('room') || '').replace(/[^A-Za-z0-9]/g, '').slice(0, 8).toUpperCase();

let LMS_USER = null;
let IS_GUEST = false;   // havola orqali kirgan, login qilmagan mehmon (games/guest.py)

// ============== TEMA TIZIMI ==============
const THEME_KEY = 'shaxmat_theme';
const THEMES = ['wood', 'walnut', 'emerald', 'ocean', 'marble', 'neon', 'galaxy', 'ice', 'gold'];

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

// LMS ulanişi: javob kelmasa cheksiz kutmaydi — 3 marta urinadi, keyin aniq sababni körsatadi
async function verifyRequest() {
    const body = JSON.stringify({ token: TOKEN, game: GAME, competition_id: COMPETITION_ID });
    let lastErr = null;
    for (let attempt = 1; attempt <= 3; attempt++) {
        if (attempt > 1) $('auth-status').textContent = `Server javob bermayapti, qayta urinilmoqda (${attempt}/3)...`;
        const ctl = new AbortController();
        const timer = setTimeout(() => ctl.abort(), 12000);
        try {
            const res = await fetch(URLS.verify, {
                method: 'POST', headers: { 'Content-Type': 'application/json' }, body, signal: ctl.signal,
            });
            const text = await res.text();
            let data = null;
            try { data = JSON.parse(text); } catch (_) { /* HTML xato sahifasi */ }
            if (!data) {
                lastErr = new Error(`Server xatosi (HTTP ${res.status}). Sayt hali qayta işga tuşayotgan bölişi mumkin.`);
                if (res.status >= 500 && attempt < 3) { await new Promise(r => setTimeout(r, 2000)); continue; }
                throw lastErr;
            }
            return { res, data };
        } catch (e) {
            lastErr = e.name === 'AbortError' ? new Error('Server 12 soniya işida javob bermadi') : e;
            if (attempt === 3) throw lastErr;
        } finally {
            clearTimeout(timer);
        }
    }
    throw lastErr || new Error('Ulanib bölmadi');
}

async function authenticate() {
    if (!TOKEN || !URLS.verify) return showAuthError('<i class="bi bi-lock-fill"></i> Taşqi token topilmadi. LMS orqali kiring.');
    try {
        const { res, data } = await verifyRequest();
        if (!res.ok || !data.ok) return showAuthError('<i class="bi bi-x-octagon-fill"></i> Auth xatosi: ' + (data.error || ''));
        LMS_USER = data.user;
        IS_GUEST = !!(LMS_USER && LMS_USER.guest);
        if (IS_GUEST) {
            document.body.classList.add('guest-mode');
            // "Orqaga" — xona havolasi sahifasi qaytadan öyinga yuboradi, şuning uçun boş sahifaga
            if ($('btn-back')) $('btn-back').href = (window.RoomShare ? RoomShare.origin : '') + '/';
        }
        if (data.game && data.game.service_fee_percent != null) SERVICE_FEE_PCT = data.game.service_fee_percent;
        applyVerifyExtras(data.game || {});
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
            if (IS_GUEST) {
                const err = ROOM_FROM_URL ? await joinRoomByCode(ROOM_FROM_URL) : 'Xona kodi topilmadi';
                if (err) showGuestMenu(err);
            } else {
                onMenuShown();
                if (ROOM_FROM_URL) joinRoomByCode(ROOM_FROM_URL);
            }
        }
    } catch (e) { showAuthError('<i class="bi bi-wifi-off"></i> Tarmoq xatosi: ' + e.message); }
}
function showAuthError(msg) {
    $('auth-status').textContent = "Ulanişda xato";
    $('auth-spinner').classList.add('hidden');
    $('auth-error').classList.remove('hidden');
    $('auth-error').innerHTML = msg + `<br><br><a href="${RETURN_URL}" target="_top" style="color:#a5b4fc"><i class="bi bi-arrow-left-circle"></i> Öyinlarga qaytiş</a><br><br><button type="button" onclick="location.reload()" style="padding:8px 14px;border-radius:10px;border:0;background:#6366f1;color:#fff;font-weight:700;cursor:pointer"><i class="bi bi-arrow-clockwise"></i> Qayta urinib köriş</button>`;
}
function renderUserHeader() {
    $('menu-user-name').textContent = LMS_USER.name || LMS_USER.username;
    $('menu-user-group').textContent = LMS_USER.group || '';
    const initial = (LMS_USER.name || LMS_USER.username || '?')[0].toUpperCase();
    $('menu-avatar').textContent = initial;
}

// ============== MENU EVENTS ==============
document.querySelectorAll('.diff-btn[data-mode="ai"]').forEach(btn => {
    btn.onclick = async () => {
        const diff = btn.dataset.diff;
        const setup = await askSetup({ kind: 'ai', diff });
        if (!setup) return;
        MODE = 'ai';
        DIFFICULTY = diff;
        OPPONENT = { name: 'AI', meta: { easy:"Oson", medium:"Örta", hard:"Qiyin" }[DIFFICULTY] };
        PLAYER_COLOR = setup.color === 'random' ? (Math.random() < 0.5 ? 'white' : 'black') : setup.color;
        TC = { base: setup.base, inc: setup.inc };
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

$('btn-find-casual').onclick = async () => {
    const setup = await askSetup({ kind: 'mp' });
    if (!setup) return;
    findMultiplayerMatch('casual', 0, setup);
};
$('btn-find-coin').onclick   = async () => {
    const w = await askWager();
    if (w == null) return;
    const setup = await askSetup({ kind: 'mp' });
    if (!setup) return;
    findMultiplayerMatch('coin', w, setup);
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
    onMenuShown();
};
$('btn-play-again').onclick = () => { if (MODE === 'ai') startGame(); else { showScreen('menu'); onMenuShown(); } };
$('btn-result-menu').onclick = () => { showScreen('menu'); onMenuShown(); };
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
    _capsPrev.white = _capsPrev.black = 0;
    enPassantTarget = null;
    resultSubmitted = false;
    _endPauseStarted = false;
    resetLiveFeatures();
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
    $('player-meta').textContent = IS_GUEST ? 'Mehmon' : (LMS_USER.group || (MODE === 'ai' ? 'Siz' : "Öquvçi"));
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
    } else {
        aiStartSync();
        botSay('gl', 900);
        if (PLAYER_COLOR === 'black') setTimeout(aiMove, 500);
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
    if (renderCountdownClocks()) return;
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

// Yegan figuralar öyinçi kartoçkasida: asl rangida, turlari böyiça guruhlangan,
// material farqi (+3) bilan. Yangi yeyilgan dona "new" belgisi oladi (uçib kelib tuşadi).
const _capsPrev = { white: 0, black: 0 };
function updateCapturedDisplay() {
    const order = 'qrbnp';
    const NAMES = { q: 'vazir', r: 'ladya', b: 'fil', n: 'ot', p: 'piyoda' };
    const sum = (list) => list.reduce((a, p) => a + (VAL[p] || 0), 0);
    const diff = sum(capturedByWhite) - sum(capturedByBlack);   // oq nuqtai nazaridan
    const render = (el, list, by, adv) => {
        if (!el) return;
        const grew = list.length > _capsPrev[by];
        const newType = grew ? list[list.length - 1] : null;
        _capsPrev[by] = list.length;
        const victim = by === 'white' ? 'black' : 'white';
        const sorted = list.slice().sort((a, b) => order.indexOf(a) - order.indexOf(b));
        let markNew = newType, html = '', prev = null;
        sorted.forEach((p, i) => {
            const isNew = markNew === p && sorted.lastIndexOf(p) === i;
            if (isNew) markNew = null;
            html += `<span class="cap-pc ${victim}${prev && prev !== p ? ' gap' : ''}${isNew ? ' new' : ''}">${pieceGlyph(p)}</span>`;
            prev = p;
        });
        if (adv > 0) html += `<span class="adv">+${adv}</span>`;
        el.innerHTML = html;
        const counts = {};
        list.forEach(p => { counts[p] = (counts[p] || 0) + 1; });
        el.title = list.length ? 'Yegan: ' + order.split('').filter(p => counts[p]).map(p => `${counts[p]} ${NAMES[p]}`).join(', ') : '';
    };
    const mineW = PLAYER_COLOR === 'white';
    render($(mineW ? 'caps-self' : 'caps-opp'), capturedByWhite, 'white', diff);
    render($(mineW ? 'caps-opp' : 'caps-self'), capturedByBlack, 'black', -diff);
}

// ---------- Yeyiş animatsiyasi ----------
// Katakda zarb tölqini va uçqunlar, yeyilgan dona esa yeganning kartoçkasiga uçib boradi.
function _reducedMotion() {
    return document.documentElement.getAttribute('data-motion') === 'reduce' ||
        (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches);
}
function animateCapture(sq, type, victimColor, capturerColor) {
    const tray = $(capturerColor === PLAYER_COLOR ? 'caps-self' : 'caps-opp');
    const slot = tray && tray.querySelector('.cap-pc.new');
    const reveal = () => { if (slot) { slot.classList.remove('new'); slot.classList.add('landed'); } };
    const cell = document.querySelector(`#board .cell[data-r="${sq.r}"][data-c="${sq.c}"]`);
    if (!cell || _reducedMotion() || !document.body.animate) { reveal(); return; }
    const rc = cell.getBoundingClientRect();
    const cx = rc.left + rc.width / 2, cy = rc.top + rc.height / 2, s = rc.width;

    const fx = document.createElement('div');
    fx.className = 'cap-fx';
    fx.style.cssText = `left:${cx}px;top:${cy}px`;
    document.body.appendChild(fx);

    // Zarb tölqini
    const ring = document.createElement('i');
    ring.className = 'cap-ring';
    ring.style.width = ring.style.height = s + 'px';
    fx.appendChild(ring);
    ring.animate([{ transform: 'translate(-50%,-50%) scale(.3)', opacity: .9 },
                  { transform: 'translate(-50%,-50%) scale(1.35)', opacity: 0 }],
                 { duration: 520, easing: 'cubic-bezier(.2,.8,.3,1)' });
    // Uçqunlar
    for (let i = 0; i < 10; i++) {
        const sp = document.createElement('i');
        sp.className = 'cap-spark';
        fx.appendChild(sp);
        const ang = (i / 10) * Math.PI * 2 + Math.random() * .5, dist = s * (.45 + Math.random() * .35);
        sp.animate([{ transform: 'translate(-50%,-50%) scale(1)', opacity: 1 },
                    { transform: `translate(calc(-50% + ${Math.cos(ang) * dist}px), calc(-50% + ${Math.sin(ang) * dist}px)) scale(.2)`, opacity: 0 }],
                   { duration: 480 + Math.random() * 180, easing: 'cubic-bezier(.1,.7,.3,1)' });
    }
    // Yeyilgan dona — kartoçkaga uçadi
    const ghost = document.createElement('span');
    ghost.className = 'cap-ghost piece-wrap ' + victimColor;
    ghost.textContent = pieceGlyph(type);
    ghost.style.fontSize = (s * 0.78) + 'px';
    ghost.style.setProperty('-webkit-text-stroke', `${Math.max(1, s * (victimColor === 'white' ? .028 : .02))}px ${victimColor === 'white' ? 'var(--pc-w-edge)' : 'var(--pc-b-edge)'}`);
    fx.appendChild(ghost);
    let dx = 0, dy = -s * 0.8;
    if (slot) {
        const tr = slot.getBoundingClientRect();
        dx = tr.left + tr.width / 2 - cx; dy = tr.top + tr.height / 2 - cy;
    }
    const endScale = slot ? Math.max(.2, slot.getBoundingClientRect().height / (s * .78)) : .3;
    const anim = ghost.animate([
        { transform: 'translate(-50%,-50%) scale(1) rotate(0)', opacity: 1, filter: 'brightness(1)' },
        { transform: 'translate(-50%,-62%) scale(1.25) rotate(-12deg)', opacity: 1, filter: 'brightness(1.6)', offset: .22 },
        { transform: `translate(calc(-50% + ${dx}px), calc(-50% + ${dy}px)) scale(${endScale}) rotate(8deg)`, opacity: slot ? .95 : 0, filter: 'brightness(1)' },
    ], { duration: 720, easing: 'cubic-bezier(.5,0,.25,1)' });
    anim.onfinish = () => { reveal(); fx.remove(); };
    setTimeout(() => { if (fx.isConnected) { reveal(); fx.remove(); } }, 1500);   // zaxira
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
    const capSq = m.enPassant ? { r: m.from.r, c: m.to.c } : m.to;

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
    localClockAfterMove(piece.color);

    logMove(m, piece);
    updateCapturedDisplay();
    renderBoard();
    updateTurnUI();
    if (captured) animateCapture(capSq, captured.type, captured.color, piece.color);

    // Ovoz: şox > yutiş > oddiy yuriş
    if (isInCheck(board, currentTurn)) playCheck();
    else if (captured) playCapture();
    else playMove();

    // Öyin tugaganini tekşiriş (winner: 'white'|'black'|'draw'|null)
    const winner = checkGameEnd();
    const great = piece.color === PLAYER_COLOR ? detectGreatMove(m, piece, captured, winner) : null;
    if (great) celebrateGreatMove(m.to, great);
    if (MODE === 'ai') aiMoveSync(!!great);

    if (MODE === 'mp') {
        let match = null;
        _localMovePending = true;
        try {
            match = await sendMpMove(winner, !!great);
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
        const mate = isInCheck(board, currentTurn);
        winner = mate ? (currentTurn === 'white' ? 'black' : 'white') : 'draw';
        END_REASON = mate ? 'checkmate' : 'stalemate';
    } else if (moveHistory.length >= 100 && !moveHistory.slice(-100).some(m => m.capture || m.captured || m.piece === 'p')) {
        // 50-yurish qoidasi (oddiylaştirilgan)
        winner = 'draw'; END_REASON = 'fifty_moves';
    } else if (insufficientMaterial(board)) {
        // Mat qilib bölmaydigan material (masalan, şoh + ot şohga qarşi)
        winner = 'draw'; END_REASON = 'insufficient';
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
        _engineWorker = new Worker('engine.js?v=3');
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
    } else {
        _engineSync(req, cb);
    }
}
function _engineSync(req, cb) {
    setTimeout(() => {
        let res = null;
        try { res = window.ChessEngine ? ChessEngine.bestMove(req) : null; } catch (_) { res = null; }
        cb(res);
    }, 30);
}

// Soatli öyinda bot ham vaqtini taqsimlaydi: qolgan vaqtning ~1/30 qismi + qöşimçaning 80%,
// lekin darajasining odatiy vaqtidan oşmaydi. Tarmoq kecikişi uçun zaxira qoldiriladi.
function botThinkMs(color, levelMs) {
    const left = liveClockMs(color);
    if (left == null) return levelMs;
    const inc = (serverClock && serverClock.inc || 0) * 1000;
    let t = left / 30 + inc * 0.8;
    if (left < 10000) t = left / 50;              // vaqt juda kam — tez öynaydi
    t = Math.min(levelMs, t, Math.max(0, left - 1500));
    return Math.max(80, Math.round(t));
}

let _lastBotDepth = 0;   // bot oxirgi yurişida yetgan çuqurlik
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
        timeMs: botThinkMs(color, lvl.timeMs), maxDepth: lvl.maxDepth, noise: lvl.noise,
    };
    const clocked = liveClockMs(color) != null;
    _engineRequest(req, (res) => {
        // Öyin almaşgan / tugagan bölsa — javobni taşlab yuboramiz
        if (serial !== _gameSerial || resultSubmitted || _endPauseStarted) { setAiThinking(false); return; }
        if (res && res.depth) _lastBotDepth = res.depth;   // maslahatçi bundan çuqurroq öylaydi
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
        // (soatli öyinda vaqt kam qolganda kutmaymiz)
        const left = liveClockMs(color);
        const wait = (clocked && left != null && left < 30000) ? 0 : Math.max(0, 400 - (Date.now() - startedAt));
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

    if (window.Gamify) Gamify.onResult(result, score, MODE === 'ai' ? 'ai' : 'mp', { card: false });

    announce(result === 'win' ? 'Öyin tugadi: siz ğalaba qozondingiz!' : result === 'lose' ? 'Öyin tugadi: siz mağlub böldingiz' : 'Öyin tugadi: durang');
    showResult(result, score, elapsed);

    if (MODE === 'ai') submitAiResult(result, score, elapsed);
    else if (IS_GUEST) {
        if (window.RoomShare) RoomShare.guestResult($('submit-status'));
    } else {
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
    $('result-subtitle').textContent = subs[result] + (END_REASONS[END_REASON] ? ` — ${END_REASONS[END_REASON]}` : '');
    updateResultLinks();
    botSay('gg', 600);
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
                        color: PLAYER_COLOR, match_id: AI_MATCH_ID, end_reason: END_REASON || null,
                        draw_agreed: END_REASON === 'draw_agreed',
                        // Server partiyani qayta öynab tekşiradi (anti-cheat): [fromR, fromC, toR, toC, promo]
                        history: moveHistory.map(m => [m.from.r, m.from.c, m.to.r, m.to.c, m.promoTo || '']) },
            })
        });
        const data = await res.json();
        if (data.illegal) { showIllegalResult(data.error); return; }
        if (res.ok && data.ok) {
            $('submit-status').className = 'submit-status success';
            let coinMsg = data.coins_awarded ? `  +${Number(data.coins_awarded).toLocaleString('ru-RU')} coin 🎉` : '';
            // Ğalaba, lekin coin yöq (bugun olingan, qisqa partiya...) — sababini körsatamiz
            if (!data.coins_awarded && result === 'win' && data.coin_reason) coinMsg = ` · <span class="coin-note">${esc(data.coin_reason)}</span>`;
            if (data.coins_awarded && LMS_USER && LMS_USER.coins != null) LMS_USER.coins += data.coins_awarded;
            if (data.coins_awarded && !AI_COIN_TODAY.includes(DIFFICULTY)) { AI_COIN_TODAY.push(DIFFICULTY); renderCoinInfo(); }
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
    END_REASON = 'resign';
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
    if (MODE === 'ai' && AI_MATCH_ID && !resultSubmitted && !_endPauseStarted) {
        fetch(URLS.mpResign, {
            method:'POST', headers:{'Content-Type':'application/json'},
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: AI_MATCH_ID })
        }).catch(()=>{});
    }
    _gameSerial++;   // kutilayotgan AI javobi eski öyinga tuşmasin
    MATCH_ID = null;
    AI_MATCH_ID = null;
}

// ============== MULTIPLAYER ==============
let mmStart = 0;
async function findMultiplayerMatch(mpMode = 'casual', wager = 0, setup = null) {
    setup = setup || { color: 'random', base: 0, inc: 0 };
    MODE = 'mp';
    MP_MODE = mpMode;
    MP_WAGER = wager;
    MATCH_ID = null;
    showScreen('mm');
    $('mm-room').classList.add('hidden');
    $('mm-status').textContent = 'LMS öquvçilari orasidan boşqa öyinçini kutmoqdamiz';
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
                body: JSON.stringify({ token: TOKEN, game: GAME, mode: mpMode, wager: wager, competition_id: COMPETITION_ID,
                                       color: setup.color, tc_base: setup.base, tc_inc: setup.inc })
            });
            const data = await res.json();
            if (!res.ok || !data.ok) { $('mm-status').innerHTML = '<i class="bi bi-exclamation-triangle"></i> ' + (data.error || 'Xato'); return; }
            const m = data.match;
            if (m && m.annulled) MP_ANNULLED = m.annulled;
            MATCH_ID = m.id;
            PLAYER_COLOR = m.your_role;
            if (m.status === 'active') {
                clearInterval(mmInterval);
                startMpFromMatch(m);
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
                    startMpFromMatch(data.match);
                } else if (data.ok && data.match.your_role) {
                    PLAYER_COLOR = data.match.your_role;   // moslaşuvçan rang almaşgan bölişi mumkin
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
    if (_roomPoll) { clearInterval(_roomPoll); _roomPoll = null; }
    showScreen('menu');
    onMenuShown();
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
        handlePingExtras(d);
        if (d.mc !== lastSeenMoveCount || d.st === 'ended' || d.ct !== currentTurn || (d.cc || 0) !== chatSeen) {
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
        applyMatchExtras(m);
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
                li.textContent = m.last_move.san || String(m.last_move.notation).replace(/^[OX]:?\s+/, '');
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
            if (hasNewMove && m.last_move && m.last_move.captured && m.last_move.to) {
                const mover = m.last_move.color === 'black' ? 'black' : 'white';
                animateCapture(m.last_move.to, m.last_move.captured, mover === 'white' ? 'black' : 'white', mover);
            }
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

async function sendMpMove(winner = null, great = false) {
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
                    great: !!great,
                })
            }, 8000);
            const data = await res.json();
            if (data.ok) {
                lastSeenMoveCount = data.match.move_count;
                applyMatchExtras(data.match);
                if (data.match.annulled) MP_ANNULLED = data.match.annulled;
                if (data.match.status === 'ended') scheduleEndGameDisplay(data.match.winner, 30);
                return data.match;
            }
            if (res.status === 403) { showSessionExpired(); return null; }
            if (res.status === 409) {   // navbat/holat — qayta uriniş foydasiz
                if (data.match) { applyMatchExtras(data.match); if (data.match.status === 'ended') scheduleEndGameDisplay(data.match.winner, 30); }
                return null;
            }
            // boşqa (5xx / qulf) — quyida qayta urinamiz
        } catch (e) { /* tarmoq xatosi — qayta urinamiz */ }
        await new Promise(function (r) { setTimeout(r, 250 * (attempt + 1)); });
    }
    showReconnectOverlay();   // 3 marta ham bölmadi — ogohlantiramiz
    return null;
}

// ============== AX (faqat admin, coinsiz rejimlar) ==============
// Shift+Tab — eng yaxşi yurişni körsatadi. Faqat BITTA yuriş körsatiladi: dvigatel uni
// ketma-ket ikki çuqurlikda (kamida MIN_DEPTH) tasdiqlagaç strelka çiziladi va qulflanadi —
// keyingi çuqurliklarda boşqa yurişga sakramaydi (faqat baho/çuqurlik yangilanadi).
(function () {
    const HINT_MS = 30000;   // Grossmeyster 6 s — maslahatçi 30 s gaça (va oldindan) öylaydi
    const MIN_DEPTH = 14;    // bundan sayozroq natija körsatilmaydi
    const BOT_MARGIN = 2;    // bot yetgan çuqurlikdan kamida şunça çuqurroq bölişi şart
    const MAX_WAIT_MS = 15000; // şunça kutib ham maqsadga yetmasa — eng çuqur natija körsatiladi
    // Maslahat botdan kuçli bölişi uçun: botning oxirgi çuqurligi + BOT_MARGIN
    const targetDepth = () => Math.max(MIN_DEPTH, MODE === 'ai' ? _lastBotDepth + BOT_MARGIN : 0);
    const NS = 'http://www.w3.org/2000/svg';
    let busy = false, shownAt = -1;
    let hw = null, hwKey = null, hwId = 0, hwDone = false, visible = false, sched = false;
    // Barqarorlik: körsatilayotgan natija + almaştirişga nomzod
    let stable = null, latest = null, finalDone = false;
    let streak = 0, lastK = null, locked = false, waitTimer = null;
    // Körinadigan qatlam
    let ov = null, shownKey = null;

    function allowed() {
        if (!LMS_USER || !LMS_USER.ax) return false;
        if (COMPETITION_ID) return false;                         // musobaqada yöq
        if (MODE === 'mp' && (MP_MODE !== 'casual' || MP_WAGER > 0)) return false; // coinli PvP'da yöq
        if (resultSubmitted || _endPauseStarted) return false;
        return currentTurn === PLAYER_COLOR;
    }

    const keyOf = (r) => r.from.r + ',' + r.from.c + '>' + r.to.r + ',' + r.to.c;
    const isMate = (r) => Math.abs(r.score || 0) > 29000;

    function resetStable() {
        stable = latest = lastK = null; streak = 0; finalDone = false; locked = false;
        if (waitTimer) { clearTimeout(waitTimer); waitTimer = null; }
    }

    // Yangi natijani qabul qiladi: true — körinişni yangilaş kerak
    function consider(r, final) {
        latest = r;
        if (final) finalDone = true;
        const k = keyOf(r);
        streak = k === lastK ? streak + 1 : 1;
        lastK = k;
        if (locked) {                        // strelka çizilgan — faqat şu yurişning bahosi yangilanadi
            if (stable && k === keyOf(stable)) stable = r;
            return true;
        }
        if (final || (isMate(r) && r.score > 0) || (r.depth >= targetDepth() && streak >= 2)) stable = r;
        return true;
    }

    // ---------- Çiziş ----------
    function fmtScore(sc) {
        if (Math.abs(sc) > 29000) { const n = Math.ceil((30000 - Math.abs(sc)) / 2); return (sc > 0 ? 'M' : '-M') + n; }
        return (sc >= 0 ? '+' : '') + (sc / 100).toFixed(1);
    }
    const sqName = (p) => 'abcdefgh'[p.c] + (8 - p.r);

    function cellCenter(s, r, c) {
        const dr = PLAYER_COLOR === 'white' ? r : 7 - r;
        const dc = PLAYER_COLOR === 'white' ? c : 7 - c;
        return { x: (dc + 0.5) * s, y: (dr + 0.5) * s };
    }

    function ensureOverlay() {
        const boardEl = $('board');
        const frame = boardEl && boardEl.parentElement;
        if (!frame) return null;
        if (!ov || !ov.root.isConnected) {
            const root = document.createElement('div');
            root.style.cssText = 'position:absolute;left:0;top:0;width:0;height:0;pointer-events:none;overflow:visible';
            root.className = 'ax-ov';
            root.innerHTML =
                `<svg class="ax-svg" style="position:absolute;left:0;top:0;width:100%;height:100%;overflow:visible"><defs>
                    <linearGradient id="axGrad" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="#34d399" stop-opacity=".25"/><stop offset="1" stop-color="#10b981"/></linearGradient>
                    <filter id="axGlow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="2.5" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
                </defs></svg>
                <div class="ax-badge" style="position:absolute;left:8px;top:8px"><span class="ax-dot"></span><b class="ax-ev">…</b><span class="ax-mv"></span><span class="ax-d"></span></div>`;
            frame.appendChild(root);
            ov = { root, svg: root.querySelector('svg'), grad: root.querySelector('#axGrad'),
                   badge: root.querySelector('.ax-badge') };
            shownKey = null;
            requestAnimationFrame(() => root.classList.add('on'));
        }
        const W = boardEl.clientWidth, H = boardEl.clientHeight;
        // Joylaşuv inline: style.css eski (keşdan) bölsa ham qatlam taxtani çözib yubormaydi
        ov.root.style.cssText = `position:absolute;left:${boardEl.offsetLeft}px;top:${boardEl.offsetTop}px;` +
            `width:${W}px;height:${H}px;pointer-events:none;z-index:20;overflow:visible`;
        ov.svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
        return { s: W / 8 };
    }

    function el(tag, attrs) {
        const e = document.createElementNS(NS, tag);
        for (const k in attrs) e.setAttribute(k, attrs[k]);
        return e;
    }

    function buildArrow(res, s) {
        const a = cellCenter(s, res.from.r, res.from.c), b = cellCenter(s, res.to.r, res.to.c);
        const g = el('g', { class: 'ax-arrow' });
        // Boşlanğiç katak va nişon
        g.appendChild(el('rect', { class: 'ax-from', x: a.x - s / 2 + 2, y: a.y - s / 2 + 2, width: s - 4, height: s - 4, rx: s * 0.14 }));
        g.appendChild(el('circle', { class: 'ax-target', cx: b.x, cy: b.y, r: s * 0.42 }));
        // Yöl: ot uçun "L" şakli, qolganlari töğri
        const adr = Math.abs(res.to.r - res.from.r), adc = Math.abs(res.to.c - res.from.c);
        const pts = [a];
        if ((adr === 1 && adc === 2) || (adr === 2 && adc === 1)) {
            pts.push(Math.abs(b.y - a.y) > Math.abs(b.x - a.x) ? { x: a.x, y: b.y } : { x: b.x, y: a.y });
        }
        const last = pts[pts.length - 1];
        const dx = b.x - last.x, dy = b.y - last.y, len = Math.hypot(dx, dy) || 1;
        const ux = dx / len, uy = dy / len, head = s * 0.4, w = s * 0.15;
        const ex = b.x - ux * head * 0.85, ey = b.y - uy * head * 0.85;
        const d = 'M' + pts.map(p => p.x + ' ' + p.y).join(' L') + ` L${ex} ${ey}`;
        ov.grad.setAttribute('x1', a.x); ov.grad.setAttribute('y1', a.y);
        ov.grad.setAttribute('x2', b.x); ov.grad.setAttribute('y2', b.y);
        const path = el('path', { class: 'ax-shaft', d, 'stroke-width': w, stroke: 'url(#axGrad)', filter: 'url(#axGlow)' });
        g.appendChild(path);
        const px = -uy * head * 0.62, py = ux * head * 0.62;
        const tip = { x: b.x - ux * s * 0.06, y: b.y - uy * s * 0.06 };
        const bx = b.x - ux * head, by = b.y - uy * head;
        g.appendChild(el('polygon', { class: 'ax-head', filter: 'url(#axGlow)',
            points: `${tip.x},${tip.y} ${bx + px},${by + py} ${bx - px},${by - py}` }));
        // Çiziladigan animatsiya uçun yöl uzunligi
        let L = 0;
        for (let i = 1; i < pts.length; i++) L += Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
        L += Math.hypot(ex - last.x, ey - last.y);
        path.style.strokeDasharray = L; path.style.strokeDashoffset = L;
        return g;
    }

    function render() {
        if (!visible) return;
        const geo = ensureOverlay();
        if (!geo) return;
        const r = stable;
        const searching = !finalDone && !(stable && isMate(stable) && stable.score > 0);
        ov.badge.classList.toggle('busy', searching);
        if (!r) {
            ov.badge.querySelector('.ax-ev').textContent = 'Tahlil';
            ov.badge.querySelector('.ax-mv').textContent = '';
            ov.badge.querySelector('.ax-d').textContent = latest ? `d${latest.depth}/${targetDepth()}` : '';
            return;
        }
        const ev = ov.badge.querySelector('.ax-ev');
        ev.textContent = fmtScore(r.score || 0);
        ev.className = 'ax-ev ' + ((r.score || 0) >= 0 ? 'pos' : 'neg');
        ov.badge.querySelector('.ax-mv').textContent = sqName(r.from) + '→' + sqName(r.to);
        ov.badge.querySelector('.ax-d').textContent = 'd' + Math.max(r.depth || 0, latest ? latest.depth || 0 : 0);
        const k = keyOf(r);
        if (k !== shownKey) {
            ov.svg.querySelectorAll('.ax-arrow:not(.out)').forEach(g => {
                g.classList.add('out');
                setTimeout(() => g.remove(), 320);
            });
            const g = buildArrow(r, geo.s);
            ov.svg.appendChild(g);
            g.getBoundingClientRect();         // animatsiya boşlanişi uçun
            g.classList.add('in');
            shownKey = k;
            locked = true;                     // bitta yuriş — boşqasiga sakramaydi
        }
        shownAt = moveHistory.length;
    }

    function hide(instant) {
        visible = false;
        shownAt = -1; shownKey = null; locked = false;
        if (waitTimer) { clearTimeout(waitTimer); waitTimer = null; }
        if (!ov) return;
        const root = ov.root;
        ov = null;
        if (instant) { root.remove(); return; }
        root.classList.remove('on');
        setTimeout(() => root.remove(), 260);
    }

    // ---------- Fon tahlili (ponder) ----------
    function posKey() { return _gameSerial + '|' + moveHistory.length + '|' + currentTurn; }

    function stopHint() {
        if (hw && !hwDone) { hw.terminate(); hw = null; }  // band workerni töxtatib bölmaydi — yangidan
        hwKey = null; hwId++;
        resetStable();
    }

    function onHint(e) {
        const d = e.data || {};
        if (d.id !== hwId) return;
        const final = d.result !== undefined || !!d.error;
        if (final) hwDone = true;
        const r = d.result || d.progress;
        if (hwKey !== posKey() || !allowed()) return;
        if (!r) { if (final) { finalDone = true; render(); } return; }
        if (consider(r, final)) render();
    }

    function startHint() {
        const key = posKey();
        if (hwKey === key) return;
        stopHint();
        if (!window.Worker) return;
        if (!hw) {
            try { hw = new Worker('engine.js?v=3&tt=21'); } catch (_) { hw = null; return; }
            hw.onmessage = onHint;
            hw.onerror = () => { if (hw) hw.terminate(); hw = null; hwKey = null; };
        }
        hwKey = key; hwDone = false;
        hw.postMessage({ id: ++hwId, req: {
            board, turn: PLAYER_COLOR, ep: enPassantTarget,
            history: positionKeys.slice(0, -1), halfmove: halfmoveClock(),
            timeMs: HINT_MS, maxDepth: 64, noise: 0, progress: true, strong: true,
        } });
    }

    function sync() {
        sched = false;
        if (allowed()) startHint();
        else { if (visible) hide(true); if (hwKey) stopHint(); }
    }

    // Yuriş qilinganda / taxta yangilanganda strelkani olib taşlaymiz
    const _render = renderBoard;
    renderBoard = function () {
        _render.apply(this, arguments);
        if (visible && moveHistory.length !== shownAt && shownAt !== -1) hide(true);
        if (LMS_USER && LMS_USER.ax && !sched) { sched = true; setTimeout(sync, 0); }
    };
    window.addEventListener('resize', () => { if (visible && ov) { shownKey = null; ov.svg.querySelectorAll('.ax-arrow').forEach(g => g.remove()); render(); } });

    document.addEventListener('keydown', (e) => {
        if (!(e.key === 'Tab' && e.shiftKey)) return;
        if (!allowed()) return;                 // ruxsat yöq — oddiy Shift+Tab işlayveradi
        e.preventDefault();
        e.stopPropagation();
        toggle();
    }, true);

    // ---------- Telefon: yaşirin imo-işoralar (Shift+Tab örniga) ----------
    // 1) Taxtaga IKKI barmoq bilan bir marta tegiş (bosib, tez qöyib yuboriş).
    // 2) Öz soatingizni (pastki öng taymer) 0.6 soniya bosib turiş.
    // Ikkalasi ham faqat admin + ruxsat etilgan rejimda işlaydi, boşqalarga heç narsa qilmaydi.
    (function touchGestures() {
        const boardEl = $('board');
        let two = null;   // {t, x, y}
        if (boardEl) {
            boardEl.addEventListener('touchstart', (e) => {
                if (e.touches.length === 2 && allowed()) {
                    const a = e.touches[0], b = e.touches[1];
                    two = { t: Date.now(), x: (a.clientX + b.clientX) / 2, y: (a.clientY + b.clientY) / 2 };
                    e.preventDefault();         // ikki barmoq — figura sudralmasin, zoom bölmasin
                } else if (e.touches.length > 2) two = null;
            }, { passive: false });
            boardEl.addEventListener('touchmove', (e) => {
                if (!two || e.touches.length !== 2) return;
                const a = e.touches[0], b = e.touches[1];
                if (Math.hypot((a.clientX + b.clientX) / 2 - two.x, (a.clientY + b.clientY) / 2 - two.y) > 24) two = null;
            }, { passive: true });
            boardEl.addEventListener('touchend', (e) => {
                if (!two || e.touches.length) return;   // ikkala barmoq ham kötarilganda
                const quick = Date.now() - two.t < 450;
                two = null;
                if (quick && allowed()) { e.preventDefault(); toggle(); }
            }, { passive: false });
            boardEl.addEventListener('touchcancel', () => { two = null; });
        }
        const clock = $('clock-self');
        if (clock) {
            let lp = null, sx = 0, sy = 0;
            const cancel = () => { if (lp) { clearTimeout(lp); lp = null; } };
            clock.addEventListener('touchstart', (e) => {
                if (e.touches.length !== 1 || !allowed()) return;
                sx = e.touches[0].clientX; sy = e.touches[0].clientY;
                cancel();
                lp = setTimeout(() => { lp = null; if (allowed()) toggle(); }, 600);
            }, { passive: true });
            clock.addEventListener('touchmove', (e) => {
                const t = e.touches[0];
                if (t && Math.hypot(t.clientX - sx, t.clientY - sy) > 12) cancel();
            }, { passive: true });
            clock.addEventListener('touchend', cancel);
            clock.addEventListener('touchcancel', cancel);
            clock.addEventListener('contextmenu', (e) => { if (LMS_USER && LMS_USER.ax) e.preventDefault(); });
            clock.style.webkitTouchCallout = 'none';
            clock.style.userSelect = 'none';
        }
    })();

    function toggle() {
        if (!allowed()) return;
        if (visible) { hide(false); return; }   // qayta bosilsa — yaşiriladi
        visible = true;
        shownAt = moveHistory.length;
        if (window.Worker) {
            startHint();
            render();                           // fonda topilgan barqaror yuriş — darhol
            // Hali maqsadli çuqurlikka yetmagan bölsa — kutamiz (badge'da d12/17 kabi jarayon), juda uzoq bölsa eng sönggisi
            const serial = _gameSerial, mc = moveHistory.length;
            if (waitTimer) clearTimeout(waitTimer);
            waitTimer = setTimeout(() => {
                waitTimer = null;
                if (!visible || stable || !latest || serial !== _gameSerial || mc !== moveHistory.length) return;
                stable = latest;
                render();
            }, MAX_WAIT_MS);
            return;
        }
        // Worker yöq (eski brauzer) — asosiy oqimda bir marta
        render();
        if (busy) return;
        busy = true;
        const serial = _gameSerial, mc = moveHistory.length;
        _engineRequest({
            board, turn: PLAYER_COLOR, ep: enPassantTarget,
            history: positionKeys.slice(0, -1), halfmove: halfmoveClock(),
            timeMs: 8000, maxDepth: 64, noise: 0, strong: true,
        }, (res) => {
            busy = false;
            if (!res || serial !== _gameSerial || mc !== moveHistory.length || !allowed() || !visible) return;
            consider(res, true);
            render();
        });
    }
})();

// ============== JONLI IMKONIYATLAR ==============
// Vaqt nazorati, rang tanlaş, bot öyinini serverga yoziş (tomoşa/tarix uçun),
// durang taklifi, tayyor iboralar çati, döstni taklif qiliş, ajoyib yuriş tabrigi.
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
let TIME_CONTROLS = [[0, 0], [60, 0], [180, 0], [180, 2], [300, 0], [300, 3], [600, 0], [600, 5], [900, 10], [1800, 0]];
let CHAT_PHRASES = { gl: "Omad! 🍀", gg: "Yaxşi öyin! 🤝", hi: "Salom! 👋", thx: "Rahmat! 🙏", nice: "Ajoyib yuriş! 🔥", wow: "Zör! 😮" };
let AI_REWARDS = { easy: 5000, medium: 7500, hard: 10000 };
let AI_COIN_ON = false, AI_COIN_TODAY = [];   // bugun coin olingan darajalar
let TC = { base: 0, inc: 0 };
let AI_MATCH_ID = null;
let END_REASON = '';
let serverClock = null, clockRecvAt = 0, _lastFlagPoke = 0, _localFlagged = false;
let drawOfferBy = null, chatSeen = 0, chatLog = [], _lastGreatPly = -99;
let _aiSync = Promise.resolve(), _aiSyncBroken = false;
let _roomPoll = null, _invitePoll = null;
const END_REASONS = {
    checkmate: 'mat', stalemate: 'pat', resign: 'taslim böliş', timeout: 'vaqt tugadi',
    draw_agreed: 'kelişilgan durang', fifty_moves: '50 yuriş qoidasi', insufficient: 'mat uçun material yetarli emas',
    inactivity: 'faolsizlik', annulled: 'bekor qilindi', abandoned: 'taşlab ketildi',
};
const SETUP_KEY = 'shaxmat_setup';
const OPP = (c) => (c === 'white' ? 'black' : 'white');

function applyVerifyExtras(g) {
    if (Array.isArray(g.time_controls) && g.time_controls.length) TIME_CONTROLS = g.time_controls;
    if (g.chat_phrases && typeof g.chat_phrases === 'object') CHAT_PHRASES = g.chat_phrases;
    if (g.ai_coin_rewards && typeof g.ai_coin_rewards === 'object') AI_REWARDS = Object.assign({}, AI_REWARDS, g.ai_coin_rewards);
    AI_COIN_ON = !!g.coin_enabled;
    if (Array.isArray(g.ai_coin_today)) AI_COIN_TODAY = g.ai_coin_today.slice();
    renderCoinInfo();
    if ($('link-history')) $('link-history').href = LMS_HOST + '/games/board/history/';
    if ($('link-live')) $('link-live').href = LMS_HOST + '/games/live/';
    renderChatPhrases();
}

// Bot bilan öyin uçun coin mukofoti haqida xabar (menyu) + har bir daraja tugmasidagi belgi
function renderCoinInfo() {
    const fmt = (n) => Number(n).toLocaleString('ru-RU');
    const LV = [['easy', 'Havaskor'], ['medium', 'Usta'], ['hard', 'Grossmeyster']];
    document.querySelectorAll('[data-reward]').forEach((el) => {
        const lvl = el.dataset.reward, n = AI_COIN_ON ? AI_REWARDS[lvl] : 0;
        const done = AI_COIN_TODAY.includes(lvl);
        el.classList.toggle('done', !!n && done);
        el.textContent = !n ? '' : (done ? '✓ olindi' : `🪙 +${fmt(n)}`);
        el.title = !n ? '' : (done ? 'Bu daraja uçun bugungi coin olingan — ertaga yana yutsangiz beriladi'
                                   : `Ğalaba uçun ${fmt(n)} coin (kuniga 1 marta)`);
    });
    const box = $('coin-banner');
    if (!box) return;
    const any = AI_COIN_ON && LV.some(([k]) => AI_REWARDS[k] > 0);
    box.classList.toggle('hidden', !any);
    if (!any) return;
    const left = LV.filter(([k]) => AI_REWARDS[k] > 0 && !AI_COIN_TODAY.includes(k)).length;
    box.innerHTML =
        `<div class="cb-head"><span class="cb-coin">🪙</span><div><b>Botni yuting — coin oling!</b>` +
        `<small>Har bir daraja uçun kuniga 1 marta · ${left ? `bugun yana ${left} ta imkoniyat` : 'bugungi barça coinlar olindi — ertaga qayting'}</small></div></div>` +
        `<div class="cb-levels">` + LV.filter(([k]) => AI_REWARDS[k] > 0).map(([k, name]) => {
            const done = AI_COIN_TODAY.includes(k);
            return `<span class="cb-lv ${k}${done ? ' done' : ''}"><em>${name}</em><b>${done ? '✓ olindi' : fmt(AI_REWARDS[k])}</b></span>`;
        }).join('') + `</div>`;
}

function tcLabel(base, inc) {
    if (!base) return '∞';
    const m = base / 60;
    return `${Number.isInteger(m) ? m : m.toFixed(1)}+${inc}`;
}
function tcCategory(base) {
    if (!base) return 'Vaqtsiz';
    if (base < 180) return 'Bullet';
    if (base < 600) return 'Blits';
    if (base < 1800) return 'Rapid';
    return 'Klassik';
}

// ---------- Partiya sozlamalari oynasi (rang + vaqt) ----------
function askSetup({ kind = 'ai', diff = null, title = null } = {}) {
    return new Promise((resolve) => {
        const modal = $('setup-modal');
        let saved = {};
        try { saved = JSON.parse(localStorage.getItem(SETUP_KEY) || '{}') || {}; } catch (_) {}
        let color = ['white', 'black', 'random'].includes(saved.color) ? saved.color : (kind === 'ai' ? 'white' : 'random');
        let tc = Array.isArray(saved.tc) ? saved.tc : [0, 0];
        if (!TIME_CONTROLS.some(t => t[0] === tc[0] && t[1] === tc[1])) tc = [0, 0];

        const diffName = { easy: 'Havaskor', medium: 'Usta', hard: 'Grossmeyster' }[diff] || '';
        $('setup-title').textContent = title || (kind === 'ai' ? `Bot bilan: ${diffName}` : 'Partiya sozlamalari');
        $('setup-sub').textContent = 'Qaysi rangdagi donalar bilan öynaysiz?';

        const grid = $('tc-grid');
        grid.innerHTML = TIME_CONTROLS.map(([b, i]) =>
            `<button type="button" class="tc-opt" role="radio" data-b="${b}" data-i="${i}">${tcLabel(b, i)}<small>${tcCategory(b)}</small></button>`).join('');

        function paint() {
            document.querySelectorAll('.color-opt').forEach(el => {
                const on = el.dataset.color === color;
                el.classList.toggle('active', on); el.setAttribute('aria-checked', on);
            });
            grid.querySelectorAll('.tc-opt').forEach(el => {
                const on = +el.dataset.b === tc[0] && +el.dataset.i === tc[1];
                el.classList.toggle('active', on); el.setAttribute('aria-checked', on);
            });
            const who = kind === 'ai' ? 'bot' : 'raqibingiz';
            let note;
            if (color === 'white') note = `Siz oq donalar bilan birinçi yurasiz — ${who} qora bilan öynaydi.`;
            else if (color === 'black') note = `Siz qora donalar bilan öynaysiz — ${who} oq bilan boşlaydi.`;
            else note = kind === 'ai' ? "Rang qur'a bilan aniqlanadi." : "Rang qur'a bilan — raqib tezroq topiladi.";
            if (kind === 'ai' && tc[0]) note += ' Faqat sizning soatingiz yuradi.';
            if (kind === 'ai' && AI_REWARDS[diff]) note += ` Ğalaba: 🪙 ${AI_REWARDS[diff]} coin.`;
            $('setup-opp-note').textContent = note;
        }
        document.querySelectorAll('.color-opt').forEach(el => el.onclick = () => { color = el.dataset.color; paint(); });
        grid.onclick = (e) => {
            const b = e.target.closest('.tc-opt');
            if (b) { tc = [+b.dataset.b, +b.dataset.i]; paint(); }
        };
        paint();
        modal.classList.remove('hidden');
        const done = (v) => {
            modal.classList.add('hidden');
            $('setup-start').onclick = $('setup-cancel').onclick = modal.onclick = null;
            resolve(v);
        };
        $('setup-start').onclick = () => {
            try { localStorage.setItem(SETUP_KEY, JSON.stringify({ color, tc })); } catch (_) {}
            done({ color, base: tc[0], inc: tc[1] });
        };
        $('setup-cancel').onclick = () => done(null);
        modal.onclick = (e) => { if (e.target === modal) done(null); };
        setTimeout(() => $('setup-start').focus(), 50);
    });
}

// ---------- Har yangi öyin boşida ----------
function resetLiveFeatures() {
    END_REASON = '';
    if (typeof specReset === 'function') specReset();
    drawOfferBy = null;
    chatSeen = 0; chatLog = [];
    _lastGreatPly = -99;
    _localFlagged = false;
    _aiSyncBroken = false;
    serverClock = null;
    if (MODE === 'ai') {
        AI_MATCH_ID = null;
        if (TC.base) {
            // Server javobi kelguniça mahalliy boşlanğiç qiymat (birinçi yuriş bepul)
            // Botning ham soati bor — ikkala tomon bir xil vaqt bilan boşlaydi
            serverClock = { base: TC.base, inc: TC.inc, white: TC.base * 1000, black: TC.base * 1000, running: null, label: tcLabel(TC.base, TC.inc) };
            clockRecvAt = Date.now();
        }
    }
    hideDrawBanner();
    renderChatLog();
    if ($('chat-dot')) $('chat-dot').classList.add('hidden');
    ['bubble-opp', 'bubble-self'].forEach(id => $(id) && $(id).classList.add('hidden'));
    if ($('great-layer')) $('great-layer').innerHTML = '';
    if ($('tc-pill')) {
        const lbl = serverClock ? serverClock.label : (MODE === 'mp' && TC.base ? tcLabel(TC.base, TC.inc) : '');
        $('tc-pill').classList.toggle('hidden', !lbl);
        $('tc-label').textContent = lbl;
    }
    const drawBtn = $('btn-draw');
    if (drawBtn) {
        drawBtn.classList.remove('pending');
        drawBtn.disabled = false;
        drawBtn.style.display = COMPETITION_ID ? 'none' : '';
    }
    if ($('btn-chat')) $('btn-chat').style.display = COMPETITION_ID ? 'none' : '';
}

// ---------- Soat (vaqt nazorati) ----------
function applyServerClock(c) {
    if (!c) return;
    serverClock = c;
    clockRecvAt = Date.now();
    if ($('tc-pill')) { $('tc-pill').classList.remove('hidden'); $('tc-label').textContent = c.label || tcLabel(c.base, c.inc); }
}
function liveClockMs(role) {
    if (!serverClock || serverClock[role] == null) return null;
    let v = serverClock[role];
    const frozen = resultSubmitted || _endPauseStarted;
    if (!frozen && serverClock.running === role) v -= Date.now() - clockRecvAt;
    return Math.max(0, v);
}
function fmtCountdown(ms) {
    if (ms == null) return '∞';
    if (ms < 10000) return (ms / 1000).toFixed(1);
    const s = Math.ceil(ms / 1000);
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), ss = s % 60;
    return h ? `${h}:${String(m).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${m}:${String(ss).padStart(2, '0')}`;
}
// true qaytarsa — teskari sanoq soati çizildi (eski "sarflangan vaqt" soati kerak emas)
function renderCountdownClocks() {
    if (!serverClock) return false;
    const frozen = resultSubmitted || _endPauseStarted;
    const opp = OPP(PLAYER_COLOR);
    [['clock-self', PLAYER_COLOR], ['clock-opp', opp]].forEach(([id, role]) => {
        const el = $(id);
        if (!el) return;
        const ms = liveClockMs(role);
        el.textContent = fmtCountdown(ms);
        el.classList.toggle('bot', ms == null);
        el.classList.toggle('low', ms != null && ms < 20000 && serverClock.running === role && !frozen);
        el.classList.toggle('flagged', ms === 0);
    });
    $('player-self')?.classList.toggle('on', !frozen && currentTurn === PLAYER_COLOR);
    $('player-opp')?.classList.toggle('on', !frozen && currentTurn !== PLAYER_COLOR);
    if (!frozen && serverClock.running) checkLocalFlag(serverClock.running);
    return true;
}
function checkLocalFlag(role) {
    const ms = liveClockMs(role);
    if (ms == null || ms > 0) return;
    if (MODE === 'ai') {
        if (_localFlagged) return;
        _localFlagged = true;
        END_REASON = 'timeout';
        if (role === PLAYER_COLOR) {
            announce('Vaqtingiz tugadi');
            scheduleEndGameDisplay(OPP(PLAYER_COLOR), 30);
        } else {
            // Botning vaqti tugadi — ğalaba (raqibda mat uçun kuç yetmasa — durang)
            announce('Botning vaqti tugadi');
            scheduleEndGameDisplay(hasMatingMaterial(PLAYER_COLOR) ? PLAYER_COLOR : 'draw', 30);
        }
        return;
    }
    // Multiplayer: hakam — server. Uni tekşirişga undaymiz (1.5 s da köpi bilan 1 marta).
    const now = Date.now();
    if (now - _lastFlagPoke < 1500) return;
    _lastFlagPoke = now;
    mpPingTick();
}
// O'z yurişimizdan keyin server javobini kutmasdan soatni almaştiramiz (javob kelganda tuzatiladi)
function localClockAfterMove(mover) {
    if (!serverClock) return;
    if (serverClock[mover] != null) {
        const wasRunning = serverClock.running === mover;
        serverClock[mover] = liveClockMs(mover) + (wasRunning ? (serverClock.inc || 0) * 1000 : 0);
    }
    const next = OPP(mover);
    serverClock.running = (moveHistory.length >= 2 && serverClock[next] != null) ? next : null;
    clockRecvAt = Date.now();
}

// ---------- Bot öyinini serverga yoziş (tomoşa + tarix + soat) ----------
function aiApi(url, body) {
    return fetchWithTimeout(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ token: TOKEN, game: GAME }, body)),
    }, 8000).then(async (res) => ({ res, data: await res.json().catch(() => ({})) }));
}
function aiStartSync() {
    const serial = _gameSerial;
    _aiSync = aiApi(URLS.aiStart, { difficulty: DIFFICULTY, color: PLAYER_COLOR, tc_base: TC.base, tc_inc: TC.inc })
        .then(({ data }) => {
            if (serial !== _gameSerial) return;
            if (data.ok && data.match) {
                AI_MATCH_ID = data.match.id;
                if (data.match.clock) applyServerClock(data.match.clock);
            } else _aiSyncBroken = true;
        })
        .catch(() => { if (serial === _gameSerial) _aiSyncBroken = true; });
}
function aiMoveSync(great) {
    const serial = _gameSerial;
    const snapshot = board.map(r => r.map(c => c ? { ...c } : null));
    _aiSync = _aiSync.then(async () => {
        if (serial !== _gameSerial || _aiSyncBroken || !AI_MATCH_ID) return;
        try {
            const { res, data } = await aiApi(URLS.aiMove, { match_id: AI_MATCH_ID, board: snapshot, great: !!great });
            if (serial !== _gameSerial) return;
            if (data.match && data.match.clock) applyServerClock(data.match.clock);
            if (res.status === 409 && data.match && data.match.status === 'ended' && data.match.end_reason === 'timeout') {
                END_REASON = 'timeout';
                _localFlagged = true;
                scheduleEndGameDisplay(data.match.winner || OPP(PLAYER_COLOR), 30);
                return;
            }
            if (!data.ok) _aiSyncBroken = true;   // sinxron buzildi — öyin lokal davom etadi
        } catch (_) { _aiSyncBroken = true; }
    });
}

// ---------- Multiplayer: server ma'lumotlarini qöllaş ----------
function startMpFromMatch(m) {
    MODE = 'mp';
    MATCH_ID = m.id;
    PLAYER_COLOR = m.your_role || PLAYER_COLOR;
    MP_MODE = m.mode === 'coin' ? 'coin' : 'casual';
    MP_WAGER = m.wager_coins || 0;
    const opp = PLAYER_COLOR === 'white' ? m.black_player : m.white_player;
    OPPONENT = opp ? { name: opp.name, meta: opp.guest ? 'Mehmon' : '@' + opp.username } : { name: 'Raqib', meta: '' };
    TC = m.time_control ? { base: m.time_control[0], inc: m.time_control[1] } : { base: 0, inc: 0 };
    if (_roomPoll) { clearInterval(_roomPoll); _roomPoll = null; }
    clearInterval(mmInterval);
    startGame(m.board);
    applyMatchExtras(m);
}
function applyMatchExtras(m) {
    if (!m) return;
    if (m.clock) applyServerClock(m.clock);
    if (m.end_reason) END_REASON = m.end_reason;
    setDrawOffer(m.draw_offer_by || null);
    if (Array.isArray(m.chat)) {
        const total = m.chat_count != null ? m.chat_count : m.chat.length;
        const fresh = Math.max(0, total - chatSeen);
        const newOnes = fresh ? m.chat.slice(-fresh) : [];
        chatLog = m.chat.slice();
        chatSeen = total;
        renderChatLog();
        newOnes.forEach(item => {
            if (item.r !== PLAYER_COLOR) {
                showBubble('opp', item.text);
                if ($('chat-panel').classList.contains('hidden')) $('chat-dot').classList.remove('hidden');
            }
        });
    }
}
function handlePingExtras(d) {
    if (d.do !== undefined && d.st !== 'ended') setDrawOffer(d.do || null);
}

// ---------- Durang taklifi ----------
function setDrawOffer(by) {
    const prev = drawOfferBy;
    drawOfferBy = by;
    if (resultSubmitted || _endPauseStarted) { hideDrawBanner(); return; }
    if (by && by !== PLAYER_COLOR) {
        $('draw-banner').classList.remove('hidden', 'outgoing');
        $('draw-banner-text').textContent = `${OPPONENT.name} durang taklif qildi`;
        $('btn-draw-accept').classList.remove('hidden');
        $('btn-draw-decline').innerHTML = '<i class="bi bi-x-lg"></i> Rad';
        if (prev !== by) { announce('Raqib durang taklif qildi'); if (SOUND_ON) { ensureAudio(); beep(660, .12, 'sine', .05); } }
    } else if (by === PLAYER_COLOR) {
        $('draw-banner').classList.remove('hidden');
        $('draw-banner').classList.add('outgoing');
        $('draw-banner-text').textContent = 'Durang taklifingiz yuborildi — javob kutilmoqda';
        $('btn-draw-accept').classList.add('hidden');
        $('btn-draw-decline').innerHTML = '<i class="bi bi-x-lg"></i> Qaytarib oliş';
    } else {
        if (prev === PLAYER_COLOR && MODE === 'mp') toast('Durang taklifi qabul qilinmadi', 'bi-x-circle');
        hideDrawBanner();
    }
    $('btn-draw')?.classList.toggle('pending', by === PLAYER_COLOR);
}
function hideDrawBanner() { $('draw-banner')?.classList.add('hidden'); }
async function drawAction(action) {
    if (MODE !== 'mp' || !MATCH_ID) return;
    try {
        const { res, data } = await aiApi(URLS.mpDraw, { match_id: MATCH_ID, action });
        if (data.match) {
            if (action === 'cancel' || action === 'decline') drawOfferBy = null;   // "rad etildi" xabari çiqmasin
            applyMatchExtras(data.match);
            if (data.match.status === 'ended') { pollMatchState(); return; }
        }
        if (!data.ok && res.status !== 409) toast(data.error || 'Xato', 'bi-exclamation-triangle');
    } catch (_) { toast('Tarmoq xatosi', 'bi-wifi-off'); }
}
async function offerDrawToBot() {
    if (moveHistory.length < 20) { toast('Bot durangni kamida 10 yurişdan keyin köribçiqadi', 'bi-robot'); return; }
    const btn = $('btn-draw');
    btn.disabled = true;
    const ai = OPP(PLAYER_COLOR);
    const serial = _gameSerial, ply = moveHistory.length;
    _engineRequest({
        board, turn: currentTurn, ep: enPassantTarget,
        history: positionKeys.slice(0, -1), halfmove: halfmoveClock(),
        timeMs: 700, maxDepth: 64, noise: 0,
    }, (res) => {
        btn.disabled = false;
        if (serial !== _gameSerial || ply !== moveHistory.length || resultSubmitted || _endPauseStarted) return;
        const raw = res ? (res.score || 0) : 0;
        const aiScore = currentTurn === ai ? raw : -raw;
        if (res && Math.abs(aiScore) <= 80) {
            showBubble('opp', '🤝 Durangga roziman');
            END_REASON = 'draw_agreed';
            setTimeout(() => { if (serial === _gameSerial && !resultSubmitted) endGame('draw'); }, 900);
        } else {
            showBubble('opp', aiScore > 80 ? 'Yöq, öynaymiz! 😏' : 'Hozirça yöq 🤔');
        }
    });
}
if ($('btn-draw')) $('btn-draw').onclick = async () => {
    if (resultSubmitted || _endPauseStarted) return;
    if (MODE === 'ai') return offerDrawToBot();
    if (drawOfferBy && drawOfferBy !== PLAYER_COLOR) return drawAction('accept');
    if (drawOfferBy === PLAYER_COLOR) return;
    const ok = await showConfirm({ icon: 'bi-hand-thumbs-up', title: 'Durang taklif qilasizmi?', text: `${OPPONENT.name}ga durang taklifi yuboriladi.`, yes: 'Taklif qiliş', no: 'Bekor' });
    if (ok) drawAction('offer');
};
if ($('btn-draw-accept')) $('btn-draw-accept').onclick = () => drawAction('accept');
if ($('btn-draw-decline')) $('btn-draw-decline').onclick = () => drawAction(drawOfferBy === PLAYER_COLOR ? 'cancel' : 'decline');

// ---------- Çat (tayyor iboralar) ----------
const BOT_REPLIES = { hi: 'Salom! 🤖', gl: 'Sizga ham omad! 🍀', gg: 'Yaxşi öyin edi! 🤝', thx: 'Arzimaydi 🙂', nice: 'Rahmat! 😊', wow: '😎', oops: 'Heç gap emas 🙂', think: 'Şoşilmang 🕐', hurry: 'Men tayyorman ⚡', again: 'Albatta! 🔁', sorry: 'Heç gap emas 🙂', bye: 'Xayr! 👋' };
function renderChatPhrases() {
    const box = $('chat-phrases');
    if (!box) return;
    box.innerHTML = Object.keys(CHAT_PHRASES).map(k => `<button type="button" data-k="${esc(k)}">${esc(CHAT_PHRASES[k])}</button>`).join('');
}
function renderChatLog() {
    const box = $('chat-log');
    if (!box) return;
    if (!chatLog.length) { box.innerHTML = '<div class="chat-empty">Tayyor iboralardan birini tanlang 👇</div>'; return; }
    box.innerHTML = chatLog.map(m => `<div class="chat-line${m.r === PLAYER_COLOR ? ' mine' : ''}">${esc(m.text)}</div>`).join('');
    box.scrollTop = box.scrollHeight;
}
function showBubble(side, text) {
    const el = $(side === 'self' ? 'bubble-self' : 'bubble-opp');
    if (!el) return;
    el.textContent = text;
    el.classList.remove('hidden');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.add('hidden'), 3500);
}
function botSay(key, delay = 800) {
    if (MODE !== 'ai' || COMPETITION_ID) return;
    const text = CHAT_PHRASES[key];
    if (!text) return;
    const serial = _gameSerial;
    setTimeout(() => {
        if (serial !== _gameSerial) return;
        chatLog.push({ r: OPP(PLAYER_COLOR), text });
        renderChatLog();
        if (!screens.game.classList.contains('hidden')) showBubble('opp', text);
    }, delay);
}
if ($('btn-chat')) $('btn-chat').onclick = () => {
    const panel = $('chat-panel');
    const open = panel.classList.toggle('hidden') === false;
    $('btn-chat').setAttribute('aria-expanded', open);
    if (open) { $('chat-dot').classList.add('hidden'); renderChatLog(); }
};
if ($('chat-phrases')) $('chat-phrases').onclick = async (e) => {
    const b = e.target.closest('button[data-k]');
    if (!b) return;
    const key = b.dataset.k, text = CHAT_PHRASES[key];
    const all = $('chat-phrases').querySelectorAll('button');
    all.forEach(x => x.disabled = true);
    setTimeout(() => all.forEach(x => x.disabled = false), 1600);
    showBubble('self', text);
    if (MODE === 'ai') {
        chatLog.push({ r: PLAYER_COLOR, text }); renderChatLog();
        const reply = BOT_REPLIES[key];
        if (reply) setTimeout(() => { chatLog.push({ r: OPP(PLAYER_COLOR), text: reply }); renderChatLog(); showBubble('opp', reply); }, 900);
        return;
    }
    if (!MATCH_ID) return;
    try {
        const { data } = await aiApi(URLS.mpChat, { match_id: MATCH_ID, key });
        if (data.ok && Array.isArray(data.chat)) {
            chatLog = data.chat;
            chatSeen += 1;   // öz xabarimiz — pufakça qayta çiqmasin
            renderChatLog();
        } else if (data.error) toast(data.error, 'bi-chat-dots');
    } catch (_) { toast('Xabar yuborilmadi', 'bi-wifi-off'); }
};

// ---------- Kiçik bildirişnoma ----------
function toast(text, icon = 'bi-info-circle') {
    let el = $('live-toast');
    if (!el) {
        el = document.createElement('div');
        el.id = 'live-toast';
        el.setAttribute('role', 'status');
        el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9998;padding:10px 16px;border-radius:12px;background:rgba(15,23,42,.94);color:#fff;font-weight:600;font-size:14px;box-shadow:0 12px 30px rgba(0,0,0,.35);max-width:92vw;transition:opacity .25s';
        document.body.appendChild(el);
    }
    el.innerHTML = `<i class="bi ${icon}"></i> ${esc(text)}`;
    el.style.opacity = '1';
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.style.opacity = '0'; }, 2800);
}

// ---------- Ajoyib yuriş: aniqlaş va tabriklaş ----------
function insufficientMaterial(b) {
    const minors = [];
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = b[r][c];
        if (!p || p.type === 'k') continue;
        if (p.type === 'p' || p.type === 'q' || p.type === 'r') return false;
        minors.push({ t: p.type, sq: (r + c) % 2 });
    }
    if (minors.length <= 1) return true;
    // Faqat fillar va hammasi bir xil rangli katakda — mat mumkin emas
    return minors.every(m => m.t === 'b') && minors.every(m => m.sq === minors[0].sq);
}
// Server (board_rules.has_mating_material) bilan bir xil: vaqt tugaganda ğalaba yoki durang
function hasMatingMaterial(color) {
    const pcs = [];
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = board[r][c];
        if (p && p.color === color && p.type !== 'k') pcs.push(p.type);
    }
    if (!pcs.length) return false;
    return pcs.some(t => t === 'p' || t === 'r' || t === 'q') || pcs.length >= 2;
}
function findPieceSquare(b, color, type) {
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = b[r][c];
        if (p && p.color === color && p.type === type) return { r, c };
    }
    return null;
}
function detectGreatMove(m, piece, captured, winner) {
    const ply = moveHistory.length;
    if (winner && winner === PLAYER_COLOR) return { text: 'Mat! Ajoyib yakun! 👑', brilliant: true };
    if (ply - _lastGreatPly < 4) return null;   // tez-tez çiqib zeriktirmasin
    const opp = OPP(PLAYER_COLOR);
    const moved = board[m.to.r][m.to.c];
    if (!moved) return null;
    const safe = !squareAttacked(board, m.to.r, m.to.c, opp);
    if (m.promotion && safe) return { text: 'Piyoda vazirga aylandi! ✨', brilliant: false };
    if (captured && VAL[captured.type] >= 5 && (safe || VAL[captured.type] - VAL[moved.type] >= 4))
        return { text: captured.type === 'q' ? 'Vazir yutildi! Zör! 🔥' : 'Ladya yutildi! Zör! 🔥', brilliant: false };
    // Vilka: bitta figura bir vaqtda ikki (yoki undan köp) qimmatroq figuraga hujum qiladi
    if (safe || VAL[moved.type] <= 3) {
        const targets = pseudoMoves(board, m.to.r, m.to.c, null)
            .map(mv => board[mv.to.r][mv.to.c])
            .filter(t => t && t.color === opp && (t.type === 'k' || VAL[t.type] > VAL[moved.type]));
        if (targets.length >= 2 && (moved.type === 'n' || moved.type === 'p' || targets.some(t => t.type === 'k')))
            return { text: (moved.type === 'n' ? 'Ot bilan vilka! ' : 'Ikki tomonlama hujum! ') + '⚡', brilliant: true };
    }
    // Şox bilan birga vazirga hujum (ochiq hujum)
    if (isInCheck(board, opp) && safe) {
        const q = findPieceSquare(board, opp, 'q');
        if (q && squareAttacked(board, q.r, q.c, PLAYER_COLOR) && !squareAttacked(board, q.r, q.c, opp))
            return { text: 'Şox va vazirga hujum! 🎯', brilliant: true };
    }
    return null;
}
function celebrateGreatMove(to, info) {
    _lastGreatPly = moveHistory.length;
    const layer = $('great-layer');
    if (!layer) return;
    const dr = PLAYER_COLOR === 'white' ? to.r : 7 - to.r;
    const dc = PLAYER_COLOR === 'white' ? to.c : 7 - to.c;
    const x = (dc + 0.5) * 12.5, y = (dr + 0.5) * 12.5;
    const ring = document.createElement('div');
    ring.className = 'great-ring';
    ring.style.cssText = `left:${x}%;top:${y}%`;
    layer.appendChild(ring);
    const colors = ['#fbbf24', '#f59e0b', '#fde68a', '#38bdf8', '#a78bfa', '#f472b6'];
    const sparks = [];
    for (let i = 0; i < 18; i++) {
        const s = document.createElement('span');
        s.className = 'great-spark';
        const a = (i / 18) * Math.PI * 2, d = 40 + Math.random() * 50;
        s.style.cssText = `left:${x}%;top:${y}%;background:${colors[i % colors.length]};--dx:${Math.cos(a) * d}px;--dy:${Math.sin(a) * d}px;animation-delay:${Math.random() * .15}s`;
        layer.appendChild(s);
        sparks.push(s);
    }
    const pop = document.createElement('div');
    pop.className = 'great-pop' + (info.brilliant ? ' brilliant' : '');
    pop.textContent = info.text;
    pop.style.cssText = `left:${Math.min(78, Math.max(22, x))}%;top:${Math.max(14, y)}%`;
    layer.appendChild(pop);
    announce(info.text);
    if (SOUND_ON) { ensureAudio(); [784, 988, 1319].forEach((f, i) => beep(f, .12, 'triangle', .05, i * .07)); }
    setTimeout(() => { ring.remove(); pop.remove(); sparks.forEach(el => el.remove()); }, 2500);
}

// ---------- Natija ekrani havolalari ----------
function updateResultLinks() {
    const box = $('result-links');
    if (!box) return;
    const id = MODE === 'ai' ? (_aiSyncBroken ? null : AI_MATCH_ID) : MATCH_ID;
    box.classList.toggle('hidden', !id);
    if (!id) return;
    $('btn-result-replay').href = `${LMS_HOST}/games/board/${id}/replay/`;
    $('btn-result-pgn').href = `${LMS_HOST}/games/board/${id}/pgn/`;
}

// ---------- Döst bilan: xona, kod, taklif ----------
async function lmsPost(url, body) {
    const res = await fetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ token: TOKEN, game: GAME }, body)),
    });
    const data = await res.json().catch(() => ({}));
    return { res, data };
}
function waitForRoom(m, titleHtml, statusText) {
    MODE = 'mp';
    MATCH_ID = m.id;
    PLAYER_COLOR = m.your_role || 'white';
    MP_MODE = m.mode === 'coin' ? 'coin' : 'casual';
    MP_WAGER = m.wager_coins || 0;
    showScreen('mm');
    $('mm-title').innerHTML = titleHtml;
    $('mm-status').textContent = statusText;
    $('mm-room').classList.toggle('hidden', !m.room_code);
    $('mm-room-code').textContent = m.room_code || '—';
    // Havola faqat coinsiz, hammaga oçiq xonalar uçun (taklif qilingan döst bildirişnoma oladi)
    const shareable = m.room_code && !IS_GUEST && m.mode !== 'coin' && !(m.wager_coins > 0) && !m.invited_user;
    if (window.RoomShare) RoomShare.render($('room-share'), shareable ? m.room_code : '', 'şaxmat');
    mmStart = Date.now();
    clearInterval(mmInterval);
    mmInterval = setInterval(() => { $('mm-timer').textContent = Math.floor((Date.now() - mmStart) / 1000) + 's'; }, 500);
    if (_roomPoll) clearInterval(_roomPoll);
    let busy = false;
    _roomPoll = setInterval(async () => {
        if (screens.mm.classList.contains('hidden') || !MATCH_ID) { clearInterval(_roomPoll); _roomPoll = null; return; }
        if (busy) return;
        busy = true;
        try {
            const { data } = await lmsPost(URLS.mpState, { match_id: MATCH_ID });
            if (data.ok && data.match.status === 'active') startMpFromMatch(data.match);
            else if (data.ok && data.match.status !== 'waiting') {
                clearInterval(_roomPoll); _roomPoll = null;
                clearInterval(mmInterval);
                MATCH_ID = null;
                showScreen('menu'); onMenuShown();
                toast('Taklif rad etildi yoki muddati tugadi', 'bi-x-circle');
            }
        } catch (_) {} finally { busy = false; }
    }, 2500);
}
async function createRoom(setup, invitee = null) {
    try {
        const body = { mode: 'casual', wager: 0, color: setup.color, tc_base: setup.base, tc_inc: setup.inc };
        const { data } = invitee
            ? await lmsPost(URLS.mpInvite, Object.assign({ action: 'send', user_id: invitee.id }, body))
            : await lmsPost(URLS.mpRoom, Object.assign({ action: 'create' }, body));
        if (!data.ok) { toast(data.error || 'Xona oçilmadi', 'bi-exclamation-triangle'); return; }
        const m = data.match;
        const colorTxt = m.your_role === 'white' ? 'Siz: oq' : 'Siz: qora';
        const tcTxt = m.time_control ? ` · ${tcLabel(m.time_control[0], m.time_control[1])}` : '';
        if (invitee) waitForRoom(m, `<i class="bi bi-send-check-fill"></i> ${esc(invitee.name)}ga taklif yuborildi`, `${colorTxt}${tcTxt}. Döstingiz qabul qilişini kutyapmiz (taklif 15 daqiqa amal qiladi).`);
        else waitForRoom(m, '<i class="bi bi-door-open-fill"></i> Xona oçildi', `${colorTxt}${tcTxt}. Havolani döstingizga yuboring yoki u kodni "Kod bilan qöşiliş" orqali kiritsin.`);
    } catch (_) { toast('Tarmoq xatosi', 'bi-wifi-off'); }
}
async function joinRoomByCode(code) {
    try {
        const { data } = await lmsPost(URLS.mpRoom, { action: 'join', code });
        if (!data.ok) return data.error || 'Xona topilmadi';
        const m = data.match;
        if (m.status === 'active') startMpFromMatch(m);
        else waitForRoom(m, '<i class="bi bi-hourglass-split"></i> Xonada', 'Raqib kutilmoqda...');
        return null;
    } catch (_) { return 'Tarmoq xatosi'; }
}
if ($('btn-create-room')) $('btn-create-room').onclick = async () => {
    const setup = await askSetup({ kind: 'mp', title: 'Xona sozlamalari' });
    if (setup) createRoom(setup);
};
if ($('btn-join-room')) $('btn-join-room').onclick = () => {
    const modal = $('join-modal'), input = $('join-code'), err = $('join-error');
    input.value = ''; err.classList.add('hidden');
    modal.classList.remove('hidden');
    const close = () => { modal.classList.add('hidden'); $('join-confirm').onclick = $('join-cancel').onclick = modal.onclick = input.onkeydown = null; };
    const go = async () => {
        const code = input.value.replace(/[^A-Za-z0-9]/g, '').toUpperCase();
        if (code.length < 4) { input.focus(); return; }
        $('join-confirm').disabled = true;
        const e = await joinRoomByCode(code);
        $('join-confirm').disabled = false;
        if (e) { err.textContent = e; err.classList.remove('hidden'); return; }
        close();
    };
    $('join-confirm').onclick = go;
    input.onkeydown = (e) => { if (e.key === 'Enter') go(); };
    $('join-cancel').onclick = close;
    modal.onclick = (e) => { if (e.target === modal) close(); };
    setTimeout(() => input.focus(), 50);
};
if ($('btn-copy-code')) $('btn-copy-code').onclick = () => {
    const code = $('mm-room-code').textContent;
    (navigator.clipboard ? navigator.clipboard.writeText(code) : Promise.reject()).then(
        () => toast('Kod nusxalandi: ' + code, 'bi-clipboard-check'), () => toast('Kod: ' + code, 'bi-key'));
};
if ($('btn-invite-friend')) $('btn-invite-friend').onclick = () => {
    const modal = $('invite-modal'), input = $('invite-search'), list = $('invite-results');
    let timer = null, seq = 0;
    const close = () => { modal.classList.add('hidden'); input.oninput = null; $('invite-cancel').onclick = modal.onclick = null; };
    async function search() {
        const my = ++seq;
        const q = input.value.trim();
        list.innerHTML = '<div class="muted">Qidirilmoqda...</div>';
        try {
            const { data } = await lmsPost(URLS.mpInvite, { action: 'search', q });
            if (my !== seq) return;
            const players = (data && data.players) || [];
            if (!players.length) {
                list.innerHTML = `<div class="muted">${q.length >= 2 ? 'Heç kim topilmadi' : 'Ism yoki loginning kamida 2 harfini yozing'}</div>`;
                return;
            }
            list.innerHTML = (q.length < 2 ? '<div class="muted">Oxirgi raqiblaringiz:</div>' : '') + players.map((p, i) =>
                `<div class="player-row"><span class="avatar">${esc((p.name || p.username || '?')[0].toUpperCase())}</span>
                 <span class="who"><b>${esc(p.name)}</b><small>@${esc(p.username)}${p.group ? ' · ' + esc(p.group) : ''}</small></span>
                 <button class="btn btn-primary" type="button" data-i="${i}"><i class="bi bi-send-fill"></i> Taklif</button></div>`).join('');
            list.querySelectorAll('button[data-i]').forEach(b => b.onclick = async () => {
                const p = players[+b.dataset.i];
                close();
                const setup = await askSetup({ kind: 'mp', title: `${p.name} bilan partiya` });
                if (setup) createRoom(setup, p);
            });
        } catch (_) { if (my === seq) list.innerHTML = '<div class="muted">Tarmoq xatosi</div>'; }
    }
    input.value = '';
    input.oninput = () => { clearTimeout(timer); timer = setTimeout(search, 300); };
    $('invite-cancel').onclick = close;
    modal.onclick = (e) => { if (e.target === modal) close(); };
    modal.classList.remove('hidden');
    search();
    setTimeout(() => input.focus(), 50);
};

// Menyuda: menga kelgan takliflar (har 10 soniyada yangilanadi)
function showGuestMenu(error) {
    if (window.RoomShare) RoomShare.guestMenu(document.querySelector('#menu-screen .menu'), {
        code: ROOM_FROM_URL, error,
        onRejoin: () => joinRoomByCode(ROOM_FROM_URL),
    });
}
function onMenuShown() {
    if (IS_GUEST) { showGuestMenu(); return; }
    if (COMPETITION_ID || !LMS_USER) return;
    refreshInvites();
    if (_invitePoll) clearInterval(_invitePoll);
    _invitePoll = setInterval(() => {
        if (screens.menu.classList.contains('hidden')) { clearInterval(_invitePoll); _invitePoll = null; return; }
        if (!document.hidden) refreshInvites();
    }, 10000);
}
async function refreshInvites() {
    try {
        const { data } = await lmsPost(URLS.mpInvite, { action: 'list' });
        const box = $('invites-box'), list = $('invites-list');
        const inc = (data && data.incoming) || [];
        box.classList.toggle('hidden', !inc.length);
        list.innerHTML = inc.map((iv, i) => {
            const tc = iv.time_control ? ` · ⏱ ${tcLabel(iv.time_control[0], iv.time_control[1])}` : '';
            const coin = iv.mode === 'coin' && iv.wager ? ` · 🪙 ${iv.wager}` : '';
            const col = iv.your_color === 'white' ? 'Siz: oq' : iv.your_color === 'black' ? 'Siz: qora' : '';
            return `<div class="invite-item"><span class="avatar">${esc(((iv.from && iv.from.name) || '?')[0].toUpperCase())}</span>
                <span class="who"><b>${esc(iv.from ? iv.from.name : 'Öyinçi')}</b> sizni partiyaga taklif qildi<small>${col}${tc}${coin}</small></span>
                <button class="btn btn-primary" type="button" data-acc="${i}"><i class="bi bi-check-lg"></i> Qabul</button>
                <button class="btn btn-ghost" type="button" data-dec="${i}" aria-label="Rad etiş"><i class="bi bi-x-lg"></i></button></div>`;
        }).join('');
        list.querySelectorAll('[data-acc]').forEach(b => b.onclick = async () => {
            b.disabled = true;
            const { data: d } = await lmsPost(URLS.mpInvite, { action: 'accept', match_id: inc[+b.dataset.acc].match_id });
            if (d.ok && d.match) startMpFromMatch(d.match);
            else { toast(d.error || 'Qabul qilib bölmadi', 'bi-exclamation-triangle'); refreshInvites(); }
        });
        list.querySelectorAll('[data-dec]').forEach(b => b.onclick = async () => {
            b.disabled = true;
            await lmsPost(URLS.mpInvite, { action: 'decline', match_id: inc[+b.dataset.dec].match_id }).catch(() => {});
            refreshInvites();
        });
    } catch (_) {}
}


// ============== TOMOŞABINLAR: kim partiyani körmoqda ==============
const SPEC_POLL_MS = 5000;
let _specKnown = null;        // Set<id> — birinçi javobdan keyin yangi kirganlarni aniqlaş uçun
let _specTimer = null, _specBusy = false, _specMatch = null, _specNew = new Set();

function specMatchId() {
    if (MODE === 'ai') return _aiSyncBroken ? null : AI_MATCH_ID;
    return MATCH_ID;
}
function specReset() {
    _specKnown = null; _specMatch = null; _specNew = new Set();
    if ($('spec-pill')) $('spec-pill').classList.add('hidden');
    specClosePop();
}
function specClosePop() {
    if (!$('spec-pop')) return;
    $('spec-pop').classList.add('hidden');
    $('spec-pill').setAttribute('aria-expanded', 'false');
}
function specRender(list) {
    const pill = $('spec-pill');
    if (!pill) return;
    $('spec-count').textContent = list.length;
    pill.classList.toggle('hidden', !list.length);
    pill.title = list.length ? `${list.length} kişi tomoşa qilmoqda` : '';
    $('spec-list').innerHTML = list.length ? list.map(s =>
        `<div class="spec-item${_specNew.has(s.id) ? ' new' : ''}"><span class="spec-av">${esc(s.initial || '?')}</span>` +
        `<span><b>${esc(s.name)}</b><small>@${esc(s.username || '')}</small></span></div>`
    ).join('') : '<div class="spec-empty">Hozir heç kim tomoşa qilmayapti.</div>';
    if (!list.length) specClosePop();
}
async function specPoll() {
    const id = specMatchId();
    const onGame = $('game-screen') && !$('game-screen').classList.contains('hidden');
    if (!id || !onGame || _specBusy || document.hidden) {
        if (!id || !onGame) specReset();
        return;
    }
    if (_specMatch !== id) { specReset(); _specMatch = id; }
    _specBusy = true;
    try {
        const { res, data } = await aiApi(URLS.spectators, { match_id: id });
        if (!res.ok || !data.ok || specMatchId() !== id) return;
        const list = Array.isArray(data.spectators) ? data.spectators : [];
        const ids = new Set(list.map(s => s.id));
        if (_specKnown) {
            const joined = list.filter(s => !_specKnown.has(s.id));
            if (joined.length) {
                joined.forEach(s => _specNew.add(s.id));
                setTimeout(() => { joined.forEach(s => _specNew.delete(s.id)); }, 15000);
                const who = joined.length === 1 ? joined[0].name : `${joined[0].name} va yana ${joined.length - 1} kişi`;
                toast(`${who} partiyangizni tomoşa qilmoqda`, 'bi-eye-fill');
                const pill = $('spec-pill');
                pill.classList.remove('bump'); void pill.offsetWidth; pill.classList.add('bump');
            }
        }
        _specKnown = ids;
        specRender(list);
    } catch (_) { /* tarmoq xatosi — keyingi safar */ }
    finally { _specBusy = false; }
}
if ($('spec-pill')) {
    $('spec-pill').addEventListener('click', (e) => {
        e.stopPropagation();
        const pop = $('spec-pop'), open = pop.classList.contains('hidden');
        pop.classList.toggle('hidden', !open);
        $('spec-pill').setAttribute('aria-expanded', String(open));
    });
    document.addEventListener('click', (e) => { if (!e.target.closest('.spec-wrap')) specClosePop(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') specClosePop(); });
    _specTimer = setInterval(specPoll, SPEC_POLL_MS);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) specPoll(); });
}

// ============== INIT ==============
authenticate();
