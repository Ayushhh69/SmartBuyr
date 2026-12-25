# SmartBuyr

Price tracking and comparison for Indian shoppers. Paste an Amazon.in or Flipkart product
link (or search), and SmartBuyr records the price on a schedule, shows the history, says
where today's price sits in its recorded range, and emails you when an alert you set fires.

## Architecture

```
frontend/        React 19 + Vite single-page app
  src/App.jsx    shell and routing (query-string routes: ?view=product&pid=...)
  src/views/     Home, Search, Product, Lists (watchlist, alerts, deals), Compare,
                 Account, Admin (status), Legal (terms, privacy)
  src/components/  shared UI, chart, navigation, track box
  src/app/       api client, routing, session, pure logic (tests in frontend/tests/)
  src/demo/      sample products; loaded only when VITE_DEMO_MODE=1
backend/         FastAPI app (main.py) with Motor/MongoDB
  providers/     one interface for price sources: store APIs, a generic HTTP
                 provider, the page scrapers, and a test-only fixture
  tracker.py     the scheduled re-check (lock, per-source pacing, back-off)
  worker.py      long-running entry point for the tracker on a server
  alerts_engine.py, guidance.py, stats.py, catalog.py, links.py
  auth.py, ratelimit.py, logging_setup.py, notifier.py (SMTP)
  routers/       auth, account, track (+ /api/go redirect), alerts, price_history,
                 products, search, reviews, sellers, site (health, config, home,
                 deals), admin (status, clicks, cron), testing (test mode only)
  scrapers/      amazon.py and flipkart.py (requests + BeautifulSoup)
  tests/         pytest suite (no network; in-memory MongoDB by default)
extension/       Manifest V3 browser extension (see extension/README.md)
api/index.py     Vercel entry point; imports the FastAPI app from backend/
vercel.json      rewrites /api/* to api/index.py; daily cron for the tracker
requirements.txt what Vercel installs; keep identical to backend/requirements.txt
.github/workflows/ci.yml   lint, tests and build for both halves
```

## Where prices come from

Per store, the first configured source is used:

1. the store's API (`AMAZON_CREATORS_*`, `FLIPKART_AFFILIATE_*`),
2. a generic price-data HTTP provider (`PRICE_API_*`),
3. the built-in page scraper (on unless `SCRAPERS_ENABLED=0`).

`GET /api/sources` and the Status page list every source with whether it is configured
and whether its last fetch worked. A store with no working source says so; nothing is
made up.

**Not yet run against the real services.** The Amazon Creators API and Flipkart Affiliate
API adapters were written from the public documentation and are tested only against
recorded-shape fixtures (`backend/tests/fixtures/`). Nobody has run them with real keys.
Expect to adjust field names on first contact. The page scrapers were blocked from the
development machine (Amazon 503, Flipkart returned no cards).

## What is real and what is a sample

| What you see | Where it comes from |
| --- | --- |
| Home page products and figures | The database: most watched products, biggest recorded drops, live counts. With an empty database the figures are not shown. |
| Product price, history, buy-or-wait | Recorded prices only. With fewer than 5 days of prices over 7 days the guidance says "Not enough history yet". The verdict line is a labelled rule of thumb, not a prediction. |
| Deals | Recorded drops, ranked by a labelled heuristic score. |
| Watchlist, alerts, recently viewed | The signed-in account. Signed out, the watchlist lives in the browser and is merged into the account at first sign-in. |
| Demo products and sample reviews | Only in a build made with `VITE_DEMO_MODE=1`, labelled as demo. Off by default; absent from the normal production bundle. |

## Environment variables

Read from the process environment; the backend does not load a `.env` file.
`backend/.env.example` lists every variable with comments. In short:

| Feature | Variables |
| --- | --- |
| Database | `MONGO_URL`, `DB_NAME` |
| Site and CORS | `APP_URL`, `ALLOWED_ORIGINS`, `CORS_ORIGINS`, `TRUST_PROXY`, `LOG_FORMAT`, `LOG_LEVEL` |
| Accounts | `SECRET_KEY` (required for sign-in), `COOKIE_SECURE`; optional Google: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` |
| Email (sign-in codes, alerts) | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`, `SMTP_TLS` |
| Price sources | `AMAZON_CREATORS_CLIENT_ID`, `AMAZON_CREATORS_CLIENT_SECRET`, `AMAZON_PARTNER_TAG`; `FLIPKART_AFFILIATE_ID`, `FLIPKART_AFFILIATE_TOKEN`; `PRICE_API_URL`, `PRICE_API_KEY`, `PRICE_API_STORES`; `SCRAPERS_ENABLED` |
| Tracker | `CRON_SECRET`, `TRACKER_INTERVAL_MINUTES`, `TRACKER_BATCH_SIZE`, `TRACKER_BUDGET_SECONDS`, `TRACKER_LOCK_SECONDS`, `TRACKER_RETRY_BASE_SECONDS`, `TRACKER_RETRY_MAX_SECONDS`, `TRACKER_TICK_SECONDS` |
| Affiliate links | `AFFILIATE_AMAZON_TAG`, `AFFILIATE_FLIPKART_ID` |
| Admin | `ADMIN_TOKEN` |
| Frontend (build time) | `VITE_API_BASE` (API address; same origin in production, `http://localhost:8000` in dev), `VITE_DEMO_MODE=1` (demo products) |

