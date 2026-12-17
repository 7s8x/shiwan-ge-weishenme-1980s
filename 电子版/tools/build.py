#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 OCR 缓存生成《十万个为什么》电子版数据。
用法：python3 tools/build.py
  构建 tools/pipeline.json 中列出、且 OCR 已完成（220dpi）的所有册，并合入 corrections/ 下的修正。
依赖：.work/ocr（tools/ocr_all.py 生成）、.work/vendor（pypinyin；可选 jieba，用于摘要/核心概念/关联章节的准确提取，缺失时回退旧算法）。
"""
import argparse, collections, difflib, glob, json, logging, math, os, re, sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
WORK = APP / '.work'
CACHE = WORK / 'ocr'
OUT = APP / 'data'
CORR = APP / 'corrections'
PIPELINE = APP / 'tools' / 'pipeline.json'
sys.path.insert(0, str(WORK / 'vendor'))
from pypinyin import pinyin, Style
try:
    import jieba
    import jieba.posseg as pseg
    jieba.setLogLevel(logging.WARNING)
    _HAS_JIEBA = True
except Exception:  # 未安装 jieba 时回退到旧的启发式逻辑
    jieba = pseg = None
    _HAS_JIEBA = False


def vol_key(stem):
    return stem.split('》')[-1]


def pipeline_conf():
    return json.loads(PIPELINE.read_text())


def ocr_meta(stem):
    f = CACHE / stem / 'meta.json'
    return json.loads(f.read_text()) if f.exists() else {}


def ocr_ready(stem):
    m = ocr_meta(stem)
    return bool(m.get('complete')) and m.get('dpi', 0) >= pipeline_conf().get('min_dpi', 200)


def read_corr(stem, kind):
    f = CORR / vol_key(stem) / f'{kind}.json'
    return json.loads(f.read_text()) if f.exists() else {}

DOTS = re.compile(r'[•·．.]+')
LEADER = re.compile(r'(?:[•·．]{2,}|\.{3,})')  # 目录点线，避免把正文里的小数点/序号当成目录
CJK = re.compile(r'[\u4e00-\u9fff]')
CJK_RUN = re.compile(r'[\u4e00-\u9fff]+')
FIX = [
    ('旳', '的'), ('約', '的'), ('钓', '的'), ('洙', '沫'), ('屆', '爬'),
    ('売', '壳'), ('蜈松', '蜈蚣'), ('逃遲', '逃避'), ('相隅', '相隔'),
    ('相很', '相隔'), ('螂蛛', '蜘蛛'), ('会被蛇', '会被蛀'), ('愁霸', '称霸'),
    ('舍物', '食物'), ('好蝣', '蜉蝣'), ('稍子', '箱子'), ('鱗', '鳞'),
    ('鮭', '鲢'), ('動', '动'), ('圓', ''), ('頁', ''), ('・', ''),
]
# 目录 OCR 成批误识的数学符号/数字：固化误识篇名→正确篇名，保证换机器重建可复现
TOC_TITLE_FIX = [
    ('十一x：＝这些符号是怎样来的', '＋－×÷＝这些符号是怎样来的'),
    ('|吨木头和｜吨铁，哪一个重', '1吨木头和1吨铁，哪一个重'),
    ('一＝0吗', '1＝0吗'),
    ('01和010是一样的吗', '0.1和0.10是一样的吗'),  # 目录点线清洗会吃掉小数点
    ('为什么｜不算素数', '为什么1不算素数'),
    ('为什么四个连续数相乘再加！，就是一个完全平方数', '为什么四个连续数相乘再加1，就是一个完全平方数'),
    ('为什么｜会等于2，错在哪里', '为什么1会等于2，错在哪里'),
    ('怎样计算222', '怎样计算2²²'),
    ('为什么在虚数里要采用で作单位', '为什么在虚数里要采用i作单位'),
    ('怎样判断一个数能不能被2、3、5、9或|1整除', '怎样判断一个数能不能被2、3、5、9或11整除'),
    ('从I加到n再返回加到I的数怎样速算', '从1加到n再返回加到1的数怎样速算'),
    ('为什么直径增大|倍，球的体积就增大到8倍', '为什么直径增大1倍，球的体积就增大到8倍'),
    ('最初是怎样计算1+元十g+76+', '最初是怎样计算1+1/4+1/9+1/16+……的'),
    ('光什么说鱼类是两栖类的祖先', '为什么说鱼类是两栖类的祖先'),
    ('为什么说海绵动物是原始多细胞动多', '为什么说海绵动物是原始的多细胞动物'),
    ('多细胞动物是怎样来', '多细胞动物是怎样来的'),
    ('O的意义是不是表示没有…', '0的意义是不是表示没有'),
    ('为什么罗马数字没有O', '为什么罗马数字没有0'),
]
TITLE_FIX = FIX + [('动约', '动物'), ('小虫子是怎样到琥珀里去明', '小虫子是怎样到琥珀里去的'),
                   ('螺売', '螺壳'), ('到琥珀里去明', '到琥珀里去的')] + TOC_TITLE_FIX
# 高频漏字/误识：只做有把握的局部修补
FIX_RE = [
    (r'螃蟹鳃', '螃蟹的鳃'), (r'[—–−]样', '一样'), (r'坚硬头', '坚硬的头'),
    (r'水里时候', '水里的时候'), (r'水[！!]1溶解氧', '水里溶解的氧'),
    (r'水丝\s*溶解', '水里溶解'), (r'上面两侧：', '上面的两侧；'),
    (r'自色', '白色'), (r'自沫', '白沫'), (r'两例', '两侧'), (r'個匐', '匍匐'),
    (r'己经', '已经'), (r'漂穆', '漂移'), (r'松软鳃', '松软的鳃'),
]


def postfix(s):
    for pat, rep in FIX_RE:
        s = re.sub(pat, rep, s)
    return s


def clean(s, title=False):
    for a, b in (TITLE_FIX if title else FIX):
        s = s.replace(a, b)
    s = re.sub(r'\s+', '', s)
    if not title:
        s = postfix(s)
    if title:
        return s.strip('，,、；;：:•·.。！？?()"“”‘’ ')
    return s.strip('，,、：:•·. ')


def vol_meta(stem, all_stems):
    subj, part = re.match(r'《十万个为什么》(.+)_([12])', stem).groups()
    has_pair = any(re.match(r'《十万个为什么》' + re.escape(subj) + r'_(%s)' % ('2' if part == '1' else '1') + r'$', s) for s in all_stems)
    name = subj + ('（上）' if part == '1' else '（下）') if has_pair else subj
    return {'id': stem, 'name': name, 'subject': subj, 'part': part, 'pdf': stem + '.pdf'}


def load_pages(stem, use_toc_hi=True):
    pages = {}
    for f in glob.glob(str(CACHE / stem / 'chunks' / '*.json')):
        pages.update({int(k): v for k, v in json.loads(Path(f).read_text()).items()})
    f = CACHE / stem / 'toc_hi.json'
    if use_toc_hi and f.exists():
        pages.update({int(k): v for k, v in json.loads(f.read_text()).items()})
    return pages


def toc_pages(pages):
    def dots(pg):
        return sum(1 for y, x, h, t in pages.get(pg, []) if LEADER.search(t) and 0.15 < y < 0.9)
    hits = [pg for pg, lines in pages.items() if dots(pg) >= 5 and pg < 40]
    if not hits:
        return []
    a, b = min(hits), max(hits)
    # 最后一页目录的点线行可能只有 5～7 条，从已知目录页向两侧延伸补齐
    while a - 1 >= 1 and dots(a - 1) >= 3:
        a -= 1
    while b + 1 < 40 and dots(b + 1) >= 3:
        b += 1
    return [p for p in range(a, b + 1) if dots(p) >= 3]


def parse_toc(pages, tocpgs):
    entries = []
    for pg in tocpgs:
        rows = sorted(pages[pg], key=lambda r: (r[0], r[1]))
        nums = []
        for y, x, h, t in rows:
            if x > 0.6 and len(DOTS.sub('', t)) <= 8:
                ms = re.findall(r'\d{1,3}', t)
                if ms:
                    nums.append([y, int(ms[-1]), False])
        titles = []
        for r in rows:
            y, x, h, t = r
            if not (x < 0.45 and 0.1 < y < 0.88):
                continue
            s = DOTS.sub(' ', t).strip()
            s = re.sub(r'\s+', '', s)
            m = re.search(r'(\d{1,3})$', s)
            inline = int(m.group(1)) if m else None
            s = re.sub(r'\d{1,3}$', '', s) if m else s
            if len(clean(s, True)) < 4:
                continue
            titles.append({'y': y, 's': s, 'inline': inline, 'n': None, 'dy': 0})
        for t in titles:
            if t['inline'] is not None:
                t['n'] = t['inline']
                continue
            best = None
            for nu in nums:
                d = nu[0] - t['y']
                if -0.010 <= d <= 0.048 and (best is None or abs(d) < best[0]):
                    best = (abs(d), nu)
            if best:
                t['n'] = best[1][1]; t['dy'] = best[1][0] - t['y']; best[1][2] = True
        for t in titles:
            if t['n'] is None:
                continue
            s = t['s']
            if t['dy'] > 0.02:
                for y, x, h, tt in rows:
                    if t['y'] + 0.005 < y < t['y'] + t['dy'] + 0.012 and x < 0.5:
                        extra = clean(DOTS.sub('', tt), True)
                        extra = re.sub(r'\d{1,3}$', '', extra)
                        if 1 <= len(extra) <= 22:
                            s += extra
            title = clean(s, True)
            if len(title) < 4 or title.isdigit():
                continue
            entries.append([title, t['n'], pg])
    out, last = [], -1
    for t, n, pg in entries:
        if n <= last or n > 400 or (out and t == out[-1][0]):
            continue
        out.append([t, n, pg]); last = n
    return out


def _toc_title_rows(pages, tp):
    out = []
    for pg in tp:
        for y, x, h, t in sorted(pages[pg], key=lambda r: (r[0], r[1])):
            if x < 0.45 and 0.1 < y < 0.88:
                s = re.sub(r'\s+', '', DOTS.sub(' ', t))
                s = re.sub(r'\d{1,3}$', '', s)
                s = clean(s, True)
                if len(s) >= 4:
                    out.append(s)
    return out


def _body_title_candidates(pages, off, maxp):
    import statistics
    out = []
    for pg, rows in pages.items():
        printed = pg - off
        if printed < 1 or printed > maxp:
            continue
        hs = [r[2] for r in rows if r[1] <= 0.7 and 0.1 < r[0] < 0.88 and r[2] > 0.0185]
        med = statistics.median(hs) if hs else 0.025
        xs = [r[1] for r in rows if r[1] <= 0.7 and 0.1 < r[0] < 0.88]
        lo = min(xs) if xs else 0.1
        for y, x, h, t in rows:
            z = DOTS.sub('', t).strip()
            if (0.1 < y < 0.88 and x > max(0.19, lo + 0.04) and h >= max(med * 1.02, 0.025)
                    and 6 <= len(z) <= 34 and z.endswith(('？', '?')) and '。' not in z):
                out.append((printed, z))
    return out


def catalog_entries(stem, pages=None):
    """目录条目 = 目录页解析结果 + 用正文篇名补齐漏掉页码的目录标题。
    扫描件有些目录页右侧页码列太淡，整列漏识别；这里把「有标题、没页码」的条目
    与正文里居中的篇名行配对，从正文页反推印刷页码，保证目录与正文共用同一套条目。
    """
    pages = pages if pages is not None else load_pages(stem)
    tp = toc_pages(pages)
    base = [[TOC_FIX.get((stem, t), t), n, pg] for t, n, pg in parse_toc(pages, tp)]
    off = offset_of(pages)
    maxp = max(pages) - off
    got = [t for t, _, _ in base]
    unmatched = [z for z in _toc_title_rows(pages, tp)
                 if not any(difflib.SequenceMatcher(None, z, g).ratio() >= 0.78 for g in got)]
    if not unmatched:
        return base
    bt = _body_title_candidates(pages, off, maxp)
    best = {}
    for z in unmatched:
        r, pg, _ = max(((difflib.SequenceMatcher(None, z, b).ratio(), pg, b) for pg, b in bt),
                       default=(0, 0, ''))
        if r < 0.68 or pg < 1 or pg > maxp:
            continue
        if pg not in best or r > best[pg][0]:
            best[pg] = (r, z)
    for pg, (r, z) in best.items():
        if any(abs(n - pg) <= 2 and difflib.SequenceMatcher(None, z, t).ratio() >= 0.6
               for t, n, _ in base):
            continue
        base.append([z, pg, tp[0] if tp else 0])
    base.sort(key=lambda e: (e[1], e[2]))
    out, last = [], -1
    for t, n, pg in base:
        if n <= last or n > 400 or (out and t == out[-1][0]):
            continue
        out.append([t, n, pg]); last = n
    return out


def offset_of(pages):
    c = collections.Counter()
    for pg, lines in pages.items():
        for y, x, h, t in lines:
            s = DOTS.sub('', t).strip()
            if y > 0.82 and re.fullmatch(r'\d{1,3}', s) and (x < 0.3 or x > 0.7):
                c[pg - int(s)] += 1
    return c.most_common(1)[0][0] if c else 14


def offset_stats(pages):
    c = collections.Counter()
    for pg, lines in pages.items():
        for y, x, h, t in lines:
            s = DOTS.sub('', t).strip()
            if y > 0.82 and re.fullmatch(r'\d{1,3}', s) and (x < 0.3 or x > 0.7):
                c[pg - int(s)] += 1
    tot = sum(c.values())
    return (c.most_common(1)[0][1] / tot) if tot else 0.0, tot


def display_title(t):
    return t if t.endswith(('？', '?', '！')) else t + '？'


def concept_scores(text, concepts):
    sc = collections.Counter()
    for c in concepts:
        for k in c['keys']:
            n = text.count(k)
            if n:
                sc[c['id']] += n * min(len(k), 3)
    return sc


def topics_of(title, body, concepts):
    scored = collections.Counter()
    for cid, s in concept_scores(title, concepts).items():
        scored[cid] += s * 5
    for cid, s in concept_scores(body[:600], concepts).items():
        scored[cid] += min(s, 5)
    return [cid for cid, _ in scored.most_common(4) if scored[cid] >= 4]


PY_FIX = {'萎': 'wěi'}  # pypinyin 把「萎」误读成 wēi，原书注音为 wěi
# 词组级读音覆写：pypinyin 短语词典把多音字读错处，以原书〔〕注音或词义为准
# 前半是原书注音可考的字，后半是「的哥/上声/叫化子」等短语词典误命中
PHRASE_PY = {
    '海蜇': 'hǎi zhé', '螫': 'zhē', '嘬': 'zuō', '蜚蠊': 'fěi lián',
    '鮟鱇': 'ān kāng', '魟': 'gōng', '嘌呤': 'piāo lǐng',
    '桃脯': 'táo fǔ', '杏脯': 'xìng fǔ', '蛤贝': 'gé bèi', '拶': 'zǎn',
    '的哥': 'de gē', '的士': 'de shì', '叫化学': 'jiào huà xué',
    '上声音': 'shàng shēng yīn', '尾部': 'wěi bù', '乘凉': 'chéng liáng',
    '乘数': 'chéng shù', '供应': 'gōng yìng', '供观': 'gōng guān',
    '供驾': 'gōng jià', '大黄鱼': 'dà huáng yú', '压板': 'yā bǎn',
    '和了': 'hé liǎo', '和花': 'hé huā', '和寄': 'hé jì',
    '别看': 'bié kàn', '多看': 'duō kàn', '剪刀把': 'jiǎn dāo bǎ',
    '等差': 'děng chā', '公差': 'gōng chā', '差不多': 'chà bù duō',
    '差异': 'chā yì', '做奇': 'zuò jī', '虾蛤': 'xiā gé',
}
# 目录 OCR 把引号后的问号认错：以重排本目录为准补回后引号
TOC_FIX = {
    ('《十万个为什么》物理_1', '为什么说，“小洞不补，大洞吃苦'): '为什么说，“小洞不补，大洞吃苦”',
}
# 个别篇的署名被同页插图标注抢占（原页署名为张德颐）
AUTHOR_FIX = {('《十万个为什么》植物_1', 3): '张德颐'}
# OCR 整段塌陷 / 篇末尾行缺失的篇目：以重排本 PDF 真文字层按原书段落缩进整篇补回（强模型核对后固定）
TEXT_FIX = {
    ('《十万个为什么》物理_2', 13): [
        "当锅里的水达到沸点的时候，就会产生蒸气，蒸气往水面上升的时候变成了气泡。这些气泡很容易破掉，不会积聚起来，所以水煮沸了，不容易溢出来。",
        "你可别看煮饭烧粥是件小事，它们却是一系列的物理和化学变化的结果。米里的主要成分是淀粉，当锅里的粥烧开的时候，米和水溶在一起，变成了热的淀粉糊，增加了液体的粘度和表面张力，因此当蒸气从粥中跑出来的时候，气泡外面就包了一层淀粉的膜，成了泡沫，这种由粘性的淀粉膜形成的泡沫具有较大的表面张力，不容易破灭；由于往上升的蒸气越来越多，产生的泡沫也越聚越高，当它们升到锅子边缘时，就溢出锅外了。",
    ],
    ('《十万个为什么》物理_2', 17): [
        "你煮过肉吗？在你第一次煮肉时，一定很心急，把火拼命地烧旺，结果是火越大越不容易煮烂。有经验的妈妈这时会告诉你：只要把锅盖盖紧，用小火，让锅内微微沸腾着，肉就会很快地煮烂了。",
        "这里，妈妈也许只凭着她的经验，但是你能不能用学过的知识讲出它的道理来呢？",
        "肉被煮了以后，慢慢地就融化出",
        "脂肪——油，先是薄薄的一层油盖着",
        "水面，渐渐地油层变厚。如果这时用",
        "大火烧，锅内的肉汤翻滚，吐出大量",
        "蒸汽，油都被挤到锅的四周去了，这",
        "样肉就很难煮烂了。",
        "你知道，水在100℃要沸腾，会产生大量的水蒸气。沸腾以后再给水增加热量，温度仍停留在100℃，不再上升，而锅中的水却慢慢地少了。原来平时水分子互相之间抱得很紧，不会轻易挣脱出水面。当水沸腾以后，连续烧下去时，这多出的热量就大大地帮助了水分子挣脱开周围水分子对它的束缚，而飞出水面成为自由自在的水蒸气了。这时，烧得越厉害汽化的水分子越多；也就是说，大量的热量被水分子汽化而消耗了、带走了，锅中并没有多得到热量，当然肉也不容易煮烂。",
        "如果用小火烧肉，不让锅里出现汤面翻腾，而只是微微地沸腾，这时候整个汤面被越来越厚的油层盖着。由于这层油保护，汤内热量不易散失，温度就能慢慢增高，甚至可以比烧得翻腾时的温度高得多，因此肉也就比较容易煮烂。",
        "我们不是有过这样的经验吗，如果",
        "汤面油很多，看上去虽然一点汽也不冒，",
        "好象不烫，但是你千万不要冒冒失失地",
        "去喝上一大口，不然嘴巴会烫痛的。因此在喝油汤的时候，必须小心地稍稍搅动一下汤面，或是吹一吹，让蒸汽跑掉一些，再慢慢地喝。",
    ],
    ('《十万个为什么》物理_2', 30): [
        "井水是冬暖夏凉。这是什么道理？难道它会自动调节温度？",
        "其实，井水的温度并没有多大的变化，变化得厉害的倒是地面上的温度。井水冬暖夏凉，这只是相对于地面上的温度来说的，决不是冬天井水的温度比夏天高。",
        "地球表面直接受到日晒和气流的影响，气温变化很大，夏天总是比冬天热得多，夜间总是比白天冷一些。地下的泥土不能直接从大气中吸热，也不能直接向大气中散热，泥土传热又很慢，因此地下温度的变化总是落后于地面。越是在地下深处，这种落后现象越显著。",
        "井水是聚集在地下深处的水，它的温度同地下深处泥土的温度差不多。夏季太阳一出，地面温度很快上升，但地下温度总是升得不那么快，这时井水的温度总比地面上空气的温度来得低，我们摸起来就觉得它特别凉。冬季寒风一起，地面温度很快下降，地下温度却降得不那么快，这时井水的温度也就比地面上空气的温度来得高。因而产生了井水冬暖夏凉的感觉。",
        "如果我们用温度计量一量，就会发现在较浅的土井里，井水的温度也是夏天比冬天高的，不过它的变化没有地面上温度的变化那么大，一般只差三四度；而地面上冬夏的温度却相差几十度。",
        "不但井水有冬暖夏凉之感，地窖也同样有此感觉。冬季利用地窖存储水果、蔬菜可以防冻，夏季利用地窖存储水果、蔬菜可以防腐。在城市的街道下面，埋设着自来水管，即使在滴水成冰的严冬，也不会冻结。但是，露出地面的水管，就必须用稻草包扎起来，否则就会冻结，甚至把水管胀裂。",
    ],
    ('《十万个为什么》物理_2', 39): [
        "在自然界里，1万米深海的压力大约是1000大气压；地心压力大约是350万大气压；太阳中心压力又比地心压力大10万倍。",
        "可是你知道一个大气压有多大？它约等于在1平方米的面积上堆满1万公斤东西的重量。",
        "人类为了获得高的压力作过不少努力。在二十世纪头10年，已经得到了3000大气压，1914年得到了12000大气压，1935年得到了8万大气压，1940年得到了10万大气压。而现在，生产中已经应用50万大气压。压力的",
        "500最新纪录是万大气压！",
        "人类如此热心地追求更高的压力，难道只是为了打破纪录吗？不，高压特别是超高压，已成为改造自然、改造物质的一种新的巨大的力量。",
        "在自然界里，物质的性质有一些是很好的，有一些不是人们所满意的。大理石虽然很漂亮，但可惜太脆弱了，经不起什么打击；钢材虽然很硬，但又太重了。怎样才能根据人们的意愿任意地改变物质的特性呢？这可以说是人类长期以来的理想。自从超高压出现以后，这个理想才逐步被实现了。人们用超高压改造金属，得到了很大的成功。金属经过拉丝以后，表面的坚固性增加了，但变得很脆。为了消除这个拉丝以后留下的毛病，就要退火，但退过火后，又大大地损失了坚固性，这真是难以两全的事。怎么办呢？把拉丝工作放在超高压的监视之下来进行吧。果然，8000用个大气压压出来的铝丝，强度比在通常大气压下所拉出来的铝丝大一倍，而没有变脆。用5万个大气压压过的铍，要比非常坚硬的铬还坚硬，在30万大气压下，纯铁的坚固性要提高几万倍。不仅金属很听压力的话，就是非金属也是如此，象大理石、岩盐等这些很脆的材料，放在2～2.5万大气压的液体中处理一下，能失去脆性，而变得特别坚固了。",
        "为什么在超高压下，物质的强度增加了，脆性也减小了呢？",
        "平时，物质的分子与分子之间，原子与原子之间，都不是紧挨着的，彼此都有一定的距离。可是在超高压下，不仅物质的分子被压得更近了，而且，连原子之间的距离，也被压缩了，因而使原子之间的吸引力加强，抵抗外界拉力的能力提高。同时，物质内部也常有一些肉眼看不见的裂纹，这是脆性物质的致命的“内患”，一旦遇到外界有什么破坏力量，它就会真的被破坏。受到超高压压过的物质，这种裂纹被压得合在一起了，“内患”没有了，物质也就变得强而有力了。",
    ],
    ('《十万个为什么》物理_2', 40): [
        "白色的太阳光是由七种色光组成的复色光，这点科学常识，在今天连小学生都懂得。然而，在三个世纪以前，甚至连赫赫有名的科学家们也不曾觉察哩！",
        "是谁？又是怎样把这个秘密揭开的呢？",
        "1666年，英国科学家牛顿为了改进问世不久的天文望远镜，他努力研究光通过各种形状玻璃的种种特性。一天，他在一间暗室中，仅让一束阳光射进室内，在这束光前进的途中放上一块三棱镜，用来察看阳光通过棱镜的情况。",
        "事情竟然发生得如此意外，这束光通过棱镜后，向镜底屈折了一个角度，在墙上构成了一条绚丽无比的七色光带，依次是红、橙、黄、绿、蓝、靛、紫，就象雨后天晴横跨在天际的彩虹一样。",
        "牛顿经过多次细密的实验和分析，他下了断语：白色的太阳光是一个由多种色光组成的大家庭。他首次揭开了蒙在阳光脸上的白面纱，认清了它的真面目。",
        "太阳光透过三棱镜为什么会生成七色光带呢？",
        "这是因为光从一种媒质进入另一媒质时，要产生折射的缘故。",
        "当阳光从空气射入三棱镜，又由三棱镜射出到空气，经过两次折射，改变了它原来的方向，向棱镜的另一面偏转了一个角度，这个角度叫偏转角。偏转角的大小是与棱镜的形状和光的颜色（或光的波长）有密切关系的。阳光一经过三棱镜，不同波长的光，折射出来的方向也就不一样了。红色光的波长最长，偏转角最小，其次是橙、黄、绿、蓝、靛，而紫色光的波长最短，偏转角最大。你看，这与牛顿实验结果不正好完全相符吗？紫色光偏转得最厉害，位于最右边，红色光偏转得最小，位于最左边，于是形成了红、橙、黄、绿、蓝、靛、紫七色连续分布的光带。",
        "三棱镜是玻璃，窗玻璃也是玻璃，为什么窗玻璃就不能使阳光分解成七色光带呢？",
        "这是因为窗玻璃是由一块两个平行平面所构成的玻璃板，光透过它时，虽也经过两次折射，但它仅能作一平行的位移，并不改变光的原来方向。既然光没有产生偏转，那么，各种颜色的光就朝一致的方向折射出来，因此不能把阳光分解成七色光带，它仍然是一束白色光。",
    ],
    ('《十万个为什么》物理_2', 47): [
        "俄罗斯的一位画家列宾，在晚年的时候常责怪自己为什么早年总把人物的脸画得很黄，为什么蓝色和紫色的颜料总是用得太少？据说有一次，他的一幅画在展览馆里被人戳破了，后来画面虽经修补得天衣无缝，但画面上被戳破处的人物面部，原来的着色已经褪去，因此展览馆请列宾重新添色。",
        "可是，人们的希望落空了。被列宾重新着色过的这幅画，竟然比不修补还要糟。人物的脸变得蓝中透紫，跟原来的差得太远了，而列宾自己却非常欣赏。事后，人们只得把列宾画过的地方统统抹去，请别的画家根据复制品尽量恢复原画的本色。",
        "请问，这画上颜色的秘密到底在什么地方呢？难道说，是画家列宾对于着色的爱好变了吗？不是的，原来是光线和他的眼睛欺骗了他。其他各国画家在晚年时也有人蒙受过这种欺骗哩。",
        "人的眼球是由透明的水晶体构成的，对于透明体——例如玻璃来说，它的颜色是由通过它的光线的颜色来决定的，红玻璃允许红光通过，所以就是红色的了。",
        "可是，人到了晚年，眼球的水晶体就慢慢变黄了，也就是说，它此时较多地允许黄光、红光通过，而对蓝光、紫光要挡驾了。",
        "所以晚年的列宾在画画时，总觉得画面太黄了，而嫌蓝色、紫色颜料用得太少，恨不得把蓝色、紫色颜料都涂上去才好。",
        "同样一幅画，在白天和晚上看起来颜色也不一样，白天我们看时，颜色很鲜艳，但在晚上电灯光下再看时，竟变得又暗又黄了。这秘密又在什么地方呢？",
        "这回不是眼球欺骗我们，而是电灯光在欺骗我们。",
        "因为不透明东西的颜色，是从它身上所反射回来的光线的颜色所决定的。一块蓝布之所以蓝，是由于有蓝色光从它上面反射回来的缘故。可是电灯光里，最多的是红光，其次是橙光、黄光，而蓝光、紫光少得可怜；这就使晚上看画时，虽然画面上有不少可以反射蓝光、紫光的颜料，但是由于照射上去和反射回来的蓝光、紫光都很少，我们看起来就觉得暗淡发黄，不象在阳光下那样鲜艳活泼。",
    ],
    ('《十万个为什么》物理_2', 48): [
        "你会摄影吗？或者你常常看到人家摄影吧？为什么有时候要在镜头前面加一块有色玻璃？",
        "这片加在镜头前面的有色玻璃叫做滤色镜。因为不同颜色的玻璃吸收的光和允许通过的光是不同的，把滤色镜加在镜头前，能使照出的照片给人以真实的或特殊效果的感觉。如果用黄色玻璃加在镜头前，蓝天中的白云就特别清晰。原来青色、蓝色在底片中感光特别灵敏，会使照片中的这一部分特别明亮，而黄玻璃却能大量地吸收由蓝天和别处散射来的青光、蓝光，不让它们通过，这就使得照片中青蓝色部分变暗，突出了别的部分，例如白云的轮廓。如果用红玻璃，由于红玻璃能大量地吸收绿光和蓝光，使照片中蓝天和绿树变为深暗色，得到了如同在月光下照的像那种特殊效果了。",
        "谁要想把照片拍得更好，谁就要很好地熟悉一下光的性能。",
    ],
    ('《十万个为什么》物理_2', 49): [
        "珠穆朗玛峰海拔8848.13米，是高山之最，地球之巅，它象从我国西藏高原伸出的一把利剑，直刺青天！“天下无难事，只要肯登攀”。我国登山运动员发扬无",
        "19601975高不攀、无坚不摧的英雄气概，在年和年先后两次把鲜艳的五星红旗插上珠峰之巅。",
        "登山运动员在攀登高山时，都要戴一副黑眼镜，这是为什么呢？这是为了保护眼睛。",
        "原来，高山上的太阳光的辐射特别强烈，因为高山上的空气很稀薄，到8000米的高空，空气只有地面的三分之一左右；另外，高山空气洁净，尘埃极少，阳光的辐射没有阻碍，如入无人之境。在海拔4000～5000米以上的高山上，山坡和峰巅大都积聚了千年不化的皑皑白雪。再往上去，更是冰峰雪岭，银海茫茫。白色的东西，反射光线的本领特别强。在一无遮蔽的雪坡或雪峰上，白雪简直毫不客气地把强烈的阳光反射出来。",
        "阳光里包含着大量的紫外线和红外线。高山上既然阳光辐射特别强烈，紫外线和红外线自然也随之而增加。眼睛是人体最灵敏的感光器官，强烈的紫外线和红外线照射在眼睛的视网膜上，能灼伤视网膜的视觉细胞，引起视力减退，严重的甚至完全失明，医学上叫做雪盲。",
        "因此攀登高山的运动员，为了保护眼睛，必须戴一副特制的墨镜。这种墨镜的镜片不是普通的玻璃，而是在玻璃里加入了能够吸收红外线和紫外线的氧化铁和氧化钴。这两种化学药物混在一起后，使制成的玻璃呈黑色。墨镜正是用这种特制玻璃配起来的。",
    ],
    ('《十万个为什么》物理_2', 54): [
        "一双又旧又脏的皮鞋，只要把灰尘擦掉，涂上皮鞋油，仔仔细细地擦一擦，就会变得又亮又好看了。皮鞋涂上油，越擦越亮的经验我们都有的，可就是很少去想一想它的道理。",
        "原来光线照到任何平面上都是要反射的，假如这个平面是光滑的，那么就能在一定的方向看到很强的反光，感到很亮。也许你要问：“为什么在墙壁、桌子这一类物体的表面上，就看不到很强的反光呢？”",
        "墙壁、桌子等物体的外表面并不是真正光滑的。你拿个放大镜来看一下，就会发现这些物体的表面都是粗糙的、高低不平的。粗糙的表面也要反光，不过它是分散地向四面八方乱反射，而不是集中地向一定的方向反射，因此我们就看不到强烈的、发亮的反射光了。",
        "皮鞋的表面，也不是很光滑的，如果是脏的皮鞋，当然更加不平了，这样它就不能使光线集中在一定的方向反射，所以看上去就不发亮。涂鞋油的目的，是叫油里面的微小颗粒填到皮鞋表面低洼的地方去，使它变得很平。正好皮鞋油有一种渗透的本领，它能填入每一小孔。这样再用布一擦，让油涂得更匀，皮鞋表面不平的现象就很小了，光线朝着某一方向反射的能力也就加强。所以皮鞋涂上油后，会越擦越亮。",
    ],
    ('《十万个为什么》物理_2', 55): [
        "房间里的墙壁粉刷成什么颜色或花纹，不仅为了美观，而且也应该考虑到光线问题。",
        "白色反光很强，把天花板涂成白色，在白天会把太阳光反射下来，在晚上能把灯光反射下来，使房间更明亮，而对人的眼睛没有什么影响，因为人总不会一直抬着头朝天棚看的。",
        "那么为什么四面的墙壁最好不涂成白色呢？这是因为四壁在我们的视野之中，不论你坐着或站着，向左向右或向前向后看，眼睛都要接触到。假如把四壁也涂成白色，那么照在白墙壁上的阳光或灯光，就会很强烈地反射到人的眼睛里来，使人感到耀眼。这样对人的眼睛是不利的。",
        "大家都有这样的体验：在比较强烈的太阳光下面看书、看报，或是多站一会，眼睛会感到很吃力，就是这个道理。因此，房间四周的墙壁最好涂成淡蓝色、米黄色或是浅绿色；它们反射出来的光比白色光弱得多，不会产生耀眼的现象。",
    ],
    ('《十万个为什么》物理_2', 56): [
        "在农村田野里，如果一时迷失方向，可以从农村的住房来判断方向，因为我国绝大部分农村的住房是朝南的。朝南的房屋，可以比朝其他方向的房屋在一天里有更多的时间照到太阳光。对人们来说，多照太阳光是卫生和健康的重要因素，它不仅可以杀菌消毒，而且还可以促进人体的新陈代谢作用。",
        "工厂的厂房，需要有充足的光线，这就需要多开窗户，但是它并不需要阳光直射，因为一般车间往往温度已很高，再加上阳光照射，会使温度过高。同时，直射的阳光，射到机器上就会发生反光，使工人的眼睛受到刺激，损坏眼睛，影响生产。怎样才能使车间里既明亮，又不使阳光直射进去呢？有一个很好的办法，那就是把窗户朝北开。有些比较高大的厂房，窗户都是开在比较高的地方，这也是为了避免阳光的直射。",
    ],
    ('《十万个为什么》物理_2', 57): [
        "在寂静的晚上，有时候，空中有好几条探照灯的光线，划破了黑夜的长空，交叉地移动着，一忽儿，银光的一端又结成团，真可说是蔚为壮观！你有没有想到：探照灯的光线为什么能够平行地照射出来？",
        "原来探照灯的外壳，都是做成象碗的形状，这种形状叫做抛物面。它的内壁涂得非常光亮，使灯光照在内壁上，能够很好地反射出去。而且灯泡正是装在这个抛物面的焦点上。这样，从灯泡发射出来的光线，照到内壁后再反射出去时，这些光线，就能比较平行地照射出去了。",
        "由于灯泡的发光区域不可能都",
        "在焦点上，或者抛物面做得不十分正",
        "确时，光线就不能很好平行地照射出",
        "去。手电筒的光线不能平行直射，就",
        "是这个原因。探照灯做得比较精确，",
        "所以它的灯光能平行地照射出去。",
    ],
    ('《十万个为什么》物理_2', 60): [
        "在今天，想要看电影或电视，那是十分方便的事。或许正是这个原因，幻灯的名声一落千丈，仿佛已经到了退休告终的时候了。其实不然，它在学校、工厂和农村，还是一位十分得力的宣传员。",
        "幻灯机的构造并不复杂，打开匣子你就会看到：前面的镜头是一块凸透镜，后面有一个很亮的光源，插幻灯片的框子就在透镜和光源之间，并且必须装在透镜的焦距和两倍焦距之间。为什么非要安装在这个地方，不可以在焦距以内或两倍焦距以外呢？这是由幻灯机的用途和透镜的特性决定的。",
        "幻灯机的用途，就是要使幻灯片上的画面变成很大很大的实像，放映在远处银幕上供观赏。画片若放在焦距以内，这样由画片来的光线经过透镜，你就休想在银幕上得到画面，而从幕那侧朝画片看，倒会看到一个放大了的像，不过这像是虚的，这正是放大镜工作的状况；若把画片放在两倍焦距以外的地方，那么在银幕上只能得到缩小了的倒像。你看，这又恰是照相机工作时的情景，怎能用来放映幻灯呢？根据透镜成像有可逆的特点，要想在远处得到一个放大的实像，画片就不得不放在焦距和两倍焦距之间了。画面要想放多大，只消调整一下画片的位置就行。不过，这时远处银幕上的像是倒立的呀！",
        "谁也不习惯看倒像，那该怎么办呢？你一定会抢着回答：“让幻灯片倒插！”",
        "对！幻灯片一定要倒插，其奥秘就在这里。",
        "一般幻灯片都是用玻璃或赛璐珞软片绘制的，这不仅易损坏，而且制作也较难。因此，又有人设计了一种叫反射式的幻灯机，它可以把不透明的图片、书报、彩画等直接放映到银幕上去，供大家观赏。",
    ],
    ('《十万个为什么》物理_2', 64): [
        "欲穷千里目，更上一层楼。只有这样，视野才能开阔，远山近水方能统统收入眼底。可是，在电影院里看电影，银幕只有5～6米高，7～8米宽，况且，离观众座位还那么远。为了弥补普通电影画面小、视野窄的缺陷，人们把银幕放宽拉长了，这就是现在的宽银幕电影。",
        "宽银幕电影的银幕比普通电影的银幕放宽了一倍多。看宽银幕电影，观众的视野开阔多了，映现的画面看起来既清晰又逼真。",
        "但是，你别以为只要把普通电影的银幕加加宽，就可以放映宽银幕电影了。要是那样的话，电影的画面一定模糊一片，人物景致变得奇形怪状，这样的电影还有谁要看呢？",
        "宽银幕电影除了要把银幕放宽以外，还必须让银幕做成中间向后凹，左右两边伸向前面的圆弧形。",
        "为什么宽银幕要做成这样的形状呢？",
        "我们不妨先在纸上画一个等腰三角形。如果电影放映机就放在等腰三角形的顶角上，底边不正是银幕吗？等腰三角形的高（即中线）比腰来得短些。如果你画的等腰三角形，底边不太长的话，它的中线和腰的长度之差并不显著。可是你让这个三角形的底边向两旁延长，那么这个三角形的腰和中线的长度之差就大了。从这里你就不难理解为什么宽银幕和普通银幕的形状要做得不同了。",
        "普通电影，银幕不大，从放映机射出的光到银幕中部和边缘的距离差别不大，光线没有什么显著的强弱差异，银幕上的画面自然清晰。宽银幕有十几米宽，要是跟普通银幕一样做成平面的，那么投射到银幕中部和边缘部分的光线因为通过距离的长短有显著差别，中部和边部不能同时聚焦，画面就会模糊不清。把宽银幕做成弧形，就像以三角形顶点为中心，以中线长度为半径画的圆弧，中部和两侧都能同时聚焦了。在这样的弧形银幕上放映宽银幕电影，银幕上各处的画面就一样清晰了。",
    ],
    ('《十万个为什么》物理_1', 4): [
        "在你们的文具盒里，默默地躺着一把木头或透明塑料的直尺，尺面上印着一条条的刻线。",
        "尺面上的一小格是1毫米，十小格为1厘米，100厘米等于1米长。",
        "米制单位，是现在国际上通用的长度单位。",
        "为什么要有严密而统一的长度单位呢？",
        "举个例子来说，在工厂里，一台复杂的机器，零件不下几千个；要想把几千个零件装配成一台能运转正常的机器，在制造和检验时，必须使用各种测量的工具，保证零件尺寸的精确度。如果没有统一的长度单位，这个工作是没法完成的。",
        "要把一个零件的尺寸量得很精确，这件事情是并不简单的。别的不说，几千年来，人们为了寻找到一把标准的尺子，就花了不少的劳动。",
        "古代各国都有自己的长度单位，而且各个朝代还时时在变化。多变的尺子，给制造精密的机器带来了不少的困难。",
        "十八世纪工业革命后，科学技术迅速发展，迫使科学家去寻找能保持经久不变的国际统一长度标准。",
        "当时的科学家，认为地球的大小是不变的。1790年，法国科学界测量了地球子午线，提出把从赤道经过巴黎到北极的子午线的一千万分之一作为长度标准，称为1“米”。人们根据这个长度用铂制成了第一根标准米尺。",
        "1889年，国际度量会议上正式通过，按照第一根标准米尺的长度，用铂铱合金制成了一把截面为X形的米尺，把它作为国际长度标准。这根国际标准米尺珍藏在巴黎国际度量衡局。各国复制的标准米尺，规定要定期送往巴黎，与这根国际标准米尺核对。",
        "可是，科学家、工程师对这把珍贵的米尺并不感到完全满意。第一，这根米尺太娇弱，为了保持精确度，必须终年放在恒温的房间里，不能让阳光直接照射，如果外界变化一个大气压，它就会伸缩万分之二毫米。第二，铂铱合金仍不可避免有热胀冷缩的现象，这就很难满足今天很多精密零件的测量，它们常常要求精确到千分之几甚至万分之几毫米。譬如，宇宙飞船里导向仪表的零件，如有毫厘之差，就会造成航行时的“千里之失”。第三，金属制造的尺，成年累月，终不免要腐蚀、损坏；如果国际标准米尺损坏后，再要制造一把和原来一模一样的米尺，那可是办不到的。",
        "近代物理学家研究光的本质时，发现光是以波浪般的形式向前运动的。不同颜色的光有不同的波长，而且极为稳定，用光的波长作为长度标准，有无可比拟的优越性。因此，1960年10月在第11届国际度量会议上，正式确定米的标准长度，等于氪在真空中所发射的橙色光波波长的1650763.73倍。",
        "科学的进步永无止境，提高长度测量精度的工作还将继续下去。",
    ],
    ('《十万个为什么》物理_1', 5): [
        "在运动会的100米短跑比赛中，经常发生这样的事情：两个运动员几乎同时跑到终点，计时的秒表上指示着相同的时间，就连经验丰富的终点裁判员，也不能一下断定究竟谁是第一名，因为领先者仅以一肩之差，超前了百分之几秒的时间撞上了终点线。",
        "在科学研究工作中，有时候也会遇到很多瞬息万变的高速运动过程，依赖人的眼睛是无法观察仔细的。",
        "有没有办法把短暂的瞬间放大呢？",
        "如果你看过《美的旋律》这部体育纪录片，一定不会忘记那些令人神往的“慢动作”。体操健儿的矫健奔放的表演，一下子变得那么轻逸、缓慢。我们可以清清楚楚地看到他们是怎样跃起、空翻、侧身旋转，最后又平平稳稳地落地。每一个细小动作都是完成得那么稳健而又准确。这真是一次“美的享受”。",
        "普通的摄影机每秒钟拍摄24张，放映时也用相同的速度，我们看到影片中的动",
        "240作自然如常。如果摄影时每秒钟拍摄张，放映时仍用每秒24张的速度，那么一切动作都会变得缓慢了——时间被放大了10倍。",
        "提高摄影机的拍摄速度，时间的放大倍数可以更大。一架每秒拍摄200000张的高速摄影机，它1秒钟所拍摄的胶卷，用普通电影放映机来放映，可以足足放映2小时1刻钟，等于将时间放大了约8200倍。在科学实验中，这种高速摄影机，就被用于详尽地观察和分析火箭、导弹发射后的加速度、飞行方向的稳定性、多弹头分导和溅落过程及爆炸范围，研究提高导弹的飞行性能、命中率和杀伤能力。除了军事技术和空间科学外，高速摄影现在广泛运用于高能物理、化学、生物、医学及工农业等科研工作中。",
        "近代化的运动场上，在田径比赛时，我们已经可以看到高速摄影机在跑道的终点线旁默默地工作着。",
        "现在人们已经创造出每秒钟可以拍摄1亿张照片的超高速摄影机——放大时间400万倍。可惜它还是不能满足核物理学家的要求，无法用它来记录经过加速器加速后的高速粒子的运动过程。“欲穷千里目”，看来还需“更上一层楼”。",
    ],}

def syllables(s):
    out = []
    for run in CJK_RUN.findall(s):
        pys = [PY_FIX.get(ch, py[0]) for ch, py in zip(run, pinyin(run, style=Style.TONE, heteronym=False))]
        for phrase, reading in PHRASE_PY.items():
            k, new = run.find(phrase), reading.split()
            while k >= 0:
                pys[k:k + len(new)] = new
                k = run.find(phrase, k + 1)
        out.extend(pys)
    return ' '.join(out)


def common_chars():
    s = set()
    for b1 in range(0xB0, 0xD8):
        for b2 in range(0xA1, 0xFF):
            try:
                s.add(bytes([b1, b2]).decode('gb2312'))
            except UnicodeDecodeError:
                pass
    return s


STOP_TITLE = set('''什么 为什么 怎样 怎么样 怎么 如何 哪些 哪个 哪里 哪儿 是不是 能不能 有没有 可以 能够
应该 需要 可能 已经 还是 只是 这样 那样 时候 地方 东西 人们 我们 他们 这个 那个 一个 一种 许多
很多 非常 十分 一般 通常 常常 经常 总是 有时 有时候 因为 所以 如果 就是 但是 而且 或者 不过
虽然 然后 于是 因此 由于 其实 原来 现在 知道 觉得 认为 表示 说明 发现 利用 进行 产生 变成 成为
叫做 称为 属于 具有 没有 不是 不能 不会 不用 起来 出来 下来 上来 过去 过来 有些 有的 之一 等等
怎么回事 一回事 能测 是从 人会 结在 好像 好象'''.split())
LIGHT_WORDS = set('''是 有 会 能 要 说 来 去 到 在 用 做 使 让 把 被 给 对 从 向 与 和 及 或 而 但 却 就 也 都
还 又 才 只 不 没 很 最 更 比 再 为 以 之 其 这 那 它 他 她 我 你 们 时 后 前 中 里 上 下 内 外 面 边 头
知道 看到 看见 发现 利用 表示 说明 认为 需要 应该 可能 可以 能够 进行 产生 变成 成为 开始 出现 存在
发生 得到 处理 形成 变化'''.split())
ALLOW_SINGLE = set('''冰水声电光热风气力盐糖油酒醋茶药血骨牙眼耳鼻舌手脚脑心肺肝胃肠皮毛根叶花果种土石沙泥
金铁铜钢煤纸布丝棉米豆菜瓜肉鱼虾蟹蜂蛋奶鸟虫蛇兽树草苗木竹''')
GENERIC_VERBS = set('坏 来 去 有 是 说 做 用 到 成 生 变 看 听 想 要 能 会'.split())


def title_keywords(title):
    """题目里的实词：[{'text','weight'}]，供摘要打分与核心概念提取。"""
    out = []
    if not _HAS_JIEBA:
        for w in re.findall(r'[\u4e00-\u9fff]{2,4}', title):
            if w not in STOP_TITLE and w not in [x['text'] for x in out]:
                out.append({'text': w, 'weight': 2.4})
        return out
    for w, f in pseg.cut(title):
        if not re.search(r'[\u4e00-\u9fff]', w) or w in STOP_TITLE:
            continue
        if len(w) == 1:
            if w in ALLOW_SINGLE and f == 'n':
                out.append({'text': w, 'weight': 1.2})
            continue
        if f.startswith('n') or f in ('vn', 'an', 'a', 'v'):
            if any(x['text'] == w for x in out):
                continue
            out.append({'text': w, 'weight': 2.4})
    return out


def _summary_fallback(title, paras):
    text = ''.join(paras)[:3000]
    sents = [s.strip() for s in re.split(r'[。！？；]', text)
             if 10 <= len(s.strip()) <= 90 and s.count('“') == s.count('”')
             and not s.startswith(('，', '、', '：', '；'))]
    if not sents:
        return '本篇讲「' + display_title(title) + '」，答案就藏在正文里。'
    kws = set(re.findall(r'[\u4e00-\u9fff]{2,4}', title))
    best, bs = None, -1
    for s in sents:
        if difflib.SequenceMatcher(None, s, title).ratio() > 0.55:
            continue
        score = sum(1 for k in kws if k in s) * 2
        score += sum(1 for w in ('原来', '因为', '由于', '这是', '所以', '因此', '其实', '就', '主要', '靠', '是') if w in s)
        score -= abs(len(s) - 42) / 25
        if score > bs:
            best, bs = s, score
    s = best or sents[0]
    if len(s) > 76:
        cut = s.rfind('，', 0, 76)
        s = s[:cut if cut > 30 else 74] + '…'
    return s + '。'


def summary_of(title, paras, key=None):
    """从正文挑选一句最像「答案」的句子作知识导读摘要。"""
    if not _HAS_JIEBA:
        return _summary_fallback(title, paras)
    kws = title_keywords(title)
    tclean = re.sub(r'[^\u4e00-\u9fff]', '', title)
    is_how = bool(re.search(r'怎样|怎么|如何|方法', title))
    is_def = bool(re.search(r'什么是|什么叫|是什么|什么叫作|是哪|是指', title))
    cands = []
    for pi, para in enumerate(paras):
        for si, s in enumerate(re.findall(r'[^。！？；]+[。！？；]?', para)):
            s = s.strip()
            if len(s) < 14 or len(s) > 110:
                continue
            if s.endswith(('？', '?')) or '为什么' in s:
                continue
            if s.count('“') != s.count('”'):
                continue
            if s[0] in '，、：；':
                continue
            if difflib.SequenceMatcher(None, s, title).ratio() > 0.55:
                continue
            if any(x in s for x in ('〔', '…', '。。')):
                continue
            score = 0.0
            hit = 0
            for kw in kws:
                if kw['text'] in s:
                    score += kw['weight']
                    hit += 1
            bg_hit = 0
            for i in range(len(tclean) - 1):
                bg = tclean[i:i + 2]
                if bg in s and bg not in ('什么', '怎样', '怎么', '如何', '为什'):
                    bg_hit += 1
            score += min(2.0, bg_hit * 0.35)
            if hit == 0 and bg_hit == 0:
                continue  # 与题目毫无关系、只是碰巧带因果词的句子不要
            for pat, wt in (('是因为', 4.0), ('这是因为', 3.2), ('这是由于', 4.0), ('因为', 2.4),
                            ('由于', 2.4), ('所以', 1.0), ('因此', 1.0), ('原来', 2.0), ('其实', 1.4),
                            ('主要', 1.0), ('靠', 0.8), ('可以', 0.4), ('能够', 0.4), ('能', 0.3),
                            ('会', 0.3), ('是', 0.3)):
                if pat in s:
                    score += wt
            if is_how:
                for pat, wt in (('先', 1.2), ('再', 0.8), ('然后', 0.6), ('利用', 1.4), ('应用', 1.6),
                                ('方法', 1.6), ('通过', 1.2), ('原理', 1.6), ('步骤', 1.2), ('把', 0.3),
                                ('用', 0.3)):
                    if pat in s:
                        score += wt
            if is_def:
                for pat, wt in (('叫做', 2.6), ('称为', 2.4), ('就是', 2.0), ('是指', 2.4), ('叫', 1.2),
                                ('是一种', 1.5)):
                    if pat in s:
                        score += wt
                        break
            for pat, wt in (('实际上', 0.8), ('首先', 1.2), ('其次', 0.8), ('再次', 0.6), ('终于', 0.5),
                            ('表明', 0.6), ('证明', 0.6), ('说明', 0.4)):
                if pat in s:
                    score += wt
            if '：' in s or ':' in s:
                score -= 1.0
            score -= min(si, 3) * 0.1
            if re.match(r'^(所以|因此|于是|总之|可见|由此可见|这就是说|也就是说|所以说|换句话说)', s):
                score -= 1.8
            elif re.match(r'^(但|而|不过|可是|然而)', s):
                score -= 1.0
            elif re.match(r'^(这|那|它|他|她|其|此)', s):
                score -= 0.3
            if re.match(r'^(如果|假如|要是|我们|你看|大家|此外|另外|还有)', s):
                score -= 1.0
            if re.search(r'(大帝|国王|皇帝|传说|故事|神话|魔法|笑话|据说)', s):
                score -= 1.4
            if re.match(r'^(在.{0,6}(世纪|年代|以前|年前|古代|古时|从前)|很久以前|古时候|从前|传说)', s):
                score -= 2.6
            if re.search(r'(传说|据说|很久以前|古时候|从前|在.{1,4}世纪)', s):
                score -= 1.4
            if re.search(r'(还认为|曾认为|曾经认为|错误地认为|以为|假说)', s):
                score -= 1.8
            if re.search(r'(要想知道|想知道|该怎样|怎样测量|故事)', s):
                score -= 1.4
            if re.search(r'(我们在.{0,8}看到|从来没有看到|你看|大家知道|我们知道)', s):
                score -= 1.0
            score -= abs(len(s) - 42) / 18.0
            score -= len(re.findall(r'[A-Za-z0-9%°～—〔〕|]', s)) * 0.25
            cands.append((score, s))
    if not cands:
        return '本篇讲「' + display_title(title) + '」，答案就藏在正文里。'
    cands.sort(key=lambda x: -x[0])
    best = cands[0][1]
    best = re.sub(r'^(所以|因此|于是|总之|可见|由此可见|这就是说|也就是说|所以说|换句话说)[，,、]?', '', best).strip()
    best = re.sub(r'[；，、]+$', '', best)
    if len(best) > 76:
        cut = max(best.rfind('，', 0, 72), best.rfind('；', 0, 72))
        if cut < 28:
            cut = 72
        best = best[:cut].rstrip('，；、') + '…'
    elif not re.search(r'[。！？…]$', best):
        best = best.rstrip('；，、') + '。'
    return best


def core_of(title, paras, cids, concepts, meta):
    """按篇提取 2～3 个核心概念词：优先题目实词，不足时从正文前两段补。"""
    if not _HAS_JIEBA:
        c0 = next((c for c in concepts if c['id'] == (cids[0] if cids else None)), None)
        return c0['tags'][:3] if c0 else [meta['subject'], '观察与实验']
    out = []
    for kw in title_keywords(title):
        w = kw['text']
        if len(w) == 1 and w not in ALLOW_SINGLE:
            continue
        if w in GEN_TAGS_SKIP or w in out:
            continue
        if any(w in x or x in w for x in out):
            continue
        out.append(w)
        if len(out) >= 3:
            break
    if len(out) < 2:
        body = ''.join(paras[:2])[:500]
        cnt = collections.Counter()
        for w, f in pseg.cut(body):
            if len(w) < 2 or not re.search(r'[\u4e00-\u9fff]', w):
                continue
            if w in STOP_TITLE or w in LIGHT_WORDS or w in GEN_TAGS_SKIP:
                continue
            if not (f.startswith('n') or f in ('vn', 'an')):
                continue
            if w not in out and not any(w in x or x in w for x in out):
                cnt[w] += 1
        for w, n in cnt.most_common(8):
            if len(out) >= 2:
                break
            if len(out) == 1 and n < 2:
                break
            if w not in out and not any(w in x or x in w for x in out):
                out.append(w)
    return out[:3]


GEN_TAGS_SKIP = set('处理 形成 发生 变化 出现 开始 进行 能测 是从 作用 结果 原因 问题 方法 情况 过程'.split())
ANCHOR_TRANS = ('但是', '可是', '不过', '然而', '因此', '所以', '因而', '于是', '总之', '其实', '原来', '可见')


def conclusion_clause(text, summary):
    """摘要句所在段落里最像结论的那个子句（含因果/解释提示词，否则取末句），过长不要。"""
    s = re.sub(r'[。！？；，、\s…]+$', '', str(summary or ''))
    if len(s) < 8:
        return None
    head = s[:24]
    i = text.find(head)
    if i < 0:
        return None
    end = text.find('。', i)
    sent = text[i:(end if end > 0 else i + len(s))]
    clauses = [c for c in re.split(r'[，；：]', sent) if len(c) >= 4]
    if not clauses:
        return None
    pick = None
    for c in clauses:
        if re.search(r'因为|由于|所以|因此|其实|原来|就是|是指|主要|靠|才能|就会|便能', c):
            pick = c
            break
    pick = pick or clauses[-1]
    return pick if 4 <= len(pick) <= 34 else None


def para_anchors(paras, summary, core):
    """每段的语义锚点：a=结论子句/转折词（琥珀），b=关键实体（深蓝）。由 jieba 在构建期计算。"""
    if not _HAS_JIEBA:
        return []
    try:
        import jieba.analyse
    except Exception:
        return []
    entities = [c for c in (core or []) if len(c) >= 2]
    out = []
    for text in paras:
        amber, blue = [], []
        cl = conclusion_clause(text, summary)
        if cl:
            amber.append(cl)
        for w in ANCHOR_TRANS:
            if len(amber) >= 3:
                break
            i = text.find(w)
            if i < 0:
                continue
            if any(i >= text.find(a) and i < text.find(a) + len(a) for a in amber):
                continue
            amber.append(w)
        cands = list(entities)
        try:
            for w in jieba.analyse.extract_tags(text, topK=6, allowPOS=('n', 'nr', 'ns', 'nt', 'nz', 'vn', 'an')):
                if w not in cands:
                    cands.append(w)
        except Exception:
            pass
        for w in cands:
            if len(blue) >= 3:
                break
            if len(w) < 2 or w in LIGHT_WORDS or w in STOP_TITLE or w in GEN_TAGS_SKIP or w in amber:
                continue
            if w in text and w not in blue and not any(w in a for a in amber):
                blue.append(w)
        out.append({'a': amber, 'b': blue})
    return out


def build_volume(stem, meta, catalog_all, concepts, subj_notes, common):
    pages = load_pages(stem)
    tp = toc_pages(pages)
    toc = catalog_entries(stem, pages)
    off = offset_of(pages)
    maxp = max([t[1] for t in toc] + [pg - off for pg in pages]) if toc else max(pg - off for pg in pages)
    print(f'  {meta["name"]}: 目录 {len(toc)} 篇, 目录页 {tp}, 偏移 {off}, 正文 {maxp} 页', flush=True)

    # 1) 逐页抽取正文行
    body = {}
    for pg, lines in pages.items():
        printed = pg - off
        if printed < 1 or printed > maxp + 1:
            continue
        rows = []
        for y, x, h, t in sorted(lines, key=lambda r: (r[0], r[1])):
            # 部分扫描页左边界偏移到 x≈0.02~0.09，旧阈值 0.09 会整页丢掉正文；
            # 放宽后由下面的字数/字高过滤继续挡掉页边噪声
            if not (0.07 < y < 0.89 and 0.02 < x < 0.95 and 0.0185 < h < 0.05):
                continue
            s = clean(t)
            s = re.sub(r'^\d{1,3}$', '', s)
            if len(CJK.findall(s)) < 2:
                continue
            if x > 0.70:
                rows.append({'y': y, 'x': x, 'h': h, 's': s, 'kind': 'author'})
            else:
                rows.append({'y': y, 'x': x, 'h': h, 's': s, 'kind': 'line'})
        if rows:
            body[printed] = rows

    # 2) 找每篇标题在正文中的位置
    anchors = []
    anchor_hits = 0
    title_cont = set()   # 折成两行的篇名，第二行不进正文
    anchor_off = []
    for i, (title, page, _) in enumerate(toc):
        cand = []
        a = re.sub(r'[^\u4e00-\u9fff]', '', title)
        for printed in (page - 1, page, page + 1):
            rows = body.get(printed, [])
            for j, r in enumerate(rows):
                if r['kind'] != 'line' or r['x'] > 0.7 or len(r['s']) < 5:
                    continue
                b = re.sub(r'[^\u4e00-\u9fff]', '', r['s'])
                # 篇名居中排、单独成行；正文里的小标题通常和段首缩进对齐
                bonus = 0.06 if r['x'] > 0.25 else 0.0
                pen = abs(printed - page) * 0.08
                ratio = difflib.SequenceMatcher(None, a, b).ratio()
                if ratio >= 0.52:
                    cand.append((ratio + bonus - pen, printed, j, ratio, False))
                if j + 1 < len(rows):
                    r2 = rows[j + 1]
                    if (r2['kind'] == 'line' and r['x'] > 0.25 and r2['x'] > 0.25 and
                            0 < r2['y'] - r['y'] < 0.06 and len(r['s']) <= 22 and len(r2['s']) <= 22):
                        b2 = b + re.sub(r'[^\u4e00-\u9fff]', '', r2['s'])
                        ratio2 = difflib.SequenceMatcher(None, a, b2).ratio()
                        if ratio2 >= 0.52 and ratio2 > ratio:
                            cand.append((ratio2 + bonus - pen, printed, j, ratio2, True))
        if cand:
            _, printed, j, _, two = max(cand)
            anchor = (printed, j)
            anchor_hits += 1
            if two:
                title_cont.add((printed, j + 1))
            if printed != page:
                anchor_off.append(i + 1)
        else:
            rows = body.get(page, [])
            anchor = (page, 0) if rows else (page, -1)
        anchors.append(anchor)
    # 单调递增
    for i in range(1, len(anchors)):
        if anchors[i] <= anchors[i - 1]:
            anchors[i] = (max(anchors[i - 1][0], toc[i][1]), -1)

    # 3) 顺序切分：标题行 -> 篇，缩进 -> 段落
    order = sorted(body)
    structure = {p: {'paras': [], 'marks': [], 'author': '', 'aid': -1} for p in order}
    flat = []
    for p in order:
        for j, r in enumerate(body[p]):
            flat.append((p, j, r))
    amap = {(p, j): i for i, (p, j) in enumerate(anchors) if j >= 0}
    for i, (p, j) in enumerate(anchors):
        if j < 0 and p in body and body[p]:
            amap.setdefault((p, 0), i)
    # 绕图/双栏页不能用全页统一缩进阈值：先按 x 聚类找「栏基线」，
    # 一行相对所属基线右移 >0.028 才是段落首行；栏切换时强制另起一段。
    def classify(pg, rows, mode):
        xs = [r['x'] for j, r in enumerate(rows)
              if r['kind'] == 'line' and (pg, j) not in amap and (pg, j) not in title_cont]
        clusters = []
        for x in sorted(xs):
            if clusters and x - clusters[-1][-1] <= 0.012:
                clusters[-1].append(x)
            else:
                clusters.append([x])
        cs = sorted((sum(c) / len(c), len(c)) for c in clusters)
        cnt = dict(cs)
        if mode == 0:
            # 简易规则：出现次数多的簇为栏，右侧约两字宽的簇视为缩进
            bases = []
            for b, _ in cs:
                if any(0.025 < b - z <= 0.11 for z in bases):
                    continue
                bases.append(b)
            out = {}
            for j, r in enumerate(rows):
                if r['kind'] != 'line' or (pg, j) in amap or (pg, j) in title_cont:
                    continue
                b = min(bases, key=lambda z: abs(r['x'] - z))
                out[j] = ('start' if r['x'] - b > 0.028 else 'cont', b)
            return out
        # 缩进簇：位于某个高频簇右侧约两个字宽（0.03~0.09），行数明显更少
        indent = {}
        for b, n in cs:
            par = [(z, m) for z, m in cs if 0.03 <= b - z <= 0.09 and m >= max(2 * n, 3)]
            if par and n <= 4:
                indent[b] = min(par, key=lambda t: abs(b - t[0] - 0.058))[0]
        bases = []
        for b, _ in cs:
            if b in indent:
                continue
            if bases and b - bases[-1] <= 0.04:
                if cnt[b] > cnt[bases[-1]]:
                    bases[-1] = b
            else:
                bases.append(b)
        if not bases:
            bases = [0.15]
        out = {}
        for j, r in enumerate(rows):
            if r['kind'] != 'line' or (pg, j) in amap or (pg, j) in title_cont:
                continue
            c = min(cs, key=lambda t: abs(r['x'] - t[0]))[0]
            b = min(bases, key=lambda z: abs(r['x'] - z))
            kind = 'start' if (c in indent or r['x'] - b > 0.042) else 'cont'
            out[j] = (kind, b)
        return out
    def seg_score(rows, cs):
        # 真实的短段落一般以句末标点收尾；被切碎的 OCR 行通常不是
        paras, cur, prev = [], '', None
        for j, r in enumerate(rows):
            if r['kind'] != 'line' or (cs.get(j) is None):
                if cur: paras.append(cur); cur = ''
                prev = None
                continue
            kind, base = cs[j]
            if kind == 'start' or (prev is not None and abs(base - prev) > 0.03):
                if cur: paras.append(cur); cur = ''
            prev = base
            cur += r['s']
        if cur: paras.append(cur)
        bad = sum(1 for s in paras if len(s) < 45 and not s.endswith(('。', '！', '？', '”', '’', '）')))
        huge = sum(1 for s in paras if len(s) > 450)
        return bad * 2 + huge * 3 + len(paras) * 0.15
    cls = {}
    med_h = {}
    for p in order:
        cand = [classify(p, body[p], m) for m in (0, 1)]
        cls[p] = min(cand, key=lambda c: seg_score(body[p], c))
        hs = sorted(r['h'] for r in body[p] if r['kind'] == 'line')
        med_h[p] = hs[len(hs) // 2] if hs else 0.025

    cur_aid, para, last_p = -1, '', None
    article_paras = collections.defaultdict(list)

    def flush(p):
        nonlocal para
        if para:
            para = postfix(para)
            if p in structure:
                structure[p]['paras'].append(para)
            article_paras[cur_aid].append(para)
        para = ''

    prev_base = None
    for p, j, r in flat:
        if last_p is not None and p != last_p:
            flush(last_p); prev_base = None
        if last_p != p:
            structure[p]['aid'] = cur_aid
        last_p = p
        key = (p, j)
        if key in title_cont:
            continue
        if key in amap:
            flush(p); prev_base = None
            cur_aid = amap[key]
            structure[p]['marks'].append({'at': len(structure[p]['paras']),
                                          'n': cur_aid + 1,
                                          't': display_title(toc[cur_aid][0])})
            continue
        if r['kind'] == 'author' or re.fullmatch(r'（[\u4e00-\u9fff]{2,10}）', r['s']):
            flush(p); prev_base = None
            structure[p]['author'] = r['s'].strip('（）()')
            continue
        kind, base = cls[p].get(j, ('cont', None))
        # 清掉混入正文的插图标注与篇名残片
        cc = len(CJK.findall(r['s']))
        # 图注字号明显小于本页正文；用相对字高。宁可放进个别图注（校对任务可删），也不误删正文
        if cc <= 6 and r.get('h', 0.03) < 0.70 * med_h[p] and not r['s'].endswith(('。', '！', '？', '”', '’', '）')):
            continue
        if cc <= 9 and not r['s'].endswith(('。', '！', '？', '”', '’', '）', '，')) and abs(r['x'] - base) > 0.10:
            continue
        if 5 <= cc <= 18:
            a = re.sub(r'[^\u4e00-\u9fff]', '', r['s'])
            isfrag = any(difflib.SequenceMatcher(None, a,
                         re.sub(r'[^\u4e00-\u9fff]', '', t)[:len(a)]).ratio() >= 0.78
                         for t, _, _ in toc)
            if isfrag:
                continue
        if kind == 'start' or (prev_base is not None and base is not None and abs(base - prev_base) > 0.03):
            flush(p)
        prev_base = base
        para += r['s']
    flush(last_p)

    # 4) 拼音与每页结构
    page_data = []
    for p in order:
        d = structure[p]
        if not d['paras'] and not d['marks']:
            continue
        page_data.append({'p': p, 'aid': d['aid'], 'marks': d['marks'],
                         'author': d['author'], 'paras': d['paras'],
                         'py': [syllables(s) for s in d['paras']]})

    # 5) 篇章正文（用于连续排版、导读、检索、低频字）
    END = ('。', '！', '？', '；', '”', '’', '…', '）')
    def merge_continuations(paras):
        # 原书段落跨印刷页时被切断，按篇重排要把续句接回去
        out = []
        for s in paras:
            if out and not out[-1].endswith(END):
                out[-1] += s
            else:
                out.append(s)
        return out
    proof = read_corr(stem, 'proof')
    annot = read_corr(stem, 'annotate')
    notes = read_corr(stem, 'notes')
    cid_set = {c['id'] for c in concepts}
    applied, stale = 0, []
    done_edits = set()
    articles = []
    for i, (title, page, _) in enumerate(toc):
        end = toc[i + 1][1] if i + 1 < len(toc) else maxp + 1
        paras = merge_continuations(article_paras[i])
        # 跨页拼接偶尔把上一页的句末标点留在篇首，去掉（段落不会以这些标点开头）
        if paras:
            paras[0] = paras[0].lstrip('，。？！、；：”）」')
            if not paras[0]:
                paras.pop(0)
        # 篇尾若混入下一篇标题的残片，去掉它
        if paras and len(paras[-1]) <= 26 and not paras[-1].endswith(END):
            tail = re.sub(r'[^\u4e00-\u9fff]', '', paras[-1])
            if any(difflib.SequenceMatcher(None, tail,
                   re.sub(r'[^\u4e00-\u9fff]', '', t)[:len(tail)]).ratio() >= 0.8
                   for t, _, _ in toc):
                paras.pop()
        # 校对修正：按上下文定位，只在上下文内替换。篇目边界调整后，相邻篇的条目也可能落在本篇
        # 先在原文上定位全部条目，再从右往左一次性替换，避免上下文互相重叠的条目彼此失效
        spans = []
        for nn in (i + 1, i, i + 2):
            for k_e, e in enumerate(proof.get(str(nn), [])):
                if (nn, k_e) in done_edits:
                    continue
                hit = [k for k, s in enumerate(paras) if s.count(e['context']) == 1]
                if len(hit) != 1:
                    continue
                k = hit[0]
                pos = paras[k].index(e['context']) + e['context'].index(e['from'])
                spans.append((k, pos, pos + len(e['from']), e['to'], (nn, k_e)))
        last_start = {}
        for k, s0, s1, to, key in sorted(spans, key=lambda t: (t[0], t[1]), reverse=True):
            if s1 > last_start.get(k, 10 ** 9):
                continue  # 与右侧已替换的片段重叠
            paras[k] = paras[k][:s0] + to + paras[k][s1:]
            last_start[k] = s0
            done_edits.add(key)
            applied += 1
        if (stem, i + 1) in TEXT_FIX:
            paras = merge_continuations(list(TEXT_FIX[(stem, i + 1)]))
        text = ''.join(paras)
        ann = annot.get(str(i + 1), {})
        cids = [c for c in ann.get('concepts', []) if c in cid_set] or topics_of(title, text, concepts)
        sm = summary_of(title, paras)
        cjk = CJK.findall(text[:1500])
        rare = collections.Counter(c for c in cjk if c not in common)
        ratio = sum(rare.values()) / max(1, len(cjk))
        core = core_of(title, paras, cids, concepts, meta)
        authors = [d['author'] for d in page_data if page <= d['p'] < end and d['author']]
        last = max([d['p'] for d in page_data if d['aid'] == i] or [page])
        articles.append({
            'n': i + 1, 'title': display_title(title), 'page': page,
            'end': end, 'last': last, 'summary': sm, 'cids': cids[:3],
            'core': core, 'rare': [c for c, _ in rare.most_common(8)],
            'easy': ratio <= 0.03, 'ratio': round(ratio, 4),
            'chars': len(text), 'text': text,
            'paras': paras, 'py': [syllables(s) for s in paras],
            'author': AUTHOR_FIX.get((stem, i + 1), authors[-1] if authors else ''),
            'annLinks': ann.get('links'),
            'anchors': para_anchors(paras, sm, core),
            'notes': [x for x in notes.get(str(i + 1), []) if x.get('status') == 'approved'],
        })
    alltext = ''.join(a['text'] for a in articles)
    for nn, lst in proof.items():
        for k_e, e in enumerate(lst):
            if (int(nn), k_e) not in done_edits and e['context'].replace(e['from'], e['to'], 1) not in alltext:
                stale.append({'n': int(nn), **e})
    page_map = [-1] * (maxp + 1)
    for d in page_data:
        if 0 <= d['p'] <= maxp:
            page_map[d['p']] = d['aid']
    oratio, ovotes = offset_stats(pages)
    diag = {'toc_count': len(toc), 'toc_pages': tp, 'offset': off,
            'offset_ratio': round(oratio, 3), 'offset_votes': ovotes,
            'anchor_hits': anchor_hits, 'anchor_offpage': anchor_off, 'max_page': maxp,
            'pdf_pages': ocr_meta(stem).get('pages'),
            'proof_applied': applied, 'proof_stale': stale}
    return {'meta': meta, 'toc': toc, 'offset': off, 'maxPage': maxp,
            'pageMap': page_map, 'articles': articles, 'diag': diag}


def concept_index(catalog_all, concepts):
    inv = collections.defaultdict(list)
    for stem, cat in catalog_all.items():
        for title, page in cat['entries']:
            for cid in topics_of(title, '', concepts)[:3]:
                inv[cid].append((stem, page, title))
    return inv


def score_targets(a, stem, inv):
    cids = a['cids'][:3] or ['animal']
    scored = {}
    kws = set(re.findall(r'[\u4e00-\u9fff]{2}', a['title']))
    for w, cid in enumerate(cids):
        for tgt in inv.get(cid, []):
            if tgt[0] == stem and tgt[1] == a['page']:
                continue
            s = 5 - w * 1.5
            s += min(4, sum(1 for k in kws if k in tgt[2]) * 0.8)
            s += difflib.SequenceMatcher(None, a['title'], tgt[2]).ratio() * 2
            old = scored.get((tgt[0], tgt[1]))
            if old is None or s > old[0]:
                scored[(tgt[0], tgt[1])] = (s, tgt, cid)
    return scored


def link_candidates(a, stem, inv, catalog_all, k=12):
    """供「关联标注」任务使用：跨学科候选，每个学科最多 3 条。"""
    out, per = [], collections.Counter()
    for s, tgt, cid in sorted(score_targets(a, stem, inv).values(), key=lambda v: -v[0]):
        sub = catalog_all[tgt[0]]['subject']
        if tgt[0] == stem or per[sub] >= 3:
            continue
        per[sub] += 1
        out.append({'v': tgt[0], 'p': tgt[1], 't': display_title(tgt[2]), 'cid': cid})
        if len(out) >= k:
            break
    return out


def _link_words(text, posmap):
    out = []
    if not _HAS_JIEBA:
        return out
    for w, f in pseg.cut(text):
        if len(w) < 2 or not re.search(r'[\u4e00-\u9fff]', w):
            continue
        if w in STOP_TITLE or w in LIGHT_WORDS:
            continue
        if f.startswith('n') or f in ('vn', 'an', 'v', 'a', 'ad'):
            out.append(w)
            if w not in posmap:
                posmap[w] = f
    return out


def tfidf_links(items, catalog_all, built_ids):
    """基于全篇 TF-IDF 余弦相似度挑选跨学科关联篇目，并给出共同的题目词作关联理由。"""
    posmap = {}
    docs, vects, norms = {}, {}, {}
    df = collections.Counter()
    for stem, a in items:
        text = (a['title'] + '。') * 3 + (a['summary'] + '。') * 2 + ''.join(a['paras'][:2])[:360]
        docs[id(a)] = collections.Counter(_link_words(text, posmap))
    for c in docs.values():
        for t in c:
            df[t] += 1
    N = len(docs)
    df_cap = max(30, int(N * 0.04))
    idf = {t: math.log(N / (d + 1)) + 1 for t, d in df.items() if 2 <= d <= df_cap}
    inv = collections.defaultdict(list)
    for key, c in docs.items():
        v = {}
        for t, tf in c.items():
            if t in idf:
                v[t] = (1 + math.log(tf)) * idf[t]
        vects[key] = v
        norms[key] = math.sqrt(sum(w * w for w in v.values())) or 1.0
        for t, w in v.items():
            inv[t].append((key, w))
    titlesets, coresets, idx = {}, {}, {}
    for stem, a in items:
        key = id(a)
        idx[key] = (stem, a)
        titlesets[key] = set(_link_words(a['title'], posmap))
        coresets[key] = set(_link_words(a['title'] + '。' + a['summary'], posmap))
    out = {}
    for stem, a in items:
        key = id(a)
        vi = vects[key]
        accum = collections.defaultdict(float)
        shared = collections.defaultdict(list)
        for t, w in vi.items():
            lst = inv[t]
            if len(lst) > 200:
                continue
            for other, wo in lst:
                if other == key:
                    continue
                accum[other] += w * wo
                shared[other].append((w * wo, t))
        scored = []
        for other, dot in accum.items():
            sim = dot / (norms[key] * norms[other])
            ostem, b = idx[other]
            same_subject = catalog_all.get(stem, {}).get('subject') == catalog_all.get(ostem, {}).get('subject')
            if not same_subject:
                sim *= 1.06
            scored.append((sim, other))
        scored.sort(key=lambda x: -x[0])
        picks, subs = [], set()
        for sim, other in scored:
            if len(picks) >= 3:
                break
            if sim < 0.14:
                continue
            ostem, b = idx[other]
            sub = catalog_all.get(ostem, {}).get('subject', ostem)
            if sub in subs and len(picks) < 2:
                continue
            sh = shared[other]
            sh_terms = [t for _, t in sh]
            if not any(t in coresets[key] and t in coresets[other] for t in sh_terms):
                continue
            top_sh = [t for _, t in sorted(sh, key=lambda x: -x[0])[:8]]
            if not any(t in titlesets[key] or t in titlesets[other] for t in top_sh):
                continue
            picks.append((other, ostem, b, sh))
            subs.add(sub)
        links = []
        for other, ostem, b, sh in picks:
            title_union = titlesets[key] | titlesets[other]
            terms = []
            for _, t in sorted(sh, key=lambda x: -x[0]):
                if t in terms or len(t) < 2 or t not in title_union:
                    continue
                pos = posmap.get(t, '')
                if not (pos.startswith('n') or pos in ('vn', 'an', 'v', 'a')):
                    continue
                terms.append(t)
                if len(terms) >= 2:
                    break
            if not terms:
                for _, t in sorted(sh, key=lambda x: -x[0]):
                    if t in terms or len(t) < 2:
                        continue
                    pos = posmap.get(t, '')
                    if not (pos.startswith('n') or pos in ('vn', 'an')):
                        continue
                    terms.append(t)
                    if len(terms) >= 2:
                        break
            why = '·'.join(terms) if terms and len('·'.join(terms)) <= 9 else (terms[0] if terms else '相关主题')
            links.append({'v': ostem, 'p': b['page'], 't': display_title(b['title']),
                          'c': why, 'built': ostem in built_ids})
        out[key] = links
    return out


def _fill_link_n(built):
    """给每条关联篇目补上目标篇号 n，供阅读器直接跳转到该篇（避免按页反查的偏差）。"""
    page_n = {}
    for stem, vol in built.items():
        for a in vol['articles']:
            page_n[(stem, a['page'])] = a['n']
    for stem, vol in built.items():
        for a in vol['articles']:
            for l in a.get('links', []):
                n = page_n.get((l['v'], l['p']))
                if l.get('built') and n:
                    l['n'] = n


def build_links(built, catalog_all, concepts, built_ids):
    cmap = {c['id']: c for c in concepts}
    inv = concept_index(catalog_all, concepts)
    titles = {(s, p): t for s, c in catalog_all.items() for t, p in c['entries']}
    pending = []
    for stem, vol in built.items():
        for a in vol['articles']:
            cids = a['cids'][:3] or ['animal']
            a['progress'] = cids[:2]
            if a.get('annLinks') is not None:
                a['links'] = [{'v': l['v'], 'p': l['p'],
                               't': display_title(titles.get((l['v'], l['p']), l.get('t', ''))),
                               'c': l['why'], 'built': l['v'] in built_ids}
                              for l in a['annLinks'] if (l['v'], l['p']) in titles][:3]
                continue
            pending.append((stem, a))
    if not pending:
        _fill_link_n(built)
        return
    if _HAS_JIEBA:
        all_items = [(stem, a) for stem, vol in built.items() for a in vol['articles']]
        res = tfidf_links(all_items, catalog_all, built_ids)
        for stem, a in pending:
            a['links'] = res.get(id(a), [])
        _fill_link_n(built)
        return
    # 未安装 jieba 时回退到旧的概念关键词算法
    for stem, a in pending:
        scored = score_targets(a, stem, inv)
        cross = sorted((v for v in scored.values() if v[1][0] != stem), key=lambda v: -v[0])
        same = sorted((v for v in scored.values() if v[1][0] == stem), key=lambda v: -v[0])
        picks, subs = [], set()
        for s, tgt, cid in cross:
            sub = catalog_all[tgt[0]]['subject']
            if sub in subs:
                continue
            picks.append((s, tgt, cid)); subs.add(sub)
            if len(picks) >= 2:
                break
        for s, tgt, cid in cross:
            if len(picks) >= 3:
                break
            if (s, tgt, cid) not in picks:
                picks.append((s, tgt, cid))
        if same and len(picks) < 3:
            picks.append(same[0])
        a['links'] = [{'v': t[0], 'p': t[1], 't': display_title(t[2]),
                       'c': cmap[cid]['name'] if cid in cmap else '相关主题',
                       'built': t[0] in built_ids} for _, t, cid in picks[:3]]
    _fill_link_n(built)


def write_js(path, var, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('window.' + var + '=' + json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + ';\n')


def all_stems():
    return sorted(re.sub(r'\.pdf$', '', p.name) for p in ROOT.glob('*.pdf'))


def load_env():
    stems = all_stems()
    metas = {s: vol_meta(s, stems) for s in stems}
    conf = json.loads((APP / 'tools' / 'concepts.json').read_text())
    return stems, metas, conf['concepts'], conf['subjects']


def catalog_of(stems, metas):
    catalog = {}
    for s in stems:
        p = load_pages(s)
        catalog[s] = {'name': metas[s]['name'], 'subject': metas[s]['subject'],
                      'pdf': metas[s]['pdf'], 'offset': offset_of(p) if p else 14,
                      'entries': [[t, n] for t, n, _ in catalog_entries(s, p)] if p else []}
    return catalog


def main():
    ap = argparse.ArgumentParser()
    ap.parse_args()
    if not CACHE.exists():
        sys.exit('缺少 OCR 缓存，请先运行 tools/ocr_all.py')
    stems = all_stems()
    wanted = [s for s in stems if vol_key(s) in pipeline_conf()['volumes']]
    targets = [s for s in wanted if ocr_ready(s)]
    for s in wanted:
        if s not in targets:
            print(f'跳过 {vol_key(s)}：OCR 未完成或分辨率不足（先运行 ocr）', flush=True)
    if not targets:
        sys.exit('没有可构建的册')
    _, metas, concepts, subj_notes = load_env()
    common = common_chars()

    # 全 14 册目录（用于跨学科关联 / 搜索 / 未上线册的原页跳转）
    catalog = catalog_of(stems, metas)
    write_js(OUT / 'catalog.js', 'SWHY_CATALOG', catalog)
    write_js(OUT / 'concepts.js', 'SWHY_CONCEPTS', {'concepts': concepts, 'subjects': subj_notes})

    built = {}
    for s in targets:
        built[s] = build_volume(s, metas[s], catalog, concepts, subj_notes, common)
    build_links(built, catalog, concepts, set(built))
    keep = {f.name for f in (OUT / 'vols').glob('*.js')} if (OUT / 'vols').exists() else set()
    for s, v in built.items():
        d = {'meta': v['meta'], 'offset': v['offset'], 'maxPage': v['maxPage'],
             'toc': [[i + 1, a['title'], a['page']] for i, a in enumerate(v['articles'])],
             'articles': [{k: val for k, val in a.items() if k not in ('text', 'annLinks')}
                          for a in v['articles']],
             'pageMap': v['pageMap']}
        name = v['meta']['subject'] + '_' + v['meta']['part'] + '.js'
        write_js(OUT / 'vols' / name, 'SWHY_VOL[' + json.dumps(s, ensure_ascii=False) + ']', d)
        keep.discard(name)
        (WORK / 'diag').mkdir(parents=True, exist_ok=True)
        (WORK / 'diag' / f'{vol_key(s)}.json').write_text(json.dumps(v['diag'], ensure_ascii=False, indent=1))
    for name in keep:  # 已移出发布清单的册
        (OUT / 'vols' / name).unlink()
    # 检索数据：已上线册全文 + 全部册篇名
    search = []
    for s, v in built.items():
        for a in v['articles']:
            search.append([s, a['page'], a['title'], a['text']])
    for s, cat in catalog.items():
        if s not in built:
            for t, p in cat['entries']:
                search.append([s, p, display_title(t), ''])
    write_js(OUT / 'search.js', 'SWHY_SEARCH', search)
    import hashlib
    h = hashlib.md5()
    for f in sorted((OUT / 'vols').glob('*.js')) + [OUT / 'concepts.js', OUT / 'illus.js']:
        if f.exists():
            h.update(f.read_bytes())
    manifest = {
        'stamp': h.hexdigest()[:12],
        'built': [metas[s]['name'] for s in built],
        'builtIds': list(built),
        'volumes': [metas[s] for s in stems],
        'stats': {'volumes': len(stems), 'builtVolumes': len(built),
                  'catalogTitles': sum(len(c['entries']) for c in catalog.values()),
                  'digitizedArticles': sum(len(v['articles']) for v in built.values()),
                  'digitizedPages': sum(len(v['pageMap']) - 1 for v in built.values()),
                  'concepts': len(concepts)},
    }
    write_js(OUT / 'manifest.js', 'SWHY_MANIFEST', manifest)
    print('统计', manifest['stats'], flush=True)
    for s, v in built.items():
        print(f'完成 {metas[s]["name"]}: {len(v["articles"])} 篇 / {len(v["pageMap"])-1} 页', flush=True)


if __name__ == '__main__':
    main()
