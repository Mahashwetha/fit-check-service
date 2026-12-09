# Fit-Check Service

A lightweight web service that scores how well a job posting matches your resume — instantly, with a skill-by-skill breakdown.

Live at: https://fit-check-service.onrender.com/

## Browser extension: Auto Fit-Check

The same scoring, right on the job page: a purple badge scores the posting as soon as you open it, in English or French.
Install it from the [Chrome Web Store](https://chromewebstore.google.com/detail/auto-fit-check/hhnhfbeggcajdedaoedpfceajjlgiemo), see [extension/README.md](extension/README.md) and the one-page [user guide](docs/Fit-Check-User-Guide.pdf).

[![Auto Fit-Check demo](docs/autofitcheck-demo-poster.jpg)](https://youtu.be/kMGARNIqNjg)

[Watch the 40-second demo on YouTube](https://youtu.be/kMGARNIqNjg)

## Screenshots

**Full description fetched — skill breakdown shown:**
![Fit-Check good result](screenshots/fitcheck_good.png)

**Description unavailable — amber warning, no skill rows:**
![Fit-Check no description](screenshots/fitcheck_no_description.png)

## What it does

Paste a job URL and upload your resume (PDF or DOCX). The service fetches the job description, extracts your skills, and uses an LLM to produce:

- An overall fit score (0–100)
- A per-skill breakdown: ✅ matched / ⚠️ partial / ❌ missing
- A short summary of strengths and gaps
- 📝 A tailored cover letter on demand — for jobs scoring 65+, one click drafts a cover letter matched to the role and copied to your clipboard

You can also run a **batch compare** — score up to 10 job URLs at once and rank them side by side.

## Features

- Single job fit score with skill breakdown
- **Company & role context** — a 1-2 sentence company description and role summary extracted from the JD, shown below the score so you know what you're applying to at a glance
- **Cover letter generator** — for jobs scoring 65+ (Good or Strong), a "Generate Cover Letter" button appears in the result card. One click calls a separate `/cover-letter` endpoint, generates a tailored letter via Gemini (fixed personal-projects/close template + AI-written matched-skills and gap paragraphs), and displays it inline with a one-click copy button
- Batch scoring (up to 10 URLs) with ranking
- PDF and DOCX resume support
- Bring-your-own Gemini API key (optional, for power users)
- Daily free checks per IP with graceful quota prompt
- `/stats` endpoint showing server-wide daily usage, plus anonymous usage counts that survive restarts (see below)

## How Scoring Works

The score (0–100) is a holistic judgment by the LLM — it weighs seniority match, domain overlap, location, and skill alignment together, not just a count of exact keyword matches. Two green ticks on a 75% score means the other 25 points came from overall profile fit (experience level, industry, etc.).

Skill rows are only shown when the full job description was successfully fetched. If the description is unavailable, the skill breakdown is hidden — title-only scores are unreliable and treated as such.

The `extra` section ("On your resume — not requested in this job") shows skills the model initially matched but that don't appear in the actual job description — useful context, not a real match.

Job title and company are extracted from the page's structured data (`ld+json`) when available — this covers most ATS platforms (Ashby, Jobicy, Greenhouse, etc.). If no structured data is found, Gemini infers the title from the job description text. Title is left blank rather than guessed from the URL, since UUID-based ATS links produce garbage (e.g. `59f3c28d...` → "F C D C A E Cef Ce").

## Free Tier & API Key

Each IP gets **20 free checks per day** using the server's shared Gemini key. Once the limit is hit, the UI prompts you to paste your own free Gemini API key — no account needed beyond that. You can get one in ~30 seconds at [aistudio.google.com/apikey](https://aistudio.google.com/apikey). The key is saved to localStorage and sent with each request; it never touches the server's storage.

If the server already has a key configured, the key input field is hidden entirely.

## Error Handling

| Error | Cause | What happens |
|---|---|---|
| `429 Too Many Requests` | Gemini quota exhausted (server key or your own key) | UI shows a clear message with a link to get a new key |
| `503 Service Unavailable` | Render cold start or Gemini API down | UI shows a retry prompt; usually resolves in a few seconds |

### ⚠️ Job Description Warnings

| Warning | Cause | What happens |
|---|---|---|
| "Job description unavailable" (amber banner) | Site blocks scrapers, requires login, or is JS-rendered with no meta fallback | Score and skill breakdown are hidden — based on job title only and unreliable. Open the job directly to verify. |
| "Description not used" chip | Fetched page had less than 100 chars of useful text | Same as above — title-only estimate |

**Known affected sites:**
- **LinkedIn** — guest API works for older job IDs but is increasingly blocked for recent postings. Inconsistent — try the URL, if the banner appears the description wasn't fetched.
- **JS-rendered sites** (e.g. workatastartup.com) — scraper falls back to the page's meta description, which usually contains the full JD. Works in most cases.

## Privacy

Resume text is parsed in memory and sent to Google's Gemini API for scoring. It is not stored on this server. However, it does transit Google's infrastructure — do not upload resumes containing sensitive personal data beyond what you'd normally share with a job application.

## Performance & Availability

### Usage counts

`usage.py` keeps anonymous daily counters: checks, translations and errors by client (extension / web / api), result language, own vs shared key, and job site host. Distinct users per day are counted from a one-way IP hash whose key changes daily, so no IP is stored. Counts never include resumes, job text, results or keys.

- **Upstash Redis** (free tier) when `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` are set: survives restarts and redeploys.
- Otherwise a local SQLite file (`USAGE_DB_PATH`, default `usage.db`), which Render's free plan wipes on redeploy.
- `STATS_TOKEN` hides the counts from `/stats` unless `?token=` matches. `USAGE_SECRET` keeps the daily hashes stable across restarts.

Hosted on Render's free tier — the instance sleeps after ~15 minutes of inactivity. The first request after a sleep triggers a cold start (~30–60 seconds). Subsequent requests are fast. The `/health` endpoint can be used to wake the instance before a batch run.

## Stack

- **Backend:** FastAPI + Python
- **LLM:** Google Gemini (`gemini-2.5-flash-lite`) — model set in `scorer.py`
- **Resume parsing:** PyMuPDF (PDF), python-docx (DOCX)
- **Hosting:** Render (auto-deploy from `master`)

## Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Web UI |
| `POST` | `/fit-check` | Score a single job URL |
| `POST` | `/fit-check/batch` | Score up to 10 job URLs |
| `POST` | `/cover-letter` | Generate a tailored cover letter (on-demand, for 65+ scores) |
| `GET` | `/config` | Returns `{key_configured: bool}` |
| `GET` | `/stats` | Today's request count, plus persistent usage counts (`?token=` when `STATS_TOKEN` is set, `?days=` for the window) |
| `GET` | `/health` | Health check |

## Future Ideas

### LLM-as-judge for cover letters (not built yet)

Today the cover letter's guardrails ("every fact must be in the resume", "don't re-label the domain", "no fake upskilling") live only inside `COVER_PROMPT`; the only code check is `_opening()` (company named, no banned phrases). Nothing independently verifies the matched and gap paragraphs.

Idea, modelled on SumUp's AML narrative evaluator ([article](https://sumup.com/careers/evaluating-llm-application), 2023): after generating, make a second Gemini call that judges the letter against the resume and JD and returns JSON.

| Criterion (0-5) | Checks |
|---|---|
| Faithfulness | Every claim, number and technology is in the resume; list `unsupported_claims` |
| JD coverage | Letter addresses the JD's top 3 requirements |
| Domain honesty | Past work described as in the resume (surveillance is not "payments") |
| Gap honesty | Gap paragraph admits gaps, no invented "currently learning" |
| Specificity | Concrete evidence, not generic filler |

```json
{"faithfulness": 4, "jd_coverage": 5, "domain_honesty": 5, "gap_honesty": 3, "specificity": 4,
 "overall": 4.2, "unsupported_claims": ["'led a team of 8' - resume says mentored juniors"], "fix": "Remove team size"}
```

- **UI:** "Letter quality 4.2/5" badge; highlight `unsupported_claims` in amber.
- **Auto-retry:** if faithfulness < 4, regenerate once with the judge's feedback added to the prompt.
- **Measured number:** generate letters for ~20 real tracker jobs, score them by hand, compare with the judge and report agreement (e.g. "judge agreed with manual review on X% of letters, caught N hallucinated claims"). SumUp did not publish an agreement figure.
- **Bias guards (from SumUp):** one hand-labelled "perfect 5" few-shot example; tell the judge length earns no points; ideally judge with a different model than the generator (self-enhancement bias).
- **Cost:** one extra Gemini call per letter; reuse the existing delay and 429 retry.

## Local Dev

```bash
pip install -r requirements.txt
# add GEMINI_API_KEY to .env
uvicorn main:app --reload
```
