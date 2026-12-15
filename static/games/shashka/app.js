/* =============================================================
 * ŞAŞKA — LMS içidagi öyin (app.js)
 * -------------------------------------------------------------
 * Rejimlar:
 *   • AI (Easy/Medium/Hard)
 *   • Multiplayer (LMS öquvçilari bilan, polling-based)
 * ============================================================= */

// ============== URL PARAMS / CONFIG ==============
const params = new URLSearchParams(window.location.search);
const TOKEN    = params.get('token') || '';
const GAME     = params.get('game')  || 'shashka';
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
    aiStart: `${API_BASE}/ai/start/`,
    aiMove:  `${API_BASE}/ai/move/`,
    spectators: `${API_BASE}/board/spectators/`,
};
const LMS_HOST = API_BASE.replace(/\/api\/v1\/games\/external\/?$/, '');

let LMS_USER = null;
let IS_GUEST = false;   // havola orqali kirgan, login qilmagan mehmon (games/guest.py)
const ROOM_FROM_URL = (params.get('room') || '').replace(/[^A-Za-z0-9]/g, '').slice(0, 8).toUpperCase();
let SERVICE_FEE_PCT = 15;   // coin tikilganda ğoliblikdan uşlanadigan xizmat haqi (%)

// ============== TEMA TIZIMI ==============
const THEME_KEY = 'shashka_theme';
const THEMES = ['wood', 'walnut', 'emerald', 'ocean', 'marble'];

function applyTheme(theme) {
    if (!THEMES.includes(theme)) theme = 'wood';
    document.body.setAttribute('data-theme', theme);
    localStorage.setItem(THEME_KEY, theme);
    // Faol swatch belgilaş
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

// ============== STATE ==============
const $ = (id) => document.getElementById(id);
// Screen-reader announcer — pushes short status text into the live region (#sr-announcer)
function announce(text) { const el = $('sr-announcer'); if (el) el.textContent = text; }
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
    auth:  $('auth-screen'),
    menu:  $('menu-screen'),
    mm:    $('matchmaking-screen'),
    game:  $('game-screen'),
    result:$('result-screen'),
};

function showScreen(name) {
    Object.values(screens).forEach(s => s.classList.add('hidden'));
    screens[name].classList.remove('hidden');
}

// ============== LIGHT / DARK MODE ==============
const MODE_KEY        = 'shashka_mode';
const MODE_MANUAL_KEY = 'shashka_mode_manual';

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
const SOUND_KEY = 'shashka_sound';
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

function playMove()    { if (!SOUND_ON) return; ensureAudio(); beep(320, 0.06, 'triangle', 0.05); }
function playCapture() { if (!SOUND_ON) return; ensureAudio(); beep(220, 0.09, 'sawtooth', 0.05); beep(140, 0.12, 'sawtooth', 0.04, 0.05); }
function playKing()    { if (!SOUND_ON) return; ensureAudio(); [523.25, 783.99].forEach((f, i) => beep(f, 0.14, 'sine', 0.05, i * 0.1)); }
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

// Mode: 'ai' | 'mp'
// AI diff: 'easy' | 'medium' | 'hard'
let MODE = 'ai';
let DIFFICULTY = 'medium';
let PLAYER_COLOR = 'white';    // mp: 'white' or 'black'
let OPPONENT = { name: 'AI', meta: 'Kompyuter raqib' };
let MATCH_ID = null;
let COMP_INFO = null;     // musobaqa urinişlari holati
let board = [];
let selected = null;
let possibleMoves = [];
let currentTurn = 'white';
let moveHistory = [];
let captureChainPiece = null;
let timerInterval = null;
let pollInterval = null;
let mmInterval = null;
let gameStartTs = 0;
let resultSubmitted = false;
let capturedByWhite = [];   // black pieces eaten by white
let capturedByBlack = [];
let mpCaptureAccum = 0;      // captures made since the last sendMpMove (multi-jump chains can hold several)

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
    if (!TOKEN || !URLS.verify) {
        return showAuthError('<i class="bi bi-lock-fill"></i> Taşqi token topilmadi. LMS orqali kiring.');
    }
    try {
        const { res, data } = await verifyRequest();
        if (!res.ok || !data.ok) {
            return showAuthError('<i class="bi bi-x-octagon-fill"></i> Autentifikatsiya xatosi: ' + (data.error || 'Noma\'lum'));
        }
        LMS_USER = data.user;
        IS_GUEST = !!(LMS_USER && LMS_USER.guest);
        if (IS_GUEST) {
            document.body.classList.add('guest-mode');
            if ($('btn-back')) $('btn-back').href = (window.RoomShare ? RoomShare.origin : '') + '/';
        }
        if (data.game && data.game.service_fee_percent != null) SERVICE_FEE_PCT = data.game.service_fee_percent;
        applyRewardTags(data.game && data.game.ai_coin_rewards);
        // Coin tikiliş faqat şaxmatda yoqilgan — boşqa öyinlarda coin tugmasini yaşiramiz
        if (data.game && data.game.coin_enabled === false) {
            const coinBtn = $('btn-find-coin');
            if (coinBtn) coinBtn.style.display = 'none';
        }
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
                showGuestMenu();
                const err = ROOM_FROM_URL ? await joinRoomByCode(ROOM_FROM_URL) : 'Xona kodi topilmadi';
                if (err) showGuestMenu(err);
            } else if (ROOM_FROM_URL) {
                joinRoomByCode(ROOM_FROM_URL).then(err => { if (err) showToastMsg(err); });
            }
        }
    } catch (e) {
        showAuthError('<i class="bi bi-wifi-off"></i> Tarmoq xatosi: ' + e.message);
    }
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

// ============== MENU ==============
document.querySelectorAll('.diff-btn').forEach(btn => {
    btn.onclick = async () => {
        const color = await askColor(true);
        if (!color) return;
        MODE = 'ai';
        DIFFICULTY = btn.dataset.diff;
        OPPONENT = {
            name: 'AI',
            meta: { easy:"Oson",  medium:"Örta", hard:"Qiyin" }[DIFFICULTY],
        };
        PLAYER_COLOR = color === 'random' ? (Math.random() < 0.5 ? 'white' : 'black') : color;
        startGame();
    };
});

// ============== CUSTOM CONFIRM MODAL (sandbox-safe) ==============
function showConfirm({ title = "Tasdiqlaş", text = "Davom etişni xohlaysizmi?", icon = "bi-exclamation-triangle-fill", yes = "Ha", no = "Bekor qiliş" } = {}) {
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
    const color = await askColor(false);
    if (color) findMultiplayerMatch('casual', 0, color);
};
// ============== DÖST BILAN: XONA (kod / havola) ==============
let _roomPoll = null;
function showToastMsg(msg) {
    const el = document.createElement('div');
    el.setAttribute('role', 'status');
    el.textContent = msg;
    el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9998;padding:10px 16px;border-radius:12px;background:rgba(15,23,42,.94);color:#fff;font-weight:600;font-size:14px;box-shadow:0 12px 30px rgba(0,0,0,.35);max-width:92vw;transition:opacity .25s';
    document.body.appendChild(el);
    setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 300); }, 2600);
}
function showGuestMenu(error) {
    if (window.RoomShare) RoomShare.guestMenu(document.querySelector('#menu-screen .menu'), {
        code: ROOM_FROM_URL, error, onRejoin: () => joinRoomByCode(ROOM_FROM_URL),
    });
}
async function roomPost(body) {
    const res = await fetch(URLS.mpRoom, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ token: TOKEN, game: GAME }, body)),
    });
    return res.json().catch(() => ({}));
}
function startMpFromMatch(m) {
    MODE = 'mp';
    MATCH_ID = m.id;
    PLAYER_COLOR = m.your_role || PLAYER_COLOR;
    MP_MODE = m.mode === 'coin' ? 'coin' : 'casual';
    MP_WAGER = m.wager_coins || 0;
    if (m.annulled) MP_ANNULLED = m.annulled;
    const opp = PLAYER_COLOR === 'white' ? m.black_player : m.white_player;
    OPPONENT = opp ? { name: opp.name, meta: opp.guest ? 'Mehmon' : '@' + opp.username } : { name: 'Raqib', meta: '' };
    if (_roomPoll) { clearInterval(_roomPoll); _roomPoll = null; }
    clearInterval(mmInterval);
    startGame(m.board);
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
    const shareable = m.room_code && !IS_GUEST && m.mode !== 'coin' && !(m.wager_coins > 0) && !m.invited_user;
    if (window.RoomShare) RoomShare.render($('room-share'), shareable ? m.room_code : '', 'şaşka');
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
            const res = await fetch(URLS.mpState, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID }),
            });
            const data = await res.json();
            if (data.ok && data.match.status === 'active') startMpFromMatch(data.match);
            else if (data.ok && data.match.status !== 'waiting') {
                clearInterval(_roomPoll); _roomPoll = null;
                clearInterval(mmInterval);
                MATCH_ID = null;
                showScreen('menu');
                showToastMsg('Xona yopildi');
            }
        } catch (_) {} finally { busy = false; }
    }, 2500);
}
async function joinRoomByCode(code) {
    try {
        const data = await roomPost({ action: 'join', code });
        if (!data.ok) return data.error || 'Xona topilmadi';
        const m = data.match;
        if (m.status === 'active') startMpFromMatch(m);
        else waitForRoom(m, '<i class="bi bi-hourglass-split"></i> Xonada', 'Raqib kutilmoqda...');
        return null;
    } catch (_) { return 'Tarmoq xatosi'; }
}
if ($('btn-create-room')) $('btn-create-room').onclick = async () => {
    const color = await askColor(false);
    if (!color) return;
    try {
        const data = await roomPost({ action: 'create', mode: 'casual', wager: 0, color, tc_base: 0, tc_inc: 0 });
        if (!data.ok) { showToastMsg(data.error || 'Xona oçilmadi'); return; }
        const m = data.match;
        waitForRoom(m, '<i class="bi bi-door-open-fill"></i> Xona oçildi',
            `${m.your_role === 'white' ? 'Siz: oq' : 'Siz: qora'}. Havolani döstingizga yuboring yoki u kodni "Kod bilan qöşiliş" orqali kiritsin.`);
    } catch (_) { showToastMsg('Tarmoq xatosi'); }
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

$('btn-find-coin').onclick   = async () => {
    const w = await askWager();
    if (w == null) return;
    const color = await askColor(false);
    if (color) findMultiplayerMatch('coin', w, color);
};

// ============== WAGER MODAL ==============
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
        // fee boxni reset qiliş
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

// ============== FULLSCREEN ==============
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
    if (!document.fullscreenElement) {
        (el.requestFullscreen || el.webkitRequestFullscreen)?.call(el);
    } else {
        (document.exitFullscreen || document.webkitExitFullscreen)?.call(document);
    }
}

