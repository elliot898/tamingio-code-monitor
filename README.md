# tamingio-code-monitor
Monitors official Taming.io and YouTube channels for publicly announced promo codes.

The hourly monitor checks the official `taming.io` website and its sitemap, then follows
YouTube channel links published on that site. You can optionally add known official
YouTube channel IDs as an Actions variable. It does not guess codes, inspect private
game traffic, or attempt to bypass redemption checks.

## Automatic monitoring

The scheduled GitHub Actions workflow runs hourly without setup. It scans public text on
`https://taming.io/` and pages in its sitemap, discovers linked YouTube channels, and
checks up to 100 videos from the last five years by default for code announcements,
including available English captions as well as titles and descriptions. It also searches
YouTube for `Taming.io promo code` and `Taming.io redeem code` (up to 20 results per
query). Search results may be unofficial or misleading; they are labeled unverified.
It retries temporary site errors and continues when the optional sitemap is absent.
The workflow persists scan history in the repository so previously checked videos
aren't repeatedly processed or reported.

If the official site does not link its YouTube channel, add `YOUTUBE_CHANNEL_IDS` under
**Settings > Secrets and variables > Actions > Variables** as a comma-separated list.
Possible codes are saved in the app and reported as GitHub issues; every match is only a
candidate and must be confirmed in-game. YouTube search is bounded to the queries and
result limits above; this cannot scan every YouTube channel or every site on the internet.

## Web app

Install the app dependencies and start the local server:

```bash
python -m pip install -r requirements.txt
python app.py
```

Open `http://localhost:5000`. The refresh button runs the same official-source scan.

For production, run:

```bash
gunicorn --bind 0.0.0.0:${PORT:-5000} app:app
```
