// Review extras (on top of review.js and source_nav.js):
//  1. Table notes: a notes thread per table (shared by every download of the same raw file, like column decisions).
//  2. Reviewed mark: a per-table "Reviewed" check; a website file shows a check once all its tables are reviewed,
//     and its page can mark (or unmark) all its tables at once.
//  3. Same column elsewhere: each column card lists the other tables that have a column of the same name, and a
//     decision can be copied to all (or the ticked) of them in one click.
// Collections: tnotes {file, table, text, by, at}; reviewed/<file> {file, table, by, at}; decisions (read in full).
const XT = { db: null, ready: false, notes: {}, rev: {}, dec: {}, idx: null, key: null, open: false, revReady: false };

const xtCheck = '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="m3.5 8.5 3 3 6-7" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const xtFk = key => rvFileKey(key);
const xtIsRev = key => !!XT.rev[xtFk(key)];
const xtOnTable = () => !WS.home && WS.group === null && !WS.doc && current && SRCMAP.tables[current];
async function xtWho(ids) {
  const ps = REVIEW.user && ids.length ? await REVIEW.user.profiles(ids) : {};
  return id => (ps[id] && ps[id].name) || (id && id === REVIEW.me ? 'You' : 'Someone');
}
const xtCanWrite = () => !!XT.db && REVIEW.canWrite;

// ---------- column index: lower-cased column name -> one entry per review file (fk) ----------
function xtIndex() {
  if (XT.idx) return XT.idx;
  const idx = {};
  GROUPS.flatMap(g => g.datasets).forEach(k => {
    const d = SETS[k];
    if (!d.columns || !d.columns.length || !SRCMAP.tables[k]) return;
    const fk = xtFk(k);
    d.columns.forEach(c => {
      const l = (idx[c.name.toLowerCase()] = idx[c.name.toLowerCase()] || []);
      if (!l.some(x => x.fk === fk)) l.push({ fk, key: k, col: c.name });
    });
  });
  return XT.idx = idx;
}
const xtOthers = (key, col) => (xtIndex()[col.toLowerCase()] || []).filter(x => x.fk !== xtFk(key));

// ---------- sidebar, home and file views: show the reviewed checks ----------
const _xtItem = wsItem;
wsItem = function (key) {
  const h = _xtItem(key);
  return xtIsRev(key) ? h.replace('<span class="ws-lab">', `<span class="ws-lab"><span class="xt-ck" title="Table reviewed">${xtCheck}</span>`) : h;
};
const xtFileRev = f => { const t = wsFileTables(f); return [t.filter(xtIsRev).length, t.length]; };
const _xtFileRow = wsFileRow;
wsFileRow = function (g, gi, f, fi) {
  const h = _xtFileRow(g, gi, f, fi), [r, n] = xtFileRev(f);
  if (!n || !XT.revReady) return h;
  if (r >= n) return h.replace('<span class="ws-dname">', `<span class="ws-dname"><span class="xt-ck" title="All ${n} ${n === 1 ? 'table' : 'tables'} reviewed">${xtCheck}</span>`);
  return r ? h.replace('</small></span><i aria-hidden="true">', ` · ${r}/${n} reviewed</small></span><i aria-hidden="true">`) : h;
};
function xtRevLine(t) {
  const r = t.filter(xtIsRev).length;
  return `<div class="xt-revline${r >= t.length ? ' all' : ''}">${r >= t.length ? xtCheck + ' All tables reviewed' : `${r} of ${t.length} ${t.length === 1 ? 'table' : 'tables'} reviewed`}</div>`;
}
const _xtHomeCard = wsHomeCard;
wsHomeCard = function (gi, f, fi) {
  const h = _xtHomeCard(gi, f, fi), t = wsFileTables(f);
  return t.length && XT.revReady ? h.replace('<div class="ws-wact">', xtRevLine(t) + '<div class="ws-wact">') : h;
};
const _xtFileCard = wsFileCard;
wsFileCard = function (g, gi, f, fi) {
  const h = _xtFileCard(g, gi, f, fi), t = wsFileTables(f);
  return t.length && XT.revReady ? h.replace(/<\/button>$/, xtRevLine(t) + '</button>') : h;
};
const _xtDoc = wsRenderDoc;
wsRenderDoc = function () {
  _xtDoc();
  const f = SRCMAP.groups[WS.doc[0]].files[WS.doc[1]], t = wsFileTables(f), act = document.querySelector('#ws-head .ws-docact');
  if (!t.length || !act || !XT.db) return;
  const r = t.filter(xtIsRev).length, all = r >= t.length;
  act.insertAdjacentHTML('beforeend', `<button type="button" class="xt-done xt-fileall" aria-pressed="${all}"${xtCanWrite() ? '' : ' disabled'}>${xtCheck}
    ${all ? `File reviewed · all ${t.length} ${t.length === 1 ? 'table' : 'tables'}` : `Mark file reviewed${t.length > 1 ? ` (all ${t.length} tables)` : ''}`}</button>
    ${r && !all ? `<span class="xt-by">${r} of ${t.length} tables reviewed</span>` : ''}`);
  xtBarSync();
};
['wsRenderHead', 'wsRenderHomeView', 'wsRenderGroupView'].forEach(n => {
  const orig = window[n];
  window[n] = function () { const r = orig.apply(this, arguments); xtBarSync(); return r; };
});

