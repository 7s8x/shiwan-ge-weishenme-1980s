#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把已构建的数据导出为按篇分章、适合微信读书重排的 EPUB3。

结构与 print 导向的 HTML 一致：册封面 → 目录 → 每篇（正文、插图在前，
知识导读、当代科学进展附于该篇之后）。正文默认纯汉字连续段落：
微信读书内嵌 WebView 对 ruby/rt 注音支持不可靠，加 --pinyin 才写字级 ruby。

  python3 tools/export_epub.py                      # 全部已上线册
  python3 tools/export_epub.py --vol 动物_1          # 单册
  python3 tools/export_epub.py --pinyin             # 正文带逐字拼音（先试一册）
输出：export/books/12-15 EPUB/<册>.epub
"""
import argparse, html, json, re, sys, uuid, zipfile
from datetime import datetime, timezone
from pathlib import Path

from pypdf import PdfReader

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
OUT = APP / 'export' / 'books' / '12-15 EPUB'
sys.path.insert(0, str(APP / 'tools'))
import build as B
from export_html import load_js

CJK = re.compile(r'[\u4e00-\u9fff]')
XH = '<?xml version="1.0" encoding="utf-8"?>\n'


def e(s):
    return html.escape(str(s or ''), quote=True)


def rich(text, py, pinyin):
    """正文段落：默认纯文本；--pinyin 时写字级 ruby。"""
    if not pinyin or not py:
        return e(text)
    syl = py.split(' ')
    i, out = 0, ''
    for ch in text:
        if CJK.match(ch):
            out += f'<ruby>{e(ch)}<rt>{e(syl[i] if i < len(syl) else "")}</rt></ruby>'
            i += 1
        else:
            out += e(ch)
    return out


def xhtml(title, body):
    return (XH + '<html xmlns="http://www.w3.org/1999/xhtml" xml:lang="zh-CN">'
            f'<head><title>{e(title)}</title><link rel="stylesheet" type="text/css" href="style.css"/></head>'
            f'<body>{body}</body></html>')


CSS = """\
body { font-family: serif; line-height: 1.8; margin: 0 1em; }
h1 { font-size: 1.4em; text-align: center; margin: 1.2em 0 .6em; }
h2 { font-size: 1em; color: #555; margin: 1em 0 .5em; }
p { margin: 0 0 .8em; text-indent: 2em; }
.meta, .foot, .author, .figcaption, .links { font-size: .8em; color: #888; text-indent: 0; }
.author { text-align: right; }
.figure { margin: 1em 0; text-align: center; }
.figure img { max-width: 100%; height: auto; }
.card, .prog { margin: 1.2em 0; padding: .4em 1em; border-left: 3px solid #999; }
.card p, .prog p { font-size: .9em; }
.foot { margin-top: 1.5em; border-top: 1px solid #ddd; padding-top: .5em; }
ruby rt { font-size: .5em; color: #666; }
.cover { text-align: center; margin: 0; padding: 0; }
.cover img { max-width: 100%; height: auto; }
.toc ol { line-height: 2; }
.toc li { font-size: .95em; }
"""


def clean_caption(s):
    return ' · '.join([t for t in str(s or '').split(' · ') if re.fullmatch(r'[\u4e00-\u9fff]{2,8}', t)][:4])


def chapter(a, cat, concepts, subj, ill, cmap, total, pinyin):
    """单篇一章：正文与插图在前，知识导读、当代科学进展在后。"""
    n, name = a['n'], cat['name']
    pgs = f"印刷页 {a['page']}" + (f"—{a['last']}" if a.get('last', a['page']) > a['page'] else '')
    b = [f'<h1>{e(a["title"])}</h1>', f'<p class="meta">第 {n} 篇 · {e(name)} · {e(pgs)}</p>']
    b.append('<div class="body">')
    for t, py in zip(a['paras'], a['py']):
        b.append(f'<p>{rich(t, py, pinyin)}</p>')
    if a.get('author'):
        b.append(f'<p class="author">（{e(a["author"])}）</p>')
    b.append('</div>')

    figs = ill.get(str(n), [])
    imgs = []
    if figs:
        b.append(f'<h2>本篇插图 · {len(figs)} 幅</h2>')
        for x in figs:
            src = Path(x['src']).name
            imgs.append((src, str(APP / x['src'])))
            cap = clean_caption(x.get('caption'))
            b.append(f'<div class="figure"><img src="images/{e(src)}" alt="{e(cap or "插图")}"/>'
                     f'<p class="figcaption">{(e(cap) + " · ") if cap else ""}原页第 {x["page"]} 页</p></div>')

    b.append('<div class="card"><h2>知识导读</h2>')
    b.append(f'<p>{e(a["summary"])}</p>')
    if a.get('core'):
        b.append(f'<p>核心概念：{e("、".join(a["core"]))}</p>')
    if a.get('links'):
        b.append('<div class="links"><p>另见：</p>')
        for l in a['links']:
            other = (B.CATALOG_NAME.get(l['v']) if hasattr(B, 'CATALOG_NAME') else None) or l['v'].split('》')[-1]
            b.append(f'<p>{e(l["t"])} · 另见《{e(other)}》第 {l["p"]} 页 · 关联「{e(l["c"])}」</p>')
        b.append('</div>')
    b.append('</div>')

    notes = [x for x in a.get('notes', []) if x.get('status') == 'approved']
    items = [cmap[x] for x in a.get('progress', []) if x in cmap]
    subject = subj.get(cat['subject'], {})
    if notes or items or subject:
        b.append('<div class="prog"><h2>当代科学进展 · 按主题补注</h2>')
        b.append('<p>本书成书于 1980 年代，以下补入此后确立的科学进展。</p>')
        for x in notes:
            yr = x.get('year') or '今天'
            s = f'<b>{e(yr)} · {e(x["title"])}</b>'
            b.append(f'<p>{s}<br/>{e(x["text"])}'
                     + (f'<br/>来源：{e("、".join(x.get("sources") or []))}' if x.get('sources') else '') + '</p>')
        for c in items:
            nt = c['note']
            b.append(f'<p><b>{e(nt["year"])} · {e(nt["title"])}</b> · {e(c["name"])}'
                     f'<br/>{e(nt["text"])}<br/>来源：{e(nt["source"])}</p>')
        if subject:
            b.append(f'<p><b>{e(subject.get("year", ""))} · {e(subject["title"])}</b>'
                     f'<br/>{e(subject["text"])}<br/>来源：{e(subject["source"])}</p>')
        b.append('</div>')
    b.append(f'<p class="foot">《{e(name)}》第 {n}/{total} 篇 · {e(pgs)}</p>')
    return xhtml(f'第 {n} 篇 {a["title"]}', '\n'.join(b)), imgs


def build_volume(stem, key, cat, concepts, subj, all_ill, man, out, pinyin):
    arts = load_js(APP / 'data' / 'vols' / f'{key}.js')['articles']
    c = cat[stem]
    name = c['name']
    ill = all_ill.get(stem, {})
    cmap = {x['id']: x for x in concepts}
    title = f'十万个为什么 · {name}'
    uid = 'urn:uuid:' + str(uuid.uuid5(uuid.NAMESPACE_URL, f'swhy-epub:{key}'))
    files = {}

    files['META-INF/container.xml'] = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        '</rootfiles></container>')
    files['OEBPS/style.css'] = CSS

    # 封面：原书扫描件第一页的内嵌 JPEG
    cover = PdfReader(str(ROOT / c['pdf'])).pages[0].images[0].data
    if not cover.startswith(b'\xff\xd8'):
        raise RuntimeError(f'{key}: 原书首页不是 JPEG')
    files['OEBPS/cover.jpg'] = cover
    files['OEBPS/cover.xhtml'] = xhtml('封面', f'<div class="cover"><img src="cover.jpg" alt="{e(title)}"/></div>')

    chapters, images = [], {}
    for a in arts:
        s, imgs = chapter(a, c, concepts, subj, ill, cmap, len(arts), pinyin)
        fn = f'chap{a["n"]:03d}.xhtml'
        chapters.append((fn, f'第 {a["n"]} 篇 {a["title"]}'))
        files['OEBPS/' + fn] = s
        for src, path in imgs:
            images[src] = path
    for src, path in images.items():
        files['OEBPS/images/' + src] = Path(path).read_bytes()

    toc_li = ''.join(f'<li><a href="{fn}">{e(t)}</a></li>' for fn, t in chapters)
    files['OEBPS/nav.xhtml'] = (
        XH + '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:epub="http://www.idpf.org/2007/ops" xml:lang="zh-CN">'
        f'<head><title>目录</title><link rel="stylesheet" type="text/css" href="style.css"/></head>'
        f'<body><nav epub:type="toc" id="toc" class="toc"><h1>目录 · {e(name)}</h1>'
        f'<ol>{toc_li}</ol></nav></body></html>')
    navpoints = ''.join(
        f'<navPoint id="np{i}" playOrder="{i}"><navLabel><text>{e(t)}</text></navLabel>'
        f'<content src="{fn}"/></navPoint>' for i, (fn, t) in enumerate(chapters, 1))
    files['OEBPS/toc.ncx'] = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        f'<head><meta name="dtb:uid" content="{uid}"/></head>'
        f'<docTitle><text>{e(title)}</text></docTitle>'
        f'<navMap>{navpoints}</navMap></ncx>')

    items = [
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>',
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>',
        '<item id="css" href="style.css" media-type="text/css"/>',
        '<item id="cover-image" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>',
        '<item id="cover" href="cover.xhtml" media-type="application/xhtml+xml"/>',
    ]
    items += [f'<item id="{fn[:-6]}" href="{fn}" media-type="application/xhtml+xml"/>' for fn, _ in chapters]
    items += [f'<item id="img-{Path(s).stem}" href="images/{e(s)}" media-type="image/jpeg"/>' for s in images]
    spine = ['<itemref idref="cover"/>', '<itemref idref="nav"/>']
    spine += [f'<itemref idref="{fn[:-6]}"/>' for fn, _ in chapters]
    files['OEBPS/content.opf'] = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="bookid" xml:lang="zh-CN">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="bookid">{uid}</dc:identifier>'
        f'<dc:title>{e(title)}</dc:title><dc:language>zh-CN</dc:language>'
        f'<meta property="dcterms:modified">{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ}</meta>'
        '<meta name="cover" content="cover-image"/></metadata>'
        f'<manifest>{"".join(items)}</manifest>'
        f'<spine toc="ncx">{"".join(spine)}</spine></package>')

    dest = out / f'{key}.epub'
    tmp = out / f'.{key}.tmp.epub'
    with zipfile.ZipFile(tmp, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        for fn, data in files.items():
            z.writestr(fn, data, compress_type=zipfile.ZIP_DEFLATED)
    tmp.replace(dest)
    return dest, len(chapters), len(images)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--vol', default='')
    ap.add_argument('--out', default=str(OUT))
    ap.add_argument('--pinyin', action='store_true', help='正文写字级 ruby 拼音（默认纯汉字）')
    a = ap.parse_args()
    man = load_js(APP / 'data' / 'manifest.js')
    cat = load_js(APP / 'data' / 'catalog.js')
    conf = load_js(APP / 'data' / 'concepts.js')
    ill = load_js(APP / 'data' / 'illus.js') if (APP / 'data' / 'illus.js').exists() else {}
    concepts, subj = conf['concepts'], conf['subjects']
    B.CATALOG_NAME = {s: c['name'] for s, c in cat.items()}
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for stem in [m['id'] for m in man['volumes']]:
        key = B.vol_key(stem)
        if (a.vol and key != a.vol) or stem not in man['builtIds']:
            continue
        dest, nchap, nimg = build_volume(stem, key, cat, concepts, subj, ill, man, out, a.pinyin)
        print(f'{dest.name}: {nchap} 章, {nimg} 幅插图, {dest.stat().st_size / 1e6:.1f} MB', flush=True)


if __name__ == '__main__':
    main()
