import html
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path


STATE_PATH = Path(".state/seen.json")
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", str(5 * 365 * 24)))
OFFICIAL_SITE_URL = os.getenv("OFFICIAL_SITE_URL", "https://taming.io/")
MAX_SITE_PAGES = 25
MAX_CHANNEL_VIDEOS = int(os.getenv("MAX_CHANNEL_VIDEOS", "100"))
MAX_SEARCH_RESULTS = int(os.getenv("MAX_SEARCH_RESULTS", "20"))
YOUTUBE_SEARCH_QUERIES = (
    "Taming.io promo code",
    "Taming.io redeem code",
)
MAX_RESPONSE_BYTES = 2_000_000
HTTP_ATTEMPTS = 3
USER_AGENT = "tamingio-code-monitor/1.0"
VIDEO_SCAN_VERSION = 2

CODE_PATTERNS = (
    re.compile(
        r"(?i)\b(?:promo(?:tion)?|redeem|gift)\s+code\s*[:=\-]?\s*([A-Za-z0-9][A-Za-z0-9_-]{3,31})"
    ),
    re.compile(r"(?i)\bcode\s*[:=\-]\s*([A-Za-z0-9][A-Za-z0-9_-]{3,31})"),
)
CHANNEL_ID_PATTERN = re.compile(r"/channel/(UC[A-Za-z0-9_-]{20,})")
VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")


class PageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text = []
        self.links = []
        self.title = []
        self.in_title = False
        self.hidden_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {"script", "style", "noscript"}:
            self.hidden_depth += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"} and self.hidden_depth:
            self.hidden_depth -= 1
        elif tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.hidden_depth:
            return
        value = data.strip()
        if value:
            self.text.append(value)
            if self.in_title:
                self.title.append(value)


def channel_ids():
    ids = os.getenv("YOUTUBE_CHANNEL_IDS", "")
    return [item.strip() for item in ids.split(",") if item.strip()]


def load_seen():
    if not STATE_PATH.exists():
        return {}
    with STATE_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def save_seen(seen):
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with STATE_PATH.open("w", encoding="utf-8") as handle:
        json.dump(seen, handle, indent=2, sort_keys=True)
        handle.write("\n")


