# No-Risk Betting — chat log (for Claude)

_One entry per session, newest at the bottom, capped at 60 KB. Older entries are in `docs/archive/chat-archive.md`. The current state is in `PROGRESS.md`._

Earlier history (2026-06 to 2026-07-19) is in `docs/archive/progress-2026-09-21.md` (the full pre-migration PROGRESS.md) and in `git log`.

## 2026-09-21 · Migrated PROGRESS.md to the /checkpoint format (Claude, no code changes)
- **Asked:** a laptop-ops run to migrate this project's handoff files to Tim's new compact format via `/checkpoint`.
- **Decided:** kept the `PROGRESS.md` filename. Personal/account emails were left out of the live notes (they're still in the archive snapshot).
- **Built:** `docs/archive/progress-2026-09-21.md` (byte-identical copy, hash checked). Rewrote `PROGRESS.md` to the template and added what happened after its last update (commits of 2026-07-17 and 07-19). Created this `chat.md`.
- **Verified how:** `git status` clean and even with origin. Live `/healthz` 200. Live `sw.js` = `nrb-shell-v41` = repo. `node --check` 12/12 JS files. `ast.parse` 7/7 Python files. No test suite exists. Old env notes corrected: Node is now installed, Python is 3.11.9.
- **Open:** public launch is blocked on Tim getting Kalshi data consent/licence and reviewing ESPN terms. Kalshi borrows #1, #4, #5 and the betting-flow overhaul are not authorized yet.

## 2026-12-31 · Code-review fixes, first test suite (builder `fix-betting`, SW v45→v50)
- **Asked:** fix the 11 findings of the 12-31 code review, each with a test seen failing first; the last two as their own commits, since Tim may object.
- **Built:** `tests/test_server.py` (37) and `tests/util.test.mjs` (7). Commits `d357372` (not-a-number amounts, equity log), `1f5210b` (two bets at once, browser id), `ae27f7d` (guest bets at login, archived markets, private bets, login limit, No labels), `bbc0dcd` (Settle buttons gone), `3c47755` + `b0127cc` (one pick per game).
- **Corrected:** a not-a-number single bet only gave a server error on the old code; the parlay stake and the reset amount were the ones that reached the database. The first game rule treated two state elections as one game; `b0127cc` fixes that, checked on all 17,546 open events.
- **Verified how:** both suites pass; after each push the live site answered and served the new `sw.js`. Local server with a throwaway database and real odds, Safari's engine at 393 px and 1440 px: Portfolio without Settle buttons, the slip refusing a second pick from one game, and an ended login opening the sign-in box; no page errors, no sideways scroll.
- **Open:** see NOT verified in `PROGRESS.md` (Postgres, login limit behind the proxy). Tim may want the Settle buttons or same-game parlays back: revert those commits.

## 2026-12-31 · Postgres tests, ties, late Sell (builder `fix-betting`, SW v51)
- **Asked:** run the server tests on real Postgres at every push; Sell must not pay $0 on a decided market; settle Kalshi ties; a fitting message for two answers to one question.
- **Built:** `.github/workflows/tests.yml`, 13 more server tests (50), `kalshi.contract_pays` and `same_pick`, `tied` parlay legs. Commits `99170e0`, `642d295`, `0d2b89a`.
- **Found:** the earlier fixes had no SQL problem on Postgres 17 or 18. Kalshi marks a tie `scalar` with a $0.50 value for both teams (Baltimore at Pittsburgh, 12-20); cancelled matches pay a "fair price" the same way.
- **Verified how:** new tests failed on the old code first; 50/50 on Postgres 18. Local server, throwaway database, bets on that real tied game and a cancelled tennis match: 100 contracts paid $50 and $66, a parlay of both paid $13.20 of $40. The Sell refusal and "Settled" were checked at 393 px and 1440 px, no page errors.
- **Open:** NOT verified in `PROGRESS.md`. Undoing "one pick per game" now also touches the `same_pick` part of `0d2b89a`.
