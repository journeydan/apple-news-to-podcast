"""Private single-reader library. Serve a verified snapshot, never a directory."""

import argparse
import base64
import hmac
import json
import math
import os
import re
import sqlite3
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from email.utils import format_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

from newsarchive import check, load, verify


def terms(text):
    stop = {
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "i",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "with",
    }
    return {w for w in re.findall(r"\w+", text.casefold()) if w not in stop}


class Search:
    """Local distributional search: expand query terms via shared paragraph context."""

    def __init__(self, docs):
        self.docs = docs
        self.df = Counter()
        self.contexts = []
        for key, text in docs.items():
            for line in text.splitlines():
                words = terms(line)
                if words:
                    self.df.update(words)
                    self.contexts.append((key, words))

    def matches(self, query, semantic):
        tokens = query.casefold().split()
        scores = Counter(
            {
                key: 10
                for key, text in self.docs.items()
                if all(t in text for t in tokens)
            }
        )
        if semantic and tokens:
            query_words = terms(query)
            related = Counter()
            for key, words in self.contexts:
                if words & query_words:
                    related.update(words - query_words)
            for key, words in self.contexts:
                common = words & related.keys()
                weight = sum(related[w] / self.df[w] for w in common)
                if len(common) >= 2 or words & query_words:
                    scores[key] = max(
                        scores[key],
                        (weight + len(words & query_words)) / math.sqrt(len(words)),
                    )
        return sorted(scores, key=scores.get, reverse=True)


def byte_range(header, size):
    match = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", header)
    if not match or not any(match.groups()):
        raise ValueError("Invalid range")
    a, b = match.groups()
    first = int(a) if a else max(0, size - int(b))
    last = min(size - 1, int(b)) if a and b else size - 1
    check(first <= last, "Unsatisfiable range")
    return first, last


