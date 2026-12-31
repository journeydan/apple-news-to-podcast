import json
import secrets
import sys
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from library import Library, server
from newsarchive import save


class ReaderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.rev = save(
            self.root / "books",
            {"title": "Crossing & return"},
            [b"The evening ferry crosses the harbour.\nOur bicycle rolls ashore."],
            [None],
            True,
        )
        save(
            self.root / "books",
            {"title": "A second crossing"},
            [b"Our harbour pilot crosses on foot."],
            [None],
        )
        self.lib = Library(self.root / "books", self.root / "state")
        self.key = self.rev.parent.name + "-" + self.rev.name
        self.http = server(self.lib, secrets.token_hex(16), 0)
        self.addCleanup(self.http.server_close)
        threading.Thread(
            target=self.http.serve_forever, args=(0.01,), daemon=True
        ).start()
        self.addCleanup(self.http.shutdown)

    def call(self, path, status=200, method="GET", body=None, **headers):
        headers.setdefault("Authorization", self.http.auth)
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            body = json.dumps(body)
        c = HTTPConnection("127.0.0.1", self.http.server_port, timeout=3)
        try:
            c.request(method, path, body, headers)
            res = c.getresponse()
            self.assertEqual(res.status, status)
            data = res.read()
            if data and res.getheader("Content-Type") == "application/json":
                return json.loads(data)
            return data
        finally:
            c.close()

    def test_private(self):
        for url in [
            "/",
            "/api/library",
            "/feed.xml",
            "/download/" + self.key + "/article.md",
        ]:
            self.call(url, 401, Authorization="")
        self.call("/api/library", 403, Host="invalid.example")
        self.call("/download/" + self.key + "/source/0001.txt", 404)
        self.call("/api/article/../manifest.json", 404)
        self.assertIn(b"bicycle", self.call("/download/" + self.key + "/article.md"))
        self.assertEqual(ET.fromstring(self.call("/feed.xml")).findall(".//item"), [])

    def test_search(self):
        self.assertEqual(len(self.call("/api/library?q=FERRY")), 1)
        self.assertEqual(len(self.call("/api/library?q=ferry&mode=semantic")), 2)
        self.assertEqual(self.call("/api/library?q=unknown"), [])

    def test_sync(self):
        url = "/api/progress/" + self.key
        block = self.call("/api/article/" + self.key)["blocks"][1]["id"]
        data = {"block": block, "seconds": 0, "version": 0}
        self.call(url, 403, "POST", data, Origin="https://example.invalid")
        self.call(url, 400, "POST", dict(data, block="not-present"))
        self.call(url, 400, "POST", dict(data, seconds=float("nan")))
        saved = self.call(url, 200, "POST", data)
        self.assertEqual(saved["version"], 1)
        self.assertEqual(self.call(url, 409, "POST", dict(data, block="")), saved)
        self.assertEqual(self.call("/api/article/" + self.key)["progress"], saved)
        self.assertEqual(
            Library(self.root / "books", self.root / "state").progress(self.key)[1],
            saved,
        )
        save(
            self.root / "books",
            {"title": "New title"},
            [b"The evening ferry crosses the harbour.\nOur bicycle rolls ashore."],
            [None],
            True,
        )
        self.assertEqual(len(Library(self.root / "books", self.root / "state").rows), 2)

    def test_stream_transport(self):
        # Transport-only bytes; real admission goes through verify_audio at startup.
        p = self.root / "transport"
        p.write_bytes(bytes(range(100)))
        self.lib.media[self.key] = (p, p.stat())
        url = "/audio/" + self.key
        self.assertEqual(self.call(url, 206, Range="bytes=0-31"), bytes(range(32)))
        self.assertEqual(self.call(url, 206, Range="bytes=-2"), bytes([98, 99]))
        self.call(url, 416, Range="bytes=200-")
        self.assertEqual(self.call(url, method="HEAD"), b"")
        rss = ET.fromstring(self.call("/feed.xml"))
        self.assertEqual(rss.find(".//enclosure").get("url"), self.http.origin + url)
        p.write_bytes(b"changed")
        self.call(url, 409)
