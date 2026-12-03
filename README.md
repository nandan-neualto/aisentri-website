# AISentri website

The public website for AISentri, with demo booking. One small Python service serves the pages in `site/` and the
booking API. There's no build step and no third-party code or tracking on the pages.

**Preview:** https://nandan-neualto.github.io/aisentri-website/ (the pages on GitHub Pages, without booking; see
[Preview on GitHub Pages](#preview-on-github-pages)).

| Path | What it is |
|---|---|
| `site/index.html` | The home page: what AISentri does, how it works, privacy, editions, FAQ, and booking a demo |
| `site/booking.html` | A person's own booking, opened from their private link: add it to a calendar, move it, cancel it |
| `site/admin.html` | Demo bookings for the sales team (needs `SITE_ADMIN_KEY`) |
| `site/js/`, `site/styles.css` | Page scripts and styles. Fonts (Sora, Inter) are served from the site itself; their licenses (SIL Open Font License) are in `site/fonts/` |
| `site/img/` | The logo and product screenshots (a sample company with made-up people) |
| `app.py` | The web service: pages, booking API, security headers |
| `booking.py` | Open times, storage (SQLite), calendar invites, email and webhook notices |
| `run_local.py` | Running it on this computer, with settings from `dev.env` if you make one |
| `tests/` | `pip install pytest httpx`, then `python -m pytest tests` |
| `.github/workflows/pages.yml` | Publishes `site/` to GitHub Pages as a preview |

## Try it on this computer

From this folder, with Python 3.11 or newer:

```powershell
pip install -r requirements.txt
python run_local.py
```

Open http://127.0.0.1:8100. Bookings go to `bookings.db` in this folder. To use the admin page, make a file named
`dev.env` here with a key of your own, and start it again:

```
SITE_ADMIN_KEY=a-long-random-key-of-your-own
SITE_DB=local-preview.db
```

Then open http://127.0.0.1:8100/admin.html and enter that key. `dev.env` and database files are listed in
`.gitignore`, so they stay on your computer.

## Preview on GitHub Pages

`.github/workflows/pages.yml` publishes `site/` to GitHub Pages on every push to `main`. In a new copy of this
repository, turn it on once: Settings → Pages → Source: **GitHub Actions**.

Pages only serves files, so the preview can't take bookings: the booking form says online booking isn't available,
and so do the booking and admin pages. Everything else works as on the full site.

The pages use relative links, so `site/` works from any folder. The exception is the 404 page, which can be shown at
any depth: it has `<base href="/">`, and the workflow changes that to the repository's folder. If you host `site/`
in a subfolder somewhere else, change that line the same way.

## How booking works

- **Times.** Working days (Monday to Friday, minus `SITE_CLOSED_DATES`), within `SITE_HOURS` in the team's time zone
  (`SITE_TZ`), `SITE_SLOT_MINUTES` long, from `SITE_MIN_NOTICE_HOURS` ahead and up to `SITE_DAYS_AHEAD` working days out.
  Visitors see the times in their own time zone, grouped by their own calendar day, and can pick another time zone.
- **One booking per time.** The database itself refuses a second live booking for the same start time, so two people
  booking at once can't both get it; the second sees "just taken" and fresh times. Each email address can have one
  upcoming demo.
- **After booking:** a confirmation with a calendar invite (.ics) and a private link to see, move or cancel the demo.
  Only a hash of the link's secret is stored. Calendar invites carry a sequence number that grows with each change, so
  re-importing one updates the event (or marks it cancelled).
- **Notices (optional).** `SITE_WEBHOOK_URL` posts each booking, move and cancellation to Slack or Teams. With
  `SITE_SMTP_HOST` set, the person gets an email in their own time zone with the invite (Bcc to `SITE_SALES_EMAIL`), and
  the confirmation screen says so. Without email, the screen tells people to save the invite and link.
- **Keeping details.** Bookings are deleted `SITE_KEEP_DAYS` days after the demo (180 by default; 0 keeps them).
  The form tells people this.
- **Spam and guessing.** A hidden field catches simple bots; each network address can book 8 times an hour. The admin
  page allows 10 wrong keys per address per 15 minutes.
- **Admin page.** Upcoming, past and cancelled demos, with each person's own time, topics and notes; cancel one (they're
  emailed if email is set up); download all as CSV. The key is kept only for that browser tab.

## Settings

All are environment variables; `.env.example` lists them with sample values.

| Variable | Default | |
|---|---|---|
| `SITE_TZ` | `Asia/Kolkata` | The demo team's time zone |
| `SITE_HOURS` | `10:00-13:00,14:00-18:00` | Bookable hours on working days |
| `SITE_SLOT_MINUTES` | `30` | Length of a demo |
| `SITE_DAYS_AHEAD` | `10` | Working days offered |
| `SITE_MIN_NOTICE_HOURS` | `12` | Earliest booking, from now |
| `SITE_CLOSED_DATES` | | Days off, `YYYY-MM-DD,...` |
| `SITE_SALES_EMAIL` | `demo@aisentri.example` | Shown on the site, Bcc on emails, the invite's organizer |
| `SITE_MEETING_LINK` | | Video call link, in the invite and on the booking page |
| `SITE_BASE_URL` | the address the request came to | Public address used in private links |
| `SITE_ADMIN_KEY` | | Turns on the admin page |
| `SITE_DB` | `bookings.db` next to `app.py` | SQLite database file |
| `SITE_KEEP_DAYS` | `180` | Delete bookings this long after the demo |
| `SITE_WEBHOOK_URL` | | Slack or Teams incoming webhook |
| `SITE_SMTP_HOST`, `_PORT`, `_USER`, `_PASSWORD`, `_FROM` | port `587` | Email with STARTTLS |

## Put it on a server

1. Python 3.11 or newer: `pip install -r requirements.txt`.
2. Set at least `SITE_ADMIN_KEY`, `SITE_SALES_EMAIL`, `SITE_BASE_URL`, `SITE_DB` (somewhere that survives updates, and
   is backed up), and `SITE_MEETING_LINK` or email, so people get the call link.
3. Run one process from this folder, behind a reverse proxy that handles HTTPS (Caddy, nginx, IIS):

   ```powershell
   uvicorn app:app --host 127.0.0.1 --port 8100 --proxy-headers --forwarded-allow-ips 127.0.0.1
   ```

   One process, because the rate limits are counted in memory. `--proxy-headers` makes them count visitors' addresses
   rather than the proxy's.

Every response carries a strict Content-Security-Policy: only the site's own scripts, styles, fonts and images, no
framing. Adding analytics, a chat widget or web fonts from elsewhere means widening `CSP` in `app.py` first.

**Before going live:** put your own address in `SITE_SALES_EMAIL` (the default is a placeholder), and link your privacy
notice from the footer if you have one. The screenshots show a sample company with made-up people; the footer says so.
