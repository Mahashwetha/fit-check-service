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


def test_badge_is_not_machine_translated(ext):
    # Chrome's "Translate this page" skips translate="no" / .notranslate, so it can't reword the result
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    host = page.locator('#fit-check-badge-host')
    assert host.get_attribute('translate') == 'no'
    assert 'notranslate' in (host.get_attribute('class') or '')
    assert page.locator('#fit-check-badge-host .wrap').get_attribute('translate') == 'no'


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
    ext.set_storage({'uiLang': 'en'})  # English display even on a French posting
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


def test_linkedin_2026_search_layout_waits_for_the_job_panel(ext):
    # /jobs/search-results/: hashed classes, no h1, the results list in <main> and the job panel 3 s late.
    # The list must never be scored (every job got the same made-up result before).
    page = ext.page('https://www.linkedin.com/jobs/search-results/?keywords=java&currentJobId=333')
    wait_pill(page, r'71\s+Good', timeout=25)
    assert GEMINI.markers() == ['MARKER-li-333']
    assert 'LIST-NOISE' not in GEMINI.prompts[0], 'the results list was sent as the job description'
    assert 'Title: Développeur Java Spring Boot Confirmé H/F\n' in GEMINI.prompts[0]
    assert 'Company: NEXTON\n' in GEMINI.prompts[0]

    page.click('#job-444')  # the panel empties, then shows the new job 3 s later
    wait_pill(page, r'84\s+Strong', timeout=25)
    assert GEMINI.markers() == ['MARKER-li-333', 'MARKER-li-444']
    assert 'LIST-NOISE' not in GEMINI.prompts[1]
    assert 'Title: Tech Lead Java / Spark\n' in GEMINI.prompts[1]
    assert 'Company: GEC _ Global Experts Consulting\n' in GEMINI.prompts[1]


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


# ── Shared free checks ────────────────────────────────────────────────────────

def _today(ext):
    return ext.sw.evaluate("new Date().toISOString().slice(0, 10)")


def test_shared_key_capped_after_free_checks(ext):
    # hosted service + no own key + 3 checks used today: blocked before any request
    ext.set_storage({'serviceUrl': 'https://fit-check-service.onrender.com',
                     'freeUse': {'date': _today(ext), 'count': 3}})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, 'Free daily limit reached')
    page.locator(PILL).click()
    text = page.locator(PANEL).inner_text()
    assert '3 free checks' in text and 'aistudio.google.com/apikey' in text
    assert GEMINI.prompts == []


def test_cap_not_applied_to_own_service(ext):
    # self-hosted service (the test server): no cap, nothing counted
    ext.set_storage({'freeUse': {'date': _today(ext), 'count': 3}})
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    assert ext.storage()['freeUse']['count'] == 3



# ── Gemini busy (overloaded / per-minute limit) ──────────────────────────────

def _flaky_gemini(monkeypatch, message, fail_times):
    import scorer
    real = scorer._call_gemini
    calls = {'n': 0}

    def flaky(*a, **k):
        calls['n'] += 1
        if calls['n'] <= fail_times:
            raise RuntimeError(message)
        return real(*a, **k)
    monkeypatch.setattr(scorer, '_call_gemini', flaky)
    return calls


def test_busy_gemini_is_retried_once(ext, monkeypatch):
    ext.set_storage({'busyRetryMs': 500})
    calls = _flaky_gemini(monkeypatch, 'Gemini is temporarily overloaded — please try again in a few seconds.', 1)
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, r'71\s+Good')
    assert calls['n'] >= 2


def test_busy_gemini_is_not_called_daily_limit(ext, monkeypatch):
    # own key + Gemini's per-minute limit, twice: "busy", never "Free daily limit reached"
    ext.set_storage({'busyRetryMs': 200, 'apiKey': 'user-test-key'})
    _flaky_gemini(monkeypatch, 'Gemini rate limit reached. Add your own Gemini API key to continue.', 99)
    page = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(page, 'Gemini busy, try again')
    page.locator(PILL).click()
    text = page.locator(PANEL).inner_text()
    assert 'Try again' in text and 'daily limit' not in text.lower()