def fetch_url(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(HTTP_ATTEMPTS):
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.read(MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as error:
            if error.code not in {429, 500, 502, 503, 504} or attempt == HTTP_ATTEMPTS - 1:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == HTTP_ATTEMPTS - 1:
                raise
        time.sleep(0.5 * (2**attempt))
    raise RuntimeError(f"Could not retrieve {url}")


def allowed_official_url(url, base_url):
    parsed = urllib.parse.urlparse(urllib.parse.urljoin(base_url, url))
    return (
        parsed.scheme in {"http", "https"}
        and parsed.hostname in {"taming.io", "www.taming.io"}
    )


def discover_site_pages():
    root_url = OFFICIAL_SITE_URL
    root_html = fetch_url(root_url)
    queued_pages = [(root_url, root_html)]
    sitemap_url = urllib.parse.urljoin(root_url, "/sitemap.xml")
    try:
        sitemap = ET.fromstring(fetch_url(sitemap_url))
        for loc in sitemap.iter():
            if loc.tag.rsplit("}", 1)[-1] != "loc" or not loc.text:
                continue
            page_url = loc.text.strip()
            if allowed_official_url(page_url, root_url) and page_url not in {
                existing_url for existing_url, _ in queued_pages
            }:
                queued_pages.append((page_url, None))
            if len(queued_pages) >= MAX_SITE_PAGES:
                break
    except urllib.error.HTTPError as error:
        if error.code != 404:
            print(f"Could not read official-site sitemap: {error}", file=sys.stderr)
    except (urllib.error.URLError, ET.ParseError, TimeoutError) as error:
        print(f"Could not read official-site sitemap: {error}", file=sys.stderr)

    parsed_pages = []
    queued_urls = {url for url, _ in queued_pages}
    while queued_pages and len(parsed_pages) < MAX_SITE_PAGES:
        url, content = queued_pages.pop(0)
        try:
            if content is None:
                content = fetch_url(url)
            if len(content) > MAX_RESPONSE_BYTES:
                print(f"Skipping oversized official page: {url}", file=sys.stderr)
                continue
            parser = PageParser()
            parser.feed(content.decode("utf-8", errors="replace"))
            parsed_pages.append((url, parser))
            for link in parser.links:
                page_url = urllib.parse.urljoin(root_url, link)
                if not allowed_official_url(page_url, root_url):
                    continue
                parsed = urllib.parse.urlparse(page_url)
                page_url = urllib.parse.urlunparse(
                    (parsed.scheme, parsed.netloc, parsed.path, "", "", "")
                )
                if page_url in queued_urls:
                    continue
                queued_urls.add(page_url)
                if len(queued_urls) >= MAX_SITE_PAGES:
                    break
                queued_pages.append((page_url, None))
        except (urllib.error.URLError, TimeoutError, ValueError) as error:
            print(f"Could not read official page {url}: {error}", file=sys.stderr)
    return parsed_pages


def discover_channel_ids(pages):
    found = set(channel_ids())
    for _, page in pages:
        for link in page.links:
            absolute = urllib.parse.urljoin(OFFICIAL_SITE_URL, link)
            if urllib.parse.urlparse(absolute).hostname not in {
                "youtube.com",
                "www.youtube.com",
                "m.youtube.com",
            }:
                continue
            match = CHANNEL_ID_PATTERN.search(urllib.parse.urlparse(absolute).path)
            if match:
                found.add(match.group(1))
    return sorted(found)


def discover_channel_urls(pages):
    found = set()
    for _, page in pages:
        for link in page.links:
            absolute = urllib.parse.urljoin(OFFICIAL_SITE_URL, link)
            parsed = urllib.parse.urlparse(absolute)
            if parsed.hostname not in {
                "youtube.com",
                "www.youtube.com",
                "m.youtube.com",
            }:
                continue
            if re.match(r"/@[A-Za-z0-9._-]+", parsed.path):
                found.add(absolute)
    return sorted(found)


def fetch_recent_videos(channel_id, cutoff):
    url = "https://www.youtube.com/feeds/videos.xml?" + urllib.parse.urlencode(
        {"channel_id": channel_id}
    )
    root = ET.fromstring(fetch_url(url))
    namespace = {
        "a": "http://www.w3.org/2005/Atom",
        "yt": "http://www.youtube.com/xml/schemas/2015",
    }
    videos = []
    for entry in root.findall("a:entry", namespace):
        published_text = entry.findtext("a:published", namespaces=namespace)
        if not published_text:
            continue
        published = datetime.fromisoformat(published_text.replace("Z", "+00:00"))
        if published < cutoff:
            continue
        title = entry.findtext("a:title", "", namespace)
        video_id = entry.findtext("yt:videoId", "", namespace)
        if not VIDEO_ID_PATTERN.fullmatch(video_id):
            continue
        videos.append(
            {
                "id": video_id,
                "title": title,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "published": published_text,
                "source_type": "youtube",
            }
        )
    return videos


def fetch_recent_channel_videos(channel_url, cutoff):
    result = subprocess.run(
        [
            "yt-dlp",
            "--flat-playlist",
            "--dump-single-json",
            "--playlist-end",
            str(MAX_CHANNEL_VIDEOS),
            channel_url,
        ],
        capture_output=True,
        text=True,
        timeout=90,
        check=True,
    )
    payload = json.loads(result.stdout)
    videos = []
    for entry in payload.get("entries") or []:
        video_id = entry.get("id")
        if not video_id or not VIDEO_ID_PATTERN.fullmatch(video_id):
            continue
        timestamp = entry.get("release_timestamp") or entry.get("timestamp")
        if timestamp:
            published = datetime.fromtimestamp(timestamp, timezone.utc)
            if published < cutoff:
                continue
            published_text = published.isoformat()
        else:
            published_text = entry.get("upload_date", "")
        videos.append(
            {
                "id": video_id,
                "title": entry.get("title") or video_id,
                "description": entry.get("description") or "",
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "published": published_text,
                "source_type": "youtube",
            }
        )
    return videos


def search_youtube_videos(query):
    result = subprocess.run(
        [
            "yt-dlp",
            "--flat-playlist",
            "--dump-single-json",
            "--playlist-end",
            str(MAX_SEARCH_RESULTS),
            f"ytsearch{MAX_SEARCH_RESULTS}:{query}",
        ],
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if result.returncode != 0:
        detail = result.stderr.strip().splitlines()
        raise RuntimeError(
            detail[-1] if detail else f"yt-dlp exited with status {result.returncode}"
        )
    payload = json.loads(result.stdout)
    videos = []
    for entry in payload.get("entries") or []:
        video_id = entry.get("id")
        if not video_id or not VIDEO_ID_PATTERN.fullmatch(video_id):
            continue
        videos.append(
            {
                "id": video_id,
                "title": entry.get("title") or video_id,
                "description": entry.get("description") or "",
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "published": entry.get("upload_date", ""),
                "source_type": "youtube_search",
            }
        )
    return videos


def parse_vtt(content):
    lines = []
    for line in content.splitlines():
        line = line.strip()
        if (
            not line
            or line == "WEBVTT"
            or line.startswith("NOTE")
            or "-->" in line
            or re.fullmatch(r"\d+", line)
        ):
            continue
        line = html.unescape(re.sub(r"<[^>]+>", "", line))
        if line and (not lines or line != lines[-1]):
            lines.append(line)
    return "\n".join(lines)


def fetch_video_text(video_url):
    result = subprocess.run(
        ["yt-dlp", "--dump-single-json", "--skip-download", video_url],
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    payload = json.loads(result.stdout)
    parts = [
        part
        for part in (payload.get("title", ""), payload.get("description", ""))
        if part
    ]

    with tempfile.TemporaryDirectory(prefix="tamingio-captions-") as temp_dir:
        output_template = str(Path(temp_dir) / "%(id)s.%(language)s.%(ext)s")
        captions = subprocess.run(
            [
                "yt-dlp",
                "--skip-download",
                "--write-subs",
                "--write-auto-subs",
                "--sub-langs",
                "en,en.*",
                "--sub-format",
                "vtt",
                "--output",
                output_template,
                video_url,
            ],
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if captions.returncode != 0:
            detail = captions.stderr.strip().splitlines()
            print(
                f"Could not retrieve captions for {video_url}: "
                f"{detail[-1] if detail else 'yt-dlp exited with an error'}",
                file=sys.stderr,
            )
        for caption_file in Path(temp_dir).glob("*.vtt"):
            try:
                parts.append(parse_vtt(caption_file.read_text(encoding="utf-8")))
            except OSError as error:
                print(f"Could not read caption file {caption_file.name}: {error}", file=sys.stderr)
    return "\n".join(parts)


def extract_codes(text):
    found = set()
    for pattern in CODE_PATTERNS:
        for match in pattern.finditer(text):
            code = match.group(1).strip(".,;:)]")
            if len(code) >= 4:
                found.add(code)
    return sorted(found)


def create_issue(item, codes):
    code_list = ", ".join(f"`{code}`" for code in codes)
    source_labels = {
        "site": "official Taming.io site",
        "youtube": "YouTube channel linked from the Taming.io site",
        "youtube_search": "unofficial or unverified YouTube search result",
    }
    source_label = source_labels[item["source_type"]]
    body = (
        f"The monitor found a possible Taming.io promotion code in the {source_label}.\n\n"
        f"- Source: {item['url']}\n"
        f"- Candidate codes: {code_list}\n\n"
        "This is an unverified candidate, not confirmation that the code is valid. "
        "Check it in the game before relying on it."
    )
    if not os.getenv("GH_TOKEN"):
        print(
            f"Candidate from {item['url']}: {','.join(codes)}",
            file=sys.stderr,
        )
        return
    subprocess.run(
        ["gh", "issue", "create", "--title", f"Possible Taming.io promo code: {item['title']}", "--body", body],
        check=True,
        timeout=30,
    )


def record_item(seen, key, item, codes):
    previous_codes = set(seen.get(key, {}).get("candidates", []))
    fresh_codes = sorted(set(codes) - previous_codes)
    seen[key] = {
        "title": item["title"],
        "url": item["url"],
        "published": item.get("published", datetime.now(timezone.utc).isoformat()),
        "source_type": item["source_type"],
        "candidates": sorted(set(codes)),
        "video_scan_version": (
            VIDEO_SCAN_VERSION if item["source_type"].startswith("youtube") else None
        ),
    }
    if fresh_codes:
        create_issue(item, fresh_codes)


def scan_videos(seen, videos):
    errors = 0
    for video in videos:
        key = f"youtube:{video['id']}"
        already_scanned = (
            seen.get(key, {}).get("video_scan_version", 0) >= VIDEO_SCAN_VERSION
        )
        if already_scanned or video["id"] in seen:
            continue
        try:
            text = "\n".join(
                part
                for part in (video.get("title", ""), video.get("description", ""))
                if part
            )
            try:
                text += "\n" + fetch_video_text(video["url"])
            except (
                FileNotFoundError,
                subprocess.SubprocessError,
                json.JSONDecodeError,
                RuntimeError,
            ) as error:
                print(
                    f"Could not read full details for {video['url']}; "
                    f"checking search metadata only: {error}",
                    file=sys.stderr,
                )
                if not extract_codes(text):
                    errors += 1
                    continue
        except (TypeError, ValueError) as error:
            print(f"Could not inspect video metadata for {video['url']}: {error}", file=sys.stderr)
            errors += 1
            continue
        record_item(seen, key, video, extract_codes(text))
    return errors


def main():
    seen = load_seen()
    errors = 0

    try:
        pages = discover_site_pages()
    except (urllib.error.URLError, TimeoutError, ValueError) as error:
        print(f"Could not read official Taming.io site: {error}", file=sys.stderr)
        pages = []
        errors += 1

    for url, page in pages:
        codes = extract_codes(" ".join(page.text))
        item = {
            "title": " ".join(page.title) or url,
            "url": url,
            "source_type": "site",
        }
        record_item(seen, f"site:{url}", item, codes)

    ids = discover_channel_ids(pages)
    channel_urls = discover_channel_urls(pages)
    print(f"Checking {len(pages)} public pages on taming.io.")
    if not ids and not channel_urls:
        print(
            "No official YouTube channel was linked from taming.io. "
            "Set YOUTUBE_CHANNEL_IDS in repository Actions variables to enable YouTube checks.",
            file=sys.stderr,
        )

    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    for channel_id in ids:
        try:
            videos = fetch_recent_videos(channel_id, cutoff)
            print(f"Channel feed {channel_id}: {len(videos)} recent videos.")
        except (urllib.error.URLError, ET.ParseError, TimeoutError, ValueError) as error:
            print(f"Could not read YouTube channel {channel_id}: {error}", file=sys.stderr)
            errors += 1
            continue
        errors += scan_videos(seen, videos)

    for channel_url in channel_urls:
        try:
            videos = fetch_recent_channel_videos(channel_url, cutoff)
            print(f"Linked YouTube channel {channel_url}: {len(videos)} recent videos.")
        except (FileNotFoundError, subprocess.SubprocessError, json.JSONDecodeError) as error:
            print(f"Could not read YouTube channel {channel_url}: {error}", file=sys.stderr)
            errors += 1
            continue
        errors += scan_videos(seen, videos)

    for query in YOUTUBE_SEARCH_QUERIES:
        try:
            videos = search_youtube_videos(query)
            print(f"YouTube search {query!r}: {len(videos)} results.")
        except (
            FileNotFoundError,
            subprocess.SubprocessError,
            json.JSONDecodeError,
            RuntimeError,
        ) as error:
            print(f"Could not search YouTube for {query!r}: {error}", file=sys.stderr)
            errors += 1
            continue
        errors += scan_videos(seen, videos)

    save_seen(seen)
    return 1 if errors and not pages else 0


if __name__ == "__main__":
    raise SystemExit(main())
