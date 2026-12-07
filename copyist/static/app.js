'use strict';
const t = (key, ...args) => window.I18N.t(key, ...args);
const enc = encodeURIComponent;
const main = document.getElementById('main');
const MOD = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent) ? '⌘' : 'Ctrl+';

// ---------------------------------------------------------------- helpers
function h(tag, attrs, ...children) {
  if (attrs === null || attrs === undefined || attrs instanceof Node || typeof attrs !== 'object' || Array.isArray(attrs)) {
    children.unshift(attrs); attrs = {};
  }
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === undefined || value === null || value === false) continue;
    if (key === 'class') node.className = value;
    else if (key === 'text') node.textContent = value;
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (key in node && typeof value !== 'string') node[key] = value;
    else node.setAttribute(key, value === true ? '' : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.appendChild(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}
// replaceChildren() would print null as the word "null"; skip empty slots instead.
function fill(node, ...children) { node.replaceChildren(...children.flat(Infinity).filter(c => c !== null && c !== undefined && c !== false)); }
async function api(path, body) {
  const options = body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) };
  const response = await fetch(path, options);
  const data = await response.json().catch(() => ({ error: response.statusText }));
  if (!response.ok) throw new Error(data.error || response.statusText);
  return data;
}
let toastTimer;
function toast(message, bad) {
  document.querySelectorAll('.toast').forEach(n => n.remove());
  const node = h('div', { class: 'toast' + (bad ? ' bad' : ''), text: message });
  document.body.appendChild(node);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.remove(), bad ? 6000 : 2500);
}
function fail(error) { toast(I18N.server(error.message || String(error)), true); }
function modal(title, body, buttons = [], cls = '') {
  const back = h('div', { class: 'modal-back' });
  const close = () => { back.remove(); document.removeEventListener('keydown', esc); };
  const esc = (e) => { if (e.key === 'Escape') close(); };
  const box = h('div', { class: 'modal ' + cls },
    title ? h('div', { class: 'mhead', text: title }) : null,
    h('div', { class: 'mbody' }, body),
    buttons.length ? h('div', { class: 'mfoot' }, buttons.map(b => h('button', {
      class: 'btn ' + (b.cls || ''), text: b.label, onclick: () => { if (b.action?.() !== false) close(); } }))) : null);
  back.addEventListener('click', (e) => { if (e.target === back) close(); });
  document.addEventListener('keydown', esc);
  back.appendChild(box); document.body.appendChild(back);
  return { close, box };
}
const imageUrl = (id, size) => `/media/image?source=${enc(S.source)}&id=${enc(id)}&size=${size}`;
function showImage(id) { modal(null, h('img', { src: imageUrl(id, 3000), alt: '' }), [], 'image'); }
function chip(status) { return h('span', { class: 'chip ' + status, text: t('status.' + status) }); }
function refChip(row) {
  if (!row.reference) return null;
  return h('span', { class: 'chip ref' + (row.reference_state === 'inherited' ? ' inherited' : ''), text: row.reference,
    title: row.reference_state === 'inherited' ? t('ref.inherited') : t('ref.confirmed') });
}
function pageChip(row) {
  if (row.page_number) return h('span', { class: 'chip pn', text: row.page_number, title: t('pn.confirmed') });
  if (row.page_number_suggested) return h('span', { class: 'chip pn suggested' + (row.page_number_clear ? ' clear' : ''),
    text: row.page_number_suggested + '?', title: row.page_number_clear ? t('pn.clear') : t('pn.unsure') });
  return null;
}
function itemName(row) { return row.path + (row.page ? ' · ' + t('page', row.page) : ''); }
function debounce(fn, ms) { let timer; return (...a) => { clearTimeout(timer); timer = setTimeout(() => fn(...a), ms); }; }

// ---------------------------------------------------------------- state
const S = { app: null, source: localStorage.getItem('copyist.source'), project: null, run: null, runSince: 0,
  readFilter: null, onlyUnchecked: localStorage.getItem('copyist.onlyUnchecked') !== '0', dirty: null };

async function loadState() {
  S.app = await api('/api/state');
  I18N.set(S.app.settings.ui_language);
  document.querySelectorAll('[data-i18n]').forEach(n => { n.textContent = t(n.dataset.i18n); });
  document.documentElement.lang = I18N.lang === 'zh' ? 'zh-CN' : 'en';
  renderProjectPick();
  if (S.app.run && ['running', 'stopping'].includes(S.app.run.state)) { S.run = S.app.run; startPolling(); }
}
async function loadProject(refresh) {
  if (!S.source) { S.project = null; return; }
  try { S.project = await api(`/api/project?source=${enc(S.source)}${refresh ? '&refresh=1' : ''}`); }
  catch (e) { S.project = null; S.source = null; localStorage.removeItem('copyist.source'); }
  renderProjectPick(); updateFixCount();
}
async function openFolder(source, output) {
  const project = await api('/api/project/open', { source, output: output || undefined });
  S.source = project.source; S.project = project;
  localStorage.setItem('copyist.source', S.source);
  S.app = await api('/api/state');
  renderProjectPick(); updateFixCount();
  location.hash = '#/read'; route();
}
function renderProjectPick() {
  const select = document.getElementById('project-pick');
  select.replaceChildren();
  const recent = S.app?.recent || [];
  if (!S.source) select.appendChild(h('option', { value: '', text: t('pick.none') }));
  for (const r of recent) {
    const name = r.source.split(/[\\/]/).filter(Boolean).pop() || r.source;
    select.appendChild(h('option', { value: r.source, text: name, title: r.source, selected: r.source === S.source }));
  }
  select.appendChild(h('option', { value: '__open', text: t('pick.open') }));
  select.onchange = () => {
    if (select.value === '__open') { S.source = null; S.project = null; localStorage.removeItem('copyist.source'); location.hash = '#/read'; route(); }
    else if (select.value) openFolder(select.value).catch(fail);
  };
}
function updateFixCount() {
  const node = document.getElementById('fix-count');
  const n = S.project ? S.project.counts.failed + S.project.counts.empty : 0;
  node.textContent = n; node.classList.toggle('hidden', !n);
}
function updateRow(summary) {
  if (!S.project) return;
  if (summary) {
    const i = S.project.items.findIndex(r => r.id === summary.id);
    if (i >= 0) S.project.items[i] = summary;
  }
  const counts = { new: 0, draft: 0, checked: 0, blank: 0, failed: 0, empty: 0 };
  for (const r of S.project.items) counts[r.status] = (counts[r.status] || 0) + 1;
  S.project.counts = { ...counts, total: S.project.items.length };
  updateFixCount();
}

