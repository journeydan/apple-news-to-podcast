# Private library

Run from the checkout. Start with a dedicated local directory outside the repository. Use a private, local filesystem for the progress database. Do not place it in the library, a synced folder or a database used by another application.

```sh
umask 077
BASE="$HOME/Reading Room"
mkdir -p "$BASE/books" "$BASE/audio" "$BASE/state"
python3 -c 'import secrets,sys; open(sys.argv[1],"x").write(secrets.token_urlsafe(32))' "$BASE/password"
R=$(python3 scripts/newsarchive.py add --library "$BASE/books" --metadata templates/article.example.json assets/sample.txt --reviewed)
KEY="$(basename "$(dirname "$R")")-$(basename "$R")"
python3 scripts/library.py --library "$BASE/books" --state "$BASE/state" --audio "$BASE/audio" --password-file "$BASE/password"
```

Open `http://127.0.0.1:8734/` (use the exact host). Username `reader`; retrieve the password from the generated file privately. Do not put it in a URL or a chat. Retain the password between launches; the generation command refuses replacement. Stop with Ctrl+C. Use `--reviewed` for the known original sample above only or after reviewing the actual article. The service verifies the latest revision of each story on startup. Restart after importing books, replacing audio or changing credentials. A broken archive is an error, not permission to use an older revision silently.

Full-text mode finds all query fragments across title, author, publication, date, deck and body. Semantic mode expands terms through shared paragraph contexts in this library, favouring passages that share multiple terms. No downloads or hosted search. This lightweight distributional method needs a corpus: it can miss synonyms with no shared context and can return unrelated results. It is not a pretrained embedding model.

For synced playback use the [audio workflow](listen.md) with output directory `"$BASE/audio/$KEY"` beside, not inside, the original. Only reviewed revisions with passing audio evidence are eligible. The progress database stores a block and audio position per revision, not a separate account per device. Stale updates return HTTP 409. Reopen a story to pick up progress from another device. Back up the archive, audio and stopped server state separately. Raw captures, source evidence and speech work files have no HTTP route. Markdown includes metadata, so review it before sharing.

`/feed.xml` is an authenticated RSS endpoint for compatible private clients. Use only clients that support HTTP Basic on both feed and enclosures without handing the credentials or content to a third party. No public upload. This is a single-reader service for trusted devices, not an internet-facing web host.

## Container Manager / Docker Compose

Build from a clean checkout, not your private archive. Set `READER_UID`, `READER_GID` to a dedicated unprivileged account, and `BOOKS_DIR`, `AUDIO_DIR`, `STATE_DIR`, `PASSWORD_PATH` to the corresponding absolute paths from the example. Precreate every mount; the first two directories and password file must be readable, only state writable. Verify the actual paths and ACLs first. Use `docker compose config`, then `docker compose up -d --build` on a host you control. Inspect `docker compose ps`, the actual read-only mounts and loopback binding. Check anonymous access returns 401 and the authenticated library includes the intended titles. Stop with `docker compose down`. No local synthesis or News capture runs in the container.

For Synology, create an isolated Container Manager project with these files and variables. Keep the service bound to loopback. For another device use an authenticated encrypted tunnel with the same local address, or place a private HTTPS reverse proxy in front and add `command: ["--origin", "https://reader.example.invalid"]` under `reader`, substituting your exact origin. Preserve Host, Authorization, Origin and Range, disable proxy caching and query logging, restrict access and set request size/rate limits. Never forward the plain HTTP port. The server rejects unexpected hosts. Do not run `--container` directly on a host; it listens on all interfaces **inside** the container.
