import unittest

from monitor import extract_codes
from app import app


class ExtractCodesTest(unittest.TestCase):
    def test_finds_redeem_code(self):
        text = "Use promo code: GAPPLE2026 to claim the reward."
        self.assertEqual(extract_codes(text), ["GAPPLE2026"])

    def test_ignores_unrelated_words(self):
        text = "Today we tame every animal and build a castle."
        self.assertEqual(extract_codes(text), [])


class AppTest(unittest.TestCase):
    def test_index_loads(self):
        with app.test_client() as client:
            response = client.get("/")
            self.assertEqual(response.status_code, 200)
            self.assertIn(b"Taming.io Code Watch", response.data)

    def test_api_returns_video_object(self):
        with app.test_client() as client:
            response = client.get("/api/videos")
            self.assertEqual(response.status_code, 200)
            self.assertIn("videos", response.get_json())


if __name__ == "__main__":
    unittest.main()
