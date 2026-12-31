"""
Server tests: the real HTTP handler on a throwaway SQLite file, with Kalshi stubbed
at `kalshi._get` (raw market objects shaped like the live API). Nothing leaves the
machine. Run from the project folder:

    python -m unittest discover -s tests
"""

import http.client
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

# never the production database, whatever the shell has set
os.environ.pop("DATABASE_URL", None)
os.environ.pop("NRB_DEMO", None)
sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import db       # noqa: E402
import kalshi   # noqa: E402
import server   # noqa: E402

DEN, NE = "KXNFLGAME-27JAN03DENNE-DEN", "KXNFLGAME-27JAN03DENNE-NE"


def raw_market(ticker, name, yes=0.50, title=None, strike=None, result=""):
    """A market the way Kalshi sends it (prices as strings, no_sub_title = the YES name)."""
    return {
        "ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0],
        "title": title or name + " wins", "yes_sub_title": name, "no_sub_title": name,
        "status": "finalized" if result else "active", "result": result,
        "yes_bid_dollars": "%.4f" % yes, "yes_ask_dollars": "%.4f" % yes,
        "no_bid_dollars": "%.4f" % (1 - yes), "no_ask_dollars": "%.4f" % (1 - yes),
        "last_price_dollars": "%.4f" % yes, "close_time": "2027-01-04T04:20:17Z",
        "floor_strike": strike, "volume_fp": "25045932.90",
    }


