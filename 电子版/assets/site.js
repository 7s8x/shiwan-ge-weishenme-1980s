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

  /* ADHD 友好阅读：无衬线排版优化 + 语义焦点着色 + 长段渐变 + 动态衰减，与阅读器共用存储键 */
  var ADHD_KEY = 'swhy-adhd', GUIDE_KEY = 'swhy-adhd-guide', IMM_KEY = 'swhy-adhd-immersive';
  var adhd = { on: false, guide: 'off', immersive: false };
  var adhdBtn = null, guideBtn = null, immBtn = null, ruler = null, adhdMoreBtn = null, toastTimer = null;
  var focusedP = null;
  var GUIDE_LABELS = { off: '关', focus: '段落聚焦', ruler: '阅读尺' };
  try {
    adhd.on = localStorage.getItem(ADHD_KEY) === '1';
    adhd.immersive = localStorage.getItem(IMM_KEY) === '1';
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
  /* ---------- 语义锚点：摘要结论/转折词（琥珀）、核心实体（深蓝） ---------- */
  function baseTextOf(node) {
    if (node.nodeType === 3) return node.nodeValue || '';
    if (node.nodeType !== 1) return '';
    var tag = node.tagName;
    if (tag === 'RT' || tag === 'WBR') return '';
    var s = '';
    for (var i = 0; i < node.childNodes.length; i++) s += baseTextOf(node.childNodes[i]);
    return s;
  }
  function paraUnits(p) {
    var units = [], text = '', pos = 0;
    for (var i = 0; i < p.childNodes.length; i++) {
      var n = p.childNodes[i];
      if (n.nodeType === 1 && (n.tagName === 'WBR' || n.tagName === 'RT')) continue;
      var t = baseTextOf(n);
      if (!t) continue;
      units.push({ node: n, start: pos, end: pos + t.length });
      text += t; pos += t.length;
    }
    return { text: text, units: units };
  }
  function wrapAdhdRange(p, s, e, cls) {
    var info = paraUnits(p), units = info.units, over = [];
    for (var i = 0; i < units.length; i++) {
      var u = units[i];
      if (u.end <= s || u.start >= e) continue;
      var node = u.node;
      if (node.nodeType === 3) {
        var a = Math.max(0, s - u.start), b = Math.min(node.nodeValue.length, e - u.start);
        if (a > 0) { node = node.splitText(a); b -= a; }
        if (b < node.nodeValue.length) node.splitText(b);
        over.push(node);
      } else {
        over.push(node);
      }
    }
    if (!over.length) return;
    var first = over[0], last = over[over.length - 1];
    var span = document.createElement('span');
    span.className = 'adhd-mark ' + cls;
    p.insertBefore(span, first);
    var cur = first;
    while (cur) {
      var nxt = cur.nextSibling;
      span.appendChild(cur);
      if (cur === last) break;
      cur = nxt;
    }
  }
  function conclusionClause(text, summary) {
    var s = String(summary || '').replace(/[。！？；，、\s…]+$/, '');
    if (s.length < 8) return null;
    var i = text.indexOf(s.slice(0, 24));
    if (i < 0) return null;
    var end = text.indexOf('。', i);
    var sent = text.slice(i, end > 0 ? end : i + s.length);
    var clauses = sent.split(/[，；：]/).filter(function (c) { return c.length >= 4; });
    if (!clauses.length) return null;
    var pick = null;
    for (var k = 0; k < clauses.length; k++) {
      if (/因为|由于|所以|因此|其实|原来|就是|是指|主要|靠|才能|就会|便能/.test(clauses[k])) { pick = clauses[k]; break; }
    }
    pick = pick || clauses[clauses.length - 1];
    return (pick.length >= 4 && pick.length <= 34) ? pick : null;
  }
  function decorateParagraphs(root, summary, terms, anchors) {
    if (!root) return;
    var ps = root.querySelectorAll('p');
    var sum = String(summary || '');
    var termList = [];
    (terms || []).forEach(function (t) {
      t = String(t || '').trim();
      if (t.length >= 2 && termList.indexOf(t) < 0) termList.push(t);
    });
    anchors = anchors || [];
    var TRANS = /(但是|可是|不过|然而|因此|所以|因而|于是|总之|其实|原来|可见)/g;
    for (var pi = 0; pi < ps.length; pi++) {
      var p = ps[pi];
      if (p.getAttribute('data-adhd-done')) continue;
      p.setAttribute('data-adhd-done', '1');
      var an = anchors[pi] || null;
      if (!an && p.getAttribute('data-anchors')) {
        try { an = JSON.parse(p.getAttribute('data-anchors')); } catch (e) { an = null; }
      }
      var marks = [];
      var marked = function (s, e) {
        for (var k = 0; k < marks.length; k++) if (s < marks[k][1] && e > marks[k][0]) return true;
        return false;
      };
      var info = paraUnits(p);
      var markText = function (str, cls) {
        if (!str || str.length < 2) return 0;
        var idx = 0;
        while (true) {
          info = paraUnits(p);
          var i = info.text.indexOf(str, idx);
          if (i < 0) return 0;
          idx = i + str.length;
          if (marked(i, idx)) continue;
          wrapAdhdRange(p, i, idx, cls);
          marks.push([i, idx]);
          return 1;
        }
      };
      var ambers = [], blues = [];
      if (an) {
        ambers = (an.a || []).slice(0, 3);
        blues = (an.b || []).slice(0, 3);
      } else {
        var cl = conclusionClause(info.text, sum);
        if (cl) ambers.push(cl);
        var m, cc = 0;
        while ((m = TRANS.exec(info.text)) && cc < 2) {
          var ts = m.index, te = ts + m[0].length;
          if (marked(ts, te)) continue;
          ambers.push(m[0]);
          cc++;
        }
        blues = termList.slice(0, 3);
      }
      ambers.forEach(function (str) { markText(str, 'adhd-mark--amber'); });
      var bc = 0;
      blues.forEach(function (str) { if (bc < 3) bc += markText(str, 'adhd-mark--blue'); });
    }
  }
  function markLongParagraphs() {
    [].forEach.call(document.querySelectorAll('.body p'), function (p) {
      var lh = parseFloat(getComputedStyle(p).lineHeight) || 40;
      var lines = p.getBoundingClientRect().height / lh;
      p.classList.toggle('adhd-long', lines > 5.35);
    });
  }

  function clearFocus() {
    [].forEach.call(document.querySelectorAll('.adhd-focus,.adhd-read,.adhd-unread'), function (p) {
      p.classList.remove('adhd-focus', 'adhd-read', 'adhd-unread');
    });
    focusedP = null;
    document.body.classList.remove('adhd-has-focus');
  }
  function setFocus(p) {
    var bodyEl = p.closest ? p.closest('.body') : null;
    var list = bodyEl ? [].slice.call(bodyEl.querySelectorAll('p')) : [];
    var idx = list.indexOf(p);
    if (idx < 0) return;
    for (var i = 0; i < list.length; i++) {
      list[i].classList.remove('adhd-focus', 'adhd-read', 'adhd-unread');
      list[i].classList.add(i === idx ? 'adhd-focus' : (i < idx ? 'adhd-read' : 'adhd-unread'));
    }
    focusedP = p;
    document.body.classList.add('adhd-has-focus');
  }
  function autoFocus() {
    var ps = document.querySelectorAll('.body p');
    if (!ps.length) return;
    var vh = window.innerHeight || 800;
    var line = vh * 0.38;
    var pick = null, bd = 1e9;
    for (var i = 0; i < ps.length; i++) {
      var r = ps[i].getBoundingClientRect();
      if (r.bottom < 8 || r.top > vh - 8) continue;
      var d = (r.top <= line && r.bottom >= line) ? -1 : Math.min(Math.abs(r.top - line), Math.abs(r.bottom - line));
      if (d < bd) { bd = d; pick = ps[i]; }
    }
    if (!pick) pick = ps[0];
    if (pick && pick !== focusedP) setFocus(pick);
  }
  function applyGuide(g) {
    adhd.guide = (g === 'focus' || g === 'ruler') ? g : 'off';
    document.documentElement.dataset.adhdGuide = adhd.guide;
    if (adhd.guide === 'off') clearFocus();
    if (adhd.guide === 'ruler') {
      var el = ensureRuler();
      sizeRuler();
      if (!el.dataset.pos) moveRuler(window.innerHeight * 0.35);
      el.classList.add('show');
    } else if (ruler) {
      ruler.classList.remove('show');
    }
    if (adhd.on && adhd.guide !== 'off' && !focusedP) autoFocus();
    if (guideBtn) {
      guideBtn.textContent = '视觉引导：' + GUIDE_LABELS[adhd.guide];
      guideBtn.classList.toggle('on', adhd.guide !== 'off');
    }
    try { localStorage.setItem(GUIDE_KEY, adhd.guide); } catch (e) { /* ignore */ }
    markLongParagraphs();
  }
  function applyImmersive(on) {
    adhd.immersive = !!on;
    document.documentElement.dataset.adhdImmersive = adhd.immersive ? '1' : '';
    if (immBtn) {
      immBtn.textContent = '沉浸长读：' + (adhd.immersive ? '开' : '关');
      immBtn.classList.toggle('on', adhd.immersive);
    }
    try { localStorage.setItem(IMM_KEY, adhd.immersive ? '1' : '0'); } catch (e) { /* ignore */ }
    markLongParagraphs();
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
    if (adhd.on && adhd.guide !== 'off' && !focusedP) autoFocus();
    if (ruler) sizeRuler();
    try { localStorage.setItem(ADHD_KEY, adhd.on ? '1' : '0'); } catch (e) { /* ignore */ }
    requestAnimationFrame(markLongParagraphs);
  }

  document.addEventListener('pointermove', function (e) {
    if (adhd.guide === 'ruler') moveRuler(e.clientY);
  }, { passive: true });
  document.addEventListener('click', function (e) {
    if (!adhd.on || adhd.guide === 'off') return;
    if (e.target.closest('a') || e.target.closest('.site-bar')) return;
    var sel = window.getSelection && window.getSelection().toString();
    if (sel) return;
    var p = e.target.closest('.body p');
    if (!p) return;
    if (p === focusedP) clearFocus(); else setFocus(p);
  });
  var tickingF = false;
  window.addEventListener('scroll', function () {
    if (tickingF) return;
    tickingF = true;
    requestAnimationFrame(function () {
      tickingF = false;
      if (adhd.on && adhd.guide !== 'off') autoFocus();
    });
  }, { passive: true });
  window.addEventListener('resize', function () {
    if (ruler) sizeRuler();
    markLongParagraphs();
  });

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
    immBtn = $('button', '', '沉浸长读：关');
    adhdBtn.onclick = function () {
      applyAdhd(!adhd.on);
      siteToast(adhd.on ? 'ADHD 友好已开启：语义焦点着色 + 已读/未读动态衰减' : '已关闭 ADHD 友好');
    };
    guideBtn.onclick = function () {
      var order = ['off', 'focus', 'ruler'];
      applyGuide(order[(order.indexOf(adhd.guide) + 1) % 3]);
      if (adhd.guide === 'focus') siteToast('视觉引导：段落聚焦（滚动或点段落，其余变淡）');
      else if (adhd.guide === 'ruler') siteToast('视觉引导：阅读尺（移动鼠标或手指跟随）');
      else siteToast('视觉引导已关闭');
    };
    immBtn.onclick = function () {
      applyImmersive(!adhd.immersive);
      if (adhd.immersive && !adhd.on) applyAdhd(true);
      siteToast(adhd.immersive ? '沉浸长读已开启：基础文字叠加微弱灰蓝→灰紫渐变' : '沉浸长读已关闭');
    };
    adhdMenu.appendChild(adhdBtn);
    adhdMenu.appendChild(guideBtn);
    adhdMenu.appendChild(immBtn);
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
    [].forEach.call(document.querySelectorAll('.body'), function (bodyEl) {
      var art = bodyEl.closest ? bodyEl.closest('.article') : null;
      var card = (art && art.querySelector('.card')) || document.querySelector('.card');
      var sumEl = card ? card.querySelector('p') : null;
      var tags = card ? [].slice.call(card.querySelectorAll('.tag')) : [];
      decorateParagraphs(bodyEl, sumEl ? sumEl.textContent : '', tags.map(function (t) { return t.textContent; }));
    });
    applyAdhd(adhd.on, true);
    applyImmersive(adhd.immersive);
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
