// Fit-Check popup: shows the result for the active tab (or the last result) and a Check button.
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
  { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

let tab = null;
let tabKey = null;

function openOptions(e) {
  if (e) e.preventDefault();
  chrome.runtime.openOptionsPage();
}
$('opts').addEventListener('click', openOptions);
$('setupLink').addEventListener('click', openOptions);

function names(items) {
  return (items || []).map((i) => esc(i.skill)).join(', ');
}

function langLine(r) {
  const langs = r.languages || [];
  if (!langs.length) return r.language ? `<div class="note" style="margin-top:6px">Language: ${esc(r.language)}</div>` : '';
  const parts = langs.map((l) => {
    const cls = l.met ? 'm' : l.level === 'mandatory' ? 'n' : l.level === 'inferred' ? 'p' : '';
    const why = l.level === 'inferred' ? 'posting language' : l.level;
    const lvl = l.level === 'nice-to-have' ? '' : `, needs ${l.need}`;
    const have = l.have ? `, you: ${l.have}` : l.reason === 'missing' ? ', you: none' : '';
    return `<span class="${cls}">${esc(l.language)} (${esc(why + lvl + have)})</span>`;
  });
  const cap = r.language_capped ? ' Score capped at Moderate.' : '';
  return `<div class="chips"><b>Languages</b> ${parts.join(', ')}<span class="note">${cap}</span></div>`;
}

function show(status, label) {
  const out = $('out');
  $('label').textContent = label || '';
  if (!status) { out.hidden = true; return; }
  out.hidden = false;
  const title = esc((status.result && status.result.title) || status.title || 'This job');
  const company = esc((status.result && status.result.company) || status.company || '');
  if (status.state === 'loading' || status.phase === 'loading') {
    out.innerHTML = `<div class="t">${title}</div><div class="sub">${company}</div><div class="note">Checking fit...</div>`;
    return;
  }
  if (status.state === 'warming' || status.phase === 'warming') {
    out.innerHTML = `<div class="t">${title}</div><div class="note">Server warming up (about 40s on the free tier)...</div>`;
    return;
  }
  if (status.state === 'skipped' || status.phase === 'skipped') {
    const a = status.applicants || {};
    out.innerHTML = `<div class="t">${title}</div><div class="sub">${company}</div><div class="note">${esc(a.text || 'Many applicants')}. Not checked automatically (limit ${esc(status.maxApplicants)} in options). Click Check fit to check it anyway.</div>`;
    return;
  }
  if (status.state === 'error' || status.phase === 'error') {
    out.innerHTML = `<div class="t">${title}</div><div class="err">${esc(status.message || status.error)}</div>`;
    return;
  }
  const r = status.result || {};
  const v = ['Strong', 'Good', 'Moderate', 'Weak'].includes(r.verdict) ? r.verdict : '';
  const when = status.checkedAt ? new Date(status.checkedAt).toLocaleString() : '';
  out.innerHTML = `
    <div class="head"><div class="score ${v}">${esc(r.score)}</div>
      <div><div class="t">${title}</div><div class="sub">${company}${company ? ' · ' : ''}${esc(v)}</div></div></div>
    ${r.recommendation ? `<div class="rec">${esc(r.recommendation)}</div>` : ''}
    ${r.matched && r.matched.length ? `<div class="chips"><b class="m">Matched</b> ${names(r.matched)}</div>` : ''}
    ${r.partial && r.partial.length ? `<div class="chips"><b class="p">Partial</b> ${names(r.partial)}</div>` : ''}
    ${r.missing && r.missing.length ? `<div class="chips"><b class="n">Missing</b> ${names(r.missing)}</div>` : ''}
    ${langLine(r)}
    <div class="note" style="margin-top:6px">${status.cached ? 'Cached. ' : ''}${esc(when)}${
      typeof r.free_remaining === 'number' ? ` · ${r.free_remaining} free checks left today` : ''}</div>`;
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
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ['extract.js', 'content.js'] });
    return true;
  } catch (e) {
    return false; // browser pages, extension gallery, PDFs, etc.
  }
}

async function check(force) {
  $('msg').textContent = '';
  $('check').disabled = true;
  if (!(await ensureContentScript())) {
    $('msg').textContent = 'This page cannot be read by extensions (browser or store page).';
    $('check').disabled = false;
    return;
  }
  try {
    await chrome.tabs.sendMessage(tab.id, { type: 'manualCheck', force });
    $('msg').textContent = 'Checking. The result also appears in the badge on the page.';
  } catch (e) {
    $('msg').textContent = 'Could not start the check. Reload the page and try again.';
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
      show({ ...st, state: st.phase }, 'This page');
      return;
    }
    const hit = await chrome.runtime.sendMessage({ type: 'getCached', key: st.key });
    if (hit) {
      show({ state: 'done', result: hit.result, cached: true, checkedAt: hit.at }, 'This page');
      return;
    }
  }
  const { lastStatus } = await chrome.storage.local.get('lastStatus');
  if (lastStatus) {
    const here = lastStatus.key && lastStatus.key === tabKey;
    show(lastStatus, here ? 'This page' : 'Last checked job');
  } else {
    show(null, 'No checks yet. Open a job posting or click Check.');
  }
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && changes.lastStatus) {
    const s = changes.lastStatus.newValue;
    if (s) show(s, s.key && s.key === tabKey ? 'This page' : 'Last checked job');
  }
});

(async () => {
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const s = await chrome.runtime.sendMessage({ type: 'getSettings' });
  $('setup').hidden = !!(s && s.hasResume);
  await refresh();
})();
