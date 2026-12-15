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
    var assistBtn = $('button', 'site-more-btn', '辅助');
    assistBtn.title = '阅读辅助（ADHD 友好）：字体间距、行聚焦、语义着色、朗读';
    actions.appendChild(assistBtn);
    if (window.SWHY_ASSIST) {
      [].forEach.call(document.querySelectorAll('.body'), function (bodyEl) {
        SWHY_ASSIST.decorate(bodyEl, null);
      });
      SWHY_ASSIST.mount({
        trigger: assistBtn,
        roots: function () { return [].slice.call(document.querySelectorAll('.body')); },
        scrollEl: function () { return window; }
      });
    }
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
