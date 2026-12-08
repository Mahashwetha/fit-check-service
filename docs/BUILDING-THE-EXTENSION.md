# Building the Auto Fit-Check extension (technical)

How the Chrome extension was built on top of the Fit-Check web service, so you can build something similar. For installing and using it, see the user guide [Fit-Check-User-Guide.pdf](Fit-Check-User-Guide.pdf).

## Architecture

```
job page --(content script reads the JD text)--> service worker
service worker --(resume + jd_text + optional own key)--> FastAPI on Render --> Gemini
FastAPI --> JSON result --> service worker (cached per job + resume) --> badge on the page
```

| Part | Tech |
|---|---|
| Scoring service | Python, FastAPI, Gemini 2.5 Flash-Lite, Docker, Render free tier |
| Extension | Manifest V3: content script, service worker, popup, options page |
| Tests | pytest + Playwright (Chromium) |

## 1. Make the backend extension-ready

| Change | Why |
|---|---|
| `POST /fit-check` accepts `jd_text` (URL is only metadata) | The extension reads the rendered page, so LinkedIn and other JavaScript pages work; the server can't scrape them |
| CORS `allow_origin_regex=r'^chrome-extension://[a-z]{32}$'` | The extension can call the API without extra host permissions |
| Cheap `GET /health` | Probed with a 4s timeout; slow = Render cold start, so the badge shows "warming up (about 40s)" |
| `GET /config` | Options page can tell whether the server has its own key |
| Per-IP daily quota + optional user key per request | A shared free LLM key runs out; a user key is used for that request only |
| Store nothing server-side | Keeps the privacy policy simple |

## 2. Extension files

| File | Role |
|---|---|
| `manifest.json` | Permissions `storage`, `activeTab`, `scripting`; host permission only for the API; content-script matches for the 8 job sites |
| `extract.js` | Per-site JD extraction, falls back to JobPosting ld+json, then main text. No browser APIs, so it can be pasted into DevTools |
| `content.js` | Detects job pages (incl. SPA navigation), debounces, draws the badge |
| `background.js` | Service worker: API calls, warm-up, cache, free-check cap |
| `popup.*` | Result for the tab; "Check fit on this page" for other sites (`activeTab` + `scripting`) |
| `options.*` | Resume (base64 in `chrome.storage.local`), key, languages, service URL, auto-check, applicant limit |

## 3. Techniques that mattered

- **SPA navigation** (LinkedIn, Indeed): poll the page key every 1s, debounce 1.5s, retry extraction until the text differs from the last job's, or you score the previous job.
- **Shadow DOM badge**: site CSS can't break it, and it can't break the site.
- **MV3 service worker lifetime**: workers stop after ~30s idle; while a request is pending, call a cheap extension API every 20s.
- **Cache key = job + resume version + settings**: revisits cost nothing, a new resume gives fresh results.
- **Save quota**: skip auto-check on LinkedIn jobs with more than N applicants ("Check anyway" button); 3 free checks a day per browser on the shared key, then ask for the user's own free key. A self-hosted service URL isn't capped.
- **Two languages without `chrome.i18n`**: Chrome's built-in system follows the browser language and can't be switched at runtime, so `i18n.js` holds an English/French dictionary. "Auto" picks French when the posting text is French (stopword count, same idea as the server), the badge has a one-click switch, and the server writes the result text in that language (`output_lang`). Results are cached per language. Switching language must not re-score (a second Gemini run gives another score and other skills), so the switch posts the cached result to `/translate`, which translates only the free-text fields in one call (temperature 0, one attempt) and keeps score, verdict, skill names and language data as they are. If Gemini is busy the badge shows the result untranslated with a note and caches nothing; a Re-check drops the other language's copy. `_locales/` only translates the store description.
- **Single-page sites that keep stale data** (APEC): read the description from the page, and use the JobPosting ld+json only when its `url` contains the open offer's id.
- **All user data in `chrome.storage.local`**: nothing is tied to one person, so it can be shared.

## 4. Tests

```powershell
pip install -r requirements-dev.txt
python -m playwright install chromium
python -m pytest tests -q
```

- Playwright loads the unpacked extension and runs it against the real FastAPI app on 127.0.0.1; only Gemini is mocked.
- Fixture pages are served under the **real** site URLs, so the manifest's content-script matches apply as in production.
- Live markup check: `$env:FITCHECK_LIVE=1; python -m pytest tests/extension/test_live_sites.py -v -s`. WTTJ blocks headless (403), LinkedIn needs sign-in, Indeed has a bot check: test those by hand.
- By hand: paste `extract.js` into the DevTools console, run `FitCheckExtract.extract()`.

## 5. Before publishing

- Remove unfinished features (the cover letter button was removed for v0.1).
- Protect the shared LLM key (free-check cap).
- Trim `host_permissions` to what ships (localhost was dropped; CORS keeps local tests working).
- Bump `version` in `manifest.json` for every upload.
- Privacy policy at a public URL: [store/PRIVACY.md](../store/PRIVACY.md). Listing text and permission explanations: [store/LISTING.md](../store/LISTING.md).

## 6. Publish to the Chrome Web Store

1. Run the tests (`python -m pytest tests -q`), bump `version` in `extension/manifest.json`, commit and push.
2. Zip the contents of `extension/` so `manifest.json` is at the zip root:
   ```powershell
   Compress-Archive -Path extension\* -DestinationPath dist\fit-check-extension.zip -Force
   ```
3. In a normal Chrome window open [the developer dashboard](https://chrome.google.com/webstore/devconsole); first time: register and pay the one-time USD 5 fee.
4. **+ New item** (or **Package > Upload new package** for updates), upload the zip.
5. Fill in the tabs from [store/LISTING.md](../store/LISTING.md):
   - **Store listing**: description, category Productivity, 128px icon, a 1280x800 screenshot.
   - **Privacy**: single purpose, a justification per permission, remote code No, data types, the 3 certifications, privacy policy URL.
   - **Distribution**: **Unlisted** (link only) to start; Public later.
   - **Account**: verify a contact email.
6. **Submit for review** (usually 1-3 days). Put the store link in the README when approved.

The backend (`fit-check-service.onrender.com`) deploys from this repo on Render (`render.yaml`, Dockerfile); `GEMINI_API_KEY` is set in the Render dashboard, never in git.

## Gotchas

| Problem | Fix |
|---|---|
| Free host sleeps, first call ~40s | `/health` probe, "warming up" state, long timeout |
| Service worker killed mid-request | keep-alive every 20s while pending |
| SPA shows the previous job's text | retry until the text changes |
| Job board name shown as company | prefer ld+json; denylist board names; blank beats wrong |
| Gemini markdown fences / truncated JSON | strip fences, raise max tokens, parse defensively |
| Retrying 429 burns more quota | retry only 500/503 |
| Web Store dashboard won't open in embedded browsers | use a normal Chrome window |

## Timeline

| When | Milestone |
|---|---|
| 2026-06 | Web app: FastAPI + Gemini scoring, own-key field, quota, Render |
| 2026-07 to 10 | Skill breakdown, language check, blurbs, extraction fixes, cover letter (web app) |
| 2026-12-03 | Extension + raw `jd_text` scoring + Playwright tests |
| 2026-12-05 | Language levels, crowded-job skip |
| 2026-12-07 | Store prep: cover letter removed from extension, free-check cap, listing + privacy policy |
