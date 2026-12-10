"""History tab backend: /history/{id}/copy|open|rename + DELETE /history/{id}.

Clips live in the engine data dir ({id}.json + {id}.mp4 + caption/cover sidecars),
the same files /library reads. Tests seed a temp data dir and monkeypatch the two
subprocess helpers (_history_copy_file / _history_open_folder) so no real clipboard
is touched and Explorer never opens.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def seed_clip(data, clip_id, title='first clip', mtime=None, captions=('srt', 'ass')):
    data = Path(data)
    (data / (clip_id + '.mp4')).write_bytes(b'fake mp4 ' + clip_id.encode())
    for kind in captions:
        (data / (clip_id + '.' + kind)).write_text('1\n00:00:00,000 --> 00:00:01,000\nhi\n', encoding='utf-8')
    (data / (clip_id + '.vtt')).write_text('WEBVTT\n', encoding='utf-8')
    (data / (clip_id + '.cover.jpg')).write_bytes(b'jpeg')
    record = {
        'source': 'srcsource00000000000000000001',
        'settings': {'title': title, 'viral_score': 87, 'hook': 'hook'},
        'result': {'status': 'done', 'file': clip_id,
                   'meta': {'w': 1080, 'h': 1920, 'duration': 42.5},
                   'srt': '/text/%s/srt' % clip_id if 'srt' in captions else None},
    }
    (data / (clip_id + '.json')).write_text(json.dumps(record), encoding='utf-8')
    if mtime is not None:
        os.utime(data / (clip_id + '.json'), (mtime, mtime))
        os.utime(data / (clip_id + '.mp4'), (mtime, mtime))
    return record


class HistoryEndpoints(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        os.environ['NEONCLIPPING_DATA_DIR'] = cls.tmp.name
        os.environ.pop('NEONCLIPPING_LAN', None)   # phone tests below rely on the gate being shut for LAN
        import importlib
        import app as A
        importlib.reload(A)
        cls.A = A
        cls.data = Path(A.DATA)
        assert cls.data == Path(cls.tmp.name).resolve(), cls.data
        from fastapi.testclient import TestClient
        cls.c = TestClient(A.app, client=('127.0.0.1', 50000))

    @classmethod
    def tearDownClass(cls):
        cls.A._history_copy_file = cls._real_copy
        cls.A._history_open_folder = cls._real_open
        os.environ.pop('NEONCLIPPING_DATA_DIR', None)
        os.environ.pop('NEONCLIPPING_LAN', None)
        cls.tmp.cleanup()

    def setUp(self):
        self.calls = []
        type(self)._real_copy = self.A._history_copy_file
        type(self)._real_open = self.A._history_open_folder

        def fake_copy(path):
            self.calls.append(('copy', Path(path)))
            return True

        def fake_open(path):
            self.calls.append(('open', Path(path)))
            return True

        self.A._history_copy_file = fake_copy
        self.A._history_open_folder = fake_open

    def tearDown(self):
        self.A._history_copy_file = type(self)._real_copy
        self.A._history_open_folder = type(self)._real_open

    # -- listing ---------------------------------------------------------
    def test_library_lists_seeded_clips_newest_first_with_caption_flags(self):
        old = 'aa01old000000000000000000000001'
        new = 'bb02new000000000000000000000002'
        seed_clip(self.data, old, 'older clip', mtime=1700000000)
        seed_clip(self.data, new, 'newer clip', mtime=1800000000, captions=('srt',))
        r = self.c.get('/library')
        self.assertEqual(r.status_code, 200)
        rows = [x for x in r.json() if x['id'] in (old, new)]
        self.assertEqual([x['id'] for x in rows], [new, old])
        self.assertEqual(rows[0]['title'], 'newer clip')
        self.assertEqual(rows[0]['score'], 87)
        self.assertEqual(rows[0]['meta']['duration'], 42.5)
        self.assertTrue(rows[0]['srt'])
        self.assertFalse(rows[0]['ass'])          # only .srt was seeded for this one
        self.assertTrue(rows[1]['ass'])

    # -- copy ------------------------------------------------------------
    def test_copy_copies_the_mp4_file_itself(self):
        clip_id = 'cc03copy0000000000000000000003'
        seed_clip(self.data, clip_id)
        r = self.c.post('/history/%s/copy' % clip_id, json={'path': 'C:\\evil\\elsewhere.mp4'})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {'ok': True, 'copied': 'file'})
        self.assertEqual(len(self.calls), 1)
        kind, path = self.calls[0]
        self.assertEqual(kind, 'copy')
        self.assertEqual(path, (self.data / (clip_id + '.mp4')).resolve())   # server-derived, body path ignored
        self.assertEqual(path.suffix, '.mp4')

    def test_copy_falls_back_to_path_text_when_clipboard_unavailable(self):
        clip_id = 'dd04path0000000000000000000004'
        seed_clip(self.data, clip_id)
        self.A._history_copy_file = lambda path: False
        r = self.c.post('/history/%s/copy' % clip_id, json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['copied'], 'path')
        self.assertTrue(r.json()['path'].endswith(clip_id + '.mp4'))

    # -- open folder -----------------------------------------------------
    def test_open_uses_explorer_select_for_the_mp4(self):
        clip_id = 'ee05open0000000000000000000005'
        seed_clip(self.data, clip_id)
        r = self.c.post('/history/%s/open' % clip_id, json={})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertTrue(r.json()['ok'])
        self.assertEqual(self.calls, [('open', (self.data / (clip_id + '.mp4')).resolve())])

    # -- rename ----------------------------------------------------------
    def test_rename_persists_title_and_drops_stale_cover(self):
        clip_id = 'ff06name0000000000000000000006'
        seed_clip(self.data, clip_id, 'old title')
        r = self.c.post('/history/%s/rename' % clip_id, json={'title': '  a   brand new title  '})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()['title'], 'a brand new title')
        record = json.loads((self.data / (clip_id + '.json')).read_text(encoding='utf-8'))
        self.assertEqual(record['settings']['title'], 'a brand new title')
        self.assertEqual(record['settings']['hook'], 'hook')       # rest of the record intact
        self.assertEqual(record['result']['status'], 'done')
        self.assertFalse((self.data / (clip_id + '.cover.jpg')).exists())
        rows = [x for x in self.c.get('/library').json() if x['id'] == clip_id]
        self.assertEqual(rows[0]['title'], 'a brand new title')

    def test_rename_rejects_empty_and_overlong_titles_without_touching_disk(self):
        clip_id = 'gg07keep0000000000000000000007'
        seed_clip(self.data, clip_id, 'keep me')
        for bad in ('', '   ', 'x' * 121, 42, None):
            r = self.c.post('/history/%s/rename' % clip_id, json={'title': bad})
            self.assertEqual(r.status_code, 400, (bad, r.text))
        record = json.loads((self.data / (clip_id + '.json')).read_text(encoding='utf-8'))
        self.assertEqual(record['settings']['title'], 'keep me')

    # -- delete ----------------------------------------------------------
    def test_delete_removes_only_that_clips_files(self):
        victim = 'hh08gone0000000000000000000008'
        survivor = 'ii09stay0000000000000000000009'
        seed_clip(self.data, victim, 'delete me')
        seed_clip(self.data, survivor, 'keep me')
        source = self.data / 'srcsource00000000000000000001.mp4'   # shared source id from seed_clip
        source.write_bytes(b'source video')
        sentinel = self.data / 'keep.txt'
        sentinel.write_text('do not touch', encoding='utf-8')
        outside = self.data.parent / 'outside-history-test.txt'
        outside.write_text('outside DATA', encoding='utf-8')

        r = self.c.delete('/history/%s' % victim)
        self.assertEqual(r.status_code, 200, r.text)
        for ext in ('.mp4', '.json', '.srt', '.ass', '.vtt', '.cover.jpg'):
            self.assertFalse((self.data / (victim + ext)).exists(), ext)
        for ext in ('.mp4', '.json', '.srt', '.ass'):
            self.assertTrue((self.data / (survivor + ext)).exists(), ext)
        self.assertTrue(source.exists())       # the source video is not this clip's file
        self.assertEqual(sentinel.read_text(encoding='utf-8'), 'do not touch')
        self.assertEqual(outside.read_text(encoding='utf-8'), 'outside DATA')
        ids = [x['id'] for x in self.c.get('/library').json()]
        self.assertNotIn(victim, ids)
        self.assertIn(survivor, ids)
        outside.unlink(missing_ok=True)

    # -- bad ids / missing clips -----------------------------------------
    def test_bad_ids_and_traversal_are_refused(self):
        seed_clip(self.data, 'jj10good0000000000000000000010')
        outside = self.data.parent / 'traversal-sentinel.txt'
        outside.write_text('safe', encoding='utf-8')
        for bad in ('..', 'a.b', 'bad-id', 'bad id', 'x' * 200, 'a%2Fb', '%2e%2e%2fsecret'):
            for make_request in (
                    lambda: self.c.post('/history/%s/copy' % bad, json={}),
                    lambda: self.c.post('/history/%s/open' % bad, json={}),
                    lambda: self.c.post('/history/%s/rename' % bad, json={'title': 'nope'}),
                    lambda: self.c.delete('/history/%s' % bad)):
                r = make_request()
                self.assertIn(r.status_code, (400, 404, 405), (bad, r.status_code))   # 405: '..' is normalised away before routing
            self.assertEqual(outside.read_text(encoding='utf-8'), 'safe')
        self.assertEqual(self.calls, [])       # nothing reached the clipboard / Explorer helpers
        outside.unlink(missing_ok=True)

    def test_missing_clip_is_404_everywhere(self):
        missing = 'kk11missing00000000000000000011'
        self.assertEqual(self.c.post('/history/%s/copy' % missing, json={}).status_code, 404)
        self.assertEqual(self.c.post('/history/%s/open' % missing, json={}).status_code, 404)
        self.assertEqual(self.c.post('/history/%s/rename' % missing, json={'title': 'ghost'}).status_code, 404)
        self.assertEqual(self.c.delete('/history/%s' % missing).status_code, 404)

    # -- phone gate --------------------------------------------------------
    def test_phone_clients_cannot_manage_clips(self):
        from fastapi.testclient import TestClient
        clip_id = 'll12phone0000000000000000000012'
        seed_clip(self.data, clip_id)
        phone = TestClient(self.A.app, client=('192.168.1.50', 40000))
        self.assertEqual(phone.post('/history/%s/copy' % clip_id, json={}).status_code, 403)
        self.assertEqual(phone.post('/history/%s/open' % clip_id, json={}).status_code, 403)
        self.assertEqual(phone.post('/history/%s/rename' % clip_id, json={'title': 'nope'}).status_code, 403)
        self.assertEqual(phone.delete('/history/%s' % clip_id).status_code, 403)
        self.assertTrue((self.data / (clip_id + '.mp4')).exists())

    # -- the page ----------------------------------------------------------
    def test_simple_page_has_history_tab_and_actions(self):
        r = self.c.get('/simple')
        self.assertEqual(r.status_code, 200)
        for needle in ('id="tab-make"', 'id="tab-history"', 'make clips', 'history', 'id="hist-search"',
                       'id="hist-refresh"', "nothing here yet", 'copy file', 'send / show in folder',
                       'rename', 'delete', '/history/', "api('/library')"):
            self.assertIn(needle, r.text)


if __name__ == '__main__':
    unittest.main()
