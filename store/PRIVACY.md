# Auto Fit-Check privacy policy

Last updated: 2026-12-08

Auto Fit-Check (formerly Fit-Check) is a browser extension that scores how well your resume fits the job posting you are viewing. This page explains what data it handles.

## What the extension stores

Stored only in your browser (`chrome.storage.local`), never on our server:

- the resume file you upload (PDF or DOCX)
- your Gemini API key, if you add one
- your settings (languages, auto-check, applicant limit, service URL)
- cached fit results for jobs you checked, and a count of free checks used today

Uninstalling the extension deletes all of it. The options page also has a **Clear cached results** button.

## What is sent, and where

When a fit check runs, the extension sends to the fit-check service (by default `https://fit-check-service.onrender.com`):

- your resume file
- the job description text read from the page you are viewing, with its title, company and URL
- your language levels, if you set them
- your Gemini API key, if you set one

The service extracts the resume text and sends it with the job description to Google's Gemini API to produce the score. The result is returned to your browser.

The service does **not** store your resume, the job description, the result or your API key. It keeps an in-memory count of requests per IP address for the daily free limit, which resets every day and on restart.

It also keeps **anonymous daily usage counts**: how many checks, translations and errors there were each day, split by client (extension, website), result language (English or French), whether your own key or the shared key was used, and the job site's host name (for example `linkedin.com`, never the full URL). To count distinct users per day, your IP address is turned into a one-way hash with a key that changes every day, so no IP address is stored and the same person cannot be linked across days. These counts contain nothing that identifies you. Google processes the data under the [Gemini API terms](https://ai.google.dev/gemini-api/terms).

## What the extension reads

On supported job sites (LinkedIn Jobs, Welcome to the Jungle, Indeed, Greenhouse, Lever, Ashby, Workable, SmartRecruiters) it reads the job posting on the page. On other sites it reads a page only when you click **Check fit on this page**. It does not read your browsing history, other tabs, cookies or form data.

## What we don't do

- No selling or sharing of data with third parties, other than sending the job and resume text to Google Gemini to compute the score.
- No advertising, no tracking, and no analytics beyond the anonymous daily counts above.
- No use of the data for anything other than the fit check, and none for creditworthiness or lending.

## Contact

Questions: open an issue at [github.com/Mahashwetha/fit-check-service](https://github.com/Mahashwetha/fit-check-service/issues).
