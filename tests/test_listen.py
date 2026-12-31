"""Offline fixtures; no speech engine or media binary required."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import listen
import newsarchive


class Synthetic:
    def __init__(self, body):
        self.text = body.decode().strip().split('\n\n')
        self.calls = []
        self.voice = 'test'
        self.interrupt = False
        self.bad = None

    def settings(self):
        return dict(provider='say', voice=self.voice, asr='a'*64, rate=listen.RATE)

    def render(self, text, folder):
        i = self.text.index(text)
        if self.interrupt and i == 1:
            raise InterruptedError
        self.calls.append(i)
        with wave.open(str(folder/'speech.wav'), 'wb') as f:
            f.setparams((1, 2, listen.RATE, 0, 'NONE', 'not compressed'))
            f.writeframes(b'\x10\x00' * (listen.RATE*(i+1)))

    def transcribe(self, path):
        if path.suffix == '.mp3':
            text = ' '.join(self.text)
        else:
            text = self.text[self.calls[-1]]
        return text + ' Extra words.' if self.bad == path.suffix else text


def synthetic_join(folder, paths):
    (folder/'candidate.mp3').write_bytes(b'fixture' + bytes(len(paths)))


class Listen(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.body = (ROOT/'assets/sample.txt').read_bytes()
        self.engine = Synthetic(self.body)
        self.revision = self.save()
        self.dest = self.work/'audio'
        join = patch.object(listen, 'assemble', synthetic_join)
        join.start()
        self.addCleanup(join.stop)

    def save(self, title='The ferry', reviewed=True):
        return newsarchive.save(self.work/'library', {'title': title}, [self.body], [None], reviewed)

    def build(self):
        return listen.build(self.revision, self.dest, self.engine)

    def verify(self):
        return listen.verify_audio(self.revision, self.dest)

    def test_sentence_edits(self):
        a, b, c = listen.sentences(self.engine.text[0])
        for text, kind in [(a+' '+c, 'omission'), (' '.join([a,b,b,c]), 'repetition'),
                           (' '.join([a,b.replace('lamp', 'road'),c]), 'substitution')]:
            with self.subTest(kind=kind):
                issues = listen.audit(self.engine.text[0], text)
                self.assertEqual(issues[0]['kind'], kind)
                self.assertEqual(issues[0]['sentences'], [2])
        self.assertTrue(listen.audit(a, ''))
        self.assertFalse(listen.audit(a, a.upper().replace('HARBOUR', 'HARBOR')))

    def test_resumes_and_measures(self):
        self.engine.interrupt = True
        with self.assertRaises(InterruptedError):
            self.build()
        self.assertFalse((self.dest/'audio.mp3').exists())
        self.engine.interrupt = False
        self.engine.voice = 'different'
        with self.assertRaises(ValueError):
            self.build()
        self.engine.voice = 'test'
        blocks = json.loads((self.revision/'article.json').read_bytes())['blocks']
        expected = [dict(id=b['id'], start=x, end=y) for b,x,y in zip(blocks, [0,1], [1,3])]
        self.assertEqual(self.build(), expected)
        self.assertEqual(self.verify(), expected)
        self.assertEqual(self.build(), expected)
        self.assertEqual(self.engine.calls, [0,1])
        with self.assertRaises(ValueError):
            listen.verify_audio(self.save('Another title'), self.dest)

    def test_reject_changed_partial(self):
        self.engine.interrupt = True
        with self.assertRaises(InterruptedError):
            self.build()
        path = self.dest/'000000/speech.wav'
        path.write_bytes(path.read_bytes()[:-2] + b'zz')
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse((self.dest/'audio.mp3').exists())

    def test_held_segment_and_final(self):
        for suffix, report in [('.wav','000000/screen.json'), ('.mp3','held.json')]:
            self.dest = self.work/suffix
            self.engine.bad = suffix
            with self.assertRaisesRegex(ValueError, 'held'):
                self.build()
            self.assertTrue(json.loads((self.dest/report).read_bytes())['issues'])
            self.assertFalse((self.dest/'audio.mp3').exists())
            with self.assertRaises(ValueError):
                self.verify()

    def test_every_artifact_checked(self):
        self.build()
        for file in ['plan.json','000001/screen.json','complete.json','000000/speech.wav','audio.mp3']:
            with self.subTest(file=file):
                path = self.dest/file
                original = path.read_bytes()
                path.write_bytes(original + b' ')
                with self.assertRaises(ValueError):
                    self.verify()
                path.write_bytes(original)
        report = self.dest/'complete.json'
        obj = json.loads(report.read_bytes())
        obj['transcript'] = self.engine.text[0]
        obj['transcript_sha256'] = listen.digest(obj['transcript'].encode())
        report.write_bytes(listen.dump(obj))
        with self.assertRaises(ValueError):
            self.verify()

    def test_refuse_links_and_conflicts(self):
        self.dest.mkdir()
        other = self.work/'elsewhere'
        (self.dest/'audio.mp3').symlink_to(other)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(other.exists())
        self.dest = self.revision/'audio'
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.dest.exists())

    def test_review_required(self):
        self.revision = self.save(reviewed=False)
        with self.assertRaises(ValueError):
            self.build()
        self.assertFalse(self.dest.exists())

    def test_long_block_preserves_all_words(self):
        self.body = b' '.join([self.body.splitlines()[0]]*4)
        job = listen.plan(self.save(), self.engine.settings())
        self.assertGreater(len(job['chunks']), 1)
        self.assertEqual(' '.join(c['text'] for c in job['chunks']), self.body.decode())
        records = [dict(frames=listen.RATE)] * len(job['chunks'])
        result = listen.summary(job, records, ROOT/'assets/sample.txt', self.body.decode())
        self.assertEqual(len(result['sync']), 1)
        self.assertEqual(result['sync'][0]['end'], len(records))

    def test_model_content_binding(self):
        p = self.work/'weights'
        p.mkdir()
        (p/'data').write_bytes(b'a')
        first = listen.snapshot(p)
        (p/'data').write_bytes(b'b')
        self.assertNotEqual(first, listen.snapshot(p))
