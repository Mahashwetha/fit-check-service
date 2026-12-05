"""The real unpacked extension in Chromium, against the real app (Gemini mocked).

See conftest.py for the setup. Each site test opens a fixture page under the real
job-site URL and checks what the extension sent and what the badge shows.
"""

import os
import time

import pytest

from conftest import GEMINI

PILL = '#fit-check-badge-host .pill'
PANEL = '#fit-check-badge-host .panel'


def wait_for(cond, timeout=20.0, step=0.2, msg='condition'):
    end = time.time() + timeout
    while time.time() < end:
        v = cond()
        if v:
            return v
        time.sleep(step)
    raise AssertionError(f'timed out waiting for {msg}')


def pill_text(page):
    loc = page.locator(PILL)
    return loc.inner_text() if loc.count() else ''


def wait_pill(page, pattern, timeout=20.0):
    import re
    return wait_for(lambda: re.search(pattern, pill_text(page)), timeout, msg=f'badge "{pattern}", got "{pill_text(page)}"')


SITES = [
    # id, url, marker, expected title, expected company, text that must NOT be sent
    ('greenhouse', 'https://job-boards.greenhouse.io/acme/jobs/4012345',
     'MARKER-greenhouse', 'Data Engineer', 'Acme', 'NOISE-greenhouse'),
    ('lever', 'https://jobs.lever.co/acme/0b5d1c2e-1111-2222-3333-444455556666',
     'MARKER-lever', 'Data Engineer', 'Acme Lever Inc', 'NOISE-lever'),
    ('ashby', 'https://jobs.ashbyhq.com/acme/0b5d1c2e-1111-2222-3333-444455556666',
     'MARKER-ashby', 'Data Engineer', 'Acme Ashby', 'NOISE-ashby'),
    ('workable', 'https://apply.workable.com/acme/j/2F83B48969/',
     'MARKER-workable', 'Data Engineer', 'Acme Workable', 'NOISE-workable'),
    ('smartrecruiters', 'https://jobs.smartrecruiters.com/Acme/744000165099784',
     'MARKER-smartrecruiters', 'Data Engineer', 'Acme', 'NOISE-smartrecruiters'),
    ('wttj', 'https://www.welcometothejungle.com/fr/companies/acme/jobs/data-engineer_paris_abc123',
     'MARKER-wttj', 'Data Engineer', 'Acme WTTJ', 'NOISE-wttj'),
    ('indeed', 'https://fr.indeed.com/jobs?q=data&l=Paris&vjk=a1b2c3d4e5',
     'MARKER-indeed', 'Data Engineer', 'Acme Indeed', 'STALE-indeed'),
    ('linkedin-view', 'https://www.linkedin.com/jobs/view/4012345678/',
     'MARKER-li-view', None, None, 'NOISE-linkedin-nav'),
]


@pytest.mark.parametrize('site,url,marker,title,company,noise', SITES, ids=[s[0] for s in SITES])
def test_auto_check_on_job_site(ext, site, url, marker, title, company, noise):
    page = ext.page(url)
    wait_pill(page, r'71\s+Good')
    prompts = GEMINI.prompts
    assert len(prompts) == 1, f'expected one scoring call, got {len(prompts)}'
    prompt = prompts[0]
    assert marker in prompt, 'job description text was not sent'
    assert noise not in prompt, 'text outside the job description was sent'
    if title:
        assert f'Title: {title}\n' in prompt
    if company:
        assert f'Company: {company}\n' in prompt
    # extra requirements section on Workable is joined in
    if site == 'workable':
        assert 'REQ-workable' in prompt

    shots = os.environ.get('FITCHECK_SCREENSHOTS')  # folder: save the badge for a visual check
    if shots and site == 'greenhouse':
        page.screenshot(path=os.path.join(shots, 'badge_collapsed.png'))

    # expanded panel: breakdown and blurbs
    page.locator(PILL).click()
    if shots and site == 'greenhouse':
        page.screenshot(path=os.path.join(shots, 'badge_expanded.png'))
    panel = page.locator(PANEL).inner_text()
    for part in ('Matched', 'Python', 'Partial', 'Terraform', 'Missing', 'Kafka',
                 'Builds data platforms.', 'Runs Python services.', 'free checks left today'):
        assert part.lower() in panel.lower(), f'{part!r} missing from panel'


def test_short_description_is_not_swamped_by_page_text(ext):
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/999')
    wait_pill(page, r'71\s+Good')
    assert 'MARKER-short' in GEMINI.prompts[0]
    assert 'NOISE-short' not in GEMINI.prompts[0]


