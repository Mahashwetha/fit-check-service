"""
Scorer — fetches job description from a URL and scores it against a resume
using Gemini 2.5 Flash.

Standalone module — no dependency on the job agent.
Requires GEMINI_API_KEY environment variable.
"""

import json
import os
import re
import time

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

# Load .env for local dev (no-op in production where env vars are set directly)
load_dotenv()

GEMINI_MODEL = 'gemini-2.5-flash-lite'
GEMINI_URL = (
    f'https://generativelanguage.googleapis.com/v1beta/models/'
    f'{GEMINI_MODEL}:generateContent'
)


def _extract_json(raw: str, kind: str = 'object') -> str:
    """Strip markdown fences and extract the first JSON object or array."""
    # Remove markdown code fences (```json ... ``` or ``` ... ```)
    text = re.sub(r'```(?:json)?\s*', '', raw).replace('```', '').strip()

    if kind == 'array':
        m = re.search(r'\[', text)
        if not m:
            raise ValueError(f'No JSON array found in response: {raw[:300]}')
        start = m.start()
        depth, in_str, escape = 0, False, False
        for i, ch in enumerate(text[start:], start):
            if escape:
                escape = False
                continue
            if ch == '\\' and in_str:
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == '[':
                depth += 1
            elif ch == ']':
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
    else:
        m = re.search(r'\{', text)
        if not m:
            raise ValueError(f'No JSON object found in response: {raw[:300]}')
        start = m.start()
        depth, in_str, escape = 0, False, False
        for i, ch in enumerate(text[start:], start):
            if escape:
                escape = False
                continue
            if ch == '\\' and in_str:
                escape = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]

    raise ValueError(f'Unbalanced JSON in response: {raw[:300]}')


# ── Gemini call ───────────────────────────────────────────────────────────────

def _call_gemini(prompt: str, api_key: str = '', temperature: float = 0.2) -> str:
    api_key = api_key or os.environ.get('GEMINI_API_KEY', '')
    if not api_key:
        raise RuntimeError('No Gemini API key provided. Enter your key in the form or set GEMINI_API_KEY on the server.')

    payload = {
        'contents': [{'parts': [{'text': prompt}]}],
        'generationConfig': {
            'temperature': temperature,
            'maxOutputTokens': 8192,
        },
    }
    last_exc = None
    for attempt in range(3):
        try:
            # key in a header, never in the URL: request errors include the URL and can reach the browser
            resp = requests.post(
                GEMINI_URL,
                headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
                json=payload,
                timeout=30,
            )
            if resp.status_code in (500, 503) and attempt < 2:
                time.sleep(5 * (attempt + 1))  # 5s, 10s — retry only on server errors
                continue
            if resp.status_code in (429, 503):
                raise RuntimeError('Gemini rate limit reached. Add your own Gemini API key to continue.')
            if resp.status_code == 503:
                raise RuntimeError('Gemini is temporarily overloaded — please try again in a few seconds.')
            if resp.status_code == 401:
                raise RuntimeError('Invalid Gemini API key. Please check your key and try again.')
            resp.raise_for_status()
            return resp.json()['candidates'][0]['content']['parts'][0]['text']
        except RuntimeError:
            raise
        except requests.exceptions.RequestException as e:
            last_exc = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError('Gemini is temporarily overloaded — please try again in a few seconds.')


# ── Job description fetching ──────────────────────────────────────────────────

def fetch_job_description(url: str) -> str:
    """Fetch and clean job description text from a URL.
    Supports LinkedIn, WTTJ (Algolia), and generic HTML pages.
    Returns plain text (up to 4000 chars), or '' on failure.
    """
    url_lower = url.lower()
    if 'linkedin.com/jobs/view/' in url_lower:
        return _fetch_linkedin(url)
    if 'welcometothejungle.com' in url_lower:
        return _fetch_wttj(url)
    desc, _, _ = _fetch_generic(url)
    return desc


