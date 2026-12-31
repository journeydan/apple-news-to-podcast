#!/usr/bin/env python3
"""Archive local UTF-8 captures without a model, account or network."""
import argparse
import datetime as dt
import fcntl
import hashlib
from html import escape
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlsplit


def check(condition, message):
    if not condition:
        raise ValueError(message)


def dump(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load(path):
    check(not path.is_symlink() and path.is_file(), f'Not a regular file: {path}')
    return path.read_bytes()


def join(raw, spans):
    lines, previous, overlaps = [], [], []
    check(raw and len(raw) == len(spans), 'Expected one line range per input')
    for data, span in zip(raw, spans):
        page = data.decode('utf-8-sig').splitlines()
        check(not any('\0' in x for x in page), 'Binary input')
        if span is not None:
            check(isinstance(span, list) and len(span) == 2 and
                  all(type(x) is int for x in span) and 1 <= span[0] <= span[1] <= len(page),
                  'Invalid inclusive line range')
            page = page[span[0]-1:span[1]]
        while page and not page[0].strip():
            page.pop(0)
        while page and not page[-1].strip():
            page.pop()
        check(page, 'Empty capture')
        start = 0
        if previous:
            matches = [n for n in range(1, min(len(previous), len(page))+1)
                       if previous[-n:] == page[:n] and len(''.join(page[:n]).strip()) >= 120]
            check(len(matches) == 1 and any(x.strip() for x in page[matches[0]:]),
                  'Missing, ambiguous or non-advancing overlap; retain inputs and review')
            start = matches[0]
            overlaps.append(start)
        lines.extend(page[start:])
        previous = page
    return [line for line in lines if line.strip()], overlaps


def markdown(text):
    # Literal prose, not executable HTML, embeds or Markdown directives.
    text = re.sub(r'([\\`*_{}\[\]<>|~$^%&])', r'\\\1', text)
    return re.sub(r'^(\s*(?:\d+)?)([.#+=\-)])', r'\1\\\2', text)


def render(article, status):
    meta = article['metadata']
    title = meta['title']
    credit = ' · '.join(meta[k] for k in ('author', 'publication', 'date') if meta.get(k))
    md = ['---', *[k + ': ' + json.dumps(v, ensure_ascii=False) for k, v in sorted(meta.items())],
          '---', '', '# ' + markdown(title), '']
    html = ['<!doctype html><html lang="en"><meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'">\n<style>\n:root{color-scheme:light dark;--paper:#faf7ef;--ink:#202622;--accent:#90602f}\n@media(prefers-color-scheme:dark){:root{--paper:#17211f;--ink:#f0eadf;--accent:#e4b27d}}\nbody{background:var(--paper);color:var(--ink);margin:auto;padding:6vw max(5vw,1rem);max-width:64ch;font:clamp(1.12rem,1rem + .45vw,1.4rem)/1.68 Georgia,serif;overflow-wrap:anywhere}\nheader{border-top:4px solid;padding-top:1rem;margin-bottom:2em}h1{font-size:clamp(2.3rem,6vw,4.2rem);line-height:1.04;letter-spacing:-.04em;margin:.45em 0}\nsmall,footer{font: .93rem/1.6 system-ui;color:var(--accent)}footer{margin-top:3rem;border-top:1px solid;padding:1em 0}a{color:inherit}blockquote{border-left:3px solid var(--accent);margin:1em 0;padding-left:1em;font-style:italic}:target{outline:2px solid var(--accent);outline-offset:5px}\n@media print{body{background:white;color:black;padding:0;font-size:12pt}}\n</style>',
            '<title>'+escape(title)+'</title><main><article><header><small>'+escape(credit)+'</small>',
            '<h1>'+escape(title)+'</h1>']
    if meta.get('deck'):
        md.extend([markdown(meta['deck']), ''])
        html.append('<em>'+escape(meta['deck'])+'</em>')
    if credit:
        md.extend([markdown(credit), ''])
    html.append('</header>')
    for b in article['blocks']:
        tag, prefix = {'paragraph': ('p',''), 'heading': ('h2','## '), 'quote': ('blockquote','> ')}[b['type']]
        html.append(f'<{tag} id="{b["id"]}">{escape(b["text"])}</{tag}>')
        md.extend([prefix + markdown(b['text']), ''])
    html.append('<footer>'+escape(status)+' · Text edition. Original layout and media not included.')
    if meta.get('url'):
        html.append('<br><a rel="noreferrer" href="'+escape(meta['url'])+'">Original article</a>')
    html.append('</footer></article></main></html>')
    return '\n'.join(md).encode(), '\n'.join(html).encode()

def edition(meta, raw, spans, reviewed):
    check(isinstance(meta, dict) and set(meta) <= {'title','author','publication','date','deck','url','headings','quotes','notes'}, 'Unknown metadata field')
    check(meta.get('title'), 'Title required')
    for k, v in meta.items():
        if k not in ('headings', 'quotes'):
            check(isinstance(v, str) and v.strip() and v.isprintable(), f'Invalid {k}')
    if 'date' in meta:
        dt.date.fromisoformat(meta['date'])
    url = meta.get('url','')
    if url:
        u = urlsplit(url)
        check(u.scheme == 'https' and u.hostname and not u.username and '@' not in u.netloc
              and not re.search(r'[\s\\<>"`]',url) and u.path.strip('/'), 'Use an article-specific HTTPS URL')
        if u.hostname == 'apple.news':
            url = 'https://apple.news/' + u.path.strip('/')
    lines, overlaps = join(raw, spans)
    kinds = {}
    for field, kind in [('headings','heading'),('quotes','quote')]:
        check(isinstance(meta.get(field,[]),list), 'Expected block numbers')
        for i in meta.get(field,[]):
            check(type(i) is int and 1 <= i <= len(lines) and i not in kinds, 'Invalid block classification')
            kinds[i] = kind
    blocks, counts = [], {}
    for i, text in enumerate(lines,1):
        key = digest(text.encode())[:24]
        counts[key] = counts.get(key,0)+1
        blocks.append(dict(id=f'p-{key}-{counts[key]}', type=kinds.get(i,'paragraph'), text=text))
    body = ('\n\n'.join(lines)+'\n').encode()
    identity = digest(('url:'+url if url else 'body:'+digest(body)).encode())
    article = dict(schema=1, id=identity, metadata=meta, blocks=blocks)
    status = 'Boundaries reviewed by importer' if reviewed else 'Unverified boundaries'
    md, html = render(article,status)
    report = dict(text=status, visual='Text only; layout and media omitted', audio='Not checked',
                  blocks=len(lines), words=len(body.decode().split()), overlap_lines=overlaps,
                  repeated_blocks=[k for k,v in counts.items() if v>1],
                  missing=[k for k in ('author','publication','url','date') if k not in meta])
    files = {'article.json':dump(article), 'article.txt':body, 'article.md':md, 'article.html':html,
             'verification.json':dump(report), 'source/selection.json':dump(dict(ranges=spans,reviewed=reviewed))}
    for i, data in enumerate(raw,1):
        files[f'source/{i:04}.txt'] = data
    return identity, files


def manifest(files):
    return dump({k:digest(v) for k,v in files.items()})


def verify(folder):
    check(not folder.is_symlink() and not (folder/'source').is_symlink(), 'Unexpected symlink')
    article = json.loads(load(folder/'article.json'))
    choice = json.loads(load(folder/'source/selection.json'))
    raw = [load(folder/f'source/{i:04}.txt') for i in range(1,len(choice['ranges'])+1)]
    key, files = edition(article['metadata'],raw,choice['ranges'],choice['reviewed'])
    for name, data in files.items():
        check(load(folder/name) == data, 'Changed file: '+name)
    check(load(folder/'manifest.json') == manifest(files), 'Manifest mismatch')
    return key, digest(files['article.txt'])


def save(root, meta, raw, spans, reviewed=False):
    key, files = edition(meta,raw,spans,reviewed)
    record = manifest(files)
    root.mkdir(mode=0o700, parents=True,exist_ok=True)
    check(not root.is_symlink(), 'Use a private library directory')
    with (root/'.archive.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        for old in root.glob('*/r*/manifest.json'):
            check(not old.parent.parent.is_symlink() and not old.parent.is_symlink(), 'Unexpected symlink')
            hashes = json.loads(load(old))
            if old.parent.parent.name != key and hashes['article.txt'] == digest(files['article.txt']):
                raise ValueError(f'Identical body under another identity: {old.parent}')
            if old.parent.parent.name == key and load(old) == record:
                verify(old.parent)
                return old.parent
        parent = root/key
        check(not parent.is_symlink(), 'Unexpected symlink')
        parent.mkdir(mode=0o700,exist_ok=True)
        number = 1+max((int(p.name[1:]) for p in parent.glob('r*') if p.name[1:].isdigit()),default=0)
        dest = parent/f'r{number:06}'
        stage = Path(tempfile.mkdtemp(dir=parent,prefix='.building-'))
        try:
            (stage/'source').mkdir()
            for name,data in {**files,'manifest.json':record}.items():
                (stage/name).write_bytes(data)
            verify(stage)
            check(not os.path.lexists(dest), 'Revision already exists')
            stage.rename(dest)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        return dest


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='command',required=True)
    add = sub.add_parser('add',help='Store a new edition or return an exact match')
    add.add_argument('--library',type=Path,required=True)
    add.add_argument('--metadata',type=Path,required=True)
    add.add_argument('--ranges',help='Inclusive body lines per capture, e.g. 3:20,2:19')
    add.add_argument('--reviewed',action='store_true',help='Attest that you checked the opening, joins and ending')
    add.add_argument('captures',type=Path,nargs='+')
    sub.add_parser('verify').add_argument('revision',type=Path)
    sub.add_parser('list').add_argument('library',type=Path)
    args = cli.parse_args()
    try:
        if args.command == 'verify':
            verify(args.revision)
            print('Integrity OK; not proof of editorial completeness')
        elif args.command == 'list':
            for p in sorted(args.library.glob('*/r*/article.json')):
                print(p.parent,json.loads(load(p))['metadata']['title'],sep='\t')
        else:
            spans = [list(map(int,x.split(':'))) for x in args.ranges.split(',')] if args.ranges is not None else [None]*len(args.captures)
            print(save(args.library,json.loads(load(args.metadata)),[load(p) for p in args.captures],spans,args.reviewed))
    except (OSError,ValueError,TypeError,KeyError) as exc:
        cli.error(str(exc))


if __name__ == '__main__':
    main()
