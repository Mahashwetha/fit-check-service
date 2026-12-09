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


# ── Spoken-language check ─────────────────────────────────────────────────────

FR_JD = ("Nous recherchons un développeur backend pour rejoindre notre équipe à Paris. Vous serez en charge "
         "de la conception et du développement des services en Python, avec les équipes produit et data. "
         "Vous avez au moins cinq ans d'expérience, vous aimez le travail en équipe et vous êtes à l'aise "
         "avec PostgreSQL et Kubernetes. Le poste est en CDI, avec deux jours de télétravail par semaine.")
EN_RESUME = ("Alex Sample, backend engineer. Six years of Python and PostgreSQL in the payments team. "
             "Built the services and the data pipelines that are used by the product, with a focus on "
             "testing and on the reliability of the platform for our customers in the region.")


def _result(**kw):
    r = {'score': 78, 'verdict': 'Good', 'matched': [], 'missing': [], 'partial': []}
    r.update(kw)
    return r


def test_detect_text_language():
    assert scorer.detect_text_language(FR_JD) == 'French'
    assert scorer.detect_text_language(EN_RESUME) == 'English'
    assert scorer.detect_text_language('too short') == ''


def test_normalize_language():
    assert scorer.normalize_language('Français (courant)') == 'French'
    assert scorer.normalize_language('anglais') == 'English'
    assert scorer.normalize_language('Swahili') == 'Swahili'


def test_missing_mandatory_language_caps_score_and_is_listed_missing():
    r = _result(matched=[{'skill': 'French', 'evidence': 'wrongly matched'}],
                languages_required=[{'language': 'French', 'level': 'mandatory'}])
    scorer.apply_language_check(r, '', EN_RESUME)
    assert r['language_status'] == 'not_met'
    assert r['score'] == scorer.LANGUAGE_CAP_SCORE and r['verdict'] == 'Moderate'
    assert r['language_capped'] is True
    assert {'skill': 'French', 'required': 'mandatory language, not on resume'} in r['missing']
    assert r['matched'] == []


def test_language_only_mentioned_in_jd_is_not_required():
    # Doctolib Principal AI Engineer: Gemini listed French as mandatory because of
    # "medical language models trained for French clinical text"; only English is asked for.
    jd = ('We build AI assistants for health professionals across Europe. '
          'You are fluent in English and recognise yourself in our values. '
          'Our DoctoBERT project introduces open-source medical language models trained for '
          'French clinical text, with applications in named entity recognition and retrieval. ') * 2
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'},
                                    {'language': 'English', 'level': 'mandatory'}])
    scorer.apply_language_check(r, jd, EN_RESUME)
    assert [l['language'] for l in r['languages']] == ['English']
    assert r['language_status'] == 'met' and r['language_capped'] is False


def test_language_asked_needs_a_requirement_word():
    assert scorer.language_asked('Fluent French and English required', 'French')
    assert scorer.language_asked('Anglais courant.', 'English')
    assert scorer.language_asked('Ability to work in French', 'French')
    assert scorer.language_asked('Languages\n- English\n- French', 'French')
    assert not scorer.language_asked('We serve French hospitals', 'French')
    assert not scorer.language_asked('a language model for French medical notes', 'French')


def test_low_score_is_not_raised_by_the_cap():
    r = _result(score=35, verdict='Weak', languages_required=[{'language': 'German', 'level': 'mandatory'}])
    scorer.apply_language_check(r, '', EN_RESUME)
    assert r['score'] == 35 and r['verdict'] == 'Weak' and r['language_capped'] is False


def test_language_on_resume_is_met():
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'}])
    scorer.apply_language_check(r, '', EN_RESUME + ' Languages: English (native), Français (courant).')
    assert r['language_status'] == 'met'
    assert r['score'] == 78 and r['language_capped'] is False


def test_nice_to_have_language_does_not_cap():
    r = _result(languages_required=[{'language': 'French', 'level': 'nice-to-have'}])
    scorer.apply_language_check(r, '', EN_RESUME)
    assert r['language_status'] == 'met'  # only mandatory or inferred languages count against the fit
    assert r['score'] == 78
    assert r['languages'][0]['met'] is False and r['languages'][0]['reason'] == 'missing'


