"""_call_gemini falls back to the next model when one is out of quota (429) or still overloaded.

requests.post is faked, so these run offline:
    python -m pytest tests/test_gemini_fallback.py -q
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import scorer  # noqa: E402

# the extension e2e suite replaces scorer._call_gemini for the whole session: keep the real one
REAL_CALL_GEMINI = scorer._call_gemini


class FakeResp:
    def __init__(self, status, text='OK'):
        self.status_code = status
        self._text = text

    def json(self):
        return {'candidates': [{'content': {'parts': [{'text': self._text}]}}]}

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            raise requests.exceptions.HTTPError(str(self.status_code))


@pytest.fixture
def calls(monkeypatch):
    """Records (model, payload) per request; set calls.replies[model] = [status, ...] to script answers."""
    class Log(list):
        pass
    log = Log()
    log.replies = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        model = url.split('/models/')[1].split(':')[0]
        log.append((model, json))
        statuses = log.replies.get(model, [200])
        status = statuses.pop(0) if len(statuses) > 1 else statuses[0]
        return FakeResp(status, text=f'reply from {model}')

    monkeypatch.setattr(scorer, '_call_gemini', REAL_CALL_GEMINI)
    monkeypatch.setattr(scorer.requests, 'post', fake_post)
    monkeypatch.setattr(scorer.time, 'sleep', lambda s: None)
    return log


def test_first_model_used_when_it_works(calls):
    assert scorer._call_gemini('hi', api_key='k') == 'reply from gemini-2.5-flash-lite'
    assert [m for m, _ in calls] == ['gemini-2.5-flash-lite']


def test_falls_back_to_flash_when_flash_lite_out_of_quota(calls):
    calls.replies['gemini-2.5-flash-lite'] = [429]
    assert scorer._call_gemini('hi', api_key='k') == 'reply from gemini-2.5-flash'
    assert [m for m, _ in calls] == ['gemini-2.5-flash-lite', 'gemini-2.5-flash']
    # flash runs without thinking so it answers as fast as flash-lite
    assert calls[1][1]['generationConfig']['thinkingConfig'] == {'thinkingBudget': 0}
    assert 'thinkingConfig' not in calls[0][1]['generationConfig']


def test_rate_limit_message_when_every_model_out_of_quota(calls):
    calls.replies['gemini-2.5-flash-lite'] = [429]
    calls.replies['gemini-2.5-flash'] = [429]
    with pytest.raises(RuntimeError, match='rate limit'):
        scorer._call_gemini('hi', api_key='k')


def test_falls_back_when_flash_lite_stays_overloaded(calls):
    calls.replies['gemini-2.5-flash-lite'] = [503]
    assert scorer._call_gemini('hi', api_key='k', attempts=3) == 'reply from gemini-2.5-flash'
    assert [m for m, _ in calls].count('gemini-2.5-flash-lite') == 3  # its retries come first


def test_overloaded_message_when_every_model_busy(calls):
    calls.replies['gemini-2.5-flash-lite'] = [503]
    calls.replies['gemini-2.5-flash'] = [503]
    with pytest.raises(RuntimeError, match='overloaded'):
        scorer._call_gemini('hi', api_key='k', attempts=1)


def test_one_quota_and_one_busy_reports_rate_limit(calls):
    # out of quota is the lasting problem, so it is the message the extension shows
    calls.replies['gemini-2.5-flash-lite'] = [429]
    calls.replies['gemini-2.5-flash'] = [503]
    with pytest.raises(RuntimeError, match='rate limit'):
        scorer._call_gemini('hi', api_key='k', attempts=1)


def test_invalid_key_stops_at_once(calls):
    calls.replies['gemini-2.5-flash-lite'] = [401]
    with pytest.raises(RuntimeError, match='Invalid Gemini API key'):
        scorer._call_gemini('hi', api_key='bad')
    assert [m for m, _ in calls] == ['gemini-2.5-flash-lite']


def test_retry_recovers_on_same_model(calls):
    calls.replies['gemini-2.5-flash-lite'] = [503, 200]
    assert scorer._call_gemini('hi', api_key='k') == 'reply from gemini-2.5-flash-lite'
    assert [m for m, _ in calls] == ['gemini-2.5-flash-lite', 'gemini-2.5-flash-lite']


def test_reply_split_in_parts_is_joined(monkeypatch):
    class R:
        status_code = 200
        def raise_for_status(self):
            pass
        def json(self):
            return {'candidates': [{'content': {'parts': [
                {'text': 'thinking...', 'thought': True}, {'text': '{"score": 82, '}, {'text': '"verdict": "Strong"}'}]}}]}
    monkeypatch.setattr(scorer, '_call_gemini', REAL_CALL_GEMINI)
    monkeypatch.setattr(scorer.requests, 'post', lambda *a, **k: R())
    assert scorer._gemini_json('p', api_key='k') == {'score': 82, 'verdict': 'Strong'}


def test_cut_off_reply_is_asked_again_once(monkeypatch):
    replies = iter(['{"score": 82, "matched": [{"skill": "Java"', '{"score": 82, "verdict": "Strong"}'])
    monkeypatch.setattr(scorer, '_call_gemini', lambda *a, **k: next(replies))
    assert scorer._gemini_json('p', api_key='k')['verdict'] == 'Strong'


def test_cut_off_twice_gives_a_readable_error(monkeypatch):
    monkeypatch.setattr(scorer, '_call_gemini', lambda *a, **k: '{"score": 82, "matched": [')
    with pytest.raises(RuntimeError, match='incomplete answer'):
        scorer._gemini_json('p', api_key='k')
