import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import capture
import editions
import newsarchive as archive


class Editions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / 'out'
        self.meta = dict(title='A & <B>', author='One "writer"', publication='A&B', headings=[1], quotes=[3])
        self.rev = archive.save(self.root / 'library', self.meta,
                                [b'Sidebar <script>\nStart & end\n![[unsafe]] <script>alert()\nQuote\n'], [[2, 4]])
        self.key = json.loads((self.rev / 'article.json').read_bytes())['blocks'][1]['id']
        self.side = self.root / 'extra.json'
        self.entry = dict(links=[dict(label='A & B', url='https://example.org/a?x=1&y=2')],
                          credit='Photo by <A>', heading=True)
        self.spec = dict(manifest_sha256=archive.digest((self.rev / 'manifest.json').read_bytes()),
                         blocks={self.key: self.entry})

    def test_default(self):
        editions.export(self.rev, self.dest)
        self.assertEqual({p.name for p in self.dest.iterdir()}, {'compare.html', 'article.md', 'book.epub'})
        compare = (self.dest / 'compare.html').read_text()
        self.assertIn('Sidebar &lt;script&gt;', compare)
        self.assertIn('<mark>Start &amp; end</mark>', compare)
        self.assertNotIn('<script>', compare)
        note = (self.dest / 'article.md').read_text()
        self.assertNotIn('![[', note)
        self.assertIn('## Start', note)
        self.assertIn('> Quote', note)
        self.assertNotIn('Sidebar', note)
        self.assertIn('Unverified boundaries', note)
        with zipfile.ZipFile(self.dest / 'book.epub') as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(z.infolist()[0].filename, 'mimetype')
            self.assertEqual(z.infolist()[0].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(z.read('mimetype'), b'application/epub+zip')
            root = ET.fromstring(z.read('META-INF/container.xml')).find('.//{*}rootfile').get('full-path')
            package = ET.fromstring(z.read(root))
            items = {i.get('id'): i for i in package.findall('.//{*}item')}
            self.assertEqual(items['nav'].get('properties'), 'nav')
            self.assertEqual(package.find('.//{*}title').text, self.meta['title'])
            story = items[package.find('.//{*}itemref').get('idref')]
            article = ET.fromstring(z.read('EPUB/' + story.get('href')))
            self.assertIsNone(article.find('.//{*}script'))
            self.assertNotIn('Sidebar', ''.join(article.itertext()))
            self.assertEqual(article.find('.//{*}blockquote').text, 'Quote')
            nav = ET.fromstring(z.read('EPUB/' + items['nav'].get('href')))
            links = nav.findall('.//{*}a')
            self.assertEqual(len(links), 2)
            for a in links:
                name, key = a.get('href').split('#')
                self.assertEqual(name, story.get('href'))
                self.assertIsNotNone(article.find(f'.//*[@id="{key}"]'))
        with self.assertRaises(FileExistsError):
            editions.export(self.rev, self.dest)
        archive.verify(self.rev)

    def test_sidecar(self):
        data = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')
        (self.root / 'a.png').write_bytes(data)
        image = dict(file='a.png', alt='A "dot" & <more>', sha256=archive.digest(data))
        self.entry['image'] = image
        self.side.write_bytes(archive.dump(self.spec))
        editions.export(self.rev, self.dest, sidecar=self.side, lang='fr-CA')
        with zipfile.ZipFile(self.dest / 'book.epub') as z:
            doc = ET.fromstring(z.read('EPUB/article.xhtml'))
            self.assertEqual(doc.get('lang'), 'fr-CA')
            img = doc.find('.//{*}img')
            self.assertEqual(img.get('alt'), image['alt'])
            self.assertEqual(doc.find('.//{*}figcaption').text, self.entry['credit'])
            self.assertEqual(doc.find('.//{*}a').get('href'), self.entry['links'][0]['url'])
            self.assertEqual(len(doc.findall('.//{*}h2')), 2)
            self.assertEqual(z.read('EPUB/' + img.get('src')), data)
            self.assertIn(img.get('src'), z.read('EPUB/package.opf').decode())
            self.assertEqual((self.dest / img.get('src')).read_bytes(), data)
            self.assertIn(img.get('src'), (self.dest / 'article.md').read_text())
        archive.verify(self.rev)

    def test_reject(self):
        for bad in [dict(links=[dict(label='x', url='javascript:alert(1)')]),
                    dict(credit='a\nb'), dict(image=dict(file='../a.png', alt='a', sha256='x'))]:
            self.spec['blocks'][self.key] = bad
            self.side.write_bytes(archive.dump(self.spec))
            with self.assertRaises(ValueError):
                editions.export(self.rev, self.dest, sidecar=self.side)
        self.spec.update(manifest_sha256='wrong', blocks={})
        self.side.write_bytes(archive.dump(self.spec))
        with self.assertRaises(ValueError):
            editions.export(self.rev, self.dest, sidecar=self.side)
        with self.assertRaises(ValueError):
            editions.export(self.rev, self.rev / 'extra')
        (self.rev / 'article.txt').write_bytes(b'tampered')
        with self.assertRaises(ValueError):
            editions.export(self.rev, self.dest)
        self.assertFalse(self.dest.exists())


class Capture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.dest = self.root / 'probes'
        self.window = dict(pid=3, window_id=7, app_name='News', is_on_screen=True, title='Story')
        self.state = dict(pid=3, window_id=7, elements=[dict(role='AXHeading', label='Lead'),
                          dict(role='AXStaticText', label='Partial', value='Full text'),
                          dict(role='AXButton', label='Back')])
        self.presses = 0
        self.meta = self.root / 'metadata.json'
        self.meta.write_text('{"title":"Story"}')

    def fake(self, tool, args):
        self.assertEqual(args['pid'], 3)
        if tool == 'list_windows':
            return archive.dump(dict(windows=[self.window]))
        self.assertEqual(args['window_id'], 7)
        if tool == 'get_window_state':
            self.assertFalse(args['include_screenshot'])
            return archive.dump(dict(structuredContent=self.state))
        if tool == 'press_key':
            self.assertEqual(args['delivery_mode'], 'background')
            self.presses += 1
            return b'{"effect":"unverifiable"}'
        self.assertEqual(tool, 'page')
        return next(self.pages)

    @patch('capture.time.sleep')
    def test_bounded(self, _):
        overlap = b'w' * 120
        self.pages = iter([b'chrome\nA\n' + overlap] + [overlap + b'\nB'] * 2)
        log = capture.capture(self.dest, 3, 7, call=self.fake)
        self.assertEqual(log['stop'], 'repeat')
        self.assertEqual(self.presses, 2)
        rev = capture.ingest(self.dest, self.root / 'lib', self.meta, ['1:2:3', '2:1:2'])
        archive.verify(rev)
        self.assertEqual((rev / 'article.txt').read_bytes(), b'A\n\n' + overlap + b'\n\nB\n')
        with self.assertRaises(ValueError):
            capture.ingest(self.dest, self.root / 'lib', self.meta, ['1:2:2', '2:1:2'])
        (self.dest / '0001.txt').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            capture.ingest(self.dest, self.root / 'lib', self.meta, ['1:1:1'])

    def test_ax(self):
        log = capture.capture(self.dest, 3, 7, 1, ax=True, call=self.fake)
        self.assertEqual(log['stop'], 'limit')
        self.assertEqual(self.presses, 0)
        self.assertIn('Partial', (self.dest / '0001.rows.json').read_text())
        rev = capture.ingest(self.dest, self.root / 'lib', self.meta, ['1:1:2'])
        self.assertEqual((rev / 'article.txt').read_text(), 'Lead\n\nFull text\n')
        self.assertIn('Derived', (rev / 'article.json').read_text())

    def test_scope(self):
        self.window['app_name'] = 'Other'
        with self.assertRaises(ValueError):
            capture.capture(self.dest, 3, 7, call=self.fake)
        self.window['app_name'] = 'News'
        self.state['window_id'] = 99
        with self.assertRaises(ValueError):
            capture.capture(self.root / 'second', 3, 7, call=self.fake)
        self.assertEqual(self.presses, 0)
        with self.assertRaises(ValueError):
            capture.capture(self.root / 'third', 3, 7, 41, call=self.fake)


if __name__ == '__main__':
    unittest.main()