def test_jd_written_in_french_is_flagged_without_cap():
    r = _result()
    scorer.apply_language_check(r, FR_JD, EN_RESUME)
    assert r['language_status'] == 'likely_not_met'
    assert [(l['language'], l['level'], l['met']) for l in r['languages']] == [('French', 'inferred', False)]
    assert r['score'] == 78


def test_resume_language_counts_as_spoken():
    r = _result(languages_required=[{'language': 'English', 'level': 'mandatory'}])
    scorer.apply_language_check(r, '', EN_RESUME)  # resume never says "English", but is written in it
    assert r['language_status'] == 'met'


def test_endpoint_returns_language_fields(client, monkeypatch):
    reply = dict(GEMINI_REPLY, languages_required=[{'language': 'French', 'level': 'mandatory'}],
                 languages_resume=['English'])
    monkeypatch.setattr(scorer, '_call_gemini', lambda *a, **k: json.dumps(reply))
    r = _post(client, {'jd_text': JD + ' Fluent French is mandatory.'})
    body = r.json()
    assert r.status_code == 200
    assert body['language_status'] == 'not_met'
    assert body['score'] == scorer.LANGUAGE_CAP_SCORE and body['verdict'] == 'Moderate'
    assert any(m['skill'] == 'French' for m in body['missing'])


# ── Language levels ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('text,expected', [
    ('Languages: English (native), French (B1)', {'English': 4, 'French': 2}),
    ('Fluent English, basic French', {'English': 3, 'French': 1}),
    ('French: courant; English: C1', {'French': 3, 'English': 3}),
    ('Anglais courant, Français langue maternelle', {'English': 3, 'French': 4}),
    ('English (native, bilingual), French A2', {'English': 4, 'French': 1}),
    ('English and French', {'English': None, 'French': None}),
])
def test_find_languages_with_levels(text, expected):
    assert scorer.find_languages(text) == expected


def test_level_below_required_caps_and_goes_to_partial():
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'}])
    scorer.apply_language_check(r, 'Fluent French is mandatory for this role.', EN_RESUME + ' Languages: French (A2).')
    fr = r['languages'][0]
    assert (fr['need'], fr['have'], fr['met'], fr['reason']) == ('fluent', 'basic', False, 'level')
    assert r['language_status'] == 'not_met' and r['score'] == scorer.LANGUAGE_CAP_SCORE
    assert {'skill': 'French', 'note': 'needs fluent, you have basic'} in r['partial']
    assert not any(m['skill'] == 'French' for m in r['missing'])


def test_required_without_level_means_fluent():
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'}])
    scorer.apply_language_check(r, '', EN_RESUME + ' French: intermediate.')
    assert r['languages'][0]['need'] == 'fluent' and r['languages'][0]['reason'] == 'level'


def test_explicit_lower_requirement_is_met_by_intermediate():
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'}])
    scorer.apply_language_check(r, 'Basic French is required to talk to the warehouse team.', EN_RESUME + ' French (B1).')
    assert r['languages'][0]['need'] == 'basic' and r['languages'][0]['met'] is True
    assert r['score'] == 78


def test_level_not_stated_counts_as_met():
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'}])
    scorer.apply_language_check(r, '', EN_RESUME + ' Languages: English, French.')
    assert r['languages'][0]['met'] is True and r['languages'][0]['have'] is None


def test_my_languages_override_the_resume():
    resume = EN_RESUME + ' Languages: French (fluent).'
    r = _result(languages_required=[{'language': 'French', 'level': 'mandatory'}],
                languages_resume=[{'language': 'French', 'level': 'fluent'}])
    scorer.apply_language_check(r, '', resume, my_languages='English: native, French: B1')
    assert r['language_source'] == 'settings'
    assert r['languages'][0]['have'] == 'intermediate' and r['languages'][0]['met'] is False
    assert r['score'] == scorer.LANGUAGE_CAP_SCORE


def test_my_languages_sent_to_endpoint(client, monkeypatch):
    reply = dict(GEMINI_REPLY, languages_required=[{'language': 'French', 'level': 'mandatory'}])
    monkeypatch.setattr(scorer, '_call_gemini', lambda *a, **k: json.dumps(reply))
    r = _post(client, {'jd_text': JD + ' Fluent French is mandatory.', 'my_languages': 'French: C1'})
    body = r.json()
    assert body['language_source'] == 'settings' and body['language_status'] == 'met'
    assert body['score'] == 72