// ---------------------------------------------------------------- runs
let pollTimer = null;
const runWaiters = [];
function startPolling() { if (!pollTimer) pollTimer = setInterval(pollRun, 1200); pollRun(); }
async function pollRun() {
  let data;
  try { data = await api('/api/run?since=' + S.runSince); } catch (_) { return; }
  const run = data.run;
  S.run = run;
  const bar = document.getElementById('runbar');
  if (!run) { bar.classList.add('hidden'); clearInterval(pollTimer); pollTimer = null; return; }
  const active = ['running', 'stopping'].includes(run.state);
  bar.classList.toggle('hidden', !active);
  document.getElementById('runbar-text').textContent = t('run.progress', run.done, run.total);
  const progress = document.getElementById('runbar-progress');
  progress.max = run.total; progress.value = run.done;
  for (const e of run.events) { S.runSince = Math.max(S.runSince, e.at); }
  if (run.events.length && S.project && run.source === S.project.source) {
    for (const e of run.events) {
      const row = S.project.items.find(r => r.id === e.id);
      if (row) { row.status = e.status; row.error = e.error; }
    }
    updateRow(null);
    if (currentView() === 'read') renderReadProgress();
  }
  if (!active) {
    clearInterval(pollTimer); pollTimer = null;
    await loadProject(true);
    while (runWaiters.length) runWaiters.shift()(run);
    if (currentView() === 'read' || currentView() === 'fix') route();
    if (run.state === 'finished' && run.total > 1) toast(t('run.finished', run.done, run.failed));
  }
}
async function startRun(ids, mode, extra = {}) {
  const data = await api('/api/run', { source: S.source, ids, mode, ...extra });
  S.run = data.run; S.runSince = 0;
  startPolling();
  return new Promise(resolve => runWaiters.push(resolve));
}

