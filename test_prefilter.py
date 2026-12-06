import unittest

from prefilter import has_conflict_terms, matched_terms


class PrefilterTests(unittest.TestCase):

    def test_conflict_articles_pass(self):
        self.assertTrue(has_conflict_terms(
            "Militants attacked a mining camp in Balochistan and took hostages."))
        self.assertTrue(has_conflict_terms("Eleven coal miners were shot dead."))
        self.assertTrue(has_conflict_terms("پشاور میں فائرنگ سے دو افراد جاں بحق"))

    def test_plain_news_is_dropped(self):
        self.assertFalse(has_conflict_terms(
            "The Sindh government announced cash prizes for students from Thar."))
        self.assertFalse(has_conflict_terms(
            "PM Shehbaz's Russia visit opens new avenues for cooperation."))
        self.assertFalse(has_conflict_terms(""))
        self.assertFalse(has_conflict_terms(None))

    def test_whole_words_only(self):
        # "ied" inside another word must not count
        self.assertFalse(has_conflict_terms("She studied and tried again."))

    def test_terms_are_reported(self):
        self.assertIn("attacked", matched_terms("Gunmen attacked a bus."))


if __name__ == "__main__":
    unittest.main()
