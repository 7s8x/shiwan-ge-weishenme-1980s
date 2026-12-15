#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判断类任务：生成任务包 → 模型写结果 JSON → 校验器把关后合入 corrections/。
任务类型：
  proof     校对 OCR 错字（低阶模型可做）
  annotate  概念标注 + 跨学科关联挑选（低阶模型可做）
  notes     「今天的认识」科学补注（仅强模型；结果为草稿，需 approve 才上线）
由 tools/swhy.py 调用，不直接运行。
"""
import json, re, shutil, subprocess, time, uuid
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
WORK = APP / '.work'
import build as B

KINDS = ('proof', 'annotate', 'notes')
MAX_TRIES = 3
CJK = re.compile(r'[\u4e00-\u9fff]')
GENERIC_WHY = ('相关', '有关', '同一主题', '都是动物', '都是植物', '类似', '相似', '关联', '同类')


def load_js(path):
    s = Path(path).read_text()
    return json.loads(s[s.index('=') + 1:].rstrip().rstrip(';'))


def task_dir(kind, vol):
    return WORK / 'tasks' / kind / vol


def result_path(kind, vol, n):
    return WORK / 'results' / kind / vol / f'{n:03d}.json'


def state_path(kind, vol, n):
    return WORK / 'results' / kind / vol / f'{n:03d}.state.json'


def read_state(kind, vol, n):
    f = state_path(kind, vol, n)
    return json.loads(f.read_text()) if f.exists() else {'status': 'pending', 'tries': 0}


def write_state(kind, vol, n, st):
    f = state_path(kind, vol, n)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(st, ensure_ascii=False))


def task_numbers(kind, vol):
    d = task_dir(kind, vol)
    return sorted(int(f.stem) for f in d.glob('*.json')) if d.exists() else []


def pending(kind, vol):
    return [n for n in task_numbers(kind, vol) if read_state(kind, vol, n)['status'] == 'pending']


def corr_file(vol, kind):
    f = APP / 'corrections' / vol / f'{kind}.json'
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


def corr_update(vol, kind, n, value):
    f = corr_file(vol, kind)
    d = json.loads(f.read_text()) if f.exists() else {}
    if value is None:
        d.pop(str(n), None)
    else:
        d[str(n)] = value
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True))


def corr_merge(vol, kind, n, new_items):
    """合并而非覆盖：重跑校对时保留旧条目；新条目按 (context, from) 覆盖同键旧条目。"""
    f = corr_file(vol, kind)
    d = json.loads(f.read_text()) if f.exists() else {}
    old = d.get(str(n), [])
    new_items = new_items or []
    key = lambda e: (e.get('context'), e.get('from'))
    newmap = {key(e): e for e in new_items}
    oldkeys = {key(e) for e in old}
    merged = [newmap.get(key(e), e) for e in old] + [e for e in new_items if key(e) not in oldkeys]
    if merged:
        d[str(n)] = merged
    else:
        d.pop(str(n), None)
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True))
    return merged


def raw_articles(vol, catalog):
    """按「未合入校对修正」的原文重算本册各篇段落：{n: [段…]}。
    build 会把已通过的校对条目合进正文，重跑校对时题面必须给原始 OCR 文本，模型才能重新报全。"""
    stems, metas, concepts, subj = B.load_env()
    stem = next(s for s in stems if B.vol_key(s) == vol)
    orig = B.read_corr
    B.read_corr = lambda s, k: {} if k == 'proof' else orig(s, k)
    try:
        v = B.build_volume(stem, metas[stem], catalog, concepts, subj, B.common_chars())
    finally:
        B.read_corr = orig
    return {a['n']: a['paras'] for a in v['articles']}


def add_review(vol, kind, n, item):
    d = WORK / 'review' / vol
    d.mkdir(parents=True, exist_ok=True)
    rid = f'{kind}-{n:03d}-{int(time.time() * 1000) % 10**9}-{uuid.uuid4().hex[:8]}'
    (d / f'{rid}.json').write_text(json.dumps({'id': rid, 'vol': vol, 'kind': kind, 'n': n,
                                               'status': 'pending', **item}, ensure_ascii=False, indent=1))
    return rid


# ---------------- 渲染原页（供能看图的模型核对） ----------------
def render_pages(vol, stem, offset, pages):
    out = WORK / 'pages' / vol
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for p in pages:
        f = out / f'p{p:03d}.jpg'
        if not f.exists():
            tmp = out / f'_tmp{p}'
            subprocess.run(['pdftoppm', '-f', str(p + offset), '-l', str(p + offset), '-r', '120', '-gray',
                            '-jpeg', '-jpegopt', 'quality=80', '-singlefile',
                            str(ROOT / (stem + '.pdf')), str(tmp)], check=True, capture_output=True)
            Path(str(tmp) + '.jpg').rename(f)
        paths.append(str(f))
    return paths


def suspects(text, common, title=''):
    """给模型的疑点提示：只出现一次的非常用字、夹在汉字中的字母/数字/符号乱码。"""
    hits = []
    for m in re.finditer(r'[A-Za-z|!！$@#%^&*_=+<>~`]+|(?<=[\u4e00-\u9fff])[0-9](?=[\u4e00-\u9fff])', text):
        hits.append(text[max(0, m.start() - 4):m.end() + 4])
    for i, ch in enumerate(text):
        if CJK.match(ch) and ch not in common and ch not in title and text.count(ch) == 1:
            hits.append(text[max(0, i - 4):i + 5])
    seen, out = set(), []
    for h in hits:
        if h not in seen:
            seen.add(h); out.append(h)
    return out[:25]


# ---------------- 任务生成 ----------------
PROOF_TMPL = """# 校对任务：{vol} 第 {n} 篇《{title}》

