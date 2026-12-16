/* ScalpScanner — веб-интерфейс скринера. Без сборки, чистый JS. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const LWC = window.LightweightCharts;

const state = {
  strategies: [],
  strategyByName: {},
  rows: [],
  prevPrices: {},
  sortKey: "turnover_24h",
  sortDir: -1,
  scan: null,
  scanFormFilled: false,
  signals: new Map(),   // id -> signal
  unseen: 0,
  activeTab: "screener",
  chart: null,
};

/* ---------------- форматирование ---------------- */
function fmtPrice(v) {
  if (v == null || isNaN(v)) return "—";
  const a = Math.abs(v);
  const d = a >= 100 ? 2 : a >= 1 ? 4 : a >= 0.01 ? 5 : 7;
  return Number(v).toLocaleString("ru-RU", { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtPct(v, digits = 2, sign = true) {
  if (v == null || isNaN(v)) return "—";
  const s = sign && v > 0 ? "+" : "";
  return s + Number(v).toFixed(digits).replace(".", ",") + "%";
}
function fmtUsd(v) {
  if (v == null || isNaN(v)) return "—";
  const a = Math.abs(v);
  if (a >= 1e9) return "$" + (v / 1e9).toFixed(2).replace(".", ",") + "B";
  if (a >= 1e6) return "$" + (v / 1e6).toFixed(1).replace(".", ",") + "M";
  if (a >= 1e3) return "$" + (v / 1e3).toFixed(0) + "K";
  return "$" + Number(v).toFixed(0);
}
function fmtNum(v, d = 2) {
  if (v == null || isNaN(v)) return "—";
  return Number(v).toLocaleString("ru-RU", { minimumFractionDigits: d, maximumFractionDigits: d });
}
function cls(v) { return v > 0 ? "up" : v < 0 ? "down" : ""; }
function timeAgo(ms) {
  if (!ms) return "—";
  const s = Math.max(0, (Date.now() - ms) / 1000);
  if (s < 60) return Math.round(s) + " с назад";
  if (s < 3600) return Math.round(s / 60) + " мин назад";
  if (s < 86400) return Math.round(s / 3600) + " ч назад";
  return Math.round(s / 86400) + " д назад";
}
function fmtTime(ms, withDate = true) {
  const d = new Date(ms);
  const t = d.toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });
  return withDate ? d.toLocaleDateString("ru-RU", { day: "2-digit", month: "2-digit" }) + " " + t : t;
}
const TF = { "1": "1м", "3": "3м", "5": "5м", "15": "15м", "30": "30м", "60": "1ч", "120": "2ч", "240": "4ч", "360": "6ч", "720": "12ч", "D": "1д" };
const tfLabel = (i) => TF[i] || i;
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
// lightweight-charts рисует время как UTC — сдвигаем на локальный часовой пояс
const chartTime = (ms) => Math.floor(ms / 1000) - new Date(ms).getTimezoneOffset() * 60;
const signalTime = (s) => (s.bar_time ? Number(s.bar_time) : Date.parse(s.created_at));

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  let data = null;
  try { data = await res.json(); } catch (_) { /* пусто */ }
  if (!res.ok) throw new Error((data && data.detail) || res.statusText || "Ошибка запроса");
  return data;
}

