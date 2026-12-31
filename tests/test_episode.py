import json
from pathlib import Path
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from episode import build, merge, score, filehash
from narrate import guard


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        d = Path(self.tmp.name)
        self.dest, self.spec = d/'out', d/'feed.json'
        self.data = json.loads((ROOT/'templates/feed.example.json').read_text())
        self.audio = d/'sample.mp3'
        self.audio.write_bytes(b'unit test only: not real audio')
        self.report = d/'sample.mp3.work/screen.json'
        self.report.parent.mkdir()
        self.report.write_text(json.dumps(dict(source='source', audio=filehash(self.audio), chunks=[.9], full=.91)))

    def stage(self):
        self.spec.write_text(json.dumps(self.data))
        build(self.spec, self.dest)

    def test_xml(self):
        self.data['title'] = 'Rain & <sun>'
        self.stage()
        root = ET.parse(self.dest/'feed.xml')
        self.assertEqual(root.findtext('channel/title'), self.data['title'])
        self.assertEqual(len(root.findall('channel/item')), 1)
        with self.assertRaises(FileExistsError):
            self.stage()

    def test_missing_screen(self):
        self.report.unlink()
        with self.assertRaises(FileNotFoundError):
            self.stage()

    def test_changed_audio(self):
        self.audio.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.stage()

    def test_duplicate(self):
        self.data['episodes'] *= 2
        with self.assertRaises(ValueError):
            self.stage()

    def test_http(self):
        self.data['base'] = 'http://example.invalid/'
        with self.assertRaises(ValueError):
            self.stage()

    def test_merge(self):
        line = 'An unmistakable paragraph. ' * 6 + 'End.'
        self.assertEqual(merge(['A\n'+line, line+'\nB']), 'A\n'+line+'\nB\n')
        for second in ['missing', line, line+'\n'+line+'\nB']:
            with self.assertRaises(ValueError):
                merge([line+'\n'+line, second])

    def test_score(self):
        self.assertEqual(score('Hello!', 'hello'), 1)
        self.assertEqual(score('hello', ''), 0)

    def test_critical_pressure(self):
        mx = Mock()
        mx.get_active_memory.return_value = mx.get_peak_memory.return_value = mx.get_cache_memory.return_value = 0
        with redirect_stdout(StringIO()), self.assertRaises(RuntimeError):
            guard(mx, 1, iter([4, None]).__next__, lambda _: None)
        mx.clear_cache.assert_called_once()