// ---------- table bar: Reviewed toggle and table notes, under the table header ----------
function xtBarEl() {
  let bar = document.getElementById('xt-bar');
  if (bar) return bar;
  bar = document.createElement('div');
  bar.id = 'xt-bar'; bar.className = 'xt-bar'; bar.hidden = true;
  bar.innerHTML = `<div class="xt-row">
      <button type="button" class="xt-done" id="xt-done" aria-pressed="false">${xtCheck}<span>Mark table reviewed</span></button><span class="xt-by" id="xt-by"></span>
      <button type="button" class="xt-nbtn" id="xt-nbtn" aria-expanded="false" aria-controls="xt-thread">Table notes <span class="rv-cnt" id="xt-cnt"></span></button>
      <span class="xt-last" id="xt-last"></span><span class="rv-msg" id="xt-msg"></span></div>
    <div class="xt-thread rv-thread" id="xt-thread" hidden><div class="rv-list" id="xt-list"></div></div>`;
  document.getElementById('ws-head').after(bar);
  document.getElementById('ws-head').addEventListener('click', e => {   // "Mark file reviewed" on a file's page
    if (!e.target.closest('.xt-fileall') || !WS.doc) return;
    xtToggleRev(wsFileTables(SRCMAP.groups[WS.doc[0]].files[WS.doc[1]]));
  });
  bar.addEventListener('click', e => {
    if (e.target.closest('#xt-done')) return xtToggleRev([current]);
    if (e.target.closest('#xt-nbtn')) { XT.open = !XT.open; return xtRenderBar(); }
    const del = e.target.closest('.rv-del');
    if (del) return xtDelNote(del);
  });
  bar.addEventListener('submit', e => { e.preventDefault(); xtAddNote(e.target); });
  bar.addEventListener('keydown', e => {
    if (e.key === 'Enter' && (e.metaKey || e.ctrlKey) && e.target.matches('.rv-add textarea')) e.target.form.requestSubmit();
  });
  return bar;
}
function xtBarSync() {
  if (typeof current !== 'undefined' && current && built[current]) xtBulk(current, built[current]);
  const bar = xtBarEl(), on = !!(xtOnTable() && XT.db && SETS[current].columns && SETS[current].columns.length);
  bar.hidden = !on;
  if (!on) return;
  if (XT.key !== xtFk(current)) {   // a different table: start with its notes folded and an empty draft
    XT.key = xtFk(current); XT.open = false;
    const f = bar.querySelector('.rv-add'); if (f) f.remove();
    document.getElementById('xt-msg').textContent = '';
  }
  xtRenderBar();
}
async function xtRenderBar() {
  const bar = document.getElementById('xt-bar');
  if (!bar || bar.hidden) return;
  const fk = xtFk(current), rev = XT.rev[fk], list = XT.notes[fk] || [];
  const who = await xtWho([...new Set([rev && rev.by, ...list.map(x => x.by)].filter(Boolean))]);
  const done = document.getElementById('xt-done');
  done.setAttribute('aria-pressed', String(!!rev));
  done.querySelector('span').textContent = rev ? 'Reviewed' : 'Mark table reviewed';
  done.disabled = !xtCanWrite();
  const n = SETS[current].columns.length, dec = wsDone(current);
  done.title = rev ? 'Click to mark as not reviewed' : dec < n ? `${n - dec} of ${n} columns have no decision yet` : 'All columns have a decision';
  document.getElementById('xt-by').textContent = rev ? `by ${who(rev.by)} · ${rvWhen(rev.at)}` : '';
  const nb = document.getElementById('xt-nbtn');
  nb.setAttribute('aria-expanded', String(XT.open));
  document.getElementById('xt-cnt').textContent = list.length || '';
  document.getElementById('xt-last').textContent = !XT.open && list.length ? '“' + list[list.length - 1].text + '”' : '';
  const th = document.getElementById('xt-thread');
  th.hidden = !XT.open;
  if (!XT.open) return;
  const el = document.getElementById('xt-list');
  el.replaceChildren();
  if (!list.length) { const e = document.createElement('div'); e.className = 'rv-empty'; e.textContent = 'No notes on this table yet.'; el.append(e); }
  list.forEach(x => {
    const item = document.createElement('div'); item.className = 'rv-n';
    const meta = document.createElement('div'); meta.className = 'rv-meta';
    const b = document.createElement('b'); b.textContent = who(x.by);
    const s = document.createElement('span'); s.textContent = rvWhen(x.at);
    meta.append(b, s);
    if (xtCanWrite() && x.by && x.by === REVIEW.me) {
      const del = document.createElement('button'); del.type = 'button'; del.className = 'rv-del'; del.dataset.id = x.id; del.textContent = 'Delete';
      meta.append(del);
    }
    const txt = document.createElement('div'); txt.className = 'rv-text'; txt.textContent = x.text;
    item.append(meta, txt); el.append(item);
  });
  let form = th.querySelector('.rv-add');
  if (xtCanWrite() && !form) {
    form = document.createElement('form'); form.className = 'rv-add';
    form.innerHTML = `<textarea maxlength="4000" placeholder="Add a note on this table for the team" aria-label="New note on this table"></textarea><div><button type="submit">Add note</button><small>⌘/Ctrl + Enter to add</small></div>`;
    th.append(form);
    form.querySelector('textarea').focus();
  } else if (!xtCanWrite() && form) form.remove();
}
function xtMsg(t) { const m = document.getElementById('xt-msg'); if (m) m.textContent = t; }
function xtErr(e) {
  if (e && (e.code === 'invalid_argument' || e.code === 'not_granted')) { REVIEW.canWrite = false; xtMsg('Your access does not allow changes.'); }
  else if (e && e.code === 'quota_exceeded') xtMsg('The notes store is full. Delete old notes before adding more.');
  else xtMsg(`Couldn’t save (${e && e.code || 'error'}). Try again in a moment.`);
  xtRenderBar();
}
async function xtAddNote(form) {
  const ta = form.querySelector('textarea'), btn = form.querySelector('button'), text = ta.value.trim();
  if (!text || btn.disabled) return;
  btn.disabled = true;
  try {
    await XT.db.collection('tnotes').add({ file: xtFk(current), table: rvTable(current), text: text.slice(0, 4000), by: REVIEW.me, at: Date.now() });
    ta.value = ''; xtMsg('');
  } catch (e) { xtErr(e); }
  btn.disabled = false;
}
async function xtDelNote(btn) {
  if (!btn.classList.contains('sure')) {
    btn.classList.add('sure'); btn.textContent = 'Click again to delete';
    setTimeout(() => { btn.classList.remove('sure'); btn.textContent = 'Delete'; }, 3000);
    return;
  }
  btn.disabled = true;
  try { await XT.db.collection('tnotes').doc(btn.dataset.id).delete(); } catch (e) { xtErr(e); }
}
// mark the given tables reviewed, or unmark them all when every one of them is already reviewed
async function xtToggleRev(keys) {
  if (!xtCanWrite()) return;
  const fks = [...new Map(keys.map(k => [xtFk(k), k])).entries()];
  const unmark = fks.every(([fk]) => XT.rev[fk]);
  try {
    await Promise.all(fks.filter(([fk]) => unmark || !XT.rev[fk]).map(([fk, k]) => {
      const ref = XT.db.collection('reviewed').doc(rvSeg(fk));
      return unmark ? ref.delete() : ref.set({ file: fk, table: rvTable(k), by: REVIEW.me, at: Date.now() });
    }));
    xtMsg('');
  } catch (e) { xtErr(e); }
}