def fetch_job_info(url: str) -> tuple[str, str, str]:
    """Returns (description, title, company) for a job URL.
    title and company are populated from ld+json when available (e.g. Ashby, Jobicy).
    """
    url_lower = url.lower()
    if 'linkedin.com/jobs/view/' in url_lower:
        return _fetch_linkedin(url), '', ''
    if 'welcometothejungle.com' in url_lower:
        m = re.search(r'/companies/([^/]+)/jobs/([^?&#]+)', url)
        wttj_company = m.group(1).replace('-', ' ').title() if m else ''
        wttj_title = re.sub(r'_[a-z]+$', '', m.group(2)).replace('-', ' ').title() if m else ''
        return _fetch_wttj(url), wttj_title, wttj_company
    return _fetch_generic(url)


def _fetch_linkedin(url: str) -> str:
    m = re.search(r'-(\d+)(?:\?|$)', url)
    if not m:
        return ''
    job_id = m.group(1)
    api_url = f'https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{job_id}'
    try:
        resp = requests.get(api_url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=15)
        if resp.status_code != 200:
            return ''
        match = re.search(r'show-more-less-html__markup[^>]*>(.*?)</div', resp.text, re.DOTALL)
        if not match:
            return ''
        text = re.sub(r'<[^>]+>', ' ', match.group(1))
        return ' '.join(text.split())[:4000]
    except Exception:
        return ''


def _fetch_wttj(url: str) -> str:
    m = re.search(r'/companies/([^/]+)/jobs/([^?&#]+)', url)
    if not m:
        return _fetch_generic(url)
    job_slug = m.group(2)
    try:
        algolia_url = 'https://CSEKHVMS53-dsn.algolia.net/1/indexes/wttj_jobs_production_fr/query'
        headers = {
            'X-Algolia-Application-Id': 'CSEKHVMS53',
            'X-Algolia-API-Key': '4bd8f6215d0cc52b26430765769e65a0',
            'Content-Type': 'application/json',
            'Origin': 'https://www.welcometothejungle.com',
            'Referer': 'https://www.welcometothejungle.com/',
        }
        query = job_slug.replace('-', ' ')
        payload = {'params': f'query={query}&hitsPerPage=5'}
        resp = requests.post(algolia_url, headers=headers, json=payload, timeout=15)
        if resp.ok:
            for hit in resp.json().get('hits', []):
                if hit.get('slug') == job_slug:
                    desc = hit.get('description') or hit.get('profile') or ''
                    if isinstance(desc, dict):
                        desc = ' '.join(str(v) for v in desc.values())
                    if desc:
                        return str(desc)[:4000]
    except Exception:
        pass
    return _fetch_generic(url)


_JOB_BOARD_NAMES = {
    'built in', 'builtin', 'linkedin', 'indeed', 'glassdoor', 'we work remotely',
    'weworkremotely', 'workable', 'greenhouse', 'lever', 'ashby', 'jobicy',
    'himalayas', 'remoteok', 'remotive', 'wellfound', 'angellist', 'startup jobs',
    'dice', 'ziprecruiter', 'monster', 'careerbuilder', 'simplyhired',
}


def _parse_page_title_meta(soup) -> tuple[str, str]:
    """Extract (role_title, company) from og:title or <title> using 'Role at Company | Site' pattern.
    Returns ('', '') if extracted company looks like a job board name."""
    og = soup.find('meta', attrs={'property': 'og:title'})
    page_title_str = og.get('content', '') if og else ''
    if not page_title_str:
        t = soup.find('title')
        page_title_str = t.get_text() if t else ''
    m = re.match(r'^(.+?)\s+at\s+(.+?)(?:\s*[|\-–]|$)', page_title_str)
    if m:
        role = m.group(1).strip()
        company = m.group(2).strip()
        if company.lower() not in _JOB_BOARD_NAMES:
            return role, company
    return '', ''


