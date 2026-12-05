// Fit-Check options: resume, Gemini key, service URL, auto-check.
const DEFAULT_SERVICE = 'https://fit-check-service.onrender.com';
const MAX_BYTES = 5 * 1024 * 1024;
const $ = (id) => document.getElementById(id);

function status(text, ok = true) {
  const el = $('status');
  el.textContent = text;
  el.className = ok ? 'ok' : 'bad';
}

function showResume(meta) {
  $('resumeInfo').textContent = meta
    ? `Saved: ${meta.name} (${Math.round(meta.size / 1024)} KB, ${new Date(meta.savedAt).toLocaleString()})`
    : 'No resume saved.';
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
  const s = await chrome.storage.local.get(['serviceUrl', 'apiKey', 'autoCheck', 'resumeMeta', 'myLanguages', 'maxApplicants', 'letterGreeting', 'workMode']);
  $('serviceUrl').value = s.serviceUrl || DEFAULT_SERVICE;
  $('apiKey').value = s.apiKey || '';
  $('myLanguages').value = s.myLanguages || '';
  $('letterGreeting').value = s.letterGreeting || '';
  $('workMode').value = s.workMode || '';
  $('autoCheck').checked = s.autoCheck !== false;
  $('maxApplicants').value = Number.isInteger(s.maxApplicants) ? s.maxApplicants : 25;
  showResume(s.resumeMeta);
}

$('resumeFile').addEventListener('change', async () => {
  const f = $('resumeFile').files[0];
  if (!f) return;
  if (!/\.(pdf|docx)$/i.test(f.name)) { status('Use a PDF or DOCX file.', false); return; }
  if (f.size > MAX_BYTES) { status('That file is over 5 MB.', false); return; }
  const data = toBase64(await f.arrayBuffer());
  const meta = { name: f.name, size: f.size, savedAt: Date.now() };
  // savedAt is part of the cache key, so a new resume never reuses old results
  await chrome.storage.local.set({ resume: { name: f.name, type: f.type, data }, resumeMeta: meta });
  showResume(meta);
  status('Resume saved.');
});

$('save').addEventListener('click', async () => {
  let url = $('serviceUrl').value.trim().replace(/\/+$/, '') || DEFAULT_SERVICE;
  const maxRaw = $('maxApplicants').value.trim();
  const maxApplicants = maxRaw === '' ? 0 : parseInt(maxRaw, 10);
  if (!Number.isInteger(maxApplicants) || maxApplicants < 0) { status('Applicant limit must be a whole number (0 for no limit).', false); return; }
  if (!/^https?:\/\//i.test(url)) { status('Service URL must start with http:// or https://', false); return; }
  await chrome.storage.local.set({
    serviceUrl: url,
    apiKey: $('apiKey').value.trim(),
    myLanguages: $('myLanguages').value.trim().slice(0, 300),
    autoCheck: $('autoCheck').checked,
    maxApplicants,
    letterGreeting: $('letterGreeting').value.trim().slice(0, 80),
    workMode: $('workMode').value.trim().slice(0, 80),
  });
  $('maxApplicants').value = maxApplicants;
  $('serviceUrl').value = url;
  status('Saved.');
});

$('test').addEventListener('click', async () => {
  const url = ($('serviceUrl').value.trim() || DEFAULT_SERVICE).replace(/\/+$/, '');
  status('Contacting the service (a sleeping free instance takes up to a minute)...');
  try {
    const r = await fetch(url + '/config');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const c = await r.json();
    status(c.key_configured
      ? 'Connected. The service has its own Gemini key, free daily checks apply.'
      : 'Connected. The service has no Gemini key, so add your own above.');
  } catch (e) {
    status('Could not reach the service: ' + e.message, false);
  }
});

$('clear').addEventListener('click', async () => {
  await chrome.storage.local.remove(['cache', 'lastStatus', 'letters']);
  status('Cached results and cover letters cleared.');
});

load();