// ---------- same column in other tables ----------
function extrasEnhance(key, p) {
  if (p.dataset.xt) return;
  const d = SETS[key], tbody = p.querySelector('.crow');
  if (!tbody || !d.columns || !d.columns.length || !SRCMAP.tables[key]) return;
  p.dataset.xt = '1';
  [...tbody.children].filter(tr => !tr.classList.contains('nrow')).forEach((tr, i) => {
    const col = tr.dataset.col || (d.columns[i] && d.columns[i].name);
    if (!col) return;
    const n = xtOthers(key, col).length;
    if (!n) return;
    tr.dataset.xcol = col;
    const td = document.createElement('td');
    td.className = 'xt-also'; td.dataset.label = '';
    td.innerHTML = `<button type="button" class="xt-ab" aria-expanded="false">Also in <b>${n}</b> other ${n === 1 ? 'table' : 'tables'} <i aria-hidden="true">▸</i></button><div class="xt-pop" hidden></div>`;
    const after = tr.querySelector('td.rv-notes') || tr.querySelector('td.ws-name') || tr.children[1];
    after.after(td);
  });
  tbody.addEventListener('click', e => {
    const tr = e.target.closest('tr[data-xcol]');
    if (!tr) return;
    const rb = e.target.closest('.rv-b');
    if (rb) {   // a decision on a column that other tables share: offer to copy it to them
      const cur = (REVIEW.decisions[xtFk(key)] || {})[tr.dataset.col], next = cur && cur.status === rb.dataset.v ? '' : rb.dataset.v;
      if (next && xtCanWrite() && xtOthers(key, tr.dataset.xcol).some(o => xtStatus(o) !== next)) xtOpen(key, tr, next);
      return;
    }
    if (e.target.closest('.xt-ab')) { const pop = tr.querySelector('.xt-pop'); return pop.hidden ? xtOpen(key, tr, '') : xtClose(tr); }
    const go = e.target.closest('.xt-go');
    if (go) return wsGoColumn(go.dataset.key, go.dataset.col);
    const sel = e.target.closest('.xt-sel');
    if (sel) { tr.querySelectorAll('.xt-pop input[type=checkbox]').forEach(c => c.checked = sel.dataset.v === 'all'); return xtSelCount(tr); }
    const ap = e.target.closest('.xt-apply');
    if (ap) return xtApply(key, tr, ap.dataset.v, ap);
  });
  tbody.addEventListener('change', e => { const tr = e.target.closest('tr[data-xcol]'); if (tr && e.target.matches('.xt-pop input')) xtSelCount(tr); });
}
const xtStatus = o => (XT.dec[o.fk] || {})[o.col] || '';
function xtClose(tr) { tr.querySelector('.xt-pop').hidden = true; tr.querySelector('.xt-ab').setAttribute('aria-expanded', 'false'); }
function xtOpen(key, tr, suggest) {
  const pop = tr.querySelector('.xt-pop'), col = tr.dataset.xcol, others = xtOthers(key, col);
  const keep = new Set(pop.hidden ? others.map(o => o.fk) : [...pop.querySelectorAll('input:checked')].map(c => c.value));
  if (suggest) pop.dataset.suggest = suggest; else delete pop.dataset.suggest;
  const sg = pop.dataset.suggest;
  pop.innerHTML = `${sg ? `<p class="xt-ask">You marked <code>${esc(col)}</code> <b class="xt-st ${sg}">${RV_LABEL[sg]}</b> here. Copy that to the same column in the other tables?</p>` : ''}
    <div class="xt-tools"><span>Same column name in:</span><button type="button" class="xt-sel" data-v="all">Select all</button><button type="button" class="xt-sel" data-v="none">None</button></div>
    <ul class="xt-list">${others.map(o => {
      const st = xtStatus(o), t = SRCMAP.tables[o.key];
      return `<li><label><input type="checkbox" value="${esc(o.fk)}"${keep.has(o.fk) ? ' checked' : ''}${xtCanWrite() ? '' : ' disabled'}>
        <span class="xt-tn"><b>${esc(wsLabel(o.key))}</b><code>${esc(t.raw)}</code>${o.col !== col ? ` <small>as <code>${esc(o.col)}</code></small>` : ''}</span></label>
        <span class="xt-st ${st}">${st ? RV_LABEL[st] : 'Not decided'}</span><button type="button" class="xt-go" data-key="${esc(o.key)}" data-col="${esc(o.col)}">Open</button></li>`;
    }).join('')}</ul>
    ${xtCanWrite() ? `<div class="xt-acts"><span class="xt-n"></span>${RV_STATUS.map(([v, l]) =>
      `<button type="button" class="xt-apply ${v}${v === sg ? ' sug' : ''}" data-v="${v}">Set ${l}</button>`).join('')}<button type="button" class="xt-apply clear" data-v="">Clear</button><span class="rv-msg xt-pmsg"></span></div>`
      : '<p class="xt-ask">View only: your access does not allow changes.</p>'}`;
  pop.hidden = false;
  tr.querySelector('.xt-ab').setAttribute('aria-expanded', 'true');
  xtSelCount(tr);
}
function xtSelCount(tr) {
  const n = tr.querySelectorAll('.xt-pop input:checked').length, el = tr.querySelector('.xt-n');
  if (el) el.textContent = `${n} selected →`;
  tr.querySelectorAll('.xt-apply').forEach(b => b.disabled = !n);
}
async function xtApply(key, tr, v, btn) {
  const col = tr.dataset.xcol, fks = new Set([...tr.querySelectorAll('.xt-pop input:checked')].map(c => c.value));
  const targets = xtOthers(key, col).filter(o => fks.has(o.fk));
  if (!targets.length || !xtCanWrite()) return;
  tr.querySelectorAll('.xt-apply').forEach(b => b.disabled = true);
  const msg = tr.querySelector('.xt-pmsg');
  try {
    for (let i = 0; i < targets.length; i += 10) {   // a few writes at a time
      await Promise.all(targets.slice(i, i + 10).map(o => {
        const ref = XT.db.collection('decisions').doc(rvDocId(o.fk, o.col));
        return v ? ref.set({ file: o.fk, table: rvTable(o.key), col: o.col, status: v, by: REVIEW.me, at: Date.now() }) : ref.delete();
      }));
    }
    delete tr.querySelector('.xt-pop').dataset.suggest;
    if (msg) msg.textContent = '';
    xtFlash(tr, v ? `${RV_LABEL[v]} set on ${targets.length} ${targets.length === 1 ? 'table' : 'tables'}` : `Cleared on ${targets.length} ${targets.length === 1 ? 'table' : 'tables'}`);
  } catch (e) {
    if (e && (e.code === 'invalid_argument' || e.code === 'not_granted')) REVIEW.canWrite = false;
    if (msg) msg.textContent = `Couldn’t save all (${e && e.code || 'error'}). Try again in a moment.`;
  }
  xtSelCount(tr);
}
function xtFlash(tr, text) {
  const ab = tr.querySelector('.xt-ab');
  let s = tr.querySelector('.xt-ok');
  if (!s) { s = document.createElement('span'); s.className = 'xt-ok'; ab.after(s); }
  s.innerHTML = xtCheck + ' ' + esc(text);
  clearTimeout(s._t); s._t = setTimeout(() => s.remove(), 4000);
}
// keep open "also in" lists current as decisions change anywhere
function xtRefreshPops() {
  document.querySelectorAll('.xt-pop:not([hidden])').forEach(pop => {
    const tr = pop.closest('tr[data-xcol]'), p = pop.closest('.panel');
    if (tr && p) xtOpen(p.id.replace(/^panel-/, ''), tr, pop.dataset.suggest || '');
  });
}

