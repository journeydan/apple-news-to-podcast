#!/usr/bin/env python3
"""Export a verified revision to Obsidian Markdown, EPUB and a private comparison."""
import argparse
import datetime as dt
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit
import uuid
import xml.etree.ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

if __package__:
    from . import newsarchive as archive
else:
    import newsarchive as archive

check, load, markdown = archive.check, archive.load, archive.markdown


def https(url):
    parts = urlsplit(url)
    check(parts.scheme == 'https' and parts.hostname and '@' not in parts.netloc
          and not re.search(r'[\s\\<>"`\x00-\x1f]', url), 'Expected a public HTTPS link')
    return url


def enrichment(sidecar, fingerprint, blocks):
    extras, assets = {}, {}
    if sidecar is None:
        return extras, assets
    spec = json.loads(load(sidecar))
    check(set(spec) == {'manifest_sha256', 'blocks'} and spec['manifest_sha256'] == fingerprint,
          'Sidecar does not match this revision')
    ids = {b['id'] for b in blocks}
    for key, entry in spec['blocks'].items():
        check(key in ids and set(entry) <= {'heading', 'credit', 'links', 'image'}, 'Unknown block or field')
        check(type(entry.get('heading', False)) is bool, 'Expected boolean heading')
        if 'credit' in entry:
            literal(entry['credit'])
        for link in entry.get('links', []):
            check(set(link) == {'url', 'label'}, 'Expected label and URL')
            https(literal(link['url']))
            literal(link['label'])
        if 'image' in entry:
            image = entry['image']
            check(set(image) == {'file', 'alt', 'sha256'}, 'Provide image file, alt and sha256')
            literal(image['alt'])
            name = image['file']
            check(re.fullmatch(r'[\w-]+\.(png|jpe?g)', name, re.I), 'Use a sibling PNG or JPEG')
            path = sidecar.parent / name
            check(path.lstat().st_size <= 16 * 1024 * 1024, 'Image too large')
            data = load(path)
            png = name.lower().endswith('.png')
            signature = b'\x89PNG\r\n\x1a\n' if png else b'\xff\xd8\xff'
            check(data.startswith(signature) and archive.digest(data) == image['sha256'], 'Image mismatch')
            src = 'media/' + image['sha256'] + ('.png' if png else '.jpg')
            assets[src] = data
            image['src'] = src
        extras[key] = entry
    return extras, assets


def literal(value):
    check(isinstance(value, str) and value.strip() and value.isprintable(), 'Expected one printable line')
    return value


def render(article, extras, status):
    meta = article['metadata']
    title = meta['title']
    md = ['---\n' + '\n'.join(k + ': ' + json.dumps(v, ensure_ascii=False)
                              for k, v in sorted(meta.items())) + '\n---', '# ' + markdown(title)]
    body = ['<h1 id="title">' + escape(title) + '</h1>']
    toc = [('title', title)]

    def link(label, url):
        body.append(f'<p><a href="{escape(https(url))}" rel="noreferrer">{escape(label)}</a></p>')
        md.append(f'[{markdown(label)}](<{url.replace("&", "&amp;")}>)')

    byline = ' · '.join(meta[k] for k in ('author', 'publication', 'date') if k in meta)
    for text in (meta.get('deck'), byline):
        if text:
            md.append(markdown(text))
            body.append('<p>' + escape(text) + '</p>')
    for block in article['blocks']:
        key, text = block['id'], block['text']
        entry = extras.get(key, {})
        kind = 'heading' if entry.get('heading') else block['type']
        tag, prefix = {'heading': ('h2', '## '), 'paragraph': ('p', ''), 'quote': ('blockquote', '> ')}[kind]
        if kind == 'heading':
            toc.append((key, text))
        md.append(prefix + markdown(text))
        body.append(f'<{tag} id="{key}">{escape(text)}</{tag}>')
        if 'image' in entry:
            image = entry['image']
            md.append(f'![{markdown(image["alt"])}]({image["src"]})')
            body.append(f'<figure><img src="{image["src"]}" alt="{escape(image["alt"])}" />')
        if 'credit' in entry:
            caption = 'figcaption' if 'image' in entry else 'p'
            body.append(f'<{caption}>{escape(entry["credit"])}</{caption}>')
            md.append(markdown(entry['credit']))
        if 'image' in entry:
            body.append('</figure>')
        for item in entry.get('links', []):
            link(item['label'], item['url'])
    if meta.get('url'):
        link('Original article', meta['url'])
    body.append('<footer><p>' + escape(status) + '</p></footer>')
    md.append(markdown(status))
    return '\n\n'.join(md) + '\n', '\n'.join(body), toc


