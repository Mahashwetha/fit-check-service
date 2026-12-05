// Fit-Check content script: watches for job pages, extracts the JD, shows the badge.
(() => {
  if (window.__fitCheckLoaded) return;
  window.__fitCheckLoaded = true;

  const X = globalThis.FitCheckExtract;
  const WATCH_MS = 1000;      // how often to look for SPA navigation
  const DEBOUNCE_MS = 1500;   // wait for the new job panel to render
  const RETRY_MS = 700;
  const RETRIES = 8;
  const MIN_JD_CHARS = 120;  // short but real postings exist; the server needs > 100
  const DEFAULT_MAX_APPLICANTS = 25;  // auto-check only jobs with this many applicants or fewer (0 = no limit)
  const LETTER_MIN_SCORE = 65;  // same threshold as the web app's cover letter button
  let maxApplicants = DEFAULT_MAX_APPLICANTS;

  let currentKey = null;
  let debounceTimer = null;
  let runId = 0;
  let lastText = { key: null, text: '' };
  let state = { key: null, phase: 'idle', result: null, error: null, code: null, cached: false, title: '', company: '' };
  let dismissedKey = null;
  let lastJob = null;   // the job last sent for checking (text reused for the cover letter)
  let letter = null;    // { key, phase: 'loading'|'done'|'error', text, error }

  // ── Badge (shadow DOM keeps page CSS out) ──────────────────────────────────
  const host = document.createElement('div');
  host.id = 'fit-check-badge-host';
  // right edge: the pill stays at mid-height, the panel opens above it
  host.style.cssText = 'all: initial; position: fixed; z-index: 2147483646; right: 16px; bottom: calc(50% - 25px);';
  const root = host.attachShadow({ mode: 'open' });
  root.innerHTML = `
    <style>
      :host { all: initial; }
      * { box-sizing: border-box; font-family: -apple-system, "Segoe UI", Roboto, Arial, sans-serif; }
      .wrap { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; }
      .pill { display: flex; align-items: center; gap: 8px; padding: 8px 12px 8px 8px; border-radius: 999px;
              background: #7c3aed; color: #fff; font-size: 13px; cursor: pointer; border: 0;
              box-shadow: 0 4px 16px rgba(0,0,0,.25); max-width: 320px; }
      .pill:hover { background: #6d28d9; }
      .score { min-width: 34px; height: 34px; border-radius: 50%; display: flex; align-items: center;
               justify-content: center; font-weight: 700; font-size: 13px; color: #fff; background: #6b7280; }
      .Strong { background: #059669; } .Good { background: #2563eb; }
      .Moderate { background: #d97706; } .Weak { background: #dc2626; }
      .label { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
      .x { margin-left: 4px; color: #ddd6fe; font-size: 15px; line-height: 1; padding: 0 2px; }
      .x:hover { color: #fff; }
      .spin { width: 18px; height: 18px; margin: 8px; border: 2px solid #a78bfa; border-top-color: #fff;
              border-radius: 50%; animation: s 0.8s linear infinite; }
      @keyframes s { to { transform: rotate(360deg); } }
      .warn { background: #92400e; } .warn:hover { background: #78350f; }
      .panel { width: 360px; max-height: calc(50vh - 40px); overflow: auto; background: #fff; color: #111827;
               border-radius: 12px; box-shadow: 0 8px 32px rgba(0,0,0,.25); padding: 14px 16px; font-size: 13px;
               line-height: 1.45; border: 1px solid #e5e7eb; }
      .panel h3 { margin: 0 0 2px; font-size: 15px; }
      .sub { color: #6b7280; margin-bottom: 8px; }
      .rec { background: #f3f4f6; border-radius: 8px; padding: 8px 10px; margin: 8px 0; }
      .sec { margin-top: 10px; }
      .sec b { display: block; font-size: 12px; text-transform: uppercase; letter-spacing: .04em; margin-bottom: 4px; }
      ul { margin: 0; padding-left: 18px; } li { margin: 2px 0; }
      .m b { color: #059669; } .p b { color: #d97706; } .n b { color: #dc2626; } .e b { color: #6b7280; }
      .note { color: #6b7280; font-size: 12px; }
      .row { display: flex; gap: 8px; margin-top: 12px; align-items: center; }
      button.btn { border: 1px solid #d1d5db; background: #fff; border-radius: 8px; padding: 5px 10px;
                   font-size: 12px; cursor: pointer; color: #111827; }
      button.btn:hover { background: #f3f4f6; }
      button.primary { background: #7c3aed; color: #fff; border-color: #7c3aed; }
      button.primary:hover { background: #6d28d9; border-color: #6d28d9; }
      .err { color: #92400e; }
      .tag { font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }
      .tag.no { background: #fee2e2; color: #b91c1c; } .tag.maybe { background: #fef3c7; color: #92400e; }
      .letter textarea { width: 100%; height: 220px; resize: vertical; border: 1px solid #d1d5db; border-radius: 8px;
                         padding: 8px; font-size: 12px; line-height: 1.5; color: #111827; background: #faf5ff; }
      .lang li.no { color: #b91c1c; } .lang li.maybe { color: #92400e; } .lang li.ok { color: #047857; }
    </style>
    <div class="wrap"><div class="panel" hidden></div><div class="pill" role="button" tabindex="0"></div></div>`;
  const pill = root.querySelector('.pill');
  const panel = root.querySelector('.panel');
  let expanded = false;

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function mount() {
    if (!host.isConnected) (document.body || document.documentElement).appendChild(host);
  }
  function hide() {
    host.remove();
    expanded = false;
  }

  function listHtml(cls, label, items, fmt) {
    if (!items || !items.length) return '';
    return `<div class="sec ${cls}"><b>${esc(label)}</b><ul>${items.map((i) => `<li>${fmt(i)}</li>`).join('')}</ul></div>`;
  }

  function render() {
    if (state.key && state.key === dismissedKey) { hide(); return; }
    if (state.phase === 'idle') { hide(); return; }
    mount();
    const close = '<span class="x" title="Hide for this job" data-act="close">&times;</span>';
    pill.classList.remove('warn');
    if (state.phase === 'loading' || state.phase === 'warming') {
      const label = state.phase === 'warming'
        ? 'Fit-check server warming up (about 40s)...'
        : 'Checking fit...';
      pill.innerHTML = `<div class="spin"></div><span class="label">${label}</span>${close}`;
      panel.hidden = true;
      return;
    }
    if (state.phase === 'skipped') {
      const a = state.applicants || {};
      pill.innerHTML = `<div class="score">${esc(a.count > 999 ? '1k+' : a.count)}</div><span class="label">${esc(a.text || 'Many applicants')}</span>${close}`;
      panel.hidden = !expanded;
      if (expanded) {
        panel.innerHTML = `<h3>${esc(state.title || 'This job')}</h3>
          <div class="sub">${esc(state.company)}</div>
          <div class="rec">${esc(a.text)}. Fit check skipped: it runs automatically only on jobs with ${esc(state.maxApplicants)} applicants or fewer (change this in options).</div>
          <div class="row"><button class="btn primary" data-act="checkanyway">Check anyway</button>
            <button class="btn" data-act="options">Options</button></div>`;
      }
      return;
    }
    if (state.phase === 'error') {
      pill.classList.add('warn');
      pill.innerHTML = `<div class="score">!</div><span class="label">${esc(shortError())}</span>${close}`;
      panel.hidden = !expanded;
      if (expanded) {
        const action = state.code === 'no_resume' || state.code === 'quota'
          ? '<button class="btn primary" data-act="options">Open options</button>'
          : '<button class="btn primary" data-act="recheck">Try again</button>';
        panel.innerHTML = `<h3>Fit-Check</h3><div class="err">${esc(state.error)}</div><div class="row">${action}</div>`;
      }
      return;
    }
    // done
    const r = state.result || {};
    const verdict = ['Strong', 'Good', 'Moderate', 'Weak'].includes(r.verdict) ? r.verdict : '';
    pill.innerHTML = `<div class="score ${verdict}">${esc(r.score)}</div>` +
      `<span class="label">${esc(verdict || 'Fit')}${r.description_used === false ? ' (no JD)' : ''}</span>` +
      langTag(r) + close;
    panel.hidden = !expanded;
    if (!expanded) return;
    const title = r.title || state.title;
    const company = r.company || state.company;
    const notes = [];
    if (state.cached) notes.push('Cached result, no quota used.');
    if (typeof r.free_remaining === 'number') notes.push(`${r.free_remaining} free checks left today.`);
    panel.innerHTML = `
      <h3>${esc(title || 'This job')}</h3>
      <div class="sub">${esc(company)}${company ? ' · ' : ''}Score ${esc(r.score)} · ${esc(verdict)}</div>
      ${r.recommendation ? `<div class="rec">${esc(r.recommendation)}</div>` : ''}
      ${letterSection()}
      ${langSection(r)}
      ${listHtml('m', 'Matched', r.matched, (i) => `${esc(i.skill)} <span class="note">${esc(i.evidence)}</span>`)}
      ${listHtml('p', 'Partial', r.partial, (i) => `${esc(i.skill)} <span class="note">${esc(i.note)}</span>`)}
      ${listHtml('n', 'Missing', r.missing, (i) => `${esc(i.skill)} <span class="note">${esc(i.required)}</span>`)}
      ${listHtml('e', 'On your resume, not asked for', r.extra, (i) => esc(i.skill))}
      ${r.company_blurb ? `<div class="sec"><b>Company</b>${esc(r.company_blurb)}</div>` : ''}
      ${r.role_blurb ? `<div class="sec"><b>Role</b>${esc(r.role_blurb)}</div>` : ''}
      <div class="row">${letterAllowed(r) && !(letter && letter.key === state.key)
        ? '<button class="btn primary" data-act="letter">Cover letter</button>' : ''}
        <button class="btn" data-act="recheck">Re-check</button>
        <span class="note">${esc(notes.join(' '))}</span></div>`;
  }

  // ── Cover letter ───────────────────────────────────────────────────────────
  function letterAllowed(r) {
    return r && typeof r.score === 'number' && r.score >= LETTER_MIN_SCORE && r.description_used !== false
      && lastJob && lastJob.key === state.key;
  }

  function letterSection() {
    if (!letter || letter.key !== state.key) return '';
    if (letter.phase === 'loading') {
      return '<div class="sec letter"><b>Cover letter</b><span class="note">Writing your cover letter (about 10 to 30s)...</span></div>';
    }
    if (letter.phase === 'error') {
      return `<div class="sec letter"><b>Cover letter</b><div class="err">${esc(letter.error)}</div>
        <div class="row"><button class="btn primary" data-act="letter">Try again</button></div></div>`;
    }
    return `<div class="sec letter"><b>Cover letter</b>
      <textarea spellcheck="false">${esc(letter.text)}</textarea>
      <div class="row"><button class="btn primary" data-act="copyletter">Copy</button>
        <button class="btn" data-act="downloadletter">Download</button>
        <button class="btn" data-act="redoletter">Rewrite</button>
        <span class="note">Read it and edit before sending.</span></div></div>`;
  }

  async function makeLetter(force) {
    const job = lastJob;
    if (!job || job.key !== state.key) return;
    letter = { key: job.key, phase: 'loading' };
    expanded = true;
    render();
    let res;
    try {
      res = await chrome.runtime.sendMessage({ type: 'coverLetter', job, force });
    } catch (e) {
      res = { ok: false, message: 'The extension was updated or reloaded. Refresh this page.' };
    }
    if (!letter || letter.key !== job.key) return; // moved to another job meanwhile
    letter = res && res.ok
      ? { key: job.key, phase: 'done', text: res.text }
      : { key: job.key, phase: 'error', error: (res && res.message) || 'Could not write the cover letter.' };
    render();
    const box = root.querySelector('.letter');
    if (box) box.scrollIntoView({ block: 'nearest' });
  }

  function letterText() {
    const ta = root.querySelector('.letter textarea');
    return ta ? ta.value : (letter && letter.text) || '';  // keeps the user's edits
  }

  function fileName() {
    const clean = (x) => String(x || '').replace(/[\\/:*?"<>|]+/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 60);
    const parts = [clean(state.company), clean(state.title)].filter(Boolean);
    return 'Cover letter' + (parts.length ? ' - ' + parts.join(' - ') : '') + '.txt';
  }

  async function copyLetter(btn) {
    const text = letterText();
    try {
      await navigator.clipboard.writeText(text);
    } catch (e) {
      const ta = root.querySelector('.letter textarea');
      if (ta) { ta.select(); document.execCommand('copy'); }
    }
    if (btn) { btn.textContent = 'Copied'; setTimeout(() => { btn.textContent = 'Copy'; }, 1500); }
  }

  function downloadLetter() {
    const url = URL.createObjectURL(new Blob([letterText()], { type: 'text/plain;charset=utf-8' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = fileName();
    root.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  }

  // Spoken-language check from the service (languages / language_status)
  function langTag(r) {
    const langs = r.languages || [];
    const missing = langs.filter((l) => l.level === 'mandatory' && !l.met && l.reason !== 'level').map((l) => l.language);
    if (missing.length) return `<span class="tag no" title="Mandatory language you do not have">Needs ${esc(missing.join(', '))}</span>`;
    const low = langs.filter((l) => l.level === 'mandatory' && !l.met && l.reason === 'level').map((l) => l.language);
    if (low.length) return `<span class="tag no" title="Mandatory language, your level is below what the job needs">${esc(low.join(', '))} level low</span>`;
    const maybe = langs.filter((l) => l.level === 'inferred' && !l.met).map((l) => l.language);
    if (maybe.length) return `<span class="tag maybe" title="The posting is written in this language">${esc(maybe.join(', '))}?</span>`;
    return '';
  }

  // "French: mandatory, needs fluent, you have intermediate"
  function langDetail(l, src) {
    const what = l.level === 'inferred' ? 'posting is written in it' : l.level;
    let state;
    if (!l.have && l.reason === 'missing') state = `not in your ${src}`;
    else if (!l.have) state = `in your ${src}, level not stated`;
    else state = `you have ${l.have}`;
    const need = l.level === 'nice-to-have' ? '' : `needs ${l.need}, `;
    return `${what}, ${need}${state}`;
  }

  function langSection(r) {
    const langs = r.languages || [];
    if (!langs.length) return r.language ? `<div class="note">Language: ${esc(r.language)}</div>` : '';
    const src = r.language_source === 'settings' ? 'languages setting' : 'resume';
    const items = langs.map((l) => {
      const cls = l.met ? 'ok' : l.level === 'nice-to-have' ? '' : l.level === 'inferred' ? 'maybe' : 'no';
      return `<li class="${cls}">${esc(l.language)} <span class="note">${esc(langDetail(l, src))}</span></li>`;
    }).join('');
    const cap = r.language_capped
      ? '<div class="note">Score capped at Moderate: a mandatory language is missing or below the needed level.</div>' : '';
    const how = r.language_source === 'settings' ? '' : '<div class="note">Not fluent? Set your real levels under "Your languages" in options.</div>';
    return `<div class="sec lang"><b>Languages</b><ul>${items}</ul>${cap}${how}</div>`;
  }

  function shortError() {
    switch (state.code) {
      case 'no_resume': return 'Set your resume in options';
      case 'quota': return 'Free daily limit reached';
      case 'no_jd': return 'No job description found';
      case 'offline': return 'Service unreachable';
      default: return 'Fit check failed';
    }
  }

  root.addEventListener('input', (ev) => {
    // keep edits to the letter when the panel re-renders
    if (letter && ev.target.matches && ev.target.matches('.letter textarea')) letter.text = ev.target.value;
  });

  root.addEventListener('click', (ev) => {
    const act = ev.target.closest && ev.target.closest('[data-act]');
    const a = act && act.getAttribute('data-act');
    if (a === 'close') { ev.stopPropagation(); dismissedKey = state.key; hide(); return; }
    if (a === 'options') { chrome.runtime.sendMessage({ type: 'openOptions' }); return; }
    if (a === 'recheck') { runCheck({ force: true, manual: true }); return; }
    if (a === 'checkanyway') { runCheck({ manual: true }); return; }
    if (a === 'letter') { makeLetter(false); return; }
    if (a === 'redoletter') { makeLetter(true); return; }
    if (a === 'copyletter') { copyLetter(act); return; }
    if (a === 'downloadletter') { downloadLetter(); return; }
    if (ev.target.closest('.pill')) {
      if (state.phase === 'done' || state.phase === 'error' || state.phase === 'skipped') { expanded = !expanded; render(); }
    }
  });

  function setState(patch) {
    state = { ...state, ...patch };
    render();
  }

  // ── Checking ───────────────────────────────────────────────────────────────
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  async function extractStable(myRun) {
    // SPA panels (LinkedIn, Indeed) render a beat after the URL changes and may
    // still show the previous job's text for a moment: retry until fresh.
    let job = null;
    for (let i = 0; i < RETRIES; i++) {
      if (myRun !== runId) return null;
      job = X.extract();
      const fresh = !(lastText.key && lastText.key !== job.key && lastText.text === job.text);
      if (job.text.length >= MIN_JD_CHARS && fresh) return job;
      await sleep(RETRY_MS);
    }
    return job;
  }

  async function runCheck({ force = false, manual = false } = {}) {
    const myRun = ++runId;
    const info = X.pageInfo();
    if (manual && dismissedKey === info.key) dismissedKey = null;
    expanded = manual ? expanded : false;
    if (letter && letter.key !== info.key) letter = null;
    setState({ key: info.key, phase: 'loading', result: null, error: null, code: null });
    const job = await extractStable(myRun);
    if (!job || myRun !== runId) return;
    if (job.text.length < (manual ? 150 : MIN_JD_CHARS)) {
      if (manual) {
        setState({ phase: 'error', code: 'no_jd', error: 'No job description found on this page. Open the job posting itself and try again.' });
      } else {
        setState({ phase: 'idle' });
      }
      return;
    }
    lastText = { key: job.key, text: job.text };
    lastJob = job;
    setState({ key: job.key, title: job.title, company: job.company, applicants: job.applicants || null });
    // crowded LinkedIn postings: show the applicant count instead of spending a check
    if (!manual && maxApplicants > 0 && job.applicants && job.applicants.count > maxApplicants) {
      setState({ phase: 'skipped', maxApplicants });
      return;
    }
    try {
      await chrome.runtime.sendMessage({ type: 'check', job, force });
    } catch (e) {
      setState({ phase: 'error', code: 'server', error: 'The extension was updated or reloaded. Refresh this page.' });
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === 'status' && msg.key === state.key && state.phase !== 'done') {
      setState({ phase: msg.state });
    } else if (msg.type === 'result' && msg.key === state.key) {
      setState({ phase: 'done', result: msg.result, cached: !!msg.cached, error: null, code: null });
    } else if (msg.type === 'error' && msg.key === state.key) {
      setState({ phase: 'error', code: msg.code, error: msg.message });
    } else if (msg.type === 'manualCheck') {
      dismissedKey = null;
      expanded = true;
      runCheck({ force: !!msg.force, manual: true });
      sendResponse({ started: true });
    } else if (msg.type === 'getState') {
      sendResponse({ ...state, page: X.pageInfo() });
    } else if (msg.type === 'ping') {
      sendResponse({ ok: true });
    }
    return false;
  });

  // ── Watch for job pages (incl. SPA navigation) ──────────────────────────────
  async function onKeyChange(info) {
    clearTimeout(debounceTimer);
    runId++; // cancel any extraction for the previous job
    if (!info.isJobPage) {
      setState({ key: info.key, phase: 'idle' });
      return;
    }
    let s;
    try {
      s = await chrome.runtime.sendMessage({ type: 'getSettings' });
    } catch (e) {
      return; // extension reloaded, this script is orphaned
    }
    maxApplicants = s && typeof s.maxApplicants === 'number' ? s.maxApplicants : DEFAULT_MAX_APPLICANTS;
    if (!s || !s.autoCheck) { setState({ key: info.key, phase: 'idle' }); return; }
    if (!s.hasResume) {
      setState({ key: info.key, phase: 'error', code: 'no_resume',
        error: 'No resume set. Upload your resume in the extension options to see your fit on job pages.' });
      return;
    }
    setState({ key: info.key, phase: 'idle' });
    debounceTimer = setTimeout(() => runCheck({}), DEBOUNCE_MS);
  }

  function tick() {
    let info;
    try { info = X.pageInfo(); } catch (e) { return; }
    if (info.key !== currentKey) {
      currentKey = info.key;
      onKeyChange(info);
    }
  }

  tick();
  setInterval(tick, WATCH_MS);
})();
