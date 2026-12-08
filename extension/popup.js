// Fit-Check popup: shows the result for the active tab (or the last result) and a Check button.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const I = globalThis.FitCheckI18n;
let tab = null;
let tabKey = null;
let uiSetting = 'auto';
let L = 'en';
const T = (key, vars) => I.t(L, key, vars);

// auto: the language of the job shown (French posting -> French), else the browser's
function setLang(jobLang) {
  const next = I.resolve(uiSetting, jobLang || I.browserLang());
  if (next === L && document.documentElement.lang === L) return;
  L = next;
  I.apply(document, L);
  bindSetupLink();
}

function openOptions(e) {
  if (e) e.preventDefault();
  chrome.runtime.openOptionsPage();
}
$('opts').addEventListener('click', openOptions);
function bindSetupLink() {
  const a = $('setupLink');  // re-created when the text is translated
  if (a) a.addEventListener('click', openOptions);
}
bindSetupLink();

function names(items) {
  return (items || []).map((i) => esc(i.skill)).join(', ');
}

function langLine(r) {
  const langs = r.languages || [];
  if (!langs.length) return r.language ? `<div class="note" style="margin-top:6px">${esc(T('language_line', { text: r.language }))}</div>` : '';
  const parts = langs.map((l) => {
    const cls = l.met ? 'm' : l.level === 'mandatory' ? 'n' : l.level === 'inferred' ? 'p' : '';
    const why = l.level === 'inferred' ? T('p_lang_why') : T('k_' + l.level);
    const lvl = l.level === 'nice-to-have' ? '' : T('p_lang_needs', { level: I.level(L, l.need) });
    const have = l.have ? T('p_lang_you', { level: I.level(L, l.have) }) : l.reason === 'missing' ? T('p_lang_none') : '';
    return `<span class="${cls}">${esc(I.langName(L, l.language))} (${esc(why + lvl + have)})</span>`;
  });
  const cap = r.language_capped ? T('p_capped') : '';
  return `<div class="chips"><b>${esc(T('languages'))}</b> ${parts.join(', ')}<span class="note">${esc(cap)}</span></div>`;
}

function show(status, labelKey) {
  const out = $('out');
  setLang(status && status.lang);
  $('label').textContent = labelKey ? T(labelKey) : '';
  if (!status) { out.hidden = true; return; }
  out.hidden = false;
  const title = esc((status.result && status.result.title) || status.title || T('this_job'));
  const company = esc((status.result && status.result.company) || status.company || '');
  if (['loading', 'translating'].includes(status.state || status.phase)) {
    out.innerHTML = `<div class="t">${title}</div><div class="sub">${company}</div><div class="note">${esc(T('checking'))}</div>`;
    return;
  }
  if (status.state === 'warming' || status.phase === 'warming') {
    out.innerHTML = `<div class="t">${title}</div><div class="note">${esc(T('p_warming'))}</div>`;
    return;
  }
  if (status.state === 'retrying' || status.phase === 'retrying') {
    out.innerHTML = `<div class="t">${title}</div><div class="note">${esc(T('retrying'))}</div>`;
    return;
  }
  if (status.state === 'skipped' || status.phase === 'skipped') {
    const a = status.applicants || {};
    out.innerHTML = `<div class="t">${title}</div><div class="sub">${company}</div><div class="note">${esc(T('p_skipped', { text: a.text || T('many_applicants'), max: status.maxApplicants }))}</div>`;
    return;
  }
  if (status.state === 'error' || status.phase === 'error') {
    const msg = L === 'fr' && status.msgKey ? T(status.msgKey, status.msgVars) : (status.message || status.error);
    out.innerHTML = `<div class="t">${title}</div><div class="err">${esc(msg)}</div>`;
    return;
  }
  const r = status.result || {};
  const v = ['Strong', 'Good', 'Moderate', 'Weak'].includes(r.verdict) ? r.verdict : '';
  const when = status.checkedAt ? new Date(status.checkedAt).toLocaleString() : '';
  out.innerHTML = `
    <div class="head"><div class="score ${v}">${esc(r.score)}</div>
      <div><div class="t">${title}</div><div class="sub">${company}${company ? ' · ' : ''}${esc(v ? T('v_' + v) : '')}</div></div></div>
    ${r.recommendation ? `<div class="rec">${esc(r.recommendation)}</div>` : ''}
    ${r.matched && r.matched.length ? `<div class="chips"><b class="m">${esc(T('matched'))}</b> ${names(r.matched)}</div>` : ''}
    ${r.partial && r.partial.length ? `<div class="chips"><b class="p">${esc(T('partial'))}</b> ${names(r.partial)}</div>` : ''}
    ${r.missing && r.missing.length ? `<div class="chips"><b class="n">${esc(T('missing'))}</b> ${names(r.missing)}</div>` : ''}
    ${langLine(r)}
    <div class="note" style="margin-top:6px">${status.cached ? esc(T('p_cached')) : ''}${esc(when)}${
      typeof r.free_remaining === 'number' ? esc(T('p_free_left', { n: r.free_remaining })) : ''}</div>`;
  $('recheck').hidden = false;
}

async function tabState() {
  try {
    return await chrome.tabs.sendMessage(tab.id, { type: 'getState' });
  } catch (e) {
    return null; // no content script on this page yet
  }
}

async function ensureContentScript() {
  if (await tabState()) return true;
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['extract.js', 'i18n.js', 'content.js'] });
    return true;
  } catch (e) {
    return false; // browser pages, extension gallery, PDFs, etc.
  }
}

async function check(force) {
  $('msg').textContent = '';
  $('check').disabled = true;
  if (!(await ensureContentScript())) {
    $('msg').textContent = T('p_cant_read');
    $('check').disabled = false;
    return;
  }
  try {
    await chrome.tabs.sendMessage(tab.id, { type: 'manualCheck', force });
    $('msg').textContent = T('p_started');
  } catch (e) {
    $('msg').textContent = T('p_not_started');
  }
  $('check').disabled = false;
}

$('check').addEventListener('click', () => check(false));
$('recheck').addEventListener('click', () => check(true));

async function refresh() {
  const st = await tabState();
  if (st && st.key) {
    tabKey = st.key;
    if (st.phase && st.phase !== 'idle') {
      show({ ...st, state: st.phase }, 'p_this_page');
      return;
    }
    const hit = await chrome.runtime.sendMessage({ type: 'getCached', key: st.key, lang: st.lang });
    if (hit) {
      show({ state: 'done', result: hit.result, cached: true, checkedAt: hit.at, lang: st.lang }, 'p_this_page');
      return;
    }
  }
  const { lastStatus } = await chrome.storage.local.get('lastStatus');
  if (lastStatus) {
    const here = lastStatus.key && lastStatus.key === tabKey;
    show(lastStatus, here ? 'p_this_page' : 'p_last');
  } else {
    show(null, 'p_none');
  }
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && changes.lastStatus) {
    const s = changes.lastStatus.newValue;
    if (s) show(s, s.key && s.key === tabKey ? 'p_this_page' : 'p_last');
  }
});

(async () => {
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const s = await chrome.runtime.sendMessage({ type: 'getSettings' });
  uiSetting = (s && s.uiLang) || 'auto';
  setLang('');
  $('setup').hidden = !!(s && s.hasResume);
  await refresh();
})();
