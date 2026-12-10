import os
import sys
import time
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import app as neon_app
from fastapi.testclient import TestClient


class SimplePage(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(neon_app.app, client=("127.0.0.1", 50000))

    def test_simple_page_serves_the_one_card_ui(self):
        r = self.c.get("/simple")
        self.assertEqual(r.status_code, 200)
        for needle in ('id="url"', 'id="cap-on"', 'id="cap-off"', 'id="style"', 'id="lang"', "cook my clips", "displayStage",
                       'id="tab-make"', 'id="tab-history"', 'id="hist-search"', "nothing here yet", "/library"):
            self.assertIn(needle, r.text)

    def test_simple_page_offers_the_arabic_safe_clean_style_first(self):
        r = self.c.get("/simple")
        self.assertIn('<option value="clean" selected>', r.text)
        self.assertIn('<option value="ar" selected>', r.text)

    def test_footer_views_do_not_navigate_the_app_window(self):
        # Plain same-window anchors stranded the Tauri window on /m and /
        # mid-job; they must go through the engine opener instead.
        r = self.c.get("/simple")
        self.assertIn('data-open-view="/m"', r.text)
        self.assertIn('data-open-view="/"', r.text)
        self.assertIn('target="_blank"', r.text)
        self.assertNotIn('<a href="/m">phone view', r.text)
        self.assertNotIn('<a href="/">advanced studio', r.text)
        self.assertIn('/open', r.text)

    def test_simple_shows_eta_next_to_the_elapsed_timer(self):
        r = self.c.get("/simple")
        self.assertIn('id="eta"', r.text)
        self.assertIn('estimating…', r.text)
        self.assertIn('almost done', r.text)

    def test_simple_warns_to_keep_the_app_open_while_cooking(self):
        r = self.c.get("/simple")
        self.assertIn('id="keephint"', r.text)
        self.assertIn('keep Clipper open while this cooks', r.text)

    def test_simple_resumes_the_last_job_on_load(self):
        r = self.c.get("/simple")
        self.assertIn('/simple/active', r.text)
        self.assertIn('resumeLastJob', r.text)

    def test_advanced_studio_links_back_to_simple(self):
        r = self.c.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertIn('back to Clipper (simple view)', r.text)
        self.assertIn('href="/simple"', r.text)


class OpenView(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(neon_app.app, client=("127.0.0.1", 50000))

    def test_allowlisted_views_open_in_the_system_browser(self):
        with mock.patch.object(neon_app.webbrowser, 'open', return_value=True) as opened:
            for path in ('/', '/m', '/simple'):
                r = self.c.post("/open", json={'path': path})
                self.assertEqual(r.status_code, 200, path)
                self.assertTrue(r.json()['ok'])
                self.assertTrue(r.json()['url'].endswith(path if path != '/' else '/'))
                self.assertTrue(r.json()['url'].startswith('http://127.0.0.1:'), r.json()['url'])
            self.assertEqual(opened.call_count, 3)

    def test_anything_off_the_allowlist_is_rejected_without_opening(self):
        with mock.patch.object(neon_app.webbrowser, 'open', return_value=True) as opened:
            for path in ('https://evil.example/x', '//evil.example', '/library', '/m/extra', 'm', '', '/make'):
                r = self.c.post("/open", json={'path': path})
                self.assertEqual(r.status_code, 400, path)
            opened.assert_not_called()


class SimpleActive(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(neon_app.app, client=("127.0.0.1", 50000))
        self.jobs = []

    def tearDown(self):
        for job in self.jobs:
            neon_app.state.pop(job, None)
            try:
                (neon_app.DATA / (job + '.state.json')).unlink(missing_ok=True)
            except OSError:
                pass

    def fake(self, job, **row):
        row.setdefault('phase', 'render')
        row.setdefault('clips', [])
        row.setdefault('source', {'url': 'https://www.youtube.com/watch?v=x'})
        neon_app.state[job] = row
        self.jobs.append(job)
        return job

    def test_returns_the_running_make_job_with_its_clips(self):
        job = self.fake('a' * 32, status='running', stage='Rendering clips', progress=0.5,
                        clips=[{'file': 'clip1', 'title': 'one'}])
        r = self.c.get("/simple/active")
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual(j['job'], job)
        self.assertEqual(j['status'], 'running')
        self.assertEqual(j['clips'], [{'file': 'clip1', 'title': 'one'}])

    def test_returns_a_recently_finished_job_so_its_clips_can_render(self):
        job = self.fake('b' * 32, status='done', stage='Clips ready', clips=[{'file': 'clip2'}])
        j = self.c.get("/simple/active").json()
        self.assertEqual(j['job'], job)
        self.assertEqual(j['status'], 'done')
        self.assertEqual(j['clips'], [{'file': 'clip2'}])

    def test_stale_finished_job_is_not_replayed(self):
        job = self.fake('c' * 32, status='done', stage='Clips ready', clips=[{'file': 'clip3'}])
        neon_app.DATA.mkdir(parents=True, exist_ok=True)
        p = neon_app.DATA / (job + '.state.json')
        p.write_text('{}', encoding='utf-8')
        old = time.time() - 7200
        os.utime(p, (old, old))
        self.assertEqual(self.c.get("/simple/active").json(), {'job': None})


if __name__ == "__main__":
    unittest.main()
