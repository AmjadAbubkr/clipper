"""Speed quick-wins (audit findings 1, 2, 3, 5): DTW word-timestamp gate for clean/RTL,
no final transcription when captions are off, no facecam detection for cam-less layouts,
memoised Ollama probe. Whisper and the probe are mocked; the /make tests run the real
handler against a 6 s lavfi source with export replaced by a recorder."""
import io, json, subprocess, sys, tempfile, time, types, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import captions


class _Word:
    def __init__(self, word, start, end): self.word, self.start, self.end = word, start, end


class _Seg:
    def __init__(self, start, end, text, words=None): self.start, self.end, self.text, self.words = start, end, text, words


class _Info:
    language = 'x'


class FakeModel:
    def __init__(self): self.calls = []

    def transcribe(self, audio, **kw):
        self.calls.append(kw)
        text = 'hello brave new world'
        raw = text.split()
        if kw.get('word_timestamps'):
            words = [_Word(w, i * .5, i * .5 + .4) for i, w in enumerate(raw)]
            return [_Seg(0.0, 2.0, text, words)], _Info()
        return [_Seg(0.0, 2.0, text, None)], _Info()


class WordTimestampGate(unittest.TestCase):
    def run_transcribe(self, **kw):
        fake = FakeModel()
        fw = types.ModuleType('faster_whisper'); fw.WhisperModel = object
        with tempfile.TemporaryDirectory() as d:
            data = Path(d)
            with mock.patch.dict(sys.modules, {'faster_whisper': fw}), \
                 mock.patch.object(captions, '_load', return_value=fake), \
                 mock.patch.object(captions, '_load_audio', return_value=[]), \
                 mock.patch.object(captions.subprocess, 'run', return_value=mock.Mock(returncode=0)):
                captions.MODELS.pop('fake-model', None)
                res = captions.transcribe(Path('clip.mp4'), 0, 4, data, lambda m: None, model='fake-model', **kw)
        return fake, res

    def test_helper_clean_and_rtl_skip_dtw(self):
        self.assertFalse(captions.word_timestamps_for('clean', 'en'))
        self.assertFalse(captions.word_timestamps_for('karaoke', 'ar'))
        self.assertFalse(captions.word_timestamps_for(None, 'fa'))
        self.assertTrue(captions.word_timestamps_for('karaoke', 'en'))
        self.assertTrue(captions.word_timestamps_for('hormozi', None))
        self.assertTrue(captions.word_timestamps_for(None, 'hinglish'))

    def test_clean_style_passes_false_and_text_matches(self):
        fake, res = self.run_transcribe(style='clean', language='en')
        self.assertIs(fake.calls[0]['word_timestamps'], False)
        self.assertEqual([w['text'] for w in res['words']], 'hello brave new world'.split())

    def test_rtl_language_passes_false(self):
        fake, res = self.run_transcribe(style='karaoke', language='ar')
        self.assertIs(fake.calls[0]['word_timestamps'], False)
        self.assertEqual([w['text'] for w in res['words']], 'hello brave new world'.split())

    def test_ltr_highlight_style_keeps_true(self):
        fake, res = self.run_transcribe(style='karaoke', language='en')
        self.assertIs(fake.calls[0]['word_timestamps'], True)
        self.assertEqual([w['text'] for w in res['words']], 'hello brave new world'.split())

    def test_default_keeps_true(self):
        fake, _ = self.run_transcribe(language='en')
        self.assertIs(fake.calls[0]['word_timestamps'], True)

    def test_spread_times_fill_the_segment(self):
        _, res = self.run_transcribe(style='clean', language='en')
        ws = res['words']
        self.assertAlmostEqual(ws[0]['start'], 0.0)
        self.assertAlmostEqual(ws[-1]['end'], 2.0)
        self.assertEqual([w['start'] for w in ws], sorted(w['start'] for w in ws))
        self.assertTrue(all(w['end'] > w['start'] for w in ws))