// ============== BOARD INIT ==============
function initBoard() {
    board = Array.from({ length: 8 }, () => Array(8).fill(null));
    for (let r = 0; r < 3; r++)
        for (let c = 0; c < 8; c++)
            if ((r + c) % 2 === 1) board[r][c] = { color: 'black', king: false };
    for (let r = 5; r < 8; r++)
        for (let c = 0; c < 8; c++)
            if ((r + c) % 2 === 1) board[r][c] = { color: 'white', king: false };
}

// ============== START GAME ==============
function startGame(initialState = null) {
    if (typeof specReset === 'function') specReset();
    autoFullscreen();
    if (!initialState) initBoard(); else board = initialState;
    selected = null;
    possibleMoves = [];
    currentTurn = 'white';
    moveHistory = [];
    capturedByWhite = [];
    capturedByBlack = [];
    captureChainPiece = null;
    resultSubmitted = false;
    _endPauseStarted = false;
    if (_endPauseTimer) { clearInterval(_endPauseTimer); _endPauseTimer = null; }
    const _ovl = document.getElementById('end-pause-overlay'); if (_ovl) _ovl.remove();
    lastSeenMoveCount = 0;
    gameStartTs = Date.now();
    _gameSerial++;
    _aiChainPlan = null;
    resetClocks();
    $('player-self')?.classList.toggle('is-black', PLAYER_COLOR === 'black');
    $('player-opp')?.classList.toggle('is-black', PLAYER_COLOR !== 'black');

    // Mode-specific header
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

    // You / Opponent display
    $('player-name').textContent = LMS_USER.name || LMS_USER.username;
    $('player-meta').textContent = IS_GUEST ? 'Mehmon' : (LMS_USER.group || (MODE === 'ai' ? 'Siz' : 'Öquvçi'));
    $('opp-name').textContent = OPPONENT.name;
    $('opp-meta').textContent = OPPONENT.meta || '';
    $('role-self').innerHTML = PLAYER_COLOR === 'white' ? '<i class="bi bi-circle"></i>' : '<i class="bi bi-circle-fill"></i>';
    $('role-opp').innerHTML  = PLAYER_COLOR === 'white' ? '<i class="bi bi-circle-fill"></i>' : '<i class="bi bi-circle"></i>';

    $('moves-list').innerHTML = '';
    $('submit-status').className = 'submit-status';
    $('submit-status').innerHTML = '<i class="bi bi-broadcast"></i> Natija yuborilmoqda...';
    $('move-counter').textContent = '0';
    mpPollFailCount = 0;
    hideReconnectOverlay();

    showScreen('game');
    positionKeys = [];
    recordPosition();
    renderCoords();
    renderBoard();
    updateTurnUI();
    startTimer();

    // Multiplayer polling — versiyaga asoslangan moslaşuvçan usul
    if (pollInterval) clearInterval(pollInterval);
    if (MODE === 'mp') {
        startPolling();
    } else {
        ckAiStart();
        if (PLAYER_COLOR !== 'white') setTimeout(aiMove, 600);   // oq (bot) boşlaydi
    }
}

// ===== VERSIYAGA ASOSLANGAN MOSLAŞUVÇAN POLLING =====
// Har safar ARZON `mp/ping` (bitta qator: mc/status/turn) söraladi. Faqat
// biror narsa özgarsa (yuriş soni/holat/navbat) — BIR MARTA töliq
// pollMatchState() (taxta + reconcile) çaqiriladi. Bu köp öyinçi bir vaqtda
// öynaganda serverni engillaştiradi. Raqib yurişini kutayotganda tez (~1s),
// öz navbatimizda sekin (~3s) söraymiz.
function _pollDelay() {
    if (MODE !== 'mp' || resultSubmitted || _endPauseStarted) return 3000;
    return (currentTurn !== PLAYER_COLOR) ? 1000 : 3000;   // raqibni kutsak — tez
}
async function mpPingTick() {
    if (!MATCH_ID || resultSubmitted || _endPauseStarted) return;
    try {
        const res = await fetch(URLS.mpPing, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        });
        const d = await res.json();
        if (!d.ok) { if (res.status === 403) showSessionExpired(); return; }
        mpPollFailCount = 0; hideReconnectOverlay();
        // Özgariş bölsa — töliq holatni olamiz (reconcile şu yerda)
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

function renderCoords() {
    const flip = PLAYER_COLOR === 'black';
    const files = flip ? ['h','g','f','e','d','c','b','a'] : ['a','b','c','d','e','f','g','h'];
    const ranks = flip ? ['1','2','3','4','5','6','7','8'] : ['8','7','6','5','4','3','2','1'];
    $('coords-top').innerHTML = files.map(f => `<span>${f}</span>`).join('');
    $('coords-bottom').innerHTML = $('coords-top').innerHTML;
    $('coords-left').innerHTML = ranks.map(r => `<span>${r}</span>`).join('');
    $('coords-right').innerHTML = $('coords-left').innerHTML;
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
    if (timerInterval) clearInterval(timerInterval);
    timerInterval = setInterval(() => {
        const s = Math.floor((Date.now() - gameStartTs) / 1000);
        const mm = String(Math.floor(s / 60)).padStart(2, '0');
        const ss = String(s % 60).padStart(2, '0');
        $('timer').textContent = `${mm}:${ss}`;
        renderClocks();
    }, 500);
}

// Baho şkalasi: dona va damkalar farqi (pastki tomon — öyinçining rangi)
const EVAL_KEY = 'shashka_eval';
function updateEvalBar() {
    const fill = $('eval-fill');
    if (!fill) return;
    const { w, b, wk, bk } = countPieces();
    const cp = ((w - b) + 1.5 * (wk - bk)) * 100;   // oq nuqtai nazaridan
    const mine = PLAYER_COLOR === 'white' ? cp : -cp;
    const clamped = Math.max(-1000, Math.min(1000, mine));
    fill.style.height = (50 + clamped / 20) + '%';
    $('eval-num').textContent = (Math.abs(cp) / 100).toFixed(1);
    $('eval-bar').classList.toggle('flipped', mine < 0);
}
function applyEvalPref(on) {
    document.body.classList.toggle('eval-off', !on);
    const btn = $('btn-eval-toggle');
    if (btn) btn.setAttribute('aria-pressed', on ? 'true' : 'false');
}
applyEvalPref(localStorage.getItem(EVAL_KEY) !== '0');
if ($('btn-eval-toggle')) $('btn-eval-toggle').onclick = () => {
    const on = document.body.classList.contains('eval-off');
    localStorage.setItem(EVAL_KEY, on ? '1' : '0');
    applyEvalPref(on);
};

// ============== RENDER ==============
function renderBoard() {
    const boardEl = $('board');
    // Miltillaşning oldini oliş: kataklarni avval fragmentda yiğib, keyin
    // bitta atomik almaştiriş bilan qöyamiz (innerHTML='' böş kadr bermaydi).
    const frag = document.createDocumentFragment();
    const flip = PLAYER_COLOR === 'black'; // qora bölsa, doskani aylantiriş

    for (let rr = 0; rr < 8; rr++) {
        for (let cc = 0; cc < 8; cc++) {
            const r = flip ? 7 - rr : rr;
            const c = flip ? 7 - cc : cc;
            const cell = document.createElement('div');
            const isDark = (r + c) % 2 === 1;
            cell.className = 'cell ' + (isDark ? 'dark' : 'light');
            cell.dataset.r = r; cell.dataset.c = c;
            const square = String.fromCharCode(97 + c) + (8 - r);
            if (isDark) {
                cell.onclick = () => onCellClick(r, c);
                cell.tabIndex = 0;
                cell.setAttribute('role', 'gridcell');
                cell.addEventListener('keydown', (e) => {
                    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onCellClick(r, c); }
                });
            } else {
                cell.tabIndex = -1;
                cell.setAttribute('aria-hidden', 'true');
            }

            // Oxirgi yuriş belgisi — from + to kataklari. Manzil (to) kuçliroq.
            const last = moveHistory[moveHistory.length - 1];
            if (last && last.from && last.to) {
                const isTo = last.to[0] === r && last.to[1] === c;
                const isFrom = last.from[0] === r && last.from[1] === c;
                if (isTo || isFrom) cell.classList.add('last-move');
                if (isTo) cell.classList.add('last-move-to');
            }

            if (selected && selected.r === r && selected.c === c) cell.classList.add('selected');
            const move = possibleMoves.find(m => m.r === r && m.c === c);
            if (move) cell.classList.add(move.captures.length ? 'capture' : 'possible');

            const piece = board[r][c];
            if (piece) {
                const p = document.createElement('div');
                p.className = `piece ${piece.color}${piece.king ? ' king' : ''}`;
                if (piece.color === PLAYER_COLOR && currentTurn === PLAYER_COLOR) p.classList.add('movable');
                // Tanlangan yuriş şu duşman donasini yesa — "capturable" belgisi (pulsing halqa)
                if (selected && possibleMoves.some(m => m.captures.some(cap => cap.r === r && cap.c === c))) {
                    p.classList.add('capturable');
                }
                cell.appendChild(p);
                if (isDark) {
                    const pieceLabel = piece.king ? (piece.color === 'white' ? 'oq damka' : 'qora damka') : (piece.color === 'white' ? 'oq dona' : 'qora dona');
                    cell.setAttribute('aria-label', `${square}, ${pieceLabel}`);
                }
            } else if (isDark) {
                cell.setAttribute('aria-label', `${square}, böş`);
            }
            frag.appendChild(cell);
        }
    }
    boardEl.replaceChildren(frag);   // bitta atomik almaştiriş — miltillaşsiz
    updateCapturedDisplay();
}

