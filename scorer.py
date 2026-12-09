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

def _call_gemini(prompt: str, api_key: str = '', temperature: float = 0.2, attempts: int = 3) -> str:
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
    for attempt in range(attempts):
        try:
            # key in a header, never in the URL: request errors include the URL and can reach the browser
            resp = requests.post(
                GEMINI_URL,
                headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key},
                json=payload,
                timeout=30,
            )
            if resp.status_code in (500, 503) and attempt < attempts - 1:
                time.sleep(5 * (attempt + 1))  # 5s, 10s — retry only on server errors
                continue
            if resp.status_code == 429:
                raise RuntimeError('Gemini rate limit reached. Add your own Gemini API key to continue.')
            if resp.status_code in (500, 503):
                # still failing after the retries: Google is busy, not a quota problem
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
              jd_text: str = '', my_languages: str = '', output_lang: str = 'en') -> dict:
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
    # output_lang 'fr': free-text fields in French (browser extension in French); everything
    # the code reads (keys, verdict, skill names, language names and levels) stays English
    lang_rule = ("\n- Write evidence, required, note, recommendation, company_blurb, role_blurb and language in French. "
                 "Keep the JSON keys, the verdict value, the skill names (as written in the job description) and the "
                 "languages_required / languages_resume values in English exactly as specified above."
                 if output_lang == 'fr' else '')
    # the example text steers the model's wording, so give it in the output language
    rec_hint = ('<une phrase en français : postuler / postuler avec une lettre de motivation / passer>'
                if output_lang == 'fr' else '<one sentence: apply / apply with cover note / skip>')
    lang_head = ('IMPORTANT: write every free-text value in French (see the last rule).\n\n'
                 if output_lang == 'fr' else '')

    prompt = f"""{lang_head}You are a senior tech recruiter. Do a skill-by-skill fit analysis for this candidate.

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
  "recommendation": "{rec_hint}",
  "company_blurb": "<1-2 sentences about what the company does, drawn from the JD; empty string if not enough info>",
  "role_blurb": "<1-2 sentences about what this specific role involves, drawn from the JD; empty string if no description>",
  "language": "<specific language requirement from JD e.g. 'French required', 'English required', 'French + English required'; empty string if nothing specific mentioned>",
  "languages_required": [
    {{"language": "<spoken language name in English, e.g. French>", "level": "<mandatory|nice-to-have>", "min_level": "<basic|intermediate|fluent|native, or empty if not stated>"}},
    ...
  ],
  "languages_resume": [{{"language": "<spoken language the resume shows, name in English>", "level": "<basic|intermediate|fluent|native, or empty if the resume gives none>"}}, ...]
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
- languages_resume: spoken languages listed or clearly evidenced on the resume, with the level the resume states (A1/A2 = basic, B1 = intermediate, B2/C1 = fluent, C2 = native); empty list if none {lang_rule}"""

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
    apply_language_check(result, description if has_desc else '', resume_text, my_languages)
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

LANGUAGE_CAP_SCORE = 60  # a missing or too-weak mandatory language caps the fit at Moderate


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


# Coarse levels: 1 basic (A1-A2), 2 intermediate (B1), 3 fluent (B2-C1), 4 native (C2)
LEVEL_NAMES = {1: 'basic', 2: 'intermediate', 3: 'fluent', 4: 'native'}
DEFAULT_REQUIRED_LEVEL = 3  # "French required" without a level usually means working fluency
_LEVEL_WORDS = [
    (4, r'native|mother tongue|langue maternelle|bilingual|bilingue|c2'),
    (3, r'fluent(?:ly)?|fluency|proficient|proficiency|full professional|professional|courant|'
        r'professionnel(?:le)?|advanced|avanc[ée]|c1|b2'),
    (2, r'intermediate|interm[ée]diaire|conversational|working knowledge|b1'),
    (1, r'basic|beginner|elementary|notions?|d[ée]butant|scolaire|limited|a1|a2'),
]
_LEVEL_RE = [(lvl, re.compile(rf'\b(?:{pat})\b', re.I)) for lvl, pat in _LEVEL_WORDS]
_ALIAS_RE = re.compile(r'\b(' + '|'.join(sorted(map(re.escape, _LANG_ALIASES), key=len, reverse=True)) + r')\b', re.I)


def parse_level(word: str):
    """'B1' -> 2, 'courant' -> 3, 'fluent' -> 3, unknown -> None."""
    for lvl, rx in _LEVEL_RE:
        if rx.search(word or ''):
            return lvl
    return None


