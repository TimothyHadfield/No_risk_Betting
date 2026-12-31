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
import urllib.parse
from unittest import mock

# never the production database, whatever the shell has set. NRB_TEST_DATABASE_URL runs
# the same tests on Postgres; every test empties it, so only this machine's is accepted.
os.environ.pop("DATABASE_URL", None)
PG = os.environ.get("NRB_TEST_DATABASE_URL")
if PG:
    if urllib.parse.urlsplit(PG).hostname not in ("localhost", "127.0.0.1"):
        sys.exit("NRB_TEST_DATABASE_URL must be on this machine: the tests empty the database.")
    os.environ["DATABASE_URL"] = PG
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
        if PG:
            c = db.psycopg2.connect(PG)
            c.cursor().execute("SET lock_timeout = '10s'; DROP SCHEMA public CASCADE; CREATE SCHEMA public")
            c.commit()
            c.close()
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


class TwoAtOnce(ServerCase):
    """Both requests read the balance before either one lowers it."""

    def both(self, send):
        gate, real = threading.Barrier(2), db.get_account

        def slow_read(uid):
            acct = real(uid)
            try:
                gate.wait(1)
            except threading.BrokenBarrierError:
                pass
            return acct
        out = []
        with mock.patch.object(db, "get_account", slow_read):
            ts = [threading.Thread(target=lambda: out.append(send()[0])) for _ in range(2)]
            for t in ts:
                t.start()
            for t in ts:
                t.join()
        return sorted(out)

    def test_bets(self):
        self.assertEqual(self.both(lambda: self.bet(contracts=1000)), [200, 400])
        self.assertAlmostEqual(self.balance(), 1000 - 517.5)
        self.assertEqual(len(db.list_bets("guest1")), 1)

    def test_parlays(self):
        self.add("KXNBAGAME-27JAN04ATLPHI-PHI", "Philadelphia")
        legs = [{"ticker": t, "side": "yes"} for t in (DEN, "KXNBAGAME-27JAN04ATLPHI-PHI")]
        self.assertEqual(self.both(lambda: self.post(
            "/api/parlays", {"stake": 600, "legs": legs}, uid="guest1")), [200, 400])
        self.assertAlmostEqual(self.balance(), 400)
        self.assertEqual([len(p["legs"]) for p in db.list_parlays("guest1")], [2])

    def test_whole_balance_can_be_bet(self):
        self.add("KXNBAGAME-27JAN04ATLPHI-PHI", "Philadelphia")
        legs = [{"ticker": t, "side": "yes"} for t in (DEN, "KXNBAGAME-27JAN04ATLPHI-PHI")]
        self.assertEqual(self.post("/api/parlays", {"stake": 1000, "legs": legs}, uid="guest1")[0], 200)
        self.assertEqual(self.balance(), 0)

    def test_too_expensive_says_why(self):
        status, r = self.bet(contracts=5000)
        self.assertEqual(status, 400)
        self.assertEqual((r["error"], r["balance"]), ("Insufficient virtual balance.", 1000))

    def test_a_failed_save_costs_nothing(self):
        self.balance()
        with self.assertRaises(KeyError):
            db.place_bet("guest1", {"cost_basis": 100.0})
        with self.assertRaises(KeyError):
            db.place_parlay("guest1", 100.0, 100.0, 4.0, [{}])
        db.get_account("guest2")   # commits whatever was left open
        self.assertEqual(self.balance(), 1000)
        self.assertEqual(db.list_parlays("guest1"), [])


