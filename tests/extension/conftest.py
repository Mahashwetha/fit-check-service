"""End-to-end harness for the browser extension.

- Runs the real FastAPI app (main.py) in a thread; only the Gemini call is mocked.
- Launches Chromium with the unpacked extension (Playwright).
- Serves fixture job pages under the real job-site URLs via request routing, so the
  manifest's content-script matches apply exactly as on the live sites.

Run:  python -m pytest tests/extension -q
Live site checks (real network):  set FITCHECK_LIVE=1
"""

import asyncio
import io
import json
import os
import re
import socket
import sys
import threading
import time
from pathlib import Path

import pytest

pytest.importorskip('playwright')
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
EXT_DIR = ROOT / 'extension'
FIXTURES = Path(__file__).parent / 'fixtures'
sys.path.insert(0, str(ROOT))

import main  # noqa: E402
import scorer  # noqa: E402


# ── Fake Gemini: score depends on the marker found in the prompt ──────────────

class GeminiLog:
    def __init__(self):
        self.prompts = []
        self.lock = threading.Lock()

    def reset(self):
        with self.lock:
            self.prompts.clear()

    def markers(self):
        with self.lock:
            return [m for p in self.prompts for m in re.findall(r'MARKER-[\w-]+', p)]


GEMINI = GeminiLog()
SCORES = {'MARKER-li-222': (84, 'Strong'), 'MARKER-li-444': (84, 'Strong'), 'MARKER-fr-required': (78, 'Good')}
LANGS = {'MARKER-fr-required': [{'language': 'French', 'level': 'mandatory'}]}


def fake_gemini(prompt, api_key='', temperature=0.2, attempts=3):
    with GEMINI.lock:
        GEMINI.prompts.append(prompt)
    marker = (re.findall(r'MARKER-[\w-]+', prompt) or [''])[0]
    if prompt.startswith('Translate every value'):  # language switch: tag each text with the target
        tag = '[FR] ' if 'into French' in prompt else '[EN] '
        texts = json.loads(prompt[prompt.index('{'):])
        return json.dumps({k: tag + v for k, v in texts.items()})
    if prompt.startswith('Extract facts'):  # cover letter: per-resume profile
        return json.dumps({'location': '', 'languages': [], 'project_names': [], 'projects_para': ''})
    if prompt.startswith('You are a cover letter writer'):
        return json.dumps({
            'candidate_name': 'Test Candidate', 'opening_type': 'capability',
            'opening_para': 'Acme needs Python services. I have built them for years.',
            'company_value_prop': 'data platforms', 'role_hook': 'building services',
            'matched_para': f'LETTER-{marker} I built Python services on PostgreSQL.',
            'gap_para': 'I have not used Kafka in production.',
            'motivation_sentence': 'I want to keep building reliable data services.',
        })
    score, verdict = SCORES.get(marker, (71, 'Good'))
    return json.dumps({
        'score': score, 'verdict': verdict, 'title': '', 'company': '',
        'matched': [{'skill': 'Python', 'evidence': 'backend services'}],
        'missing': [{'skill': 'Kafka', 'required': 'mandatory'}],
        'partial': [{'skill': 'Terraform', 'note': 'used Ansible instead'}],
        'recommendation': 'Apply with a cover note.',
        'company_blurb': 'Builds data platforms.', 'role_blurb': 'Runs Python services.',
        'language': 'English required',
        'languages_required': LANGS.get(marker, []),
        'languages_resume': ['English'],
    })


# ── Real app in a thread, with a switch to make /health slow (cold start) ─────

class SlowHealth:
    """ASGI wrapper: delays /health while `delay` > 0, like a sleeping Render instance."""

    def __init__(self, app):
        self.app = app
        self.delay = 0.0

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http' and scope['path'] == '/health' and self.delay:
            await asyncio.sleep(self.delay)
        await self.app(scope, receive, send)


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture(scope='session')
def service():
    import uvicorn
    scorer._call_gemini = fake_gemini
    wrapped = SlowHealth(main.app)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(wrapped, host='127.0.0.1', port=port, log_level='warning'))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    wrapped.base = f'http://127.0.0.1:{port}'
    yield wrapped
    server.should_exit = True
    t.join(timeout=5)


@pytest.fixture(scope='session')
def resume_file(tmp_path_factory):
    from docx import Document
    doc = Document()
    doc.add_paragraph('Alex Sample, Backend Engineer. Six years of Python, FastAPI and PostgreSQL, '
                      'Docker and CI/CD. Built REST APIs and data pipelines.')
    p = tmp_path_factory.mktemp('resume') / 'resume_sample.docx'
    buf = io.BytesIO()
    doc.save(buf)
    p.write_bytes(buf.getvalue())
    return p


# ── Browser with the extension ────────────────────────────────────────────────

