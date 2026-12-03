"""Tests for the raw job description path (browser extension) and CORS.

Gemini and the URL fetcher are mocked, so these run offline:
    python -m pytest tests -q
"""

import io
import json
import os
import sys

import pytest
from docx import Document
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import main  # noqa: E402
import scorer  # noqa: E402

JD = (
    'Senior Backend Engineer at Acme Payments. You will build Python and FastAPI services, '
    'design PostgreSQL schemas and run them on Kubernetes. Kafka experience is a plus. '
    'English required.'
)

GEMINI_REPLY = {
    'score': 72,
    'verdict': 'Good',
    'title': 'Senior Backend Engineer',
    'company': 'Acme Payments',
    'matched': [
        {'skill': 'Python', 'evidence': 'five years of Python'},
        {'skill': 'Excel', 'evidence': 'reporting'},  # not in the JD, must be demoted
    ],
    'missing': [{'skill': 'Kafka', 'required': 'nice-to-have'}],
    'partial': [],
    'recommendation': 'Apply.',
    'company_blurb': 'Acme builds payments.',
    'role_blurb': 'Backend services.',
    'language': 'English required',
}


def _resume_docx() -> bytes:
    doc = Document()
    doc.add_paragraph('Jane Doe, Backend Engineer. Five years of Python, FastAPI and PostgreSQL. '
                      'Built REST APIs and data pipelines. Used Excel for reporting.')
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.fixture
def client(monkeypatch):
    calls = {'prompts': [], 'fetched': []}

    def fake_gemini(prompt, api_key='', temperature=0.2):
        calls['prompts'].append(prompt)
        return json.dumps(GEMINI_REPLY)

    def fake_fetch(url):
        calls['fetched'].append(url)
        return '', '', ''

    monkeypatch.setattr(scorer, '_call_gemini', fake_gemini)
    monkeypatch.setattr(scorer, 'fetch_job_info', fake_fetch)
    main._quota.clear()
    c = TestClient(main.app)
    c.calls = calls
    return c


def _post(client, data, headers=None):
    files = {'resume': ('resume.docx', _resume_docx(),
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document')}
    return client.post('/fit-check', data=data, files=files, headers=headers or {})


def test_jd_text_is_scored_without_fetching_url(client):
    r = _post(client, {'jd_text': JD, 'url': 'https://www.linkedin.com/jobs/view/123'})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['description_used'] is True
    assert body['score'] == 72
    assert client.calls['fetched'] == []  # url is metadata only
    assert 'FastAPI services' in client.calls['prompts'][0]
    # skill post-filter runs against the supplied text
    assert [m['skill'] for m in body['matched']] == ['Python']
    assert [m['skill'] for m in body['extra']] == ['Excel']
    assert body['url'] == 'https://www.linkedin.com/jobs/view/123'
    assert body['free_remaining'] == main.DAILY_FREE_LIMIT - 1


def test_jd_text_without_url(client):
    r = _post(client, {'jd_text': JD, 'title': 'Backend Engineer', 'company': 'Acme'})
    assert r.status_code == 200, r.text
    assert r.json()['url'] == ''


def test_url_only_still_fetches(client):
    r = _post(client, {'url': 'https://example.com/job/1'})
    assert r.status_code == 200, r.text
    assert client.calls['fetched'] == ['https://example.com/job/1']
    assert r.json()['description_used'] is False


def test_short_jd_text_and_no_url_is_rejected(client):
    r = _post(client, {'jd_text': 'too short'})
    assert r.status_code == 400
    assert client.calls['prompts'] == []


def test_jd_text_is_cleaned_and_capped():
    text = 'word  \n\t ' * 10000
    out = scorer.clean_jd_text(text)
    assert '  ' not in out and '\n' not in out
    assert len(out) <= scorer.JD_TEXT_MAX_CHARS


def test_free_limit_applies_and_own_key_bypasses(client, monkeypatch):
    monkeypatch.setattr(main, 'DAILY_FREE_LIMIT', 1)
    assert _post(client, {'jd_text': JD}).status_code == 200
    r = _post(client, {'jd_text': JD})
    assert r.status_code == 429 and r.json()['detail'] == 'daily_limit_reached'
    assert _post(client, {'jd_text': JD, 'api_key': 'user-key'}).status_code == 200


def test_cors_allows_extension_origin(client):
    origin = 'chrome-extension://' + 'a' * 32
    r = client.options('/fit-check', headers={
        'Origin': origin,
        'Access-Control-Request-Method': 'POST',
    })
    assert r.status_code == 200
    assert r.headers['access-control-allow-origin'] == origin


def test_cors_rejects_other_origins(client):
    r = client.options('/fit-check', headers={
        'Origin': 'https://evil.example',
        'Access-Control-Request-Method': 'POST',
    })
    assert 'access-control-allow-origin' not in r.headers
