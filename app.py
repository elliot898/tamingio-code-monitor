import json
import subprocess
from pathlib import Path

from flask import Flask, jsonify, render_template


STATE_PATH = Path(".state/seen.json")
app = Flask(__name__)


def load_seen():
    if not STATE_PATH.exists():
        return {}
    with STATE_PATH.open("r", encoding="utf-8") as handle:
        return json.load(handle)


@app.get("/")
def index():
    seen = load_seen()
    videos = sorted(seen.values(), key=lambda item: item.get("published", ""), reverse=True)
    return render_template("index.html", videos=videos)


@app.get("/api/videos")
def videos_api():
    seen = load_seen()
    return jsonify(
        {
            "videos": sorted(
                seen.values(),
                key=lambda item: item.get("published", ""),
                reverse=True,
            )
        }
    )


@app.post("/api/refresh")
def refresh():
    try:
        result = subprocess.run(
            ["python", "monitor.py"],
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return jsonify({"ok": False, "error": "Refresh timed out."}), 504

    if result.returncode != 0:
        return jsonify(
            {"ok": False, "error": result.stderr.strip() or "Monitor could not run."}
        ), 400
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
