// Fit-Check service worker: talks to the fit-check service, caches results per job.
const DEFAULT_SERVICE = 'https://fit-check-service.onrender.com';
const CACHE_MAX = 300;
const LETTERS_MAX = 50;
const HEALTH_FAST_MS = 4000;      // an awake Render instance answers well within this
const HEALTH_COLD_MS = 120000;    // Render free tier cold start is usually 30-50s
const CHECK_TIMEOUT_MS = 120000;

const inflight = new Map(); // cacheKey -> Promise

// ── Keep the service worker alive while a request is pending ────────────────
// MV3 workers stop after ~30s without extension events; calling an extension
// API resets that timer, so a slow cold start does not kill the request.
let keepAliveCount = 0;
let keepAliveTimer = null;
function keepAlive(on) {
  keepAliveCount += on ? 1 : -1;
  if (keepAliveCount > 0 && !keepAliveTimer) {
    keepAliveTimer = setInterval(() => chrome.runtime.getPlatformInfo(() => {}), 20000);
  } else if (keepAliveCount <= 0 && keepAliveTimer) {
    clearInterval(keepAliveTimer);
    keepAliveTimer = null;
    keepAliveCount = 0;
  }
}

async function settings() {
  const s = await chrome.storage.local.get(['serviceUrl', 'apiKey', 'resume', 'resumeMeta', 'autoCheck', 'myLanguages', 'maxApplicants', 'letterGreeting', 'workMode']);
  return {
    serviceUrl: (s.serviceUrl || DEFAULT_SERVICE).replace(/\/+$/, ''),
    apiKey: s.apiKey || '',
    myLanguages: (s.myLanguages || '').trim(),
    letterGreeting: (s.letterGreeting || '').trim(),
    workMode: (s.workMode || '').trim(),
    resume: s.resume || null,
    resumeMeta: s.resumeMeta || null,
    autoCheck: s.autoCheck !== false,
    // auto-check only jobs with at most this many applicants (LinkedIn); 0 = no limit
    maxApplicants: Number.isInteger(s.maxApplicants) && s.maxApplicants >= 0 ? s.maxApplicants : 25,
  };
}

// a new resume or a change to "Your languages" gives fresh results
function cacheKeyFor(job, s) {
  return job.key + '|' + (s.resumeMeta ? s.resumeMeta.savedAt : '') + '|' + (s.myLanguages || '');
}

async function getCache() {
  return (await chrome.storage.local.get('cache')).cache || {};
}

async function putCache(key, entry) {
  const cache = await getCache();
  cache[key] = entry;
  const keys = Object.keys(cache);
  if (keys.length > CACHE_MAX) {
    keys.sort((a, b) => (cache[a].at || 0) - (cache[b].at || 0));
    for (const k of keys.slice(0, keys.length - CACHE_MAX)) delete cache[k];
  }
  await chrome.storage.local.set({ cache });
}

function send(tabId, msg) {
  if (tabId == null) return;
  chrome.tabs.sendMessage(tabId, msg).catch(() => { /* tab closed or navigated */ });
}

async function setLast(status) {
  await chrome.storage.local.set({ lastStatus: { ...status, at: Date.now() } });
}

function b64ToBlob(b64, type) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: type || 'application/octet-stream' });
}

async function fetchWithTimeout(url, opts, ms) {
  const ctrl = new AbortController();
  const t = setTimeout(() => ctrl.abort(), ms);
  try {
    return await fetch(url, { ...opts, signal: ctrl.signal });
  } finally {
    clearTimeout(t);
  }
}

// Returns once the service answers /health. Reports "warming" when it is slow.
async function warmUp(base, onWarming) {
  try {
    const r = await fetchWithTimeout(base + '/health', {}, HEALTH_FAST_MS);
    if (r.ok) return;
  } catch (e) { /* slow or asleep */ }
  onWarming();
  const r = await fetchWithTimeout(base + '/health', {}, HEALTH_COLD_MS);
  if (!r.ok) throw new Error('The fit-check service did not wake up (HTTP ' + r.status + ').');
}

class CheckError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

