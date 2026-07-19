(() => {
  'use strict';

  const root = document.querySelector('[data-screen]');
  if (!root) return;
  const screen = root.dataset.screen;
  const platform = document.body.dataset.platform || 'ios';

  const icons = {
    menu: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 7h16M4 12h16M4 17h10"/></svg>',
    back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>',
    home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m3.5 10 8.5-7 8.5 7v9a2 2 0 0 1-2 2h-13a2 2 0 0 1-2-2z"/><path d="M9 21v-7h6v7"/></svg>',
    map: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="m3 6 5-3 8 3 5-3v15l-5 3-8-3-5 3z"/><path d="M8 3v15M16 6v15"/></svg>',
    robot: '<svg viewBox="0 0 40 40" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20 6v4"/><circle cx="20" cy="4" r="2"/><rect x="7" y="10" width="26" height="22" rx="8"/><path d="M7 20H4v7h3M33 20h3v7h-3"/><circle cx="15" cy="20" r="2" fill="currentColor" stroke="none"/><circle cx="25" cy="20" r="2" fill="currentColor" stroke="none"/><path d="M15 27c3 2 7 2 10 0"/></svg>',
    focus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="8"/><path d="M12 8v4l3 2M9 2h6"/></svg>',
    profile: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c1-5 4-7 8-7s7 2 8 7"/></svg>',
    send: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="m22 2-7 20-4-9-9-4zM22 2 11 13"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12 4 4L19 6"/></svg>',
    lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="5" y="10" width="14" height="11" rx="3"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/></svg>',
    book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5a3 3 0 0 1 3-3h5v17H7a3 3 0 0 0-3 3zM20 5a3 3 0 0 0-3-3h-5v17h5a3 3 0 0 1 3 3z"/></svg>',
    flask: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3h6M10 3v6l-6 10a2 2 0 0 0 2 3h12a2 2 0 0 0 2-3L14 9V3"/><path d="M7 16h10"/></svg>',
    target: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5"/></svg>',
    pause: '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></svg>',
    play: '<svg viewBox="0 0 24 24" fill="currentColor"><path d="m7 4 13 8-13 8z"/></svg>',
    stop: '<svg viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="14" height="14" rx="2"/></svg>',
    settings: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="3"/><path d="M19 12a7 7 0 0 0-.1-1l2-1.5-2-3.4-2.4 1A8 8 0 0 0 15 6l-.3-2.6h-4L10.4 6A8 8 0 0 0 8.6 7L6.2 6.1l-2 3.4L6.2 11a7 7 0 0 0 0 2l-2 1.5 2 3.4 2.4-1A8 8 0 0 0 10 18l.4 2.6h4L15 18a8 8 0 0 0 1.6-1l2.4 1 2-3.4-2-1.5a7 7 0 0 0 0-1z"/></svg>',
    flame: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M13 2s1 5-2 7c-2-2-4-2-4-2s-3 4-2 8a7 7 0 0 0 14 0c0-5-6-8-6-13z"/><path d="M12 13s-3 2-2 5a3 3 0 0 0 5-2c0-2-3-3-3-3z"/></svg>',
    medal: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="15" r="6"/><path d="m8 10-3-8h5l2 7 2-7h5l-3 8"/><path d="m12 12 1 2 2 .3-1.5 1.5.4 2.2-1.9-1-2 1 .4-2.2L9 14.3l2-.3z"/></svg>',
    bolt: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M13 2 4 14h7l-1 8 9-12h-7z"/></svg>',
    correct: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>',
    chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>',
    calendar: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 2v6M17 2v6M3 10h18"/></svg>',
    flashlight: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M8 2h8l-1 6H9zM9 8h6l2 14H7z"/><path d="M9 13h6"/></svg>',
    camera: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h4l2-3h4l2 3h4a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2z"/><circle cx="12" cy="14" r="4"/></svg>',
    chevron: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m14 6-6 6 6 6"/></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M12 5v14M5 12h14"/></svg>',
    chat: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a8 8 0 0 1-11.6 7.1L3 21l1.9-6.4A8 8 0 1 1 21 12z"/></svg>',
    bell: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M18 9a6 6 0 1 0-12 0c0 6-2 7-2 7h16s-2-1-2-7"/><path d="M13.7 20a2 2 0 0 1-3.4 0"/></svg>',
    globe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a15 15 0 0 1 0 18 15 15 0 0 1 0-18z"/></svg>',
    shield: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l7 3v6c0 4.5-3 8.2-7 9-4-.8-7-4.5-7-9V6z"/></svg>'
  };

  const statusBar = () => `
    <div class="status-bar" data-od-id="status-bar" aria-hidden="true">
      <span class="sb-time">9:41</span>
      <span class="sb-glyphs">
        <svg viewBox="0 0 18 12" fill="currentColor"><rect x="0" y="8" width="3" height="4" rx="1"/><rect x="5" y="5" width="3" height="7" rx="1"/><rect x="10" y="2" width="3" height="10" rx="1"/><rect x="15" y="0" width="3" height="12" rx="1" opacity=".3"/></svg>
        <svg viewBox="0 0 18 12" fill="currentColor"><path d="M9 11 1.5 4a10.5 10.5 0 0 1 15 0z" opacity=".95"/></svg>
        <svg viewBox="0 0 18 12" fill="none" stroke="currentColor"><rect x=".6" y="1.6" width="14" height="8.8" rx="2.4" opacity=".4"/><rect x="2.2" y="3.2" width="9.5" height="5.6" rx="1.2" fill="currentColor" stroke="none"/><path d="M16.4 4.6v2.8" stroke-width="1.6" stroke-linecap="round" opacity=".4"/></svg>
      </span>
    </div>`;

  const robot = () => `<span class="robot" aria-hidden="true">${icons.robot}</span>`;

  const nav = (active = '', subtle = false) => `
    <nav class="bottom-nav ${subtle ? 'subtle-nav' : ''}" data-od-id="bottom-navigation" aria-label="ناوبری اصلی">
      ${navItem('home', 'خانه', icons.home, active)}
      ${navItem('roadmap', 'نقشه راه', icons.map, active)}
      ${navItem('tutor', 'AI Teacher', icons.robot, active, true)}
      ${navItem('focus', 'تمرکز', icons.focus, active)}
      ${navItem('profile', 'پروفایل', icons.profile, active)}
    </nav>`;

  function navItem(key, label, icon, active, ai = false) {
    const file = `${key}.html`;
    return `<a class="nav-item ${active === key ? 'active' : ''} ${ai ? 'ai' : ''}" href="${file}" data-od-id="nav-${key}" aria-current="${active === key ? 'page' : 'false'}">
      ${ai ? `<span class="nav-icon">${icon}</span>` : icon}<span>${label}</span>
    </a>`;
  }

  const backHeader = (title, subtitle = '') => `
    <header class="screen-header" data-od-id="screen-header">
      <div><h1 class="header-title">${title}</h1>${subtitle ? `<p class="header-subtitle">${subtitle}</p>` : ''}</div>
      <button class="icon-btn plain" type="button" data-action="back" aria-label="بازگشت">${icons.back}</button>
    </header>`;

  const templates = {
    home: () => `
      ${statusBar()}
      <main class="app-shell" data-od-id="today-home-screen">
        <header class="screen-header compact" data-od-id="home-header">
          <div class="greeting"><h1>سلام علی</h1><p>پنج‌شنبه، ۲۶ تیر · ۱۲ روز پیاپی</p></div>
          <button class="icon-btn" type="button" data-go="notifications.html" aria-label="اعلان‌ها">${icons.bell}</button>
        </header>

        <section class="card day-goal" data-od-id="daily-goal">
          <div class="day-ring" style="--p:45">
            <svg viewBox="0 0 100 100" aria-hidden="true">
              <circle class="ring-bg" cx="50" cy="50" r="46"></circle>
              <circle class="ring-fg" cx="50" cy="50" r="46"></circle>
            </svg>
            <div class="day-ring-copy"><strong>۲۷</strong><span>از ۶۰ دقیقه</span></div>
          </div>
          <div class="day-copy">
            <h2>هدف امروز</h2>
            <p>۳۳ دقیقه دیگر تا حفظ روند پیوسته</p>
            <div class="day-chips">
              <span class="day-chip">${icons.bolt}۳۴۰ XP</span>
              <span class="day-chip">${icons.flame}۱۲ روز</span>
              <span class="day-chip">${icons.medal}سطح ۴</span>
            </div>
          </div>
        </section>

        <section class="tile-grid" data-od-id="home-quick-actions">
          <button class="tile accent" type="button" data-go="focus.html" data-od-id="tile-continue">
            ${icons.focus}<span><strong>ادامهٔ مطالعه</strong><small>ریاضی — تابع ترکیبی · ۲۵ دقیقه</small></span>
          </button>
          <button class="tile" type="button" data-go="quiz.html" data-od-id="tile-quiz">
            ${icons.target}<span><strong>آزمون سریع</strong><small>۱۰ سؤال تطبیقی</small></span>
          </button>
          <button class="tile wide" type="button" data-go="tutor.html" data-od-id="tile-ask-ai">
            ${icons.chat}<span><strong>از AI Teacher بپرس</strong><small>سؤال درسی بپرس یا نقشهٔ راه بساز</small></span>
          </button>
        </section>

        <section data-od-id="today-plan-section">
          <div class="section-title"><h2>برنامهٔ امروز</h2><span>۳ جلسه · ۶۰ دقیقه</span></div>
          <div class="card plan-list">
            ${planItem('ریاضی — تابع', '۲۵ دقیقه', 'در حال انجام', true)}
            ${planItem('فیزیک — حرکت‌شناسی', '۲۰ دقیقه', 'بعدی')}
            ${planItem('شیمی — استوکیومتری', '۱۵ دقیقه', 'برنامه‌ریزی‌شده')}
          </div>
        </section>

        <section data-od-id="home-roadmaps-section">
          <div class="section-title"><h2>نقشه‌های راه</h2><button type="button" data-go="roadmap.html">همه</button></div>
          <div class="lib-list">
            ${libCard('فیزیک — فصل ۳: دینامیک', 'کتاب فیزیک ۲ · ۵ مرحله', 32, 'active')}
          </div>
        </section>
      </main>${nav('home')}`,

    roadmap: () => `
      ${statusBar()}
      <main class="app-shell" data-od-id="roadmap-library-screen">
        <header class="screen-header" data-od-id="library-header">
          <div><h1 class="header-title">نقشه‌های راه</h1><p class="header-subtitle">۶ نقشه از ۴ کتاب</p></div>
          <button class="icon-btn" type="button" data-go="tutor.html" aria-label="ساخت نقشهٔ جدید">${icons.plus}</button>
        </header>

        <button class="lib-generate" type="button" data-go="tutor.html" data-od-id="generate-roadmap">
          ${robot()}
          <span><strong>نقشهٔ راه جدید بساز</strong><small>اسم درس یا فصل کتاب را در گفتگو بگو تا مسیرش را بسازم</small></span>
          <span class="go" aria-hidden="true">${icons.plus}</span>
        </button>

        <div class="lib-filters" data-od-id="library-filters" role="tablist">
          <button class="lib-filter active" type="button" role="tab" aria-selected="true" data-filter="all">همه</button>
          <button class="lib-filter" type="button" role="tab" aria-selected="false" data-filter="active">در حال انجام</button>
          <button class="lib-filter" type="button" role="tab" aria-selected="false" data-filter="done">تکمیل‌شده</button>
        </div>

        <section class="lib-list" data-od-id="roadmap-library">
          ${libCard('فیزیک — فصل ۳: دینامیک', 'کتاب فیزیک ۲ · ۵ مرحله', 32, 'active', { today: true })}
          ${libCard('ریاضی — فصل ۲: تابع', 'کتاب ریاضی ۱ · ۶ مرحله', 60, 'active')}
          ${libCard('شیمی — فصل ۱: استوکیومتری', 'کتاب شیمی ۲ · ۴ مرحله', 15, 'active')}
          ${libCard('زیست — فصل ۵: ژنتیک', 'کتاب زیست ۱ · ۵ مرحله', 0, 'active', { fresh: true })}
          ${libCard('فیزیک — فصل ۲: حرکت‌شناسی', 'کتاب فیزیک ۲ · ۴ مرحله', 100, 'done')}
          ${libCard('ریاضی — فصل ۱: مجموعه‌ها', 'کتاب ریاضی ۱ · ۳ مرحله', 100, 'done')}
        </section>
      </main>${nav('roadmap')}`,

    'roadmap-detail': () => `
      ${statusBar()}
      <main class="app-shell" data-od-id="roadmap-detail-screen">
        ${backHeader('دینامیک', 'کتاب فیزیک ۲ — فصل ۳')}
        <section class="card goal-hero" data-od-id="roadmap-goal">
          <div class="goal-ring" style="--p:32">
            <svg viewBox="0 0 120 120" aria-hidden="true">
              <circle class="ring-bg" cx="60" cy="60" r="52"></circle>
              <circle class="ring-fg" cx="60" cy="60" r="52"></circle>
            </svg>
            <div class="goal-ring-copy"><strong>۳۲٪</strong><span>پیشرفت</span></div>
          </div>
          <div class="goal-info">
            <span class="goal-kicker">${icons.chat} ساخته‌شده در گفتگو · ۳ روز پیش</span>
            <h2>آمادگی فصل ۳ دینامیک</h2>
            <div class="goal-metrics">
              <div class="goal-metric"><strong>۲ از ۵</strong><small>مرحله</small></div>
              <div class="goal-metric"><strong>۲۴ روز</strong><small>تا آزمون</small></div>
              <div class="goal-metric"><strong>۱۸۰</strong><small>XP هدف</small></div>
            </div>
          </div>
        </section>
        <section class="card insight-card" data-od-id="ai-roadmap-insight">
          ${robot()}<div><h2>مسیرت با عملکردت به‌روز می‌شود</h2><p>AI هر روز برنامه را با نتیجهٔ تمرین‌ها تنظیم می‌کند.</p></div>
        </section>
        <div class="section-title roadmap-title"><h2>مراحل</h2><span>۵ مرحله</span></div>
        <section class="roadmap" data-od-id="personalized-roadmap">
          ${roadStep(1, 'قوانین نیوتن', 'مفاهیم پایهٔ دینامیک', 'done', { time: '۴۰ دقیقه', xp: 60 })}
          ${roadStep(2, 'تست‌های پایه', '۶ تست از ۱۰ حل شده', 'active', { progress: 60, time: '۲۵ دقیقه', xp: 40, today: true })}
          ${roadStep(3, 'آزمون هوشمند', 'سنجش تطبیقی نقاط ضعف', 'locked', { time: '۱۵ دقیقه', xp: 50 })}
          ${roadStep(4, 'مرور نقاط ضعف', 'تمرین هدفمند روی خطاها', 'locked', { time: '۳۰ دقیقه', xp: 45 })}
          ${roadStep(5, 'آزمون نهایی', 'جمع‌بندی و آمادگی کامل', 'locked', { time: '۴۵ دقیقه', xp: 80, reward: true })}
        </section>
        <div class="road-actions" data-od-id="roadmap-actions">
          <button class="primary-btn" type="button" data-go="quiz.html" data-od-id="continue-roadmap">${icons.focus} ادامهٔ مرحلهٔ فعلی</button>
          <button class="secondary-btn" type="button" data-go="tutor.html" data-od-id="refine-roadmap">${icons.chat} تغییر مسیر با AI</button>
        </div>
      </main>${nav('roadmap')}`,

    tutor: () => `
      ${statusBar()}
      <main class="app-shell" data-od-id="teacher-chat-screen">
        <header class="teacher-header" data-od-id="teacher-header">
          <div class="identity">${robot()}<div><h1 class="header-title" dir="ltr">AI Teacher</h1><span class="online">آنلاین</span></div></div>
          <span></span><button class="icon-btn plain" type="button" data-action="back" aria-label="بازگشت">${icons.back}</button>
        </header>
        <section class="chat-area" data-od-id="tutor-conversation" aria-live="polite">
          <article class="message ai" data-od-id="teacher-message-1"><p>تو در سوال‌های مربوط به تابع ترکیبی مشکل داشتی. می‌خوای اول ساده توضیح بدم یا مستقیم بریم سراغ مثال؟</p></article>
          <article class="message user" data-od-id="student-message-1"><p>اول توضیح ساده بده لطفاً</p></article>
          <article class="message ai" data-od-id="teacher-message-2"><p>حتماً. تابع ترکیبی یعنی ما یک تابع را داخل تابع دیگر قرار می‌دهیم. مثال ساده بزنیم؟</p></article>
          <section class="quick-actions" data-od-id="teacher-quick-actions">
            <button class="quick-action" type="button" data-quick="تابع ترکیبی را خیلی ساده توضیح بده">${icons.book}<span>توضیح ساده</span></button>
            <button class="quick-action" type="button" data-quick="یک مثال حل‌شده نشانم بده">${icons.flask}<span>مثال حل‌شده</span></button>
            <button class="quick-action" type="button" data-go="quiz.html">${icons.target}<span>آزمون کوتاه</span></button>
          </section>
        </section>
      </main>
      <form class="chat-composer" data-od-id="teacher-message-composer"><input aria-label="پیام" placeholder="پیام خود را بنویسید..." autocomplete="off"><button class="send-btn" type="submit" aria-label="ارسال">${icons.send}</button></form>
      ${nav('tutor')}`,

    quiz: () => `
      ${statusBar()}
      <main class="app-shell quiz-shell" data-od-id="smart-quiz-screen">
        <header class="quiz-header" data-od-id="quiz-header">
          <button class="icon-btn plain" type="button" data-action="back" aria-label="بازگشت">${icons.back}</button>
          <div class="quiz-meta">
            <span class="quiz-topic">ریاضی · تابع ترکیبی</span>
            <div class="quiz-difficulty"><span class="diff-dot medium"></span>متوسط</div>
          </div>
          <button class="icon-btn" type="button" data-toast="راهنما" aria-label="راهنما">${icons.book}</button>
        </header>

        <section class="quiz-progress-area" data-od-id="quiz-progress">
          <div class="quiz-step-indicators">
            ${[1,2,3,4,5,6,7,8,9,10].map(n => `<span class="step-dot ${n < 3 ? 'done' : n === 3 ? 'current' : ''}"></span>`).join('')}
          </div>
          <div class="quiz-stats-row">
            <div class="quiz-stat"><span class="stat-icon correct">${icons.check}</span><span>۲</span></div>
            <strong class="quiz-count">سؤال ۳ از ۱۰</strong>
            <div class="quiz-timer"><span class="timer-icon">${icons.focus}</span><span class="timer-value">08:45</span></div>
          </div>
        </section>

        <section class="card question-card" data-od-id="quiz-question">
          <div class="question-number">سؤال ۳</div>
          <h1 class="question-text">کدام گزینه درست است؟</h1>
          <div class="question-body">
            <p class="equation">اگر <span class="latin">f(x) = 2x + 1</span> و <span class="latin">g(x) = x² − 3x</span> باشد،</p>
            <p class="equation highlight"><span class="latin">(f ∘ g)(x)</span> کدام است؟</p>
          </div>
        </section>

        <section class="answers-area" data-od-id="quiz-answers">
          ${answer('A', '2x² − 3x + 1')}
          ${answer('B', '2x² − 6x + 1', true)}
          ${answer('C', 'x² − 6x + 1')}
          ${answer('D', '2x² − x − 3')}
        </section>

        <div class="quiz-feedback" role="status" data-od-id="quiz-feedback">
          <span class="feedback-icon">${icons.correct}</span>
          <span class="feedback-text">آفرین! پاسخ درست است.</span>
        </div>

        <section class="quiz-footer" data-od-id="quiz-actions">
          <div class="xp-preview"><span class="xp-icon">${icons.bolt}</span><span>+۱۵ XP</span></div>
          <button class="primary-btn quiz-submit" type="button" data-quiz-submit data-od-id="submit-answer">ثبت پاسخ</button>
        </section>

        <div class="quiz-hint-bar" data-od-id="quiz-hint">
          <button class="hint-btn" type="button" data-toast="راهنمایی: تابع ترکیبی یعنی g(x) را در f قرار می‌دهیم">${icons.robot}<span>راهنمایی AI</span></button>
          <button class="hint-btn" type="button" data-toast="این سؤال از آزمون‌های سال گذشته است">${icons.book}<span>منبع سؤال</span></button>
        </div>
      </main>${nav('', true)}`,

    result: () => `
      ${statusBar()}
      <main class="app-shell no-nav" data-od-id="quiz-result-screen">
        ${backHeader('نتیجه آزمون', 'تحلیل هوشمند عملکرد')}
        <section data-od-id="quiz-score"><h1 class="result-title">نتیجه آزمون <span aria-hidden="true">🎉</span></h1><div class="score-ring"><div class="score-copy"><strong>۷۰٪</strong><span>دقت شما</span></div></div><div class="score-summary">۷ پاسخ درست از ۱۰ سؤال</div></section>
        <section class="card analysis-card" data-od-id="performance-analysis">
          <div class="analysis-col good"><h2>نقاط قوت</h2><div class="analysis-list"><span class="analysis-item">${icons.correct} مشتق ساده</span><span class="analysis-item">${icons.correct} معادلات درجه دو</span></div></div>
          <div class="analysis-col weak"><h2>نقاط ضعف</h2><div class="analysis-list"><span class="analysis-item">${icons.target} تابع ترکیبی</span><span class="analysis-item">${icons.target} دامنه</span></div></div>
        </section>
        <section class="card recommend-card" data-od-id="ai-next-step">${robot()}<div><h2>پیشنهاد AI</h2><p>فردا ۲۰ دقیقه فقط روی تابع ترکیبی کار کن.</p></div></section>
        <section class="button-stack" data-od-id="result-actions"><button class="primary-btn" type="button" data-go="quiz.html">بررسی سوالات</button><button class="secondary-btn" type="button" data-go="home.html">بازگشت به خانه</button></section>
      </main>`,

    focus: () => `
      ${statusBar()}
      <main class="app-shell" data-od-id="focus-timer-screen">
        <section class="focus-shell" data-od-id="focus-session">
          <header class="screen-header compact"><div></div><button class="icon-btn plain" type="button" data-action="back" aria-label="بازگشت">${icons.back}</button></header>
          <div class="focus-topic"><h1>ریاضی — تابع</h1><p>هدف جلسه: حل ۱۰ تست تابع ترکیبی</p></div>
          <div class="focus-ring" data-od-id="focus-countdown"><div class="focus-time"><strong>25:00</strong><span>تمرکز کن</span></div></div>
          <div class="focus-controls"><button class="secondary-btn" type="button" data-timer-toggle>${icons.pause}<span>توقف</span></button><button class="danger-btn" type="button" data-timer-end>${icons.stop}<span>پایان</span></button></div>
          <p class="focus-note">با کامل کردن این جلسه، روند پیوسته امروزت حفظ می‌شود.</p>
        </section>
      </main>${nav('focus')}`,

    profile: () => `
      ${statusBar()}
      <main class="app-shell" data-od-id="profile-screen">
        <header class="screen-header compact" data-od-id="profile-header">
          <h1 class="header-title">پروفایل</h1>
          <button class="icon-btn" type="button" data-toast="تنظیمات حساب" aria-label="تنظیمات">${icons.settings}</button>
        </header>

        <section class="card profile-hero" data-od-id="profile-identity">
          <div class="avatar" style="--p:68">
            <svg class="avatar-ring" viewBox="0 0 80 80" aria-hidden="true">
              <circle class="ring-bg" cx="40" cy="40" r="36"></circle>
              <circle class="ring-fg" cx="40" cy="40" r="36"></circle>
            </svg>
            <span class="avatar-face" aria-hidden="true">ع</span>
            <span class="level-tag">سطح ۴</span>
          </div>
          <h2 class="profile-name">علی رضایی</h2>
          <p class="profile-sub">پایهٔ یازدهم — رشتهٔ ریاضی</p>
          <div class="profile-xp">
            <div class="xp-labels"><span>تا سطح ۵</span><strong>۳۴۰ / ۵۰۰ XP</strong></div>
            <div class="progress-track" aria-label="۶۸ درصد تا سطح بعد"><div class="progress-fill" style="width:68%"></div></div>
          </div>
        </section>

        <section class="stat-grid" data-od-id="profile-stats">
          <article class="stat-cell">${icons.flame}<strong>۱۲</strong><span>روز پیاپی</span></article>
          <article class="stat-cell">${icons.focus}<strong>۲۴</strong><span>ساعت تمرکز</span></article>
          <article class="stat-cell">${icons.target}<strong>۸۶٪</strong><span>دقت آزمون</span></article>
        </section>

        <section data-od-id="achievements-section">
          <div class="section-title"><h2>دستاوردها</h2><span>۳ از ۸</span></div>
          <div class="badge-row">
            ${badge(icons.flame, 'روند ۱۰ روزه')}
            ${badge(icons.medal, 'اولین نقشهٔ کامل')}
            ${badge(icons.correct, '۵۰ پاسخ درست')}
            ${badge(icons.bolt, '۵۰۰ XP', true)}
            ${badge(icons.chart, 'دقت ۹۵٪', true)}
          </div>
        </section>

        <section data-od-id="recent-activity-section">
          <div class="section-title"><h2>کارهای اخیر</h2><span>امروز</span></div>
          <div class="card activity-list">
            ${activity(icons.focus, 'جلسه تمرکز کامل', 'امروز، ۱۲:۴۰', '+۳۰ XP')}
            ${activity(icons.correct, 'پاسخ صحیح در آزمون', 'امروز، ۱۱:۱۵', '+۲۰ XP')}
            ${activity(icons.book, 'مطالعه درس', 'دیروز، ۱۹:۳۰', '+۱۵ XP')}
          </div>
        </section>

        <section data-od-id="profile-settings-section">
          <div class="section-title"><h2>تنظیمات</h2></div>
          <div class="card settings-list">
            ${settingsRow(icons.target, 'هدف روزانه', '۶۰ دقیقه')}
            ${settingsRow(icons.bell, 'یادآوری‌های هوشمند', 'روشن')}
            ${settingsRow(icons.globe, 'زبان', 'فارسی')}
            ${settingsRow(icons.shield, 'حریم خصوصی')}
          </div>
        </section>
      </main>${nav('profile')}`,

    notifications: () => `
      <main class="lock-screen" data-od-id="smart-notifications-screen">
        <section class="lock-time" data-od-id="lock-time"><strong>9:41</strong><span>دوشنبه، ۱۵ اردیبهشت</span></section>
        <section class="notification-stack" data-od-id="notification-center">
          ${notification('الان بهترین زمان برای مرور تابع ترکیبیه. دیروز توی این مبحث ۳ اشتباه داشتی.', 'اکنون', 1)}
          ${notification('فقط ۱۵ دقیقه مطالعه امروز باقی مونده تا روند پیوسته حفظ بشه.', '۱۰ دقیقه پیش', 2)}
          ${notification('آزمون هوشمند جدید برای شما آماده است. برو و نقاط ضعفت رو بهتر بشناس.', '۱ ساعت پیش', 3)}
        </section>
        <section class="lock-actions" data-od-id="lock-screen-actions"><button class="lock-action" type="button" aria-label="چراغ‌قوه">${icons.flashlight}</button><button class="lock-action" type="button" aria-label="دوربین">${icons.camera}</button></section>
      </main>`
  };

  function planItem(title, time, state, active = false) {
    return `<article class="plan-item"><span class="plan-dot"></span><div class="plan-copy"><strong>${title}</strong><span>${time}</span></div><span class="plan-status">${active ? '<i></i>' : ''}${state}</span></article>`;
  }
  function libCard(title, source, pct, kind, opts = {}) {
    const { today = false, fresh = false } = opts;
    const chips = [
      `<span class="lib-chip origin">${icons.chat}از گفتگو</span>`,
      today ? `<span class="lib-chip live">${icons.bolt}مرحلهٔ امروز آماده است</span>` : '',
      fresh ? `<span class="lib-chip">${icons.calendar}تازه ساخته شد</span>` : '',
      kind === 'done' ? `<span class="lib-chip">${icons.medal}نشان طلایی</span>` : ''
    ].join('');
    return `<button class="card lib-card ${kind}" type="button" data-go="roadmap-detail.html" data-state="${kind}" data-od-id="roadmap-card-${title.replace(/\s+/g, '-')}">
      <div class="lib-head">
        <span class="lib-badge">${kind === 'done' ? icons.medal : icons.book}</span>
        <span class="lib-title"><h3>${title}</h3><small>${source}</small></span>
        <span class="lib-pct">${toFa(pct)}٪</span>
      </div>
      <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
      <div class="lib-foot">${chips}</div>
    </button>`;
  }
  function roadStep(n, title, meta, kind, opts = {}) {
    const { progress = 0, time = '', xp = 0, today = false, reward = false } = opts;
    const marker = kind === 'done' ? icons.check : kind === 'locked' ? icons.lock : toFa(n);
    const stateLabel = kind === 'done' ? 'کامل شد' : kind === 'active' ? 'در حال انجام' : 'قفل';
    const chips = [
      time ? `<span class="road-chip">${icons.focus}${time}</span>` : '',
      xp ? `<span class="road-chip xp">${icons.bolt}+${toFa(xp)} XP</span>` : '',
      reward ? `<span class="road-chip reward">${icons.medal}نشان طلایی</span>` : ''
    ].join('');
    return `<article class="road-step ${kind}" data-od-id="roadmap-step-${n}" style="--i:${n}">
      <span class="step-marker">${marker}</span>
      <div class="card road-card">
        ${today ? '<span class="today-flag">امروز</span>' : ''}
        <div class="road-head">
          <div class="road-copy"><small>مرحله ${toFa(n)}</small><h3>${title}</h3><p class="road-meta">${meta}</p></div>
          <span class="road-state ${kind}">${stateLabel}</span>
        </div>
        ${progress ? `<div class="road-progress"><div class="progress-track"><div class="progress-fill" style="width:${progress}%"></div></div><span>${toFa(progress)}٪</span></div>` : ''}
        <div class="road-chips">${chips}</div>
      </div>
    </article>`;
  }
  function answer(letter, text, selected = false) {
    return `<button class="answer ${selected ? 'selected' : ''}" type="button" data-answer="${letter}" aria-pressed="${selected}"><span class="answer-letter">${letter}</span><strong>${text}</strong><span class="answer-check">${icons.check}</span></button>`;
  }
  function badge(icon, label, locked = false) {
    return `<article class="badge ${locked ? 'locked' : ''}"><span class="ring">${icon}</span><small>${label}</small></article>`;
  }
  function settingsRow(icon, label, value = '') {
    return `<button class="settings-row" type="button" data-toast="${label}">${icon}<span>${label}</span><span class="value">${value}</span><span class="chev">${icons.chevron}</span></button>`;
  }
  function activity(icon, title, time, xp) {
    return `<article class="activity-row"><span class="activity-icon">${icon}</span><div class="activity-copy"><strong>${title}</strong><span>${time}</span></div><strong class="xp-gain">${xp}</strong></article>`;
  }
  function notification(copy, time, id) {
    return `<article class="card notification" tabindex="0" data-notification data-od-id="notification-${id}"><span class="app-icon">${icons.robot}</span><div><div class="notification-head"><strong>StudyAI</strong><span>${time}</span></div><p>${copy}</p></div></article>`;
  }
  function toFa(value) {
    return String(value).replace(/\d/g, d => '۰۱۲۳۴۵۶۷۸۹'[d]);
  }

  root.innerHTML = templates[screen] ? templates[screen]() : '';
  bindInteractions();

  function bindLibraryFilters() {
    const filters = document.querySelectorAll('.lib-filter');
    if (!filters.length) return;
    const cards = document.querySelectorAll('.lib-card[data-state]');
    filters.forEach(filter => filter.addEventListener('click', () => {
      const value = filter.dataset.filter;
      filters.forEach(other => {
        const on = other === filter;
        other.classList.toggle('active', on);
        other.setAttribute('aria-selected', String(on));
      });
      let shown = 0;
      cards.forEach(card => {
        const match = value === 'all' || card.dataset.state === value;
        card.hidden = !match;
        if (match) shown += 1;
      });
      showToast(`${toFa(shown)} نقشه`);
    }));
  }

  function bindInteractions() {
    document.querySelectorAll('[data-go]').forEach(button => button.addEventListener('click', () => {
      window.location.href = button.dataset.go;
    }));
    document.querySelectorAll('[data-action="back"]').forEach(button => button.addEventListener('click', () => {
      if (history.length > 1) history.back(); else window.location.href = 'home.html';
    }));
    document.querySelectorAll('[data-toast]').forEach(button => button.addEventListener('click', () => showToast(button.dataset.toast)));
    bindLibraryFilters();
    bindChat();
    bindQuiz();
    bindTimer();
    bindNotifications();
  }

  function showToast(message) {
    let toast = document.querySelector('.toast');
    if (!toast) {
      toast = document.createElement('div');
      toast.className = 'toast';
      toast.setAttribute('role', 'status');
      document.body.appendChild(toast);
    }
    toast.textContent = message;
    toast.classList.add('show');
    clearTimeout(showToast.timer);
    showToast.timer = setTimeout(() => toast.classList.remove('show'), 1700);
  }

  function bindChat() {
    const form = document.querySelector('.chat-composer');
    const area = document.querySelector('.chat-area');
    if (!form || !area) return;
    const input = form.querySelector('input');
    const submit = text => {
      const clean = text.trim();
      if (!clean) return;
      const message = document.createElement('article');
      message.className = 'message user';
      message.innerHTML = `<p>${escapeHtml(clean)}</p>`;
      area.appendChild(message);
      input.value = '';
      window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });
      window.setTimeout(() => {
        const reply = document.createElement('article');
        reply.className = 'message ai';
        reply.innerHTML = '<p>خیلی خوب. مرحله‌به‌مرحله با هم جلو می‌ریم؛ اول یک مثال کوتاه می‌سازم و بعد ازت می‌خوام قدم بعدی را انتخاب کنی.</p>';
        area.appendChild(reply);
        window.scrollTo({ top: document.body.scrollHeight, behavior: 'smooth' });
      }, 550);
    };
    form.addEventListener('submit', event => { event.preventDefault(); submit(input.value); });
    document.querySelectorAll('[data-quick]').forEach(button => button.addEventListener('click', () => submit(button.dataset.quick)));
  }

  function bindQuiz() {
    const answers = [...document.querySelectorAll('.answer')];
    if (!answers.length) return;
    const submit = document.querySelector('[data-quiz-submit]');
    const feedback = document.querySelector('.quiz-feedback');
    const feedbackIcon = feedback?.querySelector('.feedback-icon');
    const feedbackText = feedback?.querySelector('.feedback-text');
    const xpPreview = document.querySelector('.xp-preview');
    let answered = false;

    answers.forEach(answerButton => answerButton.addEventListener('click', () => {
      if (answered) return;
      answers.forEach(item => { item.classList.remove('selected'); item.setAttribute('aria-pressed', 'false'); });
      answerButton.classList.add('selected');
      answerButton.setAttribute('aria-pressed', 'true');
    }));

    submit?.addEventListener('click', () => {
      if (answered) {
        window.location.href = 'result.html';
        return;
      }
      const selected = document.querySelector('.answer.selected');
      if (!selected) {
        showToast('لطفاً یک گزینه انتخاب کنید');
        return;
      }
      answered = true;
      const isCorrect = selected.dataset.answer === 'B';
      const correctAnswer = document.querySelector('.answer[data-answer="B"]');

      answers.forEach(a => a.style.pointerEvents = 'none');

      if (isCorrect) {
        selected.classList.add('correct');
        feedback.classList.remove('incorrect');
        feedbackIcon.innerHTML = icons.correct;
        feedbackText.textContent = 'آفرین! پاسخ درست است.';
        if (xpPreview) {
          xpPreview.innerHTML = `<span class="xp-icon">${icons.bolt}</span><span>+۱۵ XP دریافت شد!</span>`;
          xpPreview.style.background = 'linear-gradient(135deg, var(--success), var(--accent-bright))';
          xpPreview.style.color = 'var(--surface)';
        }
      } else {
        selected.classList.add('incorrect');
        correctAnswer?.classList.add('correct');
        feedback.classList.add('incorrect');
        feedbackIcon.innerHTML = icons.target;
        feedbackText.textContent = 'پاسخ درست گزینه B بود.';
        if (xpPreview) {
          xpPreview.innerHTML = `<span class="xp-icon">${icons.book}</span><span>مرور کن و دوباره تلاش کن</span>`;
          xpPreview.style.background = 'var(--aqua-soft)';
          xpPreview.style.color = 'var(--muted)';
        }
      }

      feedback.classList.add('show');
      submit.innerHTML = `${icons.check} سؤال بعدی`;

      const currentDot = document.querySelector('.step-dot.current');
      if (currentDot) {
        currentDot.classList.remove('current');
        currentDot.classList.add(isCorrect ? 'done' : '');
        currentDot.nextElementSibling?.classList.add('current');
      }
    });
  }

  function bindTimer() {
    const toggle = document.querySelector('[data-timer-toggle]');
    const end = document.querySelector('[data-timer-end]');
    const display = document.querySelector('.focus-time strong');
    if (!toggle || !display) return;
    let seconds = 25 * 60;
    let running = true;
    let interval = window.setInterval(tick, 1000);
    function tick() {
      if (!running || seconds <= 0) return;
      seconds -= 1;
      const min = String(Math.floor(seconds / 60)).padStart(2, '0');
      const sec = String(seconds % 60).padStart(2, '0');
      display.textContent = `${min}:${sec}`;
    }
    toggle.addEventListener('click', () => {
      running = !running;
      toggle.innerHTML = `${running ? icons.pause : icons.play}<span>${running ? 'توقف' : 'ادامه'}</span>`;
    });
    end?.addEventListener('click', () => {
      window.clearInterval(interval); running = false; seconds = 25 * 60; display.textContent = '25:00';
      toggle.innerHTML = `${icons.play}<span>شروع دوباره</span>`;
      toggle.onclick = () => window.location.reload();
      showToast('جلسه تمرکز پایان یافت');
    });
  }

  function bindNotifications() {
    document.querySelectorAll('[data-notification]').forEach(card => {
      const dismiss = () => {
        card.classList.add('dismissed');
        window.setTimeout(() => card.remove(), 220);
      };
      card.addEventListener('click', dismiss);
      card.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') dismiss(); });
    });
  }

  function escapeHtml(value) {
    const node = document.createElement('div');
    node.textContent = value;
    return node.innerHTML;
  }

  document.documentElement.dataset.ready = 'true';
  document.title = `${titleFor(screen)} · StudyAI`;
  function titleFor(key) {
    return ({ home: 'امروز', roadmap: 'نقشه راه', tutor: 'AI Teacher', quiz: 'آزمون هوشمند', result: 'نتیجه آزمون', focus: 'تمرکز', profile: 'پروفایل', notifications: 'اعلان‌های هوشمند' })[key] || 'StudyAI';
  }
})();