class Library:
    def __init__(self, root, state, audio=None):
        check(root.is_dir() and not root.is_symlink(), "Missing archive")
        check(
            root.resolve() not in [state.resolve(), *state.resolve().parents],
            "Keep state outside archive",
        )
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.db = state / "progress.sqlite3"
        with closing(sqlite3.connect(self.db)) as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS progress (key TEXT PRIMARY KEY, block TEXT, seconds REAL, version INTEGER)"
            )
        self.rows, self.paths, self.articles, self.media = {}, {}, {}, {}
        docs = {}
        for parent in sorted(root.iterdir()):
            if not re.fullmatch("[a-f0-9]{64}", parent.name):
                continue
            check(parent.is_dir() and not parent.is_symlink(), "Bad article folder")
            revisions = [
                r for r in parent.iterdir() if re.fullmatch("r[0-9]{6,}", r.name)
            ]
            if not revisions:
                continue
            r = max(revisions, key=lambda p: int(p.name[1:]))
            check(verify(r)[0] == parent.name, "Misfiled article")
            key = parent.name + "-" + r.name
            article = json.loads(load(r / "article.json"))
            meta = article["metadata"]
            report = json.loads(load(r / "verification.json"))
            reviewed = json.loads(load(r / "source/selection.json"))["reviewed"] is True
            self.paths[key] = r
            article["timings"] = []
            if audio and reviewed and (audio / key).exists():
                from listen import verify_audio

                try:
                    check(not (audio / key).is_symlink(), "Unexpected audio link")
                    timings = verify_audio(r, audio / key)
                    mp3 = audio / key / "audio.mp3"
                    check(
                        timings and mp3.is_file() and not mp3.is_symlink(),
                        "Incomplete audio",
                    )
                    self.media[key] = (mp3, mp3.stat())
                    article["timings"] = timings
                except Exception as exc:
                    print("Audio held:", key, type(exc).__name__)
            self.articles[key] = article
            self.rows[key] = dict(
                key=key,
                reviewed=reviewed,
                words=report["words"],
                audio=key in self.media,
                **{
                    k: meta.get(k, "")
                    for k in ("title", "author", "publication", "date")
                },
            )
            docs[key] = "\n".join(
                [
                    *(
                        meta.get(k, "")
                        for k in ("title", "author", "publication", "date", "deck")
                    ),
                    *(b["text"] for b in article["blocks"]),
                ]
            ).casefold()
        self.search = Search(docs)

    def progress(self, key, update=None):
        with closing(sqlite3.connect(self.db)) as db, db:
            if update is not None:
                check(isinstance(update, dict), "Invalid update")
                block, seconds, version = (
                    update[k] for k in ("block", "seconds", "version")
                )
                check(
                    type(version) is int
                    and version >= 0
                    and type(seconds) in (int, float)
                    and 0 <= seconds <= 604800
                    and (seconds == 0 or key in self.media)
                    and (
                        block == ""
                        or any(b["id"] == block for b in self.articles[key]["blocks"])
                    ),
                    "Invalid position",
                )
                db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT block,seconds,version FROM progress WHERE key=?", (key,)
            ).fetchone() or ("", 0, 0)
            if update is not None and version == row[2]:
                row = (block, seconds, version + 1)
                db.execute(
                    "INSERT OR REPLACE INTO progress VALUES(?,?,?,?)", (key, *row)
                )
            elif update is not None:
                return 409, dict(zip(("block", "seconds", "version"), row))
            return 200, dict(zip(("block", "seconds", "version"), row))

    def feed(self, origin):
        rss = ET.Element("rss", version="2.0")
        channel = ET.SubElement(rss, "channel")
        for name, value in [
            ("title", "Reading Archive"),
            ("description", "Private narrated editions"),
            ("link", origin),
        ]:
            ET.SubElement(channel, name).text = value
        for key, (path, stat) in sorted(
            self.media.items(), key=lambda pair: pair[1][1].st_mtime, reverse=True
        ):
            item = ET.SubElement(channel, "item")
            ET.SubElement(item, "title").text = self.rows[key]["title"]
            ET.SubElement(item, "guid", isPermaLink="false").text = key
            ET.SubElement(item, "pubDate").text = format_datetime(
                datetime.fromtimestamp(stat.st_mtime, timezone.utc), usegmt=True
            )
            ET.SubElement(
                item,
                "enclosure",
                url=origin + "/audio/" + key,
                type="audio/mpeg",
                length=str(stat.st_size),
            )
        return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