## 目标
找出 **OCR 识别错误** 并给出**最小修改**：认错的字、漏掉的字、混进来的乱码。

## 绝对不要
- 不要把老写法改成新写法（原书用字保留原貌）：{keep}
- 不要润色、改写句子、调整语序、增删内容、改标点风格
- 不要改数字、年份、单位，除非原页图明确显示识别错了（这类改动标 low）
- 拿不准就不改，或者 confidence 写 "low"（会转给人工，不会直接上线）

## 原页扫描（能看图就以原页为准；不能看图就只改语境上非常确定的错）
{images}

## 正文（方括号里是段号 para）
{paras}

## 疑点提示（脚本自动找出的可疑片段，不一定都是错）
{suspects}

## 常见 OCR 错误（形近误识）
- 「前」误作「的」最常见：如「生活在离海面15～40米左右前海水中」→「左右的海水中」
- 「自」↔「白」、「己」↔「已」、「钓/約/旳」→「的」、「术」↔「木」、「儿」↔「几」
- 「一」误作「—」或「-」、多出的「•」「|」「1」等乱码
- 漏字：如「螃蟹鳃」实为「螃蟹的鳃」（只在语句明显不通时补）
- 混进正文的插图标注：句子中间突然出现孤立的名词（如「……动物脊椎动物，它们……」里的「脊椎动物」），
  对照原页确认是图上的标注后删除，to 写 ""（空字符串）

## 补字与标点的尺度
- 补字：原页上确实有、缺了就读不通或产生歧义的才补（如「种类蟹」→「种类的蟹」）；读得通只是略松散的不补。
- 标点：缺失或错认的标点算「漏字/错字」，只在影响断句、把两个词粘成一个时才改（如「虾黄鱼」→「虾、黄鱼」）；
  不要统一或调整原有标点的用法和全角/半角风格。

