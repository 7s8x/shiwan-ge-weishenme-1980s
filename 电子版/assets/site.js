/* 在线阅读增强层：粘性导航、篇目筛选与按册折叠、翻页快捷键、阅读进度。
   只增强屏幕浏览；打印时所有注入元素由 site.css 的 @media print 隐藏。 */
(function () {
  'use strict';
  if (!document.body || document.documentElement.classList.contains('site-on')) return;
  var script = document.currentScript;
  if (!script) return;
  var base = new URL('../', script.src);              // 电子版/
  var home = new URL('../index.html', base).href;    // 站点首页
  var reader = new URL('index.html', base).href;

  var tocs = [].slice.call(document.querySelectorAll('.toc'));
  var vols = [].slice.call(document.querySelectorAll('.vol'));
  var booktoc = document.querySelector('.booktoc');
  var bodyText = document.querySelector('.body');
  var isBook = !!booktoc;
  var isArticle = !!bodyText && !isBook;
  var isIndex = !isBook && !isArticle && tocs.length > 0;
  if (!isBook && !isArticle && !isIndex) return;

  document.documentElement.classList.add('site-on');
  var $ = function (tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  var link = function (text, href, cls) {
    var a = $('a', cls || 'site-link', text);
    if (href) a.href = href; else a.setAttribute('aria-disabled', 'true');
    return a;
  };

  /* 顶栏 */
  var bar = $('div', 'site-bar');
  var homeA = $('a', 'site-home', '首页');
  homeA.href = home;
  homeA.title = '返回首页';
  var crumb = $('span', 'site-crumb');
  var topMeta = document.querySelector('.top span');
  crumb.textContent = topMeta ? topMeta.textContent.trim() : document.title;
  var actions = $('div', 'site-actions');
  bar.appendChild(homeA); bar.appendChild(crumb); bar.appendChild(actions);
  document.body.insertBefore(bar, document.body.firstChild);

  var progress = $('div', 'site-progress');
  progress.appendChild($('i'));
  document.body.insertBefore(progress, document.body.firstChild);
  var toTop = $('button', 'site-top', '↑');
  toTop.title = '回到顶部';
  document.body.appendChild(toTop);

  /* 原页面右上角浮动按钮收进顶栏，避免压住页眉 */
  var ctrl = document.querySelector('.ctrl');
  function takeCtrl() {
    if (!ctrl) return;
    [].forEach.call(ctrl.querySelectorAll('button'), function (b) {
      if (/打印/.test(b.textContent)) { b.textContent = '打印'; b.title = '打印 / 另存为 PDF'; }
    });
    ctrl.className = 'site-ctrl';
    actions.appendChild(ctrl);
    ctrl = null;
  }

  var prevA = null, nextA = null, search = null, count = null, foldBtn = null, empty = null, themeBtn = null;

  /* 阅读主题：纸 / 白，记忆在本机 */
  var THEME_KEY = 'swhy-site-theme';
  var savedTheme = null;
  try { savedTheme = localStorage.getItem(THEME_KEY); } catch (e) { /* 隐私模式等 */ }
  function applyTheme(t) {
    document.documentElement.dataset.siteTheme = t;
    if (themeBtn) themeBtn.textContent = t === 'paper' ? '白' : '纸';
    try { localStorage.setItem(THEME_KEY, t); } catch (e) { /* ignore */ }
  }
  themeBtn = $('button', '', '');
  themeBtn.title = '切换纸色 / 白底阅读主题';
  themeBtn.onclick = function () {
    applyTheme(document.documentElement.dataset.siteTheme === 'paper' ? 'white' : 'paper');
  };
  applyTheme(savedTheme === 'paper' ? 'paper' : 'white');

  /* ADHD 友好阅读：无衬线排版优化 + 视觉引导（段落聚焦 / 阅读尺），与阅读器共用存储键 */
  var ADHD_KEY = 'swhy-adhd', GUIDE_KEY = 'swhy-adhd-guide';
  var adhd = { on: false, guide: 'off' };
  var adhdBtn = null, guideBtn = null, ruler = null, adhdMoreBtn = null, toastTimer = null;
  var GUIDE_LABELS = { off: '关', focus: '段落聚焦', ruler: '阅读尺' };
  try {
    adhd.on = localStorage.getItem(ADHD_KEY) === '1';
    var g0 = localStorage.getItem(GUIDE_KEY);
    adhd.guide = (g0 === 'focus' || g0 === 'ruler') ? g0 : 'off';
  } catch (e) { /* 隐私模式等 */ }
  function siteToast(msg) {
    var t = document.querySelector('.site-toast');
    if (!t) { t = $('div', 'site-toast'); document.body.appendChild(t); }
    t.textContent = msg;
    t.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { t.classList.remove('show'); }, 2800);
  }
  function ensureRuler() {
    if (ruler) return ruler;
    ruler = $('div', 'adhd-ruler');
    ruler.id = 'adhd-ruler';
    document.body.appendChild(ruler);
    return ruler;
  }
  function sizeRuler() {
    if (!ruler) return;
    var b = document.querySelector('.body');
    var lh = b ? parseFloat(getComputedStyle(b).lineHeight) || 50 : 50;
    ruler.style.height = Math.round(lh * 1.9) + 'px';
  }
  function moveRuler(y) {
    var el = ensureRuler();
    var h = el.offsetHeight || 100;
    el.style.transform = 'translateY(' + Math.max(0, Math.round(y - h / 2)) + 'px)';
    el.dataset.pos = '1';
    el.classList.toggle('show', adhd.guide === 'ruler');
  }
  function clearFocus() {
    [].forEach.call(document.querySelectorAll('.adhd-focus'), function (p) {
      p.classList.remove('adhd-focus');
    });
    document.body.classList.remove('adhd-has-focus');
  }
  function autoFocus() {
    var ps = document.querySelectorAll('.body p');
    if (!ps.length) return;
    var pick = null, vh = window.innerHeight || 800;
    for (var i = 0; i < ps.length; i++) {
      var r = ps[i].getBoundingClientRect();
      if (r.bottom > 90 && r.top < vh - 90) { pick = ps[i]; break; }
    }
    if (!pick) pick = ps[0];
    clearFocus();
    pick.classList.add('adhd-focus');
    document.body.classList.add('adhd-has-focus');
  }
  function applyGuide(g) {
    adhd.guide = (g === 'focus' || g === 'ruler') ? g : 'off';
    document.documentElement.dataset.adhdGuide = adhd.guide;
    if (adhd.guide !== 'focus') clearFocus();
    if (adhd.guide === 'ruler') {
      var el = ensureRuler();
      sizeRuler();
      if (!el.dataset.pos) moveRuler(window.innerHeight * 0.35);
      el.classList.add('show');
    } else if (ruler) {
      ruler.classList.remove('show');
    }
    if (adhd.guide === 'focus' && !document.querySelector('.adhd-focus')) autoFocus();
    if (guideBtn) {
      guideBtn.textContent = '视觉引导：' + GUIDE_LABELS[adhd.guide];
      guideBtn.classList.toggle('on', adhd.guide !== 'off');
    }
    try { localStorage.setItem(GUIDE_KEY, adhd.guide); } catch (e) { /* ignore */ }
  }
  function applyAdhd(on, keepGuide) {
    adhd.on = !!on;
    document.documentElement.dataset.adhd = adhd.on ? '1' : '';
    if (adhdBtn) {
      adhdBtn.textContent = 'ADHD 友好' + (adhd.on ? ' ✓' : '');
      adhdBtn.classList.toggle('on', adhd.on);
    }
    if (adhdMoreBtn) adhdMoreBtn.classList.toggle('on', adhd.on);
    if (!keepGuide) {
      if (!adhd.on) applyGuide('off');
      else if (adhd.guide === 'off') applyGuide('focus');
    }
    if (adhd.on && adhd.guide === 'focus' && !document.querySelector('.adhd-focus')) autoFocus();
    if (ruler) sizeRuler();
    try { localStorage.setItem(ADHD_KEY, adhd.on ? '1' : '0'); } catch (e) { /* ignore */ }
  }
  document.addEventListener('pointermove', function (e) {
    if (adhd.guide === 'ruler') moveRuler(e.clientY);
  }, { passive: true });
  document.addEventListener('click', function (e) {
    if (adhd.guide !== 'focus') return;
    if (e.target.closest('a') || e.target.closest('.site-bar')) return;
    var sel = window.getSelection && window.getSelection().toString();
    if (sel) return;
    var p = e.target.closest('.body p');
    if (!p) return;
    var was = p.classList.contains('adhd-focus');
    clearFocus();
    if (!was) { p.classList.add('adhd-focus'); document.body.classList.add('adhd-has-focus'); }
  });
  window.addEventListener('resize', function () { if (ruler) sizeRuler(); });

  if (isArticle || isBook) {
    if (isArticle) {
      var hrefs = { prev: '', next: '' };
      [].forEach.call(document.querySelectorAll('.foot a'), function (a) {
        if (/上一篇/.test(a.textContent)) hrefs.prev = a.href;
        if (/下一篇/.test(a.textContent)) hrefs.next = a.href;
      });
      actions.appendChild(link('目录', 'index.html'));
      prevA = link('', hrefs.prev);
      prevA.innerHTML = '←<span class="site-long"> 上一篇</span>';
      nextA = link('', hrefs.next);
      nextA.innerHTML = '<span class="site-long">下一篇 </span>→';
      actions.appendChild(prevA); actions.appendChild(nextA);
    } else {
      var toToc = $('button', '', '篇内目录');
      toToc.onclick = function () { booktoc.scrollIntoView({ behavior: 'smooth', block: 'start' }); };
      actions.appendChild(toToc);
      actions.appendChild(link('分册目录', 'index.html'));
    }
    actions.appendChild(themeBtn);
    takeCtrl();
    var adhdWrap = $('div', 'site-more-wrap');
    adhdMoreBtn = $('button', 'site-more-btn', 'ADHD');
    adhdMoreBtn.title = 'ADHD 友好阅读：排版优化与视觉引导';
    var adhdMore = adhdMoreBtn;
    var adhdMenu = $('div', 'site-more-menu');
    adhdBtn = $('button', '', 'ADHD 友好');
    guideBtn = $('button', '', '视觉引导：关');
    adhdBtn.onclick = function () {
      applyAdhd(!adhd.on);
      siteToast(adhd.on ? 'ADHD 友好已开启：无衬线大字、窄栏宽行距，当前段落已聚焦' : '已关闭 ADHD 友好');
    };
    guideBtn.onclick = function () {
      var order = ['off', 'focus', 'ruler'];
      applyGuide(order[(order.indexOf(adhd.guide) + 1) % 3]);
      if (adhd.guide === 'focus') siteToast('视觉引导：段落聚焦（点任意一段，其余变淡）');
      else if (adhd.guide === 'ruler') siteToast('视觉引导：阅读尺（移动鼠标或手指跟随）');
      else siteToast('视觉引导已关闭');
    };
    adhdMenu.appendChild(adhdBtn);
    adhdMenu.appendChild(guideBtn);
    adhdWrap.appendChild(adhdMore);
    adhdWrap.appendChild(adhdMenu);
    actions.appendChild(adhdWrap);
    adhdMore.onclick = function (e) {
      e.stopPropagation();
      adhdMenu.classList.toggle('open');
    };
    adhdMenu.addEventListener('click', function (e) {
      if (e.target.closest('button')) adhdMenu.classList.remove('open');
    });
    document.addEventListener('click', function () { adhdMenu.classList.remove('open'); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') adhdMenu.classList.remove('open'); });
    applyAdhd(adhd.on, true);
    applyGuide(adhd.guide);
  }

  if (isIndex) {
    search = $('input', 'site-search');
    search.type = 'search';
    search.placeholder = '筛选题目…（/ 键）';
    search.setAttribute('aria-label', '筛选篇目');
    count = $('span', 'site-count');
    actions.appendChild(search); actions.appendChild(count);
    if (vols.length) {
      document.documentElement.classList.add('site-index');
      foldBtn = $('button', '', '展开全部');
      actions.appendChild(foldBtn);
    }
    var readerLink = link('阅读器', reader);
    readerLink.classList.add('site-reader');
    actions.appendChild(readerLink);
    actions.appendChild(themeBtn);
    empty = $('div', 'site-empty', '没有匹配的篇目');
    empty.hidden = true;
    if (tocs.length) tocs[tocs.length - 1].parentNode.insertBefore(empty, tocs[tocs.length - 1].nextSibling);
  }

  /* 索引：按册折叠 + 即时筛选 */
  function applyFilter(q) {
    var total = 0, shown = 0;
    tocs.forEach(function (toc, idx) {
      var rows = toc.children, vis = 0;
      for (var i = 0; i < rows.length; i++) {
        var ok = !q || rows[i].textContent.indexOf(q) >= 0;
        rows[i].style.display = ok ? '' : 'none';
        if (ok) vis++;
      }
      total += rows.length; shown += vis;
      var vol = toc.previousElementSibling;
      if (vol && vol.classList && vol.classList.contains('vol')) {
        if (q) {
          vol.classList[vis ? 'remove' : 'add']('folded');
          vol.classList[vis ? 'remove' : 'add']('site-nohits');
        } else {
          vol.classList.remove('site-nohits');
          if (vol.dataset.open === '1' || idx === 0) vol.classList.remove('folded');
          else vol.classList.add('folded');
        }
      }
    });
    if (count) count.textContent = q ? ('匹配 ' + shown + ' / ' + total + ' 篇') : (total ? total + ' 篇' : '');
    if (empty) empty.hidden = !(q && shown === 0);
  }

  if (vols.length) {
    vols.forEach(function (vol, i) {
      if (i > 0) vol.classList.add('folded');
      vol.title = '点击展开 / 收起本册篇目';
      vol.addEventListener('click', function (e) {
        if (e.target.tagName === 'A') return;
        var folded = vol.classList.toggle('folded');
        vol.dataset.open = folded ? '' : '1';
      });
    });
    if (foldBtn) foldBtn.onclick = function () {
      var allOpen = foldBtn.textContent === '展开全部';
      vols.forEach(function (vol) {
        vol.classList[allOpen ? 'remove' : 'add']('folded');
        vol.dataset.open = allOpen ? '1' : '';
      });
      foldBtn.textContent = allOpen ? '收起全部' : '展开全部';
      if (!allOpen && search && search.value.trim()) { search.value = ''; applyFilter(''); }
    };
  }

  if (search) {
    var timer;
    var wasEmpty = true;
    search.addEventListener('input', function () {
      clearTimeout(timer);
      var q = this.value.trim();
      if (q && wasEmpty) window.scrollTo({ top: 0, behavior: 'smooth' });
      wasEmpty = !q;
      timer = setTimeout(function () { applyFilter(q); }, 90);
    });
    applyFilter('');
  }

  /* 阅读进度、回到顶部、快捷键 */
  var ticking = false;
  function onScroll() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(function () {
      var h = document.documentElement.scrollHeight - window.innerHeight;
      progress.firstChild.style.width = (h > 0 ? Math.min(100, window.scrollY / h * 100) : 0) + '%';
      toTop.classList.toggle('show', window.scrollY > 600);
      bar.classList.toggle('scrolled', window.scrollY > 8);
      ticking = false;
    });
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  window.addEventListener('resize', onScroll);
  onScroll();
  toTop.onclick = function () { window.scrollTo({ top: 0, behavior: 'smooth' }); };

  document.addEventListener('keydown', function (e) {
    var tag = (document.activeElement || {}).tagName;
    if (e.metaKey || e.ctrlKey || e.altKey || tag === 'INPUT' || tag === 'TEXTAREA') return;
    if (e.key === '/' && search) { e.preventDefault(); search.focus(); search.select(); return; }
    if (e.key === 'Escape' && search) {
      search.value = ''; applyFilter(''); search.blur(); return;
    }
    if (isArticle && e.key === 'ArrowLeft' && prevA && prevA.href) { e.preventDefault(); prevA.click(); }
    if (isArticle && e.key === 'ArrowRight' && nextA && nextA.href) { e.preventDefault(); nextA.click(); }
  });
})();