class BrowserId(ServerCase):
    def signup(self, uid="guest1"):
        status, r = self.post("/api/auth/signup", {
            "login": "claude-test", "password": "old-pass", "display": "Test Person"}, uid=uid)
        self.assertEqual((status, r["user_id"]), (200, uid))
        return r["token"]

    def test_registered_id_without_a_session_is_refused(self):
        bet_id = self.bet()[1]["bet"]["id"]
        token = self.signup()
        self.assertEqual(len(self.get("/api/bets", uid="guest1", token=token)[1]["bets"]), 1)
        status, r = self.post("/api/auth/password",
                              {"current": "old-pass", "password": "new-pass"}, uid="guest1", token=token)
        self.assertEqual(status, 200)
        for path, send in (("/api/bets", self.get), ("/api/summary", self.get),
                           ("/api/notifications", self.get),
                           ("/api/bets/%d/close" % bet_id, self.post),
                           ("/api/account/reset", self.post)):
            for old in (None, token):
                with self.subTest(path=path, old_session=bool(old)):
                    status, got = send(path, uid="guest1", token=old)
                    self.assertEqual((status, got.get("login_required")), (401, True))
        self.assertEqual(db.get_bet(bet_id)["status"], "open")
        self.assertEqual(self.get("/api/bets", uid="guest1", token=r["token"])[0], 200)

    def test_can_sign_in_again_from_that_browser(self):
        self.signup()
        status, r = self.post("/api/auth/login", {"login": "claude-test", "password": "old-pass"}, uid="guest1")
        self.assertEqual((status, r["user_id"]), (200, "guest1"))

    def test_guests_keep_working(self):
        self.assertEqual(self.bet()[0], 200)
        self.assertEqual(len(self.get("/api/bets", uid="guest1")[1]["bets"]), 1)
        # an old session that no longer exists doesn't lock a guest out either
        self.assertEqual(self.get("/api/summary", uid="guest1", token="gone")[0], 200)
        self.assertEqual(self.get("/api/summary")[0], 200)


class PrivateBets(ServerCase):
    def test_private_bets_are_not_on_the_profile(self):
        self.bet()
        token = self.post("/api/auth/signup", {"login": "claude-test", "password": "old-pass",
                                               "display": "Tester"}, uid="guest1")[1]["token"]

        def profile(private):
            self.post("/api/me/profile", {"is_public": True, "bets_private": private}, token=token)
            status, r = self.get("/api/u/Tester")
            self.assertEqual(status, 200)
            return len(r["bets"]), len(self.get("/api/feed")[1]["bets"])
        self.assertEqual(profile(False), (1, 1))
        self.assertEqual(profile(True), (0, 0))
        self.assertEqual(profile(False), (1, 1))


class ArchivedMarkets(ServerCase):
    """Kalshi moves old settled markets from /markets/ to /historical/markets/."""

    def archive(self, ticker, name, result):
        del self.markets[ticker]
        self.archived[ticker] = raw_market(ticker, name, result=result)
        server._mkt_cache.clear()

    def test_bet_settles_and_pays_once(self):
        self.bet(contracts=100)
        before = self.balance()
        self.archive(DEN, "Denver", "yes")
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 1)
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 0)
        self.assertAlmostEqual(self.balance(), before + 100)

    def test_parlay_settles_and_pays_once(self):
        other = "KXNBAGAME-27JAN04ATLPHI-PHI"
        self.add(other, "Philadelphia")
        self.post("/api/parlays", {"stake": 10, "legs": [
            {"ticker": DEN, "side": "yes"}, {"ticker": other, "side": "yes"}]}, uid="guest1")
        self.archive(DEN, "Denver", "yes")
        self.archive(other, "Philadelphia", "yes")
        for _ in range(2):
            server.settle_parlays_if_resolved()
        self.assertAlmostEqual(self.balance(), 990 + 40)

    def test_only_a_404_asks_the_archive(self):
        self.bet()
        server._mkt_cache.clear()
        for trouble in (TimeoutError(), urllib.error.HTTPError("x", 503, "busy", {}, None)):
            self.markets[DEN], self.asked = trouble, []
            self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 0)
            self.assertFalse([p for p in self.asked if p.startswith("/historical/")])

    def test_an_archived_market_cannot_be_bet(self):
        self.bet()
        self.archive(DEN, "Denver", "yes")
        self.archived[DEN]["yes_ask_dollars"] = "0.5000"
        self.post("/api/settle", uid="guest1")
        self.assertEqual(self.bet()[0], 404)