## Run locally

```bash
# backend (Python 3.12)
cd backend
python -m venv venv && venv/Scripts/activate      # source venv/bin/activate on macOS/Linux
pip install -r requirements.txt
uvicorn main:app --reload --port 8000              # docs at http://localhost:8000/docs

# the tracker, on a machine that stays up
python worker.py

# frontend
cd frontend
npm ci
npm run dev                                        # http://localhost:5173
```

MongoDB is required for everything except an uncached live search.

## The tracker

Every product someone tracks is re-checked every `TRACKER_INTERVAL_MINUTES`. A run takes a
lock in MongoDB so two runs cannot overlap, paces its requests per source, backs off per
product and per source after failures, writes a price-history point, and fires alerts. An
alert email is claimed atomically before it is sent, so overlapping runs cannot send it twice.

- On a server: `python worker.py`.
- On Vercel: the cron in `vercel.json` calls `GET /api/cron/track` once a day (the most the
  Hobby plan allows; change the schedule on a paid plan). Set `CRON_SECRET`; Vercel sends it
  as a bearer token and the endpoint refuses anything else.

The Status page (`/?view=admin`, needs `ADMIN_TOKEN`) shows the last run, the next run,
failures, each source's state, and store-link clicks by store and product.

## Accounts

Sign-in is by a six-digit code or link emailed to the address (so the address is verified),
optionally by Google. Sessions are http-only cookies. Alerts are emailed only to a verified
address. Every alert and watchlist route checks ownership on the server. Account → "Download
my data" exports everything held; "Delete my account" removes it.

## Before you turn on affiliate links

Outbound store links go through `/api/go`, which only redirects to Amazon.in or Flipkart
addresses, adds the affiliate tag when one is set, and counts the click. The site shows an
"Ad" label and a disclosure beside those links. Read the programme rules before setting a tag:

- The Amazon Associates India participation requirements say a site must not have price
  tracking or price alerting unless Amazon has agreed to it. SmartBuyr is a price tracker.
  Get Amazon's written agreement before setting `AFFILIATE_AMAZON_TAG`, or leave it empty.
- Amazon does not allow affiliate links in email. SmartBuyr's emails link to SmartBuyr only.
- Whether Flipkart's affiliate programme and API accept new members should be confirmed
  with Flipkart.
- The scrapers read store pages without the stores' permission, which their terms of use
  restrict. Prefer an API source and turn the scrapers off (`SCRAPERS_ENABLED=0`) once one works.
- The Terms and Privacy pages are drafts. They describe what the code collects; they have
  placeholders for the owner's name and contact and need a legal review.

## Tests

```bash
cd backend
pip install -r requirements-dev.txt
ruff check .
python -m pytest tests                      # in-memory MongoDB, no network
TEST_MONGO_URL=mongodb://127.0.0.1:27518 python -m pytest tests   # same suite on a real MongoDB

cd frontend
npm run lint && npm test && npm run build

node --test extension/tests/detect.test.cjs
node extension/tests/run.cjs                # headless Chrome; needs a test-mode backend, see the file
```

Test mode (`APP_ENV=test` with `SMARTBUYR_FIXTURE_PROVIDER=1`) replaces every price source
with a fixture provider that serves made-up prices and mounts `/api/test/*`. It cannot be
enabled on Vercel or when `APP_ENV` is anything but `test`, and the site shows a "Test data"
notice while it is on.

## Deploying on Vercel

The root `package.json` build script builds `frontend/` (the output directory, `frontend/dist`,
is set in the Vercel project settings, not in this repo); `vercel.json` sends `/api/*` to
`api/index.py`, which Vercel runs as a Python function using the root `requirements.txt`.
Set at least `MONGO_URL`, `DB_NAME`, `APP_URL`, `SECRET_KEY`, the SMTP settings, `CRON_SECRET`
and `ADMIN_TOKEN` in the project's Environment Variables. A MongoDB reachable from Vercel,
such as an Atlas cluster, is required.
