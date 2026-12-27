/* XRD Toolkit 网站脚本：滚动效果、图片放大、语言切换与下载计数。 */
  (function () {
    // 导航：页首透明融入 hero；一开始滚动就切实心，避免 hero 文字从下面穿到导航上
    var nav = document.getElementById('nav');
    var onScroll = function () {
      nav.classList.toggle('solid', window.scrollY > 8);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();

    // 滚动显现
    var items = document.querySelectorAll('.reveal');
    if ('IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
          if (entry.isIntersecting) {
            entry.target.classList.add('in');
            io.unobserve(entry.target);
          }
        });
      }, { rootMargin: '0px 0px -8% 0px', threshold: 0.08 });
      items.forEach(function (el) { io.observe(el); });
    } else {
      items.forEach(function (el) { el.classList.add('in'); });
    }

    // 图片放大
    var box = document.getElementById('lightbox');
    var big = document.getElementById('lightbox-img');
    var cap = document.getElementById('lightbox-caption');
    var closeBtn = document.getElementById('lightbox-close');
    function open(fig) {
      var img = fig.querySelector('img');
      var text = fig.querySelector('figcaption');
      big.src = img.currentSrc || img.src;
      big.alt = img.alt || '';
      cap.textContent = text ? text.textContent.trim() : '';
      box.classList.add('open');
      document.body.style.overflow = 'hidden';
      closeBtn.focus();
    }
    function close() {
      box.classList.remove('open');
      document.body.style.overflow = '';
      big.src = '';
    }
    document.querySelectorAll('#gallery figure.shot').forEach(function (fig) {
      fig.addEventListener('click', function () { open(fig); });
      fig.addEventListener('keydown', function (event) {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault();
          open(fig);
        }
      });
    });
    closeBtn.addEventListener('click', close);
    box.addEventListener('click', function (event) {
      if (event.target === box) { close(); }
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && box.classList.contains('open')) { close(); }
    });
  })();

  // 语言切换：按点击时真正看见的 section 带锚点（两页的 id 相同）。
  // 不用 location.hash：点过导航后 hash 会一直留在地址栏，滚回顶部再切语言
  // 会被旧锚点（例如 #download）带走。
  (function () {
    var links = document.querySelectorAll('a.lang');
    Array.prototype.forEach.call(links, function (link) {
      link.addEventListener('click', function () {
        var base = link.href.split('#')[0];
        var hash = '';
        var y = window.scrollY || document.documentElement.scrollTop || 0;
        if (y > 80) {
          var sections = document.querySelectorAll('main section[id]');
          for (var i = 0; i < sections.length; i += 1) {
            if (sections[i].getBoundingClientRect().top <= 140) {
              hash = '#' + sections[i].id;
            }
          }
        }
        link.href = base + hash;
      });
    });
  })();

  // 下载次数：GitHub Releases 累计；失败时退回 shields.io，再失败就隐藏
  (function () {
    var els = document.querySelectorAll('[data-dl-asset]');
    if (!els.length || !window.fetch || !window.Promise) { return; }

    var API = 'https://api.github.com/repos/xyyzzc3/xrd_toolkit/releases?per_page=100';
    var CACHE_KEY = 'xrd_toolkit_dl_counts_v2';
    var TTL = 30 * 60 * 1000;
    var assets = [];
    Array.prototype.forEach.call(els, function (el) {
      assets.push(el.getAttribute('data-dl-asset'));
    });

    function readCache() {
      try {
        var raw = window.sessionStorage.getItem(CACHE_KEY);
        if (!raw) { return null; }
        var data = JSON.parse(raw);
        if (!data || !data.counts || Date.now() - data.t > TTL) { return null; }
        // 只接受包含全部按钮资产的新缓存，避免半截结果被锁 30 分钟
        for (var i = 0; i < assets.length; i += 1) {
          if (typeof data.counts[assets[i]] !== 'number') { return null; }
        }
        return data.counts;
      } catch (err) {
        return null;
      }
    }

    function writeCache(counts) {
      try {
        window.sessionStorage.setItem(CACHE_KEY, JSON.stringify({
          t: Date.now(),
          counts: counts
        }));
      } catch (err) { /* 隐私模式下忽略 */ }
    }

    function nextLink(header) {
      var match = /<([^>]+)>;\s*rel="next"/.exec(header || '');
      return match ? match[1] : null;
    }

    function fromGitHub() {
      var counts = {};
      var url = API;
      var guard = 0;
      function loadPage() {
        guard += 1;
        if (guard > 10) { return window.Promise.resolve(); }
        return window.fetch(url, {
          headers: { 'Accept': 'application/vnd.github+json' },
          cache: 'no-store'
        }).then(function (res) {
          if (!res.ok) { throw new Error('GitHub API ' + res.status); }
          var link = res.headers.get('Link');
          return res.json().then(function (releases) {
            releases.forEach(function (release) {
              (release.assets || []).forEach(function (asset) {
                counts[asset.name] = (counts[asset.name] || 0) + (asset.download_count || 0);
              });
            });
            url = nextLink(link);
            if (url) { return loadPage(); }
          });
        });
      }
      return loadPage().then(function () {
        if (!Object.keys(counts).length) { throw new Error('no GitHub counts'); }
        return counts;
      });
    }

    function formatNumber(n, locale) {
      try {
        return new Intl.NumberFormat(locale).format(n);
      } catch (err) {
        return String(n);
      }
    }

    function shieldJson(url) {
      return window.fetch(url, { cache: 'no-store' }).then(function (res) {
        if (!res.ok) { throw new Error('shields ' + res.status); }
        return res.json();
      });
    }

    function parseShieldValue(json) {
      var text = String(json.value || json.message || '');
      var match = /^[\d,]+/.exec(text);
      if (!match) { throw new Error('shields parse'); }
      return parseInt(match[0].replace(/,/g, ''), 10);
    }

    function shieldCount(asset) {
      var url = 'https://img.shields.io/github/downloads/xyyzzc3/xrd_toolkit/' +
        encodeURIComponent(asset) + '.json';
      return shieldJson(url).then(parseShieldValue);
    }

    function shieldTotal() {
      return shieldJson('https://img.shields.io/github/downloads/xyyzzc3/xrd_toolkit/total.json')
        .then(parseShieldValue);
    }

    function fromShields() {
      var counts = {};
      var jobs = assets.map(function (asset) {
        return shieldCount(asset).then(function (n) {
          counts[asset] = n;
        }, function () { /* 单个失败不影响其它 */ });
      });
      // 总数走 shields 的 total 端点，包含 update.json 这类没有按钮的资产
      jobs.push(shieldTotal().then(function (n) {
        counts.__total__ = n;
      }, function () { /* 总数失败时退回按钮之和 */ }));
      return window.Promise.all(jobs).then(function () {
        if (!Object.keys(counts).length) { throw new Error('no shield counts'); }
        return counts;
      });
    }

    function render(counts) {
      var lang = (document.documentElement.lang || '').toLowerCase();
      var zh = lang.indexOf('zh') === 0;
      var unit = zh ? ' 次' : ' downloads';
      var locale = zh ? 'zh-CN' : 'en';

      var total = counts.__total__;
      if (typeof total !== 'number' || !isFinite(total)) {
        total = 0;
        Object.keys(counts).forEach(function (key) {
          if (key !== '__total__' && typeof counts[key] === 'number') {
            total += counts[key];
          }
        });
      }
      Array.prototype.forEach.call(document.querySelectorAll('[data-dl-total]'), function (el) {
        el.textContent = formatNumber(total, locale);
        var wrap = el.parentNode;
        if (wrap && wrap.hasAttribute && wrap.hasAttribute('data-dl-total-wrap')) {
          wrap.hidden = false;
        }
      });

      Array.prototype.forEach.call(els, function (el) {
        var n = counts[el.getAttribute('data-dl-asset')];
        if (typeof n !== 'number' || !isFinite(n)) {
          el.hidden = true;
          return;
        }
        el.textContent = formatNumber(n, locale) + unit;
        el.hidden = false;
      });
    }

    var cached = readCache();
    if (cached) {
      render(cached);
      return;
    }

    fromGitHub().catch(function () {
      return fromShields();
    }).then(function (counts) {
      writeCache(counts);
      render(counts);
    }).catch(function () {
      Array.prototype.forEach.call(els, function (el) { el.hidden = true; });
      Array.prototype.forEach.call(document.querySelectorAll('[data-dl-total-wrap]'), function (el) {
        el.hidden = true;
      });
    });
  })();

  // 顶部展示图轮播：9 张图交叉淡入，角标同步；悬停/聚焦/离屏/切标签暂停
  (function () {
    var hero = document.querySelector('.hero-shot');
    var slides = document.querySelectorAll('.hero-shot .hero-slide');
    if (!hero || slides.length < 2 || !window.Promise) { return; }
    if (window.matchMedia &&
        window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      return;
    }
    var badge = hero.querySelector('.shot-badge');
    var dotsWrap = document.getElementById('hero-dots');
    if (!badge || !dotsWrap) { return; }
    var zh = (document.documentElement.lang || '').toLowerCase().indexOf('zh') === 0;
    var INTERVAL = 5000;
    var index = 0;
    var timer = null;
    var hovered = false;
    var focused = false;
    var inView = true;
    var switching = false;
    var dots = [];

    function caption(slide) {
      var title = slide.getAttribute(zh ? 'data-title-zh' : 'data-title-en') || '';
      var desc = slide.getAttribute(zh ? 'data-desc-zh' : 'data-desc-en') || '';
      badge.textContent = '';
      var b = document.createElement('b');
      b.textContent = title;
      badge.appendChild(b);
      badge.appendChild(document.createTextNode(' ' + desc));
    }

    function updateDots() {
      dots.forEach(function (dot, i) {
        var active = i === index;
        dot.classList.toggle('is-active', active);
        if (active) { dot.setAttribute('aria-current', 'true'); }
        else { dot.removeAttribute('aria-current'); }
      });
    }

    function syncAria() {
      Array.prototype.forEach.call(slides, function (slide, i) {
        if (i === index) { slide.removeAttribute('aria-hidden'); }
        else { slide.setAttribute('aria-hidden', 'true'); }
      });
    }

    function loadSlide(i) {
      var slide = slides[i];
      if (slide.getAttribute('src')) {
        return slide.complete ? Promise.resolve()
          : new Promise(function (resolve) {
              slide.addEventListener('load', resolve, { once: true });
              slide.addEventListener('error', resolve, { once: true });
            });
      }
      return new Promise(function (resolve) {
        slide.addEventListener('load', resolve, { once: true });
        slide.addEventListener('error', resolve, { once: true });
        slide.src = slide.getAttribute('data-src');
      });
    }

    function canRun() {
      return inView && !hovered && !focused && !document.hidden;
    }

    function schedule() {
      if (timer) { clearTimeout(timer); timer = null; }
      if (!canRun()) { return; }
      timer = setTimeout(function () {
        show((index + 1) % slides.length);
      }, INTERVAL);
    }

    function show(target) {
      if (target === index) { schedule(); return; }
      if (switching || target < 0 || target >= slides.length) { return; }
      switching = true;
      loadSlide(target).then(function () {
        slides[index].classList.remove('is-active');
        slides[target].classList.add('is-active');
        index = target;
        caption(slides[index]);
        syncAria();
        updateDots();
        switching = false;
        schedule();
        loadSlide((index + 1) % slides.length);
      });
    }

    function setHover(value) {
      hovered = value;
      schedule();
    }

    function setFocus(value) {
      focused = value;
      schedule();
    }

    Array.prototype.forEach.call(slides, function (slide, i) {
      var dot = document.createElement('button');
      dot.type = 'button';
      dot.className = 'hero-dot' + (i === 0 ? ' is-active' : '');
      dot.setAttribute('aria-label', zh
        ? ('查看第 ' + (i + 1) + ' 张展示图')
        : ('Show image ' + (i + 1) + ' of ' + slides.length));
      dot.addEventListener('click', function (event) {
        show(i);
        // 鼠标点圆点后归还焦点，轮播继续；键盘操作仍保持暂停
        if (event.detail > 0) { dot.blur(); }
      });
      dotsWrap.appendChild(dot);
      dots.push(dot);
    });
    caption(slides[0]);
    syncAria();
    updateDots();

    hero.addEventListener('mouseenter', function () { setHover(true); });
    hero.addEventListener('mouseleave', function () { setHover(false); });
    hero.addEventListener('focusin', function () { setFocus(true); });
    hero.addEventListener('focusout', function (event) {
      if (!hero.contains(event.relatedTarget)) { setFocus(false); }
    });
    document.addEventListener('visibilitychange', schedule);
    if (window.IntersectionObserver) {
      var io = new IntersectionObserver(function (entries) {
        inView = entries[0].isIntersecting;
        schedule();
      }, { threshold: 0.05 });
      io.observe(hero);
    }
    schedule();
    // 延迟预载第二张，不拖慢首屏
    setTimeout(function () { loadSlide(1); }, 1200);
  })();

  // 问题反馈表单：AJAX 提交到 FormSubmit（仅维护者可见）；失败时提示用邮件兜底
  (function () {
    var form = document.getElementById('feedback-form');
    if (!form) { return; }
    var status = document.getElementById('feedback-status');
    var submit = document.getElementById('fb-submit');
    var endpoint = form.getAttribute('data-endpoint') || '';
    var sendingText = form.getAttribute('data-sending') || 'Sending…';
    var successText = form.getAttribute('data-success') || 'Sent.';
    var errorText = form.getAttribute('data-error') || 'Could not send.';
    var activationText = form.getAttribute('data-activation') || errorText;
    var subjectBase = form.getAttribute('data-subject') || 'XRD Toolkit feedback';

    var setStatus = function (text, cls) {
      status.textContent = text;
      status.className = 'feedback-status' + (cls ? ' ' + cls : '');
    };

    form.addEventListener('submit', function (event) {
      event.preventDefault();
      var payload = {};
      var fd = new FormData(form);
      fd.forEach(function (value, key) { payload[key] = value; });
      payload.message = String(payload.message || '').trim();
      payload.contact = String(payload.contact || '').trim();
      if (!payload.type || !payload.message) {
        setStatus(errorText, 'is-error');
        return;
      }
      payload._subject = subjectBase + ' — ' + payload.type;
      payload._template = 'table';
      payload._captcha = 'false';
      payload.page = window.location.href;

      if (!endpoint) { form.submit(); return; }

      submit.disabled = true;
      setStatus(sendingText, 'is-sending');
      fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'Accept': 'application/json' },
        body: JSON.stringify(payload)
      }).then(function (res) {
        return res.json().catch(function () { return { success: res.ok }; });
      }).then(function (data) {
        var ok = data && (data.success === true || data.success === 'true');
        if (!ok) {
          var msg = String((data && data.message) || '');
          // FormSubmit 首次使用需要邮箱激活：单独提示，不按普通失败处理
          if (/activat/i.test(msg)) {
            setStatus(activationText, 'is-error');
            return;
          }
          throw new Error(msg || 'submit failed');
        }
        form.reset();
        setStatus(successText, 'is-success');
      }).catch(function (err) {
        if (window.console && console.warn) { console.warn('feedback submit failed:', err); }
        setStatus(errorText, 'is-error');
      }).finally(function () {
        submit.disabled = false;
      });
    });
  })();