def test_missing_mandatory_language_tag_and_cap(ext):
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/777')
    wait_pill(page, r'60\s+Moderate')  # 78 Good from the model, capped by the service
    assert 'Needs French' in pill_text(page)
    page.locator(PILL).click()
    if os.environ.get('FITCHECK_SCREENSHOTS'):
        page.screenshot(path=os.path.join(os.environ['FITCHECK_SCREENSHOTS'], 'badge_language.png'))
    panel = page.locator(PANEL).inner_text()
    assert 'not in your resume' in panel and 'Score capped at Moderate' in panel
    assert 'Your languages' in panel  # hint to set real levels


def test_languages_setting_below_level(ext):
    ext.set_storage({'myLanguages': 'English: native, French: B1'})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/777')  # "Fluent French is mandatory"
    wait_pill(page, r'60\s+Moderate')
    assert 'French level low' in pill_text(page)
    page.locator(PILL).click()
    panel = page.locator(PANEL).inner_text()
    assert 'needs fluent, you have intermediate' in panel


def test_languages_setting_fluent_enough(ext):
    ext.set_storage({'myLanguages': 'French: C1, English: native'})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/777')
    wait_pill(page, r'78\s+Good')  # not capped
    assert 'level low' not in pill_text(page) and 'Needs' not in pill_text(page)


def test_posting_written_in_french_is_flagged(ext):
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/888')
    wait_pill(page, r'71\s+Good')  # flagged, not capped
    assert 'French?' in pill_text(page)


def test_linkedin_side_panel_follows_job_switch(ext):
    page = ext.page('https://www.linkedin.com/jobs/search/?keywords=data&currentJobId=111')
    wait_pill(page, r'71\s+Good')
    assert GEMINI.markers() == ['MARKER-li-111']
    assert 'Company: Acme One\n' in GEMINI.prompts[0]

    # pushState to job 222; the panel keeps job 111's text for 1.8s before re-rendering
    page.click('#job-222')
    wait_pill(page, r'84\s+Strong', timeout=25)
    assert GEMINI.markers() == ['MARKER-li-111', 'MARKER-li-222'], 'stale text of the previous job was scored'
    assert 'Title: Platform Engineer\n' in GEMINI.prompts[1]
    assert 'Company: Acme Two\n' in GEMINI.prompts[1]


def test_revisit_uses_cache(ext):
    url = 'https://job-boards.greenhouse.io/acme/jobs/4012345'
    page = ext.page(url)
    wait_pill(page, r'71\s+Good')
    page.close()
    page = ext.page(url)
    wait_pill(page, r'71\s+Good')
    time.sleep(1)
    assert len(GEMINI.prompts) == 1, 'revisit called the service again'
    page.locator(PILL).click()
    assert 'Cached result, no quota used.' in page.locator(PANEL).inner_text()


def test_new_resume_invalidates_cache(ext):
    url = 'https://job-boards.greenhouse.io/acme/jobs/4012345'
    ext.page(url)
    wait_for(lambda: len(GEMINI.prompts) == 1, msg='first check')
    st = ext.storage()
    ext.set_storage({'resumeMeta': {**st['resumeMeta'], 'savedAt': 2}})
    page = ext.page(url)
    wait_pill(page, r'71\s+Good')
    wait_for(lambda: len(GEMINI.prompts) == 2, msg='re-check with the new resume')


def test_no_resume(ext):
    ext.sw.evaluate("chrome.storage.local.remove(['resume', 'resumeMeta'])")
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, 'Set your resume in options')
    page.locator(PILL).click()
    assert 'Open options' in page.locator(PANEL).inner_text()
    assert GEMINI.prompts == []


def test_quota_reached(ext, monkeypatch):
    import main
    monkeypatch.setattr(main, 'DAILY_FREE_LIMIT', 0)
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, 'Free daily limit reached')
    page.locator(PILL).click()
    assert 'own Gemini API key' in page.locator(PANEL).inner_text()


def test_own_key_bypasses_quota(ext, monkeypatch):
    import main
    monkeypatch.setattr(main, 'DAILY_FREE_LIMIT', 0)
    ext.set_storage({'apiKey': 'user-test-key'})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')


def test_cold_start_shows_warming_then_result(ext):
    ext.service.delay = 7  # /health slower than the 4s probe
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, 'warming up', timeout=15)
    wait_pill(page, r'71\s+Good', timeout=30)


def test_service_unreachable(ext):
    ext.set_storage({'serviceUrl': 'http://127.0.0.1:9'})  # nothing listens there
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, 'Service unreachable', timeout=20)


def test_auto_check_off(ext):
    ext.set_storage({'autoCheck': False})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    time.sleep(4)
    assert pill_text(page) == ''
    assert GEMINI.prompts == []