async function runCheck(job, s, onWarming) {
  if (!s.resume || !s.resume.data) {
    throw new CheckError('no_resume', 'No resume set. Upload your resume in the extension options.');
  }
  if (!job.text || job.text.length < 100) {
    throw new CheckError('no_jd', 'No job description found on this page.');
  }
  try {
    await warmUp(s.serviceUrl, onWarming);
  } catch (e) {
    throw new CheckError('offline', e.name === 'AbortError'
      ? 'The fit-check service did not respond. Try again in a minute.'
      : e instanceof TypeError
        ? 'Could not reach the fit-check service. Check your connection and the service URL in options.'
        : (e.message || 'Could not reach the fit-check service.'));
  }

  const fd = new FormData();
  fd.append('resume', b64ToBlob(s.resume.data, s.resume.type), s.resume.name || 'resume.pdf');
  fd.append('jd_text', job.text);
  fd.append('url', job.url || '');
  fd.append('title', job.title || '');
  fd.append('company', job.company || '');
  fd.append('api_key', s.apiKey || '');
  fd.append('my_languages', s.myLanguages || '');

  let resp;
  try {
    resp = await fetchWithTimeout(s.serviceUrl + '/fit-check', { method: 'POST', body: fd }, CHECK_TIMEOUT_MS);
  } catch (e) {
    throw new CheckError('offline', e.name === 'AbortError'
      ? 'The check took too long. Try again.'
      : 'Could not reach the fit-check service.');
  }
  let body = null;
  try { body = await resp.json(); } catch (e) { /* not JSON */ }
  if (resp.status === 429) {
    throw new CheckError('quota', 'Free daily limit reached. Add your own Gemini API key in the extension options to keep checking today.');
  }
  if (!resp.ok) {
    const detail = body && body.detail ? String(body.detail) : 'HTTP ' + resp.status;
    const code = /rate limit/i.test(detail) ? 'quota' : 'server';
    throw new CheckError(code, detail);
  }
  return body;
}

async function handleCheck(job, force, tabId) {
  const s = await settings();
  const ckey = cacheKeyFor(job, s);
  const meta = { key: job.key, url: job.url, title: job.title, company: job.company };

  if (!force) {
    const hit = (await getCache())[ckey];
    if (hit) {
      const msg = { type: 'result', key: job.key, result: hit.result, cached: true, checkedAt: hit.at };
      send(tabId, msg);
      await setLast({ ...meta, state: 'done', result: hit.result, cached: true, checkedAt: hit.at });
      return;
    }
  }

  if (inflight.has(ckey)) {
    // Same job already being checked (e.g. auto-check and a popup click): share it.
    try {
      const result = await inflight.get(ckey);
      send(tabId, { type: 'result', key: job.key, result, cached: false, checkedAt: Date.now() });
    } catch (e) {
      send(tabId, { type: 'error', key: job.key, code: e.code || 'server', message: e.message });
    }
    return;
  }

  await setLast({ ...meta, state: 'loading' });
  const onWarming = () => {
    send(tabId, { type: 'status', key: job.key, state: 'warming' });
    setLast({ ...meta, state: 'warming' });
  };
  const p = runCheck(job, s, onWarming);
  inflight.set(ckey, p);
  keepAlive(true);
  try {
    const result = await p;
    const at = Date.now();
    await putCache(ckey, { result, at, url: job.url });
    send(tabId, { type: 'result', key: job.key, result, cached: false, checkedAt: at });
    await setLast({ ...meta, state: 'done', result, cached: false, checkedAt: at });
  } catch (e) {
    const code = e.code || 'server';
    send(tabId, { type: 'error', key: job.key, code, message: e.message });
    await setLast({ ...meta, state: 'error', code, message: e.message });
  } finally {
    inflight.delete(ckey);
    keepAlive(false);
  }
}

// ── Cover letter (on demand, from the badge) ─────────────────────────────────
// Letters are kept per job + resume, so reopening the panel does not regenerate.
// The service returns a small per-resume profile (projects, links); it is sent back
// on later requests so it is not rebuilt each time, like the web app does.

