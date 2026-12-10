import sys, unittest
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
