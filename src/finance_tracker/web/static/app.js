const POLL_MS = 3000;
const DAY = 864e5;
const $ = (id) => document.getElementById(id);
const state = {
  data: null,
  month: null,
  stamp: null,
  port: null,
  screen: "home",
  ibjaFailed: false,
  offline: false,
  syncLog: null,
  sort: { key: "date", dir: -1 },
  cats: {},
  letters: {},
  catFilter: null,
  rows: [],
  sel: -1,
  fresh: new Set(),
  scope: "all",
  budCur: -1,
  lotCur: -1,
  focus: {},
  trend: null,
  pp: null,
  pal: { items: [], i: 0 },
};
const SORT_DEFAULT = {
  date: -1,
  payee: 1,
  category: 1,
  out: -1,
  in: -1,
  balance: -1,
};
const NOW_PARTS = ["BANK", "LIQUID"];
const TYPE_ABBR = {
  EQUITY: "EQ",
  LIQUID: "LIQ",
  DEBT: "DEBT",
  STOCKS: "STK",
  BONDS: "BND",
  GOLD: "GOLD",
  OTHER: "OTH",
};
const MONTHS = [
  "jan",
  "feb",
  "mar",
  "apr",
  "may",
  "jun",
  "jul",
  "aug",
  "sep",
  "oct",
  "nov",
  "dec",
];
// series colors come from the CSS tokens (--bank, --liquid, ...), so they live in one place
const CSS = getComputedStyle(document.documentElement);
const COLORS = Object.fromEntries(
  ["BANK", "LIQUID", "DEBT", "EQUITY", "STOCKS", "BONDS", "GOLD", "OTHER"].map(
    (k) => [k, CSS.getPropertyValue("--" + k.toLowerCase()).trim()],
  ),
);
const color = (k) => COLORS[k] || COLORS.OTHER;

// ---------- screens ----------
// hints: [keys, label, action?]; a hint with an action is also a button in the footer.
// help: extra keys listed in the ? overlay for that screen.
const SCREENS = {
  home: {
    hints: [
      ["2-5", "screens"],
      ["a", "available", () => focusSection("a")],
      ["t", "long term", () => focusSection("t")],
      ["s", "sync", () => sync()],
      ["?", "help", () => openHelp()],
    ],
    help: [
      ["a", "available now"],
      ["t", "long term"],
    ],
  },
  reserves: {
    hints: [
      ["p", "period", () => openPP()],
      ["← →", "month"],
      ["b", "bank", () => focusSection("b")],
      ["l", "liquid", () => focusSection("l")],
      ["ctrl k", "command", () => openPalette()],
    ],
    help: [
      ["p", "pick a period"],
      ["← →", "previous / next month"],
      ["b", "bank"],
      ["l", "liquid fund"],
    ],
  },
  budget: {
    hints: [
      ["p", "period", () => openPP()],
      ["← →", "month"],
      ["j k", "category"],
      ["enter", "open in ledger"],
    ],
    help: [
      ["p", "pick a period"],
      ["← →", "previous / next month"],
      ["w", "where it went"],
      ["c", "by category"],
      ["j k", "move between categories"],
      ["enter", "open the category in the ledger"],
    ],
  },
  wealth: {
    hints: [
      ["f", "funds", () => focusSection("f")],
      ["g", "gold", () => focusSection("g")],
      ["r", "rate", () => refreshRate()],
      ["+", "add gold", () => openGoldForm()],
      ["x", "delete lot", () => deleteLot()],
    ],
    help: [
      ["f", "funds"],
      ["g", "gold"],
      ["j k", "move between gold lots"],
      ["r", "refresh the IBJA rate"],
      ["+", "add a gold purchase"],
      ["x", "delete the picked lot (press twice)"],
    ],
  },
  ledger: {
    hints: [
      ["j k", "move"],
      ["c", "categorize", () => focusPanel()],
      ["r", "to review", () => setCatFilter("__review")],
      ["/", "payee", () => $("filter").focus()],
      ["p", "period", () => openPP()],
    ],
    help: [
      ["j k", "move"],
      ["c  enter", "categorize the row"],
      ["a  o", "in the panel: all from payee / only this one"],
      ["letter", "in the panel: pick that category"],
      ["r", "only rows to review"],
      ["/", "filter by payee"],
      ["p", "pick a period"],
      ["← →", "previous / next month"],
      ["l", "ledger"],
      ["esc", "leave the panel · clear filters"],
    ],
  },
};
const ORDER = Object.keys(SCREENS);
const OLD_HASH = { overview: "home", bank: "ledger", invest: "wealth" }; // bookmarks from before the redesign
const GLOBAL_KEYS = [
  ["1-5", "screens"],
  ["s", "sync gmail"],
  ["?", "this help"],
  ["ctrl k  :", "command line"],
  ["esc", "close"],
];

// ---------- formatting ----------
const money = (paise, dec = false) =>
  (paise / 100).toLocaleString("en-IN", {
    minimumFractionDigits: dec ? 2 : 0,
    maximumFractionDigits: dec ? 2 : 0,
  });
const amt = (paise) => money(paise, paise % 100 !== 0); // paise only when there are some
const rupee = (paise, dec = false) =>
  (paise < 0 ? "-" : "") + "₹" + money(Math.abs(paise), dec);
const signed = (paise) => (paise >= 0 ? "+" : "-") + money(Math.abs(paise));
const units = (q) =>
  Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const pct = (a, b) => (b ? Math.round((a / b) * 100) : 0);
const monthLabel = (ym) =>
  ym === "all"
    ? "ALL TIME"
    : new Date(ym + "-01T00:00:00")
        .toLocaleString("en-GB", { month: "short", year: "numeric" })
        .toUpperCase()
        .replace(" ", "-");
const dayLabel = (iso, withYear) =>
  new Date(iso + "T00:00:00")
    .toLocaleString(
      "en-GB",
      withYear
        ? { day: "2-digit", month: "short", year: "2-digit" }
        : { day: "2-digit", month: "short" },
    )
    .toUpperCase()
    .replaceAll(" ", "-");
const fmtDate = (iso) =>
  iso
    ? new Date(iso + "T00:00:00")
        .toLocaleString("en-GB", {
          day: "2-digit",
          month: "short",
          year: "numeric",
        })
        .toUpperCase()
        .replaceAll(" ", "-")
    : "—";
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"]/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c],
  );
const isoDay = (iso) => new Date(iso + "T00:00:00");
const today = () =>
  new Date(Date.now() - new Date().getTimezoneOffset() * 60000)
    .toISOString()
    .slice(0, 10);
const rowKey = (r) => [r.date, r.debit, r.credit, r.balance].join("|");
const catLabel = (id) =>
  state.cats[id] ? state.cats[id].label.toLowerCase() : id;
// short money for the tabs: 840, 6.1k, 63.8k, 3.64L, 1.2Cr
function short(paise) {
  const r = Math.abs(paise) / 100,
    sign = paise < 0 ? "-" : "";
  const fit = (v, d, unit) => String(parseFloat(v.toFixed(d))) + unit;
  if (r < 1e3) return sign + Math.round(r);
  if (Number((r / 1e3).toFixed(1)) < 100) return sign + fit(r / 1e3, 1, "k");
  if (Number((r / 1e5).toFixed(2)) < 100) return sign + fit(r / 1e5, 2, "L");
  return sign + fit(r / 1e7, 2, "Cr");
}
// shared pieces
const clamp = (v) => Math.max(0, Math.min(100, v));
const bar = (p, c, size = "") =>
  `<span class="bar ${size}" aria-hidden="true"><i style="--w:${clamp(p)}%;--c:${c}"></i></span>`;
const stackBar = (parts) =>
  `<span class="bar stack" aria-hidden="true">${parts
    .filter((x) => x[0] > 0)
    .map(
      ([p, c, t]) =>
        `<i style="width:${clamp(p)}%;--c:${c}" title="${esc(t)}"></i>`,
    )
    .join("")}</span>`;
const swatch = (c) =>
  `<span class="sw" aria-hidden="true" style="--c:${c}"></span>`;
const stamp = (t) => `<span class="stamp">${esc(t)}</span>`;
const total = (t, cls = "") => `<span class="total ${cls}">${t}</span>`;
const kbd = (k) => `<kbd>${esc(k)}</kbd>`;
const gainCls = (g) => (g >= 0 ? "in" : "out");