class OutcomeLabel(ServerCase):
    """The public feed shows this text, so a sender can't choose it freely."""
    TOTAL, SPREAD = "KXNFLTOTAL-27JAN03DENNE-41", "KXNFLSPREAD-27JAN03DENNE-DEN7"

    def label(self, sent, **kw):
        body = {} if sent is None else {"outcome_name": sent}
        status, r = self.bet(**dict(kw, **body))
        self.assertEqual(status, 200)
        return r["bet"]["outcome_name"]

    def test_free_text_is_ignored(self):
        for sent in ("Buy now at evil.example", "Over 99.5 points", "New England", 7, ["x"], "x" * 500):
            self.assertEqual(self.label(sent), "Denver")
        # Kalshi names the backed team on both sides; a No bet isn't on Denver
        self.assertEqual(self.label("Denver", side="no"), "No")
        self.assertEqual(self.label(None, side="no"), "No")

    def test_labels_the_app_sends_are_kept(self):
        self.add(self.TOTAL, "Over 41.5 points", strike=41.5, title="Full Game: over 41.5 points scored?")
        self.add(self.SPREAD, "Denver wins by over 7 points", strike=7, title="Denver wins by over 7 points?")
        for ticker, side, text in (
                (DEN, "yes", "Denver"), (DEN, "no", "No"),
                (DEN, "yes", "Denver \u2014 Yes"), (DEN, "no", "Denver \u2014 No"),
                (self.TOTAL, "yes", "Over 41.5 points"), (self.TOTAL, "no", "Under 41.5 points"),
                (self.SPREAD, "yes", "Denver to win by 7+"), (self.SPREAD, "no", "Denver not to win by 7+")):
            with self.subTest(text=text):
                self.assertEqual(self.label(text, ticker=ticker, side=side), text)

    def test_a_total_says_under_even_when_the_text_is_wrong(self):
        self.add(self.TOTAL, "Over 41.5 points", strike=41.5)
        self.assertEqual(self.label("junk", ticker=self.TOTAL, side="no"), "Under 41.5 points")


class LoginLimit(ServerCase):
    def tries(self, n, password="wrong", login="claude-test", start=0):
        return [self.post("/api/auth/login", {"login": login, "password": password},
                          headers={"X-Forwarded-For": "10.0.0.%d" % (start + i)})[0] for i in range(n)]

    def test_one_name_from_many_addresses(self):
        db.create_user("claude-test", "right-pass")
        with mock.patch.object(db, "_PBKDF2_ROUNDS", 1):   # speed only
            db.set_password(db.user_id_by_login("claude-test"), "right-pass")
            got = self.tries(30)
            self.assertEqual(got[:20], [401] * 20)
            self.assertEqual(got[-3:], [429] * 3)
            self.assertEqual(self.tries(1, login="someone-else"), [401])

    def test_good_logins_never_count(self):
        with mock.patch.object(db, "_PBKDF2_ROUNDS", 1):
            db.create_user("claude-test", "right-pass")
            self.assertEqual(self.tries(40, "right-pass"), [200] * 40)


class ChosenResult(ServerCase):
    def place(self):
        other = "KXNBAGAME-27JAN04ATLPHI-PHI"
        self.add(other, "Philadelphia")
        bet = self.bet(contracts=100)[1]["bet"]["id"]
        parlay = self.post("/api/parlays", {"stake": 10, "legs": [
            {"ticker": DEN, "side": "yes"}, {"ticker": other, "side": "yes"}]}, uid="guest1")[1]["parlay"]["id"]
        return "/api/bets/%d/force_settle" % bet, "/api/parlays/%d/force_settle" % parlay

    def test_refused_on_the_live_site(self):
        bet, parlay = self.place()
        before = self.balance()
        self.assertEqual(self.post(bet, {"result": "yes"}, uid="guest1")[0], 403)
        self.assertEqual(self.post(parlay, {"result": "win"}, uid="guest1")[0], 403)
        self.assertEqual(self.balance(), before)
        self.assertEqual(len(db.list_bets("guest1", "open") + db.list_parlays("guest1", "open")), 2)

    def test_works_with_the_demo_switch(self):
        bet, parlay = self.place()
        with mock.patch.object(server, "DEMO", True):
            self.assertEqual(self.post(bet, {"result": "yes"}, uid="guest1")[0], 200)
            self.assertEqual(self.post(parlay, {"result": "win"}, uid="guest1")[0], 200)


