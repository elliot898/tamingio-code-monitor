import unittest

from monitor import extract_codes


class ExtractCodesTest(unittest.TestCase):
    def test_finds_redeem_code(self):
        text = "Use promo code: GAPPLE2026 to claim the reward."
        self.assertEqual(extract_codes(text), ["GAPPLE2026"])

    def test_ignores_unrelated_words(self):
        text = "Today we tame every animal and build a castle."
        self.assertEqual(extract_codes(text), [])


if __name__ == "__main__":
    unittest.main()
