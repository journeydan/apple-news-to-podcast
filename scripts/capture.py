#!/usr/bin/env python3
"""Collect bounded, unreviewed News probes or import explicitly selected slices."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import time

if __package__:
    from . import newsarchive as archive
else:
    import newsarchive as archive

check = archive.check


def driver(tool, args):
    command = ['cua-driver', 'call', tool, json.dumps(args)]
    result = subprocess.run(command,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25)
    check(result.returncode == 0, f'{tool} failed')
    check(len(result.stdout) <= 8 * 1024 * 1024, 'Oversized driver response')
    return result.stdout


def decode(raw, page=False):
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        check(page, 'Expected structured driver result')
        return raw.decode('utf-8')
    if isinstance(obj, dict):
        check(not obj.get('isError') and not obj.get('error'), 'Driver error')
        obj = obj.get('structuredContent') or obj
        check(isinstance(obj, dict) and not obj.get('error') and not obj.get('degraded')
              and not obj.get('degraded_reason') and obj.get('success') is not False
              and obj.get('effect') not in ('refused', 'failed'), 'Driver refused or degraded')
        if page:
            return obj.get('text', '')
    return obj


def recover(state):
    """Keep row order and both AX readings; never splice them into page text."""
    rows = []
    for item in state['elements']:
        role = item['role']
        if role not in ('AXStaticText', 'AXHeading', 'AXLink', 'AXImage'):
            continue
        row = {k: item[k] for k in ('role', 'label', 'value', 'url', 'element_index', 'parent_index') if k in item}
        choices = [row.get(k) for k in ('value', 'label')]
        row['text'] = next((s for s in choices if isinstance(s, str) and s.strip()), '')
        rows.append(row)
    return rows


def capture(dest, pid, window_id, limit=8, *, ax=False, call=driver):
    check(all(type(x) is int and x > 0 for x in (pid, window_id, limit)) and limit <= 40,
          'Use positive IDs and 1–40 probes')
    dest.mkdir(mode=0o700, parents=True)
    target = dict(pid=pid, window_id=window_id)
    log = dict(**target, mode='ax' if ax else 'page', reviewed=False, probes=[], stop='error')
    seen = set()
    title = None

    def guard():
        nonlocal title
        data = decode(call('list_windows', {'pid': pid, 'on_screen_only': True}))
        windows = data['windows'] if isinstance(data, dict) else data
        matches = [w for w in windows if w['window_id'] == window_id and w['pid'] == pid]
        check(len(matches) == 1 and matches[0]['app_name'] == 'News'
              and matches[0]['is_on_screen'] is True and matches[0].get('on_current_space', True) is True,
              'Expected the selected visible News window')
        current = matches[0].get('title')
        check(current and (title is None or current == title), 'Missing or changed window title')
        title = current

    try:
        for n in range(1, limit + 1):
            guard()
            stem = f'{n:04}'
            raw = call('get_window_state', dict(**target, include_screenshot=False,
                                                max_depth=35, max_elements=2500))
            state = decode(raw)
            check(state['pid'] == pid and state['window_id'] == window_id
                  and state.get('app_name', 'News') == 'News' and state['elements'], 'Wrong or empty AX window')
            rows = recover(state)
            (dest / (stem + '.ax.json')).write_bytes(raw)
            (dest / (stem + '.rows.json')).write_bytes(archive.dump(rows))
            if ax:
                text = '\n'.join(r['text'] for r in rows if r['role'] != 'AXImage' and r['text'])
            else:
                raw = call('page', dict(**target, action='get_text'))
                (dest / (stem + '.page')).write_bytes(raw)
                text = decode(raw, page=True)
            check(isinstance(text, str) and text.strip() and '\0' not in text, 'No usable text')
            data = text.encode()
            (dest / (stem + '.txt')).write_bytes(data)
            digest = archive.digest(data)
            log['probes'].append(dict(file=stem + '.txt', sha256=digest))
            guard()
            if digest in seen:
                log['stop'] = 'repeat'
                break
            seen.add(digest)
            if n == limit:
                log['stop'] = 'limit'
                break
            action = decode(call('press_key', dict(**target, key='space', delivery_mode='background')))
            check(isinstance(action, dict) and action.get('effect') in ('confirmed', 'unverifiable', 'attempted'),
                  'Unrecognized input response')
            time.sleep(0.6)
    finally:
        (dest / 'capture.json').write_bytes(archive.dump(log))
    return log


def ingest(folder, library, metadata, selections):
    log = json.loads(archive.load(folder / 'capture.json'))
    raw, spans = [], []
    previous = 0
    for selection in selections:
        index, start, end = map(int, selection.split(':'))
        check(previous < index <= len(log['probes']), 'Choose ordered probe numbers')
        data = archive.load(folder / f'{index:04}.txt')
        check(archive.digest(data) == log['probes'][index-1]['sha256'], 'Changed probe')
        raw.append(data)
        spans.append([start, end])
        previous = index
    meta = json.loads(archive.load(metadata))
    if log['mode'] == 'ax':
        meta['notes'] = (meta.get('notes', '') + ' Derived from structured AX rows; not original page text.').strip()
    revision = archive.save(library, meta, raw, spans)
    archive.verify(revision)
    return revision


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description=__doc__)
    subs = cli.add_subparsers(dest='command', required=True)
    take = subs.add_parser('collect')
    take.add_argument('dest', type=Path)
    take.add_argument('--pid', type=int, required=True)
    take.add_argument('--window-id', type=int, required=True)
    take.add_argument('--limit', type=int, default=8)
    take.add_argument('--ax', action='store_true', help='Use derived AX text instead of page text')
    add = subs.add_parser('import')
    add.add_argument('folder', type=Path)
    add.add_argument('--library', type=Path, required=True)
    add.add_argument('--metadata', type=Path, required=True)
    add.add_argument('slices', nargs='+', metavar='PROBE:FIRST:LAST')
    args = cli.parse_args()
    try:
        if args.command == 'collect':
            result = capture(args.dest, args.pid, args.window_id, args.limit, ax=args.ax)
            print(result['stop'], '— review required; completeness unknown')
        else:
            print(ingest(args.folder, args.library, args.metadata, args.slices))
    except (OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        cli.error(str(exc))


if __name__ == '__main__':
    main()
