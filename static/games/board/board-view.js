/* =============================================================
 * BoardView — şaxmat/şaşka taxtasini körsatiş (tomoşa, jonli röyxat,
 * qayta köriş sahifalari uçun umumiy, faqat öqiş rejimi).
 *
 * Server yurişlar tarixini (BoardMatch.moves) yozuvlar sifatida beradi:
 *   şaxmat: {c, f:[r,c], t:[r,c], san, pr?, cs?, ep?, x?, g?, ms?, ts}
 *   şaşka:  {c, f:[r,c], p:[[r,c]...], xs:[[r,c]...], k, san, pdn, g?, ms?, ts}
 * Şu yozuvlardan istalgan pozitsiyani qayta tiklaymiz.
 * ============================================================= */
(function (global) {
    'use strict';

    var SOLID = { k: '♚', q: '♛', r: '♜', b: '♝', n: '♞', p: '♟' };
    var NAMES = { p: 'piyoda', n: 'ot', b: 'fil', r: 'ladya', q: 'vazir', k: 'şoh' };
    var FILES = 'abcdefgh';

    var REASONS = {
        checkmate: 'Mat', stalemate: 'Pat', resign: 'Taslim', timeout: 'Vaqt tugadi',
        draw_agreed: 'Kelişilgan durang', fifty_moves: '50 yuriş qoidasi',
        insufficient: 'Mat uçun kuç yetmaydi', inactivity: 'Harakatsizlik',
        no_pieces: 'Donalar tugadi', no_moves: 'Yuriş qolmadi', annulled: 'Bekor qilingan',
        abandoned: 'Taşlab ketilgan'
    };

    function esc(s) {
        return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
        });
    }

    function clone(b) {
        return (b || []).map(function (row) { return row.map(function (c) { return c ? Object.assign({}, c) : null; }); });
    }

    function initialBoard(kind) {
        var b = [], r, c;
        for (r = 0; r < 8; r++) { b.push([null, null, null, null, null, null, null, null]); }
        if (kind === 'chess') {
            var back = ['r', 'n', 'b', 'q', 'k', 'b', 'n', 'r'];
            for (c = 0; c < 8; c++) {
                b[0][c] = { color: 'black', type: back[c], moved: false };
                b[1][c] = { color: 'black', type: 'p', moved: false };
                b[6][c] = { color: 'white', type: 'p', moved: false };
                b[7][c] = { color: 'white', type: back[c], moved: false };
            }
        } else {
            for (r = 0; r < 8; r++) for (c = 0; c < 8; c++) {
                if ((r + c) % 2 === 1 && r < 3) b[r][c] = { color: 'black', king: false };
                if ((r + c) % 2 === 1 && r > 4) b[r][c] = { color: 'white', king: false };
            }
        }
        return b;
    }

    /** Bitta yozuvni taxtaga qöllaydi (yangi taxta qaytaradi). */
    function applyRecord(board, rec, kind) {
        var b = clone(board);
        if (!rec || !rec.f) return b;
        var fr = rec.f[0], fc = rec.f[1];
        var piece = b[fr] && b[fr][fc];
        if (!piece) return b;
        b[fr][fc] = null;
        if (kind === 'chess') {
            var tr = rec.t[0], tc = rec.t[1];
            if (rec.ep) b[fr][tc] = null;
            if (rec.cs === 'k') { b[fr][5] = b[fr][7]; b[fr][7] = null; }
            if (rec.cs === 'q') { b[fr][3] = b[fr][0]; b[fr][0] = null; }
            piece.moved = true;
            if (rec.pr) piece.type = rec.pr;
            b[tr][tc] = piece;
        } else {
            (rec.xs || []).forEach(function (sq) { if (b[sq[0]]) b[sq[0]][sq[1]] = null; });
            var path = rec.p && rec.p.length ? rec.p : [rec.f];
            var last = path[path.length - 1];
            if (rec.k) piece.king = true;
            b[last[0]][last[1]] = piece;
        }
        return b;
    }

    /** [boşlang'ich, 1-yurişdan keyin, ...] — qayta köriş uçun. */
    function positions(moves, kind) {
        var out = [initialBoard(kind)];
        (moves || []).forEach(function (rec) { out.push(applyRecord(out[out.length - 1], rec, kind)); });
        return out;
    }

    function targetSquare(rec, kind) {
        if (!rec) return null;
        if (kind === 'chess') return rec.t;
        var p = rec.p && rec.p.length ? rec.p : null;
        return p ? p[p.length - 1] : null;
    }

    function findKing(b, color) {
        for (var r = 0; r < 8; r++) for (var c = 0; c < 8; c++) {
            var p = b[r][c];
            if (p && p.type === 'k' && p.color === color) return [r, c];
        }
        return null;
    }

    /**
     * Taxtani el içiga çizadi.
     * opts: {kind, flip, last (yozuv), coords (true), mini (false)}
     */
    function render(el, board, opts) {
        opts = opts || {};
        var kind = opts.kind || 'chess';
        var flip = !!opts.flip;
        var last = opts.last || null;
        if (!el || !board || board.length !== 8) return;
        var from = last && last.f ? last.f[0] + '-' + last.f[1] : null;
        var tsq = targetSquare(last, kind);
        var to = tsq ? tsq[0] + '-' + tsq[1] : null;
        var checkSq = null;
        if (kind === 'chess' && last && /[+#]$/.test(last.san || '')) {
            var k = findKing(board, last.c === 'w' ? 'black' : 'white');
            if (k) checkSq = k[0] + '-' + k[1];
        }
        var html = '';
        for (var dr = 0; dr < 8; dr++) {
            for (var dc = 0; dc < 8; dc++) {
                var r = flip ? 7 - dr : dr, c = flip ? 7 - dc : dc;
                var key = r + '-' + c;
                var cls = 'bv-sq ' + ((r + c) % 2 === 0 ? 'l' : 'd');
                if (key === from) cls += ' from';
                if (key === to) cls += ' to';
                if (key === checkSq) cls += ' check';
                var inner = '';
                var p = board[r][c];
                if (p) {
                    if (kind === 'chess') {
                        inner = '<span class="bv-pc ' + p.color + '" aria-label="' + (p.color === 'white' ? 'oq ' : 'qora ') + NAMES[p.type] + '">' + SOLID[p.type] + '︎</span>';
                    } else {
                        inner = '<span class="bv-ck ' + p.color + (p.king ? ' king' : '') + '"></span>';
                    }
                }
                if (!opts.mini && opts.coords !== false) {
                    if (dc === 0) inner += '<i class="bv-rk">' + (8 - r) + '</i>';
                    if (dr === 7) inner += '<i class="bv-fl">' + FILES[c] + '</i>';
                }
                html += '<div class="' + cls + '">' + inner + '</div>';
            }
        }
        el.innerHTML = html;
        el.classList.add('bv-board');
        el.classList.toggle('bv-mini', !!opts.mini);
        el.setAttribute('data-kind', kind);
    }

    function fmtClock(ms) {
        if (ms == null) return '∞';
        ms = Math.max(0, ms);
        var s = Math.floor(ms / 1000);
        var m = Math.floor(s / 60);
        var base = m + ':' + String(s % 60).padStart(2, '0');
        if (ms < 10000) base += '.' + Math.floor((ms % 1000) / 100);
        return base;
    }

    function moveLabel(rec, kind) {
        if (!rec) return '';
        return kind === 'chess' ? (rec.san || '?') : (rec.san || rec.pdn || '?');
    }

    /** Yurişlar varaği HTML (juft qatorlar: 1. e4 e5). activeIdx — 1-dan boşlanuvçi ply. */
    function moveTableHtml(moves, kind, activeIdx) {
        var html = '';
        for (var i = 0; i < (moves || []).length; i += 2) {
            html += '<div class="bv-mrow"><span class="bv-mn">' + (i / 2 + 1) + '.</span>';
            for (var j = i; j < i + 2; j++) {
                var rec = moves[j];
                if (!rec) { html += '<span class="bv-mv empty"></span>'; continue; }
                var cls = 'bv-mv' + (activeIdx === j + 1 ? ' active' : '') + (rec.g ? ' great' : '');
                html += '<button type="button" class="' + cls + '" data-ply="' + (j + 1) + '">' +
                    esc(moveLabel(rec, kind)) + (rec.g ? ' <b class="bv-great" title="Ajoyib yuriş">!!</b>' : '') + '</button>';
            }
            html += '</div>';
        }
        return html;
    }

    function resultText(winner) {
        return winner === 'white' ? '1–0' : winner === 'black' ? '0–1' : winner === 'draw' ? '½–½' : '*';
    }

    global.BoardView = {
        esc: esc, clone: clone, initialBoard: initialBoard, applyRecord: applyRecord, positions: positions,
        render: render, fmtClock: fmtClock, moveLabel: moveLabel, moveTableHtml: moveTableHtml,
        resultText: resultText, REASONS: REASONS
    };
})(window);