/* ---------------- вкладки ---------------- */
function showTab(name) {
  state.activeTab = name;
  $$("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $$(".tab").forEach((t) => t.classList.toggle("active", t.id === "tab-" + name));
  if (name === "signals") { state.unseen = 0; updateBadge(); }
  if (name === "chart") { ensureChart(); if (!state.chart.loaded) loadChart(); }
}
$$("#tabs button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

function openChart(symbol, interval, strategy) {
  $("#ch-symbol").value = symbol;
  if (interval) $("#ch-interval").value = interval;
  if (strategy) $("#ch-strategy").value = strategy;
  showTab("chart");
  loadChart();
}

/* ---------------- статус ---------------- */
function setPill(id, level, text, title) {
  const el = $(id);
  el.className = "pill " + level;
  el.textContent = "● " + text;
  if (title) el.title = title;
}
function renderStatus(data) {
  const age = data.updated_at ? (Date.now() / 1000 - data.updated_at) : null;
  if (data.error) setPill("#st-market", "bad", "Bybit", "Ошибка: " + data.error);
  else if (age != null && age < 30) setPill("#st-market", "ok", "Bybit", "Обновлено " + Math.round(age) + " с назад");
  else setPill("#st-market", "warn", "Bybit", "Нет свежих данных");

  const sc = data.scan;
  if (!sc) return;
  if (!sc.enabled) setPill("#st-scan", "", "Сканер выкл");
  else if (sc.errors && sc.errors.length) setPill("#st-scan", "warn", "Сканер " + tfLabel(sc.interval), sc.errors.slice(-1)[0]);
  else setPill("#st-scan", "ok", "Сканер " + tfLabel(sc.interval));
  setPill("#st-redis", sc.redis_ok ? "ok" : "", "Redis",
    sc.redis_ok ? "Сигналы пишутся в Redis-стрим" : "Redis не запущен — не обязателен для скринера");
  setPill("#st-tg", sc.telegram ? "ok" : "", "Telegram",
    sc.telegram ? "Сигналы уходят в Telegram" : "Задайте TG_BOT_TOKEN и TG_CHAT_ID в backend/.env");
}

/* ---------------- скринер ---------------- */
const scrTbody = $("#scr-table tbody");

function sortValue(r, key) {
  if (key === "rank") return r._rank;
  if (key === "symbol") return r.symbol;
  if (key === "signal_time") return r.signal ? signalTime(r.signal) : -Infinity;
  const v = r[key];
  return v == null ? -Infinity : v;
}

function renderScreener() {
  const q = $("#scr-search").value.trim().toUpperCase();
  const minT = Number($("#scr-turnover").value);
  const onlySig = $("#scr-only-signals").checked;
  let rows = state.rows.filter((r) =>
    (!q || r.symbol.includes(q)) && r.turnover_24h >= minT && (!onlySig || r.signal));
  const k = state.sortKey, d = state.sortDir;
  rows.sort((a, b) => {
    const va = sortValue(a, k), vb = sortValue(b, k);
    if (typeof va === "string") return va.localeCompare(vb) * d;
    return (va - vb) * d;
  });

  const html = rows.map((r) => {
    const prev = state.prevPrices[r.symbol];
    const flash = prev == null || prev === r.price ? "" : r.price > prev ? "flash-up" : "flash-down";
    const sig = r.signal;
    const sigHtml = sig
      ? `<span class="tag ${sig.side}">${sig.side === "long" ? "LONG" : "SHORT"}</span> <span class="muted">${esc(sig.strategy)} · ${tfLabel(sig.timeframe)} · ${timeAgo(signalTime(sig))}</span>`
      : `<span class="muted">—</span>`;
    const base = r.symbol.replace(/USDT$/, "");
    return `<tr data-sym="${r.symbol}">
      <td class="num muted">${r._rank}</td>
      <td class="sym">${esc(base)}<small>/USDT</small></td>
      <td class="num ${flash}">${fmtPrice(r.price)}</td>
      <td class="num ${cls(r.change_1h_pct)}">${fmtPct(r.change_1h_pct)}</td>
      <td class="num ${cls(r.change_24h_pct)}">${fmtPct(r.change_24h_pct)}</td>
      <td class="num">${fmtUsd(r.turnover_24h)}</td>
      <td class="num">${fmtPct(r.volatility_24h_pct, 1, false)}</td>
      <td class="num ${cls(r.funding_rate_pct)}">${fmtPct(r.funding_rate_pct, 4)}</td>
      <td class="num">${fmtUsd(r.open_interest_usd)}</td>
      <td>${sigHtml}</td>
    </tr>`;
  }).join("");
  scrTbody.innerHTML = html || `<tr><td colspan="10" class="empty">Ничего не найдено</td></tr>`;
  $("#scr-info").textContent = `${rows.length} из ${state.rows.length} монет`;
}

$$("#scr-table th").forEach((th) => th.addEventListener("click", () => {
  const key = th.dataset.key;
  if (state.sortKey === key) state.sortDir *= -1;
  else { state.sortKey = key; state.sortDir = key === "symbol" || key === "rank" ? 1 : -1; }
  $$("#scr-table th").forEach((h) => h.classList.remove("sorted-asc", "sorted-desc"));
  th.classList.add(state.sortDir > 0 ? "sorted-asc" : "sorted-desc");
  renderScreener();
}));
["#scr-search", "#scr-turnover", "#scr-only-signals"].forEach((s) =>
  $(s).addEventListener("input", renderScreener));
scrTbody.addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-sym]");
  if (tr) openChart(tr.dataset.sym);
});