function updateCapturedDisplay() {
    // Yegan donalar öyinçi kartoçkasida, farq (+2) bilan
    const diff = capturedByWhite.length - capturedByBlack.length;   // oq nuqtai nazaridan
    const html = (list, adv) => list.slice(0, 12).map(c => `<span class="cap-disc ${c.color}"></span>`).join('')
        + (list.length > 12 ? `<small>+${list.length - 12}</small>` : '')
        + (adv > 0 ? `<span class="adv">+${adv}</span>` : '');
    const mineW = PLAYER_COLOR === 'white';
    const selfEl = $('caps-self'), oppEl = $('caps-opp');
    if (selfEl) selfEl.innerHTML = html(mineW ? capturedByWhite : capturedByBlack, mineW ? diff : -diff);
    if (oppEl) oppEl.innerHTML = html(mineW ? capturedByBlack : capturedByWhite, mineW ? -diff : diff);
}

function updateTurnUI() {
    const indicator = $('turn-indicator');
    const myTurn = currentTurn === PLAYER_COLOR;
    const chipIcon = currentTurn === 'white' ? '<i class="bi bi-circle"></i>' : '<i class="bi bi-circle-fill"></i>';

    if (myTurn) {
        indicator.innerHTML = `${chipIcon} Sizning yurişingiz`;
        indicator.classList.remove('opponent');
        $('player-self').classList.add('active');
        $('player-opp').classList.remove('active');
        hideReconnectOverlay();
        announce('Sizning yurişingiz');
    } else {
        const oppLabel = MODE === 'ai'
            ? '<i class="bi bi-robot"></i> AI öylayapti...'
            : `${chipIcon} ${OPPONENT.name} yurmoqda...`;
        indicator.innerHTML = oppLabel;
        indicator.classList.add('opponent');
        $('player-self').classList.remove('active');
        $('player-opp').classList.add('active');
        // Reconnect banner (if any) is owned by pollMatchState; turn-pill itself shows opponent's-turn state
        announce(MODE === 'ai' ? 'AI öylayapti' : `${OPPONENT.name} yurmoqda`);
    }
    $('move-counter').textContent = moveHistory.length;
    switchClock();
    renderClocks();
    updateEvalBar();
}

// ============== SUDRAB YURIŞ ==============
// Bosib-bosib yuriş (onCellClick) saqlanadi; sudraş — qöşimça qulaylik (sichqonça va barmoq).
// renderBoard() kataklarni qayta yaratadi, şuning uçun elementlarni har safar qayta topamiz.
(function initDrag() {
    const boardEl = $('board');
    if (!boardEl || !window.PointerEvent) return;
    let drag = null, suppressClick = false;
    const cellOf = (r, c) => boardEl.querySelector(`.cell[data-r="${r}"][data-c="${c}"]`);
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
        drag = { r, c, x: e.clientX, y: e.clientY, ghost: null, id: e.pointerId };
    });
    boardEl.addEventListener('pointermove', (e) => {
        if (!drag || e.pointerId !== drag.id) return;
        if (!drag.ghost) {
            if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) < 6) return;
            if (!captureChainPiece && (!selected || selected.r !== drag.r || selected.c !== drag.c)) onCellClick(drag.r, drag.c);
            const cell = cellOf(drag.r, drag.c);
            const pieceEl = cell && cell.querySelector('.piece');
            if (!pieceEl || !(selected || captureChainPiece)) { drag = null; return; }
            const rect = pieceEl.getBoundingClientRect();
            // Taxta kengligidagi konteyner — CSS ölçamlari (cqw) taxtadagidek qolsin
            const g = document.createElement('div');
            g.className = 'drag-ghost-wrap';
            g.style.width = boardEl.clientWidth + 'px';
            const clone = pieceEl.cloneNode(true);
            clone.classList.add('drag-ghost');
            clone.style.width = rect.width + 'px'; clone.style.height = rect.height + 'px';
            g.appendChild(clone);
            g._w = rect.width; g._h = rect.height;
            document.body.appendChild(g);
            drag.ghost = g;
            cell.classList.add('dragging');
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
        const from = cellOf(d.r, d.c); if (from) from.classList.remove('dragging');
        suppressClick = true;
        setTimeout(() => { suppressClick = false; }, 0);
        const target = e.type === 'pointerup' ? cellAt(e.clientX, e.clientY) : null;
        if (target && (+target.dataset.r !== d.r || +target.dataset.c !== d.c)) onCellClick(+target.dataset.r, +target.dataset.c);
    };
    boardEl.addEventListener('pointerup', finish);
    boardEl.addEventListener('pointercancel', finish);
    // Sudraşdan keyingi "click" tanlovni buzmasin
    boardEl.addEventListener('click', (e) => { if (suppressClick) { e.stopPropagation(); e.preventDefault(); } }, true);
})();

// ============== GAME LOGIC ==============
function inBounds(r, c) { return r >= 0 && r < 8 && c >= 0 && c < 8; }

function getMovesForPiece(r, c, mustCaptureOnly = false) {
    const piece = board[r][c];
    if (!piece) return [];
    const moves = [];
    const captures = [];

    if (piece.king) {
        const dirs = [[-1,-1],[-1,1],[1,-1],[1,1]];
        for (const [dr, dc] of dirs) {
            let nr = r + dr, nc = c + dc, foundEnemy = null;
            while (inBounds(nr, nc)) {
                const t = board[nr][nc];
                if (!t) {
                    if (foundEnemy) captures.push({ r: nr, c: nc, captures: [foundEnemy] });
                    else moves.push({ r: nr, c: nc, captures: [] });
                } else if (t.color !== piece.color) {
                    if (foundEnemy) break;
                    foundEnemy = { r: nr, c: nc };
                } else break;
                nr += dr; nc += dc;
            }
        }
    } else {
        const forward = piece.color === 'white' ? -1 : 1;
        for (const dc of [-1, 1]) {
            const nr = r + forward, nc = c + dc;
            if (inBounds(nr, nc) && !board[nr][nc]) moves.push({ r: nr, c: nc, captures: [] });
        }
        for (const dr of [-1, 1]) for (const dc of [-1, 1]) {
            const er = r + dr, ec = c + dc, lr = r + 2*dr, lc = c + 2*dc;
            if (inBounds(lr, lc) && board[er][ec] && board[er][ec].color !== piece.color && !board[lr][lc]) {
                captures.push({ r: lr, c: lc, captures: [{ r: er, c: ec }] });
            }
        }
    }
    return captures.length ? captures : (mustCaptureOnly ? [] : moves);
}

function hasAnyCaptureFor(color) {
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++)
        if (board[r][c]?.color === color && getMovesForPiece(r, c, true).length) return true;
    return false;
}

function getLegalMovesForPiece(r, c) {
    const piece = board[r][c];
    if (!piece) return [];
    const must = hasAnyCaptureFor(piece.color);
    return getMovesForPiece(r, c, must);
}

