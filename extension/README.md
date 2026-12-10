# Auto Fit-Check browser extension

Shows how well your resume fits a job as soon as you open the posting. It works in Comet, Chrome, Edge, Brave and other Chromium browsers (Manifest V3).

The extension reads the job description from the page you are looking at and sends it with your resume to the fit-check service (`POST /fit-check` with `jd_text`). Because it reads the rendered page, it also works on LinkedIn and other JavaScript pages that the service cannot scrape from a URL.

## Demo

[![Auto Fit-Check demo: the badge scores a job posting, opens the details, switches to French](../docs/autofitcheck-demo-poster.jpg)](https://youtu.be/kMGARNIqNjg)

[Watch the 40-second demo on YouTube](https://youtu.be/kMGARNIqNjg) (or [the mp4 file](../docs/autofitcheck-demo.mp4)): a job page loads, the purple badge checks it, the details open, one click switches to French (same score), and a French posting gets French results on its own. Sample job and resume.

## Install

**From the Chrome Web Store:** [Auto Fit-Check](https://chromewebstore.google.com/detail/auto-fit-check/hhnhfbeggcajdedaoedpfceajjlgiemo) → **Add to Chrome** (Chrome, Edge, Brave, Comet).

**From this folder (development):**

1. Open `comet://extensions` (in Chrome: `chrome://extensions`).
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose this `extension` folder.
4. The options page opens. Upload your resume (PDF or DOCX). Optionally add your Gemini API key, and under **Your languages** your real levels (e.g. `English: native, French: B1`): they replace what the resume says when a job needs a language, so a posting that needs fluent French is flagged "French level low".
5. Pin the extension: click the puzzle icon in the toolbar, then the pin next to **Auto Fit-Check**.

(The steps above say Comet; in Chrome the page is `chrome://extensions`.)

After you change any file here, click the reload icon on the Auto Fit-Check card in `comet://extensions`, then refresh the job tabs.

## Use

- **Automatic**: open a job posting on a supported site. A purple badge appears at the middle of the right edge: "Checking fit...", then the score and verdict. Click it: the badge moves to the top right and opens downward, with the Français / English button first, then matched, partial and missing skills, the company and role blurbs, and a Re-check button at the bottom. The x hides it for that job.
- **Crowded LinkedIn jobs**: when a LinkedIn posting shows more than 25 applicants (e.g. "Over 100 applicants" or "Plus de 100 candidats"), the badge shows that count instead of checking, so no free check is used. Click the badge, then **Check anyway** to check it. "Be among the first 25 applicants" and postings with no count are checked as usual. Change the limit in options (0 = no limit).
- **Any other page**: click the toolbar button, then **Check fit on this page**. It uses the page's JobPosting data (ld+json) when present, otherwise the main page text.
- **Popup**: shows the result for the current tab, or the last job you checked.
- **French or English**: under **Language** in options. **Auto** (default) shows the badge and the results in French on job postings written in French, and in English otherwise; the options page and popup follow the browser language. The **Français / English** button in the expanded badge switches that job on the spot; it never changes your **Language** setting, which changes only in options (with Save). Switching **translates** the result you already have ("Translating..."): the score, skills and language check stay the same, only the text changes, and it doesn't use a free check. If Gemini is busy, the result shows at once with its text untranslated and a note; switch again a minute later. Re-check scores from scratch, and the next switch translates the new result.

Results are cached per job (and per resume), so revisiting a job uses no quota. Uploading a new resume starts a fresh cache. Options has a **Clear cached results** button.

## Supported sites (auto-check)

| Site | Pages |
|---|---|
| LinkedIn | `/jobs/view/<id>`, and the side panel on `/jobs/search` and `/jobs/collections` (follows `currentJobId` as you click through jobs) |
| Welcome to the Jungle | `/companies/<company>/jobs/<slug>` |
| Indeed (`*.indeed.com`) | `/viewjob?jk=`, and the side panel on search results (`vjk=`) |
| Greenhouse | `boards`/`job-boards` (`.eu`) `.greenhouse.io/<company>/jobs/<id>` |
| Lever | `jobs.lever.co/<company>/<id>` (and `jobs.eu.lever.co`) |
| Ashby | `jobs.ashbyhq.com/<company>/<id>` |
| Workable | `apply.workable.com/<company>/j/<id>` |
| SmartRecruiters | `jobs.smartrecruiters.com/<company>/<id>` |
| APEC | `www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/<id>` |

## Messages

| Badge | Meaning |
|---|---|
| Fit-check server warming up (about 40s) | The free Render instance was asleep. The check continues on its own. |
| Set your resume in options | No resume uploaded yet. |
| Free daily limit reached | The 3 free checks a day on the shared service are used up. Add your own free Gemini key in options (no daily cap). |
| Gemini busy, retrying in a few seconds | Google's Gemini was overloaded or the per-minute limit was hit; the extension retries once by itself. |
| Gemini busy, try again in a minute | Still busy after the retry. Click **Try again** a little later. This is not the daily limit. |
| No job description found | Nothing long enough to score on this page. Open the posting itself. |
| Service unreachable | Network problem or wrong service URL. |

## Sharing with others

Nothing in the extension is tied to one person: the resume, Gemini key, languages, and applicant limit live in each person's own browser. Send them the `extension` folder (zipped) and the install steps above. Two things to know:

- By default everyone uses the same hosted service and its Gemini key. To keep that shared quota from running out, each browser gets 3 free checks a day on it (cached results don't count); after that the badge asks for the person's own free Gemini key, which has no cap. A self-hosted service URL is not capped.
- To share widely, publish it on the Chrome Web Store (one-time developer fee) instead of sending a folder, so people get updates automatically.

## Privacy

Your resume and Gemini key are stored only in this browser (`chrome.storage.local`). They are sent to the service URL in options with each check, the same way the web app sends them. The page text sent is only the job description that was extracted.

## Files

| File | Role |
|---|---|
| `manifest.json` | Permissions, content script matches |
| `extract.js` | Per-site job description extraction (no browser APIs, can be pasted into a page console to test) |
| `content.js` | Watches for job pages (including in-page navigation), debounces, shows the badge |
| `background.js` | Calls the service, warm-up detection, per-job cache |
| `popup.html/js` | Toolbar popup |
| `options.html/js` | Resume, Gemini key, service URL, auto-check |

## Tests

Install once: `pip install -r requirements-dev.txt` then `python -m playwright install chromium`.

**End to end (offline, about 90s):** `python -m pytest tests -q`

`tests/extension/` loads this unpacked extension into Chromium and runs it against the real FastAPI app (only Gemini is mocked). Fixture job pages are served under the real site URLs, so the manifest's content-script matches apply. It covers:

- auto-check on all 9 sites: the right text is sent (not navigation or footers), plus title, company, badge and expanded panel
- LinkedIn side panel switching jobs without a reload (the old job's text stays visible for a moment and must not be scored)
- short descriptions, per-job cache, new resume clears the cache, auto-check off, dismiss
- no resume, free limit reached, own key bypassing the limit, cold start ("warming up"), service unreachable
- Gemini busy: one automatic retry; with an own key, "busy" is never shown as the daily limit
- French / English: auto by posting language, forced setting, the badge switch (translates without re-scoring, cached per language, untranslated fallback when Gemini is busy), French error messages, options page and popup in French
- APEC: description + "Profil recherché" sent without page chrome, and an old offer's ld+json is ignored
- shared free checks: capped at 3 a day on the hosted service without an own key, not capped on a self-hosted service
- LinkedIn applicant limit: crowded jobs (English and French UI) show the count and use no check, Check anyway, few applicants still checked, the limit setting
- manual check on a non-job page (ld+json) and on a page with no description
- popup showing the last result, options page saving resume, key, URL, auto-check and the applicant limit

Set `FITCHECK_HEADED=1` to watch the browser.

Not automated: the toolbar click itself (the browser does not let tests press it), which grants the popup access to pages on unsupported sites.

**Live sites (real network):** `$env:FITCHECK_LIVE=1; python -m pytest tests/extension/test_live_sites.py -v -s`

Takes the first posting listed on public Greenhouse, Lever, Ashby, Workable, SmartRecruiters, WTTJ and APEC boards and runs `extract.js` on it, failing if a site's markup changed. WTTJ and APEC refuse headless browsers (HTTP 403) and are reported as skipped: check them by hand. LinkedIn (needs sign-in) and Indeed (bot check) cannot be checked this way.

**By hand on any page:** open DevTools, paste the contents of `extract.js` into the console, then run `FitCheckExtract.extract()`. It returns the site, job key, title, company, the text that would be scored and where it came from (`source`).
