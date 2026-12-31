// Login behavior of util.js without a browser: the real file runs against a tiny fake page
// and a fake server.   node --test tests/util.test.mjs
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import vm from "node:vm";

const code = readFileSync(new URL("../util.js", import.meta.url), "utf8");

function page(saved, answer) {
  const element = () => {
    const names = new Set(), on = {};
    return { on, dataset: {}, style: {}, value: "", textContent: "", innerHTML: "", disabled: false,
      classList: { add: (c) => names.add(c), remove: (c) => names.delete(c), contains: (c) => names.has(c),
        toggle: (c, f) => ((f === undefined ? !names.has(c) : f) ? names.add(c) : names.delete(c)) },
      addEventListener: (e, f) => { on[e] = f; }, setAttribute() {}, focus() {}, remove() {},
      querySelector: () => null, querySelectorAll: () => [], appendChild() {} };
  };
  const ids = {}, ready = [], store = new Map(Object.entries(saved)), sent = [];
  const $ = (id) => (ids[id] ||= element());
  $("auth-modal").classList.add("hidden");
  const document = { getElementById: $, documentElement: element(), body: element(), createElement: element,
    querySelector: () => null, querySelectorAll: () => [], addEventListener() {} };
  const window = { addEventListener: (e, f) => { if (e === "DOMContentLoaded") ready.push(f); },
    matchMedia: () => ({ matches: true }), history: { pushState() {}, replaceState() {}, state: null }, scrollTo() {} };
  const localStorage = { getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)), removeItem: (k) => store.delete(k) };
  const fetch = async (path, o) => {
    const rec = { path, method: o.method || "GET", uid: o.headers["X-User-Id"], token: o.headers["X-Session-Token"] || "" };
    sent.push(rec);
    await new Promise((r) => setTimeout(r, 1));
    return { json: async () => answer(rec) };
  };
  vm.runInNewContext(code, { window, document, localStorage, fetch, console, performance, setTimeout: (f) => { f(); }, clearTimeout() {},
    requestAnimationFrame: (f) => f(1e9), crypto: undefined });
  ready.forEach((f) => f());
  return { NRB: window.NRB, $, store, sent, open: () => !$("auth-modal").classList.contains("hidden") };
}

test("an ended login leads to the sign-in box, once, and the page goes on as a guest", async () => {
  const refused = { error: "Please log in again.", login_required: true };
  const p = page({ nrb_uid: "acct", nrb_token: "old", nrb_login: "tim", nrb_display: "Tim" }, (r) =>
    r.path === "/api/auth/me" ? { logged_in: false } : r.uid === "acct" ? refused : { balance: 1000, bets: [] });
  let asked = 0;
  const real = p.NRB.auth.expired;
  p.NRB.auth.expired = (m) => { asked++; real && real(m); };
  const got = await Promise.all(["/api/summary", "/api/bets", "/api/parlays"].map((u) => p.NRB.api(u)));
  assert.deepEqual(got.map((g) => g.balance), [1000, 1000, 1000]);
  assert.equal(asked, 1);
  assert.ok(p.open());
  assert.equal(p.$("auth-title").textContent, "Log in");
  assert.equal(p.$("auth-error").textContent, "Please log in again.");
  assert.equal(p.$("hdr-account").textContent, "Create account / Sign in");
  assert.ok(!p.store.has("nrb_token") && !p.store.has("nrb_display"));
  assert.notEqual(p.store.get("nrb_uid"), "acct");
});

test("a bet refused by an ended login is not placed again as a guest", async () => {
  const p = page({ nrb_uid: "acct", nrb_token: "old" }, (r) =>
    r.uid === "acct" && r.method === "POST" ? { error: "Please log in again.", login_required: true } : { ok: true });
  const got = await p.NRB.api("/api/bets", { method: "POST", body: { ticker: "X" } });
  assert.equal(got.error, "Please log in again.");
  assert.equal(p.sent.filter((r) => r.method === "POST").length, 1);
  assert.ok(p.open());
});

test("a guest is never asked to sign in", async () => {
  const p = page({ nrb_uid: "guest1" }, () => ({ balance: 1000 }));
  assert.equal((await p.NRB.api("/api/summary")).balance, 1000);
  assert.ok(!p.open());
  assert.equal(p.store.get("nrb_uid"), "guest1");
});
