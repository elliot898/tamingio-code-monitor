import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path


STATE_PATH = Path(".state/seen.json")
LOOKBACK_HOURS = int(os.getenv("LOOKBACK_HOURS", "26"))

CODE_PATTERNS = (
    re.compile(
        r"(?i)\b(?:promo(?:tion)?(?:\s+code)?|redeem(?:\s+code)?|gift(?:\s+code)?|code)\s*[:=\-]?\s*([A-Za-z0-9][A-Za-z0-9_-]{3,31})"
    ),
)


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


def fetch_recent_videos(channel_id, cutoff):
    url = "https://www.youtube.com/feeds/videos.xml?" + urllib.parse.urlencode(
        {"channel_id": channel_id}
    )
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "tamingio-code-monitor/1.0"},
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        root = ET.fromstring(response.read())

    namespace = {"a": "http://www.w3.org/2005/Atom"}
    videos = []
    for entry in root.findall("a:entry", namespace):
        published_text = entry.findtext("a:published", namespaces=namespace)
        if not published_text:
            continue
        published = datetime.fromisoformat(published_text.replace("Z", "+00:00"))
        if published < cutoff:
            continue
        title = entry.findtext("a:title", "", namespace)
        video_id = entry.findtext("a:id", "", namespace).rsplit("/", 1)[-1]
        videos.append(
            {
                "id": video_id,
                "title": title,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "published": published_text,
            }
        )
    return videos


def fetch_video_description(video_url):
    try:
        result = subprocess.run(
            ["yt-dlp", "--dump-single-json", "--skip-download", video_url],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        )
        payload = json.loads(result.stdout)
        return "\n".join(
            part for part in (payload.get("title", ""), payload.get("description", "")) if part
        )
    except (FileNotFoundError, subprocess.SubprocessError, json.JSONDecodeError):
        return ""


def extract_codes(text):
    found = set()
    for pattern in CODE_PATTERNS:
        for match in pattern.finditer(text):
            code = match.group(1).strip(".,;:)]")
            if len(code) >= 4:
                found.add(code)
    return sorted(found)


def create_issue(video, codes):
    if not os.getenv("GH_TOKEN"):
        print(
            f"Candidate: {video['title']} {video['url']} codes={','.join(codes)}",
            file=sys.stderr,
        )
        return

    code_list = ", ".join(f"`{code}`" for code in codes)
    body = (
        "The official-source monitor found a possible Taming.io promotion code.\n\n"
        f"- Video: {video['url']}\n"
        "- Published: " + video["published"] + "\n"
        f"- Candidate codes: {code_list}\n\n"
        "Verify this code in the Taming.io game before using it. "
        "Do not treat this issue as proof that the code is valid."
    )
    subprocess.run(
        [
            "gh",
            "issue",
            "create",
            "--title",
            f"Possible Taming.io promo code: {video['title']}",
            "--body",
            body,
        ],
        check=False,
        timeout=30,
    )


def main():
    ids = channel_ids()
    if not ids:
        print(
            "Set YOUTUBE_CHANNEL_IDS to a comma-separated list of official channel IDs.",
            file=sys.stderr,
        )
        return 2

    cutoff = datetime.now(timezone.utc) - timedelta(hours=LOOKBACK_HOURS)
    seen = load_seen()
    changed = False

    for channel_id in ids:
        try:
            videos = fetch_recent_videos(channel_id, cutoff)
        except Exception as error:
            print(f"Could not read channel {channel_id}: {error}", file=sys.stderr)
            continue

        for video in videos:
            if video["id"] in seen:
                continue
            description = fetch_video_description(video["url"])
            if not description:
                continue
            codes = extract_codes(description)
            seen[video["id"]] = {
                "title": video["title"],
                "url": video["url"],
                "published": video["published"],
                "candidates": codes,
            }
            changed = True
            if codes:
                create_issue(video, codes)

    save_seen(seen)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
