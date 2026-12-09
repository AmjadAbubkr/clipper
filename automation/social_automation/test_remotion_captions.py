import tempfile
import unittest
from pathlib import Path

from tools.social_automation.remotion_captions import (captions_from_review_srt, captions_from_srt,
                                                       captions_from_word_timestamps)


class CaptionConversionTests(unittest.TestCase):
    def test_word_timestamps_are_preserved(self):
        captions = captions_from_word_timestamps([
            {"text": "مرحبا", "startMs": 90, "endMs": 350, "confidence": 0.9},
            {"text": " بكم", "startMs": 351, "endMs": 900, "confidence": 0.8},
        ])
        self.assertEqual(captions[0]["text"], "مرحبا")
        self.assertEqual(captions[1]["text"], " بكم")
        self.assertEqual((captions[1]["startMs"], captions[1]["endMs"]), (351, 900))

    def test_review_text_keeps_timing_when_word_count_matches(self):
        with tempfile.TemporaryDirectory() as directory:
            srt = Path(directory) / "review.srt"
            srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nمرحبا بكم\n", encoding="utf-8")
            captions = captions_from_review_srt(srt, 2000, [
                {"text": "مرحبا", "startMs": 100, "endMs": 500},
                {"text": "بكم", "startMs": 700, "endMs": 1200},
            ])
        self.assertEqual((captions[0]["startMs"], captions[0]["endMs"]), (100, 500))
        self.assertEqual((captions[1]["startMs"], captions[1]["endMs"]), (700, 1200))

    def test_added_words_are_evenly_timed_over_the_review_cue(self):
        with tempfile.TemporaryDirectory() as directory:
            srt = Path(directory) / "review.srt"
            srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nواحد اثنان ثلاثة\n", encoding="utf-8")
            captions = captions_from_review_srt(srt, 2000, [
                {"text": "واحد", "startMs": 0, "endMs": 700},
                {"text": "اثنان", "startMs": 700, "endMs": 2000},
            ])
        self.assertEqual([item["startMs"] for item in captions], [0, 667, 1333])
        self.assertEqual(captions[-1]["endMs"], 2000)

    def test_converts_words_with_spaces_and_distributed_timing(self):
        with tempfile.TemporaryDirectory() as directory:
            srt = Path(directory) / "review.srt"
            srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nمرحبا بكم في هذا الدرس\n", encoding="utf-8")
            captions = captions_from_srt(srt, 0, 2000, local=True)
        self.assertEqual([item["text"] for item in captions], ["مرحبا", " بكم", " في", " هذا", " الدرس"])
        self.assertEqual(captions[0]["startMs"], 0)
        self.assertEqual(captions[-1]["endMs"], 2000)
        self.assertEqual(captions[0]["timestampMs"], 200)


if __name__ == "__main__":
    unittest.main()