// ---------- select columns (one by one or all shown) and set one decision on all of them ----------
function xtBulk(key, p) {
  if (!p || p.dataset.xtb || !p.dataset.fk || !XT.db) return;
  const tbody = p.querySelector('.crow'), sum = p.querySelector('.rv-sum');
  if (!tbody || !sum) return;
  p.dataset.xtb = '1';
  const rows = () => [...tbody.querySelectorAll('tr[data-col]')];
  rows().forEach(tr => {
    const td = tr.querySelector('td.ws-name') || tr.children[1];
    td.insertAdjacentHTML('afterbegin', `<input type="checkbox" class="xt-rc" aria-label="Select column ${esc(tr.dataset.col)}">`);
  });
  const bar = document.createElement('div');
  bar.className = 'xt-bulk';
  bar.innerHTML = `<label class="xt-alll"><input type="checkbox" class="xt-all"> Select all <span class="xt-shown"></span></label>
    <span class="xt-bn"></span>${RV_STATUS.map(([v, l]) => `<button type="button" class="xt-apply ${v}" data-v="${v}">Set ${l}</button>`).join('')}
    <button type="button" class="xt-apply clear" data-v="">Clear</button><span class="xt-bmsg"></span>`;
  sum.after(bar);
  const vis = () => rows().filter(tr => !tr.hidden);
  const sel = () => vis().filter(tr => tr.querySelector('.xt-rc').checked);
  const sync = () => {
    const v = vis(), n = sel().length, all = bar.querySelector('.xt-all');
    const t = rows().length;
    bar.querySelector('.xt-shown').textContent = v.length === t ? `(${t} ${t === 1 ? 'column' : 'columns'})` : `(${v.length} of ${t} shown by the filter)`;
    bar.querySelector('.xt-bn').textContent = n ? `${n} selected →` : 'Tick columns, or select all, to set a decision on many at once';
    all.checked = !!v.length && n === v.length; all.indeterminate = n > 0 && n < v.length;
    bar.querySelectorAll('.xt-apply').forEach(b => { b.hidden = !n; b.disabled = !n || !xtCanWrite() || bar.dataset.busy === '1'; });
    p.classList.toggle('xt-selmode', n > 0);
  };
  bar.addEventListener('change', e => {
    if (!e.target.matches('.xt-all')) return;
    const on = e.target.checked;
    vis().forEach(tr => tr.querySelector('.xt-rc').checked = on);
    sync();
  });
  tbody.addEventListener('change', e => { if (e.target.matches('.xt-rc')) sync(); });
  p.querySelectorAll('.sechead input, .sechead select').forEach(el => el.addEventListener(el.tagName === 'INPUT' ? 'input' : 'change', () => setTimeout(sync)));
  bar.addEventListener('click', async e => {
    const b = e.target.closest('.xt-apply');
    if (!b || !xtCanWrite()) return;
    const v = b.dataset.v, fk = p.dataset.fk, table = rvTable(key), cols = sel().map(tr => tr.dataset.col), msg = bar.querySelector('.xt-bmsg');
    if (!cols.length) return;
    bar.dataset.busy = '1'; sync();
    let done = 0;
    try {
      for (let i = 0; i < cols.length; i += 10) {
        await Promise.all(cols.slice(i, i + 10).map(col => {
          const ref = XT.db.collection('decisions').doc(rvDocId(fk, col));
          return v ? ref.set({ file: fk, table, col, status: v, by: REVIEW.me, at: Date.now() }) : ref.delete();
        }));
        done = Math.min(cols.length, i + 10);
        if (cols.length > 10) msg.textContent = `Saving ${done} of ${cols.length}…`;
      }
      msg.textContent = '';
      msg.innerHTML = `<span class="xt-ok">${xtCheck} ${v ? `${RV_LABEL[v]} set on` : 'Cleared'} ${cols.length} ${cols.length === 1 ? 'column' : 'columns'}</span>`;
      setTimeout(() => { msg.textContent = ''; }, 4000);
      rows().forEach(tr => tr.querySelector('.xt-rc').checked = false);
    } catch (err) {
      if (err && (err.code === 'invalid_argument' || err.code === 'not_granted')) REVIEW.canWrite = false;
      msg.textContent = `Saved ${done} of ${cols.length}; couldn’t save the rest (${err && err.code || 'error'}). Try again in a moment.`;
    }
    delete bar.dataset.busy; sync();
  });
  sync();
}

