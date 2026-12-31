# Apple News to Podcast

An installable Hermes skill for people who would rather listen to their reading queue. Open a story in Apple News on a Mac, or start with your own English text. Fish Drama 3 reads it aloud, Whisper checks the recording against the text, and an optional command builds a static RSS feed.

> “Turn the article open in News into a local MP3. Use my approved voice sample. Check the audio and don't upload anything.”

**Scope:** Guided capture, offline narration and local feed generation. No hosted speech service, automatic uploader, background daemon, or account credentials. A hosted agent can still see text it reviews. For fully local handling, use the scripts directly with prepared text.

## Install the Hermes skill

Download and unpack the full repository. Review the scripts. From its root, run the following in a shell. This copies a new skill, never replaces one.

```sh
skills="${HERMES_HOME:-$HOME/.hermes}/skills"
dest="$skills/apple-news-to-podcast"
mkdir -p "$skills" && mkdir "$dest" && cp -R SKILL.md README.md LICENSE scripts references assets templates "$dest/"
```

Run `/reload-skills` in Hermes, then `/skill apple-news-to-podcast`. For guided capture, install [cua-driver](https://github.com/trycua/cua) and grant Accessibility and Screen Recording only if you trust it. Neither News nor the driver is required for the demo.

## Try it from the repository root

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
