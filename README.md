# No-Risk Betting

All the thrill of a betting app with none of the money: bet a virtual $1,000 on **real, live Kalshi odds** — sports, politics, economics and more — and find out whether your predictions are actually right.

**[▶ Open the live app](https://no-risk-betting.onrender.com)** · works on phone and laptop (free server: the first visit can take up to a minute to wake up)

<p align="center">
  <img src="docs/screenshots/desktop-markets.png" alt="Market browser with live odds for NFL, politics and Premier League markets" width="68%">
  &nbsp;
  <img src="docs/screenshots/phone-bet-slip.png" alt="A three-leg parlay in the bet slip on a phone" width="24%">
</p>
<p align="center">
  <img src="docs/screenshots/desktop-market-detail.png" alt="Market page with a live price chart, outcome list and paper-bet panel" width="68%">
  &nbsp;
  <img src="docs/screenshots/phone-markets.png" alt="Market browser on a phone with the bottom tab bar" width="24%">
</p>

## Features
- **Real odds, fake money** — live prices from Kalshi's production markets and a virtual $1,000 balance; nothing real is ever wagered
- **Honest fills** — bets walk the live order book and pay Kalshi's fee, so results match what real money would have done
- **Parlays and a bet slip** — tap **+** on any outcome to build multi-leg parlays with the combined payout shown
- **Forecasting Score** — Brier score, log-loss and a calibration curve that measure whether you're right, not just lucky
- **Market pages** — price-history charts, "how this market resolves" rules, live game scores and an optional predict-before-you-bet step
- **Community** — optional accounts, leaderboard, public bet feed and per-market chat
- **Seasons and alerts** — reset into a new season without losing past stats, and get notified when a price moves
- **Built for phones** — installable app with a bottom tab bar, light/dark themes and an "Our Purpose" page on the real harms of sports betting

## Built with
Python (standard-library HTTP server) with SQLite locally or Postgres (Neon) in production, plain HTML/CSS/JavaScript front end, hosted on Render.

## For developers

A **local, personal** paper-trading tool for prediction markets. It shows the
**real, live odds from Kalshi** and lets you place **fake** bets with a virtual
balance — so you can follow markets and test your forecasting *without risking a
cent*.

Because your bets live only in this app's local database and are never sent to
Kalshi, they can't move the real order book. For small bets on liquid markets,
the outcome is **theoretically identical to betting real money** — which is the
whole point.

## Why this is better than typical "demo" betting apps

- **Real odds, not a sandbox.** Kalshi's own demo uses a separate order book with
  divergent prices; many "fake betting" apps use mock or no-vig odds. This reads
  Kalshi's *production* market data.
- **Honest fills.** Bets walk the real live order book (consuming price levels)
  and apply Kalshi's trading fee — not an unrealistic instant fill at the best
  price. Thin books give partial fills, flagged clearly.
- **Forecasting-skill analytics.** The headline feature: **Brier score, log-loss,
  and a calibration curve** — these measure whether you're actually *right*, not
  just lucky. Almost no competitor offers this.

## Requirements

- **Python 3** (uses only the standard library — nothing to `pip install`).
- An internet connection (to read Kalshi's public market data).

## Run

```sh
python server.py
```

Then open <http://localhost:8765>. The first few seconds load live markets in the
background.

- **Browse** — categories + search over live Kalshi markets; click YES/NO to bet.
- **Portfolio** — open positions with live mark-to-market P&L; "Sell" to close.
  Bets settle by themselves. (`NRB_DEMO=1` lets a local test server settle a bet at a
  chosen outcome through `/force_settle`; never set it on the live site.)
- **Analytics** — P&L/ROI plus Brier, log-loss, and your calibration curve.

Data persists in `data.db` (SQLite). Use **Reset** in the header to wipe bets and
restore the $1,000 virtual balance.

## ⚠️ Important: data terms & scope

Kalshi's **Data Terms of Use** restrict publicly displaying / redistributing /
scraping their market data without written consent. **This tool is for private,
personal use on your own machine.** Do **not** deploy it publicly or share its
data feed without first obtaining permission / a data license from Kalshi.

This is a personal tool for responsible, no-money market-watching — not betting
advice, and not affiliated with Kalshi.

## Files

| File | Role |
|------|------|
| `server.py` | HTTP server: serves the UI, JSON API, background polling/settlement |
| `kalshi.py` | Kalshi market-data adapter (the swap point for adding Polymarket) |
| `fills.py` | Order-book-walk fill simulation + Kalshi fee model |
| `analytics.py` | Brier / log-loss / calibration |
| `db.py` | SQLite persistence (virtual balance, bets, equity history) |
| `index.html` / `util.js` / `browse.js` / `detail.js` / `*.css` … | Single-page frontend (one JS/CSS pair per view) |
