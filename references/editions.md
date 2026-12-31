# Capture and reading editions · v1.2

Run from the repository root with Python 3.9+ (standard library). Use **new, private directories outside the repository and the revision**. No network, News, model or driver is needed for this example:

```sh
umask 077
D=$(mktemp -d "$HOME/reading.XXXXXXXX")
R=$(python3 scripts/newsarchive.py add --library "$D/library" \
  --metadata templates/article.example.json assets/sample.txt) &&
python3 scripts/editions.py "$R" "$D/reading"
```

`editions.export(revision: Path, dest: Path, *, sidecar=None, lang='en')` verifies first, creates a fresh destination and returns its path. Supply `--lang fr-CA` (for example) for the article's language. The default uses only the archived revision. Export doesn't attest to completeness or alter its review status.

- **Obsidian:** copy `article.md` and its optional adjacent `media/` together into a new vault subfolder. Metadata is YAML frontmatter. No vault or application is opened automatically.
- **Calibre:** use Add books on `book.epub`. The reflowable EPUB 3 includes language, title, available creator/publisher/date/source, a linked contents page, semantic headings, quotations and alternative text for supplied images. It is not a layout replica or certified accessible edition. Check reading order, language, descriptions and link labels yourself.
- **Private review only:** open `compare.html` locally. Compare the highlighted inclusive source lines (including overlap) against the reading edition. Both columns are keyboard-scrollable. The left column also shows **unselected** lines, possibly personal sidebar data. Don't copy it to a shared or synced folder. This is a text comparison, not a screenshot or independent publisher verification. External links require deliberate navigation.

## Collect probes on macOS (optional)

Use only an authorized open article. With News unlocked, the intended article focused at its opening, and a trusted, authorized cua-driver on PATH, identify the exact visible `News` PID/window pair from `cua-driver call list_windows '{}'`. Do not use the first process match. Inspect output locally; other windows may be listed. Substitute actual IDs:

```sh
python3 scripts/capture.py collect "$D/probes" --pid 123 --window-id 456 --limit 8
```

This sends up to `limit - 1` **background Space presses**, never foreground keys, and leaves News at the last position. Use `--limit 1` for a read-only single probe. Default 8 probes, range 1–40; each driver call times out after 25 seconds. The collector checks visibility, PID, window ID, News name and stable nonempty title, requests bounded AX without screenshots and reads `page/get_text` after each advance. It stops on a repeated text digest, the bound or an error. A changed capture is not proof of scrolling, and a repeat is not an editorial ending. Don't interact with News during collection. On ambiguity, refusal, unexpected response shape or changed windows, stop and inspect locally; do not escalate permissions or input delivery. Driver support requires structured `list_windows`, `get_window_state` (matching pid/window_id and elements) and `press_key` effect results. Plain text is accepted for `page` only. No live UI compatibility is assumed from the fixture tests.

Keep the whole probe folder private. `capture.json` indexes the numbered `.txt` candidates and records why collection stopped. `.page` retains the original page reply; `.ax.json` retains the scoped AX reply. `.rows.json` keeps available text, heading, link and image evidence including differing labels and values. When page text is unusable, return manually to the opening and repeat `collect` with **a different destination** and `--ax`. This derives separate text from ordered AX static text, heading and link rows (nonblank value, otherwise label). It can include duplicates, omissions, truncated elements or UI; inspect against the original. It never patches the page stream. AX-derived imports are labeled in metadata. Do not infer a missing URL, image, credit or broken word.

Review the opening, metadata, exact joins, exclusions and editorial ending. Prepare `story.json` using `templates/article.example.json` as a guide; specify `headings` and `quotes` by 1-based nonblank merged block number. Select advancing slices in order as `probe:first:last`, all numbers 1-based and inclusive, omitting repeated probes. Example only:

```sh
R=$(python3 scripts/capture.py import "$D/probes" --library "$D/library" \
  --metadata "$D/story.json" 1:5:21 2:3:17) &&
python3 scripts/editions.py "$R" "$D/story-reading"
```

Import checks selected probe hashes and uses the unchanged archive save/verify rules (including unique exact advancing whole-line overlap of at least 120 characters). It never sets reviewed. Only selected probe **files** are archived with their ranges; retain the original probe folder separately. Never take a limit, error or lack of new text as authorization to publish.

## Optional enrichment outside the archive

Inspect `article.json` for the exact block IDs. Use only verified article evidence; AX hints are not automatically attached. To bind a sidecar to this exact revision and a permitted local image, get the two SHA-256 values:

```sh
shasum -a 256 "$R/manifest.json" "$D/photo.png"
```

Create `$D/extras.json` replacing the placeholder digest strings and key. Each block can have any subset of the four fields below. Links are placed after the block rather than guessing inline spans. `heading: true` promotes the block in this export only. Credits can stand alone. Use meaningful nonempty alt text, not filenames.

```json
{
  "manifest_sha256": "REPLACE_WITH_MANIFEST_DIGEST",
  "blocks": {
    "REPLACE_WITH_EXACT_BLOCK_ID": {
      "heading": true,
      "links": [{"label": "Background reading", "url": "https://example.org/story"}],
      "image": {"file": "photo.png", "alt": "A sailboat entering the harbour", "sha256": "REPLACE_WITH_IMAGE_DIGEST"},
      "credit": "Photograph: Example Studio"
    }
  }
}
```

```sh
python3 scripts/editions.py "$R" "$D/illustrated" --sidecar "$D/extras.json"
python3 -B -m unittest discover -s tests -p test_editions.py
```

Only sibling regular PNG/JPEG files with simple names (letters, digits, underscores, hyphens plus extension) up to 16 MiB each are accepted. The exporter checks signature and digest, not decoding or rights. Image bytes including embedded metadata are copied unchanged; inspect them before use. No remote media fetching, automatic vault writes, Calibre database edits, or publication. Sidecars are separate from archive verification; keep them with their source assets for re-export.