async function pollScreener() {
  try {
    const data = await api("/api/screener");
    state.rows.forEach((r) => { state.prevPrices[r.symbol] = r.price; });
    state.rows = data.rows.map((r, i) => ({ ...r, _rank: i + 1 }));
    state.scan = data.scan;
    renderStatus(data);
    renderScreener();
    renderScanStatus();
    if (!state.scanFormFilled && data.scan) fillScanForm(data.scan);
    const dl = $("#symbols-list");
    if (!dl.childElementCount && state.rows.length) {
      dl.innerHTML = state.rows.map((r) => `<option value="${r.symbol}">`).join("");
    }
  } catch (err) {
    setPill("#st-market", "bad", "Нет связи", String(err.message || err));
    $("#scr-info").textContent = "нет связи с сервером скринера";
  } finally {
    setTimeout(pollScreener, 5000);
  }
}

/* ---------------- сканер: настройки ---------------- */
function fillScanForm(sc) {
  $("#scan-enabled").checked = sc.enabled;
  $("#scan-interval").value = sc.interval;
  $("#scan-top").value = sc.top_n;
  $("#scan-turnover").value = sc.min_turnover_usd;
  $("#scan-strats").innerHTML = state.strategies.map((s) =>
    `<label class="check" title="${esc(s.description)}"><input type="checkbox" value="${s.name}" ${sc.strategies.includes(s.name) ? "checked" : ""}> ${esc(s.title)}</label>`
  ).join("");
  state.scanFormFilled = true;
}

function renderScanStatus() {
  const sc = state.scan;
  if (!sc) return;
  const parts = [];
  if (sc.scanning) parts.push("сканирую…");
  else if (sc.last_scan_at) parts.push(`последний скан ${timeAgo(sc.last_scan_at * 1000)}, монет: ${sc.last_scan_symbols}`);
  if (sc.enabled && sc.next_scan_at) {
    const left = Math.max(0, sc.next_scan_at - Date.now() / 1000);
    parts.push(`следующий через ${left > 90 ? Math.round(left / 60) + " мин" : Math.round(left) + " с"}`);
  }
  if (!sc.enabled) parts.push("выключен");
  $("#scan-line").textContent = parts.join(" · ");
  $("#scan-errors").textContent = (sc.errors || []).join("\n");
}

function scanFormBody() {
  return {
    enabled: $("#scan-enabled").checked,
    interval: $("#scan-interval").value,
    top_n: Number($("#scan-top").value),
    min_turnover_usd: Number($("#scan-turnover").value),
    strategies: $$("#scan-strats input:checked").map((i) => i.value),
  };
}
$("#scan-save").addEventListener("click", async () => {
  const btn = $("#scan-save");
  btn.disabled = true;
  try {
    state.scan = await api("/api/scan/config", { method: "PUT", body: JSON.stringify(scanFormBody()) });
    renderScanStatus();
    btn.textContent = "Сохранено ✓";
    setTimeout(() => { btn.textContent = "Сохранить"; }, 1500);
  } catch (err) { alert(err.message); }
  finally { btn.disabled = false; }
});
$("#scan-now").addEventListener("click", async () => {
  const btn = $("#scan-now");
  btn.disabled = true;
  btn.textContent = "Сканирую…";
  try {
    await api("/api/scan/config", { method: "PUT", body: JSON.stringify(scanFormBody()) });
    const res = await api("/api/scan/run", { method: "POST" });
    res.new_signals.forEach((s) => addSignal(s, true));
    state.scan = res.status;
    renderScanStatus();
    $("#sig-info").textContent = `Скан завершён: новых сигналов ${res.new_signals.length}`;
  } catch (err) { alert(err.message); }
  finally { btn.disabled = false; btn.textContent = "Сканировать сейчас"; }
});

/* ---------------- сигналы ---------------- */
const sigTbody = $("#sig-table tbody");

