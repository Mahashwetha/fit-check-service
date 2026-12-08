// Fit-Check options: resume, Gemini key, service URL, auto-check.
const DEFAULT_SERVICE = 'https://fit-check-service.onrender.com';
const MAX_BYTES = 5 * 1024 * 1024;
const $ = (id) => document.getElementById(id);
const I = globalThis.FitCheckI18n;
let L = 'en';
const T = (key, vars) => I.t(L, key, vars);
let resumeMeta = null;

// auto = the browser's language here (there is no job posting on this page)
function applyLang(setting) {
  L = I.resolve(setting, I.browserLang());
  I.apply(document, L);
  document.title = T('o_title');
  showResume(resumeMeta);
}

function status(text, ok = true) {
  const el = $('status');
  el.textContent = text;
  el.className = ok ? 'ok' : 'bad';
}

function showResume(meta) {
  resumeMeta = meta || null;
  $('resumeInfo').textContent = meta
    ? T('o_resume_saved', { name: meta.name, kb: Math.round(meta.size / 1024), date: new Date(meta.savedAt).toLocaleString(L) })
    : T('o_resume_none');
}

function toBase64(buf) {
  const bytes = new Uint8Array(buf);
  let bin = '';
  for (let i = 0; i < bytes.length; i += 0x8000) {
    bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  }
  return btoa(bin);
}

async function load() {
  const s = await chrome.storage.local.get(['serviceUrl', 'apiKey', 'autoCheck', 'resumeMeta', 'myLanguages', 'maxApplicants', 'uiLang']);
  $('uiLang').value = ['en', 'fr'].includes(s.uiLang) ? s.uiLang : 'auto';
  applyLang($('uiLang').value);
  $('serviceUrl').value = s.serviceUrl || DEFAULT_SERVICE;
  $('apiKey').value = s.apiKey || '';
  $('myLanguages').value = s.myLanguages || '';
  $('autoCheck').checked = s.autoCheck !== false;
  $('maxApplicants').value = Number.isInteger(s.maxApplicants) ? s.maxApplicants : 25;
  showResume(s.resumeMeta);
}

// preview the language as soon as it is picked; it is stored with Save
$('uiLang').addEventListener('change', () => applyLang($('uiLang').value));

$('resumeFile').addEventListener('change', async () => {
  const f = $('resumeFile').files[0];
  if (!f) return;
  if (!/\.(pdf|docx)$/i.test(f.name)) { status(T('s_bad_type'), false); return; }
  if (f.size > MAX_BYTES) { status(T('s_too_big'), false); return; }
  const data = toBase64(await f.arrayBuffer());
  const meta = { name: f.name, size: f.size, savedAt: Date.now() };
  // savedAt is part of the cache key, so a new resume never reuses old results
  await chrome.storage.local.set({ resume: { name: f.name, type: f.type, data }, resumeMeta: meta });
  showResume(meta);
  status(T('s_resume_saved'));
});

$('save').addEventListener('click', async () => {
  let url = $('serviceUrl').value.trim().replace(/\/+$/, '') || DEFAULT_SERVICE;
  const maxRaw = $('maxApplicants').value.trim();
  const maxApplicants = maxRaw === '' ? 0 : parseInt(maxRaw, 10);
  if (!Number.isInteger(maxApplicants) || maxApplicants < 0) { status(T('s_bad_max'), false); return; }
  if (!/^https?:\/\//i.test(url)) { status(T('s_bad_url'), false); return; }
  await chrome.storage.local.set({
    serviceUrl: url,
    apiKey: $('apiKey').value.trim(),
    myLanguages: $('myLanguages').value.trim().slice(0, 300),
    autoCheck: $('autoCheck').checked,
    maxApplicants,
    uiLang: $('uiLang').value,
  });
  $('maxApplicants').value = maxApplicants;
  $('serviceUrl').value = url;
  status(T('s_saved'));
});

$('test').addEventListener('click', async () => {
  const url = ($('serviceUrl').value.trim() || DEFAULT_SERVICE).replace(/\/+$/, '');
  status(T('s_contacting'));
  try {
    const r = await fetch(url + '/config');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const c = await r.json();
    status(T(c.key_configured ? (url === DEFAULT_SERVICE ? 's_conn_free' : 's_conn_key') : 's_conn_nokey'));
  } catch (e) {
    status(T('s_conn_fail', { err: e.message }), false);
  }
});

$('clear').addEventListener('click', async () => {
  await chrome.storage.local.remove(['cache', 'lastStatus']);
  status(T('s_cleared'));
});

load();