## 修不了的问题：用 flags 报告（不要硬改）
遇到下面情况，在 flags 里写一条，交给强模型/人工处理：
- "damaged"：整段 OCR 塌陷，大段丢字、乱序，靠改个别字救不回来
- "heading"：正文里的小标题被并进了段落（应单独成行）
- "split"：本篇里混进了别篇的内容，或本篇开头/结尾缺了一截

## 输出（只写这一个文件，严格 JSON，不要加注释或代码块标记）
文件：{out}
```
{{"n": {n}, "edits": [
  {{"para": 0, "context": "吐出很多自沫的活蟹", "from": "自沫", "to": "白沫", "confidence": "high", "why": "形近误识"}}
], "flags": [
  {{"para": 1, "type": "damaged", "note": "第3页插图旁整段丢字，只剩碎片"}}
]}}
```
字段规则：
- context：从该段**原样复制** 6～30 个字，必须包含 from，且在该段中只出现一次
- from：要替换的 1～8 个字；to：替换结果（长度与 from 相差不超过 2 个字）
- 删除混入的图注：to 写 ""，from 最多 30 字（5 字以上会转人工核对）
- 补漏字：to 必须保留 from 的全部字，最多比 from 多 12 字（多 3 字以上会转人工核对）
- confidence："high"（非常确定）或 "low"（有疑问）
- flags 可省略；没发现错误就写：{{"n": {n}, "edits": []}}
- 上限都已写在这里，不需要去读校验器源码

## 完成后运行
python3 tools/swhy.py submit proof --vol {vol} --n {n}
"""

ANN_TMPL = """# 标注任务：{vol} 第 {n} 篇《{title}》

## 本篇内容
摘要：{summary}
开头：{head}

## 第一步：选概念（1～3 个，最核心的放第一个，只能用下表里的 id）
{concepts}

## 第二步：从候选里挑「延伸阅读」（0～3 条）
只挑和本篇**共享同一个科学原理或机制**的篇目，并用一句话写出那个共同原理。
宁缺毋滥：只是「都是动物」「都和水有关」这种表面相似不要选。尽量来自不同学科。
{cands}

## 输出（只写这一个文件，严格 JSON）
文件：{out}
```
{{"n": {n}, "concepts": ["gas", "animal"], "links": [{{"id": "C2", "why": "都靠鳃或肺完成气体交换"}}]}}
```
字段规则：
- concepts：1～3 个，必须是上表 id
- links：0～3 条；id 必须是候选编号；why 写 6～24 个汉字，说清共同的原理
- 一条都不合适就写 "links": []

## 完成后运行
python3 tools/swhy.py submit annotate --vol {vol} --n {n}
"""

NOTES_TMPL = """# 科学补注任务（仅限强模型/人工）：{vol} 第 {n} 篇《{title}》

本书成书于 1980 年代。请为本篇写 0～2 条「今天的认识」，帮助孩子了解此后的科学进展或纠正已过时的说法。

## 本篇正文
{text}

## 要求
- 只写**已被权威来源确认**的事实；每条至少 1 个可访问的来源链接（学术期刊、科研机构、诺贝尔奖官网、权威科普机构等）
- kind："progress"（此后的新进展）或 "correction"（原文说法今天看已过时/不准确，需指出哪句）
- title ≤ 14 字；text 40～120 字，面向小学高年级读者，不夸大
- 找不到可靠来源就不写，输出 "notes": []

## 输出（严格 JSON）
文件：{out}
```
{{"n": {n}, "notes": [{{"kind": "progress", "year": "2021", "title": "……", "text": "……", "quote": "（correction 时引用原文那句）", "sources": ["https://..."]}}]}}
```

