# ShoeBae: profit tracker for sneaker resellers

Know what every flip really made. ShoeBae tracks the pairs you buy, where they're listed and what they sold for,
then works out your real profit after StockX, GOAT, eBay and every other marketplace takes its cut. It runs in any
browser and installs like an app on iPhone, Android, Windows, Mac and Linux.

![Dashboard](docs/screenshots/dashboard.png)

| Phone: pairs | Phone: recording a sale | Tax summary |
|---|---|---|
| ![Pairs on a phone](docs/screenshots/phone-pairs.png) | ![Sale with live fee breakdown](docs/screenshots/phone-sell.png) | ![Tax summary](docs/screenshots/taxes.png) |

## What it does

- **Inventory by pair:** style code, size (half sizes, men's, women's, GS, UK, EU), condition, box, UPC, photo and receipt.
  Bulk buys go in **lots**, and the lot's cost can be split across its pairs.
- **Scan the box:** on Chrome for Android (and desktop), point the camera at the box label to look a pair up or add it.
- **Listings:** where each pair is listed and the payout and profit you'd get at that price.
- **Exact fees** for StockX (seller levels 1 to 5), GOAT (rating tiers, prepaid label, cash-out), eBay (athletic shoes
  $150+ rule), Grailed (tiered commission), Mercari, Poshmark, Depop, Facebook Marketplace, Whatnot, consignment shops
  and local cash sales. Each sale stores the breakdown it was worked out with, so old sales don't change when fees do.
  If you know the real fee from a payout report, type it in and that's used instead.
- **Dashboard:** net profit, fees paid, sell-through, average days to sell, inventory age, best marketplaces and brands.
- **Expenses and mileage** (IRS rate built in, editable).
- **Tax summary:** cost of goods sold the Schedule C way (beginning inventory, purchases, ending inventory), fees,
  shipping and expenses, plus totals per marketplace to check against each 1099-K. Download as CSV. Not tax advice.
- **CSV import** of sales reports and inventory, with a preview before anything is saved. Sales are matched to the
  pairs you have by style code and size, and re-importing the same file skips what's already there.
- **Export everything** as CSV or one .zip, any time.
- **Works offline:** add pairs at a sneaker show with no signal; they sync when you're back online.
- **Public fee calculator** at `/fees/`: compare payouts across marketplaces for any price, no account needed.

## Try it

You need Python 3.12 or newer.

```bash
git clone https://github.com/BirdMafia/ShoeBae.git && cd ShoeBae
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py try
```

Open http://127.0.0.1:8000 and sign in as `demo` / `demo-shoebae`, or press **Try the demo**. The data lives in
`data/` (SQLite, uploads and a generated secret key).

## Self-host with Docker

```bash
docker compose up -d       # http://localhost:8000
```

Data is kept in the `shoebae-data` volume. Create your account, then set `SHOEBAE_OPEN_SIGNUP=0` for a private install.
To reach it from your phone away from home, put it behind HTTPS (Caddy, Cloudflare Tunnel or Tailscale Serve) and set
`SHOEBAE_HTTPS=1`, `SHOEBAE_BEHIND_PROXY=1` and `SHOEBAE_CSRF_TRUSTED_ORIGINS`. Postgres works too: set `DATABASE_URL`.
Every setting is listed in [.env.example](.env.example).

## Install on your phone

Open the site in Safari (iPhone) or Chrome (Android) and choose **Add to Home Screen**. It opens full screen with
shortcuts for *Add a pair* and *Scan a box*.

## Security

Built by the security lead of the original class project, and it shows the before and after:

- The 2024 version stored raw card numbers and CVVs and had its secret key and database password in the code.
  None of that exists here. ShoeBae never handles card data; paid plans will go through Stripe.
- Secrets come from the environment or a generated key file (mode 600). `DEBUG` is off by default.
- Argon2 password hashing, 10-character minimum, common-password check.
- Two-factor login with any authenticator app; the admin site requires it.
- Login, 2FA and sign-up attempts are rate limited; django-otp also slows retries after a wrong code.
- Strict Content Security Policy (no inline scripts or styles), `X-Frame-Options: DENY`, no-store caching on private
  pages, HSTS and secure cookies when `SHOEBAE_HTTPS=1`, camera allowed for this site only.
- Every query is scoped to the signed-in owner, and tests check that one account gets a 404 for anything belonging
  to another. Photos and receipts are stored under random names and only served to their owner, sandboxed.
- CSV exports escape cells that a spreadsheet would run as formulas.
- Sign-ins, 2FA changes, imports, exports and deletions go in an activity log you can see under **Security**.
- Account deletion removes all data and files.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest
```

CI runs the tests on Windows, macOS and Linux with Python 3.12 and 3.13, again on Postgres, runs Django's deploy
checks against production settings, and builds and smoke-tests the Docker image.

Layout: `tracker/fees.py` (fee engine, no Django), `tracker/importers.py`, `tracker/stats.py` (dashboard and tax
numbers), `tracker/views.py`, `accounts/` (sign-in, 2FA, rate limits), `config/settings.py`.

## Roadmap

- **v0.2:** eBay sync through eBay's official APIs. StockX and GOAT have no open seller API, so they stay on CSV
  import plus a forward-your-sale-emails importer. No scraping.
- **v0.3:** hosted version with plans: Free (100 open pairs), Pro ($7/month or $60/year: unlimited, imports, sync,
  tax exports) and Shop ($19/month: consignment payouts, staff accounts). Billing through Stripe.
- **v0.4:** app store wrappers if wanted, price alerts from your own data.

## History

ShoeBae started in 2024 as a Django shoe marketplace built for a software engineering class by Group 3:
Gage Fulwood, Citlali Hernandez Lopez, John Taylor, Yusuf Sarigul and Easton Greenwood. That code and its design
documents are kept in [legacy/](legacy/) for credit and history. Version 0.1 is a rewrite into a reseller tracker.

## License

MIT for everything outside `legacy/`. See [LICENSE](LICENSE).
