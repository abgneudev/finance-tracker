const POLL_MS = 3000;
const DAY = 864e5;
const $ = id => document.getElementById(id);
const state = { data: null, month: null, stamp: null, seen: new Set(), port: null, view: "overview", ibjaFailed: false,
                sort: { key: "date", dir: -1 }, cats: {}, catFilter: null, picking: null,
                rows: [], sel: -1, trend: null, pal: { items: [], i: 0 } };
const SORT_DEFAULT = { date: -1, payee: 1, category: 1, out: -1, in: -1, balance: -1 };
const icon = (name, cls = "") => `<svg class="ic ${cls}"><use href="#i-${name}"/></svg>`;
const KIND_NOTE = { income: "money in", spend: "spending", invest: "saved", transfer: "moved, not spent", ignore: "not counted" };
const VIEWS = ["overview", "bank", "invest"];
const NOW_PARTS = ["BANK", "LIQUID"];
const COLORS = { BANK: "#3b82f6", LIQUID: "#8b5cf6", DEBT: "#a78bfa", EQUITY: "#22c55e", STOCKS: "#14b8a6", BONDS: "#64748b", GOLD: "#ffb000", OTHER: "#8a8a8a" };
const color = k => COLORS[k] || COLORS.OTHER;

// ---------- formatting ----------
const money = (paise, dec = false) =>
  (paise / 100).toLocaleString("en-IN", { minimumFractionDigits: dec ? 2 : 0, maximumFractionDigits: dec ? 2 : 0 });
const rupee = (paise, dec = false) => (paise < 0 ? "-" : "") + "₹" + money(Math.abs(paise), dec);
const units = q => Number(q).toLocaleString("en-IN", { maximumFractionDigits: 3 });
const monthLabel = ym => ym === "all" ? "ALL TIME"
  : new Date(ym + "-01T00:00:00").toLocaleString("en-GB", { month: "short", year: "numeric" }).toUpperCase().replace(" ", "-");
const dayLabel = (iso, withYear) => new Date(iso + "T00:00:00")
  .toLocaleString("en-GB", withYear ? { day: "2-digit", month: "short", year: "2-digit" } : { day: "2-digit", month: "short" })
  .toUpperCase().replaceAll(" ", "-");
const fmtDate = iso => iso ? new Date(iso + "T00:00:00").toLocaleString("en-GB", { day: "2-digit", month: "short", year: "numeric" }).toUpperCase().replaceAll(" ", "-") : "—";
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const isoDay = iso => new Date(iso + "T00:00:00");
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
function periodLabel(m) {
  const ms = state.data ? state.data.months : [];
  return m.id === "all" && ms.length ? `${monthLabel(ms[0])} → ${monthLabel(ms[ms.length - 1])}` : monthLabel(m.id);
}

function toast(msg, bad = false) {
  const t = $("toast");
  t.textContent = msg; t.classList.toggle("bad", bad); t.classList.add("show");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), bad ? 5000 : 2500);
}
const post = url => fetch(url, { method: "POST", headers: { "X-Treasury": "1" } }).then(r => r.json());
const postJSON = (url, body) => fetch(url, {
  method: "POST", headers: { "X-Treasury": "1", "Content-Type": "application/json" }, body: JSON.stringify(body),
}).then(r => r.json());

function heroSide(items) {
  $("hero-side").innerHTML = items.map(x => `<div class="hs"><span class="label">${x.label}</span>
    <span class="hs-v ${x.cls || ""}">${x.v}</span>${x.sub ? `<span class="hs-s">${x.sub}</span>` : ""}</div>`).join("");
}
// whole portfolio (funds + gold): used for the header and sidebar only
function investTotals(p) {
  const all = p.holdings.map(h => ({ cost: h.cost, value: h.value }))
    .concat(p.gold.lots.length ? [{ cost: p.gold.paid, value: p.gold.value }] : []);
  const value = all.reduce((s, h) => s + h.value, 0);
  const complete = all.length && all.every(h => h.cost != null);
  return { value, cost: complete ? all.reduce((s, h) => s + h.cost, 0) : null, n: all.length };
}
// spending = money that went out in spending categories; credits (refunds, money back) never reduce it
function spendOf(m) {
  const by = {}, n = {};
  let total = 0;
  m.ledger.forEach(r => {
    const c = r.category && state.cats[r.category];
    if (!c || c.kind !== "spend" || !r.debit) return;
    by[r.category] = (by[r.category] || 0) + r.debit;
    n[r.category] = (n[r.category] || 0) + 1;
    total += r.debit;
  });
  const byCat = Object.keys(by).map(id => ({ id, total: by[id], n: n[id] })).sort((a, b) => b.total - a.total);
  return { total, byCat };
}

// =============================== BANK ===============================

async function load(month) {
  const res = await fetch("/api/summary" + (month ? "?month=" + month : ""));
  const data = await res.json();
  state.stamp = data.stamp;
  $("error").hidden = !data.error;
  $("body").hidden = !!data.error;
  if (data.error) { $("error").textContent = data.error; return; }
  if (!state.data || !data.month || !state.data.month || state.data.month.id !== data.month.id) state.sel = -1;
  state.data = data;
  state.month = data.month ? data.month.id : null;
  (data.categories || []).forEach(c => state.cats[c.id] = c);
  render();
}