# URL pattern -> fixture file. Order matters: first match wins.
ROUTES = [
    (r'^https://job-boards\.greenhouse\.io/acme/jobs/999$', 'greenhouse_short.html'),
    (r'^https://job-boards\.greenhouse\.io/acme/jobs/777$', 'greenhouse_fr_required.html'),
    (r'^https://job-boards\.greenhouse\.io/acme/jobs/888$', 'greenhouse_fr_written.html'),
    (r'^https://job-boards\.greenhouse\.io/acme/jobs/\d+', 'greenhouse.html'),
    (r'^https://jobs\.lever\.co/acme/[0-9a-f-]{36}', 'lever.html'),
    (r'^https://jobs\.ashbyhq\.com/acme/[0-9a-f-]{36}', 'ashby.html'),
    (r'^https://apply\.workable\.com/acme/j/\w+', 'workable.html'),
    (r'^https://jobs\.smartrecruiters\.com/Acme/\d+', 'smartrecruiters.html'),
    (r'^https://www\.welcometothejungle\.com/fr/companies/acme/jobs/', 'wttj.html'),
    (r'^https://fr\.indeed\.com/jobs', 'indeed.html'),
    (r'^https://www\.apec\.fr/candidat/recherche-emploi\.html/emploi/detail-offre/222222222W', 'apec_stale_ld.html'),
    (r'^https://www\.apec\.fr/candidat/recherche-emploi\.html/emploi/detail-offre/\d+[A-Z]', 'apec.html'),
    (r'^https://www\.linkedin\.com/jobs/view/5550000001', 'linkedin_crowded.html'),
    (r'^https://www\.linkedin\.com/jobs/view/5550000002', 'linkedin_crowded_fr.html'),
    (r'^https://www\.linkedin\.com/jobs/view/5550000003', 'linkedin_few.html'),
    (r'^https://www\.linkedin\.com/jobs/view/', 'linkedin_view.html'),
    (r'^https://www\.linkedin\.com/jobs/search/', 'linkedin_search.html'),
    (r'^https://www\.linkedin\.com/jobs/search-results/', 'linkedin_search_results.html'),
    # pages on a supported host that are not job postings: no auto-check, manual only
    (r'^https://jobs\.lever\.co/acme/about', 'generic.html'),
    (r'^https://jobs\.lever\.co/acme/empty', 'empty.html'),
]


def _route_handler(route):
    url = route.request.url
    if route.request.resource_type == 'document':
        for pattern, name in ROUTES:
            if re.match(pattern, url):
                return route.fulfill(status=200, content_type='text/html; charset=utf-8',
                                     body=(FIXTURES / name).read_text(encoding='utf-8'))
        return route.fulfill(status=404, body='not a fixture')
    return route.abort()  # no real network from fixture pages


class Ext:
    """Handle on the browser context, the extension's service worker and helpers."""

    def __init__(self, context, sw, service):
        self.context = context
        self.sw = sw
        self.service = service
        self.id = sw.url.split('/')[2]

    def storage(self):
        return self.sw.evaluate('chrome.storage.local.get(null)')

    def set_storage(self, obj):
        self.sw.evaluate('(o) => chrome.storage.local.set(o)', obj)

    def clear_storage(self):
        self.sw.evaluate('chrome.storage.local.clear()')

    def page(self, url):
        p = self.context.new_page()
        p.goto(url)
        return p

    def options(self):
        p = self.context.new_page()
        p.goto(f'chrome-extension://{self.id}/options.html')
        return p


@pytest.fixture(scope='session')
def browser_ctx(service, tmp_path_factory):
    profile = tmp_path_factory.mktemp('chrome-profile')
    headless = os.environ.get('FITCHECK_HEADED') != '1'
    with sync_playwright() as pw:
        ctx = pw.chromium.launch_persistent_context(
            str(profile),
            channel='chromium',  # full Chromium (new headless) supports extensions
            headless=headless,
            args=[f'--disable-extensions-except={EXT_DIR}', f'--load-extension={EXT_DIR}'],
        )
        # only job-site (https) requests are routed; the extension's calls to the local
        # service must not wait on this Python handler
        ctx.route(re.compile(r'^https://'), _route_handler)
        sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event('serviceworker')
        # the install handler opens the options page; close it
        time.sleep(1)
        for p in ctx.pages:
            if p.url.startswith('chrome-extension://'):
                p.close()
        yield Ext(ctx, sw, service)
        ctx.close()


@pytest.fixture
def ext(browser_ctx, resume_file):
    """Fresh state per test: resume saved, local service, auto-check on, no cache."""
    browser_ctx.clear_storage()
    import base64
    browser_ctx.set_storage({
        'serviceUrl': browser_ctx.service.base,
        'autoCheck': True,
        'resume': {'name': resume_file.name, 'type': '', 'data': base64.b64encode(resume_file.read_bytes()).decode()},
        'resumeMeta': {'name': resume_file.name, 'size': resume_file.stat().st_size, 'savedAt': 1},
    })
    GEMINI.reset()
    main._quota.clear()
    browser_ctx.service.delay = 0
    yield browser_ctx
    for p in browser_ctx.context.pages:
        p.close()