def _fetch_generic(url: str) -> tuple[str, str, str]:
    """Returns (description, title, company). title/company are empty strings when not found."""
    try:
        # Some sites (e.g. workatastartup.com) return 406 without Accept headers
        headers = {
            'User-Agent': (
                'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
                'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
            ),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'en-US,en;q=0.9',
        }
        resp = requests.get(url, headers=headers, timeout=15)
        if resp.status_code != 200:
            return '', '', ''
        soup = BeautifulSoup(resp.text, 'html.parser')
        ld_desc, ld_title, ld_company = '', '', ''
        for ld in soup.find_all('script', type='application/ld+json'):
            if not ld.string:
                continue
            try:
                data = json.loads(ld.string)
                desc = data.get('description', '')
                if desc and len(desc) > 100:
                    ld_desc = BeautifulSoup(desc, 'html.parser').get_text(' ', strip=True)[:4000]
                    ld_title = data.get('title', '') or data.get('name', '')
                    org = data.get('hiringOrganization', {})
                    ld_company = org.get('name', '') if isinstance(org, dict) else ''
                    break
            except Exception:
                pass
        # Fill missing title/company from og:title / <title> ("Role at Company | Site")
        if not ld_title or not ld_company:
            meta_title, meta_company = _parse_page_title_meta(soup)
            if not ld_title:
                ld_title = meta_title
            if not ld_company:
                ld_company = meta_company
        if ld_desc:
            return ld_desc, ld_title, ld_company
        for tag in soup(['script', 'style', 'nav', 'footer', 'header']):
            tag.decompose()
        text = soup.get_text(' ', strip=True)
        # JS-rendered shells (e.g. workatastartup.com) leave almost no visible
        # text but often ship the full JD in the meta description
        if len(text) < 500:
            meta = (soup.find('meta', attrs={'name': 'description'})
                    or soup.find('meta', attrs={'property': 'og:description'}))
            content = meta.get('content', '') if meta else ''
            if len(content) > len(text):
                text = content
        return text[:4000], ld_title, ld_company
    except Exception:
        return '', '', ''


# ── Scoring ───────────────────────────────────────────────────────────────────

JD_TEXT_MAX_CHARS = 12000


def clean_jd_text(text: str) -> str:
    """Normalise job description text sent by a client (e.g. the browser extension):
    collapse whitespace and cap the length. Returns '' for None/empty input."""
    if not text:
        return ''
    return ' '.join(str(text).split())[:JD_TEXT_MAX_CHARS]