function onCellClick(r, c) {
    if (resultSubmitted || _endPauseStarted) return;
    if (currentTurn !== PLAYER_COLOR) return;  // not your turn

    if (captureChainPiece) {
        const m = possibleMoves.find(x => x.r === r && x.c === c);
        if (m) return doMove(captureChainPiece.r, captureChainPiece.c, m);
        return;
    }

    const piece = board[r][c];
    if (piece && piece.color === PLAYER_COLOR) {
        const moves = getLegalMovesForPiece(r, c);
        if (moves.length) {
            selected = { r, c };
            possibleMoves = moves;
            renderBoard();
        }
    } else if (selected) {
        const m = possibleMoves.find(x => x.r === r && x.c === c);
        if (m) doMove(selected.r, selected.c, m);
    }
}

function doMove(fromR, fromC, move, isRemote = false) {
    const piece = board[fromR][fromC];
    board[move.r][move.c] = piece;
    board[fromR][fromC] = null;
    for (const cap of move.captures) {
        const eaten = board[cap.r][cap.c];
        if (eaten) {
            if (piece.color === 'white') capturedByWhite.push(eaten);
            else capturedByBlack.push(eaten);
            if (!isRemote) mpCaptureAccum++; // tracked so multi-jump chains report their full capture count to the opponent
        }
        board[cap.r][cap.c] = null;
    }

    let becameKing = false;
    if (!piece.king) {
        if (piece.color === 'white' && move.r === 0) { piece.king = true; becameKing = true; }
        if (piece.color === 'black' && move.r === 7) { piece.king = true; becameKing = true; }
    }

    if (becameKing) playKing();
    else if (move.captures.length > 0) playCapture();
    else playMove();

    logMove(piece.color, fromR, fromC, move.r, move.c, move.captures.length > 0, becameKing);

    // Multi-jump
    if (!isRemote && move.captures.length > 0 && !becameKing) {
        const next = getMovesForPiece(move.r, move.c, true);
        if (next.length) {
            captureChainPiece = { r: move.r, c: move.c };
            selected = { r: move.r, c: move.c };
            possibleMoves = next;
            renderBoard();
            // AGAR AI bölsa, zanjirning keyingi yurişini avtomatik bajaramiz
            if (MODE === 'ai' && currentTurn !== PLAYER_COLOR) {
                setTimeout(aiMove, 450);
            }
            return;
        }
    }

    captureChainPiece = null;
    selected = null;
    possibleMoves = [];
    currentTurn = (currentTurn === 'white') ? 'black' : 'white';
    recordPosition();
    if (MODE === 'ai') ckAiMove();

    renderBoard();
    updateTurnUI();

    // Öyin tugaganini aniqlaş (lokal — endGame ham çaqirilişi mumkin)
    const winner = checkGameEnd();

    // Multiplayer: yurişni serverga yuboramiz (öyin tugagan bölsa winner bilan),
    // söng 30s körib çiqiş oynasini ikkala tomon uçun körsatamiz.
    if (MODE === 'mp' && !isRemote) {
        _localMovePending = true;
        sendMpMove(winner).then(match => {
            if (winner) scheduleEndGameDisplay((match && match.winner) || winner, 30);
        }).finally(() => { _localMovePending = false; });
        if (winner) return;
    }

    if (winner) return;

    // AI move
    if (MODE === 'ai' && currentTurn !== PLAYER_COLOR) {
        setTimeout(aiMove, 500);
    }
}

function logMove(color, fr, fc, tr, tc, cap, king) {
    const li = document.createElement('li');
    if (color !== PLAYER_COLOR) li.classList.add('opp');
    const notation = `${String.fromCharCode(97 + fc)}${8 - fr}${cap ? 'x' : '-'}${String.fromCharCode(97 + tc)}${8 - tr}${king ? ' ♛' : ''}`;
    li.textContent = notation;
    appendMoveLi(li);
    moveHistory.push({ color, from: [fr, fc], to: [tr, tc], capture: cap, king });
}

// ============== AI ==============
function countPieces() {
    let w = 0, b = 0, wk = 0, bk = 0;
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = board[r][c];
        if (!p) continue;
        if (p.color === 'white') { w++; if (p.king) wk++; }
        else                     { b++; if (p.king) bk++; }
    }
    return { w, b, wk, bk };
}

// ==== Parametrlangan helpers (search uçun) ====
function _hasAnyCaptureOnBoard(b, color) {
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = b[r][c];
        if (p?.color === color) {
            const m = _getSingleStepMovesOnBoard(b, r, c, true);
            if (m.length) return true;
        }
    }
    return false;
}

// Bir qadamli yurish/yutish generatori — board parametr sifatida
function _getSingleStepMovesOnBoard(b, r, c, mustCaptureOnly = false) {
    const piece = b[r][c];
    if (!piece) return [];
    const moves = [];
    const captures = [];

    if (piece.king) {
        const dirs = [[-1,-1],[-1,1],[1,-1],[1,1]];
        for (const [dr, dc] of dirs) {
            let nr = r + dr, nc = c + dc, foundEnemy = null;
            while (nr >= 0 && nr < 8 && nc >= 0 && nc < 8) {
                const t = b[nr][nc];
                if (!t) {
                    if (foundEnemy) captures.push({ r: nr, c: nc, captures: [foundEnemy] });
                    else moves.push({ r: nr, c: nc, captures: [] });
                } else if (t.color !== piece.color) {
                    if (foundEnemy) break;
                    foundEnemy = { r: nr, c: nc };
                } else break;
                nr += dr; nc += dc;
            }
        }
    } else {
        const forward = piece.color === 'white' ? -1 : 1;
        for (const dc of [-1, 1]) {
            const nr = r + forward, nc = c + dc;
            if (nr >= 0 && nr < 8 && nc >= 0 && nc < 8 && !b[nr][nc]) {
                moves.push({ r: nr, c: nc, captures: [] });
            }
        }
        for (const dr of [-1, 1]) for (const dc of [-1, 1]) {
            const er = r + dr, ec = c + dc, lr = r + 2*dr, lc = c + 2*dc;
            if (lr >= 0 && lr < 8 && lc >= 0 && lc < 8 &&
                b[er]?.[ec] && b[er][ec].color !== piece.color && !b[lr][lc]) {
                captures.push({ r: lr, c: lc, captures: [{ r: er, c: ec }] });
            }
        }
    }
    return captures.length ? captures : (mustCaptureOnly ? [] : moves);
}

// Doska klonlaş
function _cloneBoardOf(b) { return b.map(row => row.map(c => c ? {...c} : null)); }

// Bir yurişni doskaga qöllaş (zanjir bölmasa)
function _applySingleOnBoard(b, fromR, fromC, mv) {
    const piece = { ...b[fromR][fromC] };
    b[fromR][fromC] = null;
    for (const cap of mv.captures) b[cap.r][cap.c] = null;
    let becameKing = false;
    if (!piece.king) {
        if (piece.color === 'white' && mv.r === 0) { piece.king = true; becameKing = true; }
        if (piece.color === 'black' && mv.r === 7) { piece.king = true; becameKing = true; }
    }
    b[mv.r][mv.c] = piece;
    return { becameKing };
}

// Töliq multi-jump zanjirlarini generatsiya qiliş (har bir variant alohida).
// steps — single-step jumplar ketma-ketligi (UI uçun)
function _enumerateChains(b, fromR, fromC, startR, startC, accumCaps, becameKingSoFar, accumSteps) {
    const piece = b[fromR][fromC];
    if (!piece) return [];
    const jumps = _getSingleStepMovesOnBoard(b, fromR, fromC, true);
    if (!jumps.length || becameKingSoFar) {
        if (accumCaps.length === 0) return [];
        return [{
            fromR: startR, fromC: startC,
            move: { r: fromR, c: fromC, captures: accumCaps.slice() },
            becameKing: becameKingSoFar,
            steps: accumSteps.slice(),
        }];
    }
    const out = [];
    for (const j of jumps) {
        const nb = _cloneBoardOf(b);
        const { becameKing } = _applySingleOnBoard(nb, fromR, fromC, j);
        const step = { r: j.r, c: j.c, captures: j.captures.slice() };
        const sub = _enumerateChains(
            nb, j.r, j.c, startR, startC,
            accumCaps.concat(j.captures),
            becameKingSoFar || becameKing,
            accumSteps.concat([step])
        );
        if (sub.length) out.push(...sub);
        else {
            out.push({
                fromR: startR, fromC: startC,
                move: { r: j.r, c: j.c, captures: accumCaps.concat(j.captures) },
                becameKing: becameKingSoFar || becameKing,
                steps: accumSteps.concat([step]),
            });
        }
    }
    return out;
}

// AI uçun barça "töliq" yurişlar (zanjir bilan)
function _getAllMovesForSearch(b, color) {
    const all = [];
    const must = _hasAnyCaptureOnBoard(b, color);
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        if (b[r][c]?.color !== color) continue;
        if (must) {
            const chains = _enumerateChains(b, r, c, r, c, [], false, []);
            for (const ch of chains) all.push(ch);
        } else {
            const simple = _getSingleStepMovesOnBoard(b, r, c, false);
            for (const m of simple) all.push({
                fromR: r, fromC: c, move: m, becameKing: false,
                steps: [{ r: m.r, c: m.c, captures: [] }],
            });
        }
    }
    return all;
}