# ── Cover letter from page text (browser extension) ──────────────────────────

COVER_REPLY = {
    'candidate_name': 'Jane Doe', 'opening_type': 'capability',
    'opening_para': 'Acme needs strong Python services. I have built them for five years.',
    'company_value_prop': 'data platforms', 'role_hook': 'building services',
    'matched_para': 'I built REST APIs with FastAPI and PostgreSQL.',
    'gap_para': 'I have not used Kafka, but I built data pipelines.',
    'motivation_sentence': 'I want to keep building reliable backend services',
}
PROFILE_REPLY = {'location': '', 'languages': [], 'project_names': [], 'projects_para': ''}


def _cover_gemini(calls):
    def fake(prompt, api_key='', temperature=0.2):
        calls['prompts'].append(prompt)
        return json.dumps(PROFILE_REPLY if prompt.startswith('Extract facts') else COVER_REPLY)
    return fake


def _post_cover(client, data):
    files = {'resume': ('resume.docx', _resume_docx(),
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document')}
    return client.post('/cover-letter', data=data, files=files)


def test_cover_letter_uses_jd_text_without_fetching(client, monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', _cover_gemini(client.calls))
    jd = 'MARKER-cl We need a backend engineer with Python, FastAPI and Kafka. ' * 4
    r = _post_cover(client, {'jd_text': jd, 'url': 'https://www.linkedin.com/jobs/view/1/',
                             'title': 'Backend Engineer', 'company': 'Acme'})
    assert r.status_code == 200, r.text
    body = r.json()
    assert 'Acme needs strong Python services.' in body['text']
    assert body['text'].rstrip().endswith('Jane')
    assert body['profile']['fingerprint']
    assert client.calls['fetched'] == []
    assert any('MARKER-cl' in p for p in client.calls['prompts'])


def test_cover_letter_reuses_profile(client, monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', _cover_gemini(client.calls))
    jd = 'We need a backend engineer with Python, FastAPI and Kafka for our platform. ' * 3
    first = _post_cover(client, {'jd_text': jd, 'company': 'Acme'}).json()
    n = len(client.calls['prompts'])
    _post_cover(client, {'jd_text': jd, 'company': 'Acme', 'profile': json.dumps(first['profile'])})
    assert len(client.calls['prompts']) == n + 1  # no second profile call


def test_cover_letter_needs_url_or_text(client):
    r = _post_cover(client, {'jd_text': 'too short'})
    assert r.status_code == 400


def test_cover_letter_url_still_fetches(client, monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', _cover_gemini(client.calls))
    r = _post_cover(client, {'url': 'https://example.com/job'})
    assert client.calls['fetched'] == ['https://example.com/job']
    assert r.status_code == 400  # the fake fetch finds no description


def test_cover_letter_cors_for_extension(client):
    r = client.options('/cover-letter', headers={
        'Origin': 'chrome-extension://' + 'a' * 32, 'Access-Control-Request-Method': 'POST'})
    assert r.headers.get('access-control-allow-origin') == 'chrome-extension://' + 'a' * 32


def test_cover_letter_is_generic_by_default(client, monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', _cover_gemini(client.calls))
    jd = 'We need a backend engineer with Python, FastAPI and Kafka for our platform. ' * 3
    text = _post_cover(client, {'jd_text': jd, 'company': 'Acme'}).json()['text']
    assert text.startswith('Dear Hiring Manager,\n')
    assert 'open to' not in text and 'engineering goals' not in text
    assert 'I want to keep building reliable backend services.' in text
    assert "how my background fits Acme's goals." in text


def test_cover_letter_preferences(client, monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', _cover_gemini(client.calls))
    jd = 'We need a backend engineer with Python, FastAPI and Kafka for our platform. ' * 3
    text = _post_cover(client, {'jd_text': jd, 'company': 'Acme', 'greeting': '  Respected Hiring Manager ',
                                'work_mode': 'remote, hybrid, or on-site'}).json()['text']
    assert text.startswith('Respected Hiring Manager,\n')
    assert 'I am open to remote, hybrid, or on-site roles.' in text


def test_cover_letter_drops_cliche_motivation():
    import cover_letter_gen as clg
    assert clg._motivation({'motivation_sentence': 'I am excited to join.'}) == ''
    assert clg._greeting('x' * 200).endswith(',') and len(clg._greeting('x' * 200)) <= 81