def score_fit(url: str, resume_text: str, title: str = '', company: str = '', api_key: str = '',
              jd_text: str = '') -> dict:
    """Score fit against resume_text. The job description comes from jd_text when the
    client already has it (browser extension reading the rendered page, which works on
    LinkedIn and other JS pages), otherwise it is fetched from url.

    Returns:
      {
        "score": int,
        "verdict": str,         Weak | Moderate | Good | Strong
        "matched": [...],       list of {skill, evidence}
        "missing": [...],       list of {skill, required}
        "partial": [...],       list of {skill, note}
        "recommendation": str,
        "description_used": bool,
        "title": str,
        "company": str,
        "url": str,
      }
    """
    jd_text = clean_jd_text(jd_text)
    if len(jd_text) > 100:
        description, ld_title, ld_company = jd_text, '', ''
    elif url:
        description, ld_title, ld_company = fetch_job_info(url)
    else:
        description, ld_title, ld_company = '', '', ''
    has_desc = bool(description and len(description) > 100)

    # Prefer ld+json metadata; never fall back to URL slug (produces garbage for UUID-based ATS)
    if not title:
        title = ld_title or ''
    if not company:
        company = ld_company or ''
    desc_section = f'\n\nJOB DESCRIPTION:\n{description[:3000]}' if has_desc else ''

    prompt = f"""You are a senior tech recruiter. Do a skill-by-skill fit analysis for this candidate.

CANDIDATE RESUME:
{resume_text[:2500]}

JOB:
Title: {title}
Company: {company}{desc_section}

Reply ONLY in this exact JSON format (no markdown, no extra text):
{{
  "score": <0-100>,
  "verdict": "<Weak|Moderate|Good|Strong>",
  "title": "<actual job title from the description; keep the given title if no description>",
  "company": "<company name from the description, or the given company>",
  "matched": [
    {{"skill": "<skill name>", "evidence": "<where it appears on resume, max 8 words>"}},
    ...
  ],
  "missing": [
    {{"skill": "<skill name>", "required": "<mandatory or nice-to-have, max 8 words>"}},
    ...
  ],
  "partial": [
    {{"skill": "<skill name>", "note": "<what they have vs what's needed, max 10 words>"}},
    ...
  ],
  "recommendation": "<one sentence: apply / apply with cover note / skip>",
  "company_blurb": "<1-2 sentences about what the company does, drawn from the JD; empty string if not enough info>",
  "role_blurb": "<1-2 sentences about what this specific role involves, drawn from the JD; empty string if no description>",
  "language": "<specific language requirement from JD e.g. 'French required', 'English required', 'French + English required'; empty string if nothing specific mentioned>",
  "languages_required": [
    {{"language": "<spoken language name in English, e.g. French>", "level": "<mandatory|nice-to-have>"}},
    ...
  ],
  "languages_resume": ["<spoken languages the resume shows, names in English>", ...]
}}

Rules:
- matched: skills the JOB explicitly requires or prefers AND that are clearly present on the resume (0-6 items). Do NOT list resume skills the job never asks for.
- missing: skills explicitly required or preferred in JD but absent from resume (2-5 items)
- partial: skills where the JD asks for X and the candidate has something related but not X (0-3 items). e.g. JD wants Ruby, candidate has Java → partial or missing, never matched.
- Scoring: Strong 80+, Good 65-79, Moderate 40-64, Weak <40
- Be specific — use actual skill names, not vague terms like "experience"
- company_blurb and role_blurb: factual, from the JD only, max 2 sentences each, empty string if not enough context
- language: only populate if the JD explicitly states a language requirement; empty string if nothing specific is mentioned
- languages_required: spoken languages the JD explicitly asks for (never programming languages); "fluent", "required", "must" mean mandatory; "a plus", "nice to have", "appreciated" mean nice-to-have; empty list if none stated
- languages_resume: spoken languages listed or clearly evidenced on the resume; empty list if none """

    raw = _call_gemini(prompt, api_key=api_key)
    result = json.loads(_extract_json(raw, kind='object'))
    result['description_used'] = has_desc
    if not has_desc:
        # Without a JD, Gemini fills title/company from the resume (the candidate's own job)
        result['title'] = title
        result['company'] = company
    if not result.get('title'):
        result['title'] = title
    if not result.get('company') or result.get('company', '').strip().lower() == 'unknown':
        result['company'] = company
    if result.get('company', '').strip().lower() == 'unknown':
        result['company'] = ''
    result.setdefault('matched', [])
    result.setdefault('missing', [])
    result.setdefault('partial', [])
    result.setdefault('company_blurb', '')
    result.setdefault('role_blurb', '')
    result.setdefault('language', '')
    # flash-lite ignores the "only JD skills" rule sometimes and lists resume
    # skills the job never asks for — demote entries whose skill term doesn't
    # appear anywhere in the actual job description into 'extra', so the UI can
    # show them separately instead of them masquerading as JD requirements
    result['extra'] = []
    if has_desc:
        desc_lower = description.lower()

        def _in_jd(item: dict) -> bool:
            tokens = [t for t in re.split(r'[^a-z0-9+#.]+', item.get('skill', '').lower()) if len(t) > 2]
            if not tokens:
                return True  # no meaningful tokens to check, don't filter
            return all(re.search(rf'\b{re.escape(t)}\b', desc_lower) for t in tokens)

        result['extra'] = ([m for m in result['matched'] if not _in_jd(m)]
                           + [m for m in result['partial'] if not _in_jd(m)])
        result['matched'] = [m for m in result['matched'] if _in_jd(m)]
        result['partial'] = [m for m in result['partial'] if _in_jd(m)]
        result['missing'] = [m for m in result['missing'] if _in_jd(m)]
    apply_language_check(result, description if has_desc else '', resume_text)
    result['url'] = url
    return result


