"use strict";
/*
 * Social layer — Community (leaderboard + live feed), public profiles, a profile
 * editor, and a reusable comments thread. Uses the shared NRB runtime.
 */
(function () {
  const NRB = window.NRB;
  const { fmt, odds, icon, el } = NRB;

  const pct = (v) => (v == null ? "—" : (v * 100).toFixed(0) + "%");
  const roiPct = (v) => (v == null ? "—" : (v >= 0 ? "+" : "") + (v * 100).toFixed(1) + "%");
  const handleLink = (h) =>
    (h && h.toLowerCase() !== "anonymous")
      ? `<a class="so-handle" data-handle="${fmt.esc(h)}">${fmt.esc(h)}</a>`
      : `<span class="muted">anonymous</span>`;

  // ---- a public bet card (feed + profile) ---------------------------------
  function betCard(b) {
    const market = b.title || b.ticker;
    // the actual outcome the user backed (team / candidate / "No"), not just Yes/No
    const pick = b.outcome_name || (b.side === "no" ? "No" : "Yes");
    let res = "";
    if (b.status === "settled" && !b.result) {   // a tie or cancelled game
      res = `<span class="so-res">Settled ${fmt.signed(b.realized_pnl)}</span>`;
    } else if (b.status === "settled") {
      const won = b.result === b.side;
      res = `<span class="so-res ${won ? "pos" : "neg"}">${won ? "Won" : "Lost"} ${fmt.signed(b.realized_pnl)}</span>`;
    } else if (b.status === "closed") {
      res = `<span class="so-res">Closed ${fmt.signed(b.realized_pnl)}</span>`;
    } else {
      res = `<span class="so-res open">Open</span>`;
    }
    const card = el(`<div class="so-bet card"></div>`);
    card.innerHTML = `
      <div class="so-bet-top">
        ${handleLink(b.handle)}
        <span class="muted so-ago">${fmt.timeAgo(b.placed_at)}</span>
      </div>
      <div class="so-bet-mid">
        <span class="badge ${b.side === "no" ? "no" : "yes"}">${fmt.esc(pick)}</span>
        <a class="so-mkt" data-ticker="${fmt.esc(b.ticker)}">${fmt.esc(market)}</a>
      </div>
      <div class="so-bet-foot">
        <span class="tnum">${fmt.usd(b.stake)} @ ${odds.multStr(b.avg_price)}</span>
        ${res}
        <button class="so-like ${b.liked ? "on" : ""}" data-type="bet" data-id="${b.id}">
          ▲ <span class="so-like-n">${b.likes || 0}</span>
        </button>
      </div>`;
    card.querySelector(".so-mkt").addEventListener("click", () => NRB.openMarket(b.ticker));
    const hl = card.querySelector(".so-handle");
    if (hl) hl.addEventListener("click", () => NRB.go("user", { handle: b.handle }));
    wireLike(card.querySelector(".so-like"));
    return card;
  }

  // ---- like buttons -------------------------------------------------------
  function wireLike(btn) {
    if (!btn) return;
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      if (!NRB.auth.isLoggedIn()) { NRB.authUI.open("login"); return; }
      const nEl = btn.querySelector(".so-like-n");
      const on = btn.classList.toggle("on");
      let n = parseInt(nEl.textContent, 10) || 0;
      nEl.textContent = on ? n + 1 : Math.max(0, n - 1);
      try {
        await NRB.api("/api/reactions", { method: "POST",
          body: { target_type: btn.dataset.type, target_id: btn.dataset.id } });
      } catch (e) { /* best-effort optimistic */ }
    });
  }

  // ---- reusable comments thread ------------------------------------------
  NRB.social = NRB.social || {};
  NRB.social.mountThread = function (host, thread, ctx) {
    const wrap = el(`<section class="so-thread card"></section>`);
    wrap.innerHTML = `
      <div class="so-thread-head">
        <h3>Discussion</h3><span class="so-count muted" id="so-c-count"></span>
      </div>
      <div class="so-composer" id="so-composer"></div>
      <div class="so-comments" id="so-comments">
        <div class="skeleton" style="height:60px"></div>
      </div>`;
    host.appendChild(wrap);
    renderComposer(wrap, thread, ctx || {});
    loadComments(wrap, thread);
  };

  function renderComposer(wrap, thread, ctx) {
    ctx = ctx || {};
    const box = wrap.querySelector("#so-composer");
    if (!NRB.auth.isLoggedIn()) {
      box.innerHTML = `<button class="btn btn-block" id="so-login">Log in to join the discussion</button>`;
      box.querySelector("#so-login").addEventListener("click", () => NRB.authUI.open("login"));
      return;
    }
    if (!NRB.auth.display()) {
      box.innerHTML = `<div class="so-need-handle muted">Set a display name to comment. <a id="so-go-comm">Set it up →</a></div>`;
      box.querySelector("#so-go-comm").addEventListener("click", () => NRB.go("community"));
      return;
    }
    box.innerHTML = `
      <textarea id="so-input" class="so-input" rows="2" maxlength="1000" placeholder="Share your read on this market…"></textarea>
      <div class="so-composer-foot">
        <span class="muted so-as">as ${fmt.esc(NRB.auth.display())}</span>
        <button class="btn btn-primary" id="so-post">Post</button>
      </div>`;
    const post = box.querySelector("#so-post");
    const input = box.querySelector("#so-input");
    post.addEventListener("click", async () => {
      const body = (input.value || "").trim();
      if (!body) return;
      post.disabled = true;
      const game = (typeof ctx.gameState === "function") ? ctx.gameState() : null;
      try {
        const r = await NRB.api("/api/comments", { method: "POST",
          body: { thread, body, ticker: ctx.ticker, title: ctx.title, game } });
        if (r && r.ok) { input.value = ""; loadComments(wrap, thread); }
        else NRB.toast((r && r.error) || "Couldn't post.");
      } catch (e) { NRB.toast("Couldn't post."); }
      finally { post.disabled = false; }
    });
  }

  async function loadComments(wrap, thread) {
    const list = wrap.querySelector("#so-comments");
    let data;
    try { data = await NRB.api("/api/comments?thread=" + encodeURIComponent(thread)); }
    catch (e) { list.innerHTML = `<p class="muted">Couldn't load comments.</p>`; return; }
    const comments = (data && data.comments) || [];
    const cnt = wrap.querySelector("#so-c-count");
    if (cnt) cnt.textContent = comments.length ? comments.length : "";
    if (!comments.length) {
      list.innerHTML = `<p class="muted so-empty">No comments yet. Start the discussion.</p>`;
      return;
    }
    list.innerHTML = "";
    comments.forEach((c) => list.appendChild(commentRow(c, wrap, thread)));
  }

  function commentRow(c, wrap, thread) {
    const row = el(`<div class="so-comment"></div>`);
    row.innerHTML = `
      <div class="so-comment-head">
        ${handleLink(c.handle)}
        <span class="muted so-ago">${fmt.timeAgo(c.created_at)}</span>
      </div>
      ${c.game_state ? `<div class="so-gtag" title="Live score when posted">${fmt.esc(c.game_state)}</div>` : ""}
      <div class="so-comment-body">${fmt.esc(c.body)}</div>
      <div class="so-comment-foot">
        <button class="so-like ${c.liked ? "on" : ""}" data-type="comment" data-id="${c.id}">▲ <span class="so-like-n">${c.likes || 0}</span></button>
        ${c.can_delete ? `<button class="so-cbtn" data-act="del">Delete</button>` : ""}
        ${!c.mine ? `<button class="so-cbtn" data-act="report">Report</button>` : ""}
      </div>`;
    const hl = row.querySelector(".so-handle");
    if (hl) hl.addEventListener("click", () => NRB.go("user", { handle: c.handle }));
    wireLike(row.querySelector(".so-like"));
    const del = row.querySelector('[data-act="del"]');
    if (del) del.addEventListener("click", async () => {
      const ok = await NRB.sheet.confirm({
        title: "Delete this comment?", confirmText: "Delete", danger: true,
      });
      if (!ok) return;
      await NRB.api("/api/comments/" + c.id + "/delete", { method: "POST" });
      loadComments(wrap, thread);
    });
    const rep = row.querySelector('[data-act="report"]');
    if (rep) rep.addEventListener("click", async () => {
      const reason = await NRB.sheet.text({
        title: "Report this comment", placeholder: "Reason (optional)",
        maxlength: 300, confirmText: "Report",
      });
      if (reason === null) return;
      await NRB.api("/api/comments/" + c.id + "/report", { method: "POST", body: { reason } });
      NRB.toast("Reported. Thanks — we'll review it.");
    });
    return row;
  }

  // ---- Community view (profile editor + leaderboard + feed) ---------------
  // While the community is small we mix every bet + comment into one chronological
  // "Live" feed (separate All-bets / All-comments tabs only kick in past this many
  // total posts, when the firehose is worth splitting).
  const LIVE_THRESHOLD = 25;

  NRB.views.community = {
    tab: null,
    async mount(container) {
      container.innerHTML = `
        <div class="so-page">
          <div class="so-pagehead">
            <h1>Community</h1>
            <p class="muted">See who's actually calling it right — and join the conversation.</p>
          </div>
          <div id="so-profile-card"></div>
          <div class="so-tabs" id="so-tabs"></div>
          <div id="so-tabbody"><div class="skeleton" style="height:200px"></div></div>
        </div>`;
      this.renderProfileCard(container);

      // Pull the global activity once to size the UI (and feed the combined view).
      let bets = [], comments = [];
      try {
        const [f, c] = await Promise.all([
          NRB.api("/api/feed").catch(() => ({ bets: [] })),
          NRB.api("/api/comments/all").catch(() => ({ comments: [] })),
        ]);
        bets = (f && f.bets) || [];
        comments = (c && c.comments) || [];
      } catch (e) { /* fall through with empties */ }
      this._cache = { bets, comments };

      const lowVolume = bets.length + comments.length <= LIVE_THRESHOLD;
      const tabs = lowVolume
        ? [["live", "Live"], ["leaderboard", "Leaderboard"]]
        : [["leaderboard", "Leaderboard"], ["feed", "All bets"], ["comments", "All comments"]];
      if (!this.tab || !tabs.some((t) => t[0] === this.tab)) this.tab = tabs[0][0];

      const bar = container.querySelector("#so-tabs");
      bar.innerHTML = tabs.map(([k, label]) =>
        `<button class="so-tab" data-tab="${k}">${label}</button>`).join("");
      bar.querySelectorAll(".so-tab").forEach((t) =>
        t.addEventListener("click", () => { this.tab = t.dataset.tab; this.renderTabs(container); }));
      this.renderTabs(container);
    },

    renderTabs(container) {
      container.querySelectorAll(".so-tab").forEach((t) =>
        t.classList.toggle("active", t.dataset.tab === this.tab));
      const body = container.querySelector("#so-tabbody");
      if (this.tab === "live") renderLive(body, this._cache || { bets: [], comments: [] });
      else if (this.tab === "feed") loadFeed(body);
      else if (this.tab === "comments") loadAllComments(body);
      else loadLeaderboard(body);
    },

    renderProfileCard(container) {
      const host = container.querySelector("#so-profile-card");
      if (!host) return;
      // Logged out -> invite to join.
      if (!NRB.auth.isLoggedIn()) {
        host.innerHTML = `<div class="card so-profile-cta">
          <p>Log in or create an account to appear on the leaderboard and join the discussion.</p>
          <button class="btn btn-primary" id="so-cta-login">Create account / Sign in</button></div>`;
        host.querySelector("#so-cta-login").addEventListener("click", () => NRB.authUI.open("login"));
        return;
      }
      // Logged in WITHOUT a display name -> one-line prompt to set it (in settings).
      if (!NRB.auth.display()) {
        host.innerHTML = `<div class="card so-profile-cta">
          <p>Set a display name to post and appear on the community.</p>
          <button class="btn btn-primary" id="so-set-name">Set display name</button></div>`;
        host.querySelector("#so-set-name").addEventListener("click", () => NRB.authUI.open("profile"));
        return;
      }
      // Has a display name -> no editor box (manage it in Account → Profile & privacy).
      host.innerHTML = "";
    },
  };

  async function loadLeaderboard(body) {
    body.innerHTML = `<div class="skeleton" style="height:200px"></div>`;
    let data;
    try { data = await NRB.api("/api/leaderboard"); }
    catch (e) { body.innerHTML = `<p class="muted">Couldn't load the leaderboard.</p>`; return; }
    const leaders = (data && data.leaders) || [];
    if (!leaders.length) {
      body.innerHTML = `<div class="card so-empty-card"><p class="muted">No ranked forecasters yet — be the first. Make your profile public and grade a few bets.</p></div>`;
      return;
    }
    let sort = "roi";
    const render = () => {
      const sorted = [...leaders].sort((a, b) => {
        if (sort === "acc") return (a.brier ?? 9) - (b.brier ?? 9);       // lower Brier better
        if (sort === "net") return (b.net || 0) - (a.net || 0);
        return (b.roi ?? -9) - (a.roi ?? -9);
      });
      body.innerHTML = `
        <div class="so-lb-sorts">
          <button data-s="roi">ROI</button><button data-s="acc">Accuracy</button><button data-s="net">Net P&amp;L</button>
        </div>
        <div class="card so-lb">
          <table class="so-lb-table">
            <thead><tr><th>#</th><th>Forecaster</th><th class="tnum">Record ${NRB.help("record")}</th>
              <th class="tnum">ROI ${NRB.help("roi")}</th><th class="tnum">Win% ${NRB.help("win_rate")}</th><th class="tnum">Brier ${NRB.help("brier")}</th><th class="tnum">Net ${NRB.help("net_pnl")}</th></tr></thead>
            <tbody>${sorted.map((l, i) => `
              <tr>
                <td class="so-rank">${i + 1}</td>
                <td>${handleLink(l.handle)}${l.bio ? `<div class="so-lb-bio muted">${fmt.esc(l.bio)}</div>` : ""}</td>
                <td class="tnum">${l.wins}-${l.losses}</td>
                <td class="tnum ${fmt.cls(l.roi)}">${roiPct(l.roi)}</td>
                <td class="tnum">${pct(l.win_rate)}</td>
                <td class="tnum">${l.brier == null ? "—" : l.brier.toFixed(3)}</td>
                <td class="tnum ${fmt.cls(l.net)}">${fmt.signed(l.net)}</td>
              </tr>`).join("")}</tbody>
          </table>
        </div>`;
      body.querySelectorAll(".so-lb-sorts button").forEach((b) => {
        b.classList.toggle("active", b.dataset.s === sort);
        b.addEventListener("click", () => { sort = b.dataset.s; render(); });
      });
      body.querySelectorAll(".so-handle").forEach((a) =>
        a.addEventListener("click", () => NRB.go("user", { handle: a.dataset.handle })));
    };
    render();
  }

  // Combined chronological feed of bets + comments (small-community "Live" view).
  function renderLive(body, cache) {
    const items = [];
    (cache.bets || []).forEach((b) =>
      items.push({ t: b.placed_at || 0, kind: "bet", data: b }));
    (cache.comments || []).forEach((c) =>
      items.push({ t: c.created_at || 0, kind: "comment", data: c }));
    items.sort((a, b) => b.t - a.t);
    if (!items.length) {
      body.innerHTML = `<div class="card so-empty-card"><p class="muted">No activity yet. Place a bet, or open a market and start the discussion.</p></div>`;
      return;
    }
    body.innerHTML = `<div class="so-feed"></div>`;
    const feed = body.querySelector(".so-feed");
    items.forEach((it) =>
      feed.appendChild(it.kind === "bet" ? betCard(it.data) : globalCommentCard(it.data)));
  }

  async function loadFeed(body) {
    body.innerHTML = `<div class="skeleton" style="height:200px"></div>`;
    let data;
    try { data = await NRB.api("/api/feed"); }
    catch (e) { body.innerHTML = `<p class="muted">Couldn't load the feed.</p>`; return; }
    const bets = (data && data.bets) || [];
    if (!bets.length) {
      body.innerHTML = `<div class="card so-empty-card"><p class="muted">No public bets yet. Share one of yours from Your Activity to kick it off.</p></div>`;
      return;
    }
    body.innerHTML = `<div class="so-feed"></div>`;
    const feed = body.querySelector(".so-feed");
    bets.forEach((b) => feed.appendChild(betCard(b)));
  }

  async function loadAllComments(body) {
    body.innerHTML = `<div class="skeleton" style="height:200px"></div>`;
    let data;
    try { data = await NRB.api("/api/comments/all"); }
    catch (e) { body.innerHTML = `<p class="muted">Couldn't load comments.</p>`; return; }
    const comments = (data && data.comments) || [];
    if (!comments.length) {
      body.innerHTML = `<div class="card so-empty-card"><p class="muted">No comments yet. Open any market and start the discussion.</p></div>`;
      return;
    }
    body.innerHTML = `<div class="so-feed"></div>`;
    const list = body.querySelector(".so-feed");
    comments.forEach((c) => list.appendChild(globalCommentCard(c)));
  }

  function globalCommentCard(c) {
    const card = el(`<div class="so-bet card"></div>`);
    const onMkt = c.ref_ticker
      ? `<a class="so-mkt" data-ticker="${fmt.esc(c.ref_ticker)}">on ${fmt.esc(c.ref_title || c.ref_ticker)}</a>`
      : `<span class="muted">on a market</span>`;
    card.innerHTML = `
      <div class="so-bet-top">
        ${handleLink(c.handle)}
        <span class="muted so-ago">${fmt.timeAgo(c.created_at)}</span>
      </div>
      ${c.game_state ? `<div class="so-gtag" title="Live score when posted">${fmt.esc(c.game_state)}</div>` : ""}
      <div class="so-gc-body">${fmt.esc(c.body)}</div>
      <div class="so-bet-foot">
        ${onMkt}
        <button class="so-like ${c.liked ? "on" : ""}" data-type="comment" data-id="${c.id}">▲ <span class="so-like-n">${c.likes || 0}</span></button>
      </div>`;
    const mk = card.querySelector(".so-mkt");
    if (mk) mk.addEventListener("click", () => NRB.openMarket(c.ref_ticker));
    const hl = card.querySelector(".so-handle");
    if (hl) hl.addEventListener("click", () => NRB.go("user", { handle: c.handle }));
    wireLike(card.querySelector(".so-like"));
    return card;
  }

  // ---- public profile view ------------------------------------------------
  NRB.views.user = {
    async mount(container, params) {
      const handle = params && params.handle;
      container.innerHTML = `<div class="so-page"><div class="skeleton" style="height:220px"></div></div>`;
      if (!handle) { container.innerHTML = `<div class="so-page"><p class="muted">No profile.</p></div>`; return; }
      let p;
      try { p = await NRB.api("/api/u/" + encodeURIComponent(handle)); }
      catch (e) { p = null; }
      if (!p || p.error) {
        container.innerHTML = `<div class="so-page"><div class="card"><p class="muted">That profile is private or doesn't exist.</p></div></div>`;
        return;
      }
      const s = p.stats || {};
      const streak = (s.recent_results || []).map((r) =>
        `<span class="so-pip ${r ? "win" : "loss"}">${r ? "W" : "L"}</span>`).join("");
      const page = el(`<div class="so-page"></div>`);
      page.innerHTML = `
        <div class="so-profile card">
          <div class="so-profile-id">
            <div class="so-avatar">${fmt.esc((p.handle || "?").slice(0, 2).toUpperCase())}</div>
            <div>
              <h1>${fmt.esc(p.handle)}</h1>
              ${p.bio ? `<p class="muted">${fmt.esc(p.bio)}</p>` : ""}
            </div>
          </div>
          <div class="so-stats">
            <div class="so-stat"><label>Record ${NRB.help("record")}</label><span class="tnum">${s.wins || 0}-${s.losses || 0}</span></div>
            <div class="so-stat"><label>ROI ${NRB.help("roi")}</label><span class="tnum ${fmt.cls(s.roi)}">${roiPct(s.roi)}</span></div>
            <div class="so-stat"><label>Win rate ${NRB.help("win_rate")}</label><span class="tnum">${pct(s.win_rate)}</span></div>
            <div class="so-stat"><label>Brier ${NRB.help("brier")}</label><span class="tnum">${s.brier == null ? "—" : s.brier.toFixed(3)}</span></div>
            <div class="so-stat"><label>Net P&amp;L ${NRB.help("net_pnl")}</label><span class="tnum ${fmt.cls(s.net)}">${fmt.signed(s.net)}</span></div>
          </div>
          ${streak ? `<div class="so-streak"><label class="muted">Recent</label>${streak}</div>` : ""}
        </div>
        <h2 class="section-title">Public bets</h2>
        <div class="so-feed" id="so-userbets"></div>`;
      container.innerHTML = "";
      container.appendChild(page);
      const ub = page.querySelector("#so-userbets");
      const bets = p.bets || [];
      if (!bets.length) ub.innerHTML = `<p class="muted">No public bets shared yet.</p>`;
      else bets.forEach((b) => ub.appendChild(betCard(b)));
    },
  };
})();
