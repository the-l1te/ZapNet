/* ============================================================
   LAST STUDIO — UI KIT  (last-ui.js)
   Интро логотипа и лоадер повторяют Lua-скрипты для Roblox:
   ИНТРО  — стрелки схлопываются из scale 2.5, поворот на
            720/ARROW_COUNT, логотип уезжает вверх, буквы
            «LAST STUDIO» стягиваются, линия, PRESENTS, пауза.
   ЛОАДЕР — петля: логотип крутится 40°/сек, по стрелкам
            бежит волна (sin), точка за точкой «Loading...».
   Подключение: подключи этот файл перед закрывающим body-тегом.
   Использование:
     LS.playIntro();                                   // интро
     await LS.showLoader({status:'Скачивание…', ms:2800});
     LS.toast('Готово','Файл загружен','check');
     LS.buildLogos();                                 // все [data-logo]
   ============================================================ */
(function (global) {
  'use strict';

  /* ===== КОНФИГ (аналог переменных сверху Lua-скриптов) ===== */
  var CONFIG = {
    arrowCount: 6,          // ARROW_COUNT — сколько стрелок в круге
    introTitle: 'LAST STUDIO',
    introSubtitle: 'PRESENTS',
    introHold: 1800,        // HOLD_TIME — пауза финального кадра, мс
    loaderSpeed: 40,        // градусов/сек (Lua: t * 40)
    loaderMinTime: 1200,    // MIN_TIME — минимум показа лоадера, мс
    autoIntro: false,        // играть интро при загрузке страницы
    autoLogos: true         // собирать логотипы [data-logo] при загрузке
  };
  global.LS_CONFIG = CONFIG;

  var $ = function (s, c) { return (c || document).querySelector(s); };
  var $$ = function (s, c) { return Array.prototype.slice.call((c || document).querySelectorAll(s)); };
  var STEP = (2 * Math.PI) / CONFIG.arrowCount;
  var BASE_ROT = [];
  for (var i = 0; i < CONFIG.arrowCount; i++) BASE_ROT.push(i * 360 / CONFIG.arrowCount);

  function lockScroll(on) {
    document.documentElement.classList.toggle('ls-locked', !!on);
    document.body.classList.toggle('ls-locked', !!on);
  }

  /* ==========================================================
     ЛОГОТИП: 6 повёрнутых копий одной стрелки (#ls-arrow)
     ========================================================== */
  function arrowHTML() {
    return '<span class="logo-mark__arrow"><svg viewBox="0 0 512 512" aria-hidden="true" focusable="false"><use href="#ls-arrow"></use></svg></span>';
  }
  function buildLogo(el, opts) {
    if (!el || el.dataset.built) return el;
    opts = opts || {};
    el.innerHTML = '';
    var spans = [];
    for (var a = 0; a < CONFIG.arrowCount; a++) {
      el.insertAdjacentHTML('beforeend', arrowHTML());
      var sp = el.children[a];
      sp.style.transform = 'rotate(' + BASE_ROT[a] + 'deg)';
      spans.push(sp);
    }
    el.dataset.built = '1';
    if (opts.wave) registerWave(el, spans, opts);
    return el;
  }
  function buildLogos(root) {
    $$('[data-logo]', root).forEach(function (el) { buildLogo(el); });
    $$('[data-logo-wave]', root).forEach(function (el) {
      buildLogo(el, { wave: true, statusEl: el.closest('[data-loader-block]') ? $('[data-loader-status]', el.closest('[data-loader-block]')) : null });
    });
  }

  /* --- волна по стрелкам (один rAF на все живые лоадеры) --- */
  var waveEntries = new Set();
  var rafId = null, rafStart = 0;
  function registerWave(el, spans, opts) {
    waveEntries.add({
      el: el, spans: spans, start: performance.now(),
      statusEl: opts.statusEl || null,
      baseText: opts.baseText || 'Loading',
      progress: !!opts.progress
    });
    startWaveLoop();
  }
  function startWaveLoop() {
    if (rafId != null) return;
    rafStart = performance.now();
    var frame = function (now) {
      var t = (now - rafStart) / 1000;
      waveEntries.forEach(function (en) {
        if (!en.el.isConnected) { waveEntries.delete(en); return; }
        var local = Math.max(0, (now - en.start) / 1000);
        en.el.style.transform = 'rotate(' + ((local * CONFIG.loaderSpeed) % 360) + 'deg)';
        for (var k = 0; k < en.spans.length; k++) {
          var phase = (Math.sin(local * 4 - k * STEP) + 1) / 2;
          var sp = en.spans[k];
          sp.style.opacity = (0.2 + 0.8 * phase).toFixed(3);
          sp.style.transform = 'rotate(' + (BASE_ROT[k] + (phase - 0.5) * 10) +
            'deg) scale(' + (0.94 + 0.08 * phase).toFixed(3) + ')';
        }
        if (en.statusEl && !en.progress) {
          var dots = '.'.repeat(Math.floor(local * 2) % 4);
          var txt = en.baseText + dots;
          if (en.statusEl.textContent !== txt) en.statusEl.textContent = txt;
        }
      });
      rafId = window.requestAnimationFrame(frame);
    };
    rafId = window.requestAnimationFrame(frame);
  }

  /* ==========================================================
     ЛОАДЕР-ОВЕРЛЕЙ (полный экран: «подождать / скачивается»)
     LS.showLoader({title, status, ms, progress:true})
       -> Promise<boolean> (false = отменил пользователь)
     ========================================================== */
  var loaderState = null;
  function ensureLoader() {
    var ov = $('#ls-loader');
    if (ov) return ov;
    ov = document.createElement('div');
    ov.className = 'ls-loader-overlay';
    ov.id = 'ls-loader';
    ov.setAttribute('role', 'alertdialog');
    ov.setAttribute('aria-label', 'Загрузка');
    ov.innerHTML =
      '<div class="ls-loader__inner">' +
        '<div class="logo-mark" data-loader-logo style="--s:150px"></div>' +
        '<div class="ls-loader__title" data-loader-title>LAST STUDIO</div>' +
        '<div class="ls-loader__status" data-loader-status>Loading</div>' +
        '<div class="ls-loader__bar" data-loader-barwrap hidden>' +
          '<div class="progress progress--striped" data-loader-bar><div class="progress__fill" style="--p:0%"></div></div>' +
        '</div>' +
        '<button type="button" class="btn btn--ghost btn--sm" data-loader-cancel>Отмена</button>' +
      '</div>';
    document.body.appendChild(ov);
    var logoEl = $('[data-loader-logo]', ov);
    buildLogo(logoEl, {
      wave: true,
      statusEl: $('[data-loader-status]', ov),
      baseText: 'Loading',
      progress: false
    });
    // обновим запись волны лоадера (нужен доступ к entry)
    waveEntries.forEach(function (en) {
      if (en.el === logoEl) { en.statusEl = $('[data-loader-status]', ov); loaderStateEntry = en; }
    });
    $('[data-loader-cancel]', ov).addEventListener('click', function () {
      if (loaderState) loaderState.cancel();
    });
    return ov;
  }
  var loaderStateEntry = null;

  function showLoader(opts) {
    opts = opts || {};
    var ov = ensureLoader();
    var titleEl = $('[data-loader-title]', ov);
    var statusEl = $('[data-loader-status]', ov);
    var barWrap = $('[data-loader-barwrap]', ov);
    var barEl = $('[data-loader-bar]', ov);
    var cancelBtn = $('[data-loader-cancel]', ov);
    titleEl.textContent = opts.title || 'LAST STUDIO';
    cancelBtn.style.display = opts.cancellable === false ? 'none' : '';

    var entry = loaderStateEntry;
    var baseText = opts.status || 'Loading';
    if (entry) { entry.baseText = baseText; entry.progress = !!opts.progress; entry.start = performance.now(); }
    statusEl.textContent = opts.progress ? baseText + ' 0%' : baseText;
    barWrap.hidden = !opts.progress;
    if (opts.progress) barEl.style.setProperty('--p', '0%');

    ov.classList.add('is-show');
    lockScroll(true);

    return new Promise(function (resolve) {
      var done = false, timers = [], t0 = performance.now();
      var startedAt = t0;
      function finish(ok) {
        if (done) return; done = true;
        timers.forEach(clearTimeout); timers.forEach(clearInterval);
        ov.classList.remove('is-show');
        lockScroll(false);
        loaderState = null;
        resolve(ok);
      }
      loaderState = { cancel: function () { finish(false); } };

      if (opts.progress) {
        var p = 0;
        var iv = setInterval(function () {
          p = Math.min(100, p + 2 + Math.random() * 5);
          barEl.style.setProperty('--p', p.toFixed(0) + '%');
          statusEl.textContent = baseText + ' ' + p.toFixed(0) + '%';
          if (p >= 100) {
            clearInterval(iv);
            var wait = Math.max(0, CONFIG.loaderMinTime - (performance.now() - startedAt));
            timers.push(setTimeout(function () { finish(true); }, wait / 3));
          }
        }, 70);
        timers.push(iv);
      } else {
        var ms = typeof opts.ms === 'number' ? opts.ms : 2400;
        timers.push(setTimeout(function () { finish(true); }, Math.max(CONFIG.loaderMinTime, ms)));
      }
    });
  }
  function hideLoader() { if (loaderState) loaderState.cancel(); }

  /* ==========================================================
     ИНТРО (повтор Lua STUDIO INTRO по шагам)
     1 фон → 2 стрелки схлопываются (stagger 0.12) →
     3 поворот 720/6 → 4 логотип вверх → 5 буквы + стяжка
     интервала → 6 линия и подпись → 7 пауза → 8 выход
     ========================================================== */
  var introRun = 0;
  var QUINT_OUT = 'cubic-bezier(.16,1,.3,1)';
  var QUINT_IO = 'cubic-bezier(.83,0,.17,1)';
  var QUAD_OUT = 'cubic-bezier(.25,.46,.45,.94)';
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  function playIntro(opts) {
    opts = opts || {};
    var reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduced) {
      var st = $('#ls-intro'); if (st) st.remove();   // статичная оболочка из HTML
      if (opts.onDone) opts.onDone();
      return Promise.resolve();
    }
    var run = ++introRun;

    var old = $('#ls-intro'); if (old) old.remove();
    var ov = document.createElement('div');
    ov.className = 'ls-intro';
    ov.id = 'ls-intro';
    ov.setAttribute('role', 'dialog');
    ov.setAttribute('aria-label', 'Загрузка сайта');
    ov.innerHTML =
      '<div class="intro__stage">' +
        '<div class="intro__logo-wrap"><div class="intro__logo-spin" data-intro-logo></div></div>' +
        '<div class="intro__title" data-intro-title aria-label="' + CONFIG.introTitle + '"></div>' +
        '<div class="intro__line" data-intro-line></div>' +
        '<div class="intro__sub" data-intro-sub>' + CONFIG.introSubtitle + '</div>' +
      '</div>' +
      '<div class="intro__hint">LAST STUDIO — LOADING</div>' +
      '<button type="button" class="btn btn--secondary btn--sm intro__skip" data-intro-skip>Пропустить</button>';
    document.body.appendChild(ov);
    lockScroll(true);

    var logoSpin = $('[data-intro-logo]', ov);
    var arrows = [];
    logoSpin.classList.add('logo-mark');
    logoSpin.style.setProperty('--s', '100%');
    for (var a = 0; a < CONFIG.arrowCount; a++) {
      logoSpin.insertAdjacentHTML('beforeend', arrowHTML());
      var sp = logoSpin.children[a];
      sp.style.opacity = '0';
      sp.style.transform = 'rotate(' + (BASE_ROT[a] + 90) + 'deg) scale(2.5)';
      arrows.push(sp);
    }
    // буквы по одной (пробел — распорка)
    var titleEl = $('[data-intro-title]', ov);
    var letters = [];
    CONFIG.introTitle.split('').forEach(function (ch) {
      var s = document.createElement('span');
      s.className = 'lt' + (ch === ' ' ? ' lt--sp' : '');
      s.textContent = ch === ' ' ? '' : ch;
      if (ch !== ' ') s.setAttribute('aria-hidden', 'true');
      titleEl.appendChild(s);
      if (ch !== ' ') letters.push(s);
    });
    var logoWrap = $('.intro__logo-wrap', ov);
    var lineEl = $('[data-intro-line]', ov);
    var subEl = $('[data-intro-sub]', ov);
    var alive = function () { return run === introRun && ov.isConnected; };

    function finish() {
      ov.classList.add('is-done');
      lockScroll(false);
      setTimeout(function () { ov.remove(); }, 750);
      if (opts.onDone) opts.onDone();
    }
    $('[data-intro-skip]', ov).addEventListener('click', function () {
      introRun++;
      document.getAnimations().forEach(function (an) {
        if (ov.contains(an.effect && an.effect.target)) an.cancel();
      });
      finish();
    });

    var timeline = (async function () {
      await sleep(60); if (!alive()) return;
      // 1. фон уже тёмный; стрелки «схлопываются» по очереди
      arrows.forEach(function (sp, idx) {
        sp.animate([
          { opacity: 0, transform: 'rotate(' + (BASE_ROT[idx] + 90) + 'deg) scale(2.5)' },
          { opacity: 1, transform: 'rotate(' + BASE_ROT[idx] + 'deg) scale(1)' }
        ], { duration: 1000, delay: idx * 120, easing: QUINT_OUT, fill: 'both' });
      });
      await sleep(120 * (CONFIG.arrowCount - 1) + 1000 + 100); if (!alive()) return;
      // 2. поворот на 720/ARROW_COUNT (бесшовно из-за симметрии)
      logoSpin.animate(
        [{ transform: 'rotate(0deg)' }, { transform: 'rotate(' + (720 / CONFIG.arrowCount) + 'deg)' }],
        { duration: 1200, easing: QUINT_IO, fill: 'both' }
      );
      await sleep(1150); if (!alive()) return;
      // 3. логотип уезжает вверх
      logoWrap.animate(
        [{ transform: 'translateY(66px)' }, { transform: 'translateY(0px)' }],
        { duration: 900, easing: QUINT_OUT, fill: 'forwards' }
      );
      await sleep(420); if (!alive()) return;
      // 4. буквы + стяжка letter-spacing 0.6em -> 0.08em
      titleEl.animate(
        [{ letterSpacing: '0.6em' }, { letterSpacing: '0.08em' }],
        { duration: 1200, easing: QUINT_OUT, fill: 'both' }
      );
      letters.forEach(function (lt, idx) {
        lt.animate([
          { opacity: 0, transform: 'translateY(12px)' },
          { opacity: 1, transform: 'translateY(0)' }
        ], { duration: 500, delay: idx * 70, easing: QUAD_OUT, fill: 'both' });
      });
      await sleep(650); if (!alive()) return;
      // 5. линия + подпись
      lineEl.animate(
        [{ transform: 'scaleX(0)', opacity: 0 }, { transform: 'scaleX(1)', opacity: .85 }],
        { duration: 600, easing: QUINT_OUT, fill: 'forwards' }
      );
      await sleep(300); if (!alive()) return;
      if (CONFIG.introSubtitle) {
        subEl.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 500, easing: QUAD_OUT, fill: 'forwards' });
      }
      await sleep(CONFIG.introHold); if (!alive()) return;
      // 6. исчезновение всё сразу
      var fadeOpts = { duration: 700, easing: QUAD_OUT, fill: 'forwards' };
      arrows.forEach(function (sp) { sp.animate([{ opacity: 1 }, { opacity: 0 }], fadeOpts); });
      letters.forEach(function (lt) { lt.animate([{ opacity: 1 }, { opacity: 0 }], fadeOpts); });
      [lineEl, subEl].forEach(function (el) { el.animate([{ opacity: el === lineEl ? .85 : 1 }, { opacity: 0 }], fadeOpts); });
      await sleep(650); if (!alive()) return;
      finish();
    })();
    return timeline;
  }

  /* ==========================================================
     ТОСТЫ
     ========================================================== */
  var ICONS = { check: '#i-check', info: '#i-info', download: '#i-download', bell: '#i-bell', x: '#i-x', bolt: '#i-bolt' };
  function toast(title, text, iconName, dark) {
    var wrap = $('.toast-wrap');
    if (!wrap) { wrap = document.createElement('div'); wrap.className = 'toast-wrap'; document.body.appendChild(wrap); }
    var t = document.createElement('div');
    t.className = 'toast' + (dark ? ' toast--dark' : '');
    t.setAttribute('role', 'status');
    t.innerHTML =
      '<span class="toast__icon"><svg class="icon"><use href="' + (ICONS[iconName] || ICONS.check) + '"></use></svg></span>' +
      '<span><span class="toast__title">' + title + '</span>' +
      (text ? '<div class="toast__txt">' + text + '</div>' : '') + '</span>';
    wrap.appendChild(t);
    requestAnimationFrame(function () { requestAnimationFrame(function () { t.classList.add('is-show'); }); });
    setTimeout(function () {
      t.classList.add('is-hide'); t.classList.remove('is-show');
      setTimeout(function () { t.remove(); }, 600);
    }, 3400);
    return t;
  }

  /* ==========================================================
     БАЗОВАЯ ИНИЦИАЛИЗАЦИЯ (табы, сегменты, модалки и т.д.)
     ========================================================== */
  function initTabs() {
    var tabbar = $('.tabbar[data-tabbar]');
    if (!tabbar) return;
    var indicator = $('.tabbar__indicator', tabbar);
    var panels = $$('[data-tab-panel]');
    var navItems = $$('[data-tab-target]');
    var pageTitleEl = $('#page-title');
    var pageEyebrowEl = $('#page-eyebrow');

    function moveIndicator(btn) {
      if (!indicator || !btn) return;
      indicator.style.left = btn.offsetLeft + 'px';
      indicator.style.width = Math.max(28, btn.offsetWidth * 0.7) + 'px';
    }
    function activate(name, animate) {
      $$('.tabbar__btn', tabbar).forEach(function (b) {
        var on = b.dataset.tabTarget === name;
        b.classList.toggle('is-active', on);
        b.setAttribute('aria-selected', on ? 'true' : 'false');
        if (on) moveIndicator(b);
      });
      navItems.forEach(function (n) { n.classList.toggle('is-active', n.dataset.tabTarget === name); });
      panels.forEach(function (p) { p.classList.toggle('is-active', p.dataset.tabPanel === name); });
      var btn = $('.tabbar__btn[data-tab-target="' + name + '"]', tabbar);
      if (pageTitleEl && btn) pageTitleEl.textContent = btn.dataset.title || btn.textContent.trim();
      if (pageEyebrowEl && btn) pageEyebrowEl.textContent = btn.dataset.eyebrow || 'Dashboard';
      closeSidebarMobile();
      if (!animate) requestAnimationFrame(function () { moveIndicator(btn); });
    }
    $$('.tabbar__btn', tabbar).forEach(function (b) {
      b.addEventListener('click', function () { activate(b.dataset.tabTarget, true); });
    });
    navItems.forEach(function (n) {
      if (n.closest('.tabbar')) return;
      n.addEventListener('click', function () { activate(n.dataset.tabTarget, true); });
    });
    window.addEventListener('resize', function () {
      moveIndicator($('.tabbar__btn.is-active', tabbar));
    });
    // стартовое положение индикатора
    requestAnimationFrame(function () { moveIndicator($('.tabbar__btn.is-active', tabbar)); });
    setTimeout(function () { moveIndicator($('.tabbar__btn.is-active', tabbar)); }, 450);
  }

  function initSegmented() {
    $$('[data-segmented]').forEach(function (seg) {
      seg.addEventListener('click', function (e) {
        var btn = e.target.closest('button');
        if (!btn || btn.disabled) return;
        $$('button', seg).forEach(function (b) { b.classList.remove('is-active'); });
        btn.classList.add('is-active');
        seg.dispatchEvent(new CustomEvent('segment-change', { detail: { value: btn.dataset.value || btn.textContent.trim() }, bubbles: true }));
      });
    });
  }

  function initRange() {
    $$('input[type="range"].range').forEach(function (r) {
      var upd = function () {
        var min = parseFloat(r.min || 0), max = parseFloat(r.max || 100), v = parseFloat(r.value);
        r.style.setProperty('--val', (((v - min) / (max - min)) * 100) + '%');
        var box = r.closest('.field');
        var lab = box ? $('[data-range-val]', box) : null;
        if (lab) lab.textContent = r.value + '%';
      };
      r.addEventListener('input', upd); upd();
    });
  }

  function initModals() {
    $$('[data-modal-open]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var m = $(btn.dataset.modalOpen);
        if (m) { m.classList.add('is-open'); lockScroll(true); }
      });
    });
    $$('.modal-backdrop').forEach(function (bd) {
      bd.addEventListener('click', function (e) {
        if (e.target === bd || e.target.closest('[data-modal-close]')) {
          bd.classList.remove('is-open'); lockScroll(false);
        }
      });
    });
    document.addEventListener('keydown', function (e) {
      if (e.key !== 'Escape') return;
      $$('.modal-backdrop.is-open').forEach(function (bd) { bd.classList.remove('is-open'); });
      $$('.dropdown.is-open').forEach(function (d) { d.classList.remove('is-open'); });
      if ($('.is-open')) lockScroll(false);
    });
  }

  function initDropdowns() {
    $$('[data-dropdown-btn]').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.stopPropagation();
        var dd = btn.closest('.dropdown');
        var was = dd.classList.contains('is-open');
        $$('.dropdown.is-open').forEach(function (d) { d.classList.remove('is-open'); });
        if (!was) dd.classList.add('is-open');
      });
    });
    document.addEventListener('click', function () {
      $$('.dropdown.is-open').forEach(function (d) { d.classList.remove('is-open'); });
    });
    $$('.menu__item').forEach(function (it) {
      it.addEventListener('click', function () {
        var dd = it.closest('.dropdown'); if (dd) dd.classList.remove('is-open');
      });
    });
  }

  function closeSidebarMobile() {
    var sb = $('.ls-sidebar'); if (!sb) return;
    sb.classList.remove('is-open');
    var sc = $('.side-scrim'); if (sc) sc.classList.remove('is-on');
    if (!$('#ls-intro') && !$('.modal-backdrop.is-open') && !$('#ls-loader.is-show')) lockScroll(false);
  }
  function initSidebar() {
    var burger = $('.ls-burger'), sb = $('.ls-sidebar'), sc = $('.side-scrim');
    if (!burger || !sb) return;
    burger.addEventListener('click', function () {
      var open = sb.classList.toggle('is-open');
      if (sc) sc.classList.toggle('is-on', open);
      lockScroll(open);
    });
    if (sc) sc.addEventListener('click', closeSidebarMobile);
  }

  function initCounters() {
    $$('[data-count]').forEach(function (el) {
      var target = parseFloat(el.dataset.count);
      var dec = (el.dataset.count.indexOf('.') > -1) ? 1 : 0;
      var t0 = performance.now(), dur = 1400;
      var step = function (now) {
        var k = Math.min(1, (now - t0) / dur);
        var eased = 1 - Math.pow(1 - k, 5);
        el.textContent = (target * eased).toLocaleString('ru-RU', { minimumFractionDigits: dec, maximumFractionDigits: dec });
        if (k < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }

  function setProgress(barEl, val) {
    if (!barEl) return;
    barEl.style.setProperty('--p', val + '%');
    var row = barEl.closest('.progress-row');
    if (row) { var v = $('[data-progress-val]', row); if (v) v.textContent = Math.round(val) + '%'; }
  }

  var api = {
    config: CONFIG,
    buildLogo: buildLogo,
    buildLogos: buildLogos,
    playIntro: playIntro,
    showLoader: showLoader,
    hideLoader: hideLoader,
    toast: toast,
    setProgress: setProgress,
    init: function () {
      buildLogos(document);
      initTabs(); initSegmented(); initRange(); initModals(); initDropdowns(); initSidebar();
      if (CONFIG.autoIntro) {
        playIntro({ onDone: function () { initCounters(); } });
      } else { initCounters(); }
    }
  };
  global.LS = api;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { if (CONFIG.autoIntro || CONFIG.autoLogos) api.init(); });
  } else if (CONFIG.autoIntro || CONFIG.autoLogos) {
    api.init();
  }
})(window);