function _applyFullMoveOnBoard(b, am) {
    const piece = { ...b[am.fromR][am.fromC] };
    b[am.fromR][am.fromC] = null;
    for (const cap of am.move.captures) b[cap.r][cap.c] = null;
    if (!piece.king) {
        if (piece.color === 'white' && am.move.r === 0) piece.king = true;
        if (piece.color === 'black' && am.move.r === 7) piece.king = true;
    }
    b[am.move.r][am.move.c] = piece;
}

// === Kuçaytirilgan eval ===
function _evalBoard(b, aiColor) {
    let s = 0;
    const oppColor = aiColor === 'white' ? 'black' : 'white';
    let aiCount = 0, oppCount = 0, aiKings = 0, oppKings = 0;

    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const pc = b[r][c];
        if (!pc) continue;

        // Material: şoh = 3x qimmatroq
        let pv = pc.king ? 300 : 100;

        if (!pc.king) {
            // Oldinga yuriş bonusi (promotsiyaga yaqin)
            const advRow = pc.color === 'white' ? (7 - r) : r;
            pv += advRow * 8;
            // Oxirgi qatorda tura (xavfsiz)
            if ((pc.color === 'white' && r === 7) || (pc.color === 'black' && r === 0)) pv += 15;
        } else {
            // Şoh: markazga yaqinroq bölişi kerak
            const cr = Math.abs(3.5 - r), cc2 = Math.abs(3.5 - c);
            pv += (7 - cr - cc2) * 3;
        }

        // Markaz nazorati (3x4 markaziy maydon)
        if (r >= 2 && r <= 5 && c >= 2 && c <= 5) pv += 10;
        if (r >= 3 && r <= 4 && c >= 3 && c <= 4) pv += 8;

        // Çekka — donalar kamroq xatarli
        if (c === 0 || c === 7) pv += 6;

        // Qöşni döstlar guruhi
        const friends = [[r-1,c-1],[r-1,c+1],[r+1,c-1],[r+1,c+1]]
            .filter(([rr,cc]) => rr>=0&&rr<8&&cc>=0&&cc<8&&b[rr][cc]?.color===pc.color).length;
        pv += friends * 4;

        // Raqib tomoniga yaqin — hujum bonusi
        const aggRow = pc.color === 'white' ? (7 - r) : r;
        if (aggRow >= 5) pv += 12;

        if (pc.color === aiColor) {
            s += pv; aiCount++;
            if (pc.king) aiKings++;
        } else {
            s -= pv; oppCount++;
            if (pc.king) oppKings++;
        }
    }

    // Moddiy ustunlik bonusi (raqibdan köp dona — bosim)
    const matDiff = aiCount - oppCount;
    if (matDiff > 0) s += matDiff * 25;

    // Şoh ustunligi
    const kingDiff = aiKings - oppKings;
    if (kingDiff > 0) s += kingDiff * 40;

    // Endgame: raqibning ozgina donasi qolsa — tezroq yutiş
    if (oppCount <= 3) s += (4 - oppCount) * 30;

    return s;
}

// Negamax + alpha-beta (sideToMove perspektivasidan)
// ====== AI qidiruv ======
let _searchDeadline = 0;
let _searchAborted = false;
function _isLowPowerDevice() {
    const cores = (typeof navigator !== 'undefined' && navigator.hardwareConcurrency) || 4;
    const mobile = typeof navigator !== 'undefined' && /Mobi|Android|iPhone|iPad|iPod|Tablet/i.test(navigator.userAgent || '');
    return mobile || cores <= 4;
}

// ===== Transposition Table (şaşka) =====
const _TTc = new Map();
const _TTC_MAX = 400000;
const TTC_EXACT = 0, TTC_LOWER = 1, TTC_UPPER = 2;

function _ttcKey(b, color) {
    let k = color[0];
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        const p = b[r][c];
        if (!p) { k += '.'; continue; }
        k += p.color === 'white' ? (p.king ? 'W' : 'w') : (p.king ? 'B' : 'b');
    }
    return k;
}

function _negamax(b, depth, alpha, beta, sideToMove, aiColor) {
    if (performance.now() > _searchDeadline) {
        _searchAborted = true;
        const sign = sideToMove === aiColor ? 1 : -1;
        return sign * _evalBoard(b, aiColor);
    }

    const origAlpha = alpha;
    const oppColor = sideToMove === 'white' ? 'black' : 'white';

    // --- Transposition table lookup ---
    const ttKey = _ttcKey(b, sideToMove);
    const tte = _TTc.get(ttKey);
    if (tte && tte.depth >= depth) {
        if (tte.flag === TTC_EXACT) return tte.score;
        if (tte.flag === TTC_LOWER && tte.score > alpha) alpha = tte.score;
        if (tte.flag === TTC_UPPER && tte.score < beta)  beta  = tte.score;
        if (alpha >= beta) return tte.score;
    }

    const moves = _getAllMovesForSearch(b, sideToMove);
    if (moves.length === 0) return -90000 + depth;
    if (depth === 0) {
        const sign = sideToMove === aiColor ? 1 : -1;
        return sign * _evalBoard(b, aiColor);
    }

    // Move ordering: köp yutiş → birinçi; söng king promotion
    moves.sort((a, bb) => {
        const capA = a.move.captures?.length || 0;
        const capB = bb.move.captures?.length || 0;
        if (capB !== capA) return capB - capA;
        return (bb.becameKing ? 1 : 0) - (a.becameKing ? 1 : 0);
    });

    let best = -Infinity;
    for (const am of moves) {
        const nb = _cloneBoardOf(b);
        _applyFullMoveOnBoard(nb, am);
        const v = -_negamax(nb, depth - 1, -beta, -alpha, oppColor, aiColor);
        if (v > best) best = v;
        if (best > alpha) alpha = best;
        if (alpha >= beta) break;
        if (_searchAborted) break;
    }

    if (!_searchAborted && _TTc.size < _TTC_MAX) {
        const flag = best <= origAlpha ? TTC_UPPER : best >= beta ? TTC_LOWER : TTC_EXACT;
        _TTc.set(ttKey, { depth, score: best, flag });
    }

    return best;
}

function evaluateBoard() {
    // Eski API saqlangan (boşqa joylarda işlatilmasa ham)
    const { w, b, wk, bk } = countPieces();
    return (b - w) * 10 + (bk - wk) * 5;
}

function getAllMoves(color) {
    // Eski API: faqat bir qadamli yurişlar (UI uçun keraksiz, eski mantiqlar uçun saqlangan)
    const all = [];
    const must = hasAnyCaptureFor(color);
    for (let r = 0; r < 8; r++) for (let c = 0; c < 8; c++) {
        if (board[r][c]?.color === color) {
            const moves = getMovesForPiece(r, c, must);
            moves.forEach(m => all.push({ fromR: r, fromC: c, move: m }));
        }
    }
    return all;
}

function cloneBoard() { return board.map(row => row.map(c => c ? {...c} : null)); }
function applyMoveToBoard(b, fromR, fromC, move) {
    const piece = b[fromR][fromC];
    b[move.r][move.c] = piece;
    b[fromR][fromC] = null;
    for (const cap of move.captures) b[cap.r][cap.c] = null;
    if (!piece.king) {
        if (piece.color === 'white' && move.r === 0) piece.king = true;
        if (piece.color === 'black' && move.r === 7) piece.king = true;
    }
}

// AI uçun zanjir böyiça rejalaştirilgan keyingi yurişlar (single-step)
let _aiChainPlan = null;

function aiMove() {
    if (resultSubmitted) return;

    // Multi-jump zanjiri davom etmoqda — rejaga muvofiq yoki greedy
    if (captureChainPiece) {
        const legal = getMovesForPiece(captureChainPiece.r, captureChainPiece.c, true);
        if (!legal.length) {
            // Xavfsizlik: zanjir tugagan
            captureChainPiece = null;
            _aiChainPlan = null;
            selected = null;
            possibleMoves = [];
            currentTurn = (currentTurn === 'white') ? 'black' : 'white';
            renderBoard();
            updateTurnUI();
            checkGameEnd();
            return;
        }
        // Plan böyiça keyingi qadam
        if (_aiChainPlan && _aiChainPlan.length) {
            const step = _aiChainPlan.shift();
            const found = legal.find(m => m.r === step.r && m.c === step.c);
            if (found) return doMove(captureChainPiece.r, captureChainPiece.c, found);
        }
        // Fallback: maksimum yutiş
        legal.sort((a, b) => (b.captures?.length || 0) - (a.captures?.length || 0));
        return doMove(captureChainPiece.r, captureChainPiece.c, legal[0]);
    }

    _aiChainPlan = null;

    const aiColor = currentTurn;
    const playerColor = aiColor === 'white' ? 'black' : 'white';
    const allMoves = _getAllMovesForSearch(board, aiColor);
    if (!allMoves.length) {
        endGame(playerColor);
        return;
    }

    // Kuçli dvigatel (engine.js) — alohida oqimda, UI qotmaydi
    const serial = _gameSerial;
    const startedAt = Date.now();
    const lvl = CK_LEVELS[DIFFICULTY] || CK_LEVELS.medium;
    _ckRequest({
        board, turn: aiColor, history: positionKeys.slice(0, -1),
        timeMs: lvl.timeMs, maxDepth: lvl.maxDepth, noise: lvl.noise,
    }, (res) => {
        if (serial !== _gameSerial || resultSubmitted || _endPauseStarted) return;
        let chosen = null;
        if (res) {
            const capKey = (list) => list.map(c => c.r + ',' + c.c).sort().join(';');
            const want = capKey(res.captures || []);
            chosen = allMoves.find(am => am.fromR === res.from.r && am.fromC === res.from.c &&
                am.move.r === res.to.r && am.move.c === res.to.c && capKey(am.move.captures) === want);
            if (chosen && res.steps && res.steps.length) chosen = { ...chosen, steps: res.steps };
        }
        if (!chosen) chosen = allMoves.find(am => am.move.captures.length) || allMoves[0];
        const wait = Math.max(0, 400 - (Date.now() - startedAt));
        setTimeout(() => {
            if (serial !== _gameSerial || resultSubmitted || _endPauseStarted) return;
            _executeAiChoice(chosen);
        }, wait);
    });
}

