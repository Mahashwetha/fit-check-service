// Fit-Check service worker: talks to the fit-check service, caches results per job.
const DEFAULT_SERVICE = 'https://fit-check-service.onrender.com';
const CACHE_MAX = 300;
const HEALTH_FAST_MS = 4000;      // an awake Render instance answers well within this
const HEALTH_COLD_MS = 120000;    // Render free tier cold start is usually 30-50s
const CHECK_TIMEOUT_MS = 120000;
// Free checks per day on the hosted service's shared Gemini key. Past this, people
// add their own free key in options, so one heavy user cannot use up everyone's quota.
const FREE_CHECKS_PER_DAY = 3;
// Gemini busy (overloaded, or the per-minute limit of the user's own key): one automatic retry.
const BUSY_RETRY_MS = 15000;
const BUSY_MSG = 'Gemini is busy right now (too many requests in a short time). Try again in a minute.';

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
  const s = await chrome.storage.local.get(['serviceUrl', 'apiKey', 'resume', 'resumeMeta', 'autoCheck', 'myLanguages', 'maxApplicants', 'uiLang']);
  return {
    serviceUrl: (s.serviceUrl || DEFAULT_SERVICE).replace(/\/+$/, ''),
    apiKey: s.apiKey || '',
    myLanguages: (s.myLanguages || '').trim(),
    resume: s.resume || null,
    resumeMeta: s.resumeMeta || null,
    autoCheck: s.autoCheck !== false,
    uiLang: ['en', 'fr'].includes(s.uiLang) ? s.uiLang : 'auto',
    // auto-check only jobs with at most this many applicants (LinkedIn); 0 = no limit
    maxApplicants: Number.isInteger(s.maxApplicants) && s.maxApplicants >= 0 ? s.maxApplicants : 25,
  };
}

// a new resume, a change to "Your languages" or another result language gives fresh results
function cacheKeyFor(job, s) {
  return job.key + '|' + (s.resumeMeta ? s.resumeMeta.savedAt : '') + '|' + (s.myLanguages || '') + '|' + resultLang(job);
}

function resultLang(job) {
  return job && job.lang === 'fr' ? 'fr' : 'en';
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

async function dropCache(key) {
  const cache = await getCache();
  if (!(key in cache)) return;
  delete cache[key];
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

// msgKey/msgVars: the i18n.js key for the message, so the badge can show it in French
class CheckError extends Error {
  constructor(code, message, msgKey = null, msgVars = null) {
    super(message); this.code = code; this.msgKey = msgKey; this.msgVars = msgVars;
  }
}

// ── Shared free checks (hosted service, no own key) ─────────────────────────
// Only the hosted service is capped: a self-hosted copy uses its owner's key.
function usesSharedKey(s) {
  return !s.apiKey && s.serviceUrl === DEFAULT_SERVICE;
}

function today() {
  return new Date().toISOString().slice(0, 10);
}

async function freeUsedToday() {
  const { freeUse } = await chrome.storage.local.get('freeUse');
  return freeUse && freeUse.date === today() ? freeUse.count : 0;
}

async function countFreeCheck() {
  const count = (await freeUsedToday()) + 1;
  await chrome.storage.local.set({ freeUse: { date: today(), count } });
  return Math.max(0, FREE_CHECKS_PER_DAY - count);
}

const QUOTA_MSG = `You have used your ${FREE_CHECKS_PER_DAY} free checks today. Add your own free Gemini API key in the extension options (aistudio.google.com/apikey) to keep checking. Cached results still show.`;

async function runCheck(job, s, onWarming) {
  if (!s.resume || !s.resume.data) {
    throw new CheckError('no_resume', 'No resume set. Upload your resume in the extension options.', 'm_no_resume');
  }
  if (!job.text || job.text.length < 100) {
    throw new CheckError('no_jd', 'No job description found on this page.', 'm_no_jd');
  }
  if (usesSharedKey(s) && (await freeUsedToday()) >= FREE_CHECKS_PER_DAY) {
    throw new CheckError('quota', QUOTA_MSG, 'm_quota', { n: FREE_CHECKS_PER_DAY });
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
  fd.append('output_lang', resultLang(job));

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
    if (usesSharedKey(s)) throw new CheckError('quota', QUOTA_MSG, 'm_quota', { n: FREE_CHECKS_PER_DAY });
    throw new CheckError('quota', 'Free daily limit reached. Add your own Gemini API key in the extension options to keep checking today.', 'm_quota_server');
  }
  if (!resp.ok) {
    const detail = body && body.detail ? String(body.detail) : 'HTTP ' + resp.status;
    // "rate limit" with the user's own key is Gemini's per-minute limit, not a daily cap
    if (/overloaded/i.test(detail) || (/rate limit/i.test(detail) && s.apiKey)) throw new CheckError('busy', BUSY_MSG, 'm_busy');
    if (/rate limit/i.test(detail)) throw new CheckError('quota', detail, 'm_quota_server');
    throw new CheckError('server', detail);
  }
  if (usesSharedKey(s) && body) {
    const left = await countFreeCheck();
    body.free_remaining = typeof body.free_remaining === 'number' ? Math.min(body.free_remaining, left) : left;
  }
  return body;
}

// Language switch: translate the result already shown instead of scoring again,
// so score, skills and language levels stay the same in both languages.
async function runTranslate(job, s, source, onWarming) {
  try {
    await warmUp(s.serviceUrl, onWarming);
  } catch (e) {
    throw new CheckError('offline', 'Could not reach the fit-check service.');
  }
  let resp;
  try {
    resp = await fetchWithTimeout(s.serviceUrl + '/translate', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ result: source, output_lang: resultLang(job), api_key: s.apiKey || '' }),
    }, CHECK_TIMEOUT_MS);
  } catch (e) {
    throw new CheckError('offline', 'Could not reach the fit-check service.');
  }
  let body = null;
  try { body = await resp.json(); } catch (e) { /* not JSON */ }
  if (resp.status === 429) {
    throw new CheckError('quota', 'Free daily limit reached. Add your own Gemini API key in the extension options to keep checking today.', 'm_quota_server');
  }
  if (!resp.ok) {
    const detail = body && body.detail ? String(body.detail) : 'HTTP ' + resp.status;
    if (/overloaded|rate limit/i.test(detail)) throw new CheckError('busy', BUSY_MSG, 'm_busy');
    throw new CheckError('server', detail);
  }
  return body;
}

