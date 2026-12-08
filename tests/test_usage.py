"""Persistent usage counters (usage.py) and the /stats endpoint."""

import sqlite3
from datetime import date

import pytest
from fastapi.testclient import TestClient

import main
import scorer
import usage


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    monkeypatch.setattr(usage, '_store', usage._Sqlite(str(tmp_path / 'u.db')))
    return tmp_path / 'u.db'


def test_counts_and_breakdowns(fresh):
    usage.record('check', ip='1.2.3.4', client='extension', lang='fr', site='apec.fr', sync=True)
    usage.record('check', ip='1.2.3.4', client='extension', lang='en', own_key=True, site='linkedin.com', sync=True)
    usage.record('check', ip='5.6.7.8', client='web', sync=True)
    usage.record('translate', ip='1.2.3.4', client='extension', sync=True)
    usage.record('error', ip='9.9.9.9', client='extension', sync=True)
    s = usage.summary(7)
    a = s['all_time']
    assert s['storage'] == 'sqlite'
    assert (a['checks'], a['translations'], a['errors']) == (3, 1, 1)
    assert a['by_client'] == {'extension': 2, 'web': 1}
    assert a['by_lang'] == {'en': 2, 'fr': 1}
    assert a['by_key'] == {'shared': 2, 'own': 1}
    assert a['by_site'] == {'apec.fr': 1, 'linkedin.com': 1}
    today = s['last_7_days']['daily'][0]
    assert today['date'] == date.today().isoformat()
    assert today['users'] == 2, 'two distinct IPs checked or translated today (errors not counted)'


def test_no_ip_stored(fresh):
    usage.record('check', ip='203.0.113.77', client='web', sync=True)
    dump = '\n'.join(sqlite3.connect(fresh).iterdump())
    assert '203.0.113.77' not in dump


def test_user_hash_changes_every_day():
    a = usage._user_hash('1.2.3.4', '2026-12-08')
    assert a == usage._user_hash('1.2.3.4', '2026-12-08')
    assert a != usage._user_hash('1.2.3.4', '2026-12-09')


def test_helpers():
    assert usage.site_of('https://www.linkedin.com/jobs/view/1') == 'linkedin.com'
    assert usage.site_of('') == ''
    assert usage.client_of('chrome-extension://' + 'a' * 32, '/fit-check') == 'extension'
    assert usage.client_of('', '/fit-check/json') == 'api'
    assert usage.client_of('', '/fit-check') == 'web'


def test_storage_failure_never_breaks(monkeypatch):
    class Broken:
        def record(self, *a):
            raise OSError('disk gone')
    monkeypatch.setattr(usage, '_store', Broken())
    usage.record('check', ip='1.1.1.1', sync=True)  # no exception


def test_upstash_commands(monkeypatch):
    sent = []

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return [{'result': 1} for _ in sent[-1]]

    def post(url, headers, json, timeout):
        assert url == 'https://x.upstash.io/pipeline' and headers['Authorization'] == 'Bearer t'
        sent.append(json)
        return Resp()

    monkeypatch.setattr(usage.requests, 'post', post)
    up = usage._Upstash('https://x.upstash.io/', 't')
    up.record('2026-12-08', ['check', 'check:client:web'], 'abc')
    cmds = sent[0]
    assert ['HINCRBY', 'fc:day:2026-12-08', 'check', 1] in cmds
    assert ['HINCRBY', 'fc:total', 'check:client:web', 1] in cmds
    assert ['PFADD', 'fc:users:2026-12-08', 'abc'] in cmds


def _docx(text):
    import io
    import docx
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _fake_gemini(prompt, api_key='', temperature=0.2, attempts=3):
    import json
    return json.dumps({'score': 70, 'verdict': 'Good', 'title': 'T', 'company': 'C', 'matched': [],
                       'missing': [], 'partial': [], 'recommendation': 'apply', 'company_blurb': '',
                       'role_blurb': '', 'language': '', 'languages_required': [], 'languages_resume': []})


def test_endpoint_records_and_stats_token(fresh, monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', _fake_gemini)
    monkeypatch.setattr(usage, 'SYNC', True)
    c = TestClient(main.app)
    jd = 'We need a Python backend engineer to build APIs and data services. ' * 5
    r = c.post('/fit-check', data={'jd_text': jd, 'url': 'https://www.apec.fr/x', 'output_lang': 'fr', 'api_key': 'k'},
               files={'resume': ('cv.docx', _docx('Python engineer with ten years of backend services and APIs. ' * 3))},
               headers={'origin': 'chrome-extension://' + 'b' * 32})
    assert r.status_code == 200, r.text
    a = c.get('/stats').json()['usage']['all_time']
    assert a['checks'] == 1 and a['by_client'] == {'extension': 1} and a['by_site'] == {'apec.fr': 1}
    assert a['by_lang'] == {'fr': 1} and a['by_key'] == {'own': 1}

    monkeypatch.setenv('STATS_TOKEN', 'sekret')
    assert 'usage' not in c.get('/stats').json()
    assert 'usage' in c.get('/stats?token=sekret').json()

