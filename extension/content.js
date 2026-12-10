// Fit-Check content script: watches for job pages, extracts the JD, shows the badge.
(() => {
  if (window.__fitCheckLoaded) return;
  window.__fitCheckLoaded = true;

  const X = globalThis.FitCheckExtract;
  const I = globalThis.FitCheckI18n;
  const WATCH_MS = 1000;      // how often to look for SPA navigation
  const DEBOUNCE_MS = 1500;   // wait for the new job panel to render
  const RETRY_MS = 700;
  const RETRIES = 12;       // ~8 s: the 2026-12 LinkedIn search panel can take several seconds
  const MIN_JD_CHARS = 120;  // short but real postings exist; the server needs > 100
  const DEFAULT_MAX_APPLICANTS = 25;  // auto-check only jobs with this many applicants or fewer (0 = no limit)
  let maxApplicants = DEFAULT_MAX_APPLICANTS;

  let currentKey = null;
  let debounceTimer = null;
  let runId = 0;
  let lastText = { key: null, text: '' };
  let state = { key: null, phase: 'idle', result: null, error: null, code: null, cached: false, title: '', company: '' };
  let dismissedKey = null;
  // Display language: the uiLang setting ('auto' | 'en' | 'fr'); auto follows the posting's language
  let uiSetting = 'auto';
  let postingLang = '';   // detected from the job text: 'fr', 'en' or ''
  let L = 'en';
  const T = (key, vars) => I.t(L, key, vars);
  const pageGuess = () => ((document.documentElement.lang || '').toLowerCase().startsWith('fr') ? 'fr' : 'en');
  // The badge's Français / English button changes only the job it is on (jobLang, this tab, until reload);
  // the saved setting changes only in options.
  const jobLang = new Map();  // job key -> 'en' | 'fr'
  const pickLang = (key = state.key) => {
    L = jobLang.get(key) || I.resolve(uiSetting, postingLang || pageGuess());
    return L;
  };

  // ── Badge (shadow DOM keeps page CSS out) ──────────────────────────────────
  const host = document.createElement('div');
  host.id = 'fit-check-badge-host';
  // Chrome's "Translate this page" would otherwise machine-translate the badge too (a French result turned
  // into "Existing skills", "obligatory"...). The badge has its own Français / English switch.
  host.setAttribute('translate', 'no');
  host.classList.add('notranslate');
  // right edge: the pill stays at mid-height, the panel opens above it
  host.style.cssText = 'all: initial; position: fixed; z-index: 2147483646; right: 16px; top: calc(50% - 25px);';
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
      .panel { width: 360px; max-height: calc(100vh - 150px); overflow: auto; background: #fff; color: #111827;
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
      .langrow { display: flex; justify-content: flex-end; margin: -4px 0 6px; }
      button.btn.lang { border-color: #7c3aed; color: #7c3aed; font-weight: 600; padding: 3px 10px; }
      button.btn.lang:hover { background: #f5f3ff; }
      .tag { font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 999px; white-space: nowrap; }
      .tag.no { background: #fee2e2; color: #b91c1c; } .tag.maybe { background: #fef3c7; color: #92400e; }
      .lang li.no { color: #b91c1c; } .lang li.maybe { color: #92400e; } .lang li.ok { color: #047857; }
    </style>
    <div class="wrap notranslate" translate="no"><div class="pill" role="button" tabindex="0"></div><div class="panel" hidden></div></div>`;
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

  // collapsed: the pill sits at mid-height on the right; open: it moves up so the
  // details below it get most of the screen
  const PILL_TOP = 'calc(50% - 25px)';
  const OPEN_TOP = '72px';
  const BUSY = ['loading', 'warming', 'retrying', 'translating'];  // spinner phases

  function render() {
    if (state.key && state.key === dismissedKey) { hide(); return; }
    if (state.phase === 'idle') { hide(); return; }
    mount();
    host.style.top = expanded && !BUSY.includes(state.phase)
      ? OPEN_TOP : PILL_TOP;
    const close = `<span class="x" title="${esc(T('hide'))}" data-act="close">&times;</span>`;
    // language switch: first thing in the panel, right under the pill
    const langBtn = `<div class="langrow"><button class="btn lang" data-act="lang" title="${esc(T('switch_lang_title'))}">${esc(T('switch_lang'))}</button></div>`;
    pill.classList.remove('warn');
    if (BUSY.includes(state.phase)) {
      const label = T(state.phase === 'loading' ? 'checking' : state.phase);
      pill.innerHTML = `<div class="spin"></div><span class="label">${label}</span>${close}`;
      panel.hidden = true;
      return;
    }
    if (state.phase === 'skipped') {
      const a = state.applicants || {};
      pill.innerHTML = `<div class="score">${esc(a.count > 999 ? '1k+' : a.count)}</div><span class="label">${esc(a.text || T('many_applicants'))}</span>${close}`;
      panel.hidden = !expanded;
      if (expanded) {
        panel.innerHTML = `${langBtn}<h3>${esc(state.title || T('this_job'))}</h3>
          <div class="sub">${esc(state.company)}</div>
          <div class="rec">${esc(T('skipped', { text: a.text, max: state.maxApplicants }))}</div>
          <div class="row"><button class="btn primary" data-act="checkanyway">${esc(T('check_anyway'))}</button>
            <button class="btn" data-act="options">${esc(T('options'))}</button></div>`;
      }
      return;
    }
    if (state.phase === 'error') {
      pill.classList.add('warn');
      pill.innerHTML = `<div class="score">!</div><span class="label">${esc(shortError())}</span>${close}`;
      panel.hidden = !expanded;
      if (expanded) {
        const action = state.code === 'no_resume' || state.code === 'quota'
          ? `<button class="btn primary" data-act="options">${esc(T('open_options'))}</button>`
          : `<button class="btn primary" data-act="recheck">${esc(T('try_again'))}</button>`;
        panel.innerHTML = `${langBtn}<h3>Auto Fit-Check</h3><div class="err">${esc(errorText())}</div><div class="row">${action}</div>`;
      }
      return;
    }
    // done
    const r = state.result || {};
    const verdict = ['Strong', 'Good', 'Moderate', 'Weak'].includes(r.verdict) ? r.verdict : '';
    pill.innerHTML = `<div class="score ${verdict}">${esc(r.score)}</div>` +
      `<span class="label">${esc(T('v_' + (verdict || 'Fit')))}${r.description_used === false ? esc(T('no_jd_tag')) : ''}</span>` +
      langTag(r) + close;
    panel.hidden = !expanded;
    if (!expanded) return;
    const title = r.title || state.title;
    const company = r.company || state.company;
    const notes = [];
    if (r.untranslated) notes.push(T('untranslated'));
    if (state.cached) notes.push(T('cached'));
    if (typeof r.free_remaining === 'number') notes.push(T('free_left', { n: r.free_remaining }));
    panel.innerHTML = `${langBtn}
      <h3>${esc(title || T('this_job'))}</h3>
      <div class="sub">${esc(company)}${company ? ' · ' : ''}${esc(T('score'))} ${esc(r.score)} · ${esc(verdict ? T('v_' + verdict) : '')}</div>
      ${r.recommendation ? `<div class="rec">${esc(r.recommendation)}</div>` : ''}
      ${langSection(r)}
      ${listHtml('m', T('matched'), r.matched, (i) => `${esc(i.skill)} <span class="note">${esc(i.evidence)}</span>`)}
      ${listHtml('p', T('partial'), r.partial, (i) => `${esc(i.skill)} <span class="note">${esc(i.note)}</span>`)}
      ${listHtml('n', T('missing'), r.missing, (i) => `${esc(i.skill)} <span class="note">${esc(i.required)}</span>`)}
      ${listHtml('e', T('extra'), r.extra, (i) => esc(i.skill))}
      ${r.company_blurb ? `<div class="sec"><b>${esc(T('company'))}</b>${esc(r.company_blurb)}</div>` : ''}
      ${r.role_blurb ? `<div class="sec"><b>${esc(T('role'))}</b>${esc(r.role_blurb)}</div>` : ''}
      <div class="row"><button class="btn" data-act="recheck">${esc(T('recheck'))}</button>
        <span class="note">${esc(notes.join(' '))}</span></div>`;
  }

  // Spoken-language check from the service (languages / language_status)
  const lname = (n) => I.langName(L, n);
  function langTag(r) {
    const langs = r.languages || [];
    const missing = langs.filter((l) => l.level === 'mandatory' && !l.met && l.reason !== 'level').map((l) => lname(l.language));
    if (missing.length) return `<span class="tag no" title="${esc(T('tag_needs_title'))}">${esc(T('tag_needs', { langs: missing.join(', ') }))}</span>`;
    const low = langs.filter((l) => l.level === 'mandatory' && !l.met && l.reason === 'level').map((l) => lname(l.language));
    if (low.length) return `<span class="tag no" title="${esc(T('tag_low_title'))}">${esc(T('tag_low', { langs: low.join(', ') }))}</span>`;
    const maybe = langs.filter((l) => l.level === 'inferred' && !l.met).map((l) => lname(l.language));
    if (maybe.length) return `<span class="tag maybe" title="${esc(T('tag_maybe_title'))}">${esc(maybe.join(', '))}?</span>`;
    return '';
  }

  // "French: mandatory, needs fluent, you have intermediate"
  function langDetail(l, src) {
    const what = T('k_' + l.level);
    let st;
    if (!l.have && l.reason === 'missing') st = T('not_in', { src });
    else if (!l.have) st = T('no_level', { src });
    else st = T('you_have', { level: I.level(L, l.have) });
    const need = l.level === 'nice-to-have' ? '' : T('needs', { level: I.level(L, l.need) });
    return `${what}, ${need}${st}`;
  }

  function langSection(r) {
    const langs = r.languages || [];
    if (!langs.length) return r.language ? `<div class="note">${esc(T('language_line', { text: r.language }))}</div>` : '';
    const src = T(r.language_source === 'settings' ? 'src_settings' : 'src_resume');
    const items = langs.map((l) => {
      const cls = l.met ? 'ok' : l.level === 'nice-to-have' ? '' : l.level === 'inferred' ? 'maybe' : 'no';
      return `<li class="${cls}">${esc(lname(l.language))} <span class="note">${esc(langDetail(l, src))}</span></li>`;
    }).join('');
    const cap = r.language_capped ? `<div class="note">${esc(T('capped'))}</div>` : '';
    const how = r.language_source === 'settings' ? '' : `<div class="note">${esc(T('set_levels'))}</div>`;
    return `<div class="sec lang"><b>${esc(T('languages'))}</b><ul>${items}</ul>${cap}${how}</div>`;
  }

  function shortError() {
    const known = ['no_resume', 'quota', 'busy', 'no_jd', 'offline'];
    return T('e_' + (known.includes(state.code) ? state.code : 'server'));
  }

  // English messages come from the service worker as they are; French uses the message key
  // it sends along (or a generic text for the code). Server details stay as sent.
  function errorText() {
    if (L !== 'fr') return state.error;
    if (state.msgKey) return T(state.msgKey, state.msgVars);
    if (state.code === 'offline') return T('m_offline');
    return state.error;
  }

  function switchLang() {
    const next = L === 'fr' ? 'en' : 'fr';
    jobLang.set(state.key, next);  // this job only: the setting stays as the user chose it in options
    L = next;
    if (state.phase === 'done' || state.phase === 'error') {
      runCheck({ manual: true });  // cached result in the new language, or a new check
    } else {
      render();
    }
  }

  root.addEventListener('click', (ev) => {
    const act = ev.target.closest && ev.target.closest('[data-act]');
    const a = act && act.getAttribute('data-act');
    if (a === 'close') { ev.stopPropagation(); dismissedKey = state.key; hide(); return; }
    if (a === 'options') { chrome.runtime.sendMessage({ type: 'openOptions' }); return; }
    if (a === 'recheck') { runCheck({ force: true, manual: true }); return; }
    if (a === 'checkanyway') { runCheck({ manual: true }); return; }
    if (a === 'lang') { switchLang(); return; }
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
    if (info.key !== state.key) postingLang = '';
    pickLang(info.key);
    setState({ key: info.key, phase: 'loading', result: null, error: null, code: null, msgKey: null });
    const job = await extractStable(myRun);
    if (!job || myRun !== runId) return;
    postingLang = I.detect(job.text);
    job.lang = pickLang(info.key);
    if (job.text.length < (manual ? 150 : MIN_JD_CHARS)) {
      if (manual) {
        setState({ phase: 'error', code: 'no_jd', msgKey: 'm_no_jd', error: I.t('en', 'm_no_jd') });
      } else {
        setState({ phase: 'idle' });
      }
      return;
    }
    lastText = { key: job.key, text: job.text };
    setState({ key: job.key, title: job.title, company: job.company, applicants: job.applicants || null });
    // crowded LinkedIn postings: show the applicant count instead of spending a check
    if (!manual && maxApplicants > 0 && job.applicants && job.applicants.count > maxApplicants) {
      setState({ phase: 'skipped', maxApplicants });
      return;
    }
    try {
      await chrome.runtime.sendMessage({ type: 'check', job, force });
    } catch (e) {
      setState({ phase: 'error', code: 'server', msgKey: 'm_reloaded', error: I.t('en', 'm_reloaded') });
    }
  }

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (msg.type === 'status' && msg.key === state.key && state.phase !== 'done') {
      setState({ phase: msg.state });
    } else if (msg.type === 'result' && msg.key === state.key) {
      setState({ phase: 'done', result: msg.result, cached: !!msg.cached, error: null, code: null });
    } else if (msg.type === 'error' && msg.key === state.key) {
      setState({ phase: 'error', code: msg.code, error: msg.message, msgKey: msg.msgKey || null, msgVars: msg.msgVars || null });
    } else if (msg.type === 'manualCheck') {
      dismissedKey = null;
      expanded = true;
      runCheck({ force: !!msg.force, manual: true });
      sendResponse({ started: true });
    } else if (msg.type === 'getState') {
      sendResponse({ ...state, lang: L, page: X.pageInfo() });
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
    uiSetting = (s && s.uiLang) || 'auto';
    postingLang = '';
    pickLang(info.key);
    if (!s || !s.autoCheck) { setState({ key: info.key, phase: 'idle' }); return; }
    if (!s.hasResume) {
      setState({ key: info.key, phase: 'error', code: 'no_resume', msgKey: 'm_no_resume', error: I.t('en', 'm_no_resume') });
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

  // language saved in options: it wins over the per-job switches made so far
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== 'local' || !changes.uiLang) return;
    uiSetting = changes.uiLang.newValue || 'auto';
    jobLang.clear();
    pickLang();
    if (state.phase !== 'idle') render();
  });

  tick();
  setInterval(tick, WATCH_MS);
})();
