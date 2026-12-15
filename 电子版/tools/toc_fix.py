#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补识别目录页右侧的页码列：某些扫描页该列墨迹太淡，300dpi 整页 OCR 会整列漏掉。
按册运行，只写 .work/ocr/<册>/toc_hi.json。
  python3 tools/toc_fix.py --vol 气象_1 [--force]
"""
import argparse, json, re, shutil, subprocess, sys
from pathlib import Path

from PIL import Image

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
WORK = APP / '.work'
OCR = WORK / 'bin' / 'ocr'
DOTS = re.compile(r'[•·．.]+')
NUM = re.compile(r'^[•·．.\-—一\s]*(\d{1,3})[•·．.\s]*$')
sys.path.insert(0, str(APP / 'tools'))
import build as B


def stem_of(vol):
    hits = [s for s in B.all_stems() if B.vol_key(s) == vol]
    if not hits:
        sys.exit(f'没有这一册：{vol}')
    return hits[0]


def number_rows(rows):
    out = []
    for y, x, h, t in rows:
        if x > 0.6:
            m = NUM.match(DOTS.sub(' ', t).strip())
            if m:
                out.append((y, int(m.group(1))))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vol', required=True)
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    stem = stem_of(a.vol)
    base = WORK / 'ocr' / stem
    hif = base / 'toc_hi.json'
    if not hif.exists():
        sys.exit('缺少 toc_hi.json，先运行 ocr')
    hi = {int(k): v for k, v in json.loads(hif.read_text()).items()}
    meta = json.loads((base / 'meta.json').read_text())
    todo = []
    for pg in meta.get('toc_pages', []):
        rows = hi.get(pg, [])
        titles = [r for r in rows if r[1] < 0.45 and 0.1 < r[0] < 0.88 and len(DOTS.sub('', r[3]).strip()) > 4]
        nums = number_rows(rows)
        if len(titles) - len(nums) > 3 or a.force:
            todo.append((pg, len(titles), len(nums)))
    if not todo:
        print(f'{a.vol}: 目录页码列完整，无需补识别')
        return
    print(f'{a.vol}: 需补 {len(todo)} 页 {todo}', flush=True)
    tmp = WORK / 'tmp' / f'tocfix_{a.vol}'
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    added = 0
    for pg, nt, nn in todo:
        subprocess.run(['pdftoppm', '-f', str(pg), '-l', str(pg), '-r', '400', '-gray',
                        '-jpeg', '-jpegopt', 'quality=92', '-singlefile',
                        str(ROOT / (stem + '.pdf')), str(tmp / 'pg')], check=True, capture_output=True)
        f = tmp / 'pg.jpg'
        im = Image.open(f).convert('L')
        W, H = im.size
        x0 = int(W * 0.58)
        crop = tmp / 'right.jpg'
        im.crop((x0, 0, W, H)).save(crop, 'JPEG', quality=92)
        res = subprocess.run([str(OCR), str(crop)], capture_output=True, text=True, check=True)
        found = []
        for line in res.stdout.splitlines():
            if line.startswith('===FILE') or '\t' not in line:
                continue
            y, x, h, t = line.split('\t', 3)
            m = NUM.match(DOTS.sub(' ', t).strip())
            if not m:
                continue
            yf, xf, hf = float(y), 0.58 + float(x) * (W - x0) / W, float(h)
            if xf > 0.6 and 0.1 < yf < 0.9:
                found.append([round(yf, 4), round(xf, 4), round(hf, 4), str(int(m.group(1)))])
        old = hi.setdefault(pg, [])
        have = [y for y, _ in number_rows(old)]
        for r in found:
            if not any(abs(r[0] - y) < 0.004 for y in have):
                old.append(r); have.append(r[0]); added += 1
        print(f'  目录页 {pg}: 标题 {nt} 原有页码 {nn} 补回 {len(found)} 个候选', flush=True)
        f.unlink(missing_ok=True); crop.unlink(missing_ok=True)
    hif.write_text(json.dumps(hi, ensure_ascii=False))
    shutil.rmtree(tmp, ignore_errors=True)
    print(f'{a.vol}: 共补入 {added} 个页码行，已写回 {hif}')


if __name__ == '__main__':
    main()
