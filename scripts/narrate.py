#!/usr/bin/env python3
"""Narrate a prepared UTF-8 plain-text article locally; see --help."""
import argparse, hashlib, json, os, re, subprocess, sys
from pathlib import Path

os.environ['HF_HUB_OFFLINE'] = '1'
os.environ['TRANSFORMERS_OFFLINE'] = '1'
os.environ['HF_DATASETS_OFFLINE'] = '1'
def sha(data): return hashlib.sha256(data).hexdigest()
def filehash(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''): h.update(block)
    return h.hexdigest()
def no_space(s): return re.sub(r'\s+', '', s)
def exclusive_json(path, obj):
    with path.open('x', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2); f.write('\n'); f.flush(); os.fsync(f.fileno())
def verify_records(work, records, sf):
    for i, r in enumerate(records):
        if r['index'] != i: raise RuntimeError('Out-of-order chunk records')
        p = work/r['file']
        if filehash(p) != r['sha256']: raise RuntimeError(f'Chunk hash mismatch: {p}')
        data, sr = sf.read(p, dtype='float32', always_2d=True)
        if sr != r['sample_rate'] or len(data) != r['frames'] or len(data)/sr < .35:
            raise RuntimeError(f'Invalid chunk: {p}')

def pressure():
    try:
        return int(subprocess.check_output(['/usr/sbin/sysctl','-n','kern.memorystatus_vm_pressure_level'], timeout=2, stderr=subprocess.DEVNULL))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None

def guard(mx, completed, probe=pressure, sleep=None):
    import time
    if sleep is None: sleep = time.sleep
    for attempt in range(31):
        level = probe()
        print('FishMemory', json.dumps(dict(ts=int(time.time()),pid=os.getpid(),completed=completed,
              pressure=level,active=mx.get_active_memory(),peak=mx.get_peak_memory(),
              cache=mx.get_cache_memory(),waits=attempt)), flush=True)
        if level in (2,4): mx.clear_cache()
        if level != 4:
            if attempt and level not in (1,2): raise RuntimeError('Cannot confirm critical pressure cleared')
            return
        if attempt == 30: raise RuntimeError('Critical memory pressure persisted for five minutes; inspect before retry')
        sleep(10)

