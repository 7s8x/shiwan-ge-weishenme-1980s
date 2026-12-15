#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量 OCR：渲染 PDF 页并用 macOS Vision 识别中文，产出 build.py 需要的缓存。
用法：
  python3 tools/ocr_all.py --vol 动物_2            # 正文 220dpi + 目录 300dpi，断点续跑
  python3 tools/ocr_all.py --vol 动物_2 --force    # 丢弃旧缓存重识别
缓存：.work/ocr/<册>/chunks/*.json、toc_hi.json、meta.json（complete=true 表示完成）
"""
import argparse, glob, json, os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
WORK = APP / '.work'
CACHE = WORK / 'ocr'
BIN = WORK / 'bin' / 'ocr'
BODY_DPI, TOC_DPI, CHUNK = 220, 300, 40


def ensure_ocr():
    if BIN.exists():
        return
    BIN.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(['swiftc', '-O', str(APP / 'tools' / 'ocr.swift'), '-o', str(BIN)], check=True)


def stem_of(vol):
    hits = [p.stem for p in ROOT.glob('*.pdf') if p.stem.endswith(vol)]
    if len(hits) != 1:
        sys.exit(f'找不到唯一的册：{vol}（可选：{", ".join(sorted(p.stem.split("》")[-1] for p in ROOT.glob("*.pdf")))}）')
    return hits[0]


def pdf_pages(stem):
    out = subprocess.run(['pdfinfo', str(ROOT / (stem + '.pdf'))], capture_output=True, text=True).stdout
    return int(re.search(r'Pages:\s+(\d+)', out).group(1))


def ocr_range(stem, start, end, dpi, tmpdir):
    tmpdir.mkdir(parents=True, exist_ok=True)
    subprocess.run(['pdftoppm', '-f', str(start), '-l', str(end), '-r', str(dpi), '-gray',
                    '-jpeg', '-jpegopt', 'quality=90', str(ROOT / (stem + '.pdf')), str(tmpdir / 'pg')],
                   check=True, capture_output=True)
    files = sorted(glob.glob(str(tmpdir / 'pg-*.jpg')))
    res = subprocess.run([str(BIN)] + files, capture_output=True, text=True, check=True)
    pages, cur = {}, None
    for line in res.stdout.splitlines():
        if line.startswith('===FILE '):
            cur = int(re.search(r'pg-(\d+)\.jpg', line).group(1))
            pages[cur] = []
        elif cur is not None and '\t' in line:
            y, x, h, t = line.split('\t', 3)
            pages[cur].append([round(float(y), 4), round(float(x), 4), round(float(h), 4), t])
    shutil.rmtree(tmpdir, ignore_errors=True)
    return pages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vol', required=True, help='如 动物_2')
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--force', action='store_true')
    a = ap.parse_args()
    ensure_ocr()
    stem = stem_of(a.vol)
    n = pdf_pages(stem)
    base = CACHE / stem
    meta_f = base / 'meta.json'
    meta = json.loads(meta_f.read_text()) if meta_f.exists() else {}
    if a.force or meta.get('dpi', 0) < BODY_DPI:
        shutil.rmtree(base / 'chunks', ignore_errors=True)
        (base / 'toc_hi.json').unlink(missing_ok=True)
    chunks = base / 'chunks'
    chunks.mkdir(parents=True, exist_ok=True)
    meta = {'dpi': BODY_DPI, 'pages': n, 'complete': False}
    meta_f.write_text(json.dumps(meta, ensure_ascii=False))

    todo = [s for s in range(1, n + 1, CHUNK) if not (chunks / f'{s:04d}.json').exists()]
    print(f'{stem}: {n} 页，待识别 {len(todo)} 批（{BODY_DPI}dpi）', flush=True)

    def job(s):
        pages = ocr_range(stem, s, min(n, s + CHUNK - 1), BODY_DPI, WORK / 'tmp' / f'{stem}_{s:04d}')
        tmp = chunks / f'{s:04d}.json.part'
        tmp.write_text(json.dumps(pages, ensure_ascii=False))
        tmp.rename(chunks / f'{s:04d}.json')
        return s, len(pages)

    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(job, s) for s in todo]
        for i, f in enumerate(as_completed(futs), 1):
            s, c = f.result()
            print(f'  [{i}/{len(todo)}] 第 {s} 页起 {c} 页', flush=True)

    # 目录页用 300dpi 重识别（目录行字小、点线多，低分辨率易丢页码）
    sys.path.insert(0, str(APP / 'tools'))
    import build as B
    pages = B.load_pages(stem, use_toc_hi=False)
    tp = B.toc_pages(pages)
    if tp:
        hi = ocr_range(stem, min(tp), max(tp), TOC_DPI, WORK / 'tmp' / f'{stem}_toc')
        (base / 'toc_hi.json').write_text(json.dumps(hi, ensure_ascii=False))
    got = set()
    for f in chunks.glob('*.json'):
        got |= set(int(k) for k in json.loads(f.read_text()))
    meta.update({'ocr_pages': len(got), 'complete': len(got) == n, 'toc_pages': tp, 'toc_hi': bool(tp)})
    meta_f.write_text(json.dumps(meta, ensure_ascii=False))
    print(f'完成：{len(got)}/{n} 页，目录页 {tp}', flush=True)
    if len(got) != n:
        sys.exit('OCR 页数不完整，请重跑同一命令（会自动续跑）')


if __name__ == '__main__':
    main()
