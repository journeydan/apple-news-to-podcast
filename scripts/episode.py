"""Screen offline narration and build a NEW static RSS directory, never upload."""
import argparse
import difflib
from email.utils import formatdate
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
from narrate import exclusive_json, filehash, no_space, sha


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def merge(parts):
    lines = []
    for part in parts:
        new = part.strip().splitlines()
        require(new, 'Empty viewport')
        if lines:
            matches = [i for i in range(1, min(len(lines), len(new)) + 1)
                       if lines[-i:] == new[:i] and len(''.join(new[:i]).strip()) >= 120]
            require(len(matches) == 1 and matches[0] < len(new), 'Gap, repetition or ambiguous overlap')
            new = new[matches[0]:]
        lines.extend(new)
    require(lines, 'Missing text')
    return '\n'.join(lines) + '\n'


def score(expected, heard):
    def words(s):
        return re.findall(r'[a-z0-9]+', s.casefold())
    a, b = words(expected), words(heard)
    return difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() if a and b else 0


def audit(src, audio, model):
    from faster_whisper import WhisperModel
    work = audio.with_name(audio.name + '.work')
    plan = json.loads((work/'plan.json').read_text())
    done = json.loads((work/'complete.json').read_text())
    identity = done['identity']
    chunks, records = plan['chunks'], done['records']
    require(identity == plan['identity'] and filehash(src) == identity['source_sha256'], 'Source mismatch')
    text = src.read_text(encoding='utf8')
    require(chunks and len(chunks) == len(records) and
            no_space(''.join(c['text'] for c in chunks)) == no_space(text), 'Incomplete plan')
    engine = WhisperModel(str(model.resolve(strict=True)), device='cpu', compute_type='int8', local_files_only=True)

    def screen(path, expected, digest):
        require(filehash(path) == digest, 'Audio mismatch')
        subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-i', str(path), '-f', 'null', '-'], check=True)
        segments, info = engine.transcribe(str(path), language='en', beam_size=5,
                                           condition_on_previous_text=False, vad_filter=False)
        similarity = score(expected, ' '.join(s.text for s in segments))
        print(path.name, round(similarity, 4), flush=True)
        require(similarity >= .70 and filehash(path) == digest, 'Audio held: mismatch or low similarity')
        return similarity, info.duration

    scores, total = [], 0
    for i, (c, r) in enumerate(zip(chunks, records)):
        require(c['index'] == r['index'] == i and r['file'] == f'{i:04d}.wav' and
                c['sha256'] == r['text_sha256'] == sha(c['text'].encode()), 'Chunk mismatch')
        s, duration = screen(work/r['file'], c['text'], r['sha256'])
        require(.35 <= duration < 46 and not r['possible_frame_cap'], 'Suspicious duration')
        scores.append(s)
        total += duration
    full, seconds = screen(audio, text, done['output_sha256'])
    require(abs(seconds-total) <= max(2, total*.02) and filehash(src) == identity['source_sha256'], 'Duration/source changed')
    exclusive_json(work/'screen.json', dict(audio=done['output_sha256'], source=identity['source_sha256'],
                                            chunks=scores, full=full, seconds=seconds))


def build(spec, dest):
    cfg = json.loads(spec.read_text(encoding='utf8'))
    base = cfg['base'].rstrip('/') + '/'
    u = urlsplit(base)
    require(u.scheme == 'https' and u.hostname and not (u.username or u.password or u.query or u.fragment)
            and not re.search(r'\s', base), 'Use a clean HTTPS base')
    rss = ET.Element('rss', version='2.0')
    channel = ET.SubElement(rss, 'channel')

    def label(parent, tag, value):
        require(isinstance(value, str) and value.strip(), 'Missing '+tag)
        ET.SubElement(parent, tag).text = value

    label(channel, 'title', cfg['title'])
    label(channel, 'description', cfg['description'])
    label(channel, 'link', base)
    copies, seen = [], set()
    for e in cfg['episodes']:
        audio = (spec.parent/e['audio']).resolve(strict=True)
        report = json.loads((audio.parent/(audio.name+'.work')/'screen.json').read_text())
        key = sha(e['id'].strip().encode())
        require(e['id'].strip() and not seen.intersection((key, report['audio'], report['source'])), 'Duplicate episode')
        seen.update((key, report['audio'], report['source']))
        require(report['chunks'] and min(report['chunks'] + [report['full']]) >= .70 and
                filehash(audio) == report['audio'], 'Unverified audio')
        item = ET.SubElement(channel, 'item')
        label(item, 'title', e['title'])
        label(item, 'description', e['description'])
        label(item, 'pubDate', formatdate(e['published_unix'], usegmt=True))
        ET.SubElement(item, 'guid', isPermaLink='false').text = 'article-'+key
        name = report['audio']+'.mp3'
        ET.SubElement(item, 'enclosure', url=base+name, type='audio/mpeg', length=str(audio.stat().st_size))
        copies.append((audio, name, report['audio']))
    require(copies, 'Empty feed')
    xml = ET.tostring(rss, encoding='utf-8', xml_declaration=True)
    ET.fromstring(xml)
    dest.mkdir(mode=0o700)
    for audio, name, digest in copies:
        import shutil
        with audio.open('rb') as source, (dest/name).open('xb') as target:
            shutil.copyfileobj(source, target)
        require(filehash(dest/name) == digest, 'Audio changed during copy')
    with (dest/'feed.xml').open('xb') as stream:
        stream.write(xml)
    print('Staged locally:', dest/'feed.xml')


if __name__ == '__main__':
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='action', required=True)
    m = sub.add_parser('merge')
    m.add_argument('output', type=Path)
    m.add_argument('parts', nargs='+', type=Path)
    a = sub.add_parser('audit')
    for key in ['source', 'audio', 'whisper']:
        a.add_argument(key, type=Path)
    b = sub.add_parser('build')
    b.add_argument('spec', type=Path)
    b.add_argument('directory', type=Path)
    args = p.parse_args()
    if args.action == 'merge':
        body = merge([x.read_text(encoding='utf8') for x in args.parts])
        with args.output.open('x', encoding='utf8') as out:
            out.write(body)
    elif args.action == 'audit':
        audit(args.source, args.audio, args.whisper)
    else:
        build(args.spec, args.directory)
