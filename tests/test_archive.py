import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from newsarchive import save, verify, load


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Path(tmp.name)
        self.meta = {'title':'The crossing', 'author':'A & B', 'url':'https://apple.news/Aexample'}
        self.body = load(ROOT/'assets/sample.txt')

    def add(self, body=None):
        return save(self.lib,self.meta,[body or self.body],[None])

    def test_round_trip(self):
        p = self.add()
        self.assertEqual(load(p/'article.txt'),self.body)
        self.assertEqual(load(p/'source/0001.txt'),self.body)
        self.assertIn('Unverified', json.loads(load(p/'verification.json'))['text'])
        self.meta = dict(reversed(list(self.meta.items())))
        self.assertEqual(self.add(),p)
        verify(p)

    def test_revisions(self):
        first = self.add()
        self.meta['url'] += '?ref=share'
        second = self.add(b'A new opening.\n'+self.body)
        self.assertEqual(second,first.parent/'r000002')
        self.assertEqual(load(first/'article.txt'),self.body)
        blocks = lambda p: json.loads(load(p/'article.json'))['blocks']
        self.assertEqual(blocks(first),blocks(second)[1:])

    def test_duplicate_across_urls(self):
        self.add()
        self.meta['url'] += '2'
        with self.assertRaisesRegex(ValueError,'Identical body'):
            self.add()

    def test_join_and_structure(self):
        overlap = self.body.splitlines()[0]
        pages = [b'Menu\r\nSection\r\n'+overlap,overlap+b'\nEnd.\nMore stories']
        self.meta.update(headings=[1],quotes=[3])
        p = save(self.lib,self.meta,pages,[[2,3],[1,2]],True)
        self.assertEqual(load(p/'source/0001.txt'),pages[0])
        self.assertEqual(load(p/'article.txt'),b'Section\n\n'+overlap+b'\n\nEnd.\n')
        self.assertIn(b'<blockquote',load(p/'article.html'))
        self.assertIn(b'## Section',load(p/'article.md'))
        verify(p)

    def test_gap_or_repeat(self):
        for end in (b'No overlap',self.body):
            with self.assertRaises(ValueError):
                save(self.lib,self.meta,[self.body,end],[None,None])
        self.assertFalse(list(self.lib.rglob('manifest.json')))

    def test_tamper(self):
        p = self.add()
        for name in ['source/0001.txt','article.txt','article.html','article.md','verification.json','manifest.json']:
            target = p/name
            before = load(target)
            target.write_bytes(before+b'!')
            with self.assertRaises(ValueError):
                verify(p)
            target.write_bytes(before)

    def test_markup(self):
        self.meta['title'] = '<script>alert(1)</script>'
        p = self.add(b'![load](https://example.invalid/image) <img src=x>')
        self.assertNotIn(b'<script>',load(p/'article.html'))
        self.assertNotIn(b'<img',load(p/'article.html'))
        self.assertNotIn(b'![load]',load(p/'article.md'))

    def test_invalid_inputs(self):
        for bad in (b' ', b'\xff', b'\x00'):
            with self.assertRaises(ValueError):
                self.add(bad)
        self.meta['url'] = 'javascript:alert(1)'
        with self.assertRaises(ValueError):
            self.add()