def test_dismiss_hides_badge(ext):
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    page.locator('#fit-check-badge-host .x').click()
    assert page.locator(PILL).count() == 0


def _manual_check(ext, page_url):
    """What the popup's Check button sends. The popup first injects the scripts with
    chrome.scripting, which needs the activeTab grant from a real toolbar click, so these
    tests use a non-job page on a supported host where the content script is present."""
    return ext.sw.evaluate("""async (url) => {
        for (const tab of await chrome.tabs.query({})) {
            let st = null;
            try { st = await chrome.tabs.sendMessage(tab.id, { type: 'getState' }); } catch (e) { continue; }
            if (st && st.page && st.page.url.startsWith(url)) {
                return chrome.tabs.sendMessage(tab.id, { type: 'manualCheck', force: false });
            }
        }
        return 'tab not found';
    }""", page_url)


def test_manual_check_on_non_job_page_uses_ld_json(ext):
    url = 'https://jobs.lever.co/acme/about'
    page = ext.page(url)
    time.sleep(2)
    assert pill_text(page) == '', 'pages that are not job postings must not auto-check'
    assert GEMINI.prompts == []
    assert _manual_check(ext, url) == {'started': True}
    wait_pill(page, r'71\s+Good')
    assert GEMINI.markers() == ['MARKER-generic']
    assert 'Company: Acme Generic\n' in GEMINI.prompts[0]


def test_manual_check_without_jd(ext):
    url = 'https://jobs.lever.co/acme/empty'
    page = ext.page(url)
    _manual_check(ext, url)
    wait_pill(page, 'No job description found')
    assert GEMINI.prompts == []


def test_popup_shows_last_result(ext):
    ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_for(lambda: (ext.storage().get('lastStatus') or {}).get('state') == 'done', msg='lastStatus done')
    popup = ext.context.new_page()
    popup.goto(f'chrome-extension://{ext.id}/popup.html')
    wait_for(lambda: '71' in popup.locator('#out').inner_text(), msg='popup result')
    text = popup.locator('#out').inner_text()
    assert 'Data Engineer' in text and 'Good' in text and 'Kafka' in text
    assert popup.locator('#setup').is_hidden()


def test_options_page_saves_settings_and_resume(ext, resume_file):
    ext.clear_storage()
    opts = ext.options()
    opts.set_input_files('#resumeFile', str(resume_file))
    wait_for(lambda: 'Resume saved' in opts.locator('#status').inner_text(), msg='resume saved')
    opts.fill('#apiKey', 'my-key')
    opts.fill('#myLanguages', 'English: native, French: B1')
    opts.fill('#letterGreeting', 'Respected Hiring Manager,')
    opts.fill('#workMode', 'remote or hybrid')
    opts.fill('#serviceUrl', ext.service.base + '/')
    opts.uncheck('#autoCheck')
    assert opts.input_value('#maxApplicants') == '25'
    opts.fill('#maxApplicants', '50')
    opts.click('#save')
    wait_for(lambda: opts.locator('#status').inner_text() == 'Saved.', msg='saved')
    st = ext.storage()
    assert st['resume']['name'] == resume_file.name and len(st['resume']['data']) > 100
    assert st['apiKey'] == 'my-key'
    assert st['myLanguages'] == 'English: native, French: B1'
    assert st['serviceUrl'] == ext.service.base  # trailing slash trimmed
    assert st['autoCheck'] is False
    assert st['maxApplicants'] == 50
    assert st['letterGreeting'] == 'Respected Hiring Manager,' and st['workMode'] == 'remote or hybrid'

    opts.click('#test')
    wait_for(lambda: 'Connected' in opts.locator('#status').inner_text(), msg='test connection')

    opts.fill('#serviceUrl', 'ftp://nope')
    opts.click('#save')
    assert 'must start with http' in opts.locator('#status').inner_text()


# ── LinkedIn applicant limit ──────────────────────────────────────────────────

def test_crowded_linkedin_job_shows_count_instead_of_checking(ext):
    page = ext.page('https://www.linkedin.com/jobs/view/5550000001/')
    wait_pill(page, 'Over 100 applicants')
    time.sleep(1.5)
    assert GEMINI.prompts == [], 'a crowded job must not use a check'
    page.locator(PILL).click()
    panel = page.locator(PANEL).inner_text()
    assert 'Fit check skipped' in panel and '25 applicants or fewer' in panel
    page.locator('#fit-check-badge-host [data-act="checkanyway"]').click()
    wait_pill(page, r'71\s+Good')
    assert GEMINI.markers() == ['MARKER-li-crowded']


def test_crowded_linkedin_job_in_french_ui(ext):
    page = ext.page('https://www.linkedin.com/jobs/view/5550000002/')
    wait_pill(page, 'Plus de 100 candidats')
    time.sleep(1.5)
    assert GEMINI.prompts == []