def find_languages(text: str) -> dict:
    """{language: level or None} for every language named in text, with the level word
    nearest to it in the same list item ("Fluent English, basic French", "French (B1)")."""
    found = {}
    text = text or ''
    hits = list(_ALIAS_RE.finditer(text))
    for i, m in enumerate(hits):
        lang = _LANG_ALIASES[m.group(1).lower()]
        before = text[max(0, m.start() - 40):m.start()]
        cut = max(before.rfind(c) for c in ',;\n|•/')
        if cut >= 0:
            before = before[cut + 1:]
        if i > 0 and hits[i - 1].end() > m.start() - 40:  # don't take the previous language's word
            before = before[-(m.start() - hits[i - 1].end()):] if m.start() > hits[i - 1].end() else ''
        after_end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
        after = text[m.end():min(after_end, m.end() + 40)]
        stops = [after.find(c) for c in ';\n|•' if after.find(c) >= 0]
        if stops:
            after = after[:min(stops)]
        comma = after.find(',')
        if comma >= 0 and '(' not in after[:comma]:  # "Fluent English, basic French": stop at the comma
            after = after[:comma]
        best = None  # (distance, level)
        for lvl, rx in _LEVEL_RE:
            for lm in rx.finditer(after):
                d = lm.start()
                if best is None or d < best[0]:
                    best = (d, lvl)
            for lm in rx.finditer(before):
                d = len(before) - lm.end() + 2  # slight preference for "French (B1)" over "B1 French"
                if best is None or d < best[0]:
                    best = (d, lvl)
        level = best[1] if best else None
        if lang not in found or (level or 0) > (found[lang] or 0):
            found[lang] = level
    return found


# Words that turn a language name into a requirement ("fluent English", "French required",
# "speak German", "anglais courant"). A bare mention ("models trained for French clinical
# text", "our French customers") is not one.
_ASK_RE = re.compile(
    r'\b(?:speak(?:s|ing)?|spoken|written|writing|oral|verbal|communicat\w*|required|requis\w*|'
    r'mandatory|obligatoire|must|essential|indispensable|exig\w*|skills?|comp[ée]tences?|'
    r'ma[iî]trise\w*|ma[iî]triser|parl\w*|pratique|knowledge|command|'
    r'a plus|nice to have|appreciated|appr[ée]ci[ée]\w*|souhait\w*|bonus|plus)\b', re.I)


def language_asked(description: str, lang: str) -> bool:
    """True when the job text asks for lang: a level word or a requirement word in the same
    clause as the language name. Gemini sometimes lists a language only because the text
    names it (Doctolib: "medical language models trained for French clinical text")."""
    text = description or ''
    for m in _ALIAS_RE.finditer(text):
        if _LANG_ALIASES[m.group(1).lower()] != lang:
            continue
        before = text[max(0, m.start() - 50):m.start()]
        after = text[m.end():m.end() + 50]
        # a "Languages:" / "Langues" heading right before the name, possibly after other
        # languages of the same list ("Languages\n- English\n- French")
        head = _ALIAS_RE.sub(' ', text[max(0, m.start() - 80):m.start()])
        head = re.sub(r'(?:[\s,/&•*:\-–]|\band\b|\bet\b)+$', '', head, flags=re.I)
        if re.search(r'\b(?:languages?|langues?)$', head, re.I):
            return True
        before = re.split(r'[.;:\n•|]', before)[-1]
        after = re.split(r'[.;:\n•|]', after)[0]
        window = f'{before} {after}'
        if any(rx.search(window) for _, rx in _LEVEL_RE) or _ASK_RE.search(window):
            return True
        if re.search(r'\b(?:in|en)\s*$', before, re.I):  # "work in French", "en anglais"
            return True
    return False