# ── French / English display ─────────────────────────────────────────────────

FR_JOB = 'https://job-boards.greenhouse.io/acme/jobs/888'   # posting written in French
EN_JOB = 'https://job-boards.greenhouse.io/acme/jobs/4012345'
FR_RULE = 'in French'


def test_auto_shows_french_on_french_posting(ext):
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Bon')
    assert 'Français?' in pill_text(page)
    assert FR_RULE in GEMINI.prompts[-1], 'results must be asked in French'
    page.locator(PILL).click()
    panel = page.locator(PANEL).inner_text().lower()  # section titles are shown in capitals
    assert 'compétences présentes' in panel and 'relancer' in panel and 'english' in panel


def test_auto_keeps_english_on_english_posting(ext):
    page = ext.page(EN_JOB)
    wait_pill(page, r'71\s+Good')
    assert FR_RULE not in GEMINI.prompts[-1]
    page.locator(PILL).click()
    assert 'Français' in page.locator(PANEL).inner_text()  # the switch button


def test_forced_french_on_english_posting(ext):
    ext.set_storage({'uiLang': 'fr'})
    page = ext.page(EN_JOB)
    wait_pill(page, r'71\s+Bon')
    assert FR_RULE in GEMINI.prompts[-1]


def test_switch_language_from_badge(ext):
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Bon')
    page.locator(PILL).click()
    page.locator('#fit-check-badge-host [data-act="lang"]').click()   # -> English
    wait_pill(page, r'71\s+Good')
    # this job only: the saved setting is left as the user chose it in options (her rule 2026-12-10)
    assert 'uiLang' not in ext.storage()
    # translated, not scored again: same score and skills, only the text changes
    assert len(GEMINI.prompts) == 2 and GEMINI.prompts[-1].startswith('Translate every value') and 'into English' in GEMINI.prompts[-1]
    panel = page.locator(PANEL).inner_text()
    assert 'matched' in panel.lower()  # panel stays open, now in English
    assert '[EN] Apply with a cover note.' in panel and 'Python' in panel
    page.locator('#fit-check-badge-host [data-act="lang"]').click()   # back to French: cached
    wait_pill(page, r'71\s+Bon')
    assert len(GEMINI.prompts) == 2, 'the French result was cached'


def test_badge_switch_does_not_change_other_jobs(ext):
    # switch the French job to English, then open an English job and the French job again: both follow
    # Auto (the posting's language), because the badge button never changes the saved setting
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Bon')
    page.locator(PILL).click()
    page.locator('#fit-check-badge-host [data-act="lang"]').click()   # -> English, this job only
    wait_pill(page, r'71\s+Good')
    en = ext.page('https://job-boards.greenhouse.io/acme/jobs/4012345')
    wait_pill(en, r'71\s+Good')
    again = ext.page(FR_JOB)
    wait_pill(again, r'71\s+Bon')
    assert 'uiLang' not in ext.storage()


def test_language_saved_in_options_overrides_auto(ext):
    ext.set_storage({'uiLang': 'en'})  # what Save in options stores
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Good')


def test_switch_when_gemini_busy_shows_untranslated_at_once(ext, monkeypatch):
    import scorer
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Bon')
    def busy(*a, **k):
        raise RuntimeError('Gemini is temporarily overloaded - please try again in a few seconds.')
    monkeypatch.setattr(scorer, '_call_gemini', busy)
    page.locator(PILL).click()
    page.locator('#fit-check-badge-host [data-act="lang"]').click()   # -> English, translation fails
    wait_pill(page, r'71\s+Good')  # no 15 s retry wait, same score
    panel = page.locator(PANEL).inner_text()
    assert 'not translated yet' in panel and 'matched' in panel.lower()
    assert not any(k.endswith('|en') for k in ext.storage().get('cache', {})), 'untranslated copy not cached'


