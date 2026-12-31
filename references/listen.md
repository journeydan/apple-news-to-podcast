# Optional synchronized listening

`scripts/listen.py` reads the body blocks of one integrity-checked, **reviewed** archive revision. It does not read the title, metadata, raw captures or Markdown. It writes only to a separate local directory, never to a feed. Choose a provider explicitly. There is no automatic fallback.

## Try the original sample

Run from the repository root. These examples assume macOS, FFmpeg with libmp3lame, `P` pointing to a Python 3.11 environment with `faster-whisper==1.2.1`, and `ASR` pointing to a **local** faster-whisper English-capable snapshot directory. See the [README](../README.md) for setup, pinned models and Fish dependencies. The `say` route needs neither Fish nor MLX. Prepare dependencies before going offline. Use only trusted local models, text and voice references.

```sh
umask 077
BASE=$(mktemp -d "$HOME/listening.XXXXXXXX")
mkdir "$BASE/audio"
R=$(python3 scripts/newsarchive.py add --library "$BASE/books" --reviewed \
  --metadata templates/article.example.json assets/sample.txt)
KEY="$(basename "$(dirname "$R")")-$(basename "$R")"
OUT="$BASE/audio/$KEY"
```

For your own article, use its actual revision path as `R` and recompute `KEY` and `OUT`. Only attest `--reviewed` after checking the opening, joins, body and ending. An unreviewed edition stays readable. Keep the output parent private, on a local filesystem supporting locks and hard links. The **parent** of `OUT` is the [reader's](library.md) `--audio` directory; the reader uses the latest revision per article. For standalone use any fresh `--audio-dir` outside the archive with an existing parent is fine.

Choose **one** command for a given output directory:

```sh
# macOS: choose an installed English voice from /usr/bin/say -v '?'
"$P" scripts/listen.py render "$R" --audio-dir "$OUT" \
  --provider say --voice Samantha --asr "$ASR"
```

```sh
# Fish Drama 3 on Apple Silicon: local snapshot, permitted WAV and matching UTF-8 transcript
"$P" scripts/listen.py render "$R" --audio-dir "$OUT" \
  --provider fish --model "$FISH" --voice "$D/voice.wav" \
  --transcript "$D/voice.txt" --asr "$ASR"
```

Verify locally before playback. The verifier uses Python 3.9+ standard library only, without model files or speech engines:

```sh
python3 scripts/listen.py verify "$R" --audio-dir "$OUT" && open "$OUT/audio.mp3"
```

## What passes and what stops

- `plan.json` binds the revision manifest, ordered blocks, normalized text and segment hashes, provider, voice and ASR snapshot. Fish also binds model contents, reference WAV, transcript and seed 42. Hashing model files can take time. Keep the same environment and installed voices: these hashes do not identify every runtime or operating-system change.
- One numbered directory per segment retains `speech.wav` and `screen.json`. Long blocks split at sentence or word boundaries. FFmpeg normalizes to 24 kHz mono with 200 ms of leading silence per segment. The script concatenates PCM in plan order, encodes once and checks the decoded MP3 frame count. `complete.json` records the audio hash, segment receipt hashes, final transcript, findings and `sync`. Each block's start and end in seconds come from actual cumulative WAV frames including silence, **not** word counts or word-level forced alignment.
- Local faster-whisper transcribes each segment and the assembled MP3 independently in English. Ordered token differences are mapped to one-based source sentence numbers within that screen. Any omission, repeated passage, insertion or substitution holds the result, even in a long otherwise matching article. Case, punctuation, apostrophes and a small set of UK/US spelling variants are normalized. Sentence boundaries and edit attribution are heuristic. ASR can miss errors or mishear correct speech, especially names and numerals. Passing is not proof of fidelity or a listening review.
- After interruption, repeat the **same render command**. It rechecks the revision, provider inputs, stored segment hashes, WAV properties and screening before reusing completed segments. A completed run verifies without synthesizing again. `verify_audio(revision, audio_dir)` replays checks against saved transcripts, not fresh ASR, and returns `[{"id": block_id, "start": seconds, "end": seconds}, ...]` or raises. Local hashes detect accidental changes, not an attacker rewriting all evidence.
- A failed screen stops without releasing `audio.mp3`. Compare the numbered `screen.json` or final `held.json` against the plan; do not edit receipts to force a pass. For a hold, corruption, conflicting settings or a new voice, retain the old folder privately and choose a fresh destination. A hard stop may leave temporary files; those are not verified outputs. Restart the reader after adding a verified edition. Never expose this working directory directly: it contains article text, transcripts and audio.
