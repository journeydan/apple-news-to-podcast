# Apple News to Podcast · Personal library

Save a story as an offline reading edition, then listen if you like. The written archive works without Hermes, a speech model or a network connection. Apple News capture is guided on macOS; the CLI imports local files, not links. It does not access your subscription or bypass access controls.

> “Archive the story open in News. Keep the captures, give me Markdown and an offline reader, and flag anything missing. No narration yet.”

## Choose a workflow

- **Read across devices:** [Run the private reader](references/library.md). Search your collection, resume a story, download reading copies and subscribe to screened narrations. The server defaults to loopback with authentication. Container instructions are optional.
- **Preserve a story:** [Capture and export](references/editions.md). Keep evidence separate from the reading edition. Check the beginning, joins and end before marking it reviewed.
- **Listen alongside the text:** [Prepare synchronized audio](references/listen.md). Speech remains a replaceable derivative. The original standalone MP3 and static feed commands below are still available; they do not generate synchronization evidence.

Existing 1.1 folders require no migration. The library opens the newest revision and leaves earlier ones on disk. It never imports your entire News history, modifies a vault, or uploads stories automatically.

## Try the archive in a minute

From the repository root on macOS or Linux with Python 3.9+:

```sh
LIB="$HOME/Reading Archive"
R=$(python3 scripts/newsarchive.py add --library "$LIB" --metadata templates/article.example.json assets/sample.txt) &&
  python3 scripts/newsarchive.py verify "$R" &&
  python3 scripts/newsarchive.py list "$LIB"
# macOS: open "$R/article.html"
```