function toast(msg, bad = false) {
  const t = $("toast");
  t.textContent = msg;
  t.classList.toggle("bad", bad);
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), bad ? 5000 : 2500);
}
const post = (url) =>
  fetch(url, { method: "POST", headers: { "X-Treasury": "1" } }).then((r) =>
    r.json(),
  );
const postJSON = (url, body) =>
  fetch(url, {
    method: "POST",
    headers: { "X-Treasury": "1", "Content-Type": "application/json" },
    body: JSON.stringify(body),
  }).then((r) => r.json());

// whole portfolio (funds + gold): the wealth screen and its tab
function investTotals(p) {
  const all = p.holdings
    .map((h) => ({ cost: h.cost, value: h.value }))
    .concat(
      p.gold.lots.length ? [{ cost: p.gold.paid, value: p.gold.value }] : [],
    );
  const value = all.reduce((s, h) => s + h.value, 0);
  const complete = all.length && all.every((h) => h.cost != null);
  return {
    value,
    cost: complete ? all.reduce((s, h) => s + h.cost, 0) : null,
    n: all.length,
  };
}
const availableNow = (p) =>
  p.parts
    .filter((x) => NOW_PARTS.includes(x.label))
    .reduce((s, x) => s + x.value, 0);
// spending = money that went out in spending categories; credits (refunds, money back) never reduce it
function spendOf(m) {
  const by = {},
    n = {};
  let total = 0;
  m.ledger.forEach((r) => {
    const c = r.category && state.cats[r.category];
    if (!c || c.kind !== "spend" || !r.debit) return;
    by[r.category] = (by[r.category] || 0) + r.debit;
    n[r.category] = (n[r.category] || 0) + 1;
    total += r.debit;
  });
  const byCat = Object.keys(by)
    .map((id) => ({ id, total: by[id], n: n[id] }))
    .sort((a, b) => b.total - a.total);
  return { total, byCat };
}

// =============================== LOADING ===============================

async function load(month) {
  const res = await fetch("/api/summary" + (month ? "?month=" + month : ""));
  const data = await res.json();
  state.stamp = data.stamp;
  $("error").hidden = !data.error;
  if (data.error) {
    $("error").textContent = data.error;
    return;
  }
  const prev = state.data && state.data.month;
  const same = !!(prev && data.month && prev.id === data.month.id);
  if (!same) {
    state.sel = -1;
    state.budCur = -1;
  }
  // "new since last load": rows that appeared when the same period was loaded again
  if (same) {
    const old = new Set(prev.ledger.map(rowKey));
    data.month.ledger.forEach((r) => {
      if (!old.has(rowKey(r))) state.fresh.add(rowKey(r));
    });
  } else state.fresh = new Set();
  state.data = data;
  state.month = data.month ? data.month.id : null;
  if (data.categories && !Object.keys(state.cats).length) {
    data.categories.forEach((c) => (state.cats[c.id] = c));
    state.letters = letterMap();
  }
  render();
}

async function loadPortfolio() {
  try {
    state.port = await (await fetch("/api/portfolio")).json();
    state.stamp = state.port.stamp;
    renderTabs();
    renderScreen();
  } catch {
    /* server stopped: the footer dot shows it */
  }
}

function render() {
  renderStatus();
  renderTabs();
  renderScreen();
}
function renderScreen() {
  renderPeriod();
  ({
    home: renderHome,
    reserves: renderReserves,
    budget: renderBudget,
    wealth: renderWealth,
    ledger: renderLedger,
  })[state.screen]();
}

// the live number on each tab: available now, spent this period, investments, rows to review
function renderTabs() {
  const p = state.port,
    d = state.data,
    m = d && d.month;
  $("tv-reserves").textContent = p ? short(availableNow(p)) : "";
  $("tv-budget").textContent = m ? short(spendOf(m).total) : "";
  $("tv-wealth").textContent = p ? short(investTotals(p).value) : "";
  $("tv-ledger").textContent = m && m.review ? "·" + m.review : "";
}

// footer, right side: emails ok · failed · last sync time (date too when not today)
function renderStatus() {
  const d = state.data;
  $("status").classList.toggle("off", state.offline);
  if (!d) {
    $("syncinfo").innerHTML = state.offline
      ? `<span class="bad">offline</span>`
      : "";
    return;
  }
  const s = d.sync;
  let when = "never synced";
  if (s.last) {
    const day = s.last.slice(0, 10),
      time = s.last.slice(11, 16);
    when = day === today() ? time : `${dayLabel(day)} ${time}`;
  }
  $("syncinfo").innerHTML =
    (state.offline ? `<span class="bad">offline</span> · ` : "") +
    `${s.ok} ok` +
    (s.failed ? ` · <span class="bad">${s.failed} failed</span>` : "") +
    (s.skipped ? ` · ${s.skipped} skipped` : "") +
    ` · ${when}`;
}

function renderHints() {
  $("hints").innerHTML = SCREENS[state.screen].hints
    .map(([k, label, run], i) =>
      run
        ? `<button class="hint" data-hint="${i}">${kbd(k)}${esc(label)}</button>`
        : `<span class="hint">${kbd(k)}${esc(label)}</span>`,
    )
    .join("");
}
$("hints").onclick = (e) => {
  const b = e.target.closest("[data-hint]");
  if (b) SCREENS[state.screen].hints[Number(b.dataset.hint)][2]();
};

// =============================== 1 HOME ===============================

function renderHome() {
  const p = state.port;
  if (!p) return;
  const nw = p.net_worth,
    base = nw || 1;
  // as of the oldest input, so the label never claims fresher numbers than it has
  const dates = p.cash
    .map((c) => c.as_of)
    .concat(p.holdings.map((h) => h.price_date))
    .concat(p.gold.lots.length && p.gold.rate ? [p.gold.rate.as_of] : [])
    .filter(Boolean)
    .sort();
  $("nw-label").textContent = dates.length
    ? `NET WORTH (AS OF ${fmtDate(dates[0])})`
    : "NET WORTH";
  $("nw").innerHTML = `<span class="cur">₹</span>${money(nw)}`;
  const parts = p.parts.filter((x) => x.value);
  const group = (xs) => {
    if (!xs.length) return `<div class="empty">nothing here yet</div>`;
    const s = xs.reduce((a, x) => a + x.value, 0);
    return (
      `<div class="grp-sum"><b>₹${money(s)}</b><span class="dim">${pct(s, base)}% of net worth</span></div>` +
      xs
        .map(
          (
            x,
          ) => `<div class="part"><span>${swatch(color(x.label))}${esc(x.label.toLowerCase())}</span>
        ${bar((x.value / base) * 100, color(x.label))}<span class="v">${money(x.value)}</span><span class="p">${pct(x.value, base)}%</span></div>`,
        )
        .join("")
    );
  };
  $("home-now").innerHTML = group(
    parts.filter((x) => NOW_PARTS.includes(x.label)),
  );
  $("home-long").innerHTML = group(
    parts.filter((x) => !NOW_PARTS.includes(x.label)),
  );
}

// =============================== 2 RESERVES ===============================

function renderReserves() {
  const p = state.port;
  if (p) {
    const avail = availableNow(p),
      base = avail || 1;
    $("res-total").textContent = "₹" + money(avail);
    $("res-bank").innerHTML =
      p.cash
        .map(
          (c) => `<div class="acct">
        <span class="bal">${swatch("var(--bank)")}₹${money(c.value, true)}</span>
        <span class="dim">${esc(c.label)} · as of ${fmtDate(c.as_of)}</span>
        <span class="share">${bar((c.value / base) * 100, "var(--bank)", "sm")}<span class="dim">${pct(c.value, base)}%</span></span></div>`,
        )
        .join("") || `<div class="empty">no bank statements yet</div>`;
    $("res-liquid").innerHTML =
      p.holdings
        .filter((h) => h.category === "LIQUID")
        .map(
          (h) => `<div class="acct">
        <span class="bal">${swatch("var(--liquid)")}₹${money(h.value)}</span>
        <span class="dim">${esc(h.name)} · ${units(h.quantity)} u · ${h.price_date ? dayLabel(h.price_date) : "—"}${h.live ? "" : " (CAS)"}</span>
        <span class="share">${bar((h.value / base) * 100, "var(--liquid)", "sm")}<span class="dim">${pct(h.value, base)}%</span></span></div>`,
        )
        .join("") || `<div class="empty">no liquid fund in your CAS</div>`;
  }
  const m = state.data && state.data.month;
  renderTrend(m);
}