def apply_language_check(result: dict, description: str, resume_text: str, my_languages: str = '') -> None:
    """Compares the spoken languages a job needs with the candidate's, including the level.

    The candidate's languages come from my_languages when given (the user's own statement,
    e.g. "English: native, French: B1"), otherwise from the resume (Gemini's list, language
    names and levels in the resume text, and the language the resume is written in).

    Adds result['languages'] = [{language, level: mandatory|nice-to-have|inferred, need, have,
    met, reason: ''|missing|level}], language_status ('met' | 'not_met' | 'likely_not_met' |
    'none'), language_source ('settings' | 'resume') and language_capped. A mandatory
    language that is missing (listed under missing) or below the needed level (listed
    under partial) caps the score at LANGUAGE_CAP_SCORE.
    """
    # ── what the candidate has: {language: level or None}
    if (my_languages or '').strip():
        have = find_languages(my_languages[:500])
        source = 'settings'
    else:
        source = 'resume'
        have = find_languages(resume_text)
        for item in result.get('languages_resume') or []:
            name = item.get('language') if isinstance(item, dict) else item
            if not isinstance(name, str) or not name.strip():
                continue
            lang = normalize_language(name)
            lvl = parse_level(str(item.get('level', ''))) if isinstance(item, dict) else None
            if lang not in have or (lvl or 0) > (have[lang] or 0):
                have[lang] = lvl if lvl else have.get(lang)
        resume_lang = detect_text_language(resume_text)
        if resume_lang and not have.get(resume_lang):
            have[resume_lang] = 3  # a resume written in a language: at least working fluency

    # ── what the job needs: {language: (kind, level)}
    jd_levels = find_languages(description)
    required = {}
    for item in result.get('languages_required') or []:
        if not isinstance(item, dict):
            continue
        lang = normalize_language(item.get('language', ''))
        if not lang:
            continue
        if len((description or '').strip()) >= 200 and not language_asked(description, lang):
            continue  # Gemini listed a language the text only mentions, never asks for
        kind = 'mandatory' if str(item.get('level', '')).lower().startswith('mand') else 'nice-to-have'
        need = jd_levels.get(lang) or parse_level(str(item.get('min_level', ''))) or DEFAULT_REQUIRED_LEVEL
        if lang not in required or kind == 'mandatory':
            required[lang] = (kind, need)
    jd_lang = detect_text_language(description)
    if jd_lang and jd_lang not in required:
        required[jd_lang] = ('inferred', DEFAULT_REQUIRED_LEVEL)

    languages = []
    for lang, (kind, need) in required.items():
        has_lang = lang in have
        lvl = have.get(lang)
        if not has_lang:
            met, reason = False, 'missing'
        elif lvl is not None and lvl < need:
            met, reason = False, 'level'
        else:
            met, reason = True, ''  # level not stated counts as met
        languages.append({'language': lang, 'level': kind, 'need': LEVEL_NAMES[need],
                          'have': LEVEL_NAMES.get(lvl) if has_lang else None,
                          'met': met, 'reason': reason})
    result['languages'] = languages
    result['languages_resume'] = sorted(have)
    result['language_source'] = source

    blocking = [l for l in languages if l['level'] == 'mandatory' and not l['met']]
    flagged = [l for l in languages if l['level'] == 'inferred' and not l['met']]
    result['language_status'] = ('not_met' if blocking else 'likely_not_met' if flagged
                                 else 'met' if languages else 'none')

    result['language_capped'] = False
    if not blocking:
        return
    names = {l['language'].lower() for l in blocking}
    result['matched'] = [m for m in result.get('matched', []) if str(m.get('skill', '')).lower() not in names]
    listed = {str(m.get('skill', '')).lower() for m in result.get('missing', []) + result.get('partial', [])}
    for l in blocking:
        if l['language'].lower() in listed:
            continue
        if l['reason'] == 'missing':
            result.setdefault('missing', []).append(
                {'skill': l['language'], 'required': 'mandatory language, not on resume'})
        else:
            result.setdefault('partial', []).append(
                {'skill': l['language'], 'note': f"needs {l['need']}, you have {l['have']}"})
    try:
        score = int(result.get('score', 0))
    except (TypeError, ValueError):
        score = 0
    if score > LANGUAGE_CAP_SCORE:
        result['score'] = LANGUAGE_CAP_SCORE
        result['verdict'] = _verdict_for(LANGUAGE_CAP_SCORE)
        result['language_capped'] = True


# ── Translate a result (language switch in the extension) ────────────────────
# Switching language must not re-score: a second Gemini run gives another score,
# other skills and another language level. Only the free-text values are
# translated; score, verdict, skill names and language data are kept as they are.

_TEXT_FIELDS = {'matched': 'evidence', 'missing': 'required', 'partial': 'note', 'extra': ('evidence', 'note')}
_TOP_TEXT = ('recommendation', 'company_blurb', 'role_blurb', 'language')


def _text_slots(result: dict) -> list:
    """(container, key) pairs of every free-text value in a result."""
    slots = [(result, k) for k in _TOP_TEXT if isinstance(result.get(k), str) and result[k].strip()]
    for lst, keys in _TEXT_FIELDS.items():
        for item in result.get(lst) or []:
            if not isinstance(item, dict):
                continue
            for k in (keys if isinstance(keys, tuple) else (keys,)):
                if isinstance(item.get(k), str) and item[k].strip():
                    slots.append((item, k))
    return slots


def translate_result(result: dict, output_lang: str = 'en', api_key: str = '') -> dict:
    """Same result with its free-text values written in output_lang ('en' or 'fr')."""
    out = json.loads(json.dumps(result))  # deep copy
    slots = _text_slots(out)
    if not slots:
        return out
    target = 'French' if output_lang == 'fr' else 'English'
    texts = {str(i): c[k] for i, (c, k) in enumerate(slots)}
    prompt = (f"Translate every value of this JSON object into {target}. Keep the keys. Keep technology, "
              "product and company names as they are. Short, natural wording, same meaning. A value already "
              f"in {target} stays as it is. Reply ONLY with the JSON object, no markdown." + chr(10) * 2
              + json.dumps(texts, ensure_ascii=False))
    raw = _call_gemini(prompt, api_key=api_key, temperature=0, attempts=1)  # a switch must not hang
    done = json.loads(_extract_json(raw, kind='object'))
    for i, (c, k) in enumerate(slots):
        v = done.get(str(i))
        if isinstance(v, str) and v.strip():
            c[k] = v
    return out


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