class ServerCase(unittest.TestCase):
    def setUp(self):
        self.markets, self.archived, self.asked = {}, {}, []
        self.add(DEN, "Denver")
        self.add(NE, "New England")
        self.tmp = tempfile.TemporaryDirectory()
        db.init(os.path.join(self.tmp.name, "t.db"))
        for cache in (server._mkt_cache, server._rl_hits):
            cache.clear()
        server._lb_cache["data"] = None
        patch = mock.patch.object(kalshi, "_get", self.kalshi_get)
        patch.start()
        self.addCleanup(patch.stop)
        self.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, args=(0.02,), daemon=True).start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        db._conn.close()
        self.tmp.cleanup()

    # ---- fake Kalshi ----
    def add(self, ticker, name, **kw):
        self.markets[ticker] = raw_market(ticker, name, **kw)

    def kalshi_get(self, path, params=None, retries=2):
        self.asked.append(path)
        if path.endswith("/orderbook"):
            return {"orderbook_fp": {"yes_dollars": [], "no_dollars": []}}
        ticker = path.rsplit("/", 1)[1]
        m = (self.archived if path.startswith("/historical/") else self.markets).get(ticker)
        if isinstance(m, Exception):
            raise m
        if not m:
            raise urllib.error.HTTPError(path, 404, "Not Found", {}, None)
        return {"market": dict(m)}

    # ---- requests ----
    def call(self, method, path, body=None, uid=None, token=None, headers=None):
        """-> (status, parsed JSON). NaN/Infinity in a reply is an error, as in a browser."""
        h = dict(headers or {})
        if uid:
            h["X-User-Id"] = uid
        if token:
            h["X-Session-Token"] = token
        c = http.client.HTTPConnection("127.0.0.1", self.httpd.server_address[1], timeout=20)
        try:
            c.request(method, path, json.dumps(body) if body is not None else None, h)
            r = c.getresponse()
            text = r.read().decode("utf-8")
        finally:
            c.close()

        def bad(word):
            raise AssertionError("%s in the reply of %s" % (word, path))
        return r.status, json.loads(text, parse_constant=bad)

    def get(self, path, **kw):
        return self.call("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.call("POST", path, body or {}, **kw)

    def bet(self, uid="guest1", ticker=DEN, side="yes", contracts=10, **kw):
        return self.post("/api/bets", dict(ticker=ticker, side=side, contracts=contracts, **kw), uid=uid)

    def balance(self, uid="guest1"):
        return db.get_account(uid)["balance"]


class NotANumber(ServerCase):
    BAD = ("nan", "NaN", "inf", "-inf", "Infinity", float("nan"), float("inf"), 10 ** 400)

    def test_bet(self):
        for v in self.BAD:
            with self.subTest(v=str(v)[:12]):
                status, r = self.bet(contracts=v)
                self.assertEqual((status, r.get("error")), (400, "bad parameters"))
        self.assertEqual(self.balance(), 1000)

    def test_quote(self):
        for v in ("nan", "inf"):
            status, r = self.get("/api/quote?ticker=%s&side=yes&contracts=%s" % (DEN, v))
            self.assertEqual((status, r.get("reason")), (400, "bad parameters"))

    def test_parlay_stake(self):
        self.add("KXNBAGAME-27JAN04ATLPHI-PHI", "Philadelphia")
        legs = [{"ticker": DEN, "side": "yes"}, {"ticker": "KXNBAGAME-27JAN04ATLPHI-PHI", "side": "yes"}]
        for v in ("nan", "inf"):
            status, r = self.post("/api/parlays", {"stake": v, "legs": legs}, uid="guest1")
            self.assertEqual((status, r.get("error")), (400, "Enter a stake."))

    def test_alert_target(self):
        status, r = self.post("/api/alerts", {"ticker": DEN, "side": "yes", "target": "nan"}, uid="guest1")
        self.assertEqual((status, r.get("error")), (400, "Enter a target percentage."))

    def test_reset_amount(self):
        for v in ("nan", "inf"):
            status, r = self.post("/api/account/reset", {"starting": v}, uid="guest1")
            self.assertEqual((status, r["account"]["balance"]), (200, 1000))

    def test_forecast(self):
        # asked directly: SQLite turns NaN into empty by itself, Postgres would keep it
        self.assertIsNone(server._clamp_prob("nan"))
        self.assertEqual(self.bet(user_prob=0.7)[1]["bet"]["user_prob"], 0.7)

    def test_never_sent_as_json(self):
        with mock.patch.object(db, "public_feed", lambda n: [
                {"id": 1, "ticker": DEN, "title": "x", "side": "yes", "stake": float("nan"),
                 "status": "open", "placed_at": 1}]):
            self.assertEqual(self.get("/api/feed")[0], 500)

    def test_normal_bet_still_works(self):
        for n in (10, "10", 2.5):
            self.assertEqual(self.bet(contracts=n)[0], 200)


class EquityLog(ServerCase):
    def rows(self, uid="guest1"):
        return [r["equity"] for r in db.equity_history(uid)]

    def test_same_equity_is_written_once(self):
        db.get_account("guest1")
        with mock.patch("time.time", return_value=1000.0):
            db.record_equity("guest1", 1000.0)
        with mock.patch("time.time", return_value=1025.0):
            db.record_equity("guest1", 1000.0)
            db.record_equity("guest1", 1000.004)
        self.assertEqual(self.rows(), [1000.0])

    def test_a_cent_or_an_hour_writes_again(self):
        db.get_account("guest1")
        with mock.patch("time.time", return_value=1000.0):
            db.record_equity("guest1", 1000.0)
            db.record_equity("guest1", 1000.01)
        with mock.patch("time.time", return_value=4599.0):
            db.record_equity("guest1", 1000.01)
        with mock.patch("time.time", return_value=4600.0):
            db.record_equity("guest1", 1000.01)
        self.assertEqual(self.rows(), [1000.0, 1000.01, 1000.01])

    def test_slow_drift_is_not_lost(self):
        db.get_account("guest1")
        for v in (1000.0, 1000.004, 1000.008, 1000.012):
            db.record_equity("guest1", v)
        self.assertEqual(self.rows(), [1000.0, 1000.012])

    def test_restart_remembers_the_last_row(self):
        db.get_account("guest1")
        db.record_equity("guest1", 1000.0)
        db._conn.close()
        db.init(db.DB_PATH)
        db.record_equity("guest1", 1000.0)
        self.assertEqual(self.rows(), [1000.0])

    def test_new_season_gets_its_own_row(self):
        db.get_account("guest1")
        db.record_equity("guest1", 1000.0)
        db.reset_account("guest1")
        db.record_equity("guest1", 1000.0)
        self.assertEqual(len(db.equity_history("guest1", season=2)), 1)

    def test_poller_skips_accounts_that_never_bet(self):
        self.get("/api/summary", uid="looker")
        self.bet("better")
        db.get_account("parlayer")
        db._exec("INSERT INTO parlays (user_id, stake, cost_basis, combined_mult, status, placed_at) "
                 "VALUES ('parlayer', 5, 5, 4, 'open', 1)")

        class Stop(BaseException):
            pass
        with mock.patch("time.sleep", side_effect=[None, Stop]), self.assertRaises(Stop):
            server.positions_poller()
        self.assertEqual([len(self.rows(u)) for u in ("looker", "better", "parlayer")], [0, 1, 1])


if __name__ == "__main__":
    unittest.main()
