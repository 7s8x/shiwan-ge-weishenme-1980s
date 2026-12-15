#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 export/ 的静态 HTML 合成一部带书签的合订本 PDF。
结构：全书总目录 → 各册目录 → 已上线册的每篇正文；书签为「册 → 篇」两级。
  python3 tools/export_pdf.py                       # 全部已上线册
  python3 tools/export_pdf.py --limit 3 --vol 动物_1  # 快速试跑
  python3 tools/export_pdf.py --pinyin             # 正文带逐字拼音
  python3 tools/export_pdf.py --force              # 重打所有篇页
输出：export/十万个为什么·合订本.pdf
"""
import argparse, json, subprocess, sys, time
from pathlib import Path

from pypdf import PdfReader, PdfWriter

APP = Path(__file__).resolve().parents[1]
OUT = APP / 'export'
CACHE = APP / '.work' / 'pdf'
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
sys.path.insert(0, str(APP / 'tools'))
import build as B
from export_html import load_js


def print_pdf(html, dest, force=False, q=''):
    if dest.exists() and not force and not q:
        return len(PdfReader(str(dest)).pages)
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [CHROME, '--headless', '--disable-gpu', '--no-sandbox', '--no-pdf-header-footer',
           '--virtual-time-budget=3000', f'--print-to-pdf={dest}', html.as_uri() + q]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if not dest.exists():
        raise RuntimeError(f'打印失败 {html.name}: {r.stderr[-300:]}')
    return len(PdfReader(str(dest)).pages)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vol', default='')
    ap.add_argument('--limit', type=int, default=0, help='每册最多打印几篇（0=全部）')
    ap.add_argument('--pinyin', action='store_true')
    ap.add_argument('--force', action='store_true')
    ap.add_argument('--no-compact', action='store_true', help='跳过去重压缩（默认会合并重复字体/图片对象，体积约减 1/3）')
    ap.add_argument('--print-only', action='store_true', help='只打印篇页到 .work/pdf/<册>/，不合并（供按册并行）')
    ap.add_argument('--merge-only', action='store_true', help='只合并已打印的篇页与目录（主 Agent 串行执行）')
    a = ap.parse_args()
    if not Path(CHROME).exists():
        sys.exit('缺少 Google Chrome')
    man = load_js(APP / 'data' / 'manifest.js')
    cat = load_js(APP / 'data' / 'catalog.js')
    order = [m['id'] for m in man['volumes']]
    built = [s for s in man['builtIds'] if not a.vol or B.vol_key(s) == a.vol]
    CACHE.mkdir(parents=True, exist_ok=True)
    q = '?py=1' if a.pinyin else ''

    parts = []   # (pdf路径, 标题, 层级, 册key)
    t = time.time()
    def src(name):
        return CACHE / f'{name}.pdf'
    if not a.print_only:
        print('打印全书总目录…', flush=True)
        print_pdf(OUT / 'index.html', src('全书总目录'), a.force)
        for stem in order:
            key = B.vol_key(stem)
            f = OUT / key / 'index.html'
            if not f.exists():
                continue
            print(f'打印《{cat[stem]["name"]}》目录…', flush=True)
            print_pdf(f, src(key + '_目录'), a.force)
    parts.append((src('全书总目录'), '全书总目录', 0, None))
    for stem in order:
        key = B.vol_key(stem)
        if (OUT / key / 'index.html').exists():
            parts.append((src(key + '_目录'), f'《{cat[stem]["name"]}》目录', 1, key))
    for stem in built:
        key = B.vol_key(stem)
        v = load_js(APP / 'data' / 'vols' / f'{key}.js')
        arts = v['articles'][:a.limit] if a.limit else v['articles']
        if not a.merge_only:
            print(f'打印《{cat[stem]["name"]}》{len(arts)} 篇…', flush=True)
            for i, art in enumerate(arts, 1):
                f = OUT / key / f'{art["n"]:03d}.html'
                d = CACHE / key / f'{art["n"]:03d}.pdf'
                print_pdf(f, d, a.force, q)
                if i % 20 == 0:
                    print(f'  {i}/{len(arts)}（{time.time() - t:.0f}s）', flush=True)
        for art in arts:
            parts.append((CACHE / key / f'{art["n"]:03d}.pdf',
                          f'第 {art["n"]} 篇 {art["title"]}', 2, key))

    if a.print_only:
        print(f'打印完成（不合并），篇页缓存在 {CACHE}，用时 {time.time() - t:.0f}s')
        return
    missing = [str(f) for f, _, _, _ in parts if not f.exists()]
    if missing:
        sys.exit(f'缺少 {len(missing)} 个待合并 PDF，先运行 print-only 补齐：{missing[:3]}')
    print('合并并写入书签…', flush=True)
    w = PdfWriter()
    page_no = 0
    parents = {}
    for f, title, level, key in parts:
        r = PdfReader(str(f))
        start = page_no
        for pg in r.pages:
            w.add_page(pg)
            page_no += 1
        if level == 0:
            parents['root'] = w.add_outline_item(title, start)
        elif level == 1:
            parents[key] = w.add_outline_item(title, start)  # 册为顶层书签
        else:
            w.add_outline_item(title, start, parent=parents.get(key, parents['root']))
    if not a.no_compact:
        print('去重压缩（合并重复字体/图片对象）…', flush=True)
        w.compress_identical_objects()
    dest = OUT / '十万个为什么·合订本.pdf'
    with open(dest, 'wb') as fh:
        w.write(fh)
    print(f'完成：{dest}（{page_no} 页，{len(parts)} 个书签项，用时 {time.time() - t:.0f}s）')


if __name__ == '__main__':
    main()