Each revision is a self-contained folder. Open **article.html** for a responsive, print-friendly reader with dark mode, **article.md** for Markdown with YAML properties, or **article.txt** for speech. **article.json** stores metadata and typed blocks with text-derived IDs. **source/** holds the byte-exact originals and line selections. **verification.json** reports gaps in metadata, overlap counts, repeated blocks and review status. **manifest.json** lists SHA-256 checksums. Keep the entire library private; raw captures can contain sidebar information. Copy just the Markdown into a vault, not the evidence folder.

### Import your own article

Copy `templates/article.example.json` outside the repo. Replace the sample values. Only `title` is required. Optional: `author`, `publication`, `date` (YYYY-MM-DD), `deck`, `url` (verified article HTTPS link), `notes` (capture limitations), `headings` and `quotes` (arrays of 1-based block numbers). Omit unknown fields. Supply UTF-8 plain text, one paragraph per nonblank line. Do not flatten wrapped lines by guessing. The raw originals retain whitespace; reading editions normalize blank lines. This is a text edition, not a replica of the publisher’s typography, illustrations or interactive elements.

```sh
# Example: body lines 5–21 and 3–17 from two ordered captures, inclusive
python3 scripts/newsarchive.py add --library "$LIB" --metadata story.json \
  --ranges 5:21,3:17 first.txt second.txt
```

Omit `--ranges` to keep all lines. Each pair must advance with a unique exact whole-line overlap of at least 120 characters. An ambiguous transition stops the import. If UI interrupts the body, keep the raw evidence separately and review before making a derived text import. Do not call a cleaned input an original capture. `--reviewed` is your attestation after checking the opening, every join and the editorial ending, not an automatic completeness score. `verify` checks local consistency, not authenticity against the publisher or tamper resistance against someone replacing all files.

**History:** articles are grouped by URL (Apple News query strings and fragments ignored), or by body hash when no URL is known. Identical imports reuse their folder. Changed evidence, metadata or text under one identity creates a new numbered revision without replacing earlier files. An identical body under another identity is flagged for review, not silently merged. Without a stable URL a changed body starts a separate article. Keep notes and edits outside the generated files. Use a local, single-host library; this is not a distributed sync protocol.

**Listen later:** use `"$R/article.txt"` in place of `assets/sample.txt` in both speech commands below. Use a fresh output path outside the revision. Speech and RSS are optional and do not modify the archive. A hosted agent may see the text it reviews; use the CLI directly to keep prepared text local.

## Install the Hermes skill

Download and unpack the full repository. Review the scripts. From its root, run the following in a shell. This copies a new skill, never replaces one.

```sh
skills="${HERMES_HOME:-$HOME/.hermes}/skills"
dest="$skills/apple-news-to-podcast"
mkdir -p "$skills" && mkdir "$dest" && cp -R SKILL.md README.md LICENSE scripts references assets templates "$dest/"
```

Run `/reload-skills` in Hermes, then `/skill apple-news-to-podcast`. For guided capture, install [cua-driver](https://github.com/trycua/cua) and grant Accessibility and Screen Recording only if you trust it. Neither News nor the driver is required for the demo.

## Optional: narrate the sample from the repository root

Apple Silicon, Python 3.11, `uv`, and FFmpeg with libmp3lame are required for this example. Allow about 24 GB just for Fish weights, plus download and working space. A short test used about 28 GB of MLX memory; this is not a low-memory model. Review the [Fish model terms](https://huggingface.co/fishaudio/drama-3) first. No weights or voice samples are distributed here.

```sh
python3 -B -m unittest discover -s tests   # no model downloads
umask 077
D=$(mktemp -d "$HOME/reading-audio.XXXXXXXX")
uv venv --python 3.11 "$D/venv"
P="$D/venv/bin/python"
uv pip install --python "$P" mlx==0.33.0 mlx-metal==0.33.0 mlx-audio==0.6.13 soundfile==0.14.0 faster-whisper==1.2.1
uv pip check --python "$P"
```

If the checkpoints are already on disk, set `FISH` and `ASR` to their full snapshot directories instead. Otherwise these two setup commands use the network:

```sh
FISH=$("$P" -c 'from huggingface_hub import snapshot_download; print(snapshot_download("mlx-community/fish-audio-drama-3-4bit", revision="2b0c8028998533972e77359cce56b8bf1c5d6d4a"))')
ASR=$("$P" -c 'from huggingface_hub import snapshot_download; print(snapshot_download("Systran/faster-whisper-base", revision="ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66"))')
```

Use a clean, short WAV of your own voice or one you have permission to use. Put it at `$D/voice.wav` with its verbatim UTF-8 transcript at `$D/voice.txt`. Keep the same shell open. From here speech processing is local:

```sh
"$P" scripts/narrate.py --model "$FISH" --voice "$D/voice.wav" --transcript "$D/voice.txt" \
  --input assets/sample.txt --output "$D/sample.mp3"
"$P" scripts/episode.py audit assets/sample.txt "$D/sample.mp3" "$ASR"
open "$D/sample.mp3"
```

The audit checks each WAV and the final MP3, rejecting suspect durations and token similarity below 0.70. It is a screen, not a word-for-word guarantee. The `.work` folder contains private text, voice metadata and hashes. Keep it with the audio, not on a web server.

## Optional: stage an RSS feed

```sh
cp -n templates/feed.example.json "$D/feed.json"
"$P" scripts/episode.py build "$D/feed.json" "$D/site"
```

The demo uses a deliberately non-routable domain. For real use edit your private JSON: set `base` to the HTTPS directory where the MP3s will live, list every episode newest first, use a stable unique `id`, `published_unix` in seconds, and audio paths relative to the JSON file. Build each revision into a fresh directory. Only `feed.xml` and screened MP3s go there. The command makes no network requests. Hosting, authentication and authorization to distribute the content are your responsibility. **A URL alone does not provide privacy.**

See [the skill](SKILL.md) for capture and [operations](references/operations.md) for recovery and remote checks. Keep articles, private feed URLs, voices and outputs out of issues, commits and screenshots.

## License

The skill and its code are available under the [MIT License](LICENSE). Model weights, third-party software, articles and voice recordings remain subject to their own terms. This license does not grant rights to narrate or redistribute third-party material.