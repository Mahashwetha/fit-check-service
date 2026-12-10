// Fit-Check: job description extraction.
// Pure DOM code, no chrome.* APIs, so it can be pasted into any page to test.
// Exposes globalThis.FitCheckExtract = { pageInfo(), extract() }.
(() => {
  if (globalThis.FitCheckExtract) return;

  const MAX_CHARS = 12000;
  const clean = (s) => (s || '').replace(/[ \t ]+/g, ' ').replace(/\s*\n\s*/g, '\n').trim();
  const textOf = (el) => (el ? clean(el.innerText || el.textContent || '') : '');

  function first(selectors, root = document) {
    for (const sel of selectors) {
      let el = null;
      try { el = root.querySelector(sel); } catch (e) { /* bad selector */ }
      if (el && textOf(el)) return el;
    }
    return null;
  }

  function firstText(selectors) {
    return textOf(first(selectors));
  }

  // Text of every element matching any selector, skipping nested duplicates.
  function joinAll(selectors) {
    const seen = [];
    for (const sel of selectors) {
      let els = [];
      try { els = [...document.querySelectorAll(sel)]; } catch (e) { /* bad selector */ }
      for (const el of els) {
        if (seen.some((s) => s.contains(el) || el.contains(s))) continue;
        seen.push(el);
      }
    }
    return seen.map(textOf).filter(Boolean).join('\n\n');
  }

  // Container that follows a heading such as "About the job" (survives class renames).
  function byHeading(re) {
    const heads = document.querySelectorAll('h1, h2, h3, strong, span');
    for (const h of heads) {
      if (!re.test(textOf(h))) continue;
      let el = h.parentElement;
      for (let i = 0; el && i < 6; i++, el = el.parentElement) {
        const len = textOf(el).length;
        if (len > 300 && len < 40000) return el;
      }
    }
    return null;
  }

  function htmlToText(html) {
    // DOMParser does not run scripts or load images, unlike innerHTML on a live node
    const doc = new DOMParser().parseFromString(String(html || ''), 'text/html');
    return textOf(doc.body);
  }

  // mustMatch: only a JobPosting whose url contains this id (single-page apps can keep an old one)
  function ldJob(mustMatch) {
    for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
      let data;
      try { data = JSON.parse(s.textContent); } catch (e) { continue; }
      const items = Array.isArray(data) ? data : data && data['@graph'] ? data['@graph'] : [data];
      for (const it of items) {
        const t = it && it['@type'];
        if (t === 'JobPosting' || (Array.isArray(t) && t.includes('JobPosting'))) {
          if (mustMatch && !String(it.url || '').includes(mustMatch)) continue;
          const org = it.hiringOrganization;
          return {
            text: htmlToText(it.description),
            title: clean(it.title || it.name || ''),
            company: clean(typeof org === 'string' ? org : (org && org.name) || ''),
          };
        }
      }
    }
    return null;
  }

  function slugToName(slug) {
    return decodeURIComponent(slug || '').replace(/[-_]+/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase()).trim();
  }

  const loc = () => new URL(location.href);
  const pathPart = (i) => loc().pathname.split('/').filter(Boolean)[i] || '';
  const cleanUrl = () => { const u = loc(); u.hash = ''; return u.toString(); };
  const originPath = () => { const u = loc(); return u.origin + u.pathname.replace(/\/$/, ''); };

  // ── Site rules ──────────────────────────────────────────────────────────────
  // jobId(): returns an id when the current URL shows one job, '' otherwise.
  const SITES = [
    {
      id: 'linkedin',
      host: /(^|\.)linkedin\.com$/,
      jobId() {
        const u = loc();
        const m = u.pathname.match(/\/jobs\/view\/(?:[^/]*?-)?(\d{6,})/);
        if (m) return m[1];
        if (/^\/jobs\//.test(u.pathname)) return u.searchParams.get('currentJobId') || '';
        return '';
      },
      key: (id) => 'linkedin:' + id,
      url: (id) => `https://www.linkedin.com/jobs/view/${id}/`,
      desc: [
        '.jobs-description__content .jobs-box__html-content',
        '.jobs-description-content__text',
        '.jobs-description__content',
        '#job-details',
        '.jobs-box__html-content',
        '.show-more-less-html__markup',
        '.description__text',
      ],
      // class names change often; the section heading is steadier (English and French UI)
      descFallback: () => textOf(byHeading(/^(about the job|à propos de l[’']offre d[’']emploi|à propos du poste)$/i)),
      title: [
        '.job-details-jobs-unified-top-card__job-title h1',
        '.job-details-jobs-unified-top-card__job-title',
        '.jobs-unified-top-card__job-title',
        '.top-card-layout__title',
        '.jobs-details h1',
        'h1.t-24',
      ],
      company: [
        '.job-details-jobs-unified-top-card__company-name a',
        '.job-details-jobs-unified-top-card__company-name',
        '.jobs-unified-top-card__company-name',
        '.topcard__org-name-link',
      ],
      // 2026-12 search layout (/jobs/search-results/): hashed class names and no h1. The open job's title is
      // the link to its /jobs/view/<id> page, the company a link labelled "Company, NEXTON."
      titleFallback() {
        const id = this.jobId();
        return id ? textOf(document.querySelector(`main a[href*="/jobs/view/${id}"]`)) : '';
      },
      companyFallback() {
        const a = document.querySelector('main a[aria-label^="Company, "], main a[aria-label^="Entreprise, "]');
        const m = a && a.getAttribute('aria-label').match(/^(?:Company|Entreprise),\s*(.+?)\.?$/);
        return m ? m[1] : '';
      },
      // While the open job's panel loads, the page text is the results list: never send it (every job
      // then got the same made-up result). No description yet = wait for it.
      noPageText: true,
      noLd: true, // LinkedIn pages carry no reliable JobPosting ld+json for the open panel
      // the top card of the open job ("Paris · 2 days ago · Over 100 applicants")
      topCard: [
        '.job-details-jobs-unified-top-card__tertiary-description-container',
        '.job-details-jobs-unified-top-card__primary-description-container',
        '.job-details-jobs-unified-top-card__container--two-pane',
        '.jobs-unified-top-card',
        '.top-card-layout',
      ],
    },
    {
      id: 'wttj',
      host: /(^|\.)welcometothejungle\.com$/,
      jobId() {
        const m = loc().pathname.match(/\/companies(?:-v\d+)?\/([^/]+)\/jobs\/([^/?#]+)/);
        return m ? m[1] + '/' + m[2] : '';
      },
      key: (id) => 'wttj:' + id,
      desc: [],
      descJoin: [ // older layout
        '[data-testid="job-section-description"]',
        '[data-testid="job-section-experience"]',
        '[data-testid="job-section-process"]',
      ],
      // 2026 layout has no test ids on the description: find it by its section heading
      descFallback: () => textOf(byHeading(
        /^(vos missions au quotidien|descriptif du poste|le poste|job description|the job|your daily missions|your missions)$/i)),
      title: ['[data-testid="job-header"] h1', '[data-testid="job-metadata-block"] h2', 'main h1'],
      titleClean: (t) => t.split('\n')[0],
      company: [],
      companyFallback: () => slugToName((loc().pathname.match(/\/companies(?:-v\d+)?\/([^/]+)/) || [])[1]),
    },
    {
      id: 'indeed',
      host: /(^|\.)indeed\.[a-z.]+$/,
      jobId() {
        const u = loc();
        return u.searchParams.get('vjk') || u.searchParams.get('jk') || '';
      },
      key: (id) => 'indeed:' + id,
      url: (id) => `${loc().origin}/viewjob?jk=${id}`,
      desc: ['#jobDescriptionText', '.jobsearch-JobComponent-description', '[data-testid="jobDescriptionText"]'],
      title: [
        '[data-testid="jobsearch-JobInfoHeader-title"]',
        'h1.jobsearch-JobInfoHeader-title',
        '.jobsearch-JobInfoHeader-title',
        'h2.jobsearch-JobInfoHeader-title',
      ],
      titleClean: (t) => t.replace(/\s*-\s*job post\s*$/i, '').replace(/\n.*/s, ''),
      company: [
        '[data-testid="inlineHeader-companyName"]',
        '[data-company-name="true"]',
        '.jobsearch-CompanyInfoContainer a',
      ],
      noLd: true, // search page keeps the first job's ld+json while the side pane changes
    },
    {
      id: 'greenhouse',
      host: /(^|\.)greenhouse\.io$/,
      jobId() {
        const m = loc().pathname.match(/\/jobs\/(\d+)/);
        return m ? m[1] : (loc().searchParams.get('gh_jid') || '');
      },
      key: (id) => 'greenhouse:' + id,
      desc: ['.job__description', '#content', '.job-post-content', '#app_body'],
      title: ['.job__title h1', 'h1.app-title', '.app-title', '.job__title', 'h1'],
      titleClean: (t) => t.replace(/\n.*/s, ''),
      company: ['.company-name'],
      companyClean: (c) => c.replace(/^at\s+/i, ''),
      companyFallback: () => slugToName(pathPart(0) === 'embed' ? loc().searchParams.get('for') : pathPart(0)),
    },
    {
      id: 'lever',
      host: /(^|\.)lever\.co$/,
      jobId() {
        const m = loc().pathname.match(/^\/[^/]+\/([0-9a-f-]{36})/);
        return m ? m[1] : '';
      },
      key: (id) => 'lever:' + id,
      desc: [],
      descJoin: [
        '[data-qa="job-description"]',
        '.posting-page .section.page-centered',
        '[data-qa="closing-description"]',
      ],
      title: ['.posting-headline h2', '.posting-header h2', 'h2'],
      company: [],
      companyFallback: () => slugToName(pathPart(0)),
    },
    {
      id: 'ashby',
      host: /(^|\.)ashbyhq\.com$/,
      jobId() {
        const m = loc().pathname.match(/^\/[^/]+\/([0-9a-f-]{36})/);
        return m ? m[1] : '';
      },
      key: (id) => 'ashby:' + id,
      desc: ['.ashby-job-posting-right-pane [class*="descriptionText"]', '[class*="_descriptionText"]', '.ashby-job-posting-right-pane', '#overview'],
      title: ['h1.ashby-job-posting-heading', '.ashby-job-posting-heading', 'h1'],
      company: [],
      companyFallback: () => slugToName(pathPart(0)),
    },
    {
      id: 'workable',
      host: /(^|\.)workable\.com$/,
      jobId() {
        const m = loc().pathname.match(/\/j\/([A-Za-z0-9]+)/);
        return m ? m[1] : '';
      },
      key: (id) => 'workable:' + id,
      desc: [],
      descJoin: ['[data-ui="job-description"]', '[data-ui="job-requirements"]', '[data-ui="job-benefits"]'],
      title: ['[data-ui="job-title"]', 'h1'],
      company: [],
      companyFallback: () => slugToName(pathPart(0)),
    },
    {
      id: 'smartrecruiters',
      host: /(^|\.)smartrecruiters\.com$/,
      jobId() {
        const m = loc().pathname.match(/^\/[^/]+\/(\d{6,}[^/]*)/);
        return m ? m[1] : '';
      },
      key: (id) => 'smartrecruiters:' + id,
      desc: ['.job-sections', '[itemprop="description"]', '.job-description', '#st-jobDescription'],
      title: ['h1.job-title', '[itemprop="title"]'],
      company: ['[itemprop="hiringOrganization"] [itemprop="name"]'],
      companyFallback: () => slugToName(pathPart(0)),
    },
    {
      id: 'apec',
      host: /(^|\.)apec\.fr$/,
      jobId() {
        const m = loc().pathname.match(/\/detail-offre\/(\d+[A-Za-z]?)/);
        return m ? m[1] : '';
      },
      key: (id) => 'apec:' + id,
      url: (id) => `https://www.apec.fr/candidat/recherche-emploi.html/emploi/detail-offre/${id}`,
      // "Descriptif du poste", "Profil recherché" and the company section
      desc: ['apec-poste-informations', '.rod-detail-description'],
      descFallback: () => textOf(byHeading(/^(descriptif du poste)$/i)),
      title: ['apec-offre-detail h1', '.container-details-offer h1', 'main h1'],
      company: [],
      noLd: true, // the app can keep the previous offer's ld+json: read it only when its url is this offer
      companyFallback() {
        const ld = ldJob(this.jobId());
        return ld ? ld.company : '';
      },
    },
  ];

  function site() {
    const host = location.hostname;
    return SITES.find((s) => s.host.test(host)) || null;
  }

  // Cheap: no text extraction. Used every second to notice SPA navigation.
  function pageInfo() {
    const s = site();
    const id = s ? s.jobId() : '';
    if (s && id) {
      return { site: s.id, known: true, isJobPage: true, key: s.key(id), url: s.url ? s.url(id) : cleanUrl() };
    }
    return { site: s ? s.id : 'generic', known: !!s, isJobPage: false, key: 'page:' + originPath(), url: cleanUrl() };
  }

  function genericMainText() {
    const el = first(['main', '[role="main"]', 'article', '#content', 'body']);
    return textOf(el);
  }

  function parseTitleMeta() {
    const og = document.querySelector('meta[property="og:title"]');
    const t = (og && og.content) || document.title || '';
    const m = t.match(/^(.+?)\s+at\s+(.+?)(?:\s*[|\-–]|$)/);
    return m ? { title: m[1].trim(), company: m[2].trim() } : { title: '', company: '' };
  }

  // "Over 100 applicants" -> {count: 101, text}; "Be among the first 25 applicants" -> {count: 24, text}.
  // English and French LinkedIn wording. Returns null when the page shows no count.
  function parseApplicants(text) {
    const t = (text || '').replace(/\s+/g, ' ');
    const num = (x) => parseInt(String(x).replace(/[^\d]/g, ''), 10);
    let m = t.match(/\b(?:over|more than|plus de)\s+(\d[\d,. \u202f]*)\s+(?:applicants|candidats|people clicked apply|personnes ont cliqu)/i);
    if (m) return { count: num(m[1]) + 1, text: m[0].replace(/\s+$/, '') };
    m = t.match(/\b(?:be among the first|soyez parmi les)\s+(\d+)\s+(?:applicants|premiers candidats|candidats)/i);
    if (m) return { count: num(m[1]) - 1, text: m[0] };
    m = t.match(/\b(\d[\d,. \u202f]*)\s+(?:applicants|candidats|people clicked apply|personnes ont cliqu\w*)/i);
    if (m && num(m[1]) >= 0) return { count: num(m[1]), text: m[0] };
    return null;
  }

  // The open job's top card: known classes, else the few parents of the title (not the job list).
  function applicantsFor(s) {
    if (!s || !s.topCard) return null;
    for (const sel of s.topCard) {
      let el = null;
      try { el = document.querySelector(sel); } catch (e) { /* bad selector */ }
      const a = el && parseApplicants(textOf(el));
      if (a) return a;
    }
    let el = first(s.title || []);
    for (let i = 0; el && i < 5; i++, el = el.parentElement) {
      const txt = textOf(el);
      if (txt.length > 4000) break;
      const a = parseApplicants(txt);
      if (a) return a;
    }
    return null;
  }

  function extract() {
    const info = pageInfo();
    const s = site();
    let text = '';
    let title = '';
    let company = '';
    let source = '';

    if (s && info.isJobPage) {
      text = firstText(s.desc || []);
      if (!text && s.descJoin) text = joinAll(s.descJoin);
      if (!text && s.descFallback) text = s.descFallback();
      if (text) source = s.id;
      title = firstText(s.title || []);
      if (title && s.titleClean) title = s.titleClean(title);
      company = firstText(s.company || []);
      if (company && s.companyClean) company = s.companyClean(company);
    }

    // A site-specific match is trusted even when short; whole-page text (which
    // includes navigation and footers) is only a last resort.
    const TRUST = 100; // same minimum the service uses
    const ld = s && s.noLd ? null : ldJob();
    if (ld) {
      if (text.length < TRUST && ld.text.length > text.length) { text = ld.text; source = 'ld+json'; }
      if (!title) title = ld.title;
      if (!company) company = ld.company;
    }
    if (text.length < TRUST && !(s && info.isJobPage && s.noPageText)) {
      const main = genericMainText();
      if (main.length > text.length) { text = main; source = 'page text'; }
    }
    if (!title && s && info.isJobPage && s.titleFallback) title = s.titleFallback() || '';
    if (!company && s && s.companyFallback) company = s.companyFallback() || '';
    if (!title || !company) {
      const meta = parseTitleMeta();
      title = title || meta.title;
      company = company || meta.company;
    }
    if (!title) title = firstText(['h1']);

    return {
      ...info,
      title: clean(title).slice(0, 200),
      company: clean(company).slice(0, 120),
      text: text.slice(0, MAX_CHARS),
      source,
      applicants: s && info.isJobPage ? applicantsFor(s) : null,
    };
  }

  globalThis.FitCheckExtract = { pageInfo, extract, parseApplicants };
})();
