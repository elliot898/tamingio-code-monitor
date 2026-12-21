# tamingio-code-monitor
Monitors official Taming.io and YouTube channels for publicly announced promo codes.

This agent only checks YouTube channel IDs that you configure. It does not guess codes,
inspect private game traffic, or attempt to bypass Taming.io redemption checks.

## Setup

1. Find the channel ID for the official Taming.io YouTube channel.
2. In GitHub, open **Settings > Secrets and variables > Actions > Variables**.
3. Add `YOUTUBE_CHANNEL_IDS` with one or more comma-separated channel IDs.
4. Run **Monitor official Taming.io channels** from the Actions tab.

The workflow runs hourly and opens a GitHub issue only when a configured channel
publishes a video whose title or description contains text such as "promo code",
"redeem code", or "gift code". Every candidate is marked as unverified.

## Web app

Install the app dependencies and start the local server:

```bash
python -m pip install -r requirements.txt
python app.py
```

Open `http://localhost:5000`. Set `YOUTUBE_CHANNEL_IDS` before using the refresh button.

For production, run:

```bash
gunicorn --bind 0.0.0.0:${PORT:-5000} app:app
```