function updateBadge() {
  const b = $("#sig-count");
  b.hidden = state.unseen === 0;
  b.textContent = state.unseen;
}

function renderSignals(highlightId) {
  const list = [...state.signals.values()].sort((a, b) => signalTime(b) - signalTime(a) || String(b.created_at).localeCompare(String(a.created_at)));
  $("#sig-empty").hidden = list.length > 0;
  sigTbody.innerHTML = list.slice(0, 500).map((s) => {
    const e = Number(s.entry), sl = Number(s.stop_loss), tp = Number(s.take_profit);
    const slPct = (sl - e) / e * 100, tpPct = (tp - e) / e * 100;
    const rr = Math.abs(tp - e) / Math.abs(e - sl);
    return `<tr data-sym="${esc(s.symbol)}" data-tf="${esc(s.timeframe)}" data-strat="${esc(s.strategy)}" class="${s.id === highlightId ? "new-row" : ""}">
      <td>${fmtTime(signalTime(s))}</td>
      <td class="sym">${esc(s.symbol)}</td>
      <td>${tfLabel(s.timeframe)}</td>
      <td>${esc((state.strategyByName[s.strategy] || {}).title || s.strategy)}</td>
      <td><span class="tag ${s.side}">${s.side === "long" ? "LONG" : "SHORT"}</span></td>
      <td class="num">${fmtPrice(e)}</td>
      <td class="num down">${fmtPrice(sl)} <span class="muted">${fmtPct(slPct)}</span></td>
      <td class="num up">${fmtPrice(tp)} <span class="muted">${fmtPct(tpPct)}</span></td>
      <td class="num">${isFinite(rr) ? fmtNum(rr, 2) : "—"}</td>
    </tr>`;
  }).join("");
}
sigTbody.addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-sym]");
  if (tr) openChart(tr.dataset.sym, tr.dataset.tf, tr.dataset.strat);
});

function beep() {
  try {
    const ctx = new (window.AudioContext || window.webkitAudioContext)();
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.connect(g); g.connect(ctx.destination);
    o.frequency.value = 880; g.gain.value = 0.08;
    o.start(); o.stop(ctx.currentTime + 0.18);
  } catch (_) { /* без звука */ }
}

function addSignal(s, isLive) {
  if (!s || !s.id || state.signals.has(s.id)) return;
  ["entry", "stop_loss", "take_profit", "confidence"].forEach((k) => { s[k] = Number(s[k]); });
  if (s.bar_time === "" || s.bar_time == null) delete s.bar_time;
  state.signals.set(s.id, s);
  if (isLive) {
    if (state.activeTab !== "signals") { state.unseen += 1; updateBadge(); }
    if ($("#sig-sound").checked) beep();
    if ($("#sig-notify").checked && "Notification" in window && Notification.permission === "granted") {
      new Notification(`${s.side === "long" ? "LONG" : "SHORT"} ${s.symbol} · ${tfLabel(s.timeframe)}`,
        { body: `${s.strategy}: вход ${fmtPrice(s.entry)}, стоп ${fmtPrice(s.stop_loss)}, тейк ${fmtPrice(s.take_profit)}` });
    }
  }
  renderSignals(isLive ? s.id : null);
}

$("#sig-notify").addEventListener("change", (e) => {
  if (e.target.checked && "Notification" in window && Notification.permission !== "granted") {
    Notification.requestPermission();
  }
});