class OnePickPerGame(ServerCase):
    TOTAL = "KXNFLTOTAL-27JAN04HOUGB-"

    def parlay(self, *tickers):
        for t in tickers:
            self.add(t, t)
        status, r = self.post("/api/parlays", {
            "stake": 10, "legs": [{"ticker": t, "side": "yes"} for t in tickers]}, uid="guest1")
        return status, r.get("error")

    def test_same_game_is_refused(self):
        for legs in (
                (self.TOTAL + "5", self.TOTAL + "6"),                         # over 5.5 and over 6.5
                (DEN, NE),                                                    # both teams
                ("KXNFLGAME-27JAN04HOUGB-GB", self.TOTAL + "45"),             # winner and total
                ("KXNFLSPREAD-27JAN04HOUGB-GB3", self.TOTAL + "45"),
                ("KXNFLGAME-27JAN04HOUGB-GB", "KXNFLANYTD-27JAN04HOUGB-GBJJACOBS8"),
                ("KXATPMATCH-27JAN01HURKYM-HUR", "KXATPSETWINNER-27JAN01HURKYM-1-HUR")):
            with self.subTest(legs=legs):
                self.assertEqual(self.parlay(*legs), (400, "Pick one bet per game in a parlay."))
        self.assertEqual(self.balance(), 1000)

    def test_two_answers_to_one_question_say_so(self):
        for legs in (("KXNFLMVP-27-LJAC", "KXNFLMVP-27-JALL"),
                     ("KXSTATELEGGA-28NOV07HD12-R", "KXSTATELEGGA-28NOV07HD12-D")):
            with self.subTest(legs=legs):
                self.assertEqual(self.parlay(*legs), (400, "Pick one answer per question in a parlay."))
        self.assertEqual(self.balance(), 1000)

    def test_different_games_still_work(self):
        for legs in (
                (DEN, "KXNFLGAME-27JAN04HOUGB-GB"),
                ("KXNBAGAME-27JAN04BOSPHI-PHI", "KXNHLGAME-27JAN04BOSPHI-PHI"),   # two sports, same cities
                ("KXNFLMVP-27-LJAC", "KXSB-27-BUF"),
                ("KXSTATELEGGA-28NOV07HD12-R", "KXSTATELEGPA-28NOV07HD12-R"),     # not games at all
                (DEN,"KXNFLGAME-27JAN10DENNE-DEN")):
            with self.subTest(legs=legs):
                self.assertEqual(self.parlay(*legs), (200, None))

    def test_one_already_placed_still_settles(self):
        legs = [{"ticker": t, "event_ticker": self.TOTAL[:-1], "title": "Total", "outcome_name": "Over",
                 "side": "yes", "entry_price": 0.5, "mult": 2.0} for t in (self.TOTAL + "5", self.TOTAL + "6")]
        self.assertTrue(db.place_parlay("guest1", 10, 10, 4.0, legs))
        for lg in legs:
            self.add(lg["ticker"], "Over", result="yes")
        server.settle_parlays_if_resolved()
        self.assertAlmostEqual(self.balance(), 990 + 40)