// one balance per day: work out which day index 0 is, or fall back to day numbers
function trendDates(m, n) {
  const ds = m.ledger.map((r) => r.date).sort();
  if (!ds.length) return null;
  const first = isoDay(ds[0]),
    last = isoDay(ds[ds.length - 1]);
  let start = null;
  if (Math.round((last - first) / DAY) + 1 === n) start = first;
  else if (m.id !== "all") {
    const ms = isoDay(m.id + "-01");
    const inMonth = new Date(ms.getFullYear(), ms.getMonth() + 1, 0).getDate();
    if (Math.round((last - ms) / DAY) + 1 === n || inMonth === n) start = ms;
  }
  return start ? (k) => new Date(start.getTime() + k * DAY) : null;
}

const TW = 900,
  TH = 150;
function renderTrend(m) {
  const b = m ? m.balances : [];
  hideTrendCursor();
  if (!b.length) {
    $("trend").innerHTML = "";
    state.trend = null;
    $("trend-title").textContent = "balance · daily";
    $("trend-kv").innerHTML =
      `<span class="dim">no balance for this period</span>`;
    return;
  }
  const n = b.length,
    lo = Math.min(...b),
    hi = Math.max(...b),
    span = hi - lo || 1;
  const x = (k) => (k / n) * TW; // day k runs from x(k) to x(k + 1)
  const y = (v) => 140 - ((v - lo) / span) * 130;
  const pts = [];
  b.forEach((v, k) => {
    pts.push(
      `${x(k).toFixed(1)},${y(v).toFixed(1)}`,
      `${x(k + 1).toFixed(1)},${y(v).toFixed(1)}`,
    );
  });
  const zero =
    lo < 0 && hi > 0
      ? `<line x1="0" x2="${TW}" y1="${y(0)}" y2="${y(0)}" style="stroke:var(--red)" stroke-opacity=".6" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>`
      : "";
  $("trend").innerHTML =
    `<line x1="0" y1="${TH - 1}" x2="${TW}" y2="${TH - 1}" style="stroke:var(--line)" vector-effect="non-scaling-stroke"/>${zero}
    <polyline points="${pts.join(" ")}" fill="none" style="stroke:var(--bank)" stroke-width="2" vector-effect="non-scaling-stroke"/>`;
  state.trend = { b, x, y, date: trendDates(m, n) };
  const end = b[n - 1];
  $("trend-title").textContent =
    `balance · daily · ${n} day${n === 1 ? "" : "s"}`;
  const st = (l, v, cls = "") =>
    `<span><span class="dim">${l}</span> <b class="${cls}">${money(v)}</b></span>`;
  $("trend-kv").innerHTML =
    st("low", lo, lo < 0 ? "out" : "") +
    st("high", hi, "in") +
    st("end", end, end < 0 ? "out" : "");
}
function hideTrendCursor() {
  ["trend-x", "trend-dot", "trend-tip"].forEach((id) => ($(id).hidden = true));
}
$("trend-wrap").onmousemove = (e) => {
  const t = state.trend;
  if (!t) return;
  const r = $("trend").getBoundingClientRect(),
    n = t.b.length;
  const k = Math.max(
    0,
    Math.min(n - 1, Math.floor(((e.clientX - r.left) / r.width) * n)),
  );
  const px = ((t.x(k) + t.x(k + 1)) / 2 / TW) * r.width,
    py = (t.y(t.b[k]) / TH) * r.height;
  const tip = $("trend-tip");
  $("trend-x").style.left = px + "px";
  Object.assign($("trend-dot").style, { left: px + "px", top: py + "px" });
  const when = t.date
    ? t
        .date(k)
        .toLocaleString("en-GB", { day: "2-digit", month: "short" })
        .toUpperCase()
        .replace(" ", "-")
    : `DAY ${k + 1}/${n}`;
  tip.innerHTML = `<span class="dim">${when}</span> <b class="${t.b[k] < 0 ? "out" : ""}">${rupee(t.b[k], true)}</b>`;
  ["trend-x", "trend-dot", "trend-tip"].forEach((id) => ($(id).hidden = false));
  tip.style.left =
    Math.max(0, Math.min(px + 10, r.width - tip.offsetWidth)) + "px";
};
$("trend-wrap").onmouseleave = hideTrendCursor;

// =============================== 3 BUDGET ===============================

function renderBudget() {
  const m = state.data && state.data.month;
  if (!m) {
    $("bud-head").innerHTML = "";
    $("bud-flow").innerHTML = $("bud-cats").innerHTML =
      `<div class="empty">no bank statements yet. press s to sync.</div>`;
    return;
  }
  const sp = m.split,
    spend = spendOf(m);
  $("bud-head").innerHTML =
    (sp.income ? "" : stamp("no income yet")) +
    `<span><span class="dim">in</span> <span class="in">₹${money(sp.income)}</span></span>` +
    `<span><span class="dim">spent</span> <span class="out">₹${money(spend.total)}</span></span>`;

  const outs = [
    [spend.total, "var(--red)", "spent"],
    [sp.invest, "var(--liquid)", "invested"],
    [sp.transfer, "var(--moved)", "moved"],
  ];
  const outTotal = outs.reduce((s, x) => s + x[0], 0);
  const scale = Math.max(sp.income, outTotal) || 1;
  const days = m.balances.length || 1;
  let html = `<div class="flowbars">
      <span class="dim">in</span>${bar((sp.income / scale) * 100, "var(--green)")}<span class="v in">${money(sp.income)}</span>
      <span class="dim">out</span>${stackBar(outs.map(([v, c, t]) => [(v / scale) * 100, c, `${t} ₹${money(v)}`]))}<span class="v"><b>${money(outTotal)}</b></span>
    </div><div class="legend">
      <span>${swatch("var(--red)")}<b>spent</b> <span class="dim">${money(spend.total / days)}/day</span></span><span class="v out">${money(spend.total)}</span>
      <span>${swatch("var(--liquid)")}<b>invested</b></span><span class="v k-invest">${money(sp.invest)}</span>
      <span>${swatch("var(--moved)")}<b>moved</b> <span class="dim">own a/c, card</span></span><span class="v">${money(sp.transfer)}</span>`;
  if (m.review)
    html += `<span class="unsorted" data-review="1" title="open the ledger with only these rows"><span>${swatch("var(--amber)")}<b>${m.review} unsorted</b> <span>· sort them</span></span>
      <span class="v">-${money(sp.unsorted_out)}${sp.unsorted_in ? ` / +${money(sp.unsorted_in)}` : ""}</span></span>`;
  html += `<span class="dim">total out</span><span class="v">${total(money(outTotal))}</span></div>`;
  $("bud-flow").innerHTML = html;

  state.budCats = spend.byCat;
  if (state.budCur >= spend.byCat.length) state.budCur = spend.byCat.length - 1;
  const tot = spend.total || 1;
  $("bud-cats").innerHTML =
    spend.byCat
      .map(
        (
          c,
          i,
        ) => `<button class="cat ${i === state.budCur ? "cur" : ""}" data-cat="${esc(c.id)}">
      <span class="top"><span><b>${esc(catLabel(c.id))}</b> <span class="dim">${c.n}</span></span>
        <span><b>${money(c.total)}</b> <span class="p">${pct(c.total, tot)}%</span></span></span>
      ${bar((c.total / tot) * 100, "var(--amber)")}</button>`,
      )
      .join("") ||
    `<div class="empty">nothing categorized as spending yet</div>`;
}
function moveBud(step) {
  const n = (state.budCats || []).length;
  if (!n) return;
  focusSection("c");
  state.budCur = Math.max(
    0,
    Math.min(
      n - 1,
      (state.budCur < 0 ? (step > 0 ? -1 : n) : state.budCur) + step,
    ),
  );
  document
    .querySelectorAll("#bud-cats .cat")
    .forEach((b, i) => b.classList.toggle("cur", i === state.budCur));
  const on = document.querySelector("#bud-cats .cat.cur");
  if (on) on.scrollIntoView({ block: "nearest" });
}
function openCategory(id) {
  setScreen("ledger");
  setCatFilter(id, true);
}
$("bud-cats").onclick = (e) => {
  const b = e.target.closest("[data-cat]");
  if (b) openCategory(b.dataset.cat);
};
$("bud-flow").onclick = (e) => {
  if (e.target.closest("[data-review]")) {
    setScreen("ledger");
    setCatFilter("__review", true);
  }
};