class Reader(BaseHTTPRequestHandler):
    timeout = 15

    def log_message(self, *args):
        pass  # Never log private URLs, credentials or search terms.

    def headers_for(self, code, mime, size, **headers):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'",
        )
        for k, v in headers.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()

    def reply(self, obj, code=200, mime="application/json", **headers):
        data = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.headers_for(code, mime, len(data), **headers)
        if self.command != "HEAD":
            self.wfile.write(data)

    def stream(self, path, stat):
        with path.open("rb") as f:
            now = os.fstat(f.fileno())
            if not os.path.samestat(now, stat) or (now.st_size, now.st_mtime_ns) != (
                stat.st_size,
                stat.st_mtime_ns,
            ):
                return self.reply({}, 409)
            size = stat.st_size
            headers = {"Accept_Ranges": "bytes"}
            start, end, code = 0, size - 1, 200
            if "Range" in self.headers:
                try:
                    start, end = byte_range(self.headers["Range"], size)
                except ValueError:
                    return self.reply({}, 416, Content_Range=f"bytes */{size}")
                headers["Content_Range"] = f"bytes {start}-{end}/{size}"
                code = 206
            remaining = end - start + 1
            self.headers_for(code, "audio/mpeg", remaining, **headers)
            f.seek(start)
            while remaining and self.command != "HEAD":
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def dispatch(self):
        lib = self.server.library
        if self.headers.get("Host") != self.server.host:
            return self.reply({}, 403)
        if not hmac.compare_digest(
            self.headers.get("Authorization", "").encode(), self.server.auth
        ):
            return self.reply({}, 401, WWW_Authenticate='Basic realm="Reading Archive"')
        url = urlsplit(self.path)
        route, _, key = url.path.rpartition("/")
        if self.command == "POST":
            if route != "/api/progress" or key not in lib.rows:
                return self.reply({}, 404)
            if (
                self.headers.get("Origin", self.server.origin) != self.server.origin
                or self.headers.get_content_type() != "application/json"
            ):
                return self.reply({}, 403)
            size = int(self.headers.get("Content-Length", 0))
            check(0 < size <= 2048, "Invalid size")
            update = json.loads(self.rfile.read(size))
            check(isinstance(update, dict), "Invalid progress")
            status, result = lib.progress(key, update)
            return self.reply(result, status)
        if url.path == "/":
            return self.reply(
                load(Path(__file__).with_name("library.html")),
                mime="text/html; charset=utf-8",
            )
        if url.path == "/feed.xml":
            return self.reply(lib.feed(self.server.origin), mime="application/rss+xml")
        if url.path == "/api/library":
            params = parse_qs(url.query, max_num_fields=4)
            query = params.get("q", [""])[0]
            check(len(query) <= 300, "Long query")
            keys = lib.search.matches(query, params.get("mode") == ["semantic"])
            return self.reply(
                [dict(lib.rows[k], progress=lib.progress(k)[1]) for k in keys]
            )
        if route == "/api/article" and key in lib.rows:
            return self.reply(dict(lib.articles[key], progress=lib.progress(key)[1]))
        if route == "/audio" and key in lib.media:
            return self.stream(*lib.media[key])
        if (
            route.startswith("/download/")
            and route[10:] in lib.rows
            and key in ("article.md", "book.epub")
        ):
            revision = lib.paths[route[10:]]
            verify(revision)
            if key == "article.md":
                data, mime = load(revision / key), "text/markdown; charset=utf-8"
            else:
                from editions import export

                with tempfile.TemporaryDirectory() as tmp:
                    dest = Path(tmp) / "export"
                    export(revision, dest)
                    data, mime = load(dest / key), "application/epub+zip"
            return self.reply(
                data,
                mime=mime,
                Content_Disposition='attachment; filename="' + key + '"',
            )
        self.reply({}, 404)

    def do_GET(self):
        try:
            self.dispatch()
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            self.reply({}, 400)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (OSError, sqlite3.Error):
            self.reply({}, 503)

    do_HEAD = do_POST = do_GET


def server(lib, password, port=8734, origin=None, container=False):
    check(
        len(password) >= 20 and password.isascii() and password.isprintable(),
        "Use a long random ASCII password",
    )
    if origin:
        check(
            re.fullmatch(r"https://[A-Za-z0-9.-]+(:[0-9]{1,5})?", origin),
            "Expected HTTPS origin without trailing slash",
        )
    http = ThreadingHTTPServer(("0.0.0.0" if container else "127.0.0.1", port), Reader)
    http.library = lib
    http.origin = origin or f"http://127.0.0.1:{http.server_port}"
    http.host = urlsplit(http.origin).netloc
    http.auth = b"Basic " + base64.b64encode(b"reader:" + password.encode())
    return http


if __name__ == "__main__":
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("library", "state", "password-file", "audio"):
        parser.add_argument("--" + name, type=Path, required=name != "audio")
    parser.add_argument("--port", type=int, default=8734)
    parser.add_argument("--origin", help="Trusted reverse proxy HTTPS origin")
    parser.add_argument(
        "--container",
        action="store_true",
        help="Only inside a container with loopback port mapping",
    )
    args = parser.parse_args()
    library = Library(args.library, args.state, args.audio)
    with server(
        library,
        load(args.password_file).decode().strip(),
        args.port,
        args.origin,
        args.container,
    ) as http:
        print(len(library.rows), "articles at", http.origin, flush=True)
        http.serve_forever()