class WholeRound(ServerCase):
    """Every kind of request that touches money or a login, on whichever database runs."""

    def test_which_database(self):
        self.assertEqual(db.USE_PG, bool(PG))
        if PG:
            print("\nPostgres", db._query_one("SHOW server_version")["server_version"])

    def test_sell(self):
        bet_id = self.bet(contracts=100)[1]["bet"]["id"]
        before = self.balance()
        status, r = self.post("/api/bets/%d/close" % bet_id, uid="guest1")
        self.assertEqual((status, r["proceeds"], r["bet"]["status"]), (200, 48.25, "closed"))
        self.assertEqual(self.post("/api/bets/%d/close" % bet_id, uid="guest1")[0], 404)
        self.assertAlmostEqual(self.balance(), before + 48.25)

    def test_settle_both_ways_and_the_pages_after_it(self):
        self.bet(contracts=100)
        self.bet(contracts=100, side="no")
        before = self.balance()
        self.add(DEN, "Denver", result="yes")
        server._mkt_cache.clear()
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 2)
        self.assertAlmostEqual(self.balance(), before + 100)
        db.record_equity("guest1", self.balance())
        for path in ("/api/account", "/api/summary", "/api/bets", "/api/parlays", "/api/analytics",
                     "/api/seasons", "/api/leaderboard", "/api/feed", "/api/notifications", "/api/alerts"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path, uid="guest1")[0], 200)

    def test_account_from_sign_up_to_deletion(self):
        self.bet()
        who = {"login": "claude-test", "password": "old-pass", "display": "Tester"}
        status, r = self.post("/api/auth/signup", who, uid="guest1")
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/api/auth/signup", who, uid="guest2")[0], 409)
        self.assertEqual(self.post("/api/auth/login", dict(who, password="nope"), uid="guest2")[0], 401)
        token = self.post("/api/auth/login", who, uid="guest2")[1]["token"]
        self.assertEqual(len(self.get("/api/bets", token=token)[1]["bets"]), 1)
        status, r = self.post("/api/auth/recover", {
            "login": "claude-test", "code": r["recovery_code"], "password": "new-pass"}, uid="guest2")
        self.assertEqual(status, 200)
        self.assertEqual(self.post("/api/auth/login", dict(who, password="new-pass"), uid="guest2")[0], 200)
        self.assertEqual(self.post("/api/account/reset", token=r["token"])[0], 200)
        status, r = self.post("/api/auth/delete", {"password": "new-pass"}, token=r["token"])
        self.assertEqual(status, 200)
        self.assertEqual(db._query("SELECT * FROM bets"), [])

    @unittest.skipUnless(PG, "Postgres only")
    def test_a_dropped_connection_is_reopened(self):
        """The free Postgres closes idle connections; the next request must still work, once."""
        other = "KXNBAGAME-27JAN04ATLPHI-PHI"
        self.add(other, "Philadelphia")
        self.bet()
        legs = [{"ticker": t, "side": "yes"} for t in (DEN, other)]
        for send in (lambda: self.bet(),
                     lambda: self.post("/api/parlays", {"stake": 10, "legs": legs}, uid="guest1")):
            before = self.balance()
            # drop it at the worst moment: right as the bet is being paid for
            real = db._take

            def cut(uid, cost, _once=[]):
                if not _once:
                    _once.append(1)
                    pid = db._conn.get_backend_pid() if hasattr(db._conn, "get_backend_pid") \
                        else db._conn.info.backend_pid
                    c = db.psycopg2.connect(PG)
                    c.cursor().execute("SELECT pg_terminate_backend(%s)", (pid,))
                    c.close()
                return real(uid, cost)
            with mock.patch.object(db, "_take", cut):
                self.assertEqual(send()[0], 200)
            self.assertLess(self.balance(), before)
        self.assertEqual((len(db.list_bets("guest1")), len(db.list_parlays("guest1"))), (2, 1))