// =============================== 4 WEALTH ===============================

function renderWealth() {
  const p = state.port;
  if (!p) return;
  const T = investTotals(p);
  $("w-total").textContent = "₹" + money(T.value);
  if (T.cost != null) {
    const g = T.value - T.cost;
    $("w-head").innerHTML =
      `<span><span class="dim">invested</span> <b>${money(T.cost)}</b></span>
      <span><span class="dim">gain</span> <span class="${gainCls(g)}">${signed(g)} ${g >= 0 ? "+" : ""}${(T.cost ? (g / T.cost) * 100 : 0).toFixed(1)}%</span></span>`;
  } else $("w-head").innerHTML = "";

  // funds
  const funds = p.holdings,
    fv = funds.reduce((s, h) => s + h.value, 0),
    fvd = fv || 1;
  $("funds-title").textContent =
    `[f] funds` +
    (funds.length ? ` · ${funds.length}` : "") +
    (p.cas ? ` · ${String(p.cas.source).toLowerCase()}` : "");
  $("funds-title").title = p.cas ? "units as of " + fmtDate(p.cas.as_of) : "";
  $("funds-empty").hidden = !!funds.length;
  $("funds-table").hidden = !funds.length;
  const gainTd = (cost, value) =>
    cost == null
      ? `<td class="r dim">—</td>`
      : `<td class="r ${gainCls(value - cost)}">${signed(value - cost)}</td>`;
  $("funds-rows").innerHTML = funds
    .map(
      (h) => `<tr><td class="name" title="${esc(h.name)}">${esc(h.name)}</td>
    <td class="r" style="color:${color(h.category)}" title="${esc(h.category)}">${TYPE_ABBR[h.category] || esc(String(h.category).slice(0, 4))}</td>
    <td class="r">${units(h.quantity)}</td><td class="r">${h.cost == null ? "—" : money(h.cost)}</td>
    <td class="r">${money(h.value)}</td>${gainTd(h.cost, h.value)}
    <td class="r wt"><span class="wt-cell">${bar((h.value / fvd) * 100, color(h.category), "xs")}<b>${pct(h.value, fvd)}%</b></span></td>
    <td class="r dim" title="${fmtDate(h.price_date)}">${h.price_date ? dayLabel(h.price_date) : "—"}${h.live ? "" : " (CAS)"}</td></tr>`,
    )
    .join("");
  const known = funds.filter((h) => h.cost != null),
    cost = known.reduce((s, h) => s + h.cost, 0);
  const allKnown = funds.length && known.length === funds.length;
  $("funds-foot").innerHTML = funds.length
    ? `<tr><td class="dim">total</td><td></td><td></td>
    <td class="r">${known.length ? total(money(cost)) : "—"}</td><td class="r">${total(money(fv))}</td>
    <td class="r">${allKnown ? `<b class="${gainCls(fv - cost)}">${signed(fv - cost)}</b> <span class="dim">${fv - cost >= 0 ? "+" : ""}${(cost ? ((fv - cost) / cost) * 100 : 0).toFixed(1)}%</span>` : ""}</td>
    <td></td><td></td></tr>`
    : "";

  // gold
  const gold = p.gold,
    r = gold.rate,
    stale = r && r.purity !== gold.purity;
  $("gold-title").textContent =
    `[g] gold` + (gold.lots.length ? ` · ${units(gold.grams)} g` : "");
  $("rate-info").innerHTML = !r
    ? `<span class="dim">no rate yet</span>`
    : r.source === "IBJA"
      ? `<span class="dim">IBJA ${esc(gold.purities[r.purity])}</span> <b>₹${money(r.per_gram)}/g</b> <span class="dim">· ${dayLabel(r.as_of)} ${esc(r.session || "")}</span>`
      : `<span class="dim">your rate</span> <b>₹${money(r.per_gram)}/g</b> <span class="dim">· set ${dayLabel(r.as_of)}</span>`;
  $("purity").innerHTML = ["999", "916"]
    .filter((k) => gold.purities[k])
    .map(
      (k) =>
        `<button class="btn ${k === gold.purity ? "on" : ""}" data-purity="${k}" title="${k} purity">${esc(gold.purities[k])}</button>`,
    )
    .join("");
  $("gold-rate").hidden = !!(
    r &&
    r.source === "IBJA" &&
    !stale &&
    !state.ibjaFailed
  );
  const avg = gold.lots.length ? gold.paid / Number(gold.grams) : 0;
  let be = "";
  if (gold.lots.length && r && r.per_gram) {
    const x = (avg / r.per_gram - 1) * 100;
    be =
      x > 0
        ? `rate needs to rise ${x.toFixed(1)}% to break even`
        : `${(-x).toFixed(1)}% above your average cost`;
  }
  $("gold-be").textContent = be;
  $("gold-be").hidden = !be;
  if (state.lotCur >= gold.lots.length) state.lotCur = gold.lots.length - 1;
  $("gold-rows").innerHTML =
    gold.lots
      .map(
        (
          g,
          i,
        ) => `<tr class="${i === state.lotCur ? "cur" : ""}" data-lot="${i}">
    <td class="strong">${fmtDate(g.bought_on)}</td><td class="r">${units(g.grams)}</td>
    <td class="r">${money(g.paid)}</td><td class="r">${money(g.paid / Number(g.grams))}</td>
    <td class="r">${r ? money(g.value) : "—"}</td>
    <td class="r ${r ? gainCls(g.value - g.paid) : "dim"}">${r ? signed(g.value - g.paid) : "—"}</td>
    <td class="note" title="${esc(g.note)}">${esc(g.note)}</td>
    <td class="r"><button class="x" data-del="${g.id}" aria-label="delete lot" title="delete (x)">×</button></td></tr>`,
      )
      .join("") ||
    `<tr><td colspan="8" class="dim">no gold yet. press + to record a purchase.</td></tr>`;
  const gg = gold.value - gold.paid;
  $("gold-foot").innerHTML = gold.lots.length
    ? `<tr><td class="dim">total</td><td class="r strong">${units(gold.grams)}</td>
    <td class="r">${total(money(gold.paid))}</td><td class="r dim">avg ${money(avg)}</td>
    <td class="r">${r ? total(money(gold.value)) : "—"}</td>
    <td class="r">${r ? `<b class="${gainCls(gg)}">${signed(gg)}</b> <span class="dim">${gg >= 0 ? "+" : ""}${(gold.paid ? (gg / gold.paid) * 100 : 0).toFixed(1)}%</span>` : ""}</td>
    <td></td><td></td></tr>`
    : "";
  const d = $("gold-add").elements.date;
  if (!d.value) d.value = today();
}

