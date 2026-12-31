#!/usr/bin/env python3
"""Screen a local reading edition. No downloads, feed or publication."""
import argparse
from contextlib import ExitStack
import difflib
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import wave

if __package__:
    from . import newsarchive as archive
else:
    import newsarchive as archive

check, load, dump, digest = archive.check, archive.load, archive.dump, archive.digest
RATE = 24000


def words(text):
    tokens = re.findall(r'[^\W_]+', text.casefold().replace('’', '').replace("'", ''))
    return [re.sub(r'^(behavi|col|fav|flav|harb|hon|lab|neighb)our(s?)$', r'\1or\2', t)
            for t in tokens]


def sentences(text):
    return re.split(r'(?<=[.!?])\s+', text.strip())


def audit(expected, transcript):
    """Map edits in ordered speech back to source sentences, ignoring ASR punctuation."""
    source, owners = [], []
    for i, sentence in enumerate(sentences(expected), 1):
        tokens = words(sentence)
        owners.extend([i] * len(tokens))
        source.extend(tokens)
    check(source, 'No words to screen')
    heard = words(transcript)
    if source == heard:
        return []
    issues = []
    for op, a, b, c, d in difflib.SequenceMatcher(None, source, heard, autojunk=False).get_opcodes():
        if op == 'equal':
            continue
        if op == 'insert':
            size = d - c
            repeated = (heard[max(0, c-size):c] == heard[c:d] or heard[d:d+size] == heard[c:d])
            kind = 'repetition' if repeated else 'insertion'
            if repeated and a >= size and source[a-size:a] == heard[c:d]:
                a -= size
        else:
            kind = 'omission' if op == 'delete' else 'substitution'
        affected = sorted(set(owners[a:b])) or [owners[min(a, len(owners)-1)]]
        issues.append(dict(kind=kind, sentences=affected, expected=[] if op == 'insert' else source[a:b],
                           heard=heard[c:d]))
    return issues


def plan(revision, settings):
    archive.verify(revision)
    check(json.loads(load(revision/'source/selection.json'))['reviewed'] is True,
          'Use a revision with reviewed boundaries')
    blocks = json.loads(load(revision/'article.json'))['blocks']
    chunks = []
    for block in blocks:
        text = ' '.join(block['text'].split())
        check(words(text) and '[[' not in text, 'Empty speech or embedded speech directive')
        parts = []
        for sentence in sentences(text):
            if parts and len(parts[-1]) + len(sentence) < 300:
                parts[-1] += ' ' + sentence
                continue
            while len(sentence) > 300:
                cut = sentence.rfind(' ', 0, 301)
                check(cut > 0, 'Unbroken token too long')
                parts.append(sentence[:cut])
                sentence = sentence[cut+1:]
            parts.append(sentence)
        check(' '.join(parts) == text, 'Segment coverage mismatch')
        for part in parts:
            check(words(part), 'Unscreenable segment')
            chunks.append(dict(id=block['id'], text=part, sha256=digest(part.encode())))
    check(chunks, 'Empty edition')
    return dict(schema=1, revision=digest(load(revision/'manifest.json')), settings=settings, chunks=chunks)


