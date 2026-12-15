#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""质检闸门：对已构建的册打分，FAIL 时必须升级给强模型/人工，不得继续发布。
  python3 tools/audit.py --vol 动物_1              # 完整质检（需先 build）
  python3 tools/audit.py --vol 数学_1 --preflight  # 只看目录/页码（OCR 后、build 前即可跑）
退出码：0=PASS/WARN，2=FAIL
"""
import argparse, json, re, sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP / 'tools'))
import build as B

END = ('。', '！', '？', '；', '”', '’', '…', '）')


def load_js(path):
    s = Path(path).read_text()
    return json.loads(s[s.index('=') + 1:].rstrip().rstrip(';'))


def stem_of(vol):
    hits = [s for s in B.all_stems() if B.vol_key(s) == vol]
    if not hits:
        sys.exit(f'没有这一册：{vol}')
    return hits[0]


def toc_checks(G, pages, max_page, off_ratio, items):
    """pages：按目录顺序的起始印刷页列表"""
    n = len(pages)
    items.append(('目录篇数', n, n > 0, 'fail', '目录解析不到篇目'))
    if not n:
        return
    ppa = max_page / n
    items.append(('每篇平均页数', round(ppa, 2),
                  G['toc_pages_per_article_min'] <= ppa <= G['toc_pages_per_article_max'], 'fail',
                  f'应在 {G["toc_pages_per_article_min"]}~{G["toc_pages_per_article_max"]} 之间，过大说明目录漏条'))
    gaps = [b - a for a, b in zip(pages, pages[1:])] + [max_page - pages[-1]]
    gap = max(gaps)
    items.append(('目录最大页距', gap, gap <= G['toc_max_gap_pages'], 'fail',
                  f'相邻两篇相隔 >{G["toc_max_gap_pages"]} 页，多半漏识别了目录行'))
    items.append(('页码偏移一致率', round(off_ratio, 3), off_ratio >= G['offset_ratio_min'], 'fail',
                  '页脚页码与 PDF 页序对不齐，跳转原页会错位'))


def audit(vol, preflight=False):
    G = B.pipeline_conf()['gates']
    stem = stem_of(vol)
    items = []
    if preflight:
        pages = B.load_pages(stem)
        toc = B.catalog_entries(stem_of(vol), pages)
        off = B.offset_of(pages)
        ratio, _ = B.offset_stats(pages)
        max_page = max(pages) - off
        toc_checks(G, [t[1] for t in toc], max_page, ratio, items)
    else:
        vf = APP / 'data' / 'vols' / f'{vol}.js'
        df = APP / '.work' / 'diag' / f'{vol}.json'
        if not vf.exists() or not df.exists():
            sys.exit(f'{vol} 尚未构建，先运行 build')
        v, d = load_js(vf), json.loads(df.read_text())
        arts = v['articles']
        toc_checks(G, [t[2] for t in v['toc']], v['maxPage'], d['offset_ratio'], items)
        hit = d['anchor_hits'] / max(1, d['toc_count'])
        items.append(('篇名定位率', round(hit, 3), hit >= G['anchor_hit_ratio_min'], 'fail',
                      '正文里找不到篇名，篇目切分会串篇'))
        off = d.get('anchor_offpage', [])
        r_off = len(off) / max(1, d['toc_count'])
        items.append(('篇名不在目录页', len(off), r_off <= G['anchor_offpage_ratio_max'], 'fail',
                      f'篇名在正文里定位到了别的页，多半错认成正文小标题，篇首会串到上一篇：篇号 {off[:10]}'))
        frag = []
        tails = {}
        for t in v['toc']:
            s = t[1]
            for k in range(8, len(s)):
                tails.setdefault(s[-k:], t[0])
        for a in arts:
            for p in a['paras']:
                for k in range(min(len(p), 30), 7, -1):
                    if p[-k:] in tails and tails[p[-k:]] != a['n'] and p[-k:] != p:
                        frag.append(a['n']); break
        items.append(('篇名残片混入正文', len(frag), len(frag) <= G['title_fragment_max'], 'warn',
                      f'段尾粘着别篇篇名的后半截：篇号 {frag[:10]}'))
        empty = [a['n'] for a in arts if a['chars'] < 40]  # 40 字以下才视为空篇；确有短问答
        items.append(('空篇数', len(empty), len(empty) <= G['empty_articles_max'], 'fail', f'篇号 {empty[:10]}'))
        bad_start = [a['n'] for a in arts if a['paras'] and a['paras'][0][:1] in '，。？！、；：”）」']
        items.append(('篇首残句', len(bad_start), len(bad_start) <= G['bad_start_max'], 'fail', f'篇号 {bad_start[:10]}'))
        bad_end = [a['n'] for a in arts if a['paras'] and not a['paras'][-1].endswith(END)]
        r = len(bad_end) / max(1, len(arts))
        items.append(('篇末不完整率', round(r, 3), r <= G['bad_end_ratio_max'], 'warn', f'篇号 {bad_end[:12]}'))
        paras = [p for a in arts for p in a['paras']]
        short = sum(1 for p in paras if len(p) <= 30) / max(1, len(paras))
        items.append(('碎段比例', round(short, 3), short <= G['short_para_ratio_max'], 'fail',
                      '≤30 字的段落过多，排版会碎'))
        mis = sum(1 for a in arts for t, py in zip(a['paras'], a['py'])
                  if len(re.findall(r'[\u4e00-\u9fff]', t)) != len(py.split()))
        items.append(('拼音错位段', mis, mis <= G['pinyin_misaligned_max'], 'fail', '拼音与汉字数不等'))
        stale = d.get('proof_stale', [])
        items.append(('失效校对条目', len(stale), len(stale) <= G['proof_stale_max'], 'warn',
                      '校对上下文在新正文里找不到（构建逻辑变动所致），需复核'))
        ill_f = APP / 'data' / 'illus.js'
        ill = load_js(ill_f).get(stem, {}) if ill_f.exists() else {}
        nill = sum(len(x) for x in ill.values())
        items.append(('插图数', nill, nill > 0, 'warn', '没有裁出插图，检查 illus 步骤'))
    status = 'PASS'
    for name, val, ok, level, hint in items:
        if not ok:
            status = 'FAIL' if level == 'fail' else (status if status == 'FAIL' else 'WARN')
    rep = {'vol': vol, 'mode': 'preflight' if preflight else 'full', 'status': status,
           'items': [{'name': n, 'value': v, 'ok': ok, 'level': lv, 'hint': h} for n, v, ok, lv, h in items]}
    return rep


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vol', required=True)
    ap.add_argument('--preflight', action='store_true')
    a = ap.parse_args()
    rep = audit(a.vol, a.preflight)
    out = APP / '.work' / 'audit'
    out.mkdir(parents=True, exist_ok=True)
    (out / f'{a.vol}{".pre" if a.preflight else ""}.json').write_text(json.dumps(rep, ensure_ascii=False, indent=1))
    print(f'【{a.vol}】{rep["mode"]} 质检：{rep["status"]}')
    for it in rep['items']:
        mark = '✓' if it['ok'] else ('✗' if it['level'] == 'fail' else '!')
        print(f'  {mark} {it["name"]}: {it["value"]}' + ('' if it['ok'] else f'  ← {it["hint"]}'))
    sys.exit(2 if rep['status'] == 'FAIL' else 0)


if __name__ == '__main__':
    main()