def test_recheck_then_switch_translates_new_result(ext):
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Bon')
    page.locator(PILL).click()
    page.locator('#fit-check-badge-host [data-act="lang"]').click()   # -> English (translation)
    wait_pill(page, r'71\s+Good')
    page.locator('#fit-check-badge-host [data-act="recheck"]').click()  # new English score
    wait_for(lambda: len(GEMINI.prompts) == 3, msg='re-check scored again')
    wait_pill(page, r'71\s+Good')
    page.locator('#fit-check-badge-host [data-act="lang"]').click()   # -> French: old copy dropped
    wait_pill(page, r'71\s+Bon')
    assert len(GEMINI.prompts) == 4 and GEMINI.prompts[-1].startswith('Translate every value') and 'into French' in GEMINI.prompts[-1]


def test_french_error_messages(ext, monkeypatch):
    import main
    monkeypatch.setattr(main, 'DAILY_FREE_LIMIT', 0)
    page = ext.page(FR_JOB)
    wait_pill(page, 'Limite gratuite du jour atteinte')
    page.locator(PILL).click()
    panel = page.locator(PANEL).inner_text()
    assert 'clé API Gemini' in panel and 'Ouvrir les options' in panel


def test_options_page_language(ext):
    opts = ext.options()
    assert opts.input_value('#uiLang') == 'auto'
    assert 'Check automatically' in opts.inner_text('body')
    opts.select_option('#uiLang', 'fr')
    assert 'Analyser automatiquement' in opts.inner_text('body')  # preview at once
    opts.click('#save')
    wait_for(lambda: opts.locator('#status').inner_text() == 'Enregistré.', msg='saved in French')
    assert ext.storage()['uiLang'] == 'fr'
    opts.reload()
    assert opts.input_value('#uiLang') == 'fr' and 'Analyser automatiquement' in opts.inner_text('body')


def test_popup_in_french(ext):
    ext.set_storage({'uiLang': 'fr'})
    popup = ext.context.new_page()
    popup.goto(f'chrome-extension://{ext.id}/popup.html')
    wait_for(lambda: 'Analyser cette page' in popup.inner_text('body'), msg='popup in French')



# ── APEC ──────────────────────────────────────────────────────────────────────

APEC = 'https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/'


def test_apec_posting(ext):
    page = ext.page(APEC + '111111111W?q=java&selectedIndex=0&page=0')
    wait_pill(page, r'71\s+Bon')  # French posting: French display
    prompt = GEMINI.prompts[-1]
    assert 'MARKER-apec' in prompt and 'Profil recherch' in prompt
    assert 'Mentions légales' not in prompt, 'page chrome must not be scored'
    assert 'Title: Développeur Java F/H' in prompt and 'Company: Acme Conseil' in prompt


def test_apec_ignores_previous_offer_ld_json(ext):
    page = ext.page(APEC + '222222222W')
    wait_pill(page, r'71\s+Bon')
    assert 'Old Offer Co' not in GEMINI.prompts[-1]


def test_french_prompt_asks_french_recommendation(ext):
    page = ext.page(FR_JOB)
    wait_pill(page, r'71\s+Bon')
    prompt = GEMINI.prompts[-1]
    assert prompt.startswith('IMPORTANT: write every free-text value in French')
    assert 'lettre de motivation' in prompt and 'apply with cover note' not in prompt


def test_panel_opens_below_pill_with_language_button_first(ext):
    page = ext.page(EN_JOB)
    wait_pill(page, r'71\s+Good')
    page.locator(PILL).click()
    pill_box = page.locator(PILL).bounding_box()
    panel_box = page.locator(PANEL).bounding_box()
    assert panel_box['y'] >= pill_box['y'] + pill_box['height'], 'panel must open below the pill'
    assert pill_box['y'] < 120, 'an open badge moves up near the top'
    page.locator(PILL).click()  # collapse: back to mid-height
    assert page.locator(PILL).bounding_box()['y'] > 200
    page.locator(PILL).click()
    first = page.locator(f'{PANEL} > *').first
    assert first.get_attribute('class') == 'langrow'
    assert first.inner_text().strip() == 'Français'
    if os.environ.get('FITCHECK_SHOT'):  # save a screenshot of the open badge for a visual check
        page.screenshot(path=os.environ['FITCHECK_SHOT'])