function connectWs() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws/signals`);
  ws.onmessage = (ev) => { try { addSignal(JSON.parse(ev.data), true); } catch (_) { /* мусор */ } };
  ws.onclose = () => setTimeout(connectWs, 3000);
  const ping = setInterval(() => { if (ws.readyState === 1) ws.send("ping"); else clearInterval(ping); }, 25000);
}

/* ---------------- график ---------------- */
const chartOptions = (el) => ({
  width: el.clientWidth,
  height: el.clientHeight,
  layout: { background: { color: "#131a24" }, textColor: "#9aa6b8", fontSize: 12 },
  grid: { vertLines: { color: "#1b2431" }, horzLines: { color: "#1b2431" } },
  rightPriceScale: { borderColor: "#243041" },
  timeScale: { borderColor: "#243041", timeVisible: true, secondsVisible: false },
  crosshair: { mode: 0 },
});

function ensureChart() {
  if (state.chart) return;
  const el = $("#chart");
  if (!LWC) { el.innerHTML = '<div class="empty big">Не загрузилась библиотека графиков (нужен интернет для unpkg.com).</div>'; state.chart = { loaded: true, broken: true }; return; }
  const chart = LWC.createChart(el, chartOptions(el));
  const candles = chart.addCandlestickSeries({
    upColor: "#22c58b", downColor: "#f0506e", borderVisible: false,
    wickUpColor: "#22c58b", wickDownColor: "#f0506e",
  });
  const volume = chart.addHistogramSeries({ priceScaleId: "", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
  volume.priceScale().applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
  new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth, height: el.clientHeight })).observe(el);
  state.chart = { chart, candles, volume, emas: [], priceLines: [], loaded: false };
}

const EMA_COLORS = ["#4c9aff", "#f0b90b", "#c678dd", "#56b6c2"];

async function loadChart() {
  ensureChart();
  const c = state.chart;
  if (c.broken) return;
  c.loaded = true;
  const symbol = $("#ch-symbol").value.trim().toUpperCase();
  const interval = $("#ch-interval").value;
  const strategy = $("#ch-strategy").value;
  $("#ch-info").textContent = "загрузка…";
  try {
    const q = new URLSearchParams({ symbol, interval, limit: "1000" });
    if (strategy) q.set("strategy", strategy);
    const data = await api("/api/candles?" + q.toString());

    c.candles.setData(data.candles.map((k) => ({
      time: chartTime(k.open_time), open: k.open, high: k.high, low: k.low, close: k.close,
    })));
    c.volume.setData(data.candles.map((k) => ({
      time: chartTime(k.open_time), value: k.volume,
      color: k.close >= k.open ? "rgba(34,197,139,.35)" : "rgba(240,80,110,.35)",
    })));

    c.emas.forEach((s) => c.chart.removeSeries(s));
    c.emas = [];
    const legend = [`<span><b>${esc(data.symbol)}</b> · ${tfLabel(interval)}</span>`];
    Object.entries(data.emas).forEach(([name, pts], i) => {
      const color = EMA_COLORS[i % EMA_COLORS.length];
      const s = c.chart.addLineSeries({ color, lineWidth: 1.5, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      s.setData(pts.map((p) => ({ time: chartTime(p.time), value: p.value })));
      c.emas.push(s);
      legend.push(`<span><span class="swatch" style="background:${color}"></span>${esc(name)}</span>`);
    });

    const markers = [];
    data.trades.forEach((t) => {
      const win = t.pnl > 0;
      const color = win ? "#22c58b" : "#f0506e";
      const long = t.side === "long";
      markers.push({ time: chartTime(t.entry_time), position: long ? "belowBar" : "aboveBar", color,
        shape: long ? "arrowUp" : "arrowDown", text: long ? "L" : "S" });
      markers.push({ time: chartTime(t.exit_time), position: long ? "aboveBar" : "belowBar", color,
        shape: "circle", text: fmtPct(t.pnl_pct, 1) });
    });
    markers.sort((a, b) => a.time - b.time);
    c.candles.setMarkers(markers);

    c.priceLines.forEach((pl) => c.candles.removePriceLine(pl));
    c.priceLines = [];
    const last = [...state.signals.values()].filter((s) => s.symbol === symbol && s.timeframe === interval)
      .sort((a, b) => signalTime(b) - signalTime(a))[0];
    if (last) {
      c.priceLines.push(c.candles.createPriceLine({ price: last.stop_loss, color: "#f0506e", lineStyle: 2, lineWidth: 1, title: "стоп" }));
      c.priceLines.push(c.candles.createPriceLine({ price: last.take_profit, color: "#22c58b", lineStyle: 2, lineWidth: 1, title: "тейк" }));
      c.priceLines.push(c.candles.createPriceLine({ price: last.entry, color: "#9aa6b8", lineStyle: 2, lineWidth: 1, title: "вход" }));
      legend.push(`<span>последний сигнал: <b>${fmtTime(signalTime(last))}</b></span>`);
    }

    const m = data.metrics;
    if (m) {
      legend.push(`<span>сделок на графике: <b>${m.trades}</b>, прибыльных <b>${fmtPct(m.winrate_pct, 0, false)}</b>,
        итог <b class="${cls(m.total_return_pct)}">${fmtPct(m.total_return_pct)}</b> (риск 1%/сделку, с комиссиями)</span>`);
    }
    $("#ch-legend").innerHTML = legend.join("");
    c.chart.timeScale().fitContent();
    $("#ch-info").textContent = `${data.candles.length} свечей · обновлено ${fmtTime(Date.now(), false)}`;
  } catch (err) {
    $("#ch-info").textContent = "Ошибка: " + err.message;
  }
}
$("#ch-load").addEventListener("click", loadChart);
$("#ch-symbol").addEventListener("keydown", (e) => { if (e.key === "Enter") loadChart(); });
["#ch-interval", "#ch-strategy"].forEach((s) => $(s).addEventListener("change", loadChart));

/* ---------------- бэктест ---------------- */
function renderParamInputs() {
  const s = state.strategyByName[$("#bt-strategy").value];
  $("#bt-strat-desc").textContent = s ? s.description : "";
  $("#bt-params").innerHTML = (s ? s.params : []).map((p) =>
    `<label>${esc(p.label)}<input type="number" data-param="${p.name}" value="${p.default}" step="${p.step}"></label>`
  ).join("");
}
$("#bt-strategy").addEventListener("change", renderParamInputs);
$("#bt-sizing").addEventListener("change", () => {
  const fixed = $("#bt-sizing").value === "fixed";
  $("#bt-fixed-wrap").hidden = !fixed;
  $("#bt-risk-wrap").hidden = fixed;
});

$("#bt-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const params = {};
  $$("#bt-params input").forEach((i) => { params[i.dataset.param] = Number(i.value); });
  const body = {
    symbols: $("#bt-symbols").value.split(/[,\s;]+/).filter(Boolean),
    interval: $("#bt-interval").value,
    days: Number($("#bt-days").value),
    strategy: $("#bt-strategy").value,
    params,
    fee_pct: Number($("#bt-fee").value),
    slippage_pct: Number($("#bt-slip").value),
    sizing: $("#bt-sizing").value,
    risk_pct: Number($("#bt-risk").value),
    fixed_usd: Number($("#bt-fixed").value),
    initial_equity: Number($("#bt-equity").value),
    max_bars_in_trade: Number($("#bt-maxbars").value),
  };
  const btn = $("#bt-run");
  btn.disabled = true;
  const t0 = Date.now();
  const timer = setInterval(() => {
    $("#bt-progress").textContent = `Считаю… ${Math.round((Date.now() - t0) / 1000)} с (первый раз качается история)`;
  }, 500);
  try {
    const data = await api("/api/backtest", { method: "POST", body: JSON.stringify(body) });
    renderBacktest(data, body);
    $("#bt-progress").textContent = `Готово за ${data.elapsed_sec} с`;
  } catch (err) {
    $("#bt-progress").textContent = "Ошибка: " + err.message;
  } finally {
    clearInterval(timer);
    btn.disabled = false;
  }
});

function verdict(m) {
  if (!m.trades) return ["warn", "Сделок нет", "Стратегия не дала ни одного сигнала на этом периоде. Попробуйте другой таймфрейм, монеты или параметры."];
  if ((m.total_return_ideal_pct ?? 0) <= 0) return ["bad", "Преимущества нет даже без комиссий",
    "Стратегия в минусе на идеальном исполнении. Настройкой комиссий и размера позиции это не исправить — нужно менять саму логику входа/выхода."];
  if (m.total_return_pct <= 0) return ["warn", "Без комиссий в плюсе, с комиссиями — в минусе",
    "Сигналы имеют небольшое преимущество, но его съедают издержки. Помогут: реже торговать, более крупный таймфрейм, тейк дальше от входа, лимитные ордера."];
  if (m.trades < 30) return ["warn", "В плюсе, но сделок слишком мало",
    "Меньше 30 сделок — результат может быть случайностью. Увеличьте период или число монет."];
  return ["ok", "В плюсе на истории",
    "Проверьте на другом периоде, который не использовали для подбора параметров, и затем на demo/testnet. Прошлый результат не гарантирует будущего."];
}

function card(k, v, s = "", c = "") {
  return `<div class="card"><div class="k">${k}</div><div class="v ${c}">${v}</div>${s ? `<div class="s">${s}</div>` : ""}</div>`;
}

function renderBacktest(data, body) {
  const m = data.summary.metrics;
  const [lvl, title, text] = verdict(m);
  const strat = state.strategyByName[body.strategy];
  const pf = (v) => (v == null ? "∞" : fmtNum(v, 2));
  const root = $("#bt-results");
  root.innerHTML = `
    <div class="verdict ${lvl}"><b>${title}</b>${text}</div>
    <div class="cards">
      ${card("Итог с комиссиями", fmtPct(m.total_return_pct), `${fmtNum(m.total_pnl, 2)} $ на ${data.results.length} × ${fmtNum(body.initial_equity, 0)} $`, cls(m.total_return_pct))}
      ${card("Итог без комиссий", fmtPct(m.total_return_ideal_pct), "идеальное исполнение", cls(m.total_return_ideal_pct))}
      ${card("Прибыльных сделок", fmtPct(m.winrate_pct, 1, false), `${m.wins} / ${m.losses} · тейков ${m.takes}, стопов ${m.stops}`)}
      ${card("Profit factor", pf(m.profit_factor), `без комиссий: ${pf(m.profit_factor_ideal)}`, m.profit_factor != null && m.profit_factor < 1 ? "down" : "up")}
      ${card("Средняя прибыль / убыток", `${fmtPct(m.avg_win_pct, 2)}`, `убыток ${fmtPct(m.avg_loss_pct, 2)} от позиции`)}
      ${card("Ожидание на сделку", fmtNum(m.expectancy_r, 3) + " R", "R — размер риска на сделку", cls(m.expectancy_r))}
      ${card("Макс. просадка", fmtPct(-m.max_drawdown_pct, 1), "", "down")}
      ${card("Сделок", m.trades, `пропущено: ${m.skipped}, в среднем ${fmtNum(m.avg_bars_in_trade, 1)} свечей`)}
      ${card("Комиссии", fmtNum(m.fees_paid, 2) + " $")}
      ${card("Купить и держать", fmtPct(m.buy_hold_pct), "среднее по монетам", cls(m.buy_hold_pct))}
    </div>
    <div class="section-title"><h3>Кривая капитала</h3><span class="muted small">
      <span class="swatch" style="background:#f0b90b"></span>с комиссиями
      <span class="swatch" style="background:#4c9aff;margin-left:10px"></span>без комиссий</span></div>
    <div class="eq-chart" id="eq-chart"></div>
    <div class="section-title"><h3>По монетам</h3></div>
    <div class="table-wrap"><table class="grid"><thead><tr>
      <th>Монета</th><th class="num">Сделок</th><th class="num">Прибыльных</th><th class="num">PF</th>
      <th class="num">Итог</th><th class="num">Без комиссий</th><th class="num">Просадка</th><th class="num">Купить и держать</th>
    </tr></thead><tbody>
      ${data.results.map((r) => { const x = r.metrics; return `<tr data-sym="${r.symbol}">
        <td class="sym">${r.symbol}</td><td class="num">${x.trades}</td><td class="num">${fmtPct(x.winrate_pct, 1, false)}</td>
        <td class="num">${pf(x.profit_factor)}</td><td class="num ${cls(x.total_return_pct)}">${fmtPct(x.total_return_pct)}</td>
        <td class="num ${cls(x.total_return_ideal_pct)}">${fmtPct(x.total_return_ideal_pct)}</td>
        <td class="num down">${fmtPct(-x.max_drawdown_pct, 1)}</td><td class="num ${cls(x.buy_hold_pct)}">${fmtPct(x.buy_hold_pct)}</td>
      </tr>`; }).join("")}
    </tbody></table></div>
    <div class="section-title"><h3>Сделки</h3><span class="muted small" id="bt-trades-info"></span>
      <span class="spacer"></span><button id="bt-csv">Скачать CSV</button></div>
    <div class="table-wrap"><table class="grid"><thead><tr>
      <th>Вход</th><th>Выход</th><th>Монета</th><th>Сторона</th><th class="num">Цена входа</th><th class="num">Цена выхода</th>
      <th>Причина</th><th class="num">Результат</th><th class="num">R</th>
    </tr></thead><tbody id="bt-trades"></tbody></table></div>
    <p class="muted small">Стратегия: ${esc(strat ? strat.title : body.strategy)} · ${tfLabel(body.interval)} · ${body.days} дн ·
      параметры: ${esc(JSON.stringify(data.results[0] ? data.results[0].params : body.params))}</p>`;

  const trades = data.results.flatMap((r) => r.trades).sort((a, b) => b.exit_time - a.exit_time);
  const totalTrades = data.results.reduce((a, r) => a + (r.trades_total || r.trades.length), 0);
  const REASON = { stop: "стоп", take: "тейк", time: "по времени", end: "конец периода" };
  $("#bt-trades").innerHTML = trades.slice(0, 300).map((t) => `<tr data-sym="${t.symbol}">
    <td>${fmtTime(t.entry_time)}</td><td>${fmtTime(t.exit_time)}</td><td class="sym">${t.symbol}</td>
    <td><span class="tag ${t.side}">${t.side === "long" ? "LONG" : "SHORT"}</span></td>
    <td class="num">${fmtPrice(t.entry)}</td><td class="num">${fmtPrice(t.exit)}</td>
    <td>${REASON[t.reason] || t.reason}</td>
    <td class="num ${cls(t.pnl)}">${fmtNum(t.pnl, 2)} $ <span class="muted">${fmtPct(t.pnl_pct)}</span></td>
    <td class="num ${cls(t.r_multiple)}">${fmtNum(t.r_multiple, 2)}</td></tr>`).join("");
  $("#bt-trades-info").textContent = `показаны последние ${Math.min(300, trades.length)} из ${totalTrades}`;
  $$("#bt-results tr[data-sym]").forEach((tr) => tr.addEventListener("click", () =>
    openChart(tr.dataset.sym, body.interval, body.strategy)));

  $("#bt-csv").addEventListener("click", () => {
    const cols = ["symbol", "side", "entry_time", "exit_time", "entry", "exit", "stop_loss", "take_profit", "qty", "reason", "pnl", "pnl_ideal", "fees", "pnl_pct", "r_multiple", "bars"];
    const lines = [cols.join(";")].concat(trades.map((t) => cols.map((k) =>
      k.endsWith("_time") ? new Date(t[k]).toLocaleString("ru-RU") : String(t[k]).replace(".", ",")).join(";")));
    const blob = new Blob(["﻿" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `backtest_${body.strategy}_${body.interval}.csv`;
    a.click();
  });

  const el = $("#eq-chart");
  if (!LWC) return;
  const chart = LWC.createChart(el, chartOptions(el));
  const toPts = (key) => {
    const pts = [];
    data.summary.equity_curve.forEach((p) => {
      const t = chartTime(p.time);
      if (pts.length && pts[pts.length - 1].time >= t) pts[pts.length - 1].value = p[key];
      else pts.push({ time: t, value: p[key] });
    });
    return pts;
  };
  chart.addLineSeries({ color: "#4c9aff", lineWidth: 1.5, priceLineVisible: false }).setData(toPts("equity_ideal"));
  chart.addLineSeries({ color: "#f0b90b", lineWidth: 2, priceLineVisible: false }).setData(toPts("equity"));
  chart.timeScale().fitContent();
  new ResizeObserver(() => chart.applyOptions({ width: el.clientWidth, height: el.clientHeight })).observe(el);
}

/* ---------------- старт ---------------- */
async function init() {
  try {
    state.strategies = await api("/api/strategies");
  } catch (err) {
    state.strategies = [];
  }
  state.strategies.forEach((s) => { state.strategyByName[s.name] = s; });
  const opts = state.strategies.map((s) => `<option value="${s.name}">${esc(s.title)}</option>`).join("");
  $("#bt-strategy").innerHTML = opts;
  $("#ch-strategy").innerHTML = `<option value="">без стратегии</option>` + opts;
  $("#ch-strategy").value = state.strategies.length ? state.strategies[0].name : "";
  renderParamInputs();

  try {
    const { signals } = await api("/api/signals?limit=300");
    signals.forEach((s) => addSignal(s, false));
  } catch (_) { /* позже придут по WebSocket */ }
  renderSignals();
  connectWs();
  pollScreener();
  setInterval(renderScanStatus, 1000);
}
init();
