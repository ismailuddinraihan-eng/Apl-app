/* Live score polling: fetches /api/match/<id>/live every 5 seconds and updates the DOM in place. */
(function () {
  'use strict';
  var POLL_MS = 5000;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fixed(n, d) { return (n == null || isNaN(n)) ? '-' : Number(n).toFixed(d == null ? 2 : d); }
  function chip(b) { return '<span class="ball ball-' + esc(b.kind) + '" title="' + esc(b.over) + '">' + esc(b.label) + '</span>'; }
  function logo(src) {
    return src ? '/static/' + esc(src) : '/static/img/default-team.svg';
  }
  function setText(el, text) {
    if (!el || el.textContent === text) return;
    el.textContent = text;
    el.classList.remove('flash-update'); void el.offsetWidth; el.classList.add('flash-update');
  }
  function setHTML(el, html) {
    // compare with the last string we wrote (innerHTML gets normalised by the browser)
    if (!el || el._lastHTML === html) return;
    var first = el._lastHTML === undefined;
    el._lastHTML = html;
    el.innerHTML = html;
    if (first) return;
    el.classList.remove('flash-update'); void el.offsetWidth; el.classList.add('flash-update');
  }

  /* ---------- home page cards ---------- */
  function updateCard(card, p) {
    (p.innings || []).forEach(function (i) {
      var el = card.querySelector('[data-score-team="' + i.team_id + '"]');
      if (el) {
        var html = i.runs + '/' + i.wickets + ' <span class="text-xs font-normal text-slate-500">(' + i.overs + ')</span>';
        setHTML(el, html);
      }
    });
    setText(card.querySelector('[data-status-line]'), p.status_line || '');
    var rec = card.querySelector('[data-recent6]');
    if (rec) setHTML(rec, (p.recent || []).slice(-6).map(chip).join(''));
  }

  /* ---------- match page header ---------- */
  function renderHeader(p) {
    var c = p.current, m = p.match;
    var html = '';
    var live = m.status === 'Live';
    html += '<div class="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300">' +
      '<span>' + esc(m.venue) + ' &middot; ' + m.total_overs + ' overs</span>' +
      (live ? '<span class="inline-flex items-center gap-1.5 rounded bg-red-600 px-2 py-0.5 font-bold uppercase text-white"><span class="live-dot" style="background:#fff"></span>Live</span>'
        : '<span class="rounded bg-white/20 px-2 py-0.5 font-bold uppercase">' + (m.status === 'Completed' ? 'Result' : 'Upcoming') + '</span>') +
      '</div>';
    html += '<div class="grid gap-3 sm:grid-cols-2">';
    [m.team1, m.team2].forEach(function (t) {
      var inn = (p.innings || []).filter(function (i) { return i.team_id === t.id; })[0];
      var batting = c && c.batting_team.id === t.id && m.status === 'Live';
      html += '<div class="flex items-center gap-3 ' + (batting ? '' : 'opacity-80') + '">' +
        '<img src="' + logo(t.logo) + '" alt="" class="h-12 w-12 rounded-full bg-white object-cover">' +
        '<div><p class="text-sm font-semibold">' + esc(t.name) + (batting ? ' <span class="text-emerald-300">&#9679;</span>' : '') + '</p>' +
        '<p class="num text-3xl font-black">' + (inn ? inn.runs + '/' + inn.wickets + ' <span class="text-sm font-normal text-slate-300">(' + inn.overs + ' ov)</span>'
          : '<span class="text-base font-normal text-slate-300">Yet to bat</span>') + '</p></div></div>';
    });
    html += '</div>';
    if (c) {
      html += '<div class="mt-3 flex flex-wrap gap-x-5 gap-y-1 text-sm text-slate-200">' +
        '<span>CRR <b class="num">' + fixed(c.crr) + '</b></span>' +
        (c.target != null ? '<span>Target <b class="num">' + c.target + '</b></span>' : '') +
        (c.rrr != null && m.status === 'Live' ? '<span>RRR <b class="num">' + fixed(c.rrr) + '</b></span>' : '') +
        (m.status === 'Live' ? '<span>Partnership <b class="num">' + c.partnership.runs + '(' + c.partnership.balls + ')</b></span>' : '') +
        '</div>';
    }
    if (p.status_line) html += '<p class="mt-2 font-semibold text-emerald-300">' + esc(p.status_line) + '</p>';
    if (m.toss) html += '<p class="mt-1 text-xs text-slate-300">' + esc(m.toss) + '</p>';

    if (live && c && !c.complete) {
      var bat = [p.striker, p.non_striker].filter(Boolean).map(function (b, idx) {
        return '<tr><td class="py-1 pr-3">' + esc(b.name) + (idx === 0 && p.striker ? ' <span class="text-emerald-300">*</span>' : '') + '</td>' +
          '<td class="num px-2 text-right font-bold">' + b.runs + '</td><td class="num px-2 text-right">' + b.balls + '</td>' +
          '<td class="num px-2 text-right">' + b.fours + '</td><td class="num px-2 text-right">' + b.sixes + '</td><td class="num pl-2 text-right">' + fixed(b.sr) + '</td></tr>';
      }).join('');
      html += '<div class="mt-4 grid gap-4 border-t border-white/10 pt-3 text-sm md:grid-cols-2">' +
        '<table class="w-full"><thead class="text-xs uppercase text-slate-400"><tr><th class="text-left font-medium">Batters</th><th class="px-2 text-right font-medium">R</th><th class="px-2 text-right font-medium">B</th><th class="px-2 text-right font-medium">4s</th><th class="px-2 text-right font-medium">6s</th><th class="pl-2 text-right font-medium">SR</th></tr></thead><tbody>' +
        (bat || '<tr><td colspan="6" class="py-1 text-slate-400">Waiting for batters...</td></tr>') + '</tbody></table>' +
        '<table class="w-full"><thead class="text-xs uppercase text-slate-400"><tr><th class="text-left font-medium">Bowler</th><th class="px-2 text-right font-medium">O</th><th class="px-2 text-right font-medium">M</th><th class="px-2 text-right font-medium">R</th><th class="px-2 text-right font-medium">W</th><th class="pl-2 text-right font-medium">Econ</th></tr></thead><tbody>' +
        (p.bowler ? '<tr><td class="py-1 pr-3">' + esc(p.bowler.name) + '</td><td class="num px-2 text-right">' + p.bowler.overs + '</td><td class="num px-2 text-right">' + p.bowler.maidens +
          '</td><td class="num px-2 text-right">' + p.bowler.runs + '</td><td class="num px-2 text-right font-bold">' + p.bowler.wickets + '</td><td class="num pl-2 text-right">' + fixed(p.bowler.econ) + '</td></tr>'
          : '<tr><td colspan="6" class="py-1 text-slate-400">Waiting for bowler...</td></tr>') + '</tbody></table></div>';
    }
    if (c && (p.recent || []).length) {
      html += '<div class="mt-4 border-t border-white/10 pt-3"><p class="mb-1 text-xs uppercase text-slate-400">Recent balls</p>' +
        '<div class="flex flex-wrap gap-1.5">' + p.recent.slice(-6).map(chip).join('') + '</div>' +
        (p.recent.length > 6 ? '<div class="mt-2 flex flex-wrap gap-1 opacity-75">' + p.recent.slice(-12, -6).map(chip).join('') + '<span class="self-center pl-1 text-xs text-slate-400">earlier</span></div>' : '') + '</div>';
    }
    return html;
  }

  /* ---------- tabs (event delegation so they survive partial refreshes) ---------- */
  var activeTab = null;
  function applyTab(name) {
    var body = document.getElementById('scorecard-body');
    if (!body) return;
    var buttons = body.querySelectorAll('.tab-btn');
    var panels = body.querySelectorAll('[data-panel]');
    var names = Array.prototype.map.call(buttons, function (b) { return b.dataset.tab; });
    if (names.indexOf(name) === -1) {
      var d = body.querySelector('[data-default-tab]');
      name = d ? d.dataset.defaultTab : names[0];
    }
    activeTab = name;
    buttons.forEach(function (b) { b.setAttribute('aria-selected', b.dataset.tab === name ? 'true' : 'false'); });
    panels.forEach(function (pn) { pn.classList.toggle('hidden', pn.dataset.panel !== name); });
  }

  /* ---------- polling ---------- */
  var timers = [];
  function poll(fn) {
    fn();
    timers.push(setInterval(function () { if (!document.hidden) fn(); }, POLL_MS));
  }
  function getJSON(url) {
    return fetch(url, { cache: 'no-store', headers: { 'Accept': 'application/json' } }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }
  function warn(show) {
    var w = document.getElementById('conn-warning');
    if (w) w.classList.toggle('hidden', !show);
  }

  document.addEventListener('DOMContentLoaded', function () {
    /* home page */
    document.querySelectorAll('[data-live-card]').forEach(function (card) {
      var id = card.dataset.liveCard;
      poll(function () {
        getJSON('/api/match/' + id + '/live').then(function (p) { updateCard(card, p); }).catch(function () {});
      });
    });

    /* match page */
    var header = document.getElementById('live-header');
    if (!header) return;
    var id = header.dataset.matchId;
    var body = document.getElementById('scorecard-body');
    var lastSig = null;
    function sig(p) {
      return [p.match.status, (p.innings || []).map(function (i) { return i.runs + '-' + i.wickets + '-' + i.balls; }).join('|'),
        p.current ? p.current.complete : ''].join('~');
    }
    try {
      var initial = JSON.parse(document.getElementById('initial-live').textContent);
      setHTML(header, renderHeader(initial));
      lastSig = sig(initial);
    } catch (e) { /* header fills on first poll */ }
    applyTab(null);
    body.addEventListener('click', function (e) {
      var btn = e.target.closest('.tab-btn');
      if (btn) applyTab(btn.dataset.tab);
    });

    var done = false;
    poll(function () {
      if (done) return;
      getJSON('/api/match/' + id + '/live').then(function (p) {
        warn(false);
        setHTML(header, renderHeader(p));
        var s = sig(p);
        if (s !== lastSig) {
          lastSig = s;
          fetch('/match/' + id + '/partial', { cache: 'no-store' }).then(function (r) {
            if (!r.ok) throw new Error(r.status);
            return r.text();
          }).then(function (html) {
            body.innerHTML = html;
            applyTab(activeTab);
          }).catch(function () {});
        }
        if (p.match.status === 'Completed') {
          done = true;
          timers.forEach(clearInterval);
        }
      }).catch(function () { warn(true); });
    });
  });
})();