// ---------------------------------------------------------------- router
function currentView() { return location.hash.replace(/^#\/?/, '').split('/')[0] || 'read'; }
async function route() {
  if (!S.app) return;  // still starting: the start-up code routes once the settings have loaded
  const parts = location.hash.replace(/^#\/?/, '').split('/');
  const view = parts[0] || 'read';
  const arg = parts.length > 1 ? decodeURIComponent(parts.slice(1).join('/')) : null;
  document.querySelectorAll('#tabs a').forEach(a => a.classList.toggle('active', a.dataset.view === view));
  main.className = ['check', 'library'].includes(view) && S.project ? 'wide' : '';
  main.replaceChildren();
  if (view === 'settings') return viewSettings();
  if (!S.project) return viewWelcome();
  if (view === 'check') return viewCheck(arg);
  if (view === 'fix') return viewFix();
  if (view === 'library') return viewLibrary(arg);
  return viewRead();
}
window.addEventListener('hashchange', async () => {
  if (S.dirty) { try { await S.dirty(); } catch (e) { fail(e); } }
  route();
});
window.addEventListener('beforeunload', (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ''; } });

// ---------------------------------------------------------------- folder picker
function pickFolder(onChoose, start) {
  const list = h('ul', { class: 'dirs' });
  const where = h('div', { class: 'mono small' });
  const info = h('div', { class: 'help' });
  const roots = h('div', { class: 'row' });
  let current = null;
  async function go(path) {
    let data;
    try { data = await api('/api/browse' + (path ? '?path=' + enc(path) : '')); } catch (e) { return fail(e); }
    current = data.path; where.textContent = data.path;
    info.textContent = t('browse.images', data.images);
    roots.replaceChildren(...data.roots.map(r => h('button', { class: 'btn small', text: r.name === 'Home' ? t('browse.home') : r.name, onclick: () => go(r.path) })));
    fill(list,
      data.parent ? h('li', { text: '↑ ' + t('browse.up'), onclick: () => go(data.parent) }) : null,
      ...data.dirs.map(d => h('li', { text: '📁 ' + d.name, onclick: () => go(d.path) })));
  }
  modal(t('browse.title'), h('div', { class: 'stack' }, roots, where, list, info),
    [{ label: t('cancel') }, { label: t('browse.choose'), cls: 'primary', action: () => onChoose(current) }]);
  go(start);
}

// ---------------------------------------------------------------- welcome
function viewWelcome() {
  const source = h('input', { type: 'text', placeholder: t(S.app.platform === 'windows' ? 'welcome.placeholderWin' : 'welcome.placeholder') });
  const output = h('input', { type: 'text', placeholder: t('welcome.outputPlaceholder') });
  const open = () => { if (source.value.trim()) openFolder(source.value.trim(), output.value.trim()).catch(fail); };
  source.addEventListener('keydown', e => { if (e.key === 'Enter') open(); });
  const engine = S.app.engine;
  const recent = S.app.recent || [];
  main.appendChild(h('div', { class: 'welcome stack' },
    h('div', { class: 'card stack' },
      h('h1', { text: t('welcome.title') }),
      h('p', { class: 'muted', text: t('welcome.text') }),
      h('div', { class: 'row grow' }, source,
        h('button', { class: 'btn', text: t('browse.button'), onclick: () => pickFolder(p => { source.value = p; }) }),
        h('button', { class: 'btn primary', text: t('welcome.open'), onclick: open })),
      h('details', {}, h('summary', { class: 'muted small', text: t('welcome.outputToggle') }),
        h('div', { class: 'row grow' }, output,
          h('button', { class: 'btn', text: t('browse.button'), onclick: () => pickFolder(p => { output.value = p; }) })),
        h('p', { class: 'help', text: t('welcome.outputHelp') })),
      !engine.found ? h('div', { class: 'notice warn', text: t('welcome.noTesseract') }) : null,
      !S.app.model_ready ? h('div', { class: 'notice' }, t('welcome.noModel'), ' ', h('a', { href: '#/settings', text: t('nav.settings') })) : null),
    recent.length ? h('div', { class: 'card' },
      h('h2', { text: t('welcome.recent') }),
      h('ul', { class: 'recent' }, recent.map(r => h('li', {},
        h('span', { class: 'path mono', text: r.source, onclick: () => openFolder(r.source).catch(fail) }),
        h('button', { class: 'btn small ghost', text: t('welcome.forget'), onclick: async () => {
          S.app.recent = (await api('/api/project/forget', { source: r.source })).recent; renderProjectPick(); route(); } }))))) : null));
  source.focus();
}

// ---------------------------------------------------------------- read
const MODES = ['both', 'model', 'tesseract'];
function modeChooser(value, onChange) {
  const box = h('div', { class: 'modes' });
  for (const mode of MODES) {
    const needsModel = mode !== 'tesseract';
    const disabled = needsModel && !S.app.model_ready;
    const input = h('input', { type: 'radio', name: 'mode-' + Math.random(), value: mode, checked: value === mode, disabled });
    const label = h('label', { class: value === mode ? 'on' : '' }, input,
      h('div', {}, h('div', { text: t('mode.' + mode) }), h('div', { class: 'd', text: disabled ? t('mode.needsModel') : t('mode.' + mode + '.d') })));
    input.addEventListener('change', () => { box.querySelectorAll('label').forEach(l => l.classList.remove('on')); label.classList.add('on'); onChange(mode); });
    box.appendChild(label);
  }
  return box;
}
function languageChooser(selected, onChange) {
  const box = h('div', { class: 'langs' });
  const languages = S.app.engine.languages || [];
  const chosen = new Set(selected);
  const named = languages.filter(l => !chosen.has(l) && I18N.languageName(l) !== l);
  const ordered = [...selected.filter(l => languages.includes(l)), ...named, ...languages.filter(l => !chosen.has(l) && !named.includes(l))];
  for (const lang of ordered) {
    const input = h('input', { type: 'checkbox', checked: chosen.has(lang) });
    const label = h('label', { class: chosen.has(lang) ? 'on' : '', title: lang }, input, I18N.languageName(lang));
    input.addEventListener('change', () => {
      if (input.checked) chosen.add(lang); else chosen.delete(lang);
      if (!chosen.size) { chosen.add(lang); input.checked = true; return toast(t('lang.atLeastOne'), true); }
      label.classList.toggle('on', input.checked);
      onChange([...chosen]);
    });
    box.appendChild(label);
  }
  if (!languages.length) box.appendChild(h('span', { class: 'muted', text: t('lang.none') }));
  return box;
}
let readTable = null;
function viewRead() {
  const p = S.project;
  const settings = S.app.settings;
  let mode = S.app.model_ready ? settings.mode : 'tesseract';
  let languages = settings.languages;
  const selected = new Set();
  const which = h('select', {},
    h('option', { value: 'todo', text: t('read.which.todo') }),
    h('option', { value: 'selected', text: t('read.which.selected') }),
    h('option', { value: 'all', text: t('read.which.all') }));
  const running = S.run && ['running', 'stopping'].includes(S.run.state);
  const start = h('button', { class: 'btn primary', text: t('read.start'), disabled: running, onclick: async () => {
    const rows = S.project.items;
    let ids = which.value === 'todo' ? rows.filter(r => ['new', 'failed', 'empty'].includes(r.status)).map(r => r.id)
      : which.value === 'selected' ? [...selected] : rows.map(r => r.id);
    if (!ids.length) return toast(which.value === 'selected' ? t('read.noneSelected') : t('read.nothingToDo'), true);
    if (which.value !== 'todo' && rows.some(r => ids.includes(r.id) && ['checked', 'draft'].includes(r.status))) {
      if (!confirm(t('read.redoConfirm'))) return;
    }
    try {
      await api('/api/settings', { changes: { mode: mode === 'tesseract' && !S.app.model_ready ? settings.mode : mode, languages } });
      S.app.settings.mode = mode; S.app.settings.languages = languages;
      startRun(ids, mode, { languages });
      route();
    } catch (e) { fail(e); }
  } });
  const stop = h('button', { class: 'btn danger', text: t('read.stop'), onclick: () => api('/api/run/stop', {}).then(() => toast(t('read.stopping'))).catch(fail) });

  const counts = h('div', { class: 'counts', id: 'read-counts' });
  fillCounts(counts);
  main.appendChild(h('div', { class: 'stack' },
    h('div', { class: 'row' },
      h('div', {}, h('h1', { text: p.name }),
        h('div', { class: 'small muted mono', text: p.source }),
        h('div', { class: 'small muted' }, t('read.output') + ' ', h('span', { class: 'mono', text: p.output }), ' ',
          h('button', { class: 'btn small ghost', text: t('read.reveal'), onclick: () => api('/api/reveal', { source: S.source }).catch(fail) }))),
      h('div', { class: 'spacer' }),
      h('button', { class: 'btn', text: t('read.rescan'), onclick: () => loadProject(true).then(route) })),
    h('div', { class: 'small muted', text: t('read.total', p.counts.total) }), counts, pageOrderCard(),
    h('div', { class: 'grid2' },
      h('div', { class: 'card stack' }, h('h2', { text: t('read.how') }), modeChooser(mode, m => { mode = m; })),
      h('div', { class: 'card stack' }, h('h2', { text: t('read.languages') }),
        h('p', { class: 'help', text: t('read.languagesHelp') }),
        languageChooser(languages, l => { languages = l; }),
        h('div', { class: 'row' }, which, running ? stop : start),
        h('div', { id: 'read-progress' }))),
    itemsTable(p.items.filter(r => !S.readFilter || r.status === S.readFilter), selected)));
  renderReadProgress();
}
function pageOrderCard() {
  const p = S.project;
  const clear = p.items.filter(r => r.page_number_clear && r.page_number_suggested).length;
  const issues = p.page_issues || [];
  if (!clear && !issues.length) return null;
  const name = (id) => { const r = p.items.find(x => x.id === id); return r ? itemName(r) : id; };
  const link = (id) => h('a', { href: '#/check/' + enc(id), text: name(id) });
  return h('div', { class: 'card stack' },
    h('h2', { text: t('pn.orderTitle') }),
    issues.length ? h('ul', { class: 'reasons' }, issues.slice(0, 30).map(i => h('li', {},
      i.kind === 'gap'
        ? [t('pn.gap', i.missing[0] === i.missing[1] ? i.missing[0] : `${i.missing[0]}–${i.missing[1]}`), ' ', link(i.after), ' → ', link(i.id)]
        : [t('pn.repeat', i.page_number), ' ', link(i.after), ' / ', link(i.id)]))) : h('p', { class: 'help', text: t('pn.noIssues') }),
    issues.length > 30 ? h('div', { class: 'help', text: t('read.more', issues.length - 30) }) : null,
    h('p', { class: 'help', text: t('pn.orderHelp') }),
    clear ? h('div', {}, h('button', { class: 'btn', text: t('pn.acceptAll', clear), onclick: async () => {
      try { const data = await api('/api/page-numbers/accept', { source: S.source }); S.project = data; toast(t('pn.accepted', data.accepted)); route(); }
      catch (e) { fail(e); } } })) : null);
}
function fillCounts(box) {
  const p = S.project;
  fill(box, ['new', 'draft', 'checked', 'blank', 'failed', 'empty'].filter(s => p.counts[s]).map(s =>
    h('button', { class: 'chip ' + s + (S.readFilter === s ? ' on' : ''), text: `${t('status.' + s)} ${p.counts[s]}`,
      onclick: () => { S.readFilter = S.readFilter === s ? null : s; route(); } })));
}
function itemsTable(rows, selected) {
  const limit = 1500;
  const all = h('input', { type: 'checkbox', title: t('read.selectAll'), onchange: () => {
    tbody.querySelectorAll('input').forEach(i => { i.checked = all.checked; });
    rows.forEach(r => all.checked ? selected.add(r.id) : selected.delete(r.id));
  } });
  const tbody = h('tbody', {}, rows.slice(0, limit).map(r => h('tr', { 'data-id': r.id },
    h('td', {}, h('input', { type: 'checkbox', onchange: (e) => e.target.checked ? selected.add(r.id) : selected.delete(r.id) })),
    h('td', { class: 'name', onclick: () => { location.hash = (['failed', 'empty'].includes(r.status) ? '#/fix' : '#/check/' + enc(r.id)); } },
      itemName(r), r.source_changed ? h('span', { class: 'chip failed', text: t('read.changed'), title: t('read.changedHelp') }) : null,
      r.pending_result ? h('span', { class: 'chip draft', text: t('read.pending') }) : null),
    h('td', { class: 'st' }, chip(r.status)),
    h('td', {}, pageChip(r)),
    h('td', {}, refChip(r)),
    h('td', { class: 'muted small', text: r.words ? r.words : '' }))));
  readTable = tbody;
  return h('div', { class: 'table-wrap' }, h('table', { class: 'items' },
    h('thead', {}, h('tr', {}, h('th', {}, all), h('th', { text: t('table.name') }), h('th', { text: t('table.status') }),
      h('th', { text: t('table.pageNumber') }), h('th', { text: t('table.reference') }), h('th', { text: t('table.words') }))), tbody),
    rows.length > limit ? h('div', { class: 'help', text: t('read.more', rows.length - limit) }) : null);
}
function renderReadProgress() {
  const box = document.getElementById('read-progress');
  if (!box) return;
  const run = S.run;
  box.replaceChildren();
  if (run && run.source === S.source) {
    const active = ['running', 'stopping'].includes(run.state);
    box.appendChild(h('div', { class: 'notice' + (run.failed ? ' warn' : '') },
      active ? t('run.progress', run.done, run.total) : t('run.finished', run.done, run.failed),
      active ? h('progress', { max: run.total, value: run.done}) : null,
      run.running?.length ? h('div', { class: 'small muted', text: t('run.now', run.running.join(', ')) }) : null));
  }
  const counts = document.getElementById('read-counts');
  if (counts && S.project) fillCounts(counts);
  if (readTable && S.project) {
    for (const tr of readTable.querySelectorAll('tr')) {
      const row = S.project.items.find(r => r.id === tr.dataset.id);
      const cell = tr.querySelector('td.st');
      if (row && cell && !cell.firstChild?.classList.contains(row.status)) cell.replaceChildren(chip(row.status));
    }
  }
}

// ---------------------------------------------------------------- check
function nextId(fromId, direction = 1) {
  const items = S.project.items;
  let i = items.findIndex(r => r.id === fromId);
  while (true) {
    i += direction;
    if (i < 0 || i >= items.length) return null;
    const r = items[i];
    if (!S.onlyUnchecked || r.status === 'draft' || r.pending_result) return r.id;
  }
}
function viewer(id) {
  const img = h('img', { src: imageUrl(id, 2600), alt: '', draggable: false });
  const box = h('div', {}, img);
  box.style.position = 'relative';
  const stage = h('div', { class: 'stage' }, box);
  const label = h('span', { class: 'label' });
  let zoom = null, rotate = 0;
  function layout() {
    if (!img.naturalWidth) return;
    const turned = rotate % 180 !== 0;
    const w = turned ? img.naturalHeight : img.naturalWidth, hgt = turned ? img.naturalWidth : img.naturalHeight;
    if (zoom === null) zoom = Math.min((stage.clientWidth - 16) / w, (stage.clientHeight - 16) / hgt, 1.5);
    box.style.width = (w * zoom) + 'px'; box.style.height = (hgt * zoom) + 'px'; box.style.margin = 'auto';
    img.style.position = 'absolute'; img.style.left = '50%'; img.style.top = '50%';
    img.style.width = (img.naturalWidth * zoom) + 'px'; img.style.height = (img.naturalHeight * zoom) + 'px';
    img.style.transform = `translate(-50%, -50%) rotate(${rotate}deg)`;
    label.textContent = Math.round(zoom * 100) + '%';
  }
  img.addEventListener('load', layout);
  const set = (z) => { zoom = Math.max(0.05, Math.min(6, z)); layout(); };
  stage.addEventListener('wheel', (e) => { if (e.ctrlKey || e.metaKey) { e.preventDefault(); set(zoom * (e.deltaY < 0 ? 1.1 : 0.9)); } }, { passive: false });
  let drag = null;
  stage.addEventListener('mousedown', (e) => { drag = { x: e.clientX, y: e.clientY, l: stage.scrollLeft, t: stage.scrollTop }; stage.classList.add('dragging'); });
  window.addEventListener('mouseup', () => { drag = null; stage.classList.remove('dragging'); });
  stage.addEventListener('mousemove', (e) => { if (drag) { stage.scrollLeft = drag.l - (e.clientX - drag.x); stage.scrollTop = drag.t - (e.clientY - drag.y); } });
  const tools = h('div', { class: 'tools' },
    h('button', { class: 'btn small', text: t('view.fit'), onclick: () => { zoom = null; layout(); } }),
    h('button', { class: 'btn small', text: '−', onclick: () => set(zoom / 1.25) }),
    h('button', { class: 'btn small', text: '+', onclick: () => set(zoom * 1.25) }),
    h('button', { class: 'btn small', text: '100%', onclick: () => set(1) }),
    h('button', { class: 'btn small', text: t('view.rotateShort'), title: t('view.rotate'), onclick: () => { rotate = (rotate + 90) % 360; zoom = null; layout(); } }),
    h('button', { class: 'btn small', text: t('view.open'), onclick: () => window.open(imageUrl(id, 4000), '_blank') }),
    label);
  new ResizeObserver(() => { if (zoom !== null) layout(); }).observe(stage);
  return h('div', { class: 'viewer' }, tools, stage);
}
async function viewCheck(id) {
  if (!id) {
    const first = S.project.items.find(r => r.status === 'draft' || r.pending_result) || S.project.items.find(r => ['checked', 'blank'].includes(r.status));
    if (!first) { main.className = ''; main.appendChild(h('div', { class: 'card' }, h('h2', { text: t('check.nothing') }), h('p', { class: 'muted', text: t('check.nothingHelp') }))); return; }
    location.replace('#/check/' + enc(first.id)); return;
  }
  let item;
  try { item = await api(`/api/item?source=${enc(S.source)}&id=${enc(id)}`); } catch (e) { fail(e); main.className = ''; return; }
  updateRow(item.summary);
  const editor = h('textarea', { class: 'editor', spellcheck: false });
  editor.value = item.body;
  let saved = item.body;
  const setDirty = () => { S.dirty = editor.value !== saved ? () => save() : null; };
  editor.addEventListener('input', setDirty);
  async function save(status) {
    const data = await api('/api/item/save', { source: S.source, id, body: editor.value, status });
    saved = editor.value; S.dirty = null; updateRow(data.summary);
    return data;
  }
  const go = (target) => { if (target) location.hash = '#/check/' + enc(target); else toast(t('check.end')); };
  async function checkedNext() {
    try { await save('checked'); toast(t('check.saved')); go(nextId(id)); } catch (e) { fail(e); }
  }
  const panes = {};
  const tabs = h('div', { class: 'subtabs' });
  const paneBox = h('div', { class: 'stack' });
  function addTab(key, label, build) {
    const button = h('button', { text: label, onclick: () => show(key) });
    tabs.appendChild(button); panes[key] = { button, build };
  }
  function show(key) {
    for (const [k, p] of Object.entries(panes)) p.button.classList.toggle('active', k === key);
    paneBox.replaceChildren(panes[key].build());
  }
  const adopt = (which) => h('button', { class: 'btn small', text: t('check.useThis'), onclick: async () => {
    if (editor.value !== saved && !confirm(t('check.replaceConfirm'))) return;
    try { const data = await api('/api/item/adopt', { source: S.source, id, which }); S.dirty = null; updateRow(data.summary); route(); } catch (e) { fail(e); }
  } });
  addTab('edit', t('check.tab.edit'), () => editor);
  addTab('preview', t('check.tab.preview'), () => renderMarkdown(editor.value));
  if (item.tesseract) addTab('tesseract', 'Tesseract', () => h('div', { class: 'stack' },
    h('div', { class: 'row small muted' },
      item.tesseract.mean_engine_confidence != null ? t('check.confidence', Math.round(item.tesseract.mean_engine_confidence)) : null,
      item.tesseract.rotation_clockwise ? ' · ' + t('check.rotated', item.tesseract.rotation_clockwise) : null,
      h('span', { class: 'spacer' }), item.tesseract.text ? adopt('tesseract') : null),
    h('div', { class: 'readonly', text: item.tesseract.text || t('check.noText') })));
  if (item.model) addTab('model', t('check.tab.model'), () => h('div', { class: 'stack' },
    h('div', { class: 'row small muted' }, item.model.model || '', item.model.elapsed_seconds ? ` · ${item.model.elapsed_seconds}s` : '',
      h('span', { class: 'spacer' }), item.model.text ? adopt('model') : null),
    item.model.error ? h('div', { class: 'notice bad', text: I18N.server(item.model.error) }) : null,
    item.model.text ? h('div', { class: 'readonly', text: item.model.text }) : null));
  if (item.pending) addTab('pending', t('check.tab.pending'), () => h('div', { class: 'stack' },
    h('div', { class: 'row small muted' }, t('check.pendingHelp'), h('span', { class: 'spacer' }), adopt('pending')),
    h('div', { class: 'readonly', text: item.pending.text })));

  // References
  const refBox = h('div', { class: 'stack' });
  function renderRefs() {
    const r = item.reference;
    const input = h('input', { type: 'text', placeholder: t('ref.placeholder'), value: r.value || '' });
    const forward = h('input', { type: 'checkbox' });
    const setRef = async (value, fwd) => {
      try {
        item = await api('/api/item/reference', { source: S.source, id, reference: value, forward: fwd });
        await loadProject(); updateRow(item.summary); renderRefs(); toast(value ? t('ref.saved') : t('ref.cleared'));
      } catch (e) { fail(e); }
    };
    fill(refBox,
      h('div', { class: 'section-title', text: t('ref.title') }),
      r.value ? h('div', { class: 'row' }, h('span', { class: 'chip ref' + (r.state === 'inherited' ? ' inherited' : ''), text: r.value }),
        h('span', { class: 'small muted', text: r.state === 'inherited' ? t('ref.inheritedFrom', r.from) : t('ref.confirmed') }),
        h('button', { class: 'btn small ghost', text: t('ref.clear'), onclick: () => setRef('', false) })) : null,
      item.reference_candidates.length ? h('div', { class: 'row small' }, h('span', { class: 'muted', text: t('ref.found') }),
        h('div', { class: 'chips' }, item.reference_candidates.map(c => h('button', { class: 'chip ref', text: c.label, title: t('ref.useCandidate'),
          onclick: () => { input.value = c.label; } })))) : null,
      h('div', { class: 'row grow' }, input,
        h('button', { class: 'btn small', text: t('ref.set'), onclick: () => setRef(input.value, forward.checked) })),
      h('label', { class: 'row small' }, forward, t('ref.forward')),
      item.catalogue_matches.length ? h('div', { class: 'small' }, item.catalogue_matches.map(m => h('div', {},
        h('b', { text: m.reference }), ' — ', m.title, m.date ? ` (${m.date})` : ''))) : null,
      item.catalogue_suggestions.length ? h('div', { class: 'stack small' }, h('div', { class: 'muted', text: t('ref.suggestions') }),
        item.catalogue_suggestions.map(m => h('div', { class: 'row' },
          h('button', { class: 'btn small', text: t('ref.use'), onclick: () => { input.value = m.reference; } }),
          h('span', {}, h('b', { text: m.reference }), ' — ', m.title, m.date ? ` (${m.date})` : '',
            m.printed_reference ? h('span', { class: 'muted', text: ' · ' + t('ref.printed') }) : null)))) : null,
      !item.has_catalogue ? h('div', { class: 'help' }, t('ref.noCatalogue'), ' ', h('a', { href: '#/library', text: t('nav.library') })) : null);
  }
  renderRefs();

  const pnBox = h('div', { class: 'stack' });
  function renderPageNumber() {
    const pn = item.page_number || {};
    const input = h('input', { type: 'text', placeholder: t('pn.placeholder'), value: pn.value || pn.suggested || '', size: 8 });
    const setPn = async (value) => {
      try {
        item = await api('/api/item/page-number', { source: S.source, id, value });
        updateRow(item.summary); renderPageNumber(); toast(value ? t('pn.saved') : t('pn.cleared'));
      } catch (e) { fail(e); }
    };
    const candidates = (pn.detected?.candidates || []).filter(c => c.witness);
    fill(pnBox,
      h('div', { class: 'section-title', text: t('pn.title') }),
      pn.value ? h('div', { class: 'row' }, h('span', { class: 'chip pn', text: pn.value }), h('span', { class: 'small muted', text: t('pn.confirmed') }),
        h('button', { class: 'btn small ghost', text: t('ref.clear'), onclick: () => setPn('') })) :
      pn.suggested ? h('div', { class: 'small' }, t(pn.clear ? 'pn.suggestedClear' : 'pn.suggestedUnsure', pn.suggested),
        pn.from_text && pn.from_text === pn.suggested ? h('span', { class: 'muted', text: ' · ' + t('pn.inText') }) : null) :
      h('div', { class: 'small muted', text: pn.detected?.status === 'unavailable' ? t('pn.unavailable') : t('pn.none') }),
      candidates.length && !pn.value ? h('div', { class: 'row' }, candidates.map(c => h('img', { class: 'witness', alt: c.value, title: c.value,
        src: `/media/witness?source=${enc(S.source)}&name=${enc(c.witness)}` }))) : null,
      h('div', { class: 'row' }, input, h('button', { class: 'btn small', text: t('ref.set'), onclick: () => setPn(input.value) })));
  }
  renderPageNumber();

  const reasons = [...(item.tesseract?.review_reasons || []), ...item.warnings.filter(w => !(item.tesseract?.review_reasons || []).includes(w))];
  // Only useful when the transcription is Tesseract's own reading.
  const lowWords = item.fields.engine === 'tesseract' ? (item.tesseract?.low_confidence_words || []) : [];
  const s = item.summary;
  const rereadMenu = h('div', { class: 'items hidden' },
    ...[['both', null], ['model', null], ['tesseract', null], ['both', 90], ['both', 180], ['both', 270]]
      .filter(([m]) => m === 'tesseract' || S.app.model_ready)
      .map(([m, rot]) => h('button', { text: t('mode.' + m) + (rot ? ' · ' + t('check.rotate', rot) : ''), onclick: () => reread(m, rot) })));
  async function reread(mode, rotation) {
    rereadMenu.classList.add('hidden');
    if (S.dirty) await save();
    const status = h('span', { class: 'small muted', text: t('check.reading') });
    foot.appendChild(status);
    try { await startRun([id], mode, rotation ? { rotation } : {}); route(); } catch (e) { status.remove(); fail(e); }
  }
  const only = h('input', { type: 'checkbox', checked: S.onlyUnchecked, onchange: () => {
    S.onlyUnchecked = only.checked; localStorage.setItem('copyist.onlyUnchecked', only.checked ? '1' : '0'); } });
  const foot = h('div', { class: 'foot' },
    h('button', { class: 'btn ok', onclick: checkedNext }, t('check.checkedNext'), h('span', { class: 'kbd', text: MOD + '↵' })),
    h('button', { class: 'btn', onclick: () => save().then(() => toast(t('check.saved'))).catch(fail) }, t('check.save'), h('span', { class: 'kbd', text: MOD + 'S' })),
    h('button', { class: 'btn', text: t('check.blank'), onclick: async () => { editor.value = ''; try { await save('blank'); go(nextId(id)); } catch (e) { fail(e); } } }),
    h('div', { class: 'menu' }, h('button', { class: 'btn', text: t('check.reread') + ' ▾', onclick: () => rereadMenu.classList.toggle('hidden') }), rereadMenu));
  const side = h('div', { class: 'side' },
    h('div', { class: 'head stack' },
      h('div', { class: 'row' },
        h('button', { class: 'btn small', text: '←', title: t('check.prev'), onclick: () => go(nextId(id, -1)) }),
        h('div', { class: 'title', text: itemName(s) }),
        h('span', { class: 'spacer' }),
        chip(s.status),
        h('span', { class: 'small muted', text: `${item.position} / ${item.total}` }),
        h('button', { class: 'btn small', text: '→', title: t('check.next'), onclick: () => go(nextId(id)) })),
      h('label', { class: 'row small muted' }, only, t('check.onlyUnchecked'))),
    h('div', { class: 'body' },
      s.source_changed ? h('div', { class: 'notice warn', text: t('check.sourceChanged') }) : null,
      item.pending ? h('div', { class: 'notice' }, t('check.pendingNotice'), ' ', h('button', { class: 'btn small', text: t('check.compare'), onclick: () => show('pending') })) : null,
      item.error && s.status !== 'draft' ? h('div', { class: 'notice bad', text: I18N.server(item.error) }) : null,
      tabs, paneBox,
      reasons.length ? h('div', {}, h('div', { class: 'section-title', text: t('check.reasons') }), h('ul', { class: 'reasons' }, reasons.map(r => h('li', { text: I18N.server(r) })))) : null,
      lowWords.length ? h('div', {}, h('div', { class: 'section-title', text: t('check.lowWords') }), h('div', { class: 'chips' }, lowWords.slice(0, 60).map(w => h('span', { class: 'chip', text: w })))) : null,
      pnBox,
      refBox,
      item.file ? h('div', { class: 'help mono', text: item.file }) : null),
    foot);
  main.appendChild(h('div', { class: 'check' }, viewer(id), side));
  show(item.pending && !item.body ? 'pending' : 'edit');
  editor.focus();
  checkKeys = (e) => {
    const mod = e.metaKey || e.ctrlKey;
    if (mod && e.key === 's') { e.preventDefault(); save().then(() => toast(t('check.saved'))).catch(fail); }
    else if (mod && e.key === 'Enter') { e.preventDefault(); checkedNext(); }
    else if (e.altKey && e.key === 'ArrowRight') { e.preventDefault(); go(nextId(id)); }
    else if (e.altKey && e.key === 'ArrowLeft') { e.preventDefault(); go(nextId(id, -1)); }
  };
}
let checkKeys = null;
document.addEventListener('keydown', (e) => { if (currentView() === 'check' && checkKeys) checkKeys(e); });

// ---------------------------------------------------------------- fix
function viewFix() {
  const rows = S.project.items.filter(r => ['failed', 'empty'].includes(r.status));
  const head = h('div', { class: 'row' }, h('h1', { text: t('fix.title') }), h('span', { class: 'spacer' }));
  if (!rows.length) {
    main.appendChild(h('div', { class: 'stack' }, head, h('div', { class: 'card' }, h('p', { text: t('fix.nothing') }))));
    return;
  }
  const modeSel = h('select', {}, MODES.filter(m => m === 'tesseract' || S.app.model_ready).map(m => h('option', { value: m, text: t('mode.' + m) })));
  head.append(modeSel, h('button', { class: 'btn primary', text: t('fix.retryAll', rows.length), onclick: () => startRun(rows.map(r => r.id), modeSel.value).catch(fail) }));
  main.appendChild(h('div', { class: 'stack' }, head, h('p', { class: 'muted', text: t('fix.help') }),
    h('div', { class: 'cards' }, rows.map(r => {
      const rot = h('select', { class: 'small' }, [0, 90, 180, 270].map(d => h('option', { value: d, text: d ? t('check.rotate', d) : t('fix.noRotate') })));
      return h('div', { class: 'card fixcard' },
        h('img', { src: imageUrl(r.id, 600), alt: '', loading: 'lazy', onclick: () => showImage(r.id) }),
        h('div', { class: 'name', text: itemName(r) }), chip(r.status),
        h('div', { class: 'err', text: I18N.server(r.error || '') }),
        h('div', { class: 'row' }, rot,
          h('button', { class: 'btn small', text: t('fix.retry'), onclick: () => startRun([r.id], modeSel.value, +rot.value ? { rotation: +rot.value } : {}).catch(fail) })),
        h('div', { class: 'row'},
          h('button', { class: 'btn small', text: t('fix.type'), onclick: () => { location.hash = '#/check/' + enc(r.id); } }),
          h('button', { class: 'btn small', text: t('check.blank'), onclick: async () => {
            try { const d = await api('/api/item/save', { source: S.source, id: r.id, body: '', status: 'blank' }); updateRow(d.summary); route(); } catch (e) { fail(e); } } })));
    }))));
}

// ---------------------------------------------------------------- library
async function viewLibrary(selectedId) {
  const p = S.project;
  const query = h('input', { type: 'search', placeholder: t('lib.search'), value: S.libQuery || '' });
  const statusSel = h('select', {}, h('option', { value: '', text: t('lib.allStatus') }),
    ['checked', 'draft', 'blank'].map(s => h('option', { value: s, text: t('status.' + s), selected: S.libStatus === s })));
  const refs = [...new Set(p.items.map(r => r.reference).filter(Boolean))].sort();
  const refSel = h('select', {}, h('option', { value: '', text: t('lib.allRefs') }), refs.map(r => h('option', { value: r, text: r, selected: S.libRef === r })));
  const results = h('div', { class: 'results' });
  const reader = h('div', { class: 'reader' });
  async function search() {
    S.libQuery = query.value; S.libStatus = statusSel.value; S.libRef = refSel.value;
    let data;
    try { data = await api(`/api/search?source=${enc(S.source)}&q=${enc(query.value)}`); } catch (e) { return fail(e); }
    const rows = data.results.filter(r => (!statusSel.value || r.status === statusSel.value) && (!refSel.value || r.reference === refSel.value));
    results.replaceChildren(...rows.map(r => h('div', { class: 'result' + (r.id === selectedId ? ' active' : ''), onclick: () => { location.hash = '#/library/' + enc(r.id); } },
      h('div', { class: 'row' }, h('span', { class: 'n', text: itemName(r) }), h('span', { class: 'spacer' }),
        r.page_number ? h('span', { class: 'chip pn', text: r.page_number }) : null,
        r.reference ? h('span', { class: 'chip ref', text: r.reference }) : null),
      h('div', { class: 's', text: r.snippet }))));
    if (!rows.length) results.appendChild(h('div', { class: 'result muted', text: p.counts.draft + p.counts.checked ? t('lib.noResults') : t('lib.empty') }));
    if (!selectedId && rows.length) { selectedId = rows[0].id; showItem(rows[0].id); results.firstChild.classList.add('active'); }
  }
  async function showItem(id) {
    let item;
    try { item = await api(`/api/item?source=${enc(S.source)}&id=${enc(id)}`); } catch (e) { return fail(e); }
    const s = item.summary;
    const match = item.catalogue_matches[0];
    fill(reader,
      h('div', { class: 'meta' }, h('h2', { text: itemName(s) }), chip(s.status),
        pageChip(s), s.reference ? h('span', { class: 'chip ref', text: s.reference }) : null,
        match ? h('span', { class: 'small muted', text: match.title + (match.date ? ` (${match.date})` : '') }) : null,
        h('span', { class: 'spacer' }),
        h('button', { class: 'btn small', text: t('lib.edit'), onclick: () => { location.hash = '#/check/' + enc(id); } })),
      h('img', { class: 'thumb', src: imageUrl(id, 800), alt: '', onclick: () => showImage(id) }),
      renderMarkdown(item.body || ''),
      h('div', { class: 'help mono', text: item.file || '' }));
  }
  query.addEventListener('input', debounce(search, 250));
  statusSel.addEventListener('change', search); refSel.addEventListener('change', search);

  const catalogue = p.catalogue;
  const file = h('input', { type: 'file', accept: '.csv,.tsv,.txt', class: 'hidden', onchange: async () => {
    const f = file.files[0]; if (!f) return;
    try {
      const data = await api('/api/catalogue/import', { source: S.source, name: f.name, content: await f.text() });
      toast(t('cat.imported', data.catalogue.count)); await loadProject(); route();
    } catch (e) { fail(e); }
  } });
  const checkedOnly = h('input', { type: 'checkbox' });
  const exportAs = async (format) => {
    try {
      const data = await api('/api/export', { source: S.source, format, statuses: checkedOnly.checked ? ['checked'] : null });
      toast(t('lib.exported', data.count));
      window.location.href = `/media/export?source=${enc(S.source)}&name=${enc(data.name)}`;
    } catch (e) { fail(e); }
  };
  const list = h('div', { class: 'list' },
    h('div', { class: 'filters' }, query, h('div', { class: 'row' }, statusSel, refSel),
      h('details', {}, h('summary', { class: 'small muted', text: t('lib.export') }),
        h('div', { class: 'row' }, ['md', 'txt', 'csv', 'json'].map(f => h('button', { class: 'btn small', text: t('lib.format.' + f), onclick: () => exportAs(f) }))),
        h('label', { class: 'row small' }, checkedOnly, t('lib.checkedOnly'))),
      h('details', {}, h('summary', { class: 'small muted', text: catalogue ? t('cat.loaded', catalogue.name, catalogue.count) : t('cat.title') }),
        h('p', { class: 'help', text: t('cat.help') }),
        h('div', { class: 'row' }, file,
          h('button', { class: 'btn small', text: catalogue ? t('cat.replace') : t('cat.import'), onclick: () => file.click() }),
          catalogue ? h('button', { class: 'btn small', text: t('cat.browse'), onclick: browseCatalogue }) : null,
          catalogue ? h('button', { class: 'btn small danger', text: t('cat.remove'), onclick: async () => {
            if (!confirm(t('cat.removeConfirm'))) return;
            await api('/api/catalogue/remove', { source: S.source }); await loadProject(); route(); } }) : null))),
    results);
  main.appendChild(h('div', { class: 'library' }, list, reader));
  await search();
  if (selectedId) showItem(selectedId);
}
async function browseCatalogue() {
  const q = h('input', { type: 'search', placeholder: t('lib.search') });
  const list = h('div', { class: 'stack small' });
  const load = async () => {
    const data = await api(`/api/catalogue?source=${enc(S.source)}&q=${enc(q.value)}`);
    list.replaceChildren(h('div', { class: 'muted', text: t('cat.count', data.total) }),
      ...data.entries.map(e => h('div', {}, h('b', { class: 'mono', text: e.reference }), ' — ', e.title, e.date ? ` (${e.date})` : '',
        e.description ? h('div', { class: 'muted', text: e.description }) : null)));
  };
  q.addEventListener('input', debounce(load, 250));
  modal(t('cat.title'), h('div', { class: 'stack' }, q, list), [{ label: t('close') }]);
  load();
}

// ---------------------------------------------------------------- settings
function viewSettings() {
  const st = S.app.settings;
  const presets = S.app.presets;
  const field = (label, control, help) => h('label', { class: 'field' }, h('span', { text: label }), control, help ? h('span', { class: 'help', text: help }) : null);
  const presetSel = h('select', {}, presets.map(p => h('option', { value: p.id, text: I18N.presetLabel(p), selected: p.id === st.preset })));
  const baseUrl = h('input', { type: 'text', value: st.base_url || '', placeholder: 'https://…/v1' });
  const key = h('input', { type: 'password', autocomplete: 'off', placeholder: st.api_key_set ? t('set.keySaved') : st.api_key_from_env ? t('set.keyEnv', st.key_env) : t('set.keyNone') });
  const model = h('input', { type: 'text', value: st.model || '', list: 'model-list', placeholder: t('set.modelPlaceholder') });
  const modelList = h('datalist', { id: 'model-list' });
  const effort = h('select', {}, ['low', 'medium', 'high', 'xhigh', 'max'].map(e => h('option', { value: e, text: t('effort.' + e), selected: e === st.effort })));
  const testOut = h('div');
  const urlField = field(t('set.baseUrl'), baseUrl, t('set.baseUrlHelp'));
  const keyField = field(t('set.key'), h('div', { class: 'row grow' }, key,
    st.api_key_set ? h('button', { class: 'btn small', text: t('set.keyRemove'), onclick: async () => { await saveModel({ api_key: '' }); } }) : null), t('set.keyHelp'));
  const modelField = field(t('set.model'), h('div', { class: 'row grow' }, model, modelList,
    h('button', { class: 'btn small', text: t('set.loadModels'), onclick: async () => {
      try { await saveModel(); const data = await api('/api/model/list', {}); modelList.replaceChildren(...data.models.map(m => h('option', { value: m })));
        toast(t('set.modelsLoaded', data.models.length)); model.focus(); } catch (e) { fail(e); } } })), t('set.modelHelp'));
  const effortField = field(t('set.effort'), effort, t('set.effortHelp'));
  const reasoning = h('select', {}, ['auto', 'service', 'none', 'low', 'medium', 'high'].map(r => h('option', { value: r, text: t('reasoning.' + r), selected: r === (st.reasoning || 'auto') })));
  const reasoningField = field(t('set.reasoning'), reasoning, t('set.reasoningHelp'));
  const privacy = h('div', { class: 'notice' });
  function refresh() {
    const p = presets.find(x => x.id === presetSel.value);
    const none = p.provider === 'none';
    urlField.classList.toggle('hidden', none || p.provider === 'anthropic');
    keyField.classList.toggle('hidden', none || p.local);
    modelField.classList.toggle('hidden', none);
    effortField.classList.toggle('hidden', p.provider !== 'anthropic');
    reasoningField.classList.toggle('hidden', p.provider !== 'openai');
    privacy.textContent = none ? t('set.privacyNone') : p.local ? t('set.privacyLocal') : t('set.privacyCloud');
    privacy.className = 'notice' + (none || p.local ? ' ok' : '');
  }
  presetSel.addEventListener('change', () => {
    const p = presets.find(x => x.id === presetSel.value);
    baseUrl.value = p.base_url || ''; model.value = p.model || ''; key.value = '';
    refresh();
  });
  async function saveModel(extra = {}) {
    const changes = { preset: presetSel.value, base_url: baseUrl.value.trim(), model: model.value.trim(), effort: effort.value, reasoning: reasoning.value, ...extra };
    if (key.value.trim()) changes.api_key = key.value.trim();
    const data = await api('/api/settings', { changes });
    S.app.settings = data.settings; S.app.model_ready = data.model_ready;
    if ('api_key' in extra || key.value) { key.value = ''; key.placeholder = data.settings.api_key_set ? t('set.keySaved') : t('set.keyNone'); }
    return data;
  }
  const modelCard = h('div', { class: 'card stack' }, h('h2', { text: t('set.modelTitle') }),
    h('p', { class: 'help', text: t('set.modelIntro') }),
    field(t('set.service'), presetSel), urlField, keyField, modelField, effortField, reasoningField, privacy,
    h('div', { class: 'row' },
      h('button', { class: 'btn primary', text: t('save'), onclick: () => saveModel().then(() => toast(t('set.saved'))).catch(fail) }),
      h('button', { class: 'btn', text: t('set.test'), onclick: async () => {
        testOut.replaceChildren(h('span', { class: 'muted', text: t('set.testing') }));
        try {
          await saveModel();
          const r = await api('/api/model/test', {});
          testOut.replaceChildren(h('div', { class: 'notice ' + (r.reads_images ? 'ok' : 'warn'),
            text: (r.reads_images ? t('set.testOk', r.model, r.elapsed_seconds) : t('set.testNoVision', r.reply)) }));
        } catch (e) { testOut.replaceChildren(h('div', { class: 'notice bad', text: I18N.server(e.message) })); }
      } })), testOut);
  refresh();

  // Reading defaults
  let mode = st.mode, languages = st.languages;
  const workers = h('input', { type: 'number', min: 1, max: 8, value: st.workers });
  const side = h('input', { type: 'number', min: 512, max: 8000, step: 100, value: st.max_image_side });
  const timeout = h('input', { type: 'number', min: 30, max: 3600, value: st.timeout });
  const detectPn = h('input', { type: 'checkbox', checked: st.detect_page_numbers });
  const readCard = h('div', { class: 'card stack' }, h('h2', { text: t('set.readTitle') }),
    field(t('set.mode'), modeChooser(mode, m => { mode = m; })),
    field(t('read.languages'), languageChooser(languages, l => { languages = l; }), t('read.languagesHelp')),
    languageDownloader(),
    h('div', { class: 'grid2' }, field(t('set.workers'), workers, t('set.workersHelp')), field(t('set.imageSide'), side, t('set.imageSideHelp'))),
    field(t('set.timeout'), timeout),
    h('label', { class: 'row' }, detectPn, t('set.detectPn')), h('p', { class: 'help', text: t('set.detectPnHelp') }),
    h('div', {}, h('button', { class: 'btn primary', text: t('save'), onclick: () => saveSettings({ mode, languages, workers: +workers.value, max_image_side: +side.value, timeout: +timeout.value, detect_page_numbers: detectPn.checked }) })));

  // References
  const patterns = h('textarea', { rows: 4, class: 'mono', placeholder: t('set.patternsPlaceholder') });
  patterns.value = st.reference_patterns || '';
  const sample = h('textarea', { rows: 3, placeholder: t('set.patternsSample') });
  const found = h('div', { class: 'chips' });
  const test = debounce(async () => {
    try {
      const r = await api('/api/references/test', { text: sample.value, patterns: patterns.value });
      found.replaceChildren(...(r.references.length ? r.references.map(x => h('span', { class: 'chip ref', text: x.label })) : [h('span', { class: 'muted small', text: t('set.patternsNone') })]));
    } catch (e) { found.replaceChildren(h('span', { class: 'notice bad', text: I18N.server(e.message) })); }
  }, 300);
  patterns.addEventListener('input', test); sample.addEventListener('input', test);
  const refCard = h('div', { class: 'card stack' }, h('h2', { text: t('set.refTitle') }),
    h('p', { class: 'help', text: t('set.refHelp') }),
    field(t('set.patterns'), patterns, t('set.patternsHelp')),
    field(t('set.patternsTry'), sample), found,
    h('div', {}, h('button', { class: 'btn primary', text: t('save'), onclick: () => saveSettings({ reference_patterns: patterns.value }) })));

  // Prompt
  const prompt = h('textarea', { rows: 12, class: 'mono' });
  prompt.value = st.prompt || st.default_prompt;
  const promptCard = h('div', { class: 'card stack' }, h('h2', { text: t('set.promptTitle') }),
    h('p', { class: 'help', text: t('set.promptHelp') }), prompt,
    h('div', { class: 'row' },
      h('button', { class: 'btn primary', text: t('save'), onclick: () => saveSettings({ prompt: prompt.value.trim() === st.default_prompt.trim() ? '' : prompt.value }) }),
      h('button', { class: 'btn', text: t('set.promptReset'), onclick: () => { prompt.value = st.default_prompt; } })));

  const uiLang = h('select', {}, ['auto', 'en', 'zh'].map(l => h('option', { value: l, text: t('ui.' + l), selected: st.ui_language === l })));
  uiLang.addEventListener('change', async () => { await saveSettings({ ui_language: uiLang.value }); await loadState(); route(); });
  const e = S.app.engine;
  const aboutCard = h('div', { class: 'card stack' }, h('h2', { text: t('set.about') }),
    field(t('set.uiLanguage'), uiLang),
    h('div', { class: 'small' },
      h('div', { text: `Copyist ${S.app.version}` }),
      h('div', { text: e.found ? `Tesseract: ${e.version} · ${t('set.langCount', e.languages.length)}` : t('welcome.noTesseract') }),
      h('div', { text: `${t('set.heic')}: ${S.app.heic ? '✓' : '–'} · PDF: ${S.app.pdf ? '✓' : '–'}` })),
    h('div', {}, h('button', { class: 'btn small', text: t('set.recheck'), onclick: async () => {
      S.app = await api('/api/state?refresh=1'); route(); } })));
  main.appendChild(h('div', { class: 'stack' }, h('h1', { text: t('nav.settings') }), modelCard, readCard, refCard, promptCard, aboutCard));
}
function languageDownloader() {
  const e = S.app.engine;
  if (!e.found || !(e.downloadable || []).length) return null;
  const named = (code) => I18N.languageName(code);
  const codes = [...e.downloadable].sort((a, b) => (named(a) === a) - (named(b) === b) || named(a).localeCompare(named(b)));
  const select = h('select', {}, codes.map(c => h('option', { value: c, text: named(c) })));
  const status = h('span', { class: 'small muted' });
  const button = h('button', { class: 'btn', text: t('lang.download'), onclick: async () => {
    button.disabled = true; status.textContent = t('lang.downloading');
    try {
      const data = await api('/api/languages/download', { code: select.value });
      S.app.engine = data.engine; toast(t('lang.downloaded', named(select.value))); route();
    } catch (err) { fail(err); status.textContent = ''; button.disabled = false; }
  } });
  return h('label', { class: 'field' }, h('span', { text: t('lang.add') }), h('div', { class: 'row' }, select, button, status),
    h('span', { class: 'help', text: t('lang.addHelp') }));
}
async function saveSettings(changes) {
  try {
    const data = await api('/api/settings', { changes });
    S.app.settings = data.settings; S.app.model_ready = data.model_ready;
    toast(t('set.saved'));
  } catch (e) { fail(e); }
}

// ---------------------------------------------------------------- start
(async () => {
  try {
    await loadState();
    await loadProject();
    route();
  } catch (e) { main.replaceChildren(h('div', { class: 'notice bad', text: e.message })); }
})();
