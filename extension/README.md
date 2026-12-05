# Fit-Check browser extension

Shows how well your resume fits a job as soon as you open the posting. It works in Comet, Chrome, Edge, Brave and other Chromium browsers (Manifest V3).

The extension reads the job description from the page you are looking at and sends it with your resume to the fit-check service (`POST /fit-check` with `jd_text`). Because it reads the rendered page, it also works on LinkedIn and other JavaScript pages that the service cannot scrape from a URL.

## Install in Comet

1. Open `comet://extensions` (in Chrome: `chrome://extensions`).
2. Turn on **Developer mode** (top right).
3. Click **Load unpacked** and choose this `extension` folder.
4. The options page opens. Upload your resume (PDF or DOCX). Optionally add your Gemini API key, and under **Your languages** your real levels (e.g. `English: native, French: B1`): they replace what the resume says when a job needs a language, so a posting that needs fluent French is flagged "French level low".
5. Pin the extension: click the puzzle icon in the toolbar, then the pin next to **Fit-Check**.

After you change any file here, click the reload icon on the Fit-Check card in `comet://extensions`, then refresh the job tabs.

## Use

- **Automatic**: open a job posting on a supported site. A purple badge appears at the middle of the right edge: "Checking fit...", then the score and verdict. Click it for matched, partial and missing skills, the company and role blurbs, and a Re-check button. The x hides it for that job.
- **Cover letter**: for a score of 65 or more, the expanded badge has a **Cover letter** button. It writes a letter from your resume and the job description on the page (the same generator as the web app), with Copy, Download (.txt) and Rewrite. You can edit it in the box before copying. Letters are saved per job, so reopening the job shows the same letter without a new Gemini call. Read it before sending. The letter is generic by default ("Dear Hiring Manager,"); set your own greeting and the work arrangement you are open to under **Cover letter** in options.
- **Crowded LinkedIn jobs**: when a LinkedIn posting shows more than 25 applicants (e.g. "Over 100 applicants" or "Plus de 100 candidats"), the badge shows that count instead of checking, so no free check is used. Click the badge, then **Check anyway** to check it. "Be among the first 25 applicants" and postings with no count are checked as usual. Change the limit in options (0 = no limit).
- **Any other page**: click the toolbar button, then **Check fit on this page**. It uses the page's JobPosting data (ld+json) when present, otherwise the main page text.
- **Popup**: shows the result for the current tab, or the last job you checked.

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

## Messages

| Badge | Meaning |
|---|---|
| Fit-check server warming up (about 40s) | The free Render instance was asleep. The check continues on its own. |
| Set your resume in options | No resume uploaded yet. |
| Free daily limit reached | The shared free checks for your IP are used up today. Add your own Gemini key in options. |
| No job description found | Nothing long enough to score on this page. Open the posting itself. |
| Service unreachable | Network problem or wrong service URL. |

## Sharing with others

Nothing in the extension is tied to one person: the resume, Gemini key, languages, applicant limit and letter settings live in each person's own browser. Send them the `extension` folder (zipped) and the install steps above. Two things to know:

- By default everyone uses the same hosted service and its Gemini key, so the free checks (20 per day per network) come out of one shared quota. People who check often should add their own free Gemini key in options; then nothing counts against the shared quota.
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

- auto-check on all 8 sites: the right text is sent (not navigation or footers), plus title, company, badge and expanded panel
- LinkedIn side panel switching jobs without a reload (the old job's text stays visible for a moment and must not be scored)
- short descriptions, per-job cache, new resume clears the cache, auto-check off, dismiss
- no resume, free limit reached, own key bypassing the limit, cold start ("warming up"), service unreachable
- cover letter: written from the page text, download with your edits, saved letter reused, Rewrite, no button under 65, errors shown
- LinkedIn applicant limit: crowded jobs (English and French UI) show the count and use no check, Check anyway, few applicants still checked, the limit setting
- manual check on a non-job page (ld+json) and on a page with no description
- popup showing the last result, options page saving resume, key, URL, auto-check and the applicant limit

Set `FITCHECK_HEADED=1` to watch the browser.

Not automated: the toolbar click itself (the browser does not let tests press it), which grants the popup access to pages on unsupported sites.

**Live sites (real network):** `$env:FITCHECK_LIVE=1; python -m pytest tests/extension/test_live_sites.py -v -s`

Takes the first posting listed on public Greenhouse, Lever, Ashby, Workable, SmartRecruiters and WTTJ boards and runs `extract.js` on it, failing if a site's markup changed. WTTJ refuses headless browsers (HTTP 403) and is reported as skipped. LinkedIn (needs sign-in) and Indeed (bot check) cannot be checked this way.

**By hand on any page:** open DevTools, paste the contents of `extract.js` into the console, then run `FitCheckExtract.extract()`. It returns the site, job key, title, company, the text that would be scored and where it came from (`source`).