function _executeAiChoice(chosen) {
    // Zanjir bölsa, qolgan qadamlarni rejaga qöyamiz
    const steps = chosen.steps || [];
    if (steps.length >= 2) {
        // Birinçi qadamni doMove ga beramiz, qolganlari _aiChainPlan da
        _aiChainPlan = steps.slice(1);
        const first = steps[0];
        // First step ni getMovesForPiece dan toping (yutilgan donalar haqiqiy bölişi uçun)
        const legal = getMovesForPiece(chosen.fromR, chosen.fromC, chosen.move.captures.length > 0);
        const firstMove = legal.find(m => m.r === first.r && m.c === first.c) || {
            r: first.r, c: first.c, captures: first.captures,
        };
        return doMove(chosen.fromR, chosen.fromC, firstMove);
    }

    // Oddiy bir qadamli yuriş
    doMove(chosen.fromR, chosen.fromC, chosen.move);
}

// ============== AI: engine.js (Web Worker) ==============
const CK_LEVELS = {
    easy:   { timeMs: 500,  maxDepth: 4,  noise: 35 },  // Havaskor: oqilona, lekin yengsa böladi
    medium: { timeMs: 2000, maxDepth: 60, noise: 0 },   // Usta: töliq kuç, 2 s
    hard:   { timeMs: 5000, maxDepth: 60, noise: 0 },   // Çempion: töliq kuç, 5 s
};
let _ckWorker = null, _ckReqId = 0, _gameSerial = 0;
const _ckPending = new Map();
(function initCkWorker() {
    if (!window.Worker) return;
    try {
        _ckWorker = new Worker('engine.js?v=1');
        _ckWorker.onmessage = (e) => {
            const { id, result, error } = e.data || {};
            const cb = _ckPending.get(id);
            if (!cb) return;
            _ckPending.delete(id);
            cb(error ? null : result, error);
        };
        _ckWorker.onerror = () => {
            _ckWorker = null;
            const pending = Array.from(_ckPending.values());
            _ckPending.clear();
            pending.forEach(cb => cb(null, 'worker'));
        };
    } catch (_) { _ckWorker = null; }
})();
function _ckSync(req, cb) {
    setTimeout(() => {
        let res = null;
        try { res = window.CheckersEngine ? CheckersEngine.bestMove(req) : null; } catch (_) { res = null; }
        cb(res);
    }, 30);
}
function _ckRequest(req, cb) {
    if (!_ckWorker) return _ckSync(req, cb);
    const id = ++_ckReqId;
    _ckPending.set(id, (res, err) => (err === 'worker' ? _ckSync(req, cb) : cb(res)));
    _ckWorker.postMessage({ id, req });
}
// Takrorlaniş uçun pozitsiyalar tarixi
let positionKeys = [];
function recordPosition() {
    try { if (window.CheckersEngine) positionKeys.push(CheckersEngine.positionKey(board, currentTurn)); } catch (_) {}
}

function checkGameEnd() {
    // Qaytaradi: 'white' | 'black' | 'draw' | null (öyin davom etadi)
    const { w, b } = countPieces();
    let winner = null;
    if (w === 0) winner = 'black';
    else if (b === 0) winner = 'white';
    else {
        let canMove = false;
        const must = hasAnyCaptureFor(currentTurn);
        for (let r = 0; r < 8 && !canMove; r++)
            for (let c = 0; c < 8 && !canMove; c++)
                if (board[r][c]?.color === currentTurn && getMovesForPiece(r, c, must).length) canMove = true;
        if (!canMove) winner = currentTurn === 'white' ? 'black' : 'white';
        else if (moveHistory.length >= 80) {
            const last80 = moveHistory.slice(-80);
            if (!last80.some(m => m.capture)) winner = 'draw';
        }
    }
    if (!winner) return null;
    // AI/lokal: darhol tugatamiz; multiplayer: avval serverga yuborib, 30s körsatamiz.
    if (MODE !== 'mp') endGame(winner);
    return winner;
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
    const { w, b } = countPieces();
    const mine = PLAYER_COLOR === 'white' ? w : b;

    let score = 0;
    if (result === 'win')       score = 150 + mine * 5 + Math.max(0, 240 - Math.floor(elapsed));
    else if (result === 'draw') score = 50 + mine * 2;
    else                        score = Math.max(0, mine * 3);

    // Difficulty bonus
    if (MODE === 'ai') {
        if (DIFFICULTY === 'medium') score = Math.round(score * 1.15);
        if (DIFFICULTY === 'hard')   score = Math.round(score * 1.35);
    }
    if (MODE === 'mp') score = Math.round(score * 1.5);  // multiplayer bigger reward

    if (result === 'win') playWin();
    else if (result === 'lose') playLose();

    if (window.Gamify) Gamify.onResult(result, score, MODE === 'ai' ? 'ai' : 'mp', { card: false });

    announce(result === 'win' ? 'Öyin tugadi: siz ğalaba qozondingiz!' : result === 'lose' ? 'Öyin tugadi: siz mağlub böldingiz' : 'Öyin tugadi: durang');
    showResult(result, score, elapsed);

    // Submit
    if (MODE === 'ai') {
        submitAiResult(result, score, elapsed);
    } else if (IS_GUEST) {
        if (window.RoomShare) RoomShare.guestResult($('submit-status'));
    } else {
        // Multiplayer: server already stored attempt via mp_move
        $('submit-status').className = 'submit-status success';
        let coinMsg = '';
        if (MP_MODE === 'coin' && MP_WAGER > 0) {
            const pot = MP_WAGER * 2;
            const fee = Math.floor(pot * SERVICE_FEE_PCT / 100);
            const netWin = pot - fee - MP_WAGER;   // xizmat haqidan keyingi sof yutuq
            if (result === 'win')      coinMsg = `  +${netWin} coin (yutuq, ${SERVICE_FEE_PCT}% xizmat haqi: -${fee})`;
            else if (result === 'lose') coinMsg = `  -${MP_WAGER} coin (tikiliş yöqoldi)`;
            else                        coinMsg = `  ${MP_WAGER} coin qaytarildi (durang)`;
        }
        $('submit-status').innerHTML = '<i class="bi bi-check-circle-fill"></i> Natija LMS\'ga avtomatik saqlandi' + coinMsg;
    }
}

function showResult(result, score, elapsed) {
    $('result-bg').className = `result-bg ${result}`;
    const icons  = { win: 'bi-trophy-fill', lose: 'bi-emoji-frown', draw: 'bi-handshake' };
    const titles = { win: "Ğalaba!", lose: "Mağlubiyat", draw: "Durang" };
    const subs   = {
        win:  MODE === 'mp' ? `${OPPONENT.name}'ni mağlub etdingiz!` : `AI (${OPPONENT.meta})ni mağlub etdingiz!`,
        lose: MODE === 'mp' ? `${OPPONENT.name} ğalaba qozondi` : `${OPPONENT.meta} darajadagi AI yutdi`,
        draw: 'Heç kim yutmadi',
    };
    $('result-emoji').innerHTML = `<i class="bi ${icons[result]}"></i>`;
    $('result-title').textContent = titles[result];
    $('result-subtitle').textContent = subs[result];
    ckResultLinks();
    $('result-score').textContent = score;
    $('result-time').textContent = Math.floor(elapsed) + 's';
    $('result-moves').textContent = moveHistory.length;
    const starsEl = $('result-stars');
    if (starsEl) {
        starsEl.innerHTML = '';
        if (result === 'win') {
            const colors = ['#fbbf24','#c9a227','#4ade80','#fde68a','#f472b6'];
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
    if (!URLS.result || !TOKEN) {
        $('submit-status').className = 'submit-status error';
        $('submit-status').innerHTML = '<i class="bi bi-exclamation-triangle"></i> API mavjud emas';
        return;
    }
    try {
        const res = await fetch(URLS.result, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                token: TOKEN,
                game: GAME,
                result, score, time_spent: time,
                meta: {
                    mode: 'ai',
                    difficulty: DIFFICULTY,
                    moves: moveHistory.length,
                    pieces_left: PLAYER_COLOR === 'white' ? countPieces().w : countPieces().b,
                    competition_id: COMPETITION_ID,
                    color: PLAYER_COLOR,
                    match_id: CK_AI_MATCH_ID,
                    // Server partiyani qayta öynab tekşiradi (anti-cheat): har bir qadam [rang, fromR, fromC, toR, toC]
                    history: moveHistory.map(m => [m.color[0], m.from[0], m.from[1], m.to[0], m.to[1]]),
                }
            })
        });
        const data = await res.json();
        if (data.illegal) { showIllegalResult(data.error); return; }
        if (res.ok && data.ok) {
            $('submit-status').className = 'submit-status success';
            const coinMsg = data.coins_awarded ? `  +${data.coins_awarded} coin 🎉` : '';
            $('submit-status').innerHTML = `<i class="bi bi-check-circle-fill"></i> Saqlandi (ID: ${data.attempt_id})${coinMsg}`;
            updateCompetitionReplay(data);
        } else {
            $('submit-status').className = 'submit-status error';
            $('submit-status').innerHTML = '<i class="bi bi-exclamation-triangle"></i> Xato: ' + (data.error || 'Noma\'lum');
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
        icon: "bi-flag-fill", title: "Taslim bölasizmi?",
        text: "Bu mağlubiyat sifatida yoziladi. Rostan ham taslim bölmoqçimisiz?",
        yes: "Ha, taslim", no: "Davom etiş",
    });
    if (!ok) return;
    if (MODE === 'mp' && MATCH_ID) {
        fetch(URLS.mpResign, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        }).catch(() => {});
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
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        }).catch(() => {});
    }
    if (MODE === 'ai' && CK_AI_MATCH_ID && !resultSubmitted && !_endPauseStarted) {
        fetch(URLS.mpResign, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: CK_AI_MATCH_ID })
        }).catch(() => {});
    }
    _gameSerial++;
    MATCH_ID = null;
    CK_AI_MATCH_ID = null;
}

