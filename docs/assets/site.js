/* XRD Toolkit 网站脚本：滚动效果、图片放大、语言切换与下载计数。 */
  (function () {
    // 导航滚动阴影
    var nav = document.getElementById('nav');
    var onScroll = function () {
      nav.classList.toggle('scrolled', window.scrollY > 8);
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

  // 语言切换：保留当前 section 锚点（两页的 id 相同）
  (function () {
    var links = document.querySelectorAll('a.lang');
    Array.prototype.forEach.call(links, function (link) {
      link.addEventListener('click', function () {
        if (window.location.hash) {
          link.href = link.href.split('#')[0] + window.location.hash;
        }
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