async function generateLetter(job, force) {
  const s = await settings();
  const lkey = cacheKeyFor(job, s) + '|' + s.letterGreeting + '|' + s.workMode;
  const store = await chrome.storage.local.get(['letters', 'clProfile']);
  const letters = store.letters || {};
  if (!force && letters[lkey]) return { text: letters[lkey].text, cached: true };
  if (!s.resume || !s.resume.data) {
    throw new CheckError('no_resume', 'No resume set. Upload your resume in the extension options.');
  }
  try {
    await warmUp(s.serviceUrl, () => {});
  } catch (e) {
    throw new CheckError('offline', 'Could not reach the fit-check service. Try again in a minute.');
  }
  const fd = new FormData();
  fd.append('resume', b64ToBlob(s.resume.data, s.resume.type), s.resume.name || 'resume.pdf');
  fd.append('jd_text', job.text || '');
  fd.append('url', job.url || '');
  fd.append('title', job.title || '');
  fd.append('company', job.company || '');
  fd.append('api_key', s.apiKey || '');
  fd.append('greeting', s.letterGreeting);
  fd.append('work_mode', s.workMode);
  const prof = store.clProfile;
  if (prof && s.resumeMeta && prof.savedAt === s.resumeMeta.savedAt) fd.append('profile', JSON.stringify(prof.profile));

  let resp;
  try {
    resp = await fetchWithTimeout(s.serviceUrl + '/cover-letter', { method: 'POST', body: fd }, CHECK_TIMEOUT_MS);
  } catch (e) {
    throw new CheckError('offline', e.name === 'AbortError'
      ? 'Writing the letter took too long. Try again.'
      : 'Could not reach the fit-check service.');
  }
  let body = null;
  try { body = await resp.json(); } catch (e) { /* not JSON */ }
  if (!resp.ok || !body || !body.text) {
    const detail = body && body.detail ? String(body.detail) : 'HTTP ' + resp.status;
    throw new CheckError(/rate limit/i.test(detail) ? 'quota' : 'server', detail);
  }
  letters[lkey] = { text: body.text, at: Date.now() };
  const keys = Object.keys(letters);
  if (keys.length > LETTERS_MAX) {
    keys.sort((a, b) => letters[a].at - letters[b].at);
    for (const k of keys.slice(0, keys.length - LETTERS_MAX)) delete letters[k];
  }
  const save = { letters };
  if (body.profile && s.resumeMeta) save.clProfile = { savedAt: s.resumeMeta.savedAt, profile: body.profile };
  await chrome.storage.local.set(save);
  return { text: body.text, cached: false };
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === 'coverLetter') {
    keepAlive(true);
    generateLetter(msg.job, !!msg.force)
      .then((r) => sendResponse({ ok: true, ...r }))
      .catch((e) => sendResponse({ ok: false, code: e.code || 'server', message: e.message }))
      .finally(() => keepAlive(false));
    return true;
  }
  if (msg.type === 'check') {
    handleCheck(msg.job, !!msg.force, sender.tab ? sender.tab.id : null);
    sendResponse({ accepted: true });
    return false;
  }
  if (msg.type === 'openOptions') {
    chrome.runtime.openOptionsPage();
    return false;
  }
  if (msg.type === 'getSettings') {
    settings().then((s) => sendResponse({
      autoCheck: s.autoCheck,
      maxApplicants: s.maxApplicants,
      hasResume: !!(s.resume && s.resume.data),
      hasKey: !!s.apiKey,
    }));
    return true;
  }
  if (msg.type === 'getCached') {
    settings().then(async (s) => {
      const hit = (await getCache())[cacheKeyFor({ key: msg.key }, s)];
      sendResponse(hit || null);
    });
    return true;
  }
  return false;
});

chrome.runtime.onInstalled.addListener(async (details) => {
  if (details.reason === 'install') {
    const s = await chrome.storage.local.get(['resume', 'autoCheck', 'serviceUrl']);
    const init = {};
    if (s.autoCheck === undefined) init.autoCheck = true;
    if (!s.serviceUrl) init.serviceUrl = DEFAULT_SERVICE;
    await chrome.storage.local.set(init);
    if (!s.resume) chrome.runtime.openOptionsPage();
  }
});