def comparison(revision, title, body, lang):
    selections = json.loads(load(revision / 'source/selection.json'))['ranges']
    source = []
    for n, span in enumerate(selections, 1):
        lines = load(revision / f'source/{n:04}.txt').decode('utf-8-sig').splitlines()
        start, end = span or (1, len(lines))
        source.append(f'<h3>Capture {n} · selected lines {start}–{end}</h3><ol>')
        for i, text in enumerate(lines, 1):
            content = escape(text) or '&#160;'
            if start <= i <= end:
                content = '<mark>' + content + '</mark>'
            source.append('<li>' + content + '</li>')
        source.append('</ol>')
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; base-uri 'none'">
<title>Compare · {escape(title)}</title><style>
body{{font:1rem/1.6 system-ui;margin:2vw;overflow-wrap:anywhere}} main{{display:grid;grid-template-columns:1fr 1fr;gap:2rem}}
section,article{{min-width:0;max-height:80vh;overflow:auto;padding:1em;border:1px solid}}
li{{white-space:pre-wrap}}mark{{background:#fff1bb;color:#242119}}img{{max-width:100%}}
@media(max-width:48em){{main{{display:block}}}}</style></head><body>
<p>Private comparison · highlighted ranges include overlaps. Unselected text can contain personal information.</p>
<main><section aria-label="Source captures" tabindex="0"><h2>Source captures</h2>{''.join(source)}</section>
<article lang="{lang}" aria-label="Reading edition" tabindex="0">{body}</article></main></body></html>'''


def epub(path, meta, body, toc, assets, lang, fingerprint):
    def xhtml(title, content):
        return f'''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops" lang="{lang}" xml:lang="{lang}">
<head><title>{escape(title)}</title><style>img{{max-width:100%;height:auto}} body{{line-height:1.5}}</style></head>
<body>{content}</body></html>'''

    links = ''.join(f'<li><a href="article.xhtml#{key}">{escape(label)}</a></li>' for key, label in toc)
    nav = f'<nav epub:type="toc" role="doc-toc"><h1>Contents</h1><ol>{links}</ol></nav>'
    metadata = ''.join(f'<dc:{tag}>{escape(meta[k])}</dc:{tag}>' for k, tag in
                       [('title','title'), ('author','creator'), ('publication','publisher'),
                        ('date','date'), ('url','source')] if k in meta)
    modified = dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    uid = uuid.uuid5(uuid.NAMESPACE_URL, fingerprint + lang + body)
    images = []
    for n, name in enumerate(assets):
        mime = 'image/png' if name.endswith('.png') else 'image/jpeg'
        images.append(f'<item id="img{n}" href="{name}" media-type="{mime}"/>')
    package = f'''<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="uid">
<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
<dc:identifier id="uid">urn:uuid:{uid}</dc:identifier><dc:language>{lang}</dc:language>{metadata}
<meta property="dcterms:modified">{modified}</meta>
<meta property="schema:accessMode">textual</meta>
<meta property="schema:accessibilityFeature">structuralNavigation</meta>
<meta property="schema:accessibilityFeature">tableOfContents</meta></metadata>
<manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>
<item id="story" href="article.xhtml" media-type="application/xhtml+xml"/>{''.join(images)}</manifest>
<spine><itemref idref="story"/></spine></package>'''
    container = '''<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
<rootfiles><rootfile full-path="EPUB/package.opf" media-type="application/oebps-package+xml"/></rootfiles></container>'''
    documents = {'META-INF/container.xml': container, 'EPUB/package.opf': package,
                 'EPUB/nav.xhtml': xhtml('Contents', nav),
                 'EPUB/article.xhtml': xhtml(meta['title'], '<main><article>' + body + '</article></main>')}
    with ZipFile(path, 'x', compression=ZIP_DEFLATED) as book:
        book.writestr('mimetype', b'application/epub+zip', compress_type=ZIP_STORED)
        for name, xml in documents.items():
            ET.fromstring(xml)
            book.writestr(name, xml)
        for name, data in assets.items():
            book.writestr('EPUB/' + name, data)


def export(revision: Path, dest: Path, *, sidecar=None, lang='en'):
    archive.verify(revision)
    check(not dest.resolve().is_relative_to(revision.resolve()), 'Export outside the revision')
    check(re.fullmatch(r'[A-Za-z]{2,3}(?:-[A-Za-z0-9]{1,8})*', lang), 'Invalid language tag')
    fingerprint = archive.digest(load(revision / 'manifest.json'))
    article = json.loads(load(revision / 'article.json'))
    status = json.loads(load(revision / 'verification.json'))['text']
    extras, assets = enrichment(sidecar, fingerprint, article['blocks'])
    md, body, toc = render(article, extras, status)
    meta = article['metadata']
    compare = comparison(revision, meta['title'], body, lang)
    dest.mkdir(mode=0o700, parents=True)
    try:
        (dest / 'article.md').write_text(md, encoding='utf-8')
        (dest / 'compare.html').write_text(compare, encoding='utf-8')
        if assets:
            (dest / 'media').mkdir()
            for name, data in assets.items():
                (dest / name).write_bytes(data)
        epub(dest / 'book.epub', meta, body, toc, assets, lang, fingerprint)
    except BaseException:
        shutil.rmtree(dest)
        raise
    return dest


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('revision', type=Path)
    cli.add_argument('dest', type=Path)
    cli.add_argument('--sidecar', type=Path)
    cli.add_argument('--lang', default='en')
    args = cli.parse_args()
    try:
        print(export(**vars(args)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError) as exc:
        cli.error(str(exc))


if __name__ == '__main__':
    main()
