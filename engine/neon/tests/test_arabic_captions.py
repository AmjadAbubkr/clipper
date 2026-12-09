import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import captions
import subtitles


def words(text, step=.45):
    return [{'start': .3 + i * step, 'end': .7 + i * step, 'text': w} for i, w in enumerate(text.split())]


class ArabicGrouping(unittest.TestCase):
    def test_tashkeel_adds_no_visible_width(self):
        self.assertEqual(captions._visible_len('كَلَّا'), 3)
        self.assertEqual(captions._visible_len('إِنَّهُمْ'), 4)
        self.assertEqual(captions._visible_len('plain'), 5)

    def test_every_word_exactly_once_in_order(self):
        text = 'الخوف والرجاء والمحبة أركان السير إلى الله تعالى'
        for mc in (12, 17, 24, 40):
            got = [w['text'] for g in captions.group_words(words(text), max_chars=mc) for w in g]
            self.assertEqual(got, text.split(), mc)

    def test_rtl_detection(self):
        self.assertTrue(captions._is_rtl(words('الخوف والرجاء')))
        self.assertTrue(captions._is_rtl(words('שלום עולם')))
        self.assertFalse(captions._is_rtl(words('hello world')))
        self.assertFalse(captions._is_rtl([]))


class ArabicCleanRendering(unittest.TestCase):
    def render(self, style='karaoke', anim='highlight', text='كَلَّا إِنَّهُمْ عَن رَّبِّهِمْ يَوْمَئِذٍ لَّمَحْجُوبُونَ الخوف والرجاء', appearance=None):
        import tempfile
        W = words(text)
        with tempfile.TemporaryDirectory() as d:
            captions.write(W, style, Path(d), 'x', '', 1450, 300, 1080, 1920, anim, appearance)
            return (Path(d) / 'x.ass').read_text(encoding='utf-8')

    def test_arabic_forces_one_clean_full_line_per_group(self):
        text = self.render()
        events = [l for l in text.split('\n') if l.startswith('Dialogue: 1')]
        self.assertTrue(events)
        self.assertLess(len(events), 12)                      # one event per group, not per word
        self.assertNotIn('\\t(0,110', text)                   # no pop-in transform spans
        self.assertNotIn('&H0000E5FF&', text)                 # no karaoke active colour
        self.assertIn('Amiri Quran', text)                    # vocalised text: Amiri Quran
        self.assertIn('\\fs140', text)                        # Amiri glyphs need a large nominal size

    def test_plain_arabic_defaults_to_readable_tahoma(self):
        text = self.render(text='الخوف والرجاء والمحبة أركان السير إلى الله تعالى')
        self.assertIn('Tahoma', text)
        self.assertIn('\\fs92', text)
        self.assertNotIn('\\t(0,110', text)

    def test_arabic_respects_explicit_font_and_size(self):
        text = self.render(style='hormozi', anim='pop_in', appearance={'caption_font': 'Tahoma', 'caption_size': 64})
        self.assertIn('Tahoma', text)
        self.assertIn('\\fs64', text)
        self.assertNotIn('\\t(0,110', text)

    def test_english_highlight_behaviour_unchanged(self):
        import tempfile
        W = words('this is a caption test oh my god')
        with tempfile.TemporaryDirectory() as d:
            captions.write(W, 'karaoke', Path(d), 'x', '', 1450, 300, 1080, 1920, 'highlight')
            text = (Path(d) / 'x.ass').read_text(encoding='utf-8')
        events = [l for l in text.split('\n') if l.startswith('Dialogue: 1')]
        self.assertEqual(len(events), 8)


class RollingSrtImport(unittest.TestCase):
    SRT = (
        '1\n00:00:00,000 --> 00:00:02,000\n'
        'الخوف والرجاء\n\n'
        '2\n00:00:02,000 --> 00:00:04,000\n'
        'الخوف والرجاء والمحبة\n\n'
        '3\n00:00:04,000 --> 00:00:06,000\n'
        'والمحبة أركان السير\n'
    )

    def test_rolling_repeats_are_dropped(self):
        got = subtitles.words_from(self.SRT, 0.0, 6.0)
        self.assertEqual([w['text'] for w in got], ['الخوف', 'والرجاء', 'والمحبة', 'أركان', 'السير'])

    def test_new_words_are_timed_in_the_tail_of_their_cue(self):
        got = subtitles.words_from(self.SRT, 0.0, 6.0)
        self.assertGreaterEqual(got[2]['start'], 2.0)   # والمحبة arrives with cue 2
        self.assertGreaterEqual(got[3]['start'], 4.0)   # أركان arrives with cue 3

    def test_plain_srt_without_repeats_is_unchanged(self):
        text = ('1\n00:00:00,000 --> 00:00:02,000\nhello world\n\n'
                '2\n00:00:02,000 --> 00:00:04,000\nthis is fine\n')
        got = subtitles.words_from(text, 0.0, 4.0)
        self.assertEqual([w['text'] for w in got], ['hello', 'world', 'this', 'is', 'fine'])


if __name__ == '__main__':
    unittest.main()
