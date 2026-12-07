# Chrome Web Store listing (copy into the Developer Dashboard)

## Package

From the `fit-check-service` folder (PowerShell):

```powershell
Compress-Archive -Path extension\* -DestinationPath fit-check-extension.zip -Force
```

`manifest.json` must be at the root of the zip (the command above does that). Bump `version` in `manifest.json` for every new upload.

## Store listing tab

**Name:** Fit-Check

**Summary (max 132 chars):**
See how well your resume fits a job the moment you open the posting: score, matched and missing skills, language check.

**Description:** (don't list job-site brand names here: Google rejected the first submission for "keyword spam", 2026-12-07)

Fit-Check scores your resume against the job you are looking at, right on the page.

Works automatically on 8 popular job boards and applicant tracking systems (full list on the homepage), and on any other job page with one click. Open a job posting and a small badge shows your fit score (0-100) and a verdict. Click it to see:

• Skills you match, with the evidence from your resume
• Partial matches and missing skills
• Language requirements vs your real level (set it once in options)
• A short summary of the company and the role

On any other job page, click the toolbar button and "Check fit on this page".

How it works
• Upload your resume once (PDF or DOCX). It stays in your browser.
• The job text and your resume are scored with Google Gemini.
• Results are cached per job, so revisiting a job costs nothing.
• Jobs with lots of applicants are skipped automatically (you can still check them), to save your checks.

Free to use: 3 checks a day on the shared service. Add your own free Gemini API key in options (aistudio.google.com/apikey) for unlimited checks.

Open source: github.com/Mahashwetha/fit-check-service

**Category:** Productivity > Tools

**Additional fields:**
- Official URL: empty (needs Search Console verification)
- Homepage URL: https://github.com/Mahashwetha/fit-check-service/blob/master/extension/README.md (has the supported-sites table)
- Support URL: https://github.com/Mahashwetha/fit-check-service/issues
- Mature content: off
- Item support (store Support tab): off

**Language:** English

**Graphic assets:**
- Icon 128x128: `extension/icons/icon128.png`
- Screenshot 1280x800: `dist/screenshot_1280x800.jpg` (padded from `screenshots/fitcheck_good.png`; the original 892x815 is rejected). Better later: the badge on real job pages, one per site
- Small promo tile 440x280: `dist/promo_440x280.png`

## Privacy practices tab

**Single purpose:**
Score how well the user's resume matches the job posting they are viewing, and show matched and missing skills.

**Permission justifications:**

| Permission | Justification |
|---|---|
| `storage` | Saves the user's resume, optional Gemini API key, settings and cached results locally in the browser. |
| `activeTab` | When the user clicks "Check fit on this page" on a site that is not auto-supported, reads the job description from that tab only. |
| `scripting` | Injects the job-description reader into the current tab after the user clicks "Check fit on this page". |
| Host: job sites (linkedin.com, welcometothejungle.com, indeed.com, greenhouse.io, lever.co, ashbyhq.com, workable.com, smartrecruiters.com) | Reads the job posting text on these job pages to show the fit badge automatically. Nothing else on the page is read. |
| Host: fit-check-service.onrender.com | Sends the resume and job text to the extension's own scoring service. |

**Remote code:** No, I am not using remote code. (All JavaScript is in the package; the service only returns JSON.)

**Data usage, tick:**
- Personally identifiable information (the resume contains name and contact details)
- Website content (job description text)
- Authentication information: only if counted for the user's own Gemini API key; tick it to be safe

**Certify:** not sold to third parties; not used or transferred for purposes unrelated to the single purpose; not used for creditworthiness or lending.

**Privacy policy URL:**
https://github.com/Mahashwetha/fit-check-service/blob/master/store/PRIVACY.md

## Distribution tab

**Visibility:** Unlisted (only people with the link). Switch to Public later.
**Regions:** All regions.