async function goldAction(action, body, done) {
  const r = await postJSON("/api/gold/" + action, body);
  if (r.status !== "ok") {
    toast("NOT SAVED · " + (r.log || [""])[0].toUpperCase(), true);
    return false;
  }
  state.ibjaFailed = !!r.warning;
  toast(r.warning ? r.warning.toUpperCase() : done, !!r.warning);
  await loadPortfolio();
  return true;
}
const refreshRate = () => goldAction("refresh", {}, "GOLD RATE UPDATED");
function openGoldForm() {
  if (state.screen !== "wealth") setScreen("wealth");
  focusSection("g");
  $("gold-add").hidden = false;
  $("gold-open").hidden = true;
  $("gold-add").scrollIntoView({ block: "nearest" });
  $("gold-add").elements.grams.focus();
}
function closeGoldForm() {
  $("gold-add").hidden = true;
  $("gold-open").hidden = false;
}
function moveLot(step) {
  const n = state.port ? state.port.gold.lots.length : 0;
  if (!n) return;
  focusSection("g");
  state.lotCur = Math.max(
    0,
    Math.min(
      n - 1,
      (state.lotCur < 0 ? (step > 0 ? -1 : n) : state.lotCur) + step,
    ),
  );
  document
    .querySelectorAll("#gold-rows tr[data-lot]")
    .forEach((t, i) => t.classList.toggle("cur", i === state.lotCur));
}
// x: pick the first lot if none is picked, then arm, then delete
function deleteLot() {
  if (!state.port || !state.port.gold.lots.length) return;
  if (state.lotCur < 0) {
    moveLot(1);
    return;
  }
  const b = document.querySelector(
    `#gold-rows tr[data-lot="${state.lotCur}"] [data-del]`,
  );
  if (b) delClick(b);
}
function delClick(btn) {
  if (confirmDelete(btn))
    goldAction("delete", { id: Number(btn.dataset.del) }, "DELETED");
}
function confirmDelete(btn) {
  if (btn.dataset.armed) return true;
  btn.dataset.armed = "1";
  btn.textContent = "delete?";
  btn.classList.add("armed");
  setTimeout(() => {
    delete btn.dataset.armed;
    btn.textContent = "×";
    btn.classList.remove("armed");
  }, 3000);
  return false;
}
$("gold-open").onclick = openGoldForm;
$("gold-cancel").onclick = closeGoldForm;
$("gold-add").onkeydown = (e) => {
  if (e.key === "Escape") {
    e.stopPropagation();
    closeGoldForm();
  }
};
$("gold-add").onsubmit = (e) => {
  e.preventDefault();
  goldAction(
    "add",
    Object.fromEntries(new FormData(e.target)),
    "GOLD ADDED",
  ).then((ok) => {
    if (!ok) return;
    e.target.reset();
    closeGoldForm();
    renderWealth();
  });
};
$("gold-rate").onsubmit = (e) => {
  e.preventDefault();
  goldAction(
    "rate",
    Object.fromEntries(new FormData(e.target)),
    "GOLD RATE SET",
  ).then((ok) => {
    if (ok) e.target.reset();
  });
};
$("purity").onclick = (e) => {
  const b = e.target.closest("[data-purity]"),
    k = b && b.dataset.purity;
  if (k && k !== state.port.gold.purity)
    goldAction(
      "purity",
      { purity: k },
      "SWITCHED TO " + state.port.gold.purities[k],
    );
};
$("gold-rows").onclick = (e) => {
  const b = e.target.closest("[data-del]");
  if (b) {
    state.lotCur = Number(b.closest("tr").dataset.lot);
    delClick(b);
  }
};

// =============================== 5 LEDGER ===============================

function renderLedger() {
  const m = state.data && state.data.month;
  const n = m ? m.review : 0;
  $("review-count").textContent = n ? " " + n : "";
  $("review").classList.toggle("on", state.catFilter === "__review");
  const cf =
    state.catFilter && state.catFilter !== "__review" ? state.catFilter : null;
  $("catfilter").hidden = !cf;
  if (cf) $("catfilter").textContent = catLabel(cf) + " ×";
  if (!m) {
    $("ledger-title").textContent = "[l] ledger";
    $("rows").innerHTML =
      `<tr><td colspan="6" class="empty-row">no bank statements yet. press s to sync.</td></tr>`;
    $("ledger-foot").innerHTML = "";
    state.rows = [];
    renderPanel();
    return;
  }
  const all = m.id === "all";
  const f = $("filter").value.trim().toLowerCase();
  const { key, dir } = state.sort;
  const val = {
    date: (r) => r.date,
    payee: (r) => String(r.payee).toLowerCase(),
    category: (r) => (r.category ? catLabel(r.category) : "\u0000"),
    out: (r) => r.debit || null,
    in: (r) => r.credit || null,
    balance: (r) => r.balance,
  }[key];
  const rows = m.ledger
    .map((r, i) => [r, i])
    .filter(([r]) => !f || String(r.payee).toLowerCase().includes(f))
    .filter(
      ([r]) =>
        !state.catFilter ||
        (state.catFilter === "__review"
          ? !r.category
          : r.category === state.catFilter),
    )
    .sort(([a, i], [b, j]) => {
      const x = val(a),
        y = val(b);
      if (x === null && y !== null) return 1;
      if (y === null && x !== null) return -1;
      if (x < y) return -dir;
      if (x > y) return dir;
      return i - j;
    })
    .map(([r]) => r);
  state.rows = rows;
  if (state.sel >= rows.length) state.sel = rows.length - 1;
  document.querySelectorAll("#ledger-head th.sort").forEach((th) => {
    const on = th.dataset.sort === key;
    th.classList.toggle("on", on);
    th.querySelector(".arrow").textContent = on ? (dir === 1 ? "▲" : "▼") : "";
  });
  const filtered = !!(f || state.catFilter);
  const out = rows.reduce((s, r) => s + (r.debit || 0), 0),
    inn = rows.reduce((s, r) => s + (r.credit || 0), 0);
  $("ledger-title").textContent =
    `[l] ledger · ${rows.length} row${rows.length === 1 ? "" : "s"}`;
  const grouped = key === "date";
  let prev = null;
  $("rows").innerHTML =
    rows
      .map((r, idx) => {
        const c = r.category && state.cats[r.category];
        const newDay = grouped && idx && r.date !== prev; // a rule between days; every row still shows its date
        prev = r.date;
        const cls = [
          state.fresh.has(rowKey(r)) ? "fresh" : "",
          newDay ? "newday" : "",
          !r.category ? "todo" : "",
          idx === state.sel ? "sel" : "",
        ].join(" ");
        const cat = !c
          ? `<td class="cat">? review</td>`
          : `<td class="cat ${r.source === "auto" ? "auto" : ""} k-${c.kind}" title="${esc(c.label)}${r.source === "auto" ? " · auto-sorted" : ""}">${esc(c.label.toLowerCase())}</td>`;
        const outCls = !c || c.kind === "spend" ? "out" : "";
        return `<tr class="${cls}" data-i="${idx}"><td class="date">${dayLabel(r.date, all)}</td>
      <td class="payee" title="${esc(r.payee)}">${esc(r.payee)}</td>${cat}
      <td class="r ${outCls}">${r.debit ? amt(r.debit) : ""}</td>
      <td class="r in">${r.credit ? amt(r.credit) : ""}</td>
      <td class="r bal ${r.balance < 0 ? "out" : ""}">${amt(r.balance)}</td></tr>`;
      })
      .join("") ||
    `<tr><td colspan="6" class="empty-row">no transactions match.${filtered ? ` <button class="link" data-clear="1">clear filters</button>` : ""}</td></tr>`;
  $("ledger-foot").innerHTML = rows.length
    ? `<tr><td colspan="3" class="dim">${filtered ? "filtered total" : "total"}</td><td class="r">${total(amt(out), "out")}</td><td class="r">${total(amt(inn), "in")}</td><td></td></tr>`
    : "";
  state.fresh = new Set();
  renderPanel();
}

function moveSel(step) {
  const n = state.rows.length;
  if (!n) return;
  state.sel = Math.max(
    0,
    Math.min(n - 1, (state.sel < 0 ? (step > 0 ? -1 : n) : state.sel) + step),
  );
  showSel();
}
function showSel() {
  document
    .querySelectorAll("#rows tr.sel")
    .forEach((t) => t.classList.remove("sel"));
  const tr = document.querySelector(`#rows tr[data-i="${state.sel}"]`);
  if (tr) {
    tr.classList.add("sel");
    tr.scrollIntoView({ block: "nearest" });
  }
  renderPanel();
}

