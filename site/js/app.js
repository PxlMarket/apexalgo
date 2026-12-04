/* ApexAlgo site behaviour. No framework, no tracking. */
(function () {
  "use strict";
  const REPO = "PxlMarket/apexalgo";
  const API = "https://api.github.com/repos/" + REPO;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  const fmt = (n) => Number(n).toLocaleString("en-GB");

  /* ---------- nav ---------- */
  const nav = $(".nav");
  const onScroll = () => nav.classList.toggle("scrolled", window.scrollY > 8);
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();

  /* ---------- hero plot: every configuration the funnel tested ---------- */
  const ENTRY = { supply_demand: "Supply and demand", rsi_fade: "RSI fade", gap: "Gap", donchian: "Donchian breakout",
    ema_cross: "EMA cross", ibs: "IBS", session_orb: "Opening-range breakout" };
  const FAMILY = { us_index: "US indices", metals: "metals" };
  const GRAN = { M15: "15-minute bars", H1: "hourly bars" };
  const DIED = { profit_factor: "Failed the profit factor gate", min_trades: "Failed: too few trades",
    concentration: "Failed: profit came from a handful of trades" };

  const canvas = $("#plot"), tip = $("#plot-tip");
  let rows = [], pts = [], progress = reduced ? 1 : 0;
  const Y_MIN = 0.15, Y_MAX = 3.3;

  function layout() {
    const r = canvas.getBoundingClientRect(), dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr);
    const m = { l: 44, r: 14, t: 14, b: 30 };
    const w = r.width - m.l - m.r, h = r.height - m.t - m.b;
    const y = (pf) => m.t + h * (1 - (Math.log(pf) - Math.log(Y_MIN)) / (Math.log(Y_MAX) - Math.log(Y_MIN)));
    const x = (i) => m.l + (rows.length > 1 ? (i / (rows.length - 1)) * w : 0);
    pts = rows.map((row, i) => ({ x: x(i), y: y(row[4]), row }));
    return { dpr, m, w, h, x, y, W: r.width, H: r.height };
  }

  function draw() {
    if (!rows.length) return;
    const L = layout(), ctx = canvas.getContext("2d");
    ctx.setTransform(L.dpr, 0, 0, L.dpr, 0, 0);
    ctx.clearRect(0, 0, L.W, L.H);
    const ink = css("--ink"), graphite = css("--graphite"), grid = css("--grid"), bar = css("--bar"), dot = css("--dot");
    const small = L.W < 560;
    ctx.font = "500 12px Archivo, Arial, sans-serif";

    // grid and y ticks
    [0.25, 0.5, 1, 2, 3].forEach((t) => {
      const yy = Math.round(L.y(t)) + 0.5;
      ctx.strokeStyle = grid; ctx.lineWidth = 1; ctx.setLineDash(t === 1 ? [4, 4] : []);
      ctx.beginPath(); ctx.moveTo(L.m.l, yy); ctx.lineTo(L.W - L.m.r, yy); ctx.stroke();
      ctx.fillStyle = graphite; ctx.textAlign = "right"; ctx.textBaseline = "middle";
      ctx.fillText(t.toString(), L.m.l - 8, yy);
    });
    ctx.setLineDash([]);
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic";
    ctx.fillStyle = graphite;
    ctx.fillText("profit factor", L.m.l, L.H - 8);
    ctx.textAlign = "right";
    ctx.fillText("in the order tested", L.W - L.m.r, L.H - 8);
    ctx.fillText("break-even", L.W - L.m.r, L.y(1) - 6);

    // the gate
    const gy = Math.round(L.y(1.25)) + 0.5;
    ctx.strokeStyle = bar; ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(L.m.l, gy); ctx.lineTo(L.m.l + (L.W - L.m.l - L.m.r) * Math.min(1, progress * 1.6), gy); ctx.stroke();
    ctx.fillStyle = bar; ctx.textAlign = "left"; ctx.font = "600 13px Archivo, Arial, sans-serif";
    if (progress > 0.3) ctx.fillText("The first gate, profit factor 1.25", L.m.l + 6, gy - 8);

    // dots, revealed in the order they were tested
    const shown = Math.floor(pts.length * progress), rad = small ? 2 : 2.6;
    for (let i = 0; i < shown; i++) {
      const p = pts[i], hollow = p.row[5] === "min_trades";
      ctx.beginPath(); ctx.arc(p.x, p.y, hollow ? rad + 0.8 : rad, 0, Math.PI * 2);
      if (hollow) { ctx.strokeStyle = ink; ctx.lineWidth = 1.4; ctx.stroke(); }
      else { ctx.fillStyle = "rgba(" + dot + "," + (p.row[4] >= 1 ? 0.85 : 0.42) + ")"; ctx.fill(); }
    }

    // note on the only dots above the gate, once everything is drawn
    if (progress >= 1) {
      const above = pts.filter((p) => p.row[4] >= 1.25);
      if (above.length) {
        const ax = Math.min(...above.map((p) => p.x)), ay = Math.min(...above.map((p) => p.y));
        ctx.fillStyle = ink; ctx.textAlign = "right"; ctx.font = "600 13px Archivo, Arial, sans-serif";
        ctx.fillText(above.length + " above the gate, 7 trades each", ax - 12, ay + 4);
      }
    }
  }

  function animate() {
    if (reduced) { progress = 1; draw(); return; }
    const t0 = performance.now(), dur = 2400;
    const step = (t) => {
      const k = Math.min(1, (t - t0) / dur);
      progress = 1 - Math.pow(1 - k, 2.2);
      draw();
      if (k < 1) requestAnimationFrame(step); else { progress = 1; draw(); }
    };
    requestAnimationFrame(step);
  }

  function nearest(ev) {
    const r = canvas.getBoundingClientRect(), mx = ev.clientX - r.left, my = ev.clientY - r.top;
    let best = null, bd = 14 * 14;
    for (const p of pts) { const d = (p.x - mx) ** 2 + (p.y - my) ** 2; if (d < bd) { bd = d; best = p; } }
    return best;
  }
  function showTip(ev) {
    if (progress < 1) return;
    const p = nearest(ev);
    if (!p) { tip.hidden = true; return; }
    const [entry, fam, gran, trades, pf, died] = p.row;
    tip.innerHTML = "";
    [(ENTRY[entry] || entry) + " on " + (FAMILY[fam] || fam) + ", " + (GRAN[gran] || gran),
     "Profit factor " + pf.toFixed(3) + " from " + fmt(trades) + " trades", DIED[died] || died]
      .forEach((line) => { const d = document.createElement("div"); d.textContent = line; tip.appendChild(d); });
    tip.style.left = Math.min(Math.max(p.x, 130), canvas.clientWidth - 130) + "px";
    tip.style.top = p.y + "px";
    tip.hidden = false;
  }
  canvas.addEventListener("pointermove", showTip);
  canvas.addEventListener("pointerdown", showTip);
  canvas.addEventListener("pointerleave", () => { tip.hidden = true; });

  fetch("data/hypotheses.json").then((r) => r.json()).then((d) => {
    rows = d.rows;
    const io = new IntersectionObserver((es) => { if (es[0].isIntersecting) { io.disconnect(); animate(); } });
    io.observe(canvas);
  }).catch(() => { canvas.replaceWith(Object.assign(document.createElement("p"), { textContent: "The plot data did not load. It is in data/hypotheses.json in the repository." })); });

  let rt;
  window.addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(() => { draw(); drawLuck(); }, 120); });
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { draw(); drawLuck(); });
  requestAnimationFrame(() => $(".hero-copy").classList.add("in"));

  /* ---------- timeline progress ---------- */
  const tl = $("#timeline"), items = $$("#timeline li");
  function onTimeline() {
    const r = tl.getBoundingClientRect(), mid = window.innerHeight * 0.6;
    const p = Math.max(0, Math.min(1, (mid - r.top) / r.height));
    tl.style.setProperty("--progress", p.toFixed(4));
    items.forEach((li) => li.classList.toggle("reached", li.getBoundingClientRect().top + 8 < mid));
  }
  window.addEventListener("scroll", onTimeline, { passive: true });
  onTimeline();

  /* ---------- bug bars: before and after ---------- */
  const fill = (bug) => {
    const max = +bug.dataset.max;
    $(".b-before", bug).style.width = (100 * +bug.dataset.before / max) + "%";
    $(".b-after", bug).style.width = (100 * +bug.dataset.after / max) + "%";
  };
  if (reduced || !("IntersectionObserver" in window)) $$(".bug").forEach(fill);
  else {
    const bio = new IntersectionObserver((es) => es.forEach((e) => { if (e.isIntersecting) { fill(e.target); bio.unobserve(e.target); } }), { threshold: 0.4 });
    $$(".bug").forEach((b) => bio.observe(b));
  }

  /* ---------- the luck bar ---------- */
  const SHARPE = 0.1181, SKEW = 3.639, KURT = 30.675;
  const T = { min: 2, max: 20000 }, N = { min: 30, max: 5000 };
  const toVal = (v, s) => 1000 * Math.log(v / s.min) / Math.log(s.max / s.min);
  const fromVal = (v, s) => Math.round(s.min * Math.pow(s.max / s.min, v / 1000));
  const trialsEl = $("#trials"), tradesEl = $("#trades");
  trialsEl.step = "any"; tradesEl.step = "any";
  trialsEl.value = toVal(1148, T); tradesEl.value = toVal(176, N);
  const svg = $("#luck-svg"), NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, text) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); if (text != null) e.textContent = text; svg.appendChild(e); return e; };

  function drawLuck() {
    const trials = fromVal(+trialsEl.value, T), trades = fromVal(+tradesEl.value, N);
    const bar = Luck.luckBar(trials, trades), d = Luck.dsr(SHARPE, trials, trades, SKEW, KURT);
    $("#trials-out").textContent = fmt(trials);
    $("#trades-out").textContent = fmt(trades);
    $("#bar-out").textContent = bar.toFixed(3);
    const dsrOut = $("#dsr-out");
    dsrOut.textContent = d.toFixed(3);
    dsrOut.className = d > 0.95 ? "ok" : "bad";
    const need = Luck.tradesNeeded(SHARPE, trials, SKEW, KURT, 0.95);
    $("#verdict-out").textContent = d > 0.95
      ? "At these numbers the funding result would pass."
      : "It fails. With " + fmt(trials) + " ideas tested, a Sharpe of 0.118 needs about " +
        (isFinite(need) ? fmt(need) : "an impossible number of") + " trades to clear the bar. The real result had 176.";

    // chart: the bar against the number of ideas tested, at the chosen trade count
    svg.innerHTML = "";
    const W = 600, H = 380, m = { l: 52, r: 18, t: 18, b: 44 };
    const xs = (n) => m.l + (W - m.l - m.r) * Math.log(n / T.min) / Math.log(T.max / T.min);
    const yMax = Math.max(0.35, Luck.luckBar(T.max, trades) * 1.1, SHARPE * 1.4);
    const ys = (v) => m.t + (H - m.t - m.b) * (1 - v / yMax);
    el("line", { class: "axis", x1: m.l, x2: W - m.r, y1: ys(0), y2: ys(0) });
    [10, 100, 1000, 10000].forEach((n) => el("text", { class: "tick", x: xs(n), y: H - m.b + 20, "text-anchor": "middle" }, fmt(n)));
    el("text", { class: "tick", x: m.l, y: H - 6 }, "ideas tested");
    const step = yMax > 0.6 ? 0.2 : 0.1;
    for (let v = 0; v <= yMax + 1e-9; v += step) {
      el("line", { class: "axis", x1: m.l - 4, x2: m.l, y1: ys(v), y2: ys(v) });
      el("text", { class: "tick", x: m.l - 8, y: ys(v) + 4, "text-anchor": "end" }, v.toFixed(1));
    }
    let dpath = "";
    for (let i = 0; i <= 120; i++) {
      const n = T.min * Math.pow(T.max / T.min, i / 120);
      dpath += (i ? "L" : "M") + xs(n).toFixed(1) + "," + ys(Luck.luckBar(n, trades)).toFixed(1);
    }
    el("path", { class: "curve", d: dpath });
    el("line", { class: "sharpe", x1: m.l, x2: W - m.r, y1: ys(SHARPE), y2: ys(SHARPE) });
    el("text", { class: "lbl", x: W - m.r, y: ys(SHARPE) + 20, "text-anchor": "end" }, "Funding: 0.118 per trade");
    el("text", { class: "lbl lbl-bar", x: W - m.r, y: ys(Luck.luckBar(T.max, trades)) - 10, "text-anchor": "end" }, "Best expected from luck");
    el("line", { class: "axis", x1: xs(trials), x2: xs(trials), y1: ys(0), y2: ys(bar), "stroke-dasharray": "3 4" });
    el("circle", { class: "marker", cx: xs(trials), cy: ys(bar), r: 6 });
  }
  trialsEl.addEventListener("input", drawLuck);
  tradesEl.addEventListener("input", drawLuck);
  drawLuck();

  /* ---------- the numbers ---------- */
  fetch("data/stats.json").then((r) => r.json()).then((s) => {
    $$("[data-r]").forEach((e) => { e.textContent = fmt(s.research[e.dataset.r]); });
    $$("[data-c]").forEach((e) => { e.textContent = s.closest[e.dataset.c].toFixed(3); });
    const L = s.live, f = {
      strategy: L.strategy, trades: fmt(L.trades), profit_factor: L.profit_factor.toFixed(2),
      win_rate_pct: L.win_rate_pct + "%", return_pct: (L.return_pct > 0 ? "+" : "") + L.return_pct.toFixed(2) + "%",
      note: "Snapshot from " + new Date(L.snapshot).toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" }) +
        ", " + L.account + ", updated by hand. " + L.rule
    };
    $$("[data-l]").forEach((e) => { e.textContent = f[e.dataset.l]; });
    const ret = $('[data-l="return_pct"]'); if (ret) ret.className = L.return_pct < 0 ? "bad" : "";
  }).catch(() => {});

  const setStat = (k, v, cls) => $$('[data-stat="' + k + '"]').forEach((e) => { e.textContent = v; if (cls) e.className = (e.className.replace(/\b(ok|bad)\b/g, "") + " " + cls).trim(); });
  const ago = (iso) => {
    const days = Math.floor((Date.now() - new Date(iso)) / 864e5);
    return days <= 0 ? "today" : days === 1 ? "yesterday" : days + " days ago";
  };
  function cached(url, withLink) {
    const key = "gh:" + url;
    try { const c = JSON.parse(sessionStorage.getItem(key)); if (c && Date.now() - c.t < 6e5) return Promise.resolve(c.v); } catch (e) { /* storage blocked */ }
    return fetch(url, { headers: { Accept: "application/vnd.github+json" } }).then((r) => {
      if (!r.ok) throw new Error(r.status);
      return r.json().then((j) => {
        const v = withLink ? { j, link: r.headers.get("Link") } : j;
        try { sessionStorage.setItem(key, JSON.stringify({ t: Date.now(), v })); } catch (e) { /* storage blocked */ }
        return v;
      });
    });
  }
  cached(API).then((r) => {
    setStat("stars", fmt(r.stargazers_count)); setStat("forks", fmt(r.forks_count));
    setStat("watchers", fmt(r.subscribers_count)); setStat("issues", fmt(r.open_issues_count));
    setStat("pushed", ago(r.pushed_at));
  }).catch(() => ["stars", "forks", "watchers", "issues", "pushed"].forEach((k) => setStat(k, k === "stars" ? "" : "unavailable")));
  cached(API + "/commits?per_page=1", true).then(({ j, link }) => {
    const m = link && link.match(/[?&]page=(\d+)>;\s*rel="last"/);
    setStat("commits", m ? fmt(+m[1]) : fmt(j.length));
  }).catch(() => setStat("commits", "unavailable"));
  cached(API + "/actions/workflows/tests.yml/runs?per_page=1&branch=main").then((r) => {
    const run = r.workflow_runs && r.workflow_runs[0];
    if (!run) return setStat("tests", "no runs yet");
    if (run.status !== "completed") return setStat("tests", "running");
    setStat("tests", run.conclusion === "success" ? "passing" : "failing", run.conclusion === "success" ? "ok" : "bad");
  }).catch(() => setStat("tests", "unavailable"));

  /* ---------- copy and share ---------- */
  const flash = (btn, text) => { const old = btn.textContent; btn.textContent = text; setTimeout(() => { btn.textContent = old; }, 1800); };
  $("#copy").addEventListener("click", (e) => {
    navigator.clipboard.writeText($("#cmd").innerText).then(() => flash(e.target, "Copied"), () => flash(e.target, "Select and copy"));
  });
  $("#share").addEventListener("click", (e) => {
    const data = { title: document.title, url: location.href.split("#")[0] };
    if (navigator.share) navigator.share(data).catch(() => {});
    else navigator.clipboard.writeText(data.url).then(() => flash(e.target, "Link copied"), () => flash(e.target, "Copy the address bar"));
  });
})();