async function withBusyRetry(fn, onRetry) {
  try {
    return await fn();
  } catch (e) {
    if (e.code !== 'busy') throw e;
    onRetry();
    const { busyRetryMs } = await chrome.storage.local.get('busyRetryMs'); // tests shorten the wait
    await new Promise((r) => setTimeout(r, Number.isInteger(busyRetryMs) ? busyRetryMs : BUSY_RETRY_MS));
    return fn();
  }
}

function runCheckWithRetry(job, s, onWarming, onRetry) {
  return withBusyRetry(() => runCheck(job, s, onWarming), onRetry);
}

function otherLangKey(job, s) {
  return cacheKeyFor({ key: job.key, lang: resultLang(job) === 'fr' ? 'en' : 'fr' }, s);
}

async function handleCheck(job, force, tabId) {
  const s = await settings();
  const ckey = cacheKeyFor(job, s);
  const meta = { key: job.key, url: job.url, title: job.title, company: job.company, lang: resultLang(job) };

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
      send(tabId, { type: 'error', key: job.key, code: e.code || 'server', message: e.message, msgKey: e.msgKey, msgVars: e.msgVars });
    }
    return;
  }

  await setLast({ ...meta, state: 'loading' });
  const onWarming = () => {
    send(tabId, { type: 'status', key: job.key, state: 'warming' });
    setLast({ ...meta, state: 'warming' });
  };
  const onRetry = () => {
    send(tabId, { type: 'status', key: job.key, state: 'retrying' });
    setLast({ ...meta, state: 'retrying' });
  };
  // a result in the other language (not on Re-check): translate it rather than score again
  const other = force ? null : (await getCache())[otherLangKey(job, s)];
  const p = other
    // Gemini busy or offline: show the result at once with its text untranslated (not cached,
    // so the next switch tries again) rather than wait on a retry like a new check
    ? runTranslate(job, s, other.result, onWarming).catch(() => ({ ...other.result, untranslated: true }))
    : runCheckWithRetry(job, s, onWarming, onRetry);
  if (other) {
    send(tabId, { type: 'status', key: job.key, state: 'translating' });
    setLast({ ...meta, state: 'translating' });
  }
  inflight.set(ckey, p);
  keepAlive(true);
  try {
    const result = await p;
    const at = Date.now();
    if (!result.untranslated) await putCache(ckey, { result, at, url: job.url });
    // a new score makes the other language's copy stale: the next switch translates this one
    if (!other) await dropCache(otherLangKey(job, s));
    send(tabId, { type: 'result', key: job.key, result, cached: false, checkedAt: at });
    await setLast({ ...meta, state: 'done', result, cached: false, checkedAt: at });
  } catch (e) {
    const code = e.code || 'server';
    send(tabId, { type: 'error', key: job.key, code, message: e.message, msgKey: e.msgKey, msgVars: e.msgVars });
    await setLast({ ...meta, state: 'error', code, message: e.message, msgKey: e.msgKey, msgVars: e.msgVars });
  } finally {
    inflight.delete(ckey);
    keepAlive(false);
  }
}

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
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
      uiLang: s.uiLang,
    }));
    return true;
  }
  if (msg.type === 'getCached') {
    settings().then(async (s) => {
      const hit = (await getCache())[cacheKeyFor({ key: msg.key, lang: msg.lang }, s)];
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