// ---------- categorize panel ----------
// a letter per category: first free letter of its label. a o j k s stay free for the panel and sync.
function letterMap() {
  const used = new Set(["a", "o", "j", "k", "s"]),
    map = {};
  const list = Object.values(state.cats);
  list.sort((x, y) => (x.kind !== "spend") - (y.kind !== "spend"));
  for (const c of list) {
    const L =
      [...c.label.toLowerCase()].find(
        (ch) => ch >= "a" && ch <= "z" && !used.has(ch),
      ) || [..."bcdefghilmnpqrtuvwxyz"].find((ch) => !used.has(ch));
    if (L) {
      used.add(L);
      map[c.id] = L;
    }
  }
  return map;
}
// the panel follows the selected row; with no selection, the first row to review
function panelTarget() {
  if (state.sel >= 0 && state.rows[state.sel]) return state.rows[state.sel];
  return state.rows.find((r) => !r.category) || null;
}
function renderPanel() {
  const t = panelTarget();
  if (!t) {
    $("cp").innerHTML =
      `<div class="empty">nothing to review here. pick a row (j k or click) to change its category.</div>`;
    return;
  }
  const all = Object.values(state.cats);
  const list = (cs) =>
    `<div class="cp-list">${cs.map((c) => `<button data-cat="${esc(c.id)}" data-label="${esc(c.label.toLowerCase())}" class="${t.category === c.id ? "on" : ""}">${kbd(state.letters[c.id] || " ")}${esc(c.label.toLowerCase())}</button>`).join("")}</div>`;
  const amount = t.debit ? `-${amt(t.debit)}` : `+${amt(t.credit)}`;
  $("cp").innerHTML =
    `<div class="cp-who" title="${esc(t.payee)}">${esc(t.payee)}</div>
    <div class="dim">${dayLabel(t.date)} · ${amount}${t.source === "auto" ? " · auto-sorted" : ""}</div>
    <div class="cp-scope">
      <button data-scope="all" class="${state.scope === "all" ? "on" : ""}" title="every transaction from this payee">[a] all from ${esc(t.payee)}</button>
      <button data-scope="one" class="${state.scope === "one" ? "on" : ""}" title="only this transaction">[o] only this one</button>
    </div>
    <input class="cp-q" id="cp-q" placeholder="type to find, enter picks" autocomplete="off" aria-label="find a category">
    <div class="cp-h">spending</div>${list(all.filter((c) => c.kind === "spend"))}
    <div class="cp-h">not spending</div>${list(all.filter((c) => c.kind !== "spend"))}
    ${t.source === "you" ? `<button class="link" data-clearcat="1">clear my choice</button>` : ""}`;
  state.panelRow = t;
  const q = $("cp-q");
  q.oninput = () => {
    const s = q.value.trim().toLowerCase();
    $("cp")
      .querySelectorAll(".cp-list button")
      .forEach((b) => (b.hidden = !!s && !b.dataset.label.includes(s)));
  };
  q.onkeydown = (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      q.value = "";
      q.oninput();
      q.blur();
      return;
    }
    if (e.key !== "Enter") return;
    e.preventDefault();
    const first = [...$("cp").querySelectorAll(".cp-list button")].find(
      (b) => !b.hidden,
    );
    if (first) saveCategory(first.dataset.cat);
  };
}
function setScope(s) {
  state.scope = s;
  renderPanel();
}
function focusPanel() {
  if (!panelTarget()) {
    toast("NOTHING TO CATEGORIZE · PICK A ROW");
    return;
  }
  if (state.sel < 0) {
    // make the panel's row the selected one, so j/k continue from it
    const i = state.rows.indexOf(panelTarget());
    if (i >= 0) {
      state.sel = i;
      showSel();
    }
  }
  focusSection("c");
}
const panelFocused = () =>
  state.screen === "ledger" && state.focus.ledger === "c";
async function saveCategory(category) {
  const t = state.panelRow;
  if (!t) return;
  const everyOne = state.scope === "all";
  const r = await postJSON("/api/category", {
    key: t.key,
    payee: t.payee,
    category,
    all: everyOne,
  });
  if (r.status !== "ok")
    return toast("NOT SAVED · " + (r.log || [""])[0].toUpperCase(), true);
  toast(
    category
      ? `${state.cats[category].label.toUpperCase()} · ${everyOne ? "ALL FROM " + String(t.payee).toUpperCase() : "ONLY THIS ONE"}`
      : "CLEARED",
  );
  await load(state.month);
}
$("cp").onclick = (e) => {
  const s = e.target.closest("[data-scope]");
  if (s) return setScope(s.dataset.scope);
  const b = e.target.closest("[data-cat]");
  if (b) return saveCategory(b.dataset.cat);
  if (e.target.closest("[data-clearcat]")) saveCategory("");
};

function setCatFilter(f, force) {
  state.catFilter = force ? f : state.catFilter === f ? null : f;
  state.sel = -1;
  if (state.screen === "ledger") renderLedger();
}
function clearFilters() {
  $("filter").value = "";
  setCatFilter(null, true);
}
$("review").onclick = () => setCatFilter("__review");
$("catfilter").onclick = () => setCatFilter(null, true);
$("filter").oninput = () => {
  state.sel = -1;
  renderLedger();
};
$("rows").onclick = (e) => {
  if (e.target.closest("[data-clear]")) {
    clearFilters();
    return;
  }
  const tr = e.target.closest("tr[data-i]");
  if (tr) {
    state.sel = Number(tr.dataset.i);
    showSel();
  }
};
$("ledger-head").onclick = (e) => {
  const th = e.target.closest("th.sort");
  if (!th) return;
  const k = th.dataset.sort;
  state.sort =
    state.sort.key === k
      ? { key: k, dir: -state.sort.dir }
      : { key: k, dir: SORT_DEFAULT[k] };
  state.sel = -1;
  renderLedger();
};

// =============================== PERIOD PICKER ===============================

function renderPeriod() {
  const d = state.data,
    ms = d ? d.months : [];
  const all = state.month === "all",
    i = ms.indexOf(state.month),
    open = !$("pp").hidden;
  const html = ms.length
    ? `<span class="period">
      <button class="arrow-btn" data-act="prev" aria-label="previous month" title="previous month (←)" ${all || i <= 0 ? "disabled" : ""}>‹</button>
      <button class="pick" data-act="pick" aria-haspopup="true" aria-expanded="${open}" title="pick a period (p)">${all ? "ALL TIME" : monthLabel(state.month)} <span class="caret">▾</span></button>
      <button class="arrow-btn" data-act="next" aria-label="next month" title="next month (→)" ${all || i < 0 || i >= ms.length - 1 ? "disabled" : ""}>›</button></span>`
    : "";
  document
    .querySelectorAll("[data-period]")
    .forEach((s) => (s.innerHTML = html));
  document.querySelectorAll('[data-act="all"]').forEach((b) => {
    b.classList.toggle("on", all);
    b.disabled = !ms.length;
  });
  document
    .querySelectorAll('[data-act="latest"]')
    .forEach((b) => (b.disabled = !ms.length || (!all && i === ms.length - 1)));
}
function go(step) {
  if (!state.data || state.month === "all") return;
  const ms = state.data.months,
    i = ms.indexOf(state.month) + step;
  if (i >= 0 && i < ms.length) load(ms[i]);
}
function openPP() {
  const d = state.data;
  const btn = document.querySelector(
    `#screen-${state.screen} [data-act="pick"]`,
  );
  if (!d || !d.months.length || !btn) return;
  const cur =
    state.month === "all" ? d.months[d.months.length - 1] : state.month;
  state.pp = { year: cur.slice(0, 4), cur };
  $("pp").hidden = false;
  renderPP();
  const r = btn.getBoundingClientRect(),
    pp = $("pp");
  pp.style.left =
    Math.max(
      8,
      Math.min(r.left + scrollX, scrollX + innerWidth - pp.offsetWidth - 8),
    ) + "px";
  pp.style.top = r.bottom + scrollY + 8 + "px";
  btn.setAttribute("aria-expanded", "true");
}
function closePP() {
  $("pp").hidden = true;
  state.pp = null;
  document
    .querySelectorAll('[data-act="pick"]')
    .forEach((b) => b.setAttribute("aria-expanded", "false"));
}
function renderPP() {
  const ms = state.data.months,
    have = new Set(ms),
    { year, cur } = state.pp,
    latest = ms[ms.length - 1];
  const years = [...new Set(ms.map((m) => m.slice(0, 4)))].reverse();
  $("pp").innerHTML = `<div class="pp-presets">
      <button class="btn ${state.month === latest ? "on" : ""}" data-pp="latest">this month</button>
      <button class="btn ${state.month === "all" ? "on" : ""}" data-pp="all">all time</button></div>
    <div class="pp-body"><div class="pp-years">${years.map((y) => `<button data-year="${y}" class="${y === year ? "on" : ""}">${y}</button>`).join("")}</div>
      <div class="pp-months">${MONTHS.map((nm, i) => {
        const id = `${year}-${String(i + 1).padStart(2, "0")}`;
        return `<button data-month="${id}" class="${id === state.month ? "on" : ""} ${id === cur ? "cur" : ""}" ${have.has(id) ? "" : "disabled"}>${nm}</button>`;
      }).join("")}</div></div>
    <span class="pp-keys"><span>${kbd("← →")}month</span><span>${kbd("↑ ↓")}year</span><span>${kbd("enter")}apply</span><span>${kbd("esc")}close</span></span>`;
}
function ppPick(month) {
  closePP();
  load(month);
}
function ppKey(e) {
  const ms = state.data.months,
    pp = state.pp;
  if (e.key === "Escape" || e.key === "p" || e.key === "P") {
    e.preventDefault();
    closePP();
    return;
  }
  if (e.key === "Enter") {
    e.preventDefault();
    ppPick(pp.cur);
    return;
  }
  if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
    e.preventDefault();
    const i = ms.indexOf(pp.cur) + (e.key === "ArrowRight" ? 1 : -1);
    if (i >= 0 && i < ms.length) {
      pp.cur = ms[i];
      pp.year = pp.cur.slice(0, 4);
      renderPP();
    }
    return;
  }
  if (e.key === "ArrowUp" || e.key === "ArrowDown") {
    e.preventDefault();
    const y = String(Number(pp.year) + (e.key === "ArrowUp" ? 1 : -1));
    const inYear = ms.filter((m) => m.startsWith(y + "-"));
    if (!inYear.length) return;
    const want = `${y}-${pp.cur.slice(5)}`;
    pp.cur = inYear.reduce(
      (best, m) =>
        Math.abs(m.localeCompare(want)) <= 0 ||
        Math.abs(Number(m.slice(5)) - Number(want.slice(5))) <
          Math.abs(Number(best.slice(5)) - Number(want.slice(5)))
          ? m
          : best,
      inYear[0],
    );
    pp.year = y;
    renderPP();
  }
}
$("pp").onclick = (e) => {
  e.stopPropagation();
  const p = e.target.closest("[data-pp]");
  if (p) return ppPick(p.dataset.pp === "all" ? "all" : null);
  const y = e.target.closest("[data-year]");
  if (y) {
    const inYear = state.data.months.filter((m) =>
      m.startsWith(y.dataset.year + "-"),
    );
    state.pp.year = y.dataset.year;
    if (inYear.length) state.pp.cur = inYear[inYear.length - 1];
    return renderPP();
  }
  const m = e.target.closest("[data-month]");
  if (m && !m.disabled) ppPick(m.dataset.month);
};
// buttons shared by the screens: ‹ pick › all latest
document.querySelector(".window").addEventListener("click", (e) => {
  const b = e.target.closest("[data-act]");
  if (!b || b.disabled) return;
  const act = b.dataset.act;
  if (act === "prev") go(-1);
  if (act === "next") go(1);
  if (act === "latest") load(null);
  if (act === "all") load(state.month === "all" ? null : "all");
  if (act === "pick") {
    e.stopPropagation();
    $("pp").hidden ? openPP() : closePP();
  }
});
document.addEventListener("click", (e) => {
  if (!$("pp").hidden && !$("pp").contains(e.target)) closePP();
});