def main():
    ap = argparse.ArgumentParser(description='Offline Fish Drama 3 narration. Input must be pre-cleaned plain UTF-8 narration text, not raw Markdown. Retains numbered chunks and manifest. Failed jobs are not resumed: inspect the work directory and choose a new output name.')
    ap.add_argument('--input', type=Path, required=True, help='Prepared plain UTF-8 text, with frontmatter and Markdown removed')
    ap.add_argument('--output', type=Path, required=True, help='New .mp3 path; existing files are never overwritten')
    os.umask(0o077)
    ap.add_argument('--model', type=Path, required=True)
    ap.add_argument('--voice', type=Path, required=True)
    ap.add_argument('--transcript', type=Path, required=True)
    args = ap.parse_args()
    MODEL, REF = args.model.resolve(strict=True), args.voice.resolve(strict=True)
    REF_TEXT = args.transcript.read_text(encoding='utf8').strip()
    if not REF_TEXT: raise ValueError('Empty reference transcript')
    source, out = args.input.expanduser().resolve(), args.output.expanduser().absolute()
    if out.suffix.lower() != '.mp3': raise ValueError('Output must end in .mp3')
    if not out.parent.is_dir(): raise ValueError('Output parent must already exist')
    raw = source.read_bytes(); text = raw.decode('utf-8').strip()
    if not text: raise ValueError('Empty input')
    if source.suffix.lower() in ('.md', '.markdown'): raise ValueError('Prepare plain .txt narration first; raw Markdown is not accepted')
    if not MODEL.is_dir() or not REF.is_file(): raise FileNotFoundError('Local model snapshot or approved voice reference missing')
    identity = {'source_sha256':sha(raw), 'text_sha256':sha(text.encode()), 'reference_sha256':filehash(REF), 'reference_text':REF_TEXT, 'model':str(MODEL), 'seed':42}
    work = out.with_name(out.name+'.work')
    import soundfile as sf
    if work.exists():
        manifest = work/'complete.json'
        if not manifest.is_file() or not out.is_file(): raise FileExistsError(f'Incomplete or conflicting job: {work}; inspect it and choose a new output name')
        m = json.loads(manifest.read_text())
        if m['identity'] != identity or m['output_sha256'] != filehash(out): raise RuntimeError('Existing output identity or hash mismatch')
        verify_records(work, m['records'], sf)
        print(f'Already complete and verified: {out}'); return
    if out.exists() or out.is_symlink(): raise FileExistsError(f'Refusing to overwrite {out}')
    work.mkdir()  # Atomic exclusive reservation; concurrent jobs cannot share it.
    from mlx_audio.tts.models.fish_drama3.chunking import split_text
    chunks = split_text(text)
    if not chunks or no_space(''.join(chunks)) != no_space(text): raise RuntimeError('Splitter lost, duplicated or reordered non-whitespace characters')
    plan = {'identity':identity, 'source':str(source), 'output':str(out), 'reference':str(REF), 'chunks':[{'index':i,'text':s,'sha256':sha(s.encode())} for i,s in enumerate(chunks)]}
    exclusive_json(work/'plan.json', plan)
    import mlx.core as mx
    from mlx_audio.tts.utils import load_model
    # Limit only unused MLX buffers, never model weights or generation length.
    mx.set_cache_limit(512 * 1024 * 1024)
    guard(mx, -1)
    model = load_model(str(MODEL)); mx.random.seed(42)
    guard(mx, 0)
    records = []
    for i, result in enumerate(model.generate(text=text, ref_audio=str(REF), ref_text=REF_TEXT)):
        if i >= len(chunks) or result.segment_idx != i: raise RuntimeError(f'Unexpected segment {result.segment_idx}; expected {i}')
        audio = result.audio; mx.eval(audio)
        if len(audio)/result.sample_rate < .35: raise RuntimeError(f'Chunk {i} too short')
        p = work/f'{i:04d}.wav'
        with p.open('xb') as f: sf.write(f, audio, result.sample_rate, format='WAV', subtype='PCM_16')
        record = {'index':i, 'file':p.name, 'sha256':filehash(p), 'frames':len(audio), 'sample_rate':result.sample_rate, 'text_sha256':sha(chunks[i].encode()), 'possible_frame_cap':len(audio)/result.sample_rate >= 46}
        records.append(record); exclusive_json(work/f'{i:04d}.json', record)
        print(f'Chunk {i+1}/{len(chunks)}', flush=True)
        del audio, result
        if i+1 < len(chunks): guard(mx, i+1)
    if len(records) != len(chunks): raise RuntimeError('Model returned incomplete output')
    verify_records(work, records, sf)
    if filehash(source) != identity['source_sha256'] or filehash(REF) != identity['reference_sha256']: raise RuntimeError('Source or reference changed during generation')
    concat = work/'concat.txt'
    with concat.open('x', encoding='utf-8') as f:
        for r in records: f.write("file '%04d.wav'\n" % r['index'])
    temp = work/'assembled.mp3'
    subprocess.run(['ffmpeg','-nostdin','-v','error','-n','-f','concat','-safe','1','-i',str(concat),'-c:a','libmp3lame','-b:a','128k',str(temp)],check=True)
    subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(temp),'-f','null','-'],check=True)
    output_hash = filehash(temp)
    os.link(temp, out)  # Atomic publication, fails if destination appeared.
    try:
        exclusive_json(work/'complete.json', {'identity':identity,'records':records,'output_sha256':output_hash})
    except BaseException:
        # Leave published output and work for inspection, never overwrite or delete another file.
        raise
    print(f'Completed: {out}\nManifest: {work}/complete.json', flush=True)

if __name__ == '__main__':
    try: main()
    except Exception as e:
        print(f'ERROR: {type(e).__name__}: {e}', file=sys.stderr); sys.exit(1)