function extrasShow() { xtBarSync(); }

// ---------- live data ----------
(async () => {
  // the page's own data script runs after this one: wait for the document to finish loading
  if (document.readyState === 'loading') await new Promise(r => addEventListener('DOMContentLoaded', r, { once: true }));
  if (!window.claude || typeof window.claude.use !== 'function') return;
  const db = await window.claude.use('db');
  if (!db) return;
  XT.db = db;
  // review.js resolves the viewer (REVIEW.me); wait briefly for it so writes carry who made them
  for (let i = 0; i < 50 && !(REVIEW.db && (REVIEW.me || !REVIEW.user)); i++) await new Promise(r => setTimeout(r, 100));
  const rerender = () => { if (WS.ready) { wsRenderSide(); if (!xtOnTable()) wsRenderHead(); } xtBarSync(); };
  db.collection('reviewed').onSnapshot(s => {
    const m = {};
    s.docs.forEach(x => { const v = x.data(); if (v && typeof v.file === 'string') m[v.file] = v; });
    XT.rev = m; XT.revReady = true; rerender();
  }, () => {});
  db.collection('tnotes').onSnapshot(s => {
    const m = {};
    s.docs.forEach(x => { const v = x.data(); if (v && typeof v.file === 'string' && typeof v.text === 'string') (m[v.file] = m[v.file] || []).push({ ...v, id: x.id }); });
    Object.values(m).forEach(l => l.sort((a, b) => (a.at || 0) - (b.at || 0)));
    XT.notes = m; xtRenderBar();
  }, () => {});
  db.collection('decisions').onSnapshot(s => {
    const m = {};
    s.docs.forEach(x => { const v = x.data(); if (v && typeof v.file === 'string' && typeof v.col === 'string' && RV_LABEL[v.status]) (m[v.file] = m[v.file] || {})[v.col] = v.status; });
    XT.dec = m; xtRefreshPops();
  }, () => {});
  Object.entries(built).forEach(([k, p]) => extrasEnhance(k, p));
  xtBarSync();
})();
