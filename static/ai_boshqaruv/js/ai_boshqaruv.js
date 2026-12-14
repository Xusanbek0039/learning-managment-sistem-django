/* AI Boşqariş — admin AI agent interfeysi.
   Xavfsizlik: AI/DB'dan kelgan barça matn escape qilinadi (innerHTML'ga xom matn tuşmaydi).
   Biznes mantiq serverda; bu fayl faqat körsatadi va tasdiqni yuboradi. */
(function () {
    'use strict';
    var app = document.getElementById('aibApp');
    if (!app) return;

    var D = app.dataset;
    var PHRASE = D.confirmPhrase || 'TASDIQLAYMAN';
    var els = {
        messages: document.getElementById('aibMessages'),
        empty: document.getElementById('aibEmpty'),
        form: document.getElementById('aibForm'),
        input: document.getElementById('aibInput'),
        send: document.getElementById('aibSend'),
        clear: document.getElementById('aibClear'),
        status: document.getElementById('aibStatusText'),
        history: document.getElementById('aibHistory'),
        pager: document.getElementById('aibPager'),
        toasts: document.getElementById('aibToasts'),
        modal: document.getElementById('aibModal'),
        modalText: document.getElementById('aibModalText'),
        modalOk: document.getElementById('aibModalOk')
    };
    var busy = false;
    var historyState = { page: 1, status: '' };

    // ── Yordamçilar ───────────────────────────────────────────────
    function esc(s) {
        return String(s == null ? '' : s)
            .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    // Juda kiçik, xavfsiz markdown: avval escape, keyin **qalin**, `kod`, röyxatlar.
    function md(text) {
        var lines = esc(text).split('\n');
        var html = [], inList = false;
        lines.forEach(function (line) {
            var m = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
            if (m) {
                if (!inList) { html.push('<ul>'); inList = true; }
                html.push('<li>' + inline(m[1]) + '</li>');
            } else {
                if (inList) { html.push('</ul>'); inList = false; }
                html.push(line.trim() ? '<p>' + inline(line) + '</p>' : '');
            }
        });
        if (inList) html.push('</ul>');
        return html.join('');
    }
    function inline(s) {
        return s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
    }

    function el(tag, cls, text) {
        var n = document.createElement(tag);
        if (cls) n.className = cls;
        if (text != null) n.textContent = text;
        return n;
    }

    function toast(msg, kind) {
        var t = el('div', 'aib-toast aib-toast-' + (kind || 'info'));
        var icon = { success: 'bi-check-circle-fill', error: 'bi-x-octagon-fill', info: 'bi-info-circle-fill' }[kind || 'info'];
        t.innerHTML = '<i class="bi ' + icon + '"></i>';
        t.appendChild(el('span', null, msg));
        els.toasts.appendChild(t);
        setTimeout(function () { t.classList.add('out'); }, 4200);
        setTimeout(function () { t.remove(); }, 4700);
    }

    async function api(url, opts) {
        opts = opts || {};
        var init = { method: opts.method || 'GET', credentials: 'same-origin',
                     headers: { 'X-Requested-With': 'XMLHttpRequest' } };
        if (opts.body !== undefined) {
            init.method = 'POST';
            init.headers['Content-Type'] = 'application/json';
            init.headers['X-CSRFToken'] = D.csrf;
            init.body = JSON.stringify(opts.body);
        }
        var resp, data = {};
        try { resp = await fetch(url, init); } catch (e) { return { ok: false, status: 0, data: { error: "Tarmoq xatosi. Internet aloqasini tekşiring." } }; }
        try { data = await resp.json(); } catch (e) { data = { error: "Server javobi notöğri (" + resp.status + ")." }; }
        return { ok: resp.ok, status: resp.status, data: data };
    }

    function setBusy(on, label) {
        busy = on;
        els.send.disabled = on || D.aiConfigured !== '1';
        els.input.disabled = on || D.aiConfigured !== '1';
        els.status.textContent = on ? (label || 'Işlanmoqda…') : 'Tayyor';
        app.classList.toggle('is-busy', on);
    }

    function scrollDown() { els.messages.scrollTop = els.messages.scrollHeight; }

    // ── Xabarlar ─────────────────────────────────────────────────
    function addMessage(role, content, opts) {
        opts = opts || {};
        if (els.empty) { els.empty.remove(); els.empty = null; }
        var row = el('div', 'aib-msg aib-msg-' + role + (opts.system ? ' aib-msg-system' : ''));
        var avatar = el('span', 'aib-avatar ' + (role === 'user' ? 'aib-avatar-user' : 'aib-avatar-ai'));
        avatar.innerHTML = role === 'user' ? '<i class="bi bi-person-fill"></i>' : '<i class="bi bi-stars"></i>';
        var bubble = el('div', 'aib-bubble');
        if (role === 'user') bubble.textContent = content;
        else bubble.innerHTML = md(opts.system ? content.replace(/^\[TIZIM\]\s*/, '') : content);
        if (opts.system) bubble.insertAdjacentHTML('afterbegin', '<span class="aib-sys-tag"><i class="bi bi-gear"></i> Tizim</span>');
        row.appendChild(avatar);
        row.appendChild(bubble);
        els.messages.appendChild(row);
        (opts.actions || []).forEach(function (a) { if (a) bubble.appendChild(renderAction(a)); });
        scrollDown();
        return row;
    }

    function addTyping() {
        if (els.empty) { els.empty.remove(); els.empty = null; }
        var row = el('div', 'aib-msg aib-msg-assistant aib-typing');
        row.innerHTML = '<span class="aib-avatar aib-avatar-ai"><i class="bi bi-stars"></i></span>' +
            '<div class="aib-bubble"><span class="aib-dots"><i></i><i></i><i></i></span> ' +
            '<span class="aib-muted">AI tahlil qilmoqda va ma\'lumotlarni tekşirmoqda…</span></div>';
        els.messages.appendChild(row);
        scrollDown();
        return row;
    }

    // ── Preview / tasdiq kartaçasi ───────────────────────────────
    var STATUS_CLASS = { pending: 'warn', success: 'ok', failed: 'err', rejected: 'muted', expired: 'muted' };

    function renderAction(a) {
        var p = a.preview || {};
        var card = el('div', 'aib-action' + (p.danger ? ' is-danger' : ''));
        card.dataset.actionId = a.id;

        var head = el('div', 'aib-action-head');
        head.appendChild(el('span', 'aib-action-title', p.title || a.description));
        head.appendChild(el('span', 'aib-badge aib-badge-' + (STATUS_CLASS[a.status] || 'muted'), a.status_label));
        card.appendChild(head);

        if (p.summary && p.summary.length) {
            var dl = el('dl', 'aib-summary');
            p.summary.forEach(function (s) {
                dl.appendChild(el('dt', null, s.label));
                dl.appendChild(el('dd', null, s.value));
            });
            card.appendChild(dl);
        }
        (p.warnings || []).forEach(function (w) {
            var warn = el('div', 'aib-warn');
            warn.innerHTML = '<i class="bi bi-exclamation-triangle-fill"></i>';
            warn.appendChild(el('span', null, w));
            card.appendChild(warn);
        });

        var items = p.items || [];
        if (items.length) {
            var list = el('div', 'aib-items');
            items.forEach(function (it, idx) {
                var item = el('div', 'aib-item');
                if (idx >= 5) item.classList.add('is-hidden');
                item.appendChild(el('div', 'aib-item-head', it.heading));
                if (it.meta) item.appendChild(el('div', 'aib-item-meta', it.meta));
                if (it.options && it.options.length) {
                    var ul = el('ul', 'aib-options');
                    it.options.forEach(function (o) {
                        var li = el('li', o.correct ? 'is-correct' : '');
                        li.innerHTML = o.correct ? '<i class="bi bi-check-circle-fill"></i>' : '<i class="bi bi-circle"></i>';
                        li.appendChild(el('span', null, o.text));
                        ul.appendChild(li);
                    });
                    item.appendChild(ul);
                }
                if (it.body) item.appendChild(el('div', 'aib-item-body', it.body));
                list.appendChild(item);
            });
            card.appendChild(list);
            if (items.length > 5) {
                var more = el('button', 'aib-link', 'Yana ' + (items.length - 5) + ' tasini körsatiş');
                more.type = 'button';
                more.addEventListener('click', function () {
                    list.querySelectorAll('.is-hidden').forEach(function (n) { n.classList.remove('is-hidden'); });
                    more.remove();
                });
                card.appendChild(more);
            }
        }

        var foot = el('div', 'aib-action-foot');
        if (a.status === 'pending' && a.token) {
            var phraseInput = null;
            if (p.confirm_phrase) {
                var wrap = el('label', 'aib-phrase');
                wrap.appendChild(el('span', null, 'Tasdiqlaş uçun "' + p.confirm_phrase + '" deb yozing:'));
                phraseInput = el('input');
                phraseInput.type = 'text';
                phraseInput.autocomplete = 'off';
                phraseInput.placeholder = p.confirm_phrase;
                wrap.appendChild(phraseInput);
                foot.appendChild(wrap);
            }
            var btns = el('div', 'aib-action-btns');
            var reject = el('button', 'aib-btn aib-btn-ghost', 'Bekor qiliş');
            reject.type = 'button';
            var ok = el('button', 'aib-btn ' + (p.danger ? 'aib-btn-danger' : 'aib-btn-primary'), p.confirm_label || 'Tasdiqlaş');
            ok.type = 'button';
            if (phraseInput) {
                ok.disabled = true;
                phraseInput.addEventListener('input', function () {
                    ok.disabled = phraseInput.value.trim().toUpperCase() !== p.confirm_phrase;
                });
            }
            ok.addEventListener('click', function () {
                var go = function () { confirmAction(a, card, phraseInput ? phraseInput.value : '', [ok, reject]); };
                if (p.danger) openModal("Bu amal qaytarib bölmaydi: " + (a.description || '') + ". Davom etamizmi?", go);
                else go();
            });
            reject.addEventListener('click', function () { rejectAction(a, card, [ok, reject]); });
            btns.appendChild(reject);
            btns.appendChild(ok);
            foot.appendChild(btns);
        } else if (a.status === 'success' && a.result_message) {
            foot.appendChild(el('div', 'aib-result aib-result-ok', '✓ ' + a.result_message));
        } else if (a.status === 'failed' && a.error) {
            foot.appendChild(el('div', 'aib-result aib-result-err', '✗ ' + a.error));
        }
        card.appendChild(foot);
        return card;
    }

    function replaceCard(card, action) {
        var fresh = renderAction(action);
        card.replaceWith(fresh);
    }

    async function confirmAction(a, card, phrase, buttons) {
        buttons.forEach(function (b) { b.disabled = true; });
        card.classList.add('is-loading');
        var r = await api(D.urlConfirm, { body: { action_id: a.id, token: a.token, confirm_text: phrase } });
        card.classList.remove('is-loading');
        if (r.data && r.data.action) {
            replaceCard(card, r.data.action);
            if (r.ok) toast(r.data.action.result_message || 'Amal bajarildi.', 'success');
            else toast(r.data.action.error || 'Amal bajarilmadi.', 'error');
            addMessage('assistant', '[TIZIM] ' + (r.ok ? 'Bajarildi: ' + (r.data.action.result_message || a.description)
                : 'Bajarilmadi: ' + (r.data.action.error || '')), { system: true });
        } else {
            buttons.forEach(function (b) { b.disabled = false; });
            toast((r.data && r.data.error) || 'Xatolik yuz berdi.', 'error');
        }
        loadHistory();
    }

    async function rejectAction(a, card, buttons) {
        buttons.forEach(function (b) { b.disabled = true; });
        var r = await api(D.urlReject, { body: { action_id: a.id } });
        if (r.ok && r.data.action) {
            replaceCard(card, r.data.action);
            toast('Taklif bekor qilindi.', 'info');
        } else {
            buttons.forEach(function (b) { b.disabled = false; });
            toast((r.data && r.data.error) || 'Xatolik.', 'error');
        }
        loadHistory();
    }

    // ── Modal ────────────────────────────────────────────────────
    var modalCallback = null;
    function openModal(text, cb) {
        els.modalText.textContent = text;
        modalCallback = cb;
        els.modal.hidden = false;
        els.modalOk.focus();
    }
    function closeModal() { els.modal.hidden = true; modalCallback = null; }
    els.modal.addEventListener('click', function (e) { if (e.target.hasAttribute('data-close')) closeModal(); });
    els.modalOk.addEventListener('click', function () { var cb = modalCallback; closeModal(); if (cb) cb(); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !els.modal.hidden) closeModal(); });

    // ── Yuboriş ──────────────────────────────────────────────────
    async function send(text) {
        text = (text || '').trim();
        if (!text || busy) return;
        addMessage('user', text);
        els.input.value = '';
        autoGrow();
        setBusy(true, 'Işlanmoqda…');
        var typing = addTyping();
        var r = await api(D.urlChat, { body: { message: text } });
        typing.remove();
        setBusy(false);
        if (!r.ok) {
            addMessage('assistant', '⚠️ ' + ((r.data && r.data.error) || 'Xatolik yuz berdi.'));
            toast((r.data && r.data.error) || 'Xatolik yuz berdi.', 'error');
            return;
        }
        var acts = (r.data.action_ids || []).map(function (id) { return r.data.actions[id]; });
        addMessage('assistant', r.data.reply || '', { actions: acts });
        if (acts.length) loadHistory();
        els.input.focus();
    }

    function autoGrow() {
        els.input.style.height = 'auto';
        els.input.style.height = Math.min(els.input.scrollHeight, 180) + 'px';
    }

    els.form.addEventListener('submit', function (e) { e.preventDefault(); send(els.input.value); });
    els.input.addEventListener('input', autoGrow);
    els.input.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(els.input.value); }
    });
    app.addEventListener('click', function (e) {
        var s = e.target.closest('.aib-suggestion');
        if (s) { els.input.value = s.dataset.prompt; autoGrow(); els.input.focus(); }
    });

    els.clear.addEventListener('click', function () {
        openModal("Joriy suhbat arxivlanadi va tasdiqlanmagan takliflar bekor qilinadi.", async function () {
            var r = await api(D.urlClear, { body: {} });
            if (r.ok) { location.reload(); } else toast(r.data.error || 'Xatolik.', 'error');
        });
    });

    // ── Suhbat tarixi ────────────────────────────────────────────
    async function loadConversation() {
        var r = await api(D.urlConversation);
        if (!r.ok || !r.data.messages || !r.data.messages.length) return;
        r.data.messages.forEach(function (m) {
            var acts = (m.action_ids || []).map(function (id) { return (r.data.actions || {})[id]; });
            addMessage(m.role, m.content, { actions: acts, system: m.system });
        });
    }

    // ── Amallar tarixi ───────────────────────────────────────────
    async function loadHistory() {
        var q = '?page=' + historyState.page + (historyState.status ? '&status=' + encodeURIComponent(historyState.status) : '');
        var r = await api(D.urlActions + q);
        els.history.innerHTML = '';
        if (!r.ok) {
            var tr0 = el('tr'); var td0 = el('td', 'aib-muted', r.data.error || 'Yuklab bölmadi.');
            td0.colSpan = 6; tr0.appendChild(td0); els.history.appendChild(tr0); return;
        }
        if (!r.data.results.length) {
            var tr = el('tr'); var td = el('td', 'aib-empty-row');
            td.colSpan = 6; td.innerHTML = '<i class="bi bi-inbox"></i> Hozirça amallar yöq';
            tr.appendChild(td); els.history.appendChild(tr);
        }
        r.data.results.forEach(function (a) {
            var tr = el('tr');
            var c1 = el('td'); c1.appendChild(el('div', 'aib-strong', a.description));
            if (a.error) c1.appendChild(el('div', 'aib-cell-err', a.error));
            else if (a.result_message) c1.appendChild(el('div', 'aib-muted', a.result_message));
            tr.appendChild(c1);
            tr.appendChild(el('td', null, a.target || '—'));
            var c3 = el('td'); c3.appendChild(el('span', 'aib-op aib-op-' + a.operation, a.operation_label)); tr.appendChild(c3);
            tr.appendChild(el('td', 'aib-nowrap', a.executed_at || a.created_at));
            tr.appendChild(el('td', null, a.admin));
            var c6 = el('td'); c6.appendChild(el('span', 'aib-badge aib-badge-' + (STATUS_CLASS[a.status] || 'muted'), a.status_label)); tr.appendChild(c6);
            els.history.appendChild(tr);
        });
        els.pager.innerHTML = '';
        if (r.data.pages > 1) {
            for (var i = 1; i <= r.data.pages && i <= 20; i++) {
                var b = el('button', 'aib-page' + (i === r.data.page ? ' active' : ''), String(i));
                b.type = 'button';
                b.dataset.page = i;
                els.pager.appendChild(b);
            }
        }
    }
    els.pager.addEventListener('click', function (e) {
        var b = e.target.closest('.aib-page');
        if (b) { historyState.page = +b.dataset.page; loadHistory(); }
    });
    document.querySelectorAll('.aib-filter').forEach(function (f) {
        f.addEventListener('click', function () {
            document.querySelectorAll('.aib-filter').forEach(function (x) { x.classList.remove('active'); });
            f.classList.add('active');
            historyState = { page: 1, status: f.dataset.status };
            loadHistory();
        });
    });

    setBusy(false);
    loadConversation();
    loadHistory();
})();