function render() {
  const d = state.data;
  const s = d.sync;
  $("syncinfo").innerHTML = `EMAILS ${s.ok} OK` + (s.failed ? ` · <span class="bad">${s.failed} FAILED</span>` : "") +
    (s.skipped ? ` · ${s.skipped} SKIPPED` : "") + `<br>LAST SYNC ${s.last ? s.last.slice(5, 16) : "—"}`;
  renderHeadline();
  renderToolbar();
  renderNav();

  const m = d.month;
  if (!m) return;
  $("flow-meta").textContent = periodLabel(m);
  renderSplit(m);
  renderTrend(m);
  renderLedger();
}

function renderSplit(m) {
  const sp = m.split, spend = spendOf(m);
  const outs = [["spent", spend.total, "var(--red)"], ["invested", sp.invest, "var(--violet)"], ["moved", sp.transfer, "#5a5a5a"]];
  const outTotal = outs.reduce((s, x) => s + x[1], 0);
  const scale = Math.max(sp.income, outTotal) || 1;
  const bar = parts => `<div class="fbar">${parts.filter(x => x[1] > 0).map(([l, v, c]) =>
    `<span style="width:${v / scale * 100}%;background:${c}" title="${l} ₹${money(v)}"></span>`).join("")}</div>`;
  const row = (lead, label, v, cls = "", note = "", extra = "") =>
    `<div class="row ${cls}" ${extra}>${lead}<span>${label}${note ? ` <span class="dim">· ${note}</span>` : ""}</span><span class="v">${v}</span></div>`;
  const sw = c => `<i class="sw" style="background:${c}"></i>`;
  const days = m.balances.length || 1;
  let html = `<div class="flow">
      <div class="flow-row"><span class="label">IN</span>${bar([["income", sp.income, "var(--green)"]])}<span class="v in">${rupee(sp.income)}</span></div>
      <div class="flow-row"><span class="label">OUT</span>${bar(outs)}<span class="v">${rupee(outTotal)}</span></div>
    </div><div class="rows">`
    + row(sw("var(--red)"), "Spent", `<span class="out">₹${money(spend.total)}</span>`, "", `₹${money(spend.total / days)}/day over ${days}d`)
    + row(sw("var(--violet)"), "Invested", `<span class="k-invest">₹${money(sp.invest)}</span>`)
    + row(sw("#5a5a5a"), "Moved", `₹${money(sp.transfer)}`, "", "own transfers, card bills");
  if (m.review) html += row(icon("review"), `${m.review} unsorted`, `-₹${money(sp.unsorted_out)}${sp.unsorted_in ? ` / +₹${money(sp.unsorted_in)}` : ""}`,
    "warn", "click to sort them", 'data-review="1"');
  $("split").innerHTML = html + "</div>";

  const tot = spend.total || 1, max = spend.byCat.length ? spend.byCat[0].total : 1;
  $("cats").innerHTML = spend.byCat.length ? spend.byCat.map(c => {
    const cat = state.cats[c.id];
    return `<div class="row ${state.catFilter === c.id ? "on" : ""}" data-cat="${c.id}">${icon(cat.icon)}
      <span>${esc(cat.label)}<span class="n">${c.n}</span></span>
      <span class="v">₹${money(c.total)}</span><span class="p">${Math.round(c.total / tot * 100)}%</span>
      <div class="track"><div class="fill" style="width:${Math.max(1, c.total / max * 100)}%"></div></div></div>`;
  }).join("") : `<div class="empty-note">Nothing categorized as spending yet.</div>`;
}

// one balance per day: work out which day index 0 is, or fall back to day numbers
function trendDates(m, n) {
  const ds = m.ledger.map(r => r.date).sort();
  if (!ds.length) return null;
  const first = isoDay(ds[0]), last = isoDay(ds[ds.length - 1]);
  let start = null;
  if (Math.round((last - first) / DAY) + 1 === n) start = first;
  else if (m.id !== "all") {
    const ms = isoDay(m.id + "-01");
    const inMonth = new Date(ms.getFullYear(), ms.getMonth() + 1, 0).getDate();
    if (Math.round((last - ms) / DAY) + 1 === n || inMonth === n) start = ms;
  }
  return start ? k => new Date(start.getTime() + k * DAY) : null;
}