# ── Spoken-language check ─────────────────────────────────────────────────────
# Gemini extracts what the JD asks for; the comparison with the resume and the
# effect on the score are done here so they are deterministic and testable.

_LANG_ALIASES = {
    'french': 'French', 'français': 'French', 'francais': 'French',
    'english': 'English', 'anglais': 'English',
    'german': 'German', 'deutsch': 'German', 'allemand': 'German',
    'spanish': 'Spanish', 'español': 'Spanish', 'espanol': 'Spanish', 'espagnol': 'Spanish',
    'italian': 'Italian', 'italiano': 'Italian', 'italien': 'Italian',
    'dutch': 'Dutch', 'nederlands': 'Dutch', 'néerlandais': 'Dutch', 'neerlandais': 'Dutch',
    'portuguese': 'Portuguese', 'português': 'Portuguese', 'portugues': 'Portuguese', 'portugais': 'Portuguese',
    'chinese': 'Chinese', 'mandarin': 'Chinese', 'chinois': 'Chinese',
    'japanese': 'Japanese', 'japonais': 'Japanese',
    'arabic': 'Arabic', 'arabe': 'Arabic',
    'hindi': 'Hindi', 'tamil': 'Tamil', 'polish': 'Polish', 'polonais': 'Polish',
}

# Short, very common words: enough to tell French from English prose
_STOPWORDS = {
    'French': {'le', 'la', 'les', 'des', 'du', 'et', 'est', 'une', 'pour', 'dans', 'vous', 'nous',
               'avec', 'sur', 'qui', 'que', 'au', 'aux', 'en', 'votre', 'vos', 'notre', 'nos', 'sont', 'être'},
    'English': {'the', 'and', 'is', 'are', 'for', 'with', 'you', 'we', 'our', 'your', 'to', 'of',
                'in', 'on', 'will', 'be', 'that', 'this', 'as', 'an', 'or'},
}

LANGUAGE_CAP_SCORE = 60  # a missing mandatory language caps the fit at Moderate


def normalize_language(name: str) -> str:
    n = (name or '').strip().lower()
    n = re.sub(r'\s*\(.*?\)', '', n)  # "French (fluent)" -> "french"
    return _LANG_ALIASES.get(n, n.title())


def detect_text_language(text: str) -> str:
    """'French' or 'English' when the text is clearly written in it, else ''."""
    words = re.findall(r"[a-zà-ÿ]+", (text or '').lower())[:1500]
    if len(words) < 40:
        return ''
    counts = {lang: sum(w in sw for w in words) for lang, sw in _STOPWORDS.items()}
    best = max(counts, key=counts.get)
    other = min(counts, key=counts.get)
    if counts[best] >= 8 and counts[best] >= 2 * max(counts[other], 1):
        return best
    return ''


def _verdict_for(score: int) -> str:
    return 'Strong' if score >= 80 else 'Good' if score >= 65 else 'Moderate' if score >= 40 else 'Weak'


