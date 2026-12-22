from io import BytesIO
import unittest
import subprocess
from subprocess import CompletedProcess
from urllib.error import HTTPError
from unittest.mock import patch
from datetime import datetime, timezone

from monitor import (
    PageParser,
    allowed_official_url,
    discover_channel_ids,
    discover_channel_urls,
    discover_site_pages,
    extract_codes,
    fetch_url,
    fetch_recent_channel_videos,
    fetch_recent_videos,
    parse_vtt,
    search_youtube_videos,
    scan_videos,
)
from app import app


class ExtractCodesTest(unittest.TestCase):
    def test_finds_redeem_code(self):
        text = "Use promo code: GAPPLE2026 to claim the reward."
        self.assertEqual(extract_codes(text), ["GAPPLE2026"])

    def test_ignores_unrelated_words(self):
        text = "Today we tame every animal and build a castle."
        self.assertEqual(extract_codes(text), [])

    def test_reads_site_text_but_skips_scripts(self):
        page = PageParser()
        page.feed(
            "<title>Promo</title><p>Redeem code: SITE2026</p>"
            "<script>Promo code: FAKE2026</script>"
        )
        self.assertEqual(extract_codes(" ".join(page.text)), ["SITE2026"])

    def test_extracts_codes_from_video_captions(self):
        captions = """WEBVTT

00:00:01.000 --> 00:00:03.000
Use promo code: PETS2026

00:00:03.000 --> 00:00:04.000
Use promo code: PETS2026
"""
        self.assertEqual(
            extract_codes(parse_vtt(captions)),
            ["PETS2026"],
        )

    def test_only_accepts_tamingio_site_pages(self):
        self.assertTrue(allowed_official_url("/news", "https://taming.io/"))
        self.assertFalse(allowed_official_url("https://fake-taming.io/news", "https://taming.io/"))

    def test_discovers_youtube_channels_linked_by_official_site(self):
        page = PageParser()
        page.feed(
            '<a href="https://www.youtube.com/channel/UC1234567890123456789012">channel</a>'
            '<a href="https://youtube.com/@TamingOfficial">videos</a>'
            '<a href="https://youtube.com/@fake">other</a>'
        )
        pages = [("https://taming.io/", page)]
        with patch("monitor.channel_ids", return_value=[]):
            self.assertEqual(
                discover_channel_ids(pages),
                ["UC1234567890123456789012"],
            )
        self.assertEqual(
            discover_channel_urls(pages),
            ["https://youtube.com/@TamingOfficial", "https://youtube.com/@fake"],
        )

    def test_reads_video_id_not_channel_id_from_youtube_feed(self):
        feed = b"""<?xml version="1.0"?>
        <feed xmlns="http://www.w3.org/2005/Atom"
              xmlns:yt="http://www.youtube.com/xml/schemas/2015">
          <entry>
            <id>yt:channel:UC1234567890123456789012</id>
            <yt:videoId>abcdefghijk</yt:videoId>
            <title>Promo code announced</title>
            <published>2026-12-21T17:00:00+00:00</published>
          </entry>
        </feed>"""
        cutoff = datetime(2026, 12, 21, 16, tzinfo=timezone.utc)
        with patch("monitor.fetch_url", return_value=feed):
            videos = fetch_recent_videos("UC1234567890123456789012", cutoff)
        self.assertEqual(videos[0]["id"], "abcdefghijk")
        self.assertEqual(videos[0]["url"], "https://www.youtube.com/watch?v=abcdefghijk")

    def test_reads_same_site_links_when_sitemap_is_missing(self):
        root = b'<a href="/news">News</a><a href="https://example.com">External</a>'
        page = b"<title>News</title><p>Promo code: NEWS2026</p>"
        missing_sitemap = HTTPError(
            "https://taming.io/sitemap.xml", 404, "Not found", None, None
        )
        with patch(
            "monitor.fetch_url",
            side_effect=[root, missing_sitemap, page],
        ):
            pages = discover_site_pages()
        self.assertEqual(
            [url for url, _ in pages],
            ["https://taming.io/", "https://taming.io/news"],
        )

    def test_retries_temporary_http_errors(self):
        temporary_error = HTTPError(
            "https://taming.io/", 503, "Unavailable", None, None
        )
        with patch(
            "monitor.urllib.request.urlopen",
            side_effect=[temporary_error, BytesIO(b"ok")],
        ), patch("monitor.time.sleep"):
            self.assertEqual(fetch_url("https://taming.io/"), b"ok")

    def test_ignores_channel_ids_as_video_ids(self):
        result = CompletedProcess(
            args=[],
            returncode=0,
            stdout=(
                '{"entries":['
                '{"id":"UC1234567890123456789012","title":"Channel"},'
                '{"id":"abcdefghijk","title":"Video"}]}'
            ),
            stderr="",
        )
        with patch("monitor.subprocess.run", return_value=result):
            videos = fetch_recent_channel_videos(
                "https://youtube.com/@TamingOfficial",
                datetime(2026, 12, 21, 16, tzinfo=timezone.utc),
            )
        self.assertEqual([video["id"] for video in videos], ["abcdefghijk"])

    def test_youtube_search_marks_results_unverified(self):
        result = CompletedProcess(
            args=[],
            returncode=0,
            stdout='{"entries":[{"id":"abcdefghijk","title":"Taming.io codes"}]}',
            stderr="",
        )
        with patch("monitor.subprocess.run", return_value=result) as run:
            videos = search_youtube_videos("Taming.io promo code")
        self.assertIn(
            f"ytsearch20:Taming.io promo code",
            run.call_args.args[0],
        )
        self.assertEqual(videos[0]["source_type"], "youtube_search")
        self.assertEqual(videos[0]["url"], "https://www.youtube.com/watch?v=abcdefghijk")

    def test_scans_search_metadata_when_video_details_are_blocked(self):
        video = {
            "id": "abcdefghijk",
            "title": "Taming.io promo code: PETS2026",
            "description": "",
            "url": "https://www.youtube.com/watch?v=abcdefghijk",
            "source_type": "youtube_search",
        }
        with patch(
            "monitor.fetch_video_text",
            side_effect=subprocess.CalledProcessError(1, "yt-dlp"),
        ), patch("monitor.record_item") as record:
            errors = scan_videos({}, [video])
        self.assertEqual(errors, 0)
        self.assertEqual(record.call_args.args[3], ["PETS2026"])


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

    def test_search_results_are_labeled_unverified(self):
        video = {
            "title": "Taming.io Codes",
            "url": "https://www.youtube.com/watch?v=abcdefghijk",
            "published": "2026-12-22",
            "source_type": "youtube_search",
            "candidates": ["PETS2026"],
        }
        with patch("app.load_seen", return_value={"youtube:abcdefghijk": video}):
            response = app.test_client().get("/")
        self.assertIn(b"YouTube search", response.data)
        self.assertIn(b"unverified", response.data)


if __name__ == "__main__":
    unittest.main()