## 完成后运行
python3 tools/swhy.py submit notes --vol {vol} --n {n}
（提交后状态为草稿，需人工或强模型运行 `python3 tools/swhy.py approve notes --vol {vol} --n {n}` 才会上线）
"""


def gen(kind, vol, mode='new'):
    """mode：new=不存在才生成；refresh=按最新正文重写「待做」任务的题面，保留已完成的；force=全部清空重来"""
    stem = next(s for s in B.all_stems() if B.vol_key(s) == vol)
    v = load_js(APP / 'data' / 'vols' / f'{vol}.js')
    d = task_dir(kind, vol)
    if d.exists() and mode == 'new':
        return len(task_numbers(kind, vol))
    if mode == 'force':
        shutil.rmtree(d, ignore_errors=True)
        shutil.rmtree(WORK / 'results' / kind / vol, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    conf = B.pipeline_conf()
    common = B.common_chars()
    stems, metas, concepts, _ = B.load_env()
    catalog = load_js(APP / 'data' / 'catalog.js')
    inv = B.concept_index(catalog, concepts) if kind == 'annotate' else None
    keep = '、'.join(f'{a}→{b}' for a, b in conf['proof']['keep_variants'][:8]) + ' 等'
    raw = raw_articles(vol, catalog) if kind == 'proof' else {}
    for a in v['articles']:
        n = a['n']
        if mode == 'refresh' and read_state(kind, vol, n)['status'] != 'pending':
            continue
        out = result_path(kind, vol, n)
        packet = {'kind': kind, 'vol': vol, 'n': n, 'title': a['title'], 'out': str(out)}
        if kind == 'proof':
            imgs = render_pages(vol, stem, v['offset'], range(a['page'], a.get('last', a['page']) + 1))
            paras = raw.get(n, a['paras'])
            packet['paras'] = paras
            md = PROOF_TMPL.format(
                vol=vol, n=n, title=a['title'], keep=keep, out=out,
                images='\n'.join(f'- {p}' for p in imgs),
                paras='\n\n'.join(f'[{i}] {p}' for i, p in enumerate(paras)),
                suspects='\n'.join(f'- …{s}…' for s in suspects(''.join(paras), common, a['title'])) or '（无）')
        elif kind == 'annotate':
            cands = B.link_candidates(a, stem, inv, catalog)
            packet['candidates'] = [{'id': f'C{i + 1}', **c} for i, c in enumerate(cands)]
            packet['concept_ids'] = [c['id'] for c in concepts]
            md = ANN_TMPL.format(
                vol=vol, n=n, title=a['title'], out=out, summary=a['summary'],
                head=''.join(a['paras'])[:260] + '…',
                concepts='\n'.join(f'- {c["id"]}：{c["name"]}（如：{"、".join(c["tags"][:3])}）' for c in concepts),
                cands='\n'.join(f'- {c["id"]}：《{catalog[c["v"]]["name"]}》第 {c["p"]} 页 {c["t"]}'
                                for c in packet['candidates']) or '（无候选，links 写 []）')
        else:
            packet['paras'] = a['paras']
            md = NOTES_TMPL.format(vol=vol, n=n, title=a['title'], out=out,
                                   text='\n\n'.join(a['paras'])[:3000])
        (d / f'{n:03d}.json').write_text(json.dumps(packet, ensure_ascii=False))
        (d / f'{n:03d}.md').write_text(md)
    return len(v['articles'])


# ---------------- 校验 ----------------
def _is_subseq(a, b):
    it = iter(b)
    return all(c in it for c in a)


def _variant_swap(frm, to, keep):
    for old, new in keep:
        if old in frm and frm.replace(old, new) == to:
            return f'把「{old}」改成「{new}」属于改原书用字，不允许'
    return None


def check_proof(vol, n, res, packet):
    conf = B.pipeline_conf()['proof']
    errs, ok_edits, review = [], [], []
    paras = packet['paras']
    edits = res.get('edits')
    if not isinstance(edits, list):
        return ['edits 必须是数组'], [], []
    chars = sum(len(p) for p in paras)
    cap = max(conf['min_edits_cap'], int(chars / 100 * conf['max_edits_per_100_chars']))
    if len(edits) > cap:
        errs.append(f'改动 {len(edits)} 处，超过上限 {cap}：只改确定的 OCR 错误，不要润色')
    seen = set()
    for i, e in enumerate(edits):
        tag = f'第 {i + 1} 条'
        if not isinstance(e, dict):
            errs.append(f'{tag}：必须是对象'); continue
        miss = [k for k in ('para', 'context', 'from', 'to', 'confidence') if k not in e]
        if miss:
            errs.append(f'{tag}：缺少字段 {miss}'); continue
        p, ctx, frm, to = e['para'], e['context'], e['from'], e['to']
        if not isinstance(p, int) or not 0 <= p < len(paras):
            errs.append(f'{tag}：para={p} 不存在（范围 0～{len(paras) - 1}）'); continue
        if not all(isinstance(x, str) for x in (ctx, frm, to)):
            errs.append(f'{tag}：context/from/to 必须是字符串'); continue
        if not 6 <= len(ctx) <= 40:
            errs.append(f'{tag}：context 长度 {len(ctx)}，应为 6～30 字（删除长图注时可到 40 字）')
        cnt = paras[p].count(ctx)
        if cnt == 0:
            errs.append(f'{tag}：context「{ctx}」不在第 {p} 段原文里（必须原样复制，含标点）')
        elif cnt > 1:
            errs.append(f'{tag}：context「{ctx}」在第 {p} 段出现 {cnt} 次，请多复制几个字使其唯一')
        if frm not in ctx:
            errs.append(f'{tag}：from「{frm}」不在 context 里')
        deletion = to == '' and 2 <= len(frm) <= 30
        insertion = len(to) - len(frm) > 2 and len(to) <= len(frm) + 12 and _is_subseq(frm, to)
        if not (deletion or insertion) and (not 1 <= len(frm) <= 8 or len(to) > 10 or abs(len(to) - len(frm)) > 2):
            errs.append(f'{tag}：from 应为 1～8 字，to 与 from 长度差不超过 2'
                        f'（删除混入的图注可让 to 为空，最多删 30 字；补漏字时 to 须保留 from 的全部字，最多补 12 字）')
        elif not deletion and not insertion and len(frm) >= 3 and \
                sum(1 for c in set(frm) if c in to) < len(set(frm)) / 2:
            errs.append(f'{tag}：「{frm}」→「{to}」不像 OCR 形近误识，更像改写；只改认错的个别字')
        if frm == to:
            errs.append(f'{tag}：from 与 to 相同')
        if re.search(r'[,.;:!?]', to) and not re.search(r'[,.;:!?]', frm):
            errs.append(f'{tag}：不要引入英文标点')
        v = _variant_swap(frm, to, conf['keep_variants'])
        if v:
            errs.append(f'{tag}：{v}')
        if e['confidence'] not in ('high', 'low'):
            errs.append(f'{tag}：confidence 只能是 high 或 low')
        if (p, ctx) in seen:
            errs.append(f'{tag}：与前面某条重复')
        seen.add((p, ctx))
        item = {'context': ctx, 'from': frm, 'to': to, 'why': e.get('why', '')}
        # 改数字、补 3 字以上、删 5 字以上：一律人工核对原页后再上线
        risky = (re.sub(r'\D', '', frm) != re.sub(r'\D', '', to) or insertion
                 or (deletion and len(frm) > 4))
        (review if (e['confidence'] == 'low' or risky) else ok_edits).append(item)
    flags = res.get('flags', [])
    if not isinstance(flags, list):
        errs.append('flags 必须是数组（可省略）')
        flags = []
    for i, f in enumerate(flags):
        tag = f'flags 第 {i + 1} 条'
        if not isinstance(f, dict) or f.get('type') not in ('damaged', 'heading', 'split'):
            errs.append(f'{tag}：type 只能是 damaged / heading / split'); continue
        if not isinstance(f.get('para'), int) or not 0 <= f['para'] < len(paras):
            errs.append(f'{tag}：para 不存在'); continue
        if not 2 <= len(str(f.get('note', ''))) <= 80:
            errs.append(f'{tag}：note 写 2～80 字说明')
        review.append({'flag': f['type'], 'para': f['para'], 'note': f.get('note', ''),
                       'excerpt': paras[f['para']][:80]})
    return errs, ok_edits, review


def check_annotate(vol, n, res, packet):
    errs = []
    cs, links = res.get('concepts'), res.get('links')
    if not isinstance(cs, list) or not 1 <= len(cs) <= 3:
        errs.append('concepts 必须是 1～3 个 id 的数组')
    else:
        bad = [c for c in cs if c not in packet['concept_ids']]
        if bad:
            errs.append(f'concepts 里有不存在的 id：{bad}（只能从表里选）')
        if len(set(cs)) != len(cs):
            errs.append('concepts 有重复')
    cand = {c['id']: c for c in packet['candidates']}
    out_links = []
    if not isinstance(links, list) or len(links) > 3:
        errs.append('links 必须是 0～3 条的数组')
    else:
        ids = set()
        for i, l in enumerate(links):
            tag = f'links 第 {i + 1} 条'
            if not isinstance(l, dict) or 'id' not in l or 'why' not in l:
                errs.append(f'{tag}：需要 id 和 why'); continue
            if l['id'] not in cand:
                errs.append(f'{tag}：{l["id"]} 不是候选编号'); continue
            if l['id'] in ids:
                errs.append(f'{tag}：重复'); continue
            ids.add(l['id'])
            why = str(l['why'])
            nz = len(CJK.findall(why))
            if not 6 <= nz <= 24:
                errs.append(f'{tag}：why 应为 6～24 个汉字（现在 {nz}）')
            if any(g == why.strip('。') or (g in why and nz <= 8) for g in GENERIC_WHY):
                errs.append(f'{tag}：why「{why}」太笼统，写出共同的科学原理')
            c = cand[l['id']]
            out_links.append({'v': c['v'], 'p': c['p'], 't': c['t'], 'why': why.strip('。')})
    return errs, {'concepts': cs, 'links': out_links}


def check_notes(vol, n, res, packet):
    errs, out = [], []
    notes = res.get('notes')
    if not isinstance(notes, list) or len(notes) > 2:
        return ['notes 必须是 0～2 条的数组'], []
    for i, x in enumerate(notes):
        tag = f'第 {i + 1} 条'
        if x.get('kind') not in ('progress', 'correction'):
            errs.append(f'{tag}：kind 只能是 progress 或 correction')
        if not 1 <= len(str(x.get('title', ''))) <= 14:
            errs.append(f'{tag}：title 1～14 字')
        if not 40 <= len(str(x.get('text', ''))) <= 140:
            errs.append(f'{tag}：text 40～120 字左右')
        src = x.get('sources') or []
        if not src or not all(re.match(r'https?://\S+\.\S+', s) for s in src):
            errs.append(f'{tag}：至少一个 http(s) 来源链接')
        if x.get('kind') == 'correction' and (not x.get('quote') or x['quote'] not in ''.join(packet['paras'])):
            errs.append(f'{tag}：correction 必须在 quote 里原样引用本篇正文中过时的那句')
        out.append({k: x.get(k) for k in ('kind', 'year', 'title', 'text', 'quote', 'sources')} | {'status': 'draft'})
    return errs, out


def submit(kind, vol, n):
    """返回 (ok, 消息列表)"""
    pf = task_dir(kind, vol) / f'{n:03d}.json'
    if not pf.exists():
        return False, [f'没有这个任务：{kind} {vol} {n}（先运行 tasks）']
    packet = json.loads(pf.read_text())
    st = read_state(kind, vol, n)
    if st['status'] != 'pending':
        return False, [f'该任务状态为 {st["status"]}，无需重复提交（如需重做请让强模型运行 reset）']
    rf = result_path(kind, vol, n)
    msgs = []
    try:
        res = json.loads(rf.read_text())
        if res.get('n') != n:
            raise ValueError(f'"n" 应为 {n}')
    except FileNotFoundError:
        return False, [f'找不到结果文件：{rf}']
    except Exception as ex:
        res, errs = None, [f'JSON 无法解析或格式不对：{ex}']
    if res is not None:
        if kind == 'proof':
            errs, ok_edits, review = check_proof(vol, n, res, packet)
        elif kind == 'annotate':
            errs, ann = check_annotate(vol, n, res, packet)
        else:
            errs, notes = check_notes(vol, n, res, packet)
    if errs:
        st['tries'] += 1
        if st['tries'] >= MAX_TRIES:
            st['status'] = 'escalated'
            add_review(vol, kind, n, {'type': 'task_failed', 'errors': errs,
                                      'result': rf.read_text() if rf.exists() else None})
            write_state(kind, vol, n, st)
            return True, [f'已连续 {MAX_TRIES} 次未通过校验，任务已转人工/强模型审核，继续下一个任务即可。'] + errs
        write_state(kind, vol, n, st)
        return False, [f'校验未通过（第 {st["tries"]}/{MAX_TRIES} 次），请修改 {rf} 后重新提交：'] + errs
    for f, x in review_items(vol):  # 重新提交时作废本篇旧的待审项
        if x['kind'] == kind and x['n'] == n:
            x['status'] = 'superseded'
            f.write_text(json.dumps(x, ensure_ascii=False, indent=1))
    if kind == 'proof':
        corr_merge(vol, 'proof', n, ok_edits)
        for item in review:
            if 'flag' in item:
                add_review(vol, 'proof', n, {'type': 'flag', **item})
            else:
                add_review(vol, 'proof', n, {'type': 'edit', 'edit': item})
        nflag = sum(1 for x in review if 'flag' in x)
        msgs.append(f'通过：合入 {len(ok_edits)} 处修改，{len(review) - nflag} 处转人工审核，{nflag} 个问题已报告')
    elif kind == 'annotate':
        corr_update(vol, 'annotate', n, ann)
        msgs.append(f'通过：概念 {ann["concepts"]}，延伸阅读 {len(ann["links"])} 条')
    else:
        corr_update(vol, 'notes', n, notes or None)
        msgs.append(f'通过：{len(notes)} 条补注已存为草稿，需 approve 后上线')
    st['status'] = 'done'
    write_state(kind, vol, n, st)
    return True, msgs


def reset(kind, vol, n):
    write_state(kind, vol, n, {'status': 'pending', 'tries': 0})


def approve_notes(vol, n):
    f = corr_file(vol, 'notes')
    d = json.loads(f.read_text()) if f.exists() else {}
    items = d.get(str(n), [])
    for x in items:
        x['status'] = 'approved'
    corr_update(vol, 'notes', n, items or None)
    return len(items)


def review_items(vol=None):
    base = WORK / 'review'
    out = []
    for f in sorted(base.glob(f'{vol or "*"}/*.json')):
        x = json.loads(f.read_text())
        if x['status'] == 'pending':
            out.append((f, x))
    return out


def review_decide(rid, accept):
    for f, x in review_items():
        if x['id'] != rid:
            continue
        if accept and x['type'] == 'edit':
            cf = corr_file(x['vol'], 'proof')
            d = json.loads(cf.read_text()) if cf.exists() else {}
            lst = d.get(str(x['n']), [])
            if x['edit'] not in lst:
                lst.append(x['edit'])
            corr_update(x['vol'], 'proof', x['n'], lst)
        if accept and x['type'] == 'task_failed':
            reset(x['kind'], x['vol'], x['n'])
        x['status'] = 'accepted' if accept else 'rejected'
        f.write_text(json.dumps(x, ensure_ascii=False, indent=1))
        return x
    return None