class OllamaProbeMemo(unittest.TestCase):
    def setUp(self):
        import smart
        self.smart = smart
        smart._OLLAMA_PROBE.update(at=0.0, names=None)

    def tearDown(self):
        self.smart._OLLAMA_PROBE.update(at=0.0, names=None)

    def test_probe_once_across_repeats(self):
        body = json.dumps({'models': [{'name': 'llama3.2:3b'}, {'name': 'gemma4:e2b'}]}).encode()
        with mock.patch.object(self.smart.llm, 'model_name', return_value=None), \
             mock.patch.object(self.smart.urllib.request, 'urlopen', return_value=io.BytesIO(body)) as urlopen:
            self.assertEqual(self.smart._model(False), 'llama3.2:3b')
            self.assertEqual(self.smart._model(False), 'llama3.2:3b')
            self.assertEqual(self.smart._model(True), 'gemma4:e2b')
            self.assertEqual(urlopen.call_count, 1)

    def test_dead_ollama_probe_is_memoised_too(self):
        import urllib.error
        with mock.patch.object(self.smart.llm, 'model_name', return_value=None), \
             mock.patch.object(self.smart.urllib.request, 'urlopen', side_effect=urllib.error.URLError('refused')) as urlopen:
            for _ in range(3):
                self.assertIsNone(self.smart._model(False))
            self.assertEqual(urlopen.call_count, 1)


class MakeGates(unittest.TestCase):
    """Real /make handler, tiny lavfi source, export replaced by a recorder."""

    def run_make(self, payload):
        import app as neon_app
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        data = Path(tmp.name)
        key = 'a' * 32 if payload.get('layout') != 'stack' else 'b' * 32
        import app as _app0
        src = _app0.DATA / (key + '.mp4')   # standalone.new_source uses the DATA captured at import; removed in finally below
        subprocess.run(['ffmpeg', '-nostdin', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=320x180:rate=12',
                        '-f', 'lavfi', '-i', 'sine=frequency=440', '-t', '6', '-c:v', 'libx264', '-c:a', 'aac', str(src)], check=True)
        captured = {}

        def fake_export(body, job):
            captured['body'] = body
            neon_app.state[job] = {'status': 'done', 'file': job, 'srt': None, 'error': None}
            return {'job': job}

        old_data = neon_app.DATA
        jobs_made = []
        real_save = neon_app.app.neon['save']

        def save_spy(job, row):
            if job not in jobs_made: jobs_made.append(job)
            return real_save(job, row)

        fc = {'found': False, 'confidence': 0, 'method': 'test', 'cam': {'x': 0, 'y': 0, 'w': .25, 'h': .3},
              'game': {'x': .25, 'y': 0, 'w': .75, 'h': 1}, 'reason': 'none'}
        transcribe = mock.Mock(return_value={'words': [{'start': .1, 'end': .4, 'text': 'hi'}], 'language': 'en'})
        import transcripts, vision
        neon_app.DATA = data
        neon_app.app.neon['save'] = save_spy
        try:
            with mock.patch.object(neon_app, 'start_export', side_effect=fake_export), \
                 mock.patch.object(neon_app, 'transcribe', transcribe), \
                 mock.patch.object(neon_app.facecam_detect, 'detect', return_value=fc) as detect, \
                 mock.patch.object(transcripts, 'cached_source', return_value=None), \
                 mock.patch.object(vision, 'model', return_value=None):
                from fastapi.testclient import TestClient
                client = TestClient(neon_app.app, client=("127.0.0.1", 50000))
                resp = client.post('/make', json={'id': key, 'resolution': 720, 'moments': [{'start': 0, 'end': 2}], **payload})
                self.assertEqual(resp.status_code, 200, resp.text)
                job = resp.json()['job']
                jobs_made.append(job)
                deadline = time.monotonic() + 90
                row = {}
                while time.monotonic() < deadline:
                    row = client.get('/make/' + job).json()
                    if row.get('status') != 'running': break
                    time.sleep(.2)
        finally:
            neon_app.DATA = old_data
            try: src.unlink(missing_ok=True)
            except OSError: pass
            neon_app.app.neon['save'] = real_save
            for j in jobs_made:
                neon_app.state.pop(j, None)
                for base in (old_data, data):
                    try: (base / (j + '.state.json')).unlink(missing_ok=True)
                    except OSError: pass
        self.assertEqual(row.get('status'), 'done', row)
        return captured.get('body'), transcribe, detect

    def test_captions_off_skips_final_transcribe(self):
        body, transcribe, _ = self.run_make({'layout': 'blur', 'captions': False})
        transcribe.assert_not_called()
        self.assertIs(body['captions'], False)
        self.assertEqual(body['words'], [])

    def test_blur_layout_skips_facecam_detection(self):
        _, _, detect = self.run_make({'layout': 'blur', 'captions': True})
        self.assertEqual(detect.call_count, 0)

    def test_cam_layout_still_detects_facecam(self):
        body, transcribe, detect = self.run_make({'layout': 'stack', 'captions': True})
        self.assertGreaterEqual(detect.call_count, 1)
        self.assertTrue(transcribe.called)   # captions on + no words in hand: final pass still runs


if __name__ == '__main__':
    unittest.main()