// =============================== SCREENS ===============================

function setScreen(name) {
  name = OLD_HASH[name] || name;
  if (!SCREENS[name]) name = "home";
  closePP();
  state.screen = name;
  for (const s of ORDER) $("screen-" + s).hidden = s !== name;
  document.querySelectorAll("#tabs a").forEach((a) => {
    const on = a.dataset.screen === name;
    a.classList.toggle("on", on);
    if (on) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
  renderHints();
  if (state.data || state.port) renderScreen();
}
// a section's [key]: bring it into view and mark it as the one j/k act on
function focusSection(key) {
  const sec = document.querySelector(
    `#screen-${state.screen} .sec[data-key="${key}"]`,
  );
  if (!sec) return false;
  document
    .querySelectorAll(`#screen-${state.screen} .sec.focus`)
    .forEach((x) => x.classList.remove("focus"));
  sec.classList.add("focus");
  state.focus[state.screen] = key;
  sec.scrollIntoView({ block: "nearest" });
  return true;
}
function blurSection() {
  document
    .querySelectorAll(`#screen-${state.screen} .sec.focus`)
    .forEach((x) => x.classList.remove("focus"));
  state.focus[state.screen] = null;
}

// =============================== SYNC / LOGIN ===============================

async function sync() {
  const btn = $("sync");
  if (btn.disabled) return;
  btn.disabled = true;
  $("sync-label").textContent = "syncing…";
  try {
    const r = await post("/api/sync");
    if (r.status === "login_needed") {
      $("loginbar").hidden = false;
      toast("GMAIL LOGIN NEEDED", true);
      return;
    }
    if (r.status === "busy") {
      toast("ALREADY SYNCING");
      return;
    }
    $("loginbar").hidden = true;
    state.syncLog = (r.log || []).join("\n");
    if (r.status === "error") {
      toast("SYNC FAILED · SEE LOG", true);
      openLog();
      return;
    }
    let msg = r.emails_new
      ? `${r.emails_new} NEW EMAIL${r.emails_new > 1 ? "S" : ""} · ${r.txns_new} NEW TRANSACTION${r.txns_new === 1 ? "" : "S"}`
      : "UP TO DATE · NO NEW STATEMENTS";
    if (r.cas_new) msg += " · HOLDINGS UPDATED";
    toast(
      r.emails_failed ? msg + ` · ${r.emails_failed} FAILED` : msg,
      !!r.emails_failed,
    );
    await load(state.month);
    await loadPortfolio();
  } catch (e) {
    toast("SYNC FAILED · IS ft-web RUNNING?", true);
  } finally {
    btn.disabled = false;
    $("sync-label").textContent = "s sync";
  }
}

async function login() {
  const r = await post("/api/login");
  if (r.url) location.href = r.url;
  else toast("LOGIN FAILED · " + (r.log || [""])[0], true);
}

async function poll() {
  try {
    const { stamp } = await (await fetch("/api/stamp")).json();
    if (state.offline) {
      state.offline = false;
      renderStatus();
    }
    if (stamp !== state.stamp) {
      const hadData = !!state.data;
      await load(state.month);
      await loadPortfolio();
      if (!hadData && !state.data) return;
      toast("NEW DATA LOADED");
    }
  } catch {
    if (!state.offline) {
      state.offline = true;
      renderStatus();
    }
  }
}

// =============================== COMMAND LINE ===============================

function setLedgerFilter(q) {
  setScreen("ledger");
  $("filter").value = q;
  state.sel = -1;
  renderLedger();
}
// period commands keep you on a screen that has a period, else open budget
const periodScreen = () =>
  setScreen(
    ["reserves", "budget", "ledger"].includes(state.screen)
      ? state.screen
      : "budget",
  );
function commands(q) {
  const d = state.data,
    list = [];
  const C = (code, label, group, run, hint = "") =>
    list.push({ code, label, group, run, hint });
  C("HO", "Home", "GO TO", () => setScreen("home"), "1");
  C("RS", "Reserves", "GO TO", () => setScreen("reserves"), "2");
  C("BU", "Budget", "GO TO", () => setScreen("budget"), "3");
  C("WE", "Wealth", "GO TO", () => setScreen("wealth"), "4");
  C("LE", "Ledger", "GO TO", () => setScreen("ledger"), "5");
  C("SY", "Sync Gmail", "ACTION", sync, "s");
  C("LOG", "Show the last sync log", "ACTION", openLog);
  C(
    "RV",
    "Show transactions to review",
    "ACTION",
    () => {
      setScreen("ledger");
      setCatFilter("__review", true);
    },
    "r",
  );
  C("GA", "Add a gold purchase", "ACTION", openGoldForm, "+");
  C("GR", "Refresh gold rate from IBJA", "ACTION", refreshRate);
  C("LT", "Latest month", "PERIOD", () => {
    periodScreen();
    load(null);
  });
  C("ALL", "All time", "PERIOD", () => {
    periodScreen();
    load("all");
  });
  if (d)
    d.months
      .slice()
      .reverse()
      .forEach((mm) =>
        C(monthLabel(mm), "Open this month", "PERIOD", () => {
          periodScreen();
          load(mm);
        }),
      );
  Object.values(state.cats)
    .filter((c) => c.kind === "spend")
    .forEach((c) => C("CAT", c.label, "CATEGORY", () => openCategory(c.id)));
  C("?", "Keyboard shortcuts", "HELP", openHelp, "?");
  q = q.trim();
  if (!q) return list;
  const Q = q.toUpperCase();
  const score = (it) => {
    const code = it.code.toUpperCase(),
      lab = it.label.toUpperCase();
    if (code === Q) return 100;
    if (code.startsWith(Q)) return 80;
    if (lab.startsWith(Q)) return 60;
    if (lab.includes(Q) || code.includes(Q)) return 40;
    return 0;
  };
  const hits = list
    .map((it) => [it, score(it)])
    .filter((x) => x[1])
    .sort((a, b) => b[1] - a[1])
    .map((x) => x[0]);
  if (d && d.month)
    [...new Set(d.month.ledger.map((r) => String(r.payee)))]
      .filter((pn) => pn.toUpperCase().includes(Q))
      .slice(0, 5)
      .forEach((pn) =>
        hits.push({
          code: "PY",
          label: pn,
          group: "PAYEE",
          run: () => setLedgerFilter(pn),
        }),
      );
  hits.push({
    code: "/",
    label: `Filter the ledger by “${q}”`,
    group: "SEARCH",
    run: () => setLedgerFilter(q),
  });
  return hits;
}
function openPalette() {
  closePP();
  $("palette").hidden = false;
  $("pal-q").value = "";
  palRender();
  $("pal-q").focus();
}
function closePalette() {
  $("palette").hidden = true;
}
function palRender() {
  const items = commands($("pal-q").value).slice(0, 40);
  state.pal = { items, i: 0 };
  $("pal-list").innerHTML =
    items
      .map(
        (
          it,
          idx,
        ) => `<button class="pal-it${idx === 0 ? " on" : ""}" data-i="${idx}">
    <span class="code">${esc(it.code)}</span><span class="lab">${esc(it.label)}</span><span class="grp">${it.group}</span>
    ${it.hint ? kbd(it.hint) : "<span></span>"}</button>`,
      )
      .join("") || `<div class="pal-empty">No matches.</div>`;
}
function palMove(step) {
  const n = state.pal.items.length;
  if (!n) return;
  state.pal.i = (state.pal.i + step + n) % n;
  document
    .querySelectorAll(".pal-it")
    .forEach((b, i) => b.classList.toggle("on", i === state.pal.i));
  const on = document.querySelector(".pal-it.on");
  if (on) on.scrollIntoView({ block: "nearest" });
}
function palRun(i) {
  const it = state.pal.items[i];
  closePalette();
  if (it) it.run();
}
$("pal-q").oninput = palRender;
$("pal-q").onkeydown = (e) => {
  if (e.key === "ArrowDown") {
    e.preventDefault();
    palMove(1);
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    palMove(-1);
  } else if (e.key === "Enter") {
    e.preventDefault();
    palRun(state.pal.i);
  } else if (e.key === "Escape") {
    e.preventDefault();
    closePalette();
  }
};
$("pal-list").onclick = (e) => {
  const b = e.target.closest("[data-i]");
  if (b) palRun(Number(b.dataset.i));
};
$("palette").onclick = (e) => {
  if (e.target === $("palette")) closePalette();
};
function openHelp() {
  closePP();
  const row = ([k, label]) =>
    `<span>${k.split("  ").map(kbd).join(" ")}</span><span>${esc(label)}</span>`;
  $("help-keys").innerHTML =
    `<span class="grp-h">everywhere</span>` +
    GLOBAL_KEYS.map(row).join("") +
    `<span class="grp-h">${state.screen}</span>` +
    SCREENS[state.screen].help.map(row).join("");
  $("help").hidden = false;
}
function closeHelp() {
  $("help").hidden = true;
}
function openLog() {
  closePP();
  $("loglines").textContent =
    state.syncLog ?? "No sync has run since this page opened. Press s to sync.";
  $("synclog").hidden = false;
}
function closeLog() {
  $("synclog").hidden = true;
}
$("synclog").onclick = (e) => {
  if (e.target === $("synclog")) closeLog();
};
$("help").onclick = (e) => {
  if (e.target === $("help")) closeHelp();
};
$("status").onclick = openLog;
$("help-open").onclick = openHelp;
$("logclose").onclick = closeLog;
$("tabs").onclick = (e) => {
  const a = e.target.closest("a[data-screen]");
  if (a) {
    e.preventDefault();
    setScreen(a.dataset.screen);
  }
};
$("sync").onclick = sync;
$("login").onclick = login;

// =============================== KEYBOARD ===============================
// one handler: overlays first, then globals (1-5 s ? ctrl+k :), then the active screen's keys

const SCREEN_KEYS = {
  home(k) {
    if (k === "a" || k === "t") return focusSection(k);
  },
  reserves(k) {
    if (k === "p") return openPP();
    if (k === "arrowleft") return go(-1);
    if (k === "arrowright") return go(1);
    if (k === "b" || k === "l") return focusSection(k);
  },
  budget(k) {
    if (k === "p") return openPP();
    if (k === "arrowleft") return go(-1);
    if (k === "arrowright") return go(1);
    if (k === "w" || k === "c") return focusSection(k);
    if (k === "j") return moveBud(1);
    if (k === "k") return moveBud(-1);
    if (k === "enter" && state.budCur >= 0 && state.budCats[state.budCur])
      return openCategory(state.budCats[state.budCur].id);
    if (k === "escape") return blurSection();
  },
  wealth(k) {
    if (k === "f" || k === "g") return focusSection(k);
    if (k === "j") return moveLot(1);
    if (k === "k") return moveLot(-1);
    if (k === "r") return refreshRate();
    if (k === "+" || k === "=") return openGoldForm();
    if (k === "x") return deleteLot();
    if (k === "escape") {
      closeGoldForm();
      return blurSection();
    }
  },
  ledger(k) {
    if (k === "j") return moveSel(1);
    if (k === "k") return moveSel(-1);
    if (panelFocused()) {
      if (k === "escape") return blurSection();
      if (k === "a") return setScope("all");
      if (k === "o") return setScope("one");
      const id = Object.keys(state.letters).find((c) => state.letters[c] === k);
      if (id) return saveCategory(id);
      return;
    }
    if (k === "c" || k === "enter") return focusPanel();
    if (k === "r") return setCatFilter("__review");
    if (k === "/") {
      $("filter").focus();
      return true;
    }
    if (k === "p") return openPP();
    if (k === "l") return focusSection("l");
    if (k === "arrowleft") return go(-1);
    if (k === "arrowright") return go(1);
    if (k === "escape") {
      if (state.focus.ledger) return blurSection();
      if ($("filter").value || state.catFilter) return clearFilters();
    }
  },
};

document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    $("palette").hidden ? openPalette() : closePalette();
    return;
  }
  if (!$("palette").hidden) return;
  if (!$("help").hidden) {
    if (e.key === "Escape" || e.key === "?") closeHelp();
    return;
  }
  if (!$("synclog").hidden) {
    if (e.key === "Escape") closeLog();
    return;
  }
  if (!$("pp").hidden) {
    ppKey(e);
    return;
  }
  const tag = e.target.tagName;
  if (
    ["INPUT", "SELECT", "TEXTAREA"].includes(tag) ||
    e.target.isContentEditable
  ) {
    if (e.key === "Escape") {
      if (e.target === $("filter")) {
        $("filter").value = "";
        state.sel = -1;
        renderLedger();
      }
      e.target.blur();
    }
    return;
  }
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Enter" && (tag === "BUTTON" || tag === "A")) return; // let the focused control act
  if (e.key === ":") {
    e.preventDefault();
    openPalette();
    return;
  }
  if (e.key === "?") {
    openHelp();
    return;
  }
  if (e.key >= "1" && e.key <= "5") {
    setScreen(ORDER[Number(e.key) - 1]);
    return;
  }
  if (e.key === "s" || e.key === "S") {
    sync();
    return;
  }
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key.toLowerCase();
  if (
    SCREEN_KEYS[state.screen](k) !== undefined ||
    ["/", "enter", "arrowleft", "arrowright"].includes(k)
  )
    e.preventDefault();
});
addEventListener("hashchange", () => setScreen(location.hash.slice(1)));
addEventListener("pagehide", () => navigator.sendBeacon("/api/bye"));

const params = new URLSearchParams(location.search);
const startScreen = location.hash.slice(1) || "home";
history.replaceState(null, "", "/");
setScreen(startScreen);
Promise.all([load(null), loadPortfolio()]).then(() => {
  renderTabs();
  renderScreen();
  setInterval(poll, POLL_MS);
  if (params.get("login") === "ok") {
    toast("LOGGED IN · SYNCING");
    sync();
  }
  if (params.get("login") === "failed")
    toast("LOGIN FAILED · " + (params.get("why") || ""), true);
});
