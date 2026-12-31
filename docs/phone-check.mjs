// Phone and Back-button checks. Starts its own server on a throwaway database (real Kalshi odds,
// no real accounts or bets), runs Safari's engine at iPhone size, then stops both.
//   node docs/phone-check.mjs [app folder] [screenshot folder]      (needs Playwright: PW=<folder with node_modules>)
import { spawn } from "node:child_process";
import { createRequire } from "node:module";
import { homedir, tmpdir } from "node:os";
import { mkdtempSync } from "node:fs";
import { join, resolve } from "node:path";
const pw = createRequire(join(process.env.PW || join(homedir(), ".claude/tools"), "x.js"))("playwright");
const app = resolve(process.argv[2] || "."), shots = process.argv[3], PORT = 8797;
const env = { ...process.env, PORT, HOST: "127.0.0.1", NRB_DB: join(mkdtempSync(join(tmpdir(), "nrb-")), "t.db"), PYTHONDONTWRITEBYTECODE: "1" };
delete env.DATABASE_URL; delete env.BREVO_API_KEY;
const server = spawn("python", ["server.py"], { cwd: app, env, stdio: "ignore" });
let browser, n = 0, bad = 0;
const ok = (c, m) => { n++; if (!c) bad++; console.log(c ? "ok  " : "FAIL", m); };
const url = `http://127.0.0.1:${PORT}/`;
try {
  for (let i = 0; i < 60; i++) { try { if ((await fetch(url + "healthz")).ok) break; } catch {} await new Promise((r) => setTimeout(r, 500)); }
  browser = await pw.webkit.launch({ headless: true });
  for (const [size, opts] of [["phone", pw.devices["iPhone 15"]], ["laptop", { viewport: { width: 1440, height: 900 } }]]) {
    const ctx = await browser.newContext({ ...opts, serviceWorkers: "block" });
    await ctx.addInitScript(() => { try { localStorage.setItem("nrb_onboarded", "1"); } catch {} });   // about:blank has no storage
    const page = await ctx.newPage(), errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const shot = (name) => shots && page.screenshot({ path: join(shots, `nrb-${name}-${size}.png`) });
    const view = () => page.evaluate(() => window.NRB ? document.body.dataset.view : "left the site").catch(() => "left the site");
    const back = async () => { await page.goBack({ timeout: 4000 }).catch(() => {}); await page.waitForTimeout(500); return view(); };
    const nav = size === "phone" ? ".tab" : ".topnav-tab";
    await page.goto("about:blank"); await page.goto(url);
    await page.waitForSelector(".box-add, .nrb-box, .outcome, [data-ticker]", { timeout: 60000 });
    await page.waitForTimeout(800);
    await shot("home");
    const btn = await page.evaluate(() => { const b = document.getElementById("hdr-account"); return { inner: b.clientWidth, text: b.scrollWidth, right: b.getBoundingClientRect().right, tabs: getComputedStyle(document.getElementById("topnav")).display }; });
    ok(btn.inner >= btn.text && btn.inner > 100, `${size}: sign-in button shows all its words (${btn.inner} of ${btn.text}px)`);
    ok((btn.tabs === "none") === (size === "phone"), `${size}: top tabs ${btn.tabs}`);
    ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${size}: no sideways scroll`);

    const tickers = await page.evaluate(() => [...new Set([...document.querySelectorAll("[data-ticker]")].map((e) => e.dataset.ticker))].slice(0, 12));
    // Back from a tab, and from a market
    await page.click(`${nav}[data-go=community]`); ok(await view() === "community", `${size}: Community opens`);
    ok(await back() === "browse", `${size}: Back from Community goes to Markets (${await view()})`);
    if (await view() !== "browse") { await page.goto(url); await page.waitForTimeout(1500); }
    await page.evaluate((t) => NRB.openMarket(t), tickers[0]); await page.waitForSelector("#d-back", { timeout: 20000 });
    ok(await back() === "browse", `${size}: Back from a market goes to Markets (${await view()})`);
    if (await view() !== "browse") { await page.goto(url); await page.waitForTimeout(1500); }

    // the slip: every control in it can be tapped, on Markets and on a market (which has its own bottom bar)
    await page.evaluate((ts) => { let k = 0; for (const t of ts) if (k < 2 && NRB.slip.add({ ticker: t, side: "yes", name: "Team " + (k + 1), price: 0.5, eventTitle: "Check" })) k++; }, tickers);
    await page.waitForTimeout(4000);   // the "Added to slip" toast fades by itself
    for (const where of ["Markets", "a market"]) {
      if (where === "a market") { await page.evaluate((t) => NRB.openMarket(t), tickers[0]); await page.waitForSelector("#d-back"); await page.waitForTimeout(1500); }
      await page.click("#slip-fab");
      await page.waitForFunction(() => document.getElementById("slip-panel").getBoundingClientRect().right <= innerWidth + 1); await page.waitForTimeout(300);   // slid in
      const hit = await page.evaluate(() => ["#slip-place", "#slip-clear", ".slip-note"].map((s) => {
        const e = document.querySelector(s), r = e.getBoundingClientRect(), t = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
        return e === t ? "" : `${s} is under ${t && (t.closest("[id]") || t).id}`; }).filter(Boolean));
      ok(!hit.length, `${size}: slip on ${where}: nothing covered ${hit}`);
      if (where === "Markets") await shot("slip");
      await page.evaluate(() => document.getElementById("slip-x").click()); await page.waitForTimeout(300);
    }
    // market > bet page > Back > Back, then the in-page arrows leave no extra steps behind
    if (await view() === "detail") {
      await page.evaluate((t) => NRB.go("bet", { ticker: t[1], side: "yes", price: 0.5, name: "Pick", returnTicker: t[1] }), tickers);
      await page.waitForSelector("#bet-back");
      ok(await back() === "detail" && await page.evaluate(() => NRB.current.params.ticker) === tickers[1], `${size}: Back from the bet page reopens the picked outcome`);
      await page.evaluate((t) => NRB.go("bet", { ticker: t[1], side: "yes", price: 0.5, name: "Pick", returnTicker: t[1] }), tickers);
      await page.click("#bet-back"); await page.waitForTimeout(600);
      ok(await view() === "detail", `${size}: the bet page's arrow goes to the market`);
      await page.click("#slip-fab"); await page.waitForTimeout(300);
      ok(await back() === "browse" && !await page.evaluate(() => document.querySelector(".slip-panel.open")), `${size}: one Back from there is Markets, slip closed (${await view()})`);
      await page.evaluate(() => { NRB.go("browse"); NRB.go("browse"); });
      ok(await back() !== "browse", `${size}: Back from the first page still leaves the site`);
    } else ok(false, `${size}: market page`);
    ok(!errors.length, `${size}: no page errors ${errors}`);
    await ctx.close();
  }
} catch (e) { ok(false, "crashed: " + e.message); }
finally { if (browser) await browser.close(); server.kill(); }
console.log(`${n} checks, ${bad} failed`);
process.exit(bad ? 1 : 0);