def test_linkedin_job_with_few_applicants_is_checked(ext):
    # "Be among the first 25 applicants" is under the limit; the job list's counts are ignored
    page = ext.page('https://www.linkedin.com/jobs/view/5550000003/')
    wait_pill(page, r'71\s+Good')
    assert GEMINI.markers() == ['MARKER-li-few']


def test_applicant_limit_setting(ext):
    ext.set_storage({'maxApplicants': 0})  # 0 = no limit
    page = ext.page('https://www.linkedin.com/jobs/view/5550000001/')
    wait_pill(page, r'71\s+Good')
    ext.set_storage({'maxApplicants': 200})
    page = ext.page('https://www.linkedin.com/jobs/view/5550000002/')
    wait_pill(page, r'71\s+Good')
    assert GEMINI.markers() == ['MARKER-li-crowded', 'MARKER-li-crowded-fr']


def test_skipped_state_reaches_the_popup(ext):
    page = ext.page('https://www.linkedin.com/jobs/view/5550000001/')
    wait_pill(page, 'Over 100 applicants')
    state = ext.sw.evaluate("""async () => {
        for (const tab of await chrome.tabs.query({})) {
            try { const st = await chrome.tabs.sendMessage(tab.id, { type: 'getState' });
                  if (st && st.phase === 'skipped') return st; } catch (e) {}
        }
        return null;
    }""")
    assert state and state['applicants']['count'] == 101 and state['maxApplicants'] == 25


# ── Cover letter ──────────────────────────────────────────────────────────────

LETTER = '#fit-check-badge-host .letter textarea'


def _btn(page, act):
    return page.locator(f'#fit-check-badge-host [data-act="{act}"]')


def test_cover_letter_from_badge(ext):
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    page.locator(PILL).click()
    _btn(page, 'letter').click()
    wait_for(lambda: page.locator(LETTER).count() == 1, msg='letter shown')
    text = page.locator(LETTER).input_value()
    assert text.startswith('Dear Hiring Manager,')  # generic by default
    assert 'open to' not in text  # no work arrangement unless set in options
    assert 'I want to keep building reliable data services.' in text
    assert 'LETTER-MARKER-greenhouse' in text, 'the page text must be used for the letter'
    assert text.rstrip().endswith('Test')
    # profile prompt + letter prompt, after the one scoring call
    assert len(GEMINI.prompts) == 3

    # edits survive re-rendering; download uses the edited text
    page.locator(LETTER).fill(text + '\nPS edited')
    page.locator(PILL).click()
    page.locator(PILL).click()
    assert page.locator(LETTER).input_value().endswith('PS edited')
    with page.expect_download() as dl:
        _btn(page, 'downloadletter').click()
    d = dl.value
    assert d.suggested_filename == 'Cover letter - Acme - Data Engineer.txt'
    assert open(d.path(), encoding='utf-8').read().endswith('PS edited')

    # reopening the job reuses the saved letter and the saved profile
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    page.locator(PILL).click()
    _btn(page, 'letter').click()
    wait_for(lambda: page.locator(LETTER).count() == 1, msg='saved letter shown')
    assert len(GEMINI.prompts) == 3
    _btn(page, 'redoletter').click()
    wait_for(lambda: len(GEMINI.prompts) == 4, msg='rewrite calls once, profile reused')
    assert ext.storage()['clProfile']['profile']['fingerprint']


def test_cover_letter_uses_letter_settings(ext):
    ext.set_storage({'letterGreeting': 'Respected Hiring Manager', 'workMode': 'remote or hybrid'})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    page.locator(PILL).click()
    _btn(page, 'letter').click()
    wait_for(lambda: page.locator(LETTER).count() == 1, msg='letter shown')
    text = page.locator(LETTER).input_value()
    assert text.startswith('Respected Hiring Manager,')
    assert 'I am open to remote or hybrid roles.' in text


def test_no_cover_letter_button_for_low_scores(ext):
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/777')  # capped at 60
    wait_pill(page, r'60\s+Moderate')
    page.locator(PILL).click()
    assert _btn(page, 'letter').count() == 0


def test_cover_letter_error_is_shown(ext, monkeypatch):
    import scorer
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')

    def down(*a, **k):
        raise RuntimeError('Gemini API rate limit hit. Wait a minute.')
    monkeypatch.setattr(scorer, '_call_gemini', down)
    page.locator(PILL).click()
    _btn(page, 'letter').click()
    wait_for(lambda: 'rate limit' in page.locator(PANEL).inner_text(), msg='letter error')
    assert _btn(page, 'letter').count() == 1  # Try again
