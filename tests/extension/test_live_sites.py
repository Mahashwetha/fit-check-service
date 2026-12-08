"""Live check of extract.js against real job sites (real network, no extension needed).

Catches sites changing their markup. Skipped unless FITCHECK_LIVE=1:
    $env:FITCHECK_LIVE=1; python -m pytest tests/extension/test_live_sites.py -v

Each case opens a public job board, takes the first posting it lists (postings expire,
so none are hard-coded) and runs FitCheckExtract.extract() on it.
LinkedIn (needs sign-in) and Indeed (bot check) cannot be covered here; WTTJ and APEC answer
headless browsers with HTTP 403 and are skipped.
"""

import json
import os
import re
import urllib.request
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(os.environ.get('FITCHECK_LIVE') != '1', reason='set FITCHECK_LIVE=1 to run live site checks')

pytest.importorskip('playwright')
from playwright.sync_api import sync_playwright  # noqa: E402

EXTRACT_JS = (Path(__file__).resolve().parents[2] / 'extension' / 'extract.js').read_text(encoding='utf-8')


def _first_link(page, board, pattern):
    resp = page.goto(board, wait_until='domcontentloaded')
    if resp and resp.status in (403, 429):
        # e.g. WTTJ's CDN refuses headless browsers; check that site by hand (README)
        pytest.skip(f'{board} blocks automated browsers (HTTP {resp.status})')
    rx = re.compile(pattern)
    for _ in range(30):  # boards render their lists with JavaScript
        hrefs = page.eval_on_selector_all('a[href]', 'els => els.map(a => a.href)')
        for h in hrefs:
            if rx.search(h):
                return h
        page.wait_for_timeout(500)
    pytest.fail(f'no posting link matching {pattern} on {board}')


def _smartrecruiters_posting(_page):
    with urllib.request.urlopen('https://api.smartrecruiters.com/v1/companies/BoschGroup/postings?limit=1', timeout=20) as r:
        pid = json.load(r)['content'][0]['id']
    return f'https://jobs.smartrecruiters.com/BoschGroup/{pid}'


CASES = {
    # site: (how to find a posting, sources that count as a pass)
    'greenhouse': (lambda p: _first_link(p, 'https://job-boards.greenhouse.io/gitlab', r'/gitlab/jobs/\d+'), {'greenhouse'}),
    'lever': (lambda p: _first_link(p, 'https://jobs.lever.co/palantir', r'/palantir/[0-9a-f-]{36}$'), {'lever'}),
    'ashby': (lambda p: _first_link(p, 'https://jobs.ashbyhq.com/ramp', r'/ramp/[0-9a-f-]{36}$'), {'ashby'}),
    'workable': (lambda p: _first_link(p, 'https://apply.workable.com/huggingface/', r'/huggingface/j/\w+/?$'), {'workable'}),
    'smartrecruiters': (_smartrecruiters_posting, {'smartrecruiters'}),
    # ld+json would also work, but a pass here means the page's own markup was read
    'wttj': (lambda p: _first_link(p, 'https://www.welcometothejungle.com/fr/companies/doctolib/jobs',
                                   r'/companies/doctolib/jobs/[^/?#]+_[a-z0-9]+$'), {'wttj'}),
    'apec': (lambda p: _first_link(p, 'https://www.apec.fr/candidat/recherche-emploi.html/emploi?motsCles=java',
                                   r'/detail-offre/\d+[A-Za-z]?'), {'apec'}),
}


@pytest.fixture(scope='module')
def browser():
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel='chromium')
        yield b
        b.close()


@pytest.mark.parametrize('site', list(CASES))
def test_live_extraction(browser, site):
    find, ok_sources = CASES[site]
    page = browser.new_page(locale='en-US')
    try:
        url = find(page)
        page.goto(url, wait_until='domcontentloaded')
        result = None
        for _ in range(20):  # wait for client-side rendering
            result = page.evaluate('() => {' + EXTRACT_JS + '\nreturn FitCheckExtract.extract(); }')
            if result['source'] in ok_sources and len(result['text']) >= 500:
                break
            page.wait_for_timeout(500)
        summary = {k: result[k] for k in ('site', 'isJobPage', 'key', 'title', 'company', 'source')}
        summary['chars'] = len(result['text'])
        print(f'\n{site}: {url}\n  {summary}\n  {result["text"][:160]!r}')
        assert result['isJobPage'], summary
        assert result['source'] in ok_sources, f'fell back to {result["source"]!r}: site markup may have changed. {summary}'
        assert len(result['text']) >= 500, summary
        assert result['title'], summary
        assert result['company'], summary
    finally:
        page.close()