def hash_file(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for part in iter(lambda: f.read(1024*1024), b''):
            h.update(part)
    return h.hexdigest()


def snapshot(path):
    check(path.is_dir(), 'Expected a local model directory')
    files = {}
    for base, dirs, names in os.walk(path, onerror=raise_error):
        check(not any((Path(base)/d).is_symlink() for d in dirs), 'Linked model directory')
        for name in names:
            p = Path(base)/name
            check(p.is_file(), 'Invalid model file')
            files[str(p.relative_to(path))] = hash_file(p)
    check(files, 'Empty model directory')
    return digest(dump(files))


def raise_error(exc):
    raise exc


class Local:
    def __init__(self, args):
        self.args = args
        self.asr = self.fish = None

    def settings(self):
        a = self.args
        settings = dict(provider=a.provider, asr=snapshot(a.asr), rate=RATE)
        if a.provider == 'say':
            check(not a.model and not a.transcript and a.voice.strip(), 'Specify only an installed say voice')
            voices = subprocess.check_output(['/usr/bin/say', '-v', '?'], text=True)
            check(any(re.match(re.escape(a.voice) + r'(?: \([^#]*\))?\s+en_\w+\s+', line)
                      for line in voices.splitlines()), 'Choose an installed English say voice')
            settings.update(voice=a.voice)
        else:
            check(a.model and a.transcript, 'Fish requires --model and --transcript')
            check(load(a.transcript).decode().strip(), 'Empty reference transcript')
            settings.update(model=snapshot(a.model), voice=digest(load(Path(a.voice))),
                            transcript=digest(load(a.transcript)), seed=42)
        return settings

    def render(self, text, folder):
        a = self.args
        if a.provider == 'say':
            raw = folder/'raw.aiff'
            subprocess.run(['/usr/bin/say', '-v', a.voice, '-o', str(raw)], input=text.encode(), check=True)
        else:
            import mlx.core as mx
            import soundfile as sf
            from mlx_audio.tts.utils import load_model
            from mlx_audio.tts.models.fish_drama3.chunking import split_text
            if __package__:
                from .narrate import guard
            else:
                from narrate import guard
            mx.set_cache_limit(512 * 1024 * 1024)
            guard(mx, -1)
            if self.fish is None:
                self.fish = load_model(str(a.model.resolve(strict=True)))
            mx.random.seed(42)
            chunks = split_text(text)
            check(chunks and ''.join(''.join(chunks).split()) == ''.join(text.split()), 'Fish split mismatch')
            raw = folder/'raw.wav'
            result = self.fish.generate(text=text, ref_audio=a.voice, ref_text=load(a.transcript).decode().strip())
            with ExitStack() as files:
                count = 0
                for part in result:
                    mx.eval(part.audio)
                    check(count == part.segment_idx and .35 <= len(part.audio)/part.sample_rate < 46,
                          'Suspect Fish segment')
                    if count == 0:
                        out = files.enter_context(sf.SoundFile(str(raw), 'x', samplerate=part.sample_rate,
                                                               channels=1, subtype='PCM_16'))
                    check(part.sample_rate == out.samplerate, 'Fish sample rate changed')
                    out.write(part.audio)
                    count += 1
                check(count == len(chunks), 'Incomplete Fish output')
        ffmpeg('-i', raw, '-af', 'adelay=200:all=1', '-ar', str(RATE), '-ac', '1', '-c:a', 'pcm_s16le', folder/'speech.wav')
        raw.unlink()

    def transcribe(self, path):
        if self.asr is None:
            from faster_whisper import WhisperModel
            self.asr = WhisperModel(str(self.args.asr.resolve(strict=True)), device='cpu',
                                    compute_type='int8', local_files_only=True)
        segments, _ = self.asr.transcribe(str(path), language='en', beam_size=5,
                                          vad_filter=False, condition_on_previous_text=False)
        return ' '.join(s.text.strip() for s in segments)


def ffmpeg(*args):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-n', *args], check=True)


def pcm(folder):
    data = load(folder/'speech.wav')
    with wave.open(io.BytesIO(data)) as wav:
        n = wav.getnframes()
        check((wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, RATE)
              and .35 <= n/RATE < 46, 'Suspect segment format or duration')
        samples = wav.readframes(n)
        check(len(samples) == 2*n and any(samples), 'Truncated or silent segment')
        return samples, digest(data)


def assemble(folder, segments):
    joined = folder/'joined.wav'
    with wave.open(str(joined), 'wb') as out:
        out.setparams((1, 2, RATE, 0, 'NONE', 'not compressed'))
        for path in segments:
            out.writeframes(pcm(path)[0])
    target = folder/'candidate.mp3'
    ffmpeg('-i', joined, '-c:a', 'libmp3lame', '-b:a', '128k', target)
    ffmpeg('-i', target, '-f', 's16le', folder/'decoded.pcm')
    check((folder/'decoded.pcm').stat().st_size == wave_frames(joined)*2, 'MP3 duration mismatch')


def wave_frames(path):
    with wave.open(str(path)) as f:
        return f.getnframes()


def screen(engine, path):
    before = hash_file(path)
    transcript = engine.transcribe(path)
    check(before == hash_file(path), 'Audio changed during transcription')
    return transcript


def receipt(job, i, folder, transcript):
    chunk = job['chunks'][i]
    samples, sha = pcm(folder)
    return dict(plan=digest(dump(job)), index=i, sha256=sha, frames=len(samples)//2,
                transcript_sha256=digest(transcript.encode()),
                transcript=transcript, issues=audit(chunk['text'], transcript))


def read_segment(job, i, folder):
    check(not folder.is_symlink(), 'Linked segment')
    data = load(folder/'screen.json')
    result = receipt(job, i, folder, json.loads(data)['transcript'])
    check(data == dump(result), 'Changed segment or audit')
    check(not result['issues'], f'Audio held: inspect {folder}/screen.json')
    return result


def summary(job, records, audio, transcript):
    sync, frames = [], 0
    for chunk, record in zip(job['chunks'], records):
        if not sync or sync[-1]['id'] != chunk['id']:
            sync.append(dict(id=chunk['id'], start=frames/RATE))
        frames += record['frames']
        sync[-1]['end'] = frames/RATE
    text = ' '.join(c['text'] for c in job['chunks'])
    return dict(plan=digest(dump(job)), segments=[digest(dump(r)) for r in records], sync=sync,
                sha256=hash_file(audio), transcript_sha256=digest(transcript.encode()),
                transcript=transcript, issues=audit(text, transcript))


def verify_audio(revision: Path, audio_dir: Path):
    """Rebuild the plan, segment screens, final screen and measured block timings offline."""
    check(not audio_dir.is_symlink(), 'Linked audio directory')
    check(not os.path.lexists(audio_dir/'held.json'), 'Audio held')
    raw = load(audio_dir/'plan.json')
    settings = json.loads(raw)['settings']
    check(settings['provider'] in ('fish', 'say') and settings['rate'] == RATE, 'Unknown settings')
    job = plan(revision, settings)
    check(raw == dump(job), 'Revision or plan mismatch')
    check({p.name for p in audio_dir.iterdir() if p.name.isdigit()} ==
          {f'{i:06d}' for i in range(len(job['chunks']))}, 'Unexpected segment inventory')
    records = [read_segment(job, i, audio_dir/f'{i:06d}') for i in range(len(job['chunks']))]
    data = load(audio_dir/'complete.json')
    audio = audio_dir/'audio.mp3'
    check(audio.is_file() and not audio.is_symlink() and audio.stat().st_size, 'Missing or linked audio')
    report = summary(job, records, audio, json.loads(data)['transcript'])
    check(data == dump(report) and not report['issues'], 'Audio changed or held')
    return report['sync']


def build(revision, dest, engine):
    check(not dest.is_symlink() and revision.resolve() not in dest.resolve().parents
          and revision.resolve() != dest.resolve(), 'Choose a separate private audio directory')
    job = plan(revision, engine.settings())
    dest.mkdir(mode=0o700, exist_ok=True)
    fd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not any(dest.iterdir()):
            with (dest/'plan.json').open('xb') as f:
                f.write(dump(job))
        check(load(dest/'plan.json') == dump(job), 'Different revision, voice, model or provider')
        if os.path.lexists(dest/'audio.mp3'):
            return verify_audio(revision, dest)
        pending = os.path.lexists(dest/'complete.json')
        names = {f'{i:06d}' for i in range(len(job['chunks']))}
        check({p.name for p in dest.iterdir() if p.name.isdigit()} <= names, 'Unexpected segment')
        check(not os.path.lexists(dest/'held.json'), 'Audio held: inspect held.json')
        paths, records = [], []
        for i, chunk in enumerate(job['chunks']):
            path = dest/f'{i:06d}'
            if not os.path.lexists(path):
                check(not pending, 'Missing completed segment')
                with tempfile.TemporaryDirectory(dir=dest) as temp:
                    folder = Path(temp)
                    engine.render(chunk['text'], folder)
                    transcript = screen(engine, folder/'speech.wav')
                    result = receipt(job, i, folder, transcript)
                    (folder/'screen.json').write_bytes(dump(result))
                    folder.rename(path)
            paths.append(path)
            records.append(read_segment(job, i, path))
        with tempfile.TemporaryDirectory(dir=dest) as temp:
            folder = Path(temp)
            assemble(folder, paths)
            audio = folder/'candidate.mp3'
            report = summary(job, records, audio, screen(engine, audio))
            if report['issues']:
                with (dest/'held.json').open('xb') as f:
                    f.write(dump(report))
                raise ValueError('Audio held: inspect held.json')
            check(plan(revision, engine.settings()) == job and load(dest/'plan.json') == dump(job),
                  'Inputs changed during rendering')
            check(records == [read_segment(job, i, p) for i, p in enumerate(paths)], 'Segments changed')
            if pending:
                check(load(dest/'complete.json') == dump(report), 'Conflicting final receipt')
            else:
                (folder/'complete.json').write_bytes(dump(report))
                os.link(folder/'complete.json', dest/'complete.json')
            os.link(audio, dest/'audio.mp3')
        return verify_audio(revision, dest)
    finally:
        os.close(fd)


def main():
    os.umask(0o077)
    for key in ('HF_HUB_OFFLINE', 'TRANSFORMERS_OFFLINE', 'HF_DATASETS_OFFLINE'):
        os.environ[key] = '1'
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action', required=True)
    render = sub.add_parser('render')
    for cmd in (render, sub.add_parser('verify')):
        cmd.add_argument('revision', type=Path)
        cmd.add_argument('--audio-dir', type=Path, required=True)
    render.add_argument('--provider', choices=['fish', 'say'], required=True)
    render.add_argument('--asr', type=Path, required=True)
    render.add_argument('--voice', required=True)
    render.add_argument('--model', type=Path)
    render.add_argument('--transcript', type=Path)
    a = cli.parse_args()
    try:
        if a.action == 'render':
            build(a.revision, a.audio_dir, Local(a))
        else:
            verify_audio(a.revision, a.audio_dir)
        print(a.audio_dir/'audio.mp3')
    except Exception as exc:
        cli.error(str(exc))


if __name__ == '__main__':
    main()