// ============== MULTIPLAYER ==============
let mmStart = 0;
let MP_MODE = 'casual';
let MP_WAGER = 0;
let MP_ANNULLED = null;   // server juda tez g'alabani bekor qilgan bo'lsa — sabab
async function findMultiplayerMatch(mpMode = 'casual', wager = 0, colorPref = 'random') {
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

    // Poll find endpoint until match is 'active'
    // BUG FIX: guard against overlapping calls — without it, a slow tryFind()
    // still in-flight when the 3s mmPoll interval fires again could trigger a
    // second concurrent mpFind request before MATCH_ID is set.
    let mmFindInFlight = false;
    async function tryFind() {
        if (mmFindInFlight) return;
        mmFindInFlight = true;
        try {
            const res = await fetch(URLS.mpFind, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ token: TOKEN, game: GAME, mode: mpMode, wager: wager, competition_id: COMPETITION_ID, color: colorPref })
            });
            const data = await res.json();
            if (!res.ok || !data.ok) {
                $('mm-status').innerHTML = '<i class="bi bi-exclamation-triangle"></i> Xato: ' + (data.error || 'Tarmoq');
                return;
            }
            const m = data.match;
            if (m && m.annulled) MP_ANNULLED = m.annulled;
        if (m && m.annulled) MP_ANNULLED = m.annulled;
            MATCH_ID = m.id;
            PLAYER_COLOR = m.your_role;
            if (m.status === 'active') {
                // Match ready!
                clearInterval(mmInterval);
                const opp = PLAYER_COLOR === 'white' ? m.black_player : m.white_player;
                OPPONENT = { name: opp.name, meta: opp.guest ? 'Mehmon' : '@' + opp.username };
                startGame(m.board);
            } else {
                // Still waiting
                $('mm-status').innerHTML = `Sizning rolingiz: ${PLAYER_COLOR === 'white' ? '<i class="bi bi-circle"></i> Oq' : '<i class="bi bi-circle-fill"></i> Qora'}. Raqib kutilmoqda...`;
            }
        } catch (e) {
            $('mm-status').innerHTML = '<i class="bi bi-wifi-off"></i> Tarmoq xatosi';
        } finally {
            mmFindInFlight = false;
        }
    }
    tryFind();
    // Poll every 3 sec while in matchmaking screen
    const mmPoll = setInterval(async () => {
        if (screens.mm.classList.contains('hidden')) { clearInterval(mmPoll); return; }
        if (MATCH_ID) {
            // Check via state if opponent joined
            try {
                const res = await fetch(URLS.mpState, {
                    method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
                });
                const data = await res.json();
                if (data.ok && data.match.status === 'active') {
                    clearInterval(mmPoll);
                    clearInterval(mmInterval);
                    const opp = PLAYER_COLOR === 'white' ? data.match.black_player : data.match.white_player;
                    OPPONENT = { name: opp.name, meta: opp.guest ? 'Mehmon' : '@' + opp.username };
                    startGame(data.match.board);
                }
            } catch (e) {}
        } else if (!mmFindInFlight) {
            tryFind();
        }
    }, 3000);
}

function cancelMatchmaking() {
    clearInterval(mmInterval);
    if (_roomPoll) { clearInterval(_roomPoll); _roomPoll = null; }
    if (MATCH_ID) {
        fetch(URLS.mpResign, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        }).catch(() => {});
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
    selected = null; possibleMoves = []; captureChainPiece = null;
    // Polling va timer'larni töxtatamiz — taxta holati özgarmaydi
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

let lastSeenMoveCount = 0;
async function pollMatchState() {
    if (!MATCH_ID || resultSubmitted || _endPauseStarted) return;
    // Eslatma: navbat özimizda bölsa ham sörab turamiz — raqib taslim bölsa
    // yoki match yopilsa tugaşni aniqlaş uçun (taxta move_count bilan himoyalangan).
    try {
        const res = await fetch(URLS.mpState, {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ token: TOKEN, game: GAME, match_id: MATCH_ID })
        });
        const data = await res.json();
        // A response arrived — connection is fine, clear any reconnect warning
        mpPollFailCount = 0;
        hideReconnectOverlay();
        if (!data.ok) { if (res.status === 403) showSessionExpired(); return; }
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
        // şu bilan drift öz-özidan tuzaladi. `_localMovePending` — öz
        // yurişimiz ketayotgan payt reconcile qilmaymiz.
        const diverged = (m.move_count !== lastSeenMoveCount) || (m.current_turn !== currentTurn);
        if (!_localMovePending && (diverged || isEnded)) {
            // Apply server board state
            board = m.board;
            currentTurn = m.current_turn;
            if (hasNewMove && m.last_move?.notation) {
                const li = document.createElement('li');
                li.classList.add('opp');
                li.textContent = String(m.last_move.notation).replace(/^[OX]:?\s+/, '').replace(' [Damka]', ' ♛');
                appendMoveLi(li);
                moveHistory.push({ ...m.last_move, color: m.last_move.color });
                // BUG FIX: opponent's capture(s) must be recorded here too —
                // doMove() only runs for our own local moves, so without this
                // the captured-pieces panel never reflects pieces the opponent took.
                // last_move.capture is a boolean only (no piece type), so the eaten
                // piece's color is simply the opposite of the mover's color. A multi-jump
                // chain can take several pieces in one turn — last_move.captures (added
                // above in sendMpMove) carries that count; older payloads fall back to 1.
                if (m.last_move.capture) {
                    const n = m.last_move.captures || 1;
                    for (let i = 0; i < n; i++) {
                        if (m.last_move.color === 'white') capturedByWhite.push({ color: 'black' });
                        else capturedByBlack.push({ color: 'white' });
                    }
                }
            }
            lastSeenMoveCount = m.move_count || 0;   // serverga işonamiz (drift'ni tuzatadi)
            if (hasNewMove) recordPosition();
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
    const sym = last.color === 'white' ? 'O' : 'X';
    const notation = `${sym}: ${String.fromCharCode(97 + last.from[1])}${8 - last.from[0]}${last.capture ? 'x' : '-'}${String.fromCharCode(97 + last.to[1])}${8 - last.to[0]}${last.king ? ' [Damka]' : ''}`;
    // captures = total pieces taken this turn (a multi-jump chain can capture more than one)
    const captureCount = mpCaptureAccum;
    mpCaptureAccum = 0;

    // Yurişni serverga IŞONÇLI yetkazamiz: qulf/tarmoq xatosida qayta urinamiz.
    // Aks holda yuriş yöqolib, raqib "Raqib yurmoqda"da qotib qolardi.
    for (var attempt = 0; attempt < 3; attempt++) {
        try {
            const res = await fetch(URLS.mpMove, {
                method: 'POST', headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    token: TOKEN, game: GAME, match_id: MATCH_ID,
                    board: board,
                    last_move: { ...last, notation, captures: captureCount },
                    game_over: !!winner,
                    winner: winner || null,
                })
            });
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


// ============== RANG TANLAŞ + BOT ÖYININI SERVERGA YOZIŞ ==============
// Bot öyini serverda yuriş-ma-yuriş saqlanadi: boşqalar jonli tomoşa qiladi,
// keyin "Partiyalarim" sahifasida qayta körib, PDN yuklab olinadi.
let CK_AI_MATCH_ID = null;
let _ckSrvQ = Promise.resolve(), _ckSrvBroken = false;
const CK_COLOR_KEY = 'shashka_color';

function applyRewardTags(rewards) {
    const r = Object.assign({ easy: 5000, medium: 8000, hard: 10000 }, rewards || {});
    document.querySelectorAll('.diff-btn[data-diff]').forEach(btn => {
        let tag = btn.querySelector('.reward-tag');
        if (!tag) {
            tag = document.createElement('span');
            tag.className = 'reward-tag';
            tag.style.cssText = 'margin-left:auto;font-size:12px;font-weight:800;color:#b7802f;background:rgba(183,128,47,.12);padding:4px 8px;border-radius:999px;white-space:nowrap';
            const chev = btn.querySelector('.bi-chevron-right');
            btn.insertBefore(tag, chev);
            if (chev) chev.style.marginLeft = '4px';
        }
        const n = r[btn.dataset.diff];
        tag.textContent = n ? `🪙 +${Number(n).toLocaleString('ru-RU')}` : '';
    });
}

function askColor(vsBot) {
    return new Promise((resolve) => {
        let saved = localStorage.getItem(CK_COLOR_KEY) || (vsBot ? 'white' : 'random');
        const wrap = document.createElement('div');
        wrap.className = 'modal-backdrop';
        const opt = (c, label, sub, bg) => `
            <button type="button" data-c="${c}" style="flex:1;display:flex;flex-direction:column;align-items:center;gap:4px;padding:12px 6px;border-radius:14px;border:2px solid var(--line-2);background:var(--surface-2);cursor:pointer">
                <span style="width:40px;height:40px;border-radius:50%;background:${bg};box-shadow:inset 0 -3px 0 rgba(0,0,0,.25),0 2px 4px rgba(0,0,0,.3)"></span>
                <b>${label}</b><small style="color:var(--muted);font-size:11.5px">${sub}</small></button>`;
        wrap.innerHTML = `
            <div class="modal-box" role="dialog" aria-modal="true" aria-label="Rang tanlaş" style="width:min(420px,100%)">
                <div class="modal-icon gold"><i class="bi bi-circle-half"></i></div>
                <h3>Qaysi rang bilan öynaysiz?</h3>
                <p>${vsBot ? 'Bot qarama-qarşi rangni oladi. Oq birinçi yuradi.' : "Raqib qarama-qarşi rangni oladi. «Tasodifiy» — raqib tezroq topiladi."}</p>
                <div style="display:flex;gap:8px;margin-bottom:14px">
                    ${opt('white', 'Oq', 'Birinçi yurasiz', 'radial-gradient(circle at 35% 30%,#fff,#e5e1d8 60%,#cfc8b8)')}
                    ${opt('random', 'Tasodifiy', "Qur'a", 'linear-gradient(90deg,#f5efe2 50%,#1c1917 50%)')}
                    ${opt('black', 'Qora', 'Raqib boşlaydi', 'radial-gradient(circle at 35% 30%,#57534e,#1c1917 70%)')}
                </div>
                <div class="modal-actions">
                    <button class="btn btn-ghost" type="button" data-x="cancel">Bekor</button>
                    <button class="btn btn-primary" type="button" data-x="ok"><i class="bi bi-play-fill"></i> Boşlaş</button>
                </div>
            </div>`;
        document.body.appendChild(wrap);
        const paint = () => wrap.querySelectorAll('[data-c]').forEach(b => {
            const on = b.dataset.c === saved;
            b.style.borderColor = on ? 'var(--primary)' : 'var(--line-2)';
            b.style.background = on ? 'var(--primary-soft)' : 'var(--surface-2)';
            b.setAttribute('aria-pressed', on);
        });
        paint();
        const done = (v) => { wrap.remove(); resolve(v); };
        wrap.onclick = (e) => {
            const c = e.target.closest('[data-c]');
            if (c) { saved = c.dataset.c; paint(); return; }
            const x = e.target.closest('[data-x]');
            if (x && x.dataset.x === 'ok') { try { localStorage.setItem(CK_COLOR_KEY, saved); } catch (_) {} done(saved); }
            else if ((x && x.dataset.x === 'cancel') || e.target === wrap) done(null);
        };
        setTimeout(() => { const ok = wrap.querySelector('[data-x="ok"]'); if (ok) ok.focus(); }, 50);
    });
}

function _ckPost(url, body) {
    const ctl = window.AbortController ? new AbortController() : null;
    const t = ctl ? setTimeout(() => ctl.abort(), 8000) : null;
    return fetch(url, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(Object.assign({ token: TOKEN, game: GAME }, body)),
        signal: ctl ? ctl.signal : undefined,
    }).finally(() => t && clearTimeout(t)).then(async (res) => ({ res, data: await res.json().catch(() => ({})) }));
}
function ckAiStart() {
    CK_AI_MATCH_ID = null;
    _ckSrvBroken = false;
    const serial = _gameSerial;
    _ckSrvQ = _ckPost(URLS.aiStart, { difficulty: DIFFICULTY, color: PLAYER_COLOR })
        .then(({ data }) => {
            if (serial !== _gameSerial) return;
            if (data.ok && data.match) CK_AI_MATCH_ID = data.match.id;
            else _ckSrvBroken = true;
        })
        .catch(() => { if (serial === _gameSerial) _ckSrvBroken = true; });
}
function ckAiMove() {
    const serial = _gameSerial;
    const snapshot = board.map(row => row.map(c => c ? { ...c } : null));
    _ckSrvQ = _ckSrvQ.then(async () => {
        if (serial !== _gameSerial || _ckSrvBroken || !CK_AI_MATCH_ID) return;
        try {
            const { data } = await _ckPost(URLS.aiMove, { match_id: CK_AI_MATCH_ID, board: snapshot });
            if (serial === _gameSerial && !data.ok) _ckSrvBroken = true;
        } catch (_) { _ckSrvBroken = true; }
    });
}
function ckResultLinks() {
    const id = MODE === 'ai' ? (_ckSrvBroken ? null : CK_AI_MATCH_ID) : MATCH_ID;
    let box = $('result-links');
    if (!box) {
        const menuBtn = $('btn-result-menu');
        if (!menuBtn || !menuBtn.parentElement) return;
        box = document.createElement('div');
        box.id = 'result-links';
        box.style.cssText = 'display:flex;gap:8px;margin-bottom:10px';
        box.innerHTML = `<a class="btn btn-ghost" id="btn-result-replay" target="_top" style="flex:1;text-decoration:none"><i class="bi bi-play-btn"></i> Qayta köriş</a>
            <a class="btn btn-ghost" id="btn-result-pgn" target="_top" style="flex:1;text-decoration:none"><i class="bi bi-download"></i> PDN</a>`;
        menuBtn.parentElement.parentElement.insertBefore(box, menuBtn.parentElement);
    }
    box.style.display = id ? 'flex' : 'none';
    if (!id) return;
    $('btn-result-replay').href = `${LMS_HOST}/games/board/${id}/replay/`;
    $('btn-result-pgn').href = `${LMS_HOST}/games/board/${id}/pgn/`;
}


// ============== TOMOŞABINLAR: kim partiyani körmoqda ==============
const SPEC_POLL_MS = 5000;
let _specKnown = null;        // Set<id> — birinçi javobdan keyin yangi kirganlarni aniqlaş uçun
let _specTimer = null, _specBusy = false, _specMatch = null, _specNew = new Set();

function specMatchId() {
    if (MODE === 'ai') return _ckSrvBroken ? null : CK_AI_MATCH_ID;
    return MATCH_ID;
}
const specEsc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
function specToast(text) {
    let el = $('spec-toast');
    if (!el) {
        el = document.createElement('div');
        el.id = 'spec-toast';
        el.setAttribute('role', 'status');
        el.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:9998;padding:10px 16px;border-radius:12px;background:rgba(15,23,42,.94);color:#fff;font-weight:600;font-size:14px;box-shadow:0 12px 30px rgba(0,0,0,.35);max-width:92vw;transition:opacity .25s';
        document.body.appendChild(el);
    }
    el.innerHTML = '<i class="bi bi-eye-fill"></i> ' + specEsc(text);
    el.style.opacity = '1';
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.style.opacity = '0'; }, 3000);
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
        `<div class="spec-item${_specNew.has(s.id) ? ' new' : ''}"><span class="spec-av">${specEsc(s.initial || '?')}</span>` +
        `<span><b>${specEsc(s.name)}</b><small>@${specEsc(s.username || '')}</small></span></div>`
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
        const { res, data } = await _ckPost(URLS.spectators, { match_id: id });
        if (!res.ok || !data.ok || specMatchId() !== id) return;
        const list = Array.isArray(data.spectators) ? data.spectators : [];
        const ids = new Set(list.map(s => s.id));
        if (_specKnown) {
            const joined = list.filter(s => !_specKnown.has(s.id));
            if (joined.length) {
                joined.forEach(s => _specNew.add(s.id));
                setTimeout(() => { joined.forEach(s => _specNew.delete(s.id)); }, 15000);
                const who = joined.length === 1 ? joined[0].name : `${joined[0].name} va yana ${joined.length - 1} kişi`;
                specToast(`${who} partiyangizni tomoşa qilmoqda`);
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
