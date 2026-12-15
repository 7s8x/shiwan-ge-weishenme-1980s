#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从扫描页裁出插图，按篇归集，生成 data/illus.js 与 assets/illus/。
原理：OCR 文字行可还原「文字掩膜」，掩膜之外仍有墨迹的连续带即插图区。
用法：python3 tools/illus.py --vol 动物_1
依赖：numpy、Pillow、pdfimages（poppler）、.work/ocr 缓存。
"""
import argparse, glob, json, os, re, shutil, subprocess, sys
from pathlib import Path

import numpy as np
from PIL import Image

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
TMP_ROOT = APP / '.work' / 'tmp'
OUT_IMG = APP / 'assets' / 'illus'
ILLUS_JS = APP / 'data' / 'illus.js'
sys.path.insert(0, str(APP / 'tools'))
import build as B


def tmp_dir(stem):
    return TMP_ROOT / f'illus_{stem.split("》")[-1]}'


def page_images(stem):
    TMP = tmp_dir(stem)
    TMP.mkdir(parents=True, exist_ok=True)
    for f in TMP.glob('*.png'):
        f.unlink()
    subprocess.run(['pdfimages', '-png', str(ROOT / (stem + '.pdf')), str(TMP / 'p')],
                   check=True, capture_output=True)
    return sorted(TMP.glob('p-*.png'))


def text_mask(pages, pdf, shape):
    mask = np.zeros(shape, dtype=bool)
    H, W = 1500, 983  # 归一化坐标换算所用的原始扫描尺寸
    for y, x, h, t in pages.get(pdf, []):
        if not (0.05 < y < 0.9):
            continue
        n = len([c for c in t if '\u4e00' <= c <= '\u9fff']) or len(t) * 0.6
        cw = h * (H / W) * 0.98
        y0 = int((y - 0.004) * shape[0]); y1 = int((y + h + 0.004) * shape[0])
        x0 = int((x - 0.012) * shape[1]); x1 = int(min(1, x + cw * n + 0.02) * shape[1])
        mask[max(0, y0):min(shape[0], y1), max(0, x0):min(shape[1], x1)] = True
    return mask


def bands_of(outside, min_h=0.06, min_ink=0.012, row_thr=8):
    row = outside.sum(1)
    out, st = [], None
    for i, v in enumerate(row):
        if v > row_thr and st is None:
            st = i
        elif v <= row_thr and st is not None:
            if i - st > 10: out.append((st, i))
            st = None
    if st is not None and len(row) - st > 10:
        out.append((st, len(row)))
    return [(s, e) for s, e in out
            if (e - s) / outside.shape[0] > min_h and outside[s:e, :].mean() > min_ink]


def x_range(outside, s, e):
    col = outside[s:e, :].sum(0)
    thr = max(3, (e - s) * 0.008)
    clusters, st = [], None
    for i, v in enumerate(col):
        if v > thr and st is None: st = i
        elif v <= thr and st is not None:
            if i - st > 12: clusters.append((st, i))
            st = None
    if st is not None and len(col) - st > 12:
        clusters.append((st, len(col)))
    if not clusters: return None
    # 合并靠得近的簇（线描图常被空白笔触断开）
    merged = [list(clusters[0])]
    for a, b in clusters[1:]:
        if a - merged[-1][1] < col.shape[0] * 0.04: merged[-1][1] = b
        else: merged.append([a, b])
    a, b = max(merged, key=lambda c: c[1] - c[0])
    if (b - a) / col.shape[0] < 0.08: return None
    return a, b


def caption_of(pages, pdf, y0, y1):
    words = []
    for y, x, h, t in pages.get(pdf, []):
        if y0 - 0.02 <= y <= y1 + 0.02 and h < 0.021 and 2 <= len(t.strip('•·. ')) <= 14:
            words.append((y, x, t.strip('•·. ')))
    words.sort()
    return ' · '.join(w[2] for w in words[:6])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vol', required=True, help='如 动物_1')
    a = ap.parse_args()
    stems = sorted(p.stem for p in ROOT.glob('*.pdf') if p.stem.endswith(a.vol))
    if len(stems) != 1:
        sys.exit(f'找不到唯一的册：{a.vol}')
    all_illus = {}
    if ILLUS_JS.exists():
        s = ILLUS_JS.read_text()
        all_illus = json.loads(s[s.index('=') + 1:].rstrip().rstrip(';'))
    for stem in stems:
        vol = stem.replace('《十万个为什么》', '')
        outdir = OUT_IMG / vol
        outdir.mkdir(parents=True, exist_ok=True)
        for f in outdir.glob('*.jpg'): f.unlink()
        pages = B.load_pages(stem)
        offset = B.offset_of(pages)
        toc = B.catalog_entries(stem, pages)
        art_at = {}
        for i, (t, p, _) in enumerate(toc, 1):
            art_at[p] = i
        files = page_images(stem)
        maxp = max(p for p in pages) - offset
        result = {}
        count = 0
        for k, f in enumerate(files, 1):
            pdf = k
            printed = pdf - offset
            if printed < 1 or printed > maxp or pdf not in pages:
                continue
            im = Image.open(f).convert('L')
            W, H = im.size
            sm = np.array(im.resize((W // 4, H // 4)))
            ink = sm < 175
            outside = ink & (~text_mask(pages, pdf, sm.shape))
            outside[int(0.9 * sm.shape[0]):, :] = False
            regions = []
            for s, e in bands_of(outside):
                xr = x_range(outside, s, e)
                if not xr: continue
                # 同一幅高图被空白笔触切成上下两段时合并
                if regions and (s - regions[-1][1]) < sm.shape[0] * 0.07:
                    pa, pb = regions[-1][2]
                    ov = min(pb, xr[1]) - max(pa, xr[0])
                    if ov > 0.5 * min(pb - pa, xr[1] - xr[0]):
                        regions[-1] = (regions[-1][0], e, (min(pa, xr[0]), max(pb, xr[1])))
                        continue
                regions.append((s, e, xr))
            for bi, (s, e, (sx, ex)) in enumerate(regions):
                pad_y, pad_x = int(sm.shape[0] * 0.008), int(sm.shape[1] * 0.012)
                box = (max(0, (sx - pad_x) * 4), max(0, (s - pad_y) * 4),
                       min(W, (ex + pad_x) * 4), min(H, (e + pad_y) * 4))
                crop = Image.open(f).convert('RGB').crop(box)
                if crop.width < 90 or crop.height < 90: continue
                name = f'p{printed:03d}_{bi}.jpg'
                crop.save(outdir / name, 'JPEG', quality=88, optimize=True)
                # 归到印刷页所在的篇
                n = 1
                for p in sorted(art_at):
                    if p <= printed: n = art_at[p]
                    else: break
                result.setdefault(n, []).append({
                    'src': 'assets/illus/' + vol + '/' + name,
                    'page': printed,
                    'caption': caption_of(pages, pdf, s / sm.shape[0], e / sm.shape[0]),
                })
                count += 1
        # 按册写入独立缓存，再汇总；多个子 Agent 并行时不会互相覆盖
        cache = APP / '.work' / 'illus'
        cache.mkdir(parents=True, exist_ok=True)
        tmpf = cache / f'{vol}.json.part'
        tmpf.write_text(json.dumps({stem: result}, ensure_ascii=False))
        tmpf.replace(cache / f'{vol}.json')
        shutil.rmtree(tmp_dir(stem), ignore_errors=True)
        print(f'{stem}: {count} 张插图, 覆盖 {len(result)} 篇', flush=True)
    all_illus = {}
    for f in sorted((APP / '.work' / 'illus').glob('*.json')):
        all_illus.update(json.loads(f.read_text()))
    (APP / 'data').mkdir(exist_ok=True)
    tmpjs = ILLUS_JS.with_suffix('.js.part')
    tmpjs.write_text(
        'window.SWHY_ILLUS=' + json.dumps(all_illus, ensure_ascii=False, separators=(',', ':')) + ';\n')
    tmpjs.replace(ILLUS_JS)
    print('DONE')


if __name__ == '__main__':
    main()