def apply_language_check(result: dict, description: str, resume_text: str) -> None:
    """Adds languages / language_status / language_capped to result, and for a missing
    mandatory language lists it under missing and caps the score.

    language_status: 'met' | 'not_met' (mandatory language missing) |
                     'likely_not_met' (JD written in a language the resume does not show) | 'none'
    """
    # what the candidate has: Gemini's list, names found in the resume text, the resume's own language
    have = {normalize_language(l) for l in (result.get('languages_resume') or []) if isinstance(l, str)}
    resume_lower = (resume_text or '').lower()
    for alias, lang in _LANG_ALIASES.items():
        if re.search(rf'\b{re.escape(alias)}\b', resume_lower):
            have.add(lang)
    resume_lang = detect_text_language(resume_text)
    if resume_lang:
        have.add(resume_lang)

    # what the job asks for
    required = {}
    for item in result.get('languages_required') or []:
        if not isinstance(item, dict):
            continue
        lang = normalize_language(item.get('language', ''))
        if not lang:
            continue
        level = 'mandatory' if str(item.get('level', '')).lower().startswith('mand') else 'nice-to-have'
        if required.get(lang) != 'mandatory':
            required[lang] = level
    jd_lang = detect_text_language(description)
    if jd_lang and jd_lang not in required:
        required[jd_lang] = 'inferred'  # posting is written in it, no explicit requirement

    languages = [{'language': lang, 'level': level, 'met': lang in have} for lang, level in required.items()]
    result['languages'] = languages
    result['languages_resume'] = sorted(have)

    missing_mandatory = [l for l in languages if l['level'] == 'mandatory' and not l['met']]
    missing_inferred = [l for l in languages if l['level'] == 'inferred' and not l['met']]
    if missing_mandatory:
        result['language_status'] = 'not_met'
    elif missing_inferred:
        result['language_status'] = 'likely_not_met'
    elif languages:
        result['language_status'] = 'met'
    else:
        result['language_status'] = 'none'

    result['language_capped'] = False
    if missing_mandatory:
        listed = {str(m.get('skill', '')).lower() for m in result.get('missing', [])}
        for l in missing_mandatory:
            if l['language'].lower() not in listed:
                result.setdefault('missing', []).append(
                    {'skill': l['language'], 'required': 'mandatory language, not on resume'})
        # the model sometimes lists the language as matched anyway
        names = {l['language'].lower() for l in missing_mandatory}
        result['matched'] = [m for m in result.get('matched', []) if str(m.get('skill', '')).lower() not in names]
        try:
            score = int(result.get('score', 0))
        except (TypeError, ValueError):
            score = 0
        if score > LANGUAGE_CAP_SCORE:
            result['score'] = LANGUAGE_CAP_SCORE
            result['verdict'] = _verdict_for(LANGUAGE_CAP_SCORE)
            result['language_capped'] = True


def score_fit_batch_urls(urls: list[str], resume_text: str, api_key: str = '') -> list[dict]:
    """Fetch descriptions for multiple URLs and score all in ONE Gemini call.

    Returns list of result dicts sorted by score descending.
    Each dict has same shape as score_fit() plus 'url' and 'description_used'.
    """
    # Step 1 — fetch descriptions for all URLs
    jobs = []
    for url in urls:
        slug = re.sub(r'[-_]', ' ', url.rstrip('/').split('/')[-1].split('?')[0])
        slug = re.sub(r'[^a-zA-Z\s]', ' ', slug)
        title = ' '.join(slug.split()).title() or 'Unknown Role'
        description = fetch_job_description(url)
        has_desc = bool(description and len(description) > 100)
        jobs.append({
            'url': url,
            'title': title,
            'description': description[:2000] if has_desc else '',
            'description_used': has_desc,
        })

    # Step 2 — build one batched prompt
    job_lines = []
    for i, j in enumerate(jobs):
        desc_part = f"\n   Description: {j['description'][:500]}" if j['description'] else ''
        job_lines.append(f"{i + 1}. {j['title']} — {j['url']}{desc_part}")

    prompt = f"""You are a senior tech recruiter. Score each job's fit for this candidate.

CANDIDATE RESUME:
{resume_text[:2500]}

JOBS TO SCORE:
{chr(10).join(job_lines)}

Reply ONLY with a JSON array — one object per job, same order, no extra text:
[
  {{
    "score": <0-100>,
    "verdict": "<Weak|Moderate|Good|Strong>",
    "title": "<job title, clean>",
    "company": "<company name, infer from URL/description if possible>",
    "strengths": "<2-3 concrete matching points>",
    "gaps": "<2-3 concrete missing requirements>",
    "recommendation": "<one sentence: apply / apply with cover note / skip>"
  }},
  ...
]

Scoring: Strong 80+, Good 65-79, Moderate 40-64, Weak <40. Be honest and specific."""

    raw = _call_gemini(prompt, api_key=api_key)
    results = json.loads(_extract_json(raw, kind='array'))

    # Merge url + description_used back in and sort by score desc
    for i, r in enumerate(results):
        if i < len(jobs):
            r['url'] = jobs[i]['url']
            r['description_used'] = jobs[i]['description_used']

    results.sort(key=lambda x: x.get('score', 0), reverse=True)
    return results