function renderTrend(m) {
  const b = m.balances;
  hideTrendCursor();
  if (!b.length) { $("trend").innerHTML = ""; $("trend-kv").innerHTML = ""; $("trend-meta").textContent = ""; state.trend = null; return; }
  const lo = Math.min(...b), hi = Math.max(...b), span = hi - lo || 1;
  const x = k => (b.length === 1 ? 150 : (k / (b.length - 1)) * 300);
  const y = v => 80 - ((v - lo) / span) * 72;
  const pts = b.map((v, k) => `${x(k).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const zero = lo < 0 && hi > 0
    ? `<line x1="0" x2="300" y1="${y(0)}" y2="${y(0)}" stroke="var(--red)" stroke-opacity=".6" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>` : "";
  $("trend").innerHTML = `
    <polygon points="0,86 ${pts} 300,86" fill="rgba(59,130,246,.15)"/>
    <polyline points="${pts}" fill="none" stroke="var(--blue)" stroke-width="1.5" vector-effect="non-scaling-stroke"/>
    <line x1="0" x2="300" y1="${y(lo)}" y2="${y(lo)}" stroke="#262626" stroke-dasharray="3 3" vector-effect="non-scaling-stroke"/>${zero}`;
  state.trend = { b, x, y, date: trendDates(m, b.length) };
  const end = b[b.length - 1];
  const st = (l, v, cls = "") => `<div><span class="label">${l}</span><span class="num ${cls}">${rupee(v)}</span></div>`;
  $("trend-kv").innerHTML = st("LOW", lo, lo < 0 ? "out" : "") + st("HIGH", hi, "in") + st("END", end, end < 0 ? "out" : "");
  $("trend-meta").textContent = `daily, ${b.length} days`;
}
function hideTrendCursor() { ["trend-x", "trend-dot", "trend-tip"].forEach(id => $(id).hidden = true); }
$("trend-wrap").onmousemove = e => {
  const t = state.trend;
  if (!t) return;
  const r = $("trend").getBoundingClientRect(), n = t.b.length;
  const k = n === 1 ? 0 : Math.round(Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (n - 1));
  const px = t.x(k) / 300 * r.width, py = t.y(t.b[k]) / 86 * r.height;
  const tip = $("trend-tip");
  $("trend-x").style.left = px + "px";
  Object.assign($("trend-dot").style, { left: px + "px", top: py + "px" });
  const when = t.date ? t.date(k).toLocaleString("en-GB", { day: "2-digit", month: "short" }).toUpperCase().replace(" ", "-") : `DAY ${k + 1}/${n}`;
  tip.innerHTML = `<span class="dim">${when}</span> <b class="${t.b[k] < 0 ? "out" : ""}">${rupee(t.b[k], true)}</b>`;
  ["trend-x", "trend-dot", "trend-tip"].forEach(id => $(id).hidden = false);
  tip.style.left = Math.max(0, Math.min(px + 10, r.width - tip.offsetWidth)) + "px";
};
$("trend-wrap").onmouseleave = hideTrendCursor;

function chip(t) {
  if (!t.category) return `<button class="chip todo" data-pick="${esc(t.key)}">${icon("review")}categorize</button>`;
  const c = state.cats[t.category];
  return `<button class="chip ${t.source === "auto" ? "auto" : ""}" data-pick="${esc(t.key)}" title="${esc(c.label)} · ${KIND_NOTE[c.kind]}${t.source === "auto" ? " · auto" : ""}">
    <span class="k-${c.kind}">${icon(c.icon)}</span>${esc(c.label)}</button>`;
}

function renderToolbar() {
  const d = state.data, ms = d.months, all = state.month === "all";
  const i = ms.indexOf(state.month);
  $("month").innerHTML = (all ? `<option value="all">ALL TIME</option>` : "") +
    ms.slice().reverse().map(m => `<option value="${m}">${monthLabel(m)}</option>`).join("");
  $("month").value = state.month || "";
  $("prev").disabled = all || i <= 0;
  $("next").disabled = all || i < 0 || i >= ms.length - 1;
  $("latest").disabled = !all && i === ms.length - 1;
  $("all").classList.toggle("on", all);
  $("all").disabled = !ms.length;
  const n = d.month ? d.month.review : 0;
  $("review-count").textContent = n;
  $("review-count").hidden = !n;
  $("review").classList.toggle("on", state.catFilter === "__review");
  const cf = state.catFilter && state.catFilter !== "__review" ? state.cats[state.catFilter] : null;
  $("catfilter").hidden = !cf;
  if (cf) $("catfilter").innerHTML = icon(cf.icon) + esc(cf.label) + icon("close");
}

function renderLedger() {
  const m = state.data && state.data.month;
  if (!m) return;
  const all = m.id === "all";
  const f = $("filter").value.trim().toLowerCase();
  const { key, dir } = state.sort;
  const val = {
    date: r => r.date, payee: r => String(r.payee).toLowerCase(),
    category: r => r.category ? state.cats[r.category].label : "\u0000",
    out: r => r.debit || null, in: r => r.credit || null, balance: r => r.balance,
  }[key];
  const rows = m.ledger
    .map((r, i) => [r, i])
    .filter(([r]) => !f || String(r.payee).toLowerCase().includes(f))
    .filter(([r]) => !state.catFilter || (state.catFilter === "__review" ? !r.category : r.category === state.catFilter))
    .sort(([a, i], [b, j]) => {
      const x = val(a), y = val(b);
      if (x === null && y !== null) return 1;
      if (y === null && x !== null) return -1;
      if (x < y) return -dir;
      if (x > y) return dir;
      return i - j;
    })
    .map(([r]) => r);
  state.rows = rows;
  if (state.sel >= rows.length) state.sel = rows.length - 1;
  document.querySelectorAll("#ledger-head th.sort").forEach(th => {
    const on = th.dataset.sort === key;
    th.classList.toggle("on", on);
    th.querySelector(".arrow").textContent = on ? (dir === 1 ? "▲" : "▼") : "";
  });
  const filtered = !!(f || state.catFilter);
  const out = rows.reduce((s, r) => s + (r.debit || 0), 0), inn = rows.reduce((s, r) => s + (r.credit || 0), 0);
  $("ledger-meta").textContent = `${rows.length} rows` + (filtered ? ` · out ₹${money(out)}` : "");
  const grouped = key === "date";
  let prev = null;
  $("rows").innerHTML = rows.map((r, idx) => {
    const k = [r.date, r.debit, r.credit, r.balance].join("|");
    const fresh = state.seen.size && !state.seen.has(k);
    const newDay = grouped && idx && r.date !== prev;  // a rule between days; every row still shows its date
    prev = r.date;
    const cls = [fresh ? "fresh" : "", newDay ? "newday" : "", idx === state.sel ? "sel" : ""].join(" ");
    return `<tr class="${cls}" data-i="${idx}"><td class="date">${dayLabel(r.date, all)}</td>
      <td class="payee" title="${esc(r.payee)}">${esc(r.payee)}</td>
      <td class="cat">${chip(r)}</td>
      <td class="r out">${r.debit ? "-" + money(r.debit, true) : ""}</td>
      <td class="r in">${r.credit ? money(r.credit, true) : ""}</td>
      <td class="r bal ${r.balance < 0 ? "out" : ""}">${money(r.balance, true)}</td></tr>`;
  }).join("") || `<tr><td colspan="6" class="empty-row">No transactions match.${filtered ? ` <button class="link" data-clear="1">Clear filters</button>` : ""}</td></tr>`;
  $("ledger-foot").innerHTML = rows.length
    ? `<tr><td colspan="3" class="dim">${filtered ? "FILTERED TOTAL" : "TOTAL"}</td><td class="r out">-${money(out, true)}</td><td class="r in">${money(inn, true)}</td><td></td></tr>` : "";
  m.ledger.forEach(r => state.seen.add([r.date, r.debit, r.credit, r.balance].join("|")));
}

function moveSel(step) {
  const n = state.rows.length;
  if (!n) return;
  state.sel = Math.max(0, Math.min(n - 1, (state.sel < 0 ? (step > 0 ? -1 : n) : state.sel) + step));
  document.querySelectorAll("#rows tr.sel").forEach(t => t.classList.remove("sel"));
  const tr = document.querySelector(`#rows tr[data-i="${state.sel}"]`);
  if (tr) { tr.classList.add("sel"); tr.scrollIntoView({ block: "nearest" }); }
}

function go(step) {
  if (!state.data || state.month === "all") return;
  const ms = state.data.months, i = ms.indexOf(state.month) + step;
  if (i >= 0 && i < ms.length) load(ms[i]);
}

// ============================ PORTFOLIO ============================

async function loadPortfolio() {
  try {
    state.port = await (await fetch("/api/portfolio")).json();
    state.stamp = state.port.stamp;
    renderOverview(); renderInvest(); renderHeadline(); renderNav();
  } catch { /* server stopped: the LIVE badge shows it */ }
}

function renderNav() {
  const p = state.port, d = state.data;
  $("nv-overview").textContent = p ? "₹" + money(p.net_worth) : "";
  const cash = d && d.accounts.length ? d.accounts.reduce((s, a) => s + (a.balance || 0), 0) : null;
  const n = d && d.month ? d.month.review : 0;
  $("nv-bank").innerHTML = (cash != null ? "₹" + money(cash) : "") + (n ? ` <span class="count" title="to review">${n}</span>` : "");
  $("nv-invest").textContent = p ? "₹" + money(investTotals(p).value) : "";
}

function renderHeadline() {
  const p = state.port, d = state.data;
  if (state.view === "bank") {
    $("hlabel").textContent = "CASH IN BANK";
    if (d && d.accounts.length) {
      $("accounts").textContent = d.accounts.map(a => `${a.bank} ••${a.last4}`).join(", ");
      $("cash").textContent = "₹" + money(d.accounts.reduce((s, a) => s + (a.balance || 0), 0), true);
      $("asof").textContent = " · as of " + fmtDate(d.accounts.map(a => a.as_of).sort()[0]);
    } else {
      $("accounts").textContent = "no bank statements yet";
      $("cash").textContent = "—"; $("asof").textContent = "";
    }
    const m = d && d.month;
    if (m) {
      const inc = m.split.income, spent = spendOf(m).total;
      heroSide([
        { label: "INCOME", v: rupee(inc), cls: "in", sub: periodLabel(m) },
        { label: "SPENT", v: rupee(spent), cls: "out", sub: inc ? `${Math.round(spent / inc * 100)}% of income` : "no income yet" },
      ]);
    } else heroSide([]);
    return;
  }
  if (!p) return;
  if (state.view === "overview") {
    $("hlabel").textContent = "NET WORTH";
    $("accounts").textContent = "bank + funds + gold, assets only";
    $("cash").textContent = "₹" + money(p.net_worth);
    $("asof").textContent = "";
    heroSide([]);
  } else {
    const T = investTotals(p);
    $("hlabel").textContent = "INVESTMENTS";
    $("accounts").textContent = p.cas ? `funds from your ${p.cas.source} statement, plus gold` : "no CAS yet";
    $("cash").textContent = "₹" + money(T.value);
    $("asof").textContent = p.cas ? " · units as of " + fmtDate(p.cas.as_of) : "";
    const items = [];
    if (T.cost != null) {
      items.push({ label: "INVESTED", v: "₹" + money(T.cost), sub: "what you paid" });
      const g = T.value - T.cost;
      items.push({ label: "GAIN", v: rupee(g), cls: g >= 0 ? "in" : "out", sub: `${g >= 0 ? "+" : ""}${(T.cost ? g / T.cost * 100 : 0).toFixed(1)}%` });
    }
    heroSide(items);
  }
}

function renderOverview() {
  const p = state.port;
  if (!p) return;
  const total = p.net_worth || 1;
  const parts = p.parts.filter(x => x.value);
  $("parts-meta").textContent = parts.length ? `${parts.length} places` : "";
  const groups = [["AVAILABLE NOW", parts.filter(x => NOW_PARTS.includes(x.label))], ["LONG TERM", parts.filter(x => !NOW_PARTS.includes(x.label))]]
    .filter(g => g[1].length);
  $("parts").innerHTML = groups.map(([g, xs]) => {
    const s = xs.reduce((a, x) => a + x.value, 0);
    return `<div class="grp"><span class="label">${g}</span><span class="v">₹${money(s)}</span><span class="p">${Math.round(s / total * 100)}%</span></div>`
      + xs.map(x => `<div class="row"><i style="background:${color(x.label)}"></i><span>${x.label}</span>
        <span class="v">₹${money(x.value)}</span><span></span></div>`).join("");
  }).join("") || `<span class="dim">Nothing yet. Sync your bank and CAS, or add gold.</span>`;
  $("alloc").innerHTML = parts.map(x => `<span style="flex:${x.value};background:${color(x.label)}" title="${x.label} ${Math.round(x.value / total * 100)}%"></span>`).join("");
}

function gainCell(cost, value) {
  if (cost == null) return `<td class="r dim">—</td>`;
  const g = value - cost, pct = cost ? (g / cost * 100).toFixed(1) : "0.0";
  return `<td class="r ${g >= 0 ? "in" : "out"}">${g >= 0 ? "+" : ""}${money(g)} <span class="dim">${g >= 0 ? "+" : ""}${pct}%</span></td>`;
}
const weightCell = (v, total, c) => `<td class="r"><span class="wbar"><i style="width:${v / total * 100}%;background:${c}"></i></span><span class="dim">${Math.round(v / total * 100)}%</span></td>`;

function renderInvest() {
  const p = state.port, gold = p.gold, funds = p.holdings;
  const fv = funds.reduce((s, h) => s + h.value, 0), fvd = fv || 1;
  const rows = funds.map(h => `<tr><td class="name" title="${esc(h.name)}">${esc(h.name)}</td>
    <td><span class="tag" style="color:${color(h.category)};border-color:${color(h.category)}">${h.category}</span></td>
    <td class="r">${units(h.quantity)}</td><td class="r">${h.cost == null ? "—" : money(h.cost)}</td>
    <td class="r">${money(h.value)}</td>${gainCell(h.cost, h.value)}${weightCell(h.value, fvd, color(h.category))}
    <td class="r dim">${fmtDate(h.price_date)}${h.live ? "" : " (CAS)"}</td></tr>`);
  if (funds.length) {
    const known = funds.filter(h => h.cost != null), cost = known.reduce((s, h) => s + h.cost, 0);
    rows.push(`<tr class="total"><td>TOTAL</td><td></td><td></td>
      <td class="r">${known.length ? money(cost) : "—"}</td><td class="r">${money(fv)}</td>
      ${known.length === funds.length ? gainCell(cost, fv) : `<td></td>`}<td></td><td></td></tr>`);
  }
  $("hold-rows").innerHTML = rows.join("");
  $("hold-table").hidden = !funds.length;
  $("hold-alloc").hidden = !funds.length;
  $("hold-alloc").innerHTML = funds.map(h => `<span style="flex:${h.value};background:${color(h.category)}" title="${esc(h.name)} ${Math.round(h.value / fvd * 100)}%"></span>`).join("");
  $("hold-empty").hidden = !!funds.length;
  $("hold-empty").textContent = "No funds yet. Once a CAS is in your Gmail, press SYNC.";
  $("hold-meta").textContent = funds.length ? plural(funds.length, "fund") : "";

  $("gold-rows").innerHTML = gold.lots.map(g => `<tr><td>${fmtDate(g.bought_on)}</td><td class="r">${units(g.grams)}</td>
    <td class="r">${money(g.paid, true)}</td><td class="r dim">${money(g.paid / Number(g.grams))}</td>
    <td class="r">${gold.rate ? money(g.value) : "—"}</td>${gold.rate ? gainCell(g.paid, g.value) : `<td class="r dim">—</td>`}
    <td class="dim">${esc(g.note)}</td>
    <td class="r"><button class="x" data-del="${g.id}" title="delete">×</button></td></tr>`).join("")
    || `<tr><td colspan="8" class="dim">No gold added yet. Press + ADD GOLD to record a purchase.</td></tr>`;

  const r = gold.rate, stale = r && r.purity !== gold.purity;
  if (gold.lots.length) {
    const avg = gold.paid / Number(gold.grams);
    let s = `<b>${units(gold.grams)} g</b> held · avg cost <b>₹${money(avg, true)}</b>/g`;
    if (r && r.per_gram) {
      const be = (avg / r.per_gram - 1) * 100;
      s += be > 0 ? ` · rate needs to rise <b class="out">${be.toFixed(1)}%</b> to break even` : ` · <b class="in">${(-be).toFixed(1)}%</b> above your cost`;
    }
    $("gold-sum").innerHTML = s;
  } else $("gold-sum").innerHTML = "";
  $("rate-info").innerHTML = !r ? "no rate yet"
    : r.source === "IBJA"
      ? `IBJA ${gold.purities[r.purity]} <b>₹${money(r.per_gram, true)}/g</b> · ${fmtDate(r.as_of)} ${r.session}`
      : `YOUR RATE <b>₹${money(r.per_gram, true)}/g</b> · set ${fmtDate(r.as_of)}`;
  $("purity").innerHTML = ["999", "916"].filter(k => gold.purities[k]).map(k =>
    `<button data-purity="${k}" class="${k === gold.purity ? "on" : ""}" title="${k} purity">${gold.purities[k]}</button>`).join("");
  $("gold-rate").hidden = !!(r && r.source === "IBJA" && !stale && !state.ibjaFailed);
  const d = $("gold-add").elements.date;
  if (!d.value) d.value = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

async function goldAction(action, body, done) {
  const r = await postJSON("/api/gold/" + action, body);
  if (r.status !== "ok") { toast("NOT SAVED · " + ((r.log || [""])[0]).toUpperCase(), true); return false; }
  state.ibjaFailed = !!r.warning;
  toast(r.warning ? r.warning.toUpperCase() : done, !!r.warning);
  await loadPortfolio();
  return true;
}
function openGoldForm() {
  $("gold-add").hidden = false;
  $("gold-open").hidden = true;
  $("gold-add").elements.grams.focus();
}
function closeGoldForm() {
  $("gold-add").hidden = true;
  $("gold-open").hidden = false;
}

// ============================== VIEWS ==============================

function setView(v) {
  if (!VIEWS.includes(v)) v = "overview";
  state.view = v;
  for (const name of VIEWS) $("view-" + name).hidden = name !== v;
  document.querySelectorAll(".menu button").forEach(b => b.classList.toggle("on", b.dataset.view === v));
  if (location.hash !== "#" + v) history.replaceState(null, "", "#" + v);
  renderHeadline();
}

// ============================ SYNC / LOGIN ============================

async function sync() {
  const btn = $("sync");
  if (btn.disabled) return;
  btn.disabled = true; btn.classList.add("busy"); $("sync-label").textContent = "SYNCING…";
  try {
    const r = await post("/api/sync");
    if (r.status === "login_needed") {
      $("loginbar").hidden = false;
      toast("GMAIL LOGIN NEEDED", true);
      return;
    }
    if (r.status === "busy") { toast("ALREADY SYNCING"); return; }
    $("loginbar").hidden = true;
    $("loglines").textContent = (r.log || []).join("\n");
    $("synclog").hidden = false;
    if (r.status === "error") { toast("SYNC FAILED · SEE LOG BELOW", true); return; }
    let msg = r.emails_new
      ? `${r.emails_new} NEW EMAIL${r.emails_new > 1 ? "S" : ""} · ${r.txns_new} NEW TRANSACTION${r.txns_new === 1 ? "" : "S"}`
      : "UP TO DATE · NO NEW STATEMENTS";
    if (r.cas_new) msg += " · HOLDINGS UPDATED";
    toast(r.emails_failed ? msg + ` · ${r.emails_failed} FAILED` : msg, !!r.emails_failed);
    await load(state.month);
    await loadPortfolio();
  } catch (e) {
    toast("SYNC FAILED · IS web.py RUNNING?", true);
  } finally {
    btn.disabled = false; btn.classList.remove("busy"); $("sync-label").textContent = "SYNC GMAIL";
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
    $("live").classList.remove("stale");
    if (stamp !== state.stamp) {
      const hadData = !!state.data;
      await load(state.month);
      await loadPortfolio();
      if (!hadData && !state.data) return;
      toast("NEW DATA LOADED");
    }
  } catch { $("live").classList.add("stale"); }
}

// ============================ COMMAND LINE ============================

function setLedgerFilter(q) { setView("bank"); $("filter").value = q; state.sel = -1; renderLedger(); }
function commands(q) {
  const d = state.data, list = [];
  const C = (code, label, group, run, hint = "") => list.push({ code, label, group, run, hint });
  C("OV", "Overview", "GO TO", () => setView("overview"), "1");
  C("BK", "Bank", "GO TO", () => setView("bank"), "2");
  C("IN", "Investments", "GO TO", () => setView("invest"), "3");
  C("SY", "Sync Gmail", "ACTION", sync, "S");
  C("RV", "Show transactions to review", "ACTION", () => { setView("bank"); setCatFilter("__review", true); }, "R");
  C("GA", "Add a gold purchase", "ACTION", () => { setView("invest"); openGoldForm(); });
  C("GR", "Refresh gold rate from IBJA", "ACTION", () => goldAction("refresh", {}, "GOLD RATE UPDATED"));
  C("LT", "Latest month", "PERIOD", () => { setView("bank"); load(null); }, "L");
  C("ALL", "All time", "PERIOD", () => { setView("bank"); load("all"); }, "A");
  if (d) d.months.slice().reverse().forEach(mm => C(monthLabel(mm), "Open this month", "PERIOD", () => { setView("bank"); load(mm); }));
  Object.values(state.cats).filter(c => c.kind === "spend")
    .forEach(c => C("CAT", c.label, "CATEGORY", () => { setView("bank"); setCatFilter(c.id, true); }));
  C("?", "Keyboard shortcuts", "HELP", openHelp, "?");
  q = q.trim();
  if (!q) return list;
  const Q = q.toUpperCase();
  const score = it => {
    const code = it.code.toUpperCase(), lab = it.label.toUpperCase();
    if (code === Q) return 100;
    if (code.startsWith(Q)) return 80;
    if (lab.startsWith(Q)) return 60;
    if (lab.includes(Q) || code.includes(Q)) return 40;
    return 0;
  };
  const hits = list.map(it => [it, score(it)]).filter(x => x[1]).sort((a, b) => b[1] - a[1]).map(x => x[0]);
  if (d && d.month) [...new Set(d.month.ledger.map(r => String(r.payee)))]
    .filter(pn => pn.toUpperCase().includes(Q)).slice(0, 5)
    .forEach(pn => hits.push({ code: "PY", label: pn, group: "PAYEE", run: () => setLedgerFilter(pn) }));
  hits.push({ code: "/", label: `Filter the ledger by “${q}”`, group: "SEARCH", run: () => setLedgerFilter(q) });
  return hits;
}
function openPalette() { $("palette").hidden = false; $("pal-q").value = ""; palRender(); $("pal-q").focus(); }
function closePalette() { $("palette").hidden = true; }
function palRender() {
  const items = commands($("pal-q").value).slice(0, 40);
  state.pal = { items, i: 0 };
  $("pal-list").innerHTML = items.map((it, idx) => `<button class="pal-it${idx === 0 ? " on" : ""}" data-i="${idx}">
    <span class="code">${esc(it.code)}</span><span class="lab">${esc(it.label)}</span><span class="grp">${it.group}</span>
    ${it.hint ? `<kbd>${it.hint}</kbd>` : "<span></span>"}</button>`).join("") || `<div class="pal-empty">No matches.</div>`;
}
function palMove(step) {
  const n = state.pal.items.length;
  if (!n) return;
  state.pal.i = (state.pal.i + step + n) % n;
  document.querySelectorAll(".pal-it").forEach((b, i) => b.classList.toggle("on", i === state.pal.i));
  const on = document.querySelector(".pal-it.on");
  if (on) on.scrollIntoView({ block: "nearest" });
}
function palRun(i) { const it = state.pal.items[i]; closePalette(); if (it) it.run(); }
$("pal-q").oninput = palRender;
$("pal-q").onkeydown = e => {
  if (e.key === "ArrowDown") { e.preventDefault(); palMove(1); }
  else if (e.key === "ArrowUp") { e.preventDefault(); palMove(-1); }
  else if (e.key === "Enter") { e.preventDefault(); palRun(state.pal.i); }
  else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
};
$("pal-list").onclick = e => { const b = e.target.closest("[data-i]"); if (b) palRun(Number(b.dataset.i)); };
$("palette").onclick = e => { if (e.target === $("palette")) closePalette(); };
function openHelp() { $("help").hidden = false; }
function closeHelp() { $("help").hidden = true; }
$("help").onclick = e => { if (e.target === $("help")) closeHelp(); };
$("cmd-open").onclick = openPalette;
$("help-open").onclick = openHelp;

// ============================ WIRING ============================

document.querySelectorAll(".menu button").forEach(b => b.onclick = () => setView(b.dataset.view));
$("sync").onclick = sync;
$("login").onclick = login;
$("logclose").onclick = () => { $("synclog").hidden = true; };
$("prev").onclick = () => go(-1);
$("next").onclick = () => go(1);
$("latest").onclick = () => load(null);
$("all").onclick = () => load(state.month === "all" ? null : "all");
$("month").onchange = e => load(e.target.value);
$("filter").oninput = () => { state.sel = -1; renderLedger(); };
function setCatFilter(f, force) {
  state.catFilter = force ? f : (state.catFilter === f ? null : f);
  state.sel = -1;
  if (state.data) render();
}
$("review").onclick = () => setCatFilter("__review");
$("catfilter").onclick = () => setCatFilter(null);
$("split").onclick = e => { if (e.target.closest("[data-review]")) setCatFilter("__review"); };
$("cats").onclick = e => { const r = e.target.closest("[data-cat]"); if (r) setCatFilter(r.dataset.cat); };

// ---------- category picker ----------
function openPicker(btn) {
  const t = state.data.month.ledger.find(r => r.key === btn.dataset.pick);
  if (!t) return;
  state.picking = t;
  const all = Object.values(state.cats);
  const grid = list => `<div class="grid">${list.map(c => `<button data-cat="${c.id}" data-label="${esc(c.label.toLowerCase())}" class="${t.category === c.id ? "on" : ""}">
    <span class="k-${c.kind}">${icon(c.icon)}</span>${esc(c.label)}</button>`).join("")}</div>`;
  const amount = t.debit ? `<span class="out">-₹${money(t.debit, true)}</span>` : `<span class="in">+₹${money(t.credit, true)}</span>`;
  const p = $("picker");
  p.innerHTML = `<div class="who" title="${esc(t.payee)}">${esc(t.payee)}</div>
    <div class="dim">${fmtDate(t.date)} · ${amount}${t.source === "auto" ? " · auto-sorted" : ""}</div>
    <input class="pick-q" id="pick-q" placeholder="type to find, Enter to pick" autocomplete="off">
    <h4>SPENDING</h4>${grid(all.filter(c => c.kind === "spend"))}
    <h4>NOT SPENDING</h4>${grid(all.filter(c => c.kind !== "spend"))}
    <label><input type="checkbox" id="pick-all" checked> every transaction from this payee</label>
    <div class="foot"><span class="dim">Esc to close</span>${t.source === "you" ? `<button class="link" id="pick-clear">clear my choice</button>` : ""}</div>`;
  p.hidden = false;
  const r = btn.getBoundingClientRect();
  const left = Math.min(r.left + scrollX, scrollX + innerWidth - p.offsetWidth - 12);
  const below = r.bottom + p.offsetHeight + 8 < innerHeight;
  p.style.left = Math.max(8, left) + "px";
  p.style.top = (below ? r.bottom + 6 : r.top - p.offsetHeight - 6) + scrollY + "px";
  const q = $("pick-q");
  q.oninput = () => {
    const s = q.value.trim().toLowerCase();
    p.querySelectorAll(".grid button").forEach(b => b.hidden = !!s && !b.dataset.label.includes(s));
  };
  q.onkeydown = e => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const first = [...p.querySelectorAll(".grid button")].find(b => !b.hidden);
    if (first) saveCategory(first.dataset.cat);
  };
  q.focus();
}
function closePicker() { $("picker").hidden = true; state.picking = null; }
async function saveCategory(category) {
  const t = state.picking;
  const everyOne = $("pick-all").checked;
  closePicker();
  const r = await postJSON("/api/category", { key: t.key, payee: t.payee, category, all: everyOne });
  if (r.status !== "ok") return toast("NOT SAVED · " + ((r.log || [""])[0]).toUpperCase(), true);
  toast(category ? `${state.cats[category].label.toUpperCase()}${everyOne ? " · ALL FROM " + String(t.payee).toUpperCase() : ""}` : "CLEARED");
  await load(state.month);
}
$("rows").onclick = e => {
  if (e.target.closest("[data-clear]")) { $("filter").value = ""; setCatFilter(null, true); return; }
  const b = e.target.closest("[data-pick]");
  const tr = e.target.closest("tr[data-i]");
  if (tr) {
    state.sel = Number(tr.dataset.i);
    document.querySelectorAll("#rows tr.sel").forEach(t => t.classList.remove("sel"));
    tr.classList.add("sel");
  }
  if (b) { e.stopPropagation(); openPicker(b); }
};
$("picker").onclick = e => {
  e.stopPropagation();
  const b = e.target.closest("[data-cat]");
  if (b) saveCategory(b.dataset.cat);
  if (e.target.id === "pick-clear") saveCategory("");
};
document.addEventListener("click", () => { if (state.picking) closePicker(); });

$("ledger-head").onclick = e => {
  const th = e.target.closest("th.sort");
  if (!th) return;
  const k = th.dataset.sort;
  state.sort = state.sort.key === k ? { key: k, dir: -state.sort.dir } : { key: k, dir: SORT_DEFAULT[k] };
  state.sel = -1;
  renderLedger();
};

$("gold-open").onclick = openGoldForm;
$("gold-cancel").onclick = closeGoldForm;
$("gold-add").onkeydown = e => { if (e.key === "Escape") closeGoldForm(); };
$("gold-add").onsubmit = e => {
  e.preventDefault();
  goldAction("add", Object.fromEntries(new FormData(e.target)), "GOLD ADDED").then(ok => {
    if (!ok) return;
    e.target.reset(); closeGoldForm(); renderInvest();
  });
};
$("gold-rate").onsubmit = e => {
  e.preventDefault();
  goldAction("rate", Object.fromEntries(new FormData(e.target)), "GOLD RATE SET").then(ok => { if (ok) e.target.reset(); });
};
$("rate-refresh").onclick = () => goldAction("refresh", {}, "GOLD RATE UPDATED");
$("purity").onclick = e => {
  const k = e.target.dataset && e.target.dataset.purity;
  if (k && k !== state.port.gold.purity) goldAction("purity", { purity: k }, "SWITCHED TO " + state.port.gold.purities[k]);
};
$("gold-rows").onclick = e => {
  const id = e.target.dataset && e.target.dataset.del;
  if (id && confirmDelete(e.target)) goldAction("delete", { id: Number(id) }, "DELETED");
};
function confirmDelete(btn) {
  if (btn.dataset.armed) return true;
  btn.dataset.armed = "1"; btn.textContent = "delete?"; btn.style.color = "var(--red)";
  setTimeout(() => { delete btn.dataset.armed; btn.textContent = "×"; btn.style.color = ""; }, 3000);
  return false;
}

document.addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    $("palette").hidden ? openPalette() : closePalette();
    return;
  }
  if (!$("palette").hidden) return;
  if (!$("help").hidden) { if (e.key === "Escape" || e.key === "?") closeHelp(); return; }
  if (e.key === "Escape" && state.picking) { closePicker(); return; }
  if (e.target === $("filter")) {
    if (e.key === "Escape") { $("filter").value = ""; state.sel = -1; renderLedger(); $("filter").blur(); }
    return;
  }
  if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === ":") { e.preventDefault(); openPalette(); return; }
  if (e.key === "?") { openHelp(); return; }
  if (e.key === "1" || e.key === "2" || e.key === "3") setView(VIEWS[Number(e.key) - 1]);
  if (e.key === "s" || e.key === "S") sync();
  if (state.view !== "bank") return;
  if (e.key === "ArrowLeft") go(-1);
  if (e.key === "ArrowRight") go(1);
  if (e.key === "l" || e.key === "L") load(null);
  if (e.key === "a" || e.key === "A") load(state.month === "all" ? null : "all");
  if (e.key === "/") { e.preventDefault(); $("filter").focus(); }
  if (e.key === "r" || e.key === "R") setCatFilter("__review");
  if (e.key === "j" || e.key === "J") moveSel(1);
  if (e.key === "k" || e.key === "K") moveSel(-1);
  if ((e.key === "c" || e.key === "C" || (e.key === "Enter" && e.target === document.body)) && state.sel >= 0) {
    const b = document.querySelector(`#rows tr[data-i="${state.sel}"] [data-pick]`);
    if (b) { e.preventDefault(); openPicker(b); }
  }
});
addEventListener("hashchange", () => setView(location.hash.slice(1)));
addEventListener("pagehide", () => navigator.sendBeacon("/api/bye"));

const params = new URLSearchParams(location.search);
const startView = location.hash.slice(1) || "overview";
history.replaceState(null, "", "/");
setView(startView);
Promise.all([load(null), loadPortfolio()]).then(() => {
  renderOverview(); renderHeadline(); renderNav();
  setInterval(poll, POLL_MS);
  if (params.get("login") === "ok") { toast("LOGGED IN · SYNCING"); sync(); }
  if (params.get("login") === "failed") toast("LOGIN FAILED · " + (params.get("why") || ""), true);
});
