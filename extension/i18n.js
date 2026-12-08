// Fit-Check interface text in English and French, plus posting-language detection.
// Shared by the content script, the popup and the options page (no browser APIs needed).
// The user setting uiLang is 'auto' (default), 'en' or 'fr':
//   auto on a job page = the language the posting is written in; elsewhere = the browser language.
(() => {
  const STR = {
    en: {
      checking: 'Checking fit...',
      warming: 'Fit-check server warming up (about 40s)...',
      retrying: 'Gemini busy, retrying in a few seconds...',
      translating: 'Translating...',
      relang: 'Switching language...',
      v_Strong: 'Strong', v_Good: 'Good', v_Moderate: 'Moderate', v_Weak: 'Weak', v_Fit: 'Fit',
      no_jd_tag: ' (no JD)',
      this_job: 'This job',
      score: 'Score',
      matched: 'Matched', partial: 'Partial', missing: 'Missing', extra: 'On your resume, not asked for',
      company: 'Company', role: 'Role', languages: 'Languages',
      recheck: 'Re-check', try_again: 'Try again', open_options: 'Open options', options: 'Options',
      check_anyway: 'Check anyway', hide: 'Hide for this job',
      switch_lang: 'Français', switch_lang_title: 'Show this result in French',
      cached: 'Cached result, no quota used.',
      untranslated: 'Gemini is busy, so the text is not translated yet. Switch language again in a minute.',
      free_left: '{n} free checks left today.',
      skipped: '{text}. Fit check skipped: it runs automatically only on jobs with {max} applicants or fewer (change this in options).',
      many_applicants: 'Many applicants',
      e_no_resume: 'Set your resume in options',
      e_quota: 'Free daily limit reached',
      e_busy: 'Gemini busy, try again in a minute',
      e_no_jd: 'No job description found',
      e_offline: 'Service unreachable',
      e_server: 'Fit check failed',
      m_no_resume: 'No resume set. Upload your resume in the extension options to see your fit on job pages.',
      m_quota: 'You have used your {n} free checks today. Add your own free Gemini API key in the extension options (aistudio.google.com/apikey) to keep checking. Cached results still show.',
      m_quota_server: 'Free daily limit reached. Add your own Gemini API key in the extension options to keep checking today.',
      m_busy: 'Gemini is busy right now (too many requests in a short time). Try again in a minute.',
      m_no_jd: 'No job description found on this page. Open the job posting itself and try again.',
      m_offline: 'Could not reach the fit-check service. Check your connection and try again.',
      m_reloaded: 'The extension was updated or reloaded. Refresh this page.',
      // languages section
      tag_needs: 'Needs {langs}', tag_needs_title: 'Mandatory language you do not have',
      tag_low: '{langs} level low', tag_low_title: 'Mandatory language, your level is below what the job needs',
      tag_maybe_title: 'The posting is written in this language',
      k_mandatory: 'mandatory', 'k_nice-to-have': 'nice-to-have', k_inferred: 'posting is written in it',
      needs: 'needs {level}, ', not_in: 'not in your {src}', no_level: 'in your {src}, level not stated', you_have: 'you have {level}',
      src_settings: 'languages setting', src_resume: 'resume',
      capped: 'Score capped at Moderate: a mandatory language is missing or below the needed level.',
      set_levels: 'Not fluent? Set your real levels under "Your languages" in options.',
      language_line: 'Language: {text}',
      lvl_basic: 'basic', lvl_intermediate: 'intermediate', lvl_fluent: 'fluent', lvl_native: 'native',
      // popup
      p_options: 'Options',
      p_setup: 'No resume set yet. <a href="#" id="setupLink">Upload it in Options</a>.',
      p_check: 'Check fit on this page',
      p_this_page: 'This page', p_last: 'Last checked job', p_none: 'No checks yet. Open a job posting or click Check.',
      p_warming: 'Server warming up (about 40s on the free tier)...',
      p_skipped: '{text}. Not checked automatically (limit {max} in options). Click Check fit to check it anyway.',
      p_cached: 'Cached. ', p_free_left: ' · {n} free checks left today',
      p_cant_read: 'This page cannot be read by extensions (browser or store page).',
      p_started: 'Checking. The result also appears in the badge on the page.',
      p_not_started: 'Could not start the check. Reload the page and try again.',
      p_lang_why: 'posting language', p_lang_needs: ', needs {level}', p_lang_you: ', you: {level}', p_lang_none: ', you: none',
      p_capped: ' Score capped at Moderate.',
      // options
      o_title: 'Auto Fit-Check options',
      o_lead: 'See how well you fit a job as soon as you open the posting.',
      o_resume: 'Resume',
      o_resume_none: 'No resume saved.',
      o_resume_saved: 'Saved: {name} ({kb} KB, {date})',
      o_resume_hint: 'PDF or DOCX, up to 5 MB. Stored only in this browser and sent to the fit-check service with each check, like the web app does.',
      o_checking: 'Checking',
      o_lang: 'Language',
      o_lang_auto: 'Auto (French for French job postings, English otherwise)',
      o_lang_en: 'English', o_lang_fr: 'Français',
      o_lang_hint: 'Language of the badge, this page and the fit results. You can also switch it from the badge on any job.',
      o_auto: 'Check automatically when I open a job posting',
      o_auto_hint: 'Works on popular job boards and applicant tracking systems. On any other page use the toolbar button and click "Check fit". Results are cached per job, so revisiting a job uses no quota.',
      o_max: 'Skip LinkedIn jobs with more than this many applicants',
      o_max_hint: 'When a LinkedIn posting shows more applicants (for example "Over 100 applicants"), the badge shows that count instead of checking, which saves your free checks. Click "Check anyway" on the badge to check it. 0 or empty means no limit.',
      o_mylang: 'Your languages (optional)',
      o_mylang_ph: 'e.g. English: native, French: B1',
      o_mylang_hint: 'Your real level, in your own words: A1-C2, basic, intermediate, fluent, native. When filled in, it is used instead of what the resume says, so a job that needs fluent French is flagged if you put French: B1.',
      o_key: 'Gemini API key (optional)',
      o_key_ph: 'Leave empty to use the free daily checks',
      o_key_hint: 'Without a key you get 3 free checks a day on the shared service. With your own free key there is no daily cap: get one in a minute at <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">aistudio.google.com/apikey</a>. The key stays in this browser and is sent only with your checks.',
      o_url: 'Service URL',
      o_url_hint: 'Change only if you run your own copy (for example http://localhost:8010).',
      o_save: 'Save', o_test: 'Test connection', o_clear: 'Clear cached results',
      s_saved: 'Saved.', s_resume_saved: 'Resume saved.', s_bad_type: 'Use a PDF or DOCX file.', s_too_big: 'That file is over 5 MB.',
      s_bad_max: 'Applicant limit must be a whole number (0 for no limit).', s_bad_url: 'Service URL must start with http:// or https://',
      s_contacting: 'Contacting the service (a sleeping free instance takes up to a minute)...',
      s_conn_free: 'Connected. Without your own key you get 3 free checks a day.',
      s_conn_key: 'Connected. The service has its own Gemini key.',
      s_conn_nokey: 'Connected. The service has no Gemini key, so add your own above.',
      s_conn_fail: 'Could not reach the service: {err}',
      s_cleared: 'Cached results cleared.',
    },
    fr: {
      checking: 'Analyse en cours...',
      warming: 'Le serveur démarre (environ 40 s)...',
      retrying: 'Gemini est occupé, nouvel essai dans quelques secondes...',
      translating: 'Traduction en cours...',
      relang: 'Changement de langue...',
      v_Strong: 'Excellent', v_Good: 'Bon', v_Moderate: 'Moyen', v_Weak: 'Faible', v_Fit: 'Adéquation',
      no_jd_tag: ' (sans offre)',
      this_job: 'Cette offre',
      score: 'Score',
      matched: 'Compétences présentes', partial: 'Partiellement', missing: 'Manquantes', extra: 'Sur votre CV, non demandé',
      company: 'Entreprise', role: 'Poste', languages: 'Langues',
      recheck: 'Relancer', try_again: 'Réessayer', open_options: 'Ouvrir les options', options: 'Options',
      check_anyway: 'Analyser quand même', hide: 'Masquer pour cette offre',
      switch_lang: 'English', switch_lang_title: 'Afficher ce résultat en anglais',
      cached: 'Résultat en cache, aucun quota utilisé.',
      untranslated: 'Gemini est occupé : le texte n’est pas encore traduit. Changez de langue à nouveau dans une minute.',
      free_left: 'Encore {n} analyses gratuites aujourd\'hui.',
      skipped: '{text}. Analyse non lancée : elle se fait automatiquement seulement pour les offres avec {max} candidats ou moins (modifiable dans les options).',
      many_applicants: 'Beaucoup de candidats',
      e_no_resume: 'Ajoutez votre CV dans les options',
      e_quota: 'Limite gratuite du jour atteinte',
      e_busy: 'Gemini occupé, réessayez dans une minute',
      e_no_jd: 'Aucune offre trouvée',
      e_offline: 'Service injoignable',
      e_server: 'Échec de l\'analyse',
      m_no_resume: 'Aucun CV. Ajoutez votre CV dans les options de l\'extension pour voir votre adéquation sur les offres.',
      m_quota: 'Vous avez utilisé vos {n} analyses gratuites du jour. Ajoutez votre propre clé API Gemini gratuite dans les options (aistudio.google.com/apikey) pour continuer. Les résultats en cache restent visibles.',
      m_quota_server: 'Limite gratuite du jour atteinte. Ajoutez votre propre clé API Gemini dans les options pour continuer aujourd\'hui.',
      m_busy: 'Gemini est occupé (trop de demandes en peu de temps). Réessayez dans une minute.',
      m_no_jd: 'Aucune description de poste trouvée sur cette page. Ouvrez l\'offre elle-même et réessayez.',
      m_offline: 'Impossible de joindre le service Auto Fit-Check. Vérifiez votre connexion et réessayez.',
      m_reloaded: 'L\'extension a été mise à jour ou rechargée. Actualisez cette page.',
      tag_needs: '{langs} requis', tag_needs_title: 'Langue obligatoire que vous n\'avez pas',
      tag_low: 'Niveau de {langs} insuffisant', tag_low_title: 'Langue obligatoire, votre niveau est en dessous de celui demandé',
      tag_maybe_title: 'L\'offre est rédigée dans cette langue',
      k_mandatory: 'obligatoire', 'k_nice-to-have': 'souhaitée', k_inferred: 'langue de l\'offre',
      needs: 'niveau {level} demandé, ', not_in: 'absente de votre {src}', no_level: 'dans votre {src}, niveau non précisé', you_have: 'votre niveau : {level}',
      src_settings: 'réglage de langues', src_resume: 'CV',
      capped: 'Score plafonné à Moyen : une langue obligatoire manque ou votre niveau est insuffisant.',
      set_levels: 'Pas courant ? Indiquez vos vrais niveaux dans « Vos langues » dans les options.',
      language_line: 'Langue : {text}',
      lvl_basic: 'débutant', lvl_intermediate: 'intermédiaire', lvl_fluent: 'courant', lvl_native: 'natif',
      p_options: 'Options',
      p_setup: 'Aucun CV pour l\'instant. <a href="#" id="setupLink">Ajoutez-le dans les options</a>.',
      p_check: 'Analyser cette page',
      p_this_page: 'Cette page', p_last: 'Dernière offre analysée', p_none: 'Aucune analyse. Ouvrez une offre ou cliquez sur Analyser.',
      p_warming: 'Le serveur démarre (environ 40 s sur l\'offre gratuite)...',
      p_skipped: '{text}. Pas d\'analyse automatique (limite {max} dans les options). Cliquez sur Analyser pour la lancer quand même.',
      p_cached: 'En cache. ', p_free_left: ' · encore {n} analyses gratuites aujourd\'hui',
      p_cant_read: 'Les extensions ne peuvent pas lire cette page (page du navigateur ou de la boutique).',
      p_started: 'Analyse lancée. Le résultat apparaît aussi dans le badge sur la page.',
      p_not_started: 'Impossible de lancer l\'analyse. Actualisez la page et réessayez.',
      p_lang_why: 'langue de l\'offre', p_lang_needs: ', niveau {level} demandé', p_lang_you: ', vous : {level}', p_lang_none: ', vous : aucun',
      p_capped: ' Score plafonné à Moyen.',
      o_title: 'Options d’Auto Fit-Check',
      o_lead: 'Voyez si votre profil correspond à une offre dès que vous l\'ouvrez.',
      o_resume: 'CV',
      o_resume_none: 'Aucun CV enregistré.',
      o_resume_saved: 'Enregistré : {name} ({kb} Ko, {date})',
      o_resume_hint: 'PDF ou DOCX, 5 Mo maximum. Enregistré uniquement dans ce navigateur et envoyé au service Auto Fit-Check à chaque analyse, comme sur l\'application web.',
      o_checking: 'Analyse',
      o_lang: 'Langue',
      o_lang_auto: 'Auto (français pour les offres en français, anglais sinon)',
      o_lang_en: 'English', o_lang_fr: 'Français',
      o_lang_hint: 'Langue du badge, de cette page et des résultats. Vous pouvez aussi la changer depuis le badge sur n\'importe quelle offre.',
      o_auto: 'Analyser automatiquement quand j\'ouvre une offre',
      o_auto_hint: 'Fonctionne sur les principaux sites d\'emploi et logiciels de recrutement. Sur les autres pages, cliquez sur l\'icône de l\'extension puis « Analyser cette page ». Les résultats sont gardés en cache par offre : revoir une offre ne consomme rien.',
      o_max: 'Ignorer les offres LinkedIn avec plus de candidats que',
      o_max_hint: 'Quand une offre LinkedIn affiche plus de candidats (par exemple « Plus de 100 candidats »), le badge affiche ce nombre au lieu d\'analyser, ce qui économise vos analyses gratuites. Cliquez sur « Analyser quand même » dans le badge pour la lancer. 0 ou vide : pas de limite.',
      o_mylang: 'Vos langues (facultatif)',
      o_mylang_ph: 'ex. English: native, French: B1',
      o_mylang_hint: 'Votre vrai niveau, avec vos mots : A1-C2, débutant, intermédiaire, courant, natif. S\'il est rempli, il remplace ce que dit le CV : une offre qui demande un français courant est signalée si vous indiquez French: B1.',
      o_key: 'Clé API Gemini (facultatif)',
      o_key_ph: 'Laissez vide pour utiliser les analyses gratuites',
      o_key_hint: 'Sans clé, vous avez 3 analyses gratuites par jour sur le service partagé. Avec votre propre clé gratuite, il n\'y a pas de limite : créez-la en une minute sur <a href="https://aistudio.google.com/apikey" target="_blank" rel="noopener">aistudio.google.com/apikey</a>. La clé reste dans ce navigateur et n\'est envoyée qu\'avec vos analyses.',
      o_url: 'URL du service',
      o_url_hint: 'À changer seulement si vous hébergez votre propre copie (par exemple http://localhost:8010).',
      o_save: 'Enregistrer', o_test: 'Tester la connexion', o_clear: 'Vider le cache',
      s_saved: 'Enregistré.', s_resume_saved: 'CV enregistré.', s_bad_type: 'Utilisez un fichier PDF ou DOCX.', s_too_big: 'Ce fichier dépasse 5 Mo.',
      s_bad_max: 'La limite de candidats doit être un nombre entier (0 = pas de limite).', s_bad_url: 'L\'URL du service doit commencer par http:// ou https://',
      s_contacting: 'Connexion au service (un serveur gratuit en veille met jusqu\'à une minute)...',
      s_conn_free: 'Connecté. Sans votre propre clé, vous avez 3 analyses gratuites par jour.',
      s_conn_key: 'Connecté. Le service a sa propre clé Gemini.',
      s_conn_nokey: 'Connecté. Le service n\'a pas de clé Gemini : ajoutez la vôtre ci-dessus.',
      s_conn_fail: 'Impossible de joindre le service : {err}',
      s_cleared: 'Cache vidé.',
    },
  };

  const LANG_NAMES_FR = {
    French: 'Français', English: 'Anglais', German: 'Allemand', Spanish: 'Espagnol', Italian: 'Italien',
    Dutch: 'Néerlandais', Portuguese: 'Portugais', Chinese: 'Chinois', Japanese: 'Japonais', Arabic: 'Arabe',
    Hindi: 'Hindi', Tamil: 'Tamoul', Polish: 'Polonais',
  };

  // Very common short words, enough to tell French from English prose (same idea as the server).
  const FR = new Set(['le', 'la', 'les', 'des', 'du', 'et', 'est', 'une', 'pour', 'dans', 'vous', 'nous', 'avec',
    'sur', 'qui', 'que', 'au', 'aux', 'en', 'votre', 'vos', 'notre', 'nos', 'sont', 'être']);
  const EN = new Set(['the', 'and', 'is', 'are', 'for', 'with', 'you', 'we', 'our', 'your', 'to', 'of', 'in',
    'on', 'will', 'be', 'that', 'this', 'as', 'an', 'or']);

  // 'fr' when the text is clearly French, 'en' when clearly English, '' when unsure
  function detect(text) {
    const words = (String(text || '').toLowerCase().match(/[a-zà-ÿ]+/g) || []).slice(0, 1500);
    if (words.length < 40) return '';
    let fr = 0, en = 0;
    for (const w of words) { if (FR.has(w)) fr++; else if (EN.has(w)) en++; }
    if (fr >= 8 && fr >= 1.5 * en) return 'fr';
    if (en >= 8 && en >= 1.5 * fr) return 'en';
    return '';
  }

  function browserLang() {
    return String((globalThis.navigator && navigator.language) || '').toLowerCase().startsWith('fr') ? 'fr' : 'en';
  }

  // setting 'en'/'fr' wins; 'auto' (or anything else) uses the given fallback language
  function resolve(setting, fallback) {
    if (setting === 'en' || setting === 'fr') return setting;
    return fallback === 'fr' ? 'fr' : 'en';
  }

  function t(lang, key, vars) {
    let s = (STR[lang] && STR[lang][key]) ?? STR.en[key] ?? key;
    if (vars) s = s.replace(/\{(\w+)\}/g, (m, k) => (vars[k] != null ? String(vars[k]) : m));
    return s;
  }

  function langName(lang, name) {
    return lang === 'fr' ? (LANG_NAMES_FR[name] || name) : name;
  }

  function level(lang, lvl) {
    return lvl ? t(lang, 'lvl_' + lvl) : lvl;
  }

  // Static pages: data-i18n -> text, data-i18n-html -> markup (our own strings only),
  // data-i18n-ph -> placeholder
  function apply(root, lang) {
    root.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(lang, el.getAttribute('data-i18n')); });
    root.querySelectorAll('[data-i18n-html]').forEach((el) => { el.innerHTML = t(lang, el.getAttribute('data-i18n-html')); });
    root.querySelectorAll('[data-i18n-ph]').forEach((el) => { el.setAttribute('placeholder', t(lang, el.getAttribute('data-i18n-ph'))); });
    if (root.documentElement) root.documentElement.lang = lang;
  }

  globalThis.FitCheckI18n = { t, detect, resolve, browserLang, langName, level, apply, STR };
})();