class DecidedMarket(ServerCase):
    """Copied from real settled markets: every bid is 0, a tie is result "scalar" at 0.5000
    (KXNFLGAME-26DEC20BALPIT) and a cancelled match its fair price (KXATPMATCH-26NOV12FRIRUN)."""
    OTHER = "KXNBAGAME-27JAN04ATLPHI-PHI"

    def decide(self, ticker, result, value=None, status="finalized"):
        self.markets[ticker].update(
            status=status, result=result, settlement_value_dollars=value,
            yes_bid_dollars="0.0000", no_bid_dollars="0.0000", yes_ask_dollars="1.0000", no_ask_dollars="1.0000")
        server._mkt_cache.clear()

    def test_a_winner_cannot_be_sold_for_nothing(self):
        bet_id = self.bet(contracts=100)[1]["bet"]["id"]
        before = self.balance()
        for status, result in (("closed", ""), ("determined", "yes"), ("finalized", "yes")):
            with self.subTest(status=status):
                self.decide(DEN, result, status=status)
                code, r = self.post("/api/bets/%d/close" % bet_id, uid="guest1")
                self.assertEqual((code, r.get("error")),
                                 (400, "This market is closed. Your bet will settle by itself soon."))
                self.assertEqual(db.get_bet(bet_id)["status"], "open")
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 1)
        self.assertAlmostEqual(self.balance(), before + 100)

    def test_a_tie_pays_half_on_both_sides(self):
        self.bet(contracts=100)
        self.bet(contracts=100, side="no")
        before = self.balance()
        self.decide(DEN, "scalar", "0.5000")
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 2)
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 0)
        self.assertAlmostEqual(self.balance(), before + 100)
        bet = db.list_bets("guest1")[0]
        self.assertEqual((bet["status"], bet["result"], bet["payout"]), ("settled", None, 50))

    def test_a_cancelled_match_pays_its_fair_price(self):
        self.bet(contracts=100)
        self.bet(contracts=100, side="no")
        self.decide(DEN, "scalar", "0.6600")
        self.post("/api/settle", uid="guest1")
        self.assertEqual({b["side"]: b["payout"] for b in db.list_bets("guest1")}, {"yes": 66, "no": 34})

    def test_no_value_yet_means_wait(self):
        self.bet()
        for value in (None, "", "7.0000"):
            self.decide(DEN, "scalar", value)
            self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 0)

    def test_a_tie_is_neither_a_win_nor_a_loss(self):
        self.add(self.OTHER, "Philadelphia")
        self.bet(user_prob=0.7)
        self.bet(ticker=self.OTHER, user_prob=0.7)
        self.decide(DEN, "scalar", "0.5000")
        self.decide(self.OTHER, "yes", "1.0000")
        self.assertEqual(self.post("/api/settle", uid="guest1")[1]["settled"], 2)
        r = self.get("/api/analytics", uid="guest1")[1]
        self.assertEqual((r["win_rate"], r["n_scored"], r["recent_results"], r["forecast"]["n"]), (1.0, 1, [1], 1))

    def parlay(self):
        self.add(self.OTHER, "Philadelphia")
        self.assertEqual(self.post("/api/parlays", {"stake": 10, "legs": [
            {"ticker": DEN, "side": "yes"}, {"ticker": self.OTHER, "side": "no"}]}, uid="guest1")[0], 200)

    def test_a_tied_leg_multiplies_a_parlay_by_its_value(self):
        self.parlay()
        self.decide(DEN, "scalar", "0.5000")
        server.settle_parlays_if_resolved()
        self.assertEqual(db.list_parlays("guest1")[0]["status"], "open")   # the other leg still plays
        self.decide(self.OTHER, "no", "0.0000")
        for _ in range(2):
            server.settle_parlays_if_resolved()
        self.assertAlmostEqual(self.balance(), 990 + 10 * 4 * 0.5)
        p = db.list_parlays("guest1")[0]
        self.assertEqual((p["status"], p["payout"], [l["status"] for l in p["legs"]]), ("settled", 20, ["tied", "won"]))

    def test_a_lost_leg_still_loses_a_parlay_with_a_tie(self):
        self.parlay()
        self.decide(DEN, "scalar", "0.5000")
        self.decide(self.OTHER, "yes", "1.0000")
        server.settle_parlays_if_resolved()
        self.assertEqual((self.balance(), db.list_parlays("guest1")[0]["payout"]), (990, 0))


if __name__ == "__main__":
    unittest.main()
