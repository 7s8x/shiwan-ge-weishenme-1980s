/* 阅读辅助（ADHD 友好）—— 阅读器与静态书页共用。
   参照 Microsoft Immersive Reader / Chrome 阅读模式 / BeeLine Reader / W3C COGA：
   字体·字号·间距·栏宽可调，行聚焦窗口（固定或跟随光标），语义锚点着色，
   首尾相接的导引渐变，已读/未读淡化，主题与对比度，专注模式，朗读同步高亮。
   用法：SWHY_ASSIST.mount({ trigger, roots: () => [元素], scrollEl: () => 元素或window })
        SWHY_ASSIST.decorate(root, anchors)   // 渲染后给段落包语义锚点
        SWHY_ASSIST.refresh()                 // 宿主重排/换篇后调用 */
(function () {
  'use strict';
  var KEYS = {
    on: 'swhy-adhd', font: 'swhy-as-font', spacing: 'swhy-as-spacing', width: 'swhy-as-width',
    size: 'swhy-as-size', theme: 'swhy-as-theme', anchors: 'swhy-as-anchors', grad: 'swhy-as-gradient',
    fade: 'swhy-as-fade', line: 'swhy-as-line', cursor: 'swhy-as-cursor', focus: 'swhy-as-focus', rate: 'swhy-as-rate'
  };
  var S = { on: false, font: 'sans', spacing: 'wide', width: 'narrow', size: 'normal', theme: 'light',
            anchors: 1, grad: 'long', fade: 1, line: 0, cursor: 0, focus: 0, rate: 1 };
  var cfg = { roots: null, scrollEl: null, trigger: null };
  var panel = null, band = null, toastEl = null, toastT = null;
  var focusedP = null, lastY = 0, observed = false;
  var speakP = null, speakNode = null, speaking = false, paused = false, voices = [];
  var ticking = false, resizeT = null;
  var TRANS = /(但是|可是|不过|然而|因此|所以|因而|于是|总之|其实|原来|可见)/g;

  try {
    S.on = localStorage.getItem(KEYS.on) === '1';
    var g = function (k, d) { var v = localStorage.getItem(KEYS[k]); return v === null ? d : v; };
    S.font = g('font', 'sans'); S.spacing = g('spacing', 'wide'); S.width = g('width', 'narrow');
    S.size = g('size', 'normal'); S.theme = g('theme', 'light');
    S.anchors = g('anchors', '1') === '1' ? 1 : 0; S.grad = g('grad', 'long');
    S.fade = g('fade', '1') === '1' ? 1 : 0; S.line = +g('line', '0') || 0;
    S.cursor = g('cursor', '0') === '1' ? 1 : 0; S.focus = g('focus', '0') === '1' ? 1 : 0;
    S.rate = +g('rate', '1') || 1;
    // 迁移旧版键：阅读尺 → 3 行聚焦；沉浸长读 → 全部渐变
    var og = localStorage.getItem('swhy-adhd-guide'), oi = localStorage.getItem('swhy-adhd-immersive');
    if (og === 'ruler') S.line = 3;
    if (oi === '1' && localStorage.getItem(KEYS.grad) === null) S.grad = 'all';
  } catch (e) { /* 隐私模式等 */ }

  function store() {
    try { for (var k in KEYS) localStorage.setItem(KEYS[k], String(S[k])); } catch (e) { /* ignore */ }
  }
  function toast(msg) {
    if (!document.body) return;
    if (!toastEl) { toastEl = document.createElement('div'); toastEl.className = 'as-toast'; document.body.appendChild(toastEl); }
    toastEl.textContent = msg;
    toastEl.classList.add('show');
    clearTimeout(toastT);
    toastT = setTimeout(function () { toastEl.classList.remove('show'); }, 2800);
  }
  function roots() { try { return (cfg.roots ? cfg.roots() : []).filter(Boolean); } catch (e) { return []; } }
  function paras(root) { return [].slice.call((root || document).querySelectorAll('p')); }

  /* ---------- 段落文本与锚点包裹（拼音 ruby 结构安全） ---------- */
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
  function wrapRange(p, s, e, cls) {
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
    if (!over.length) return 0;
    var first = over[0], last = over[over.length - 1];
    var span = document.createElement('span');
    span.className = 'as-mark ' + cls;
    p.insertBefore(span, first);
    var cur = first;
    while (cur) {
      var nxt = cur.nextSibling;
      span.appendChild(cur);
      if (cur === last) break;
      cur = nxt;
    }
    return 1;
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
  /* anchors: 每段 {a:[琥珀], b:[深蓝]}；静态页从 <p data-anchors> 读取 */
  function decorate(root, anchors) {
    if (!root) return;
    var ps = paras(root);
    anchors = anchors || [];
    for (var pi = 0; pi < ps.length; pi++) {
      var p = ps[pi];
      if (p.getAttribute('data-as-done')) continue;
      p.setAttribute('data-as-done', '1');
      var an = anchors[pi] || null;
      if (!an && p.getAttribute('data-anchors')) { try { an = JSON.parse(p.getAttribute('data-anchors')); } catch (e) { an = null; } }
      if (!an || (!an.a && !an.b)) continue;
      var marks = [];
      var marked = function (s, e) { for (var k = 0; k < marks.length; k++) if (s < marks[k][1] && e > marks[k][0]) return true; return false; };
      var markText = function (str, cls) {
        if (!str || str.length < 2) return 0;
        var idx = 0;
        while (true) {
          var text = paraUnits(p).text;
          var i = text.indexOf(str, idx);
          if (i < 0) return 0;
          idx = i + str.length;
          if (marked(i, idx)) continue;
          wrapRange(p, i, idx, cls);
          marks.push([i, idx]);
          return 1;
        }
      };
      (an.a || []).slice(0, 3).forEach(function (str) { markText(str, 'as-mark--amber'); });
      var bc = 0;
      (an.b || []).slice(0, 3).forEach(function (str) { if (bc < 3) bc += markText(str, 'as-mark--blue'); });
    }
    observe(root);
  }

  /* ---------- 已读 / 未读淡化：当前段完整着色，之前纯灰，之后半透明 ---------- */
  function clearFade() {
    roots().forEach(function (r) { paras(r).forEach(function (p) { p.classList.remove('as-focus', 'as-read', 'as-unread'); }); });
    focusedP = null;
  }
  function setFocus(p) {
    var list = paras(p.closest('.content') || p.closest('.body') || p.parentNode);
    var idx = list.indexOf(p);
    if (idx < 0) return;
    for (var i = 0; i < list.length; i++) {
      list[i].classList.remove('as-focus', 'as-read', 'as-unread');
      list[i].classList.add(i === idx ? 'as-focus' : (i < idx ? 'as-read' : 'as-unread'));
    }
    focusedP = p;
  }
  function readingLine() {
    var vh = window.innerHeight || 800;
    var el = cfg.scrollEl ? cfg.scrollEl() : null;
    if (el && el !== window && el.getBoundingClientRect) {
      var r = el.getBoundingClientRect();
      return r.top + r.height * 0.4;
    }
    return vh * 0.38;
  }
  function focusNearest(force) {
    if (!(S.on && S.fade)) return;
    var line = readingLine(), pick = null, bd = 1e9;
    roots().forEach(function (r) {
      var rr = r.getBoundingClientRect();
      if (rr.bottom < 0 || rr.top > (window.innerHeight || 800)) return;
      paras(r).forEach(function (p) {
        var b = p.getBoundingClientRect();
        var d = (b.top <= line && b.bottom >= line) ? -1 : Math.min(Math.abs(b.top - line), Math.abs(b.bottom - line));
        if (d < bd) { bd = d; pick = p; }
      });
    });
    if (pick && (force || pick !== focusedP)) setFocus(pick);
  }

  /* ---------- 行聚焦窗口 ---------- */
  function lineHeightOf(p) {
    var c = p || (focusedP || (roots()[0] && paras(roots()[0])[0]));
    return c ? (parseFloat(getComputedStyle(c).lineHeight) || 44) : 44;
  }
  function moveBand(y) {
    if (!band) return;
    lastY = y || lastY;
    band.style.transform = 'translateY(' + Math.max(0, Math.round(lastY - band.offsetHeight / 2)) + 'px)';
  }
  function updateBand() {
    var show = S.on && S.line > 0;
    if (!band) return;
    if (!show) { band.classList.remove('show'); return; }
    var lh = lineHeightOf();
    band.style.height = Math.round(lh * S.line) + 'px';
    var mid = (window.innerHeight || 800) / 2;
    if (S.cursor && band.dataset.moved !== '1') lastY = mid;
    if (!S.cursor) lastY = mid;
    moveBand(lastY);
    band.classList.add('show');
  }

  /* ---------- BeeLine 式导引渐变：奇数行 A→B，偶数行 B→A，行末与下一行行首同色 ---------- */
  function gradColors() {
    if (S.theme === 'dark') return ['#a4b0bd', '#b0a3b6'];
    if (S.theme === 'paper') return ['#5f6470', '#71627a'];
    if (S.theme === 'contrast') return ['#000', '#222'];
    return ['#5b6672', '#6b6070'];
  }
  function gradEligible(p) {
    if (!(S.on && S.grad !== 'off')) return false;
    if (S.grad === 'all') return true;
    var lh = parseFloat(getComputedStyle(p).lineHeight) || 40;
    return p.getBoundingClientRect().height / lh > 5.35;
  }
  function paint(p, force) {
    if (!p || !S.on || S.grad === 'off') return;
    var cs = getComputedStyle(p);
    var lh = parseFloat(cs.lineHeight) || 40;
    var sig = S.theme + '|' + S.grad + '|' + Math.round(lh) + '|' + Math.round(p.getBoundingClientRect().width);
    if (!force && p.getAttribute('data-as-g') === sig) return;
    p.setAttribute('data-as-g', sig);
    if (!gradEligible(p)) { p.classList.remove('as-grad'); p.style.backgroundImage = 'none'; p.style.backgroundSize = ''; p.style.backgroundPosition = ''; return; }
    var n = Math.min(80, Math.max(1, Math.round(p.getBoundingClientRect().height / lh)));
    var c = gradColors(), imgs = [], sizes = [], pos = [];
    for (var i = 0; i < n; i++) {
      imgs.push(i % 2 ? 'linear-gradient(90deg,' + c[1] + ',' + c[0] + ')' : 'linear-gradient(90deg,' + c[0] + ',' + c[1] + ')');
      sizes.push('100% ' + lh + 'px');
      pos.push('0 ' + Math.round(i * lh) + 'px');
    }
    p.classList.add('as-grad');
    p.style.backgroundImage = imgs.join(',');
    p.style.backgroundSize = sizes.join(',');
    p.style.backgroundPosition = pos.join(',');
  }
  function paintVisible(force) {
    if (!S.on || S.grad === 'off') return;
    var vh = window.innerHeight || 800;
    roots().forEach(function (r) {
      var rr = r.getBoundingClientRect();
      if (rr.bottom < -200 || rr.top > vh + 200) return;
      paras(r).forEach(function (p) {
        var b = p.getBoundingClientRect();
        if (b.bottom > -200 && b.top < vh + 200) paint(p, force);
      });
    });
  }
  function clearGradients() {
    roots().forEach(function (r) { paras(r).forEach(function (p) {
      p.classList.remove('as-grad'); p.removeAttribute('data-as-g');
      p.style.backgroundImage = ''; p.style.backgroundSize = ''; p.style.backgroundPosition = '';
    }); });
  }
  var io = null;
  function observe(root) {
    if (!('IntersectionObserver' in window)) return;
    if (!io) io = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { if (en.isIntersecting) paint(en.target, false); });
    }, { rootMargin: '200px' });
    paras(root).forEach(function (p) { io.observe(p); });
  }

  /* ---------- 朗读：逐段朗读 + 字词同步高亮 ---------- */
  function pickVoice() {
    voices = window.speechSynthesis ? window.speechSynthesis.getVoices() : [];
    for (var i = 0; i < voices.length; i++) if (/^zh(-|_)?CN/i.test(voices[i].lang)) return voices[i];
    for (var j = 0; j < voices.length; j++) if (/^zh/i.test(voices[j].lang)) return voices[j];
    return null;
  }
  function clearSpeakMark() {
    if (speakNode) speakNode.classList.remove('as-speak');
    speakNode = null;
  }
  function nextP(p) {
    var list = paras(p.closest('.content') || p.closest('.body') || p.parentNode);
    return list[list.indexOf(p) + 1] || null;
  }
  function firstP() {
    var rs = roots();
    return rs.length ? paras(rs[0])[0] : null;
  }
  function highlightAt(p, idx) {
    var info = paraUnits(p), hit = null;
    for (var i = 0; i < info.units.length; i++) {
      if (info.units[i].start <= idx && idx < info.units[i].end) { hit = info.units[i].node; break; }
    }
    if (!hit || hit.nodeType !== 1) return;
    clearSpeakMark();
    hit.classList.add('as-speak');
    speakNode = hit;
  }
  function speakNext(p) {
    if (!p) { stopSpeak(); toast('本篇朗读完毕'); return; }
    var text = baseTextOf(p);
    if (!text) { speakNext(nextP(p)); return; }
    speakP = p;
    setFocus(p);
    try { p.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch (e) { /* ignore */ }
    var u = new SpeechSynthesisUtterance(text);
    u.lang = 'zh-CN';
    u.rate = S.rate;
    var v = pickVoice();
    if (v) u.voice = v;
    u.onboundary = function (ev) { highlightAt(p, ev.charIndex || 0); };
    u.onend = function () { clearSpeakMark(); speakNext(nextP(p)); };
    u.onerror = function (ev) {
      clearSpeakMark();
      if (ev.error !== 'interrupted' && ev.error !== 'canceled') speakNext(nextP(p));
    };
    window.speechSynthesis.speak(u);
  }
  function toggleSpeak() {
    if (!('speechSynthesis' in window) || typeof SpeechSynthesisUtterance === 'undefined') { toast('当前浏览器不支持语音朗读'); return; }
    if (speaking) {
      if (paused) { window.speechSynthesis.resume(); paused = false; }
      else { window.speechSynthesis.pause(); paused = true; }
      syncTts();
      return;
    }
    var start = (focusedP && focusedP.isConnected) ? focusedP : null;
    if (!start) {
      var line = readingLine(), bd = 1e9;
      roots().forEach(function (r) { paras(r).forEach(function (p) {
        var b = p.getBoundingClientRect();
        var d = Math.min(Math.abs(b.top - line), Math.abs(b.bottom - line));
        if (d < bd) { bd = d; start = p; }
      }); });
    }
    if (!start) { toast('没有可朗读的正文'); return; }
    speaking = true; paused = false;
    window.speechSynthesis.cancel();
    speakNext(start);
    syncTts();
  }
  function stopSpeak() {
    speaking = false; paused = false;
    clearSpeakMark();
    try { window.speechSynthesis && window.speechSynthesis.cancel(); } catch (e) { /* ignore */ }
    syncTts();
  }

  /* ---------- 面板 ---------- */
  var ROWS = [
    { k: 'font', t: '字体', o: [['sans', '黑体'], ['serif', '楷体']] },
    { k: 'size', t: '字号', o: [['normal', '标准'], ['large', '大'], ['xlarge', '特大']] },
    { k: 'spacing', t: '间距', o: [['standard', '标准'], ['wide', '宽松'], ['extra', '特宽']] },
    { k: 'width', t: '栏宽', o: [['narrow', '窄栏'], ['wide', '宽栏']] },
    { k: 'theme', t: '主题', o: [['light', '白'], ['paper', '米色'], ['dark', '夜间'], ['contrast', '高对比']] },
    { k: 'anchors', t: '语义锚点', o: [[1, '开'], [0, '关']] },
    { k: 'grad', t: '导引渐变', o: [['off', '关'], ['long', '长段'], ['all', '全部']] },
    { k: 'line', t: '行聚焦', o: [[0, '关'], [1, '1 行'], [3, '3 行'], [5, '5 行']] },
    { k: 'cursor', t: '聚焦方式', o: [[0, '固定居中'], [1, '跟随光标']], sub: true },
    { k: 'fade', t: '已读淡化', o: [[1, '开'], [0, '关']] },
    { k: 'focus', t: '专注模式', o: [[1, '开'], [0, '关']] }
  ];
  function val(k) { return S[k]; }
  function same(a, b) { return String(a) === String(b); }
  function buildPanel() {
    panel = document.createElement('div');
    panel.className = 'as-panel';
    panel.id = 'as-panel';
    panel.hidden = true;
    panel.innerHTML = '<div class="as-head"><b>阅读辅助</b><button class="as-close" aria-label="关闭">×</button></div>' +
      '<div class="as-master"><span>辅助模式</span><button data-k="on">开</button></div>' +
      '<div class="as-group">' +
      ROWS.map(function (r) {
        return '<div class="as-row' + (r.sub ? ' as-sub' : '') + '"' + (r.sub ? ' data-sub="' + r.k + '"' : '') + '><label>' + r.t +
          '</label><span class="as-seg">' + r.o.map(function (o) {
            return '<button data-k="' + r.k + '" data-v="' + o[0] + '">' + o[1] + '</button>';
          }).join('') + '</span></div>';
      }).join('') + '</div>' +
      '<div class="as-row as-tts"><label>朗读</label><span class="as-seg">' +
      '<button data-tts="play">▶ 播放</button><button data-tts="stop">■ 停止</button></span></div>' +
      '<div class="as-row as-sub"><label>语速</label><span class="as-seg">' +
      [[0.8, '0.8×'], [1, '1×'], [1.25, '1.25×']].map(function (o) {
        return '<button data-k="rate" data-v="' + o[0] + '">' + o[1] + '</button>';
      }).join('') + '</span></div>' +
      '<p class="as-note">行聚焦与跟随光标适合电脑；手机上建议用固定居中、点击段落切换聚焦。</p>';
    (document.body || document.documentElement).appendChild(panel);
    panel.querySelector('.as-close').onclick = function () { panel.hidden = true; };
    panel.addEventListener('click', function (e) {
      var b = e.target.closest('button');
      if (!b) return;
      e.stopPropagation();
      if (b.dataset.tts) { if (b.dataset.tts === 'play') toggleSpeak(); else stopSpeak(); return; }
      var k = b.dataset.k, v = b.dataset.v;
      if (k === 'on') { S.on = !S.on; if (!S.on) S.focus = 0; }
      else if (k === 'rate') S.rate = +v;
      else if (k === 'line' || k === 'anchors' || k === 'fade' || k === 'focus' || k === 'cursor') S[k] = +v;
      else S[k] = v;
      apply();
    });
    band = document.createElement('div');
    band.className = 'as-band';
    (document.body || document.documentElement).appendChild(band);
  }
  function syncPanel() {
    if (!panel) return;
    [].forEach.call(panel.querySelectorAll('.as-seg button, .as-master button'), function (b) {
      var k = b.dataset.k;
      if (!k) return;
      if (k === 'on') { b.textContent = S.on ? '开' : '关'; b.classList.toggle('on', S.on); return; }
      b.classList.toggle('on', same(val(k), b.dataset.v));
    });
    var sub = panel.querySelector('[data-sub="cursor"]');
    if (sub) sub.style.display = S.line > 0 ? '' : 'none';
    syncTts();
  }
  function syncTts() {
    if (!panel) return;
    var b = panel.querySelector('[data-tts="play"]');
    if (b) b.textContent = speaking ? (paused ? '▶ 继续' : '❚❚ 暂停') : '▶ 播放';
  }
  function apply() {
    var h = document.documentElement;
    h.dataset.assist = S.on ? '1' : '';
    h.dataset.asFont = S.font; h.dataset.asSpacing = S.spacing; h.dataset.asWidth = S.width;
    h.dataset.asSize = S.size; h.dataset.asTheme = S.theme;
    h.dataset.asAnchors = String(S.anchors); h.dataset.asGrad = S.grad; h.dataset.asFade = String(S.fade);
    h.dataset.asLine = String(S.line); h.dataset.asCursor = String(S.cursor); h.dataset.asFocus = String(S.focus);
    store();
    if (cfg.trigger) cfg.trigger.classList.toggle('on', S.on);
    var moreBtn = document.getElementById('btn-more');
    if (moreBtn) moreBtn.classList.toggle('has-on', S.on);
    if (!S.on) {
      clearFade(); clearGradients();
      if (band) band.classList.remove('show');
      if (speaking) stopSpeak();
    } else {
      roots().forEach(function (r) { paras(r).forEach(function (p) { p.removeAttribute('data-as-g'); }); });
      if (S.grad === 'off') clearGradients(); else paintVisible(true);
      if (S.fade) focusNearest(true); else clearFade();
      updateBand();
    }
    syncPanel();
  }
  function refresh() {
    if (speaking && speakP && !speakP.isConnected) stopSpeak();
    roots().forEach(function (r) { observe(r); });
    if (!S.on) return;
    roots().forEach(function (r) { paras(r).forEach(function (p) { p.removeAttribute('data-as-g'); }); });
    paintVisible(true);
    if (S.fade) focusNearest(true); else clearFade();
    updateBand();
  }
  function togglePanel() {
    if (!panel) return;
    panel.hidden = !panel.hidden;
    if (!panel.hidden) { refresh(); syncPanel(); }
  }
  function mount(o) {
    cfg = { roots: o.roots || cfg.roots, scrollEl: o.scrollEl || cfg.scrollEl, trigger: o.trigger || cfg.trigger };
    if (!panel) buildPanel();
    if (cfg.trigger) cfg.trigger.onclick = function (e) { e.stopPropagation(); togglePanel(); };
    document.addEventListener('pointermove', function (e) {
      if (S.on && S.line > 0 && S.cursor && band && band.classList.contains('show')) { band.dataset.moved = '1'; moveBand(e.clientY); }
    }, { passive: true });
    var sc = cfg.scrollEl ? cfg.scrollEl() : window;
    if (sc && sc.addEventListener) {
      sc.addEventListener('scroll', function () {
        if (ticking || !S.on) return;
        ticking = true;
        requestAnimationFrame(function () { ticking = false; focusNearest(false); paintVisible(false); });
      }, { passive: true });
    }
    window.addEventListener('resize', function () {
      clearTimeout(resizeT);
      resizeT = setTimeout(function () { if (S.on) { roots().forEach(function (r) { paras(r).forEach(function (p) { p.removeAttribute('data-as-g'); }); }); paintVisible(true); updateBand(); if (S.fade) focusNearest(true); } }, 160);
    });
    document.addEventListener('click', function (e) {
      if (e.target.closest('.as-panel')) return;
      if (!(S.on && S.fade)) return;
      if (e.target.closest('a') || e.target.closest('.site-bar') || e.target.closest('.topbar')) return;
      var sel = window.getSelection && window.getSelection().toString();
      if (sel) return;
      var p = e.target.closest('p');
      if (!p || !roots().some(function (r) { return r.contains(p); })) return;
      if (p === focusedP) clearFade(); else setFocus(p);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && panel && !panel.hidden) panel.hidden = true;
    });
    if (window.speechSynthesis) {
      pickVoice();
      window.speechSynthesis.onvoiceschanged = pickVoice;
    }
    apply();
  }

  window.SWHY_ASSIST = { mount: mount, decorate: decorate, refresh: refresh, togglePanel: togglePanel, toast: toast, state: S };
})();
