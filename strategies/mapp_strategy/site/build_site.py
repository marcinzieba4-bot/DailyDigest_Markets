#!/usr/bin/env python3
"""Build (and optionally publish) RetailPulse's pages in the Discretionary AI section of zembihf.xyz.

    python site/build_site.py --state site/build/state            # build into site/build/www/
    python site/build_site.py --state site/build/state --deploy   # build, back up what it replaces, upload, invalidate

Site layout (shared with the other Discretionary AI strategies, see CycleAnalyzer scripts/site_discretionary.py):
    /discretionary-ai/                          hub; renders from the registry below
    /data/discretionary-ai/registry.json        one entry per strategy; this script upserts only RetailPulse's
    /data/discretionary-ai/retailpulse.json     live state
    /discretionary-ai/retailpulse/{now,strategy,backtest,trades}/index.html
    /discretionary-ai/retailpulse/data/*.csv    downloads

The hub page is not rebuilt: at deploy its embedded registry copy and no-script list are patched in place,
so another strategy's hub code and entry stay untouched. Every replaced object is backed up first.
Credentials: AWS_Key / AWS_Pass (or the standard AWS variables).
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import shutil
import time
from datetime import date, datetime, timezone
from pathlib import Path

import markdown

STRAT = Path(__file__).resolve().parents[1]
DOC = STRAT / "STRATEGY.md"
BUILD = STRAT / "site" / "build" / "www"
BUCKET, PREFIX, DIST = "s3bucketmz", "veerock-site/static", "E15IJW4438D21G"
SID, NAME = "retailpulse", "RetailPulse"
BASE = f"/discretionary-ai/{SID}"
TABS = [("now", "What is on now"), ("strategy", "Strategy"), ("backtest", "Backtest"), ("trades", "Trades")]
REPORTS_URL = "https://d7g7nkeytae81.cloudfront.net/reports/index.html"
MINUS = "−"
HTML_H = {"ContentType": "text/html; charset=utf-8", "CacheControl": "public, max-age=60, must-revalidate"}

# Alternatives tested (one rule changed each; see STRATEGY.md section 5 and the repository backtests).
ALTERNATIVES = [
    ("RetailPulse (chosen)", "+22.31%", "−3.55%", "1.17", "reference", True),
    ("Add a fixed-dollar SPY short hedge", "+7.98%", "−4.32%", "0.55", "the hedge cost more than it saved", False),
    ("Add a daily beta SPY hedge", "+0.78%", "−7.11%", "0.07", "worse on every measure", False),
    ("−5% stop-loss (resting order)", "+19.25%", "−3.97%", "1.09", "sold dips that recovered", False),
    ("−8% stop-loss (resting order)", "+22.01%", "−2.93%", "1.19", "the gain comes from one trade", False),
    ("−10% stop-loss (resting order)", "+20.08%", "−3.55%", "1.08", "worse", False),
    ("−5% / −8% / −10% stop on the daily close", "+20.46% to +20.93%", "−3.24% to −3.55%", "1.10–1.15", "worse", False),
    ("Skip themes whose text is unfavourable", "+21.33%", "−3.55%", "1.21", "no reliable edge", False),
    ("Trade only themes whose text is favourable", "+13.11%", "−3.55%", "1.20", "drops the best trades", False),
    ("Remove GLD from the universe", "+21.05%", "−2.98%", "1.04", "worse; gold themes that passed the trend check beat SPY 68% of the time", False),
    ("Free the window when the trend check fails *", "+13.55% vs +19.05%", "−8.56% vs −3.55%", "", "more trades, worse results", False),
    ("Sector-versus-SPY trend check *", "+18.71% vs +19.05%", "−3.55%", "", "no better", False),
]


# ----------------------------------------------------------------------------- formatting
def e(x) -> str:
    return html.escape("" if x is None else str(x))


def sg(x, nd=2, unit="%"):
    if x is None:
        return "—"
    if round(abs(x), nd) == 0:
        return f"{0:.{nd}f}{unit}"
    return ("+" if x > 0 else MINUS) + f"{abs(x):,.{nd}f}{unit}"


def money(x, sign=True):
    if x is None:
        return "—"
    return ((("+" if x > 0 else "") if sign else "") + ("" if x >= 0 else MINUS)) + f"${abs(x):,.0f}"


def cls(x):
    return "" if x is None or round(x, 4) == 0 else ("pos" if x > 0 else "neg")


def day(s, year=True) -> str:
    if not s:
        return "—"
    d = date.fromisoformat(s[:10])
    return d.strftime("%-d %b %Y") if year else d.strftime("%-d %b")


def dow(s) -> str:
    return date.fromisoformat(s[:10]).strftime("%a %-d %b")


def title_of(h: str) -> str:
    return h.split(" ")[0].strip().rstrip("—").strip() if h else ""


# ----------------------------------------------------------------------------- page shell (matches the hub's other strategies)
CSS = """
:root{color-scheme:light;--bg:#ffffff;--panel:#fbfbf8;--ink:#12122a;--ink2:#565b78;--faint:#8b90ab;--line:#e5e5ee;
--gold:#9a6f12;--gold2:#c9a961;--fx:#2a78d6;--cv:#1baf7a;--pos:#15803d;--neg:#dc2626;--warn:#b45309;
--sans:'Inter',system-ui,-apple-system,sans-serif;--serif:'Playfair Display',Georgia,serif;--mono:ui-monospace,SFMono-Regular,Menlo,monospace}
*{box-sizing:border-box}
html,body{background:var(--bg)}
body{color:var(--ink);font-family:var(--sans);line-height:1.55;margin:0;font-size:15px;-webkit-text-size-adjust:100%}
.wrap{max-width:1120px;margin:0 auto;padding:22px max(16px,env(safe-area-inset-left,0px)) 56px}
.topnav{border-bottom:1px solid var(--line);background:#fff;position:sticky;top:0;z-index:5}
.topnav .in{max-width:1120px;margin:0 auto;padding:10px 16px;display:flex;gap:14px;align-items:center;flex-wrap:wrap}
.topnav a{color:var(--ink2);text-decoration:none;font-size:13.5px;font-weight:600;padding:5px 11px;border-radius:999px;border:1px solid transparent}
.topnav a:hover{border-color:var(--line);color:var(--ink)}
.topnav a.on{background:var(--gold);color:#fff}
.topnav .brand{font-family:var(--serif);font-weight:700;font-size:16px;color:var(--ink);padding:0;margin-right:6px}
.topnav .brand span{color:var(--gold)}
html.embedded .topnav{display:none}
html.embedded .wrap{max-width:none;padding:6px 0 40px}
h1,h2,h3{line-height:1.2;margin:0;text-wrap:balance}
h1{font-family:var(--serif);font-size:30px;font-weight:700}
h2{font-family:var(--serif);font-size:22px;font-weight:700;margin:40px 0 6px}
h3{font-size:15px;font-weight:700;margin:22px 0 8px}
p{margin:8px 0;max-width:78ch}
.eyebrow{font-size:11.5px;letter-spacing:.12em;text-transform:uppercase;color:var(--gold);font-weight:700;margin-bottom:6px;display:flex;align-items:center;gap:8px}
.eyebrow:before{content:"";width:22px;height:1px;background:var(--gold)}
.sub{color:var(--ink2);font-size:14px}
.note{color:var(--faint);font-size:12.5px}
.grid{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(150px,1fr))}
.grid2{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(320px,1fr))}
.tile{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:0}
.tile .k{font-size:11px;letter-spacing:.07em;text-transform:uppercase;color:var(--ink2);font-weight:600}
.tile .v{font-family:var(--serif);font-size:25px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px}
.tile .s{font-size:12px;color:var(--ink2);font-variant-numeric:tabular-nums}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin:12px 0;min-width:0}
.action{border:1px solid var(--gold2);background:linear-gradient(180deg,#fffdf6,#fff);border-radius:12px;padding:16px 18px;margin:18px 0}
.action h3{margin:0 0 8px;font-family:var(--serif);font-size:18px}
.action ul{margin:0;padding-left:18px}.action li{margin:6px 0;max-width:none}
.chart{position:relative;height:300px;max-width:100%}.chart.sm{height:230px}.chart.xs{height:200px}
.tscroll{overflow-x:auto;max-width:100%;-webkit-overflow-scrolling:touch}
table{border-collapse:collapse;width:100%;font-size:13px;font-variant-numeric:tabular-nums}
th,td{padding:6px 8px;border-bottom:1px solid var(--line);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left}
th{color:var(--ink2);font-weight:600;font-size:11px;text-transform:uppercase;letter-spacing:.05em;background:#fff;position:sticky;top:0}
td.l,th.l{text-align:left}
td.txt{white-space:normal;min-width:220px;max-width:420px}
tr.hl td{background:#fffaeb}
.pos{color:var(--pos)}.neg{color:var(--neg)}.muted{color:var(--faint)}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11.5px;font-weight:600;border:1px solid var(--line);color:var(--ink2);background:#fff;white-space:nowrap}
.pill.on{color:var(--pos);border-color:var(--pos);background:#f0fdf4}
.pill.off{color:var(--neg);border-color:#f3b4b4;background:#fef2f2}
.pill.warn{color:var(--warn);border-color:#f5cf8e;background:#fffbeb}
.pill.gold{color:var(--gold);border-color:var(--gold2);background:#fffdf6}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12.5px;color:var(--ink2);margin:4px 0 6px}
.legend i{display:inline-block;width:14px;height:3px;border-radius:2px;margin-right:6px;vertical-align:middle}
details{margin:8px 0}summary{cursor:pointer;color:var(--gold);font-weight:600;font-size:13.5px}
.doc{max-width:820px}
.doc h1{font-size:34px;margin-bottom:6px}.doc h2{margin-top:34px}.doc h3{font-size:16px}
.doc table{margin:12px 0 16px;font-size:13px}.doc td,.doc th{white-space:normal}
.doc ol,.doc ul{padding-left:22px}.doc li{margin:5px 0;max-width:78ch}
.doc code{font-family:var(--mono);font-size:12.5px;background:#f6f6f9;border-radius:4px;padding:1px 4px}
input.filter{font:inherit;font-size:13px;padding:7px 10px;border:1px solid var(--line);border-radius:8px;min-width:220px;max-width:100%}
.dl a{color:var(--gold);font-weight:600;text-decoration:none;margin-right:14px;font-size:13.5px}
.heat td{font-size:12px;min-width:46px;text-align:center}
.heat td:first-child{text-align:left}
footer.pg{margin-top:44px;border-top:1px solid var(--line);padding-top:12px;color:var(--faint);font-size:12px}
@media (max-width:640px){h1{font-size:24px}h2{font-size:19px}.tile .v{font-size:21px}.chart{height:240px}}
"""

FRAME_JS = """
(function(){
  var inFrame=false;try{inFrame=window.self!==window.top}catch(e){inFrame=true}
  if(inFrame)document.documentElement.classList.add('embedded');
  function post(){if(!inFrame)return;try{parent.postMessage({daiHeight:document.documentElement.scrollHeight,daiPage:location.pathname},location.origin)}catch(e){}}
  window.addEventListener('load',post);
  document.addEventListener('DOMContentLoaded',function(){
    if(window.ResizeObserver){new ResizeObserver(post).observe(document.body)}else{setInterval(post,1000)}
    post();
  });
  document.addEventListener('toggle',post,true);
})();
"""

CHART_HELPERS = r"""
function C(id,cfg){var el=document.getElementById(id);if(!el||!window.Chart)return;return new Chart(el,cfg)}
var GRID='#eeeef3',TICK='#8b90ab';
function base(yfmt,nd){nd=(nd===undefined)?2:nd;return{responsive:true,maintainAspectRatio:false,animation:false,interaction:{mode:'index',intersect:false},
 plugins:{legend:{display:false},tooltip:{callbacks:{label:function(c){return ' '+c.dataset.label+': '+(c.parsed.y>0?'+':'')+c.parsed.y.toFixed(nd)+(yfmt||'%')}}}},
 scales:{x:{grid:{display:false},ticks:{color:TICK,maxTicksLimit:8,autoSkip:true,maxRotation:0}},y:{grid:{color:GRID},ticks:{color:TICK,callback:function(v){return v+(yfmt||'%')}}}}}}
function line(label,data,color,w,fill){return{label:label,data:data,borderColor:color,backgroundColor:fill||color,borderWidth:w||2,pointRadius:0,tension:0,fill:!!fill}}
"""


def shell(title: str, active: str, body: str, data: dict | None = None, charts: str = "") -> str:
    nav = "".join(f'<a href="{BASE}/{k}/index.html" class="{"on" if k == active else ""}">{e(v)}</a>' for k, v in TABS)
    js_data = f"<script>window.D={json.dumps(data, separators=(',', ':'))};</script>" if data is not None else ""
    chart_js = ('<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>'
                f"<script>{CHART_HELPERS}{charts}</script>") if charts else ""
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} — ZembiHF</title><meta name="description" content="RetailPulse, a Discretionary AI strategy on ZembiHF: {e(title)}.">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700&family=Playfair+Display:wght@700&display=swap">
<style>{CSS}</style><script>{FRAME_JS}</script></head><body>
<nav class="topnav"><div class="in"><a class="brand" href="/discretionary-ai/#{SID}/{active}">ZembiHF <span>·</span> {NAME}</a>{nav}<a href="/discretionary-ai/">All strategies</a></div></nav>
<div class="wrap">{body}
<footer class="pg">RetailPulse is model output from AI-written research, tracked on paper; it is not investment advice. Past and simulated performance is not indicative of future results.</footer>
</div>{js_data}{chart_js}</body></html>"""


def tile(k, v, s="", c=""):
    return f'<div class="tile"><div class="k">{e(k)}</div><div class="v {c}">{v}</div><div class="s">{s}</div></div>'


def table(head: list[str], rows: list[str], cls_: str = "", tid: str = "") -> str:
    th = "".join(f'<th class="{"l" if h.startswith("<") is False and h.endswith(" ") else ""}">{h.strip()}</th>' for h in head)
    return f'<div class="tscroll"><table class="{cls_}" {f"id={tid}" if tid else ""}><thead><tr>{th}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>'


OUTCOME_PILL = {"traded": "on", "trend check failed": "warn", "no ETF": "", "skipped": "", "replaced": "", "no Part 4": "", "pending": "gold"}


# ----------------------------------------------------------------------------- What is on now
def page_now(S: dict) -> str:
    d, a, per = S["decision"], S["asof"], {p["label"]: p for p in S["periods"]}
    nxt, last = d["session"], a["prices"]
    lt, ot = S["last_trade"], S["open_trade"]
    recent = S["recent_signals"]
    # how many of the newest themes in a row had no ETF
    streak = 0
    for s in reversed(recent):
        if s["outcome"] in ("no ETF", "no Part 4"):
            streak += 1
        else:
            break
    if d["action"] == "wait" and d["status"] == "free":
        head = f"No trade at the {dow(nxt)} open."
        why = (f'The newest theme ({day(d["newest_report"], False)}), <b>“{e(title_of(d["newest_heading"]))}”</b>, has no ETF: {e(d["newest_reason"])}.')
    elif d["action"] == "reserve":
        head = f"A new window opens at the {dow(nxt)} open."
        why = f'The newest theme, <b>“{e(title_of(d["newest_heading"]))}”</b>, maps to {e(d["newest_mapped"])}; the trend check at the open decides whether it is bought.'
    elif d["action"] == "hold":
        head = f"Holding {e(ot['positions'])} at the {dow(nxt)} open."
        why = f"Scheduled exit at the opening of {dow(d['scheduled_exit'])}."
    elif d["action"] == "exit":
        head = f"{e(ot['positions'])} is sold at the {dow(nxt)} open."
        why = "Its ten-session window ends today."
    else:
        head = f"Waiting at the {dow(nxt)} open."
        why = {"cooldown": "The strategy is in its two-session cooldown after the last window.",
               "cash_window": f"A reserved window whose ETF failed the trend check runs until {day(d['scheduled_exit'])}.",
               "window_ends_today": "A reserved window ends today; the cooldown follows."}.get(d["status"], d["why"])
    bullets = [f"<li><b>{head}</b> {why}</li>"]
    if ot:
        bullets.append(f"<li><b>Open position:</b> {e(ot['positions'])} since {day(ot['entry_date'])}, marked at {day(last)}: "
                       f"{sg(ot['basket_return_pct'])} on the ETF, {money(ot['net_pnl_usd'])} ({sg(ot['account_return_pct'])} of equity).</li>")
    else:
        bullets.append(f"<li><b>Position:</b> none; 100% cash since {day(S['flat_since'])}. Last trade: {e(lt['positions'])}, "
                       f"{day(lt['entry_date'], False)} – {day(lt['exit_date'], False)}, {sg(lt['basket_return_pct'])} on the ETF, "
                       f"{money(lt['net_pnl_usd'])} ({sg(lt['account_return_pct'])} of equity).</li>")
    if streak >= 3:
        bullets.append(f"<li><b>Why it is idle:</b> the last {streak} themes had no ETF in the universe (mostly crypto, foreign markets and "
                       "other themes the map leaves out). Themes that did map arrived during a trade or its cooldown; see the table below.</li>")
    longs = [w["symbol"] for w in S["watchlist"] if w["long_ok"] and w["liquid"]]
    if not ot:
        bullets.append(f"<li><b>Next decision:</b> the {day(nxt, False)} report is read before the {dow(a['following_session'])} open. "
                       f"If its theme maps to an ETF and the trend agrees, 25% of equity is bought at that open. On the {day(last, False)} closes a long "
                       f"would pass the trend check in {len(longs)} of 17 ETFs: {', '.join(longs)}.</li>")
    action = f'<div class="action"><h3>At the next open</h3><ul>{"".join(bullets)}</ul></div>'

    inc = per["Since inception"]
    paper = per["Since paper tracking"]
    tiles = "".join([
        tile("Month to date", sg(per["Month to date"]["value"]), per["Month to date"]["note"], cls(per["Month to date"]["value"])),
        tile("Quarter to date", sg(per["Quarter to date"]["value"]), per["Quarter to date"]["note"], cls(per["Quarter to date"]["value"])),
        tile("Year to date", sg(per["Year to date"]["value"]), per["Year to date"]["note"], cls(per["Year to date"]["value"])),
        tile("Last 12 months", sg(per["Last 12 months"]["value"]), per["Last 12 months"]["note"], cls(per["Last 12 months"]["value"])),
        tile("Since inception", sg(inc["value"], 1), f'{sg(inc["cagr"])} a year since {day(S["asof"]["first_session"])}<br>first trade {day(inc["first_trade"])} · drawdown now {sg(inc["drawdown_now"])}', cls(inc["value"])),
        tile("Since paper tracking", sg(paper["value"]) if paper["started"] else "—", paper["note"] + ("" if paper["started"] else " · starts at the next close")),
    ])
    # 12-month cumulative chart
    eq = S["equity"]
    cut = per["Last 12 months"]["base_date"]
    window = [r for r in eq if r["date"] >= cut]
    b0 = window[0]["nav_usd"]
    chart_data = dict(d=[r["date"] for r in window], v=[round((r["nav_usd"] / b0 - 1) * 100, 3) for r in window])

    sig_rows = []
    for s in reversed(recent):
        pill = OUTCOME_PILL.get(s["outcome"], "")
        sig_rows.append(f'<tr><td>{day(s["report_date"])}</td><td class="l txt">{e(title_of(s["heading"])) or "<span class=muted>—</span>"}</td>'
                        f'<td class="l">{e(s["mapped"]) or "—"}{(" " + e(s["direction"])) if s["direction"] else ""}</td>'
                        f'<td class="l"><span class="pill {pill}">{e(s["outcome"])}</span></td><td class="l txt">{e(s["detail"])}</td></tr>')
    w_rows = []
    for w in S["watchlist"]:
        tr = '<span class="pill on">above</span>' if w["trend"] == "above" else '<span class="pill off">below</span>'
        w_rows.append(f'<tr><td><b>{w["symbol"]}</b></td><td class="l">{e(w["name"])}</td><td>{w["close"]:,.2f}</td>'
                      f'<td class="{cls(w["sma20_gap_pct"])}">{sg(w["sma20_gap_pct"])}</td><td class="l">{tr}</td>'
                      f'<td class="l">{"long" if w["long_ok"] else "short"}</td>'
                      f'<td class="{cls(w["ret5_pct"])}">{sg(w["ret5_pct"])}</td><td class="{cls(w["ret20_pct"])}">{sg(w["ret20_pct"])}</td>'
                      f'<td>{w["median_dollar_volume_musd"]:,.0f}</td><td class="l">{"yes" if w["liquid"] else "<span class=neg>no</span>"}</td></tr>')
    pos_block = ""
    if ot:
        pos_block = table(["Position ", "Entry", "Scheduled exit", "Entry price ", "ETF return", "P&amp;L", "% of equity"],
                          [f'<tr><td>{e(ot["positions"])}</td><td>{day(ot["entry_date"])}</td><td>{day(d["scheduled_exit"])}</td><td class="l">{e(ot["entry_prices"])}</td>'
                           f'<td class="{cls(ot["basket_return_pct"])}">{sg(ot["basket_return_pct"])}</td><td class="{cls(ot["net_pnl_usd"])}">{money(ot["net_pnl_usd"])}</td>'
                           f'<td class="{cls(ot["account_return_pct"])}">{sg(ot["account_return_pct"])}</td></tr>'])
    else:
        pos_block = f'<p class="sub">No open position. The account is 100% cash. The last position, {e(lt["positions"])}, closed at the {day(lt["exit_date"])} opening.</p>'
    body = f"""<div class="eyebrow">What is on now</div>
<h1>RetailPulse before the {day(nxt)} open</h1>
<p class="sub">Signals from the DailyDigest Markets report of <b>{day(a['newest_report'])}</b> · prices to {day(last)} · paper-tracked from {day(a['paper_start'])};
earlier figures are the backtest · returns in % of capital, after costs.</p>
{action}
<h2>Performance</h2>
<p class="sub">One trade at a time, 25% of equity, ten trading sessions; otherwise cash at 0% interest.</p>
<div class="grid">{tiles}</div>
<div class="legend" style="margin-top:16px"><span><i style="background:var(--fx)"></i>RetailPulse, cumulative return over the last 12 months</span></div>
<div class="chart sm"><canvas id="c12"></canvas></div>
<h2>Open position</h2>
{pos_block}
<h2>Latest themes</h2>
<p class="sub">The fourth theme of each <i>What Retail Is Playing</i> section and what the strategy did with it. Only the newest report at each opening counts.</p>
{table(["Report", "Theme ", "ETF ", "Outcome ", "Detail "], sig_rows)}
<h2>Indicators being watched</h2>
<p class="sub">The trend check compares each ETF's last close with its 20-day average: a long needs the close above it, a short below it.
Liquidity needs a median of $10 million a day over the last 20 sessions. Closes to {day(last)}.</p>
{table(["ETF", "Sector ", "Close", "vs 20-day avg", "Trend ", "Trade allowed ", "5 days", "20 days", "Median $ vol (M)", "Liquid "], w_rows)}
<p class="note">Windows reserved since 3 Jan 2022: {S['exposure']['windows']}, of which {S['exposure']['funded']} were traded. Data: <a href="{BASE}/data/signals.csv">every theme (CSV)</a> · <a href="/data/discretionary-ai/{SID}.json">state (JSON)</a>.</p>"""
    charts = ("var D=window.D;C('c12',{type:'line',data:{labels:D.d,datasets:[line('RetailPulse',D.v,'#2a78d6',2)]},options:base('%')});")
    return shell("RetailPulse — What is on now", "now", body, chart_data, charts)


# ----------------------------------------------------------------------------- Strategy
def page_strategy() -> str:
    md = DOC.read_text()
    doc = markdown.markdown(md, extensions=["tables", "sane_lists"])
    body = f'<div class="doc"><div class="eyebrow">Strategy document</div>{doc}</div>'
    return shell("RetailPulse — Strategy", "strategy", body)


# ----------------------------------------------------------------------------- Backtest
def _heat(v):
    if v is None:
        return ""
    if abs(v) < 0.005:
        return "background:#f6f6f9;color:#8b90ab"
    a = min(abs(v) / 3.0, 1.0)
    return (f"background:rgba(42,120,214,{0.12 + 0.6 * a:.2f})" if v > 0 else f"background:rgba(227,73,72,{0.12 + 0.6 * a:.2f})") + (";color:#fff" if a > 0.6 else "")


def page_backtest(S: dict) -> str:
    st, a, spy = S["stats"], S["asof"], S["spy"]
    rec = st["recovery"]
    tiles = "".join([
        tile("Net return", sg(st["total_net_return_pct"]), f"$100,000 → ${st['ending_nav_usd']:,.0f}", "pos"),
        tile("Return / yr", sg(st["cagr_pct"]), f"{day(a['first_session'])} – {day(a['prices'])}"),
        tile("Sharpe", f"{st['sharpe_zero_rate']:.2f}", f"Sortino {st['sortino_zero_target']:.2f} · Calmar {st['calmar']:.2f}"),
        tile("Max drawdown", sg(st["max_drawdown_pct"]), f"longest recovery {rec['max_calendar_days']} days", "neg"),
        tile("Volatility", f"{st['annualized_daily_volatility_pct']:.2f}%", f"downside {st['annualized_downside_deviation_pct']:.2f}%"),
        tile("Trades", f"{st['basket_count']}", f"{st['win_rate_pct']:.0f}% won · profit factor {st['profit_factor']:.2f}"),
    ])
    eq = S["equity"]
    peak, dd = 0.0, []
    for r in eq:
        peak = max(peak, r["nav_usd"]); dd.append(round((r["nav_usd"] / peak - 1) * 100, 3))
    chart_data = dict(d=[r["date"] for r in eq], v=[round(r["nav_usd"] / 1000 - 100, 3) for r in eq], dd=dd)
    risk_rows = [
        ("Ending equity", f"${st['ending_nav_usd']:,.0f}"), ("Net P&amp;L / trading costs", f"{money(st['net_pnl_usd'])} / {money(-st['transaction_cost_usd'])}"),
        ("Worst day", f"{sg(st['worst_session']['return_pct'])} ({day(st['worst_session']['date'])})"),
        ("Daily VaR / expected shortfall, 95%", f"{st['empirical_daily_95']['loss_var_pct']:.2f}% / {st['empirical_daily_95']['mean_tail_loss_pct']:.2f}%"),
        ("Daily VaR / expected shortfall, 99%", f"{st['empirical_daily_99']['loss_var_pct']:.2f}% / {st['empirical_daily_99']['mean_tail_loss_pct']:.2f}%"),
        ("Average winner / loser", f"{money(st['average_winner_net_usd'])} / {money(st['average_loser_net_usd'])}"),
        ("Best / worst trade", f"{e(st['best_basket']['positions'])} {money(st['best_basket']['net_pnl_usd'])} / {e(st['worst_basket']['positions'])} {money(st['worst_basket']['net_pnl_usd'])}"),
        ("Longest losing streak", f"{st['longest_losing_streak_baskets']} trades"),
        ("Median / 90th percentile recovery", f"{rec['median_calendar_days']:.1f} / {rec['p90_calendar_days']:.0f} days"),
        ("Average / highest invested", f"{S['exposure']['avg_close_pct']:.1f}% / {S['exposure']['max_pct']:.1f}% of equity"),
        ("Sessions in a trade", f"{S['exposure']['active_pct']:.0f}%"),
    ]
    yrs = [f'<tr><td>{y["year"]}{" (to " + day(a["prices"], False) + ")" if y["year"] == a["prices"][:4] else ""}</td><td class="{cls(y["return_pct"])}">{sg(y["return_pct"])}</td>'
           f'<td class="neg">{sg(y["within_year_max_drawdown_pct"])}</td></tr>' for y in S["years"]]
    by_month = {m["month"]: m["return_pct"] for m in S["monthly"]}
    years = sorted({k[:4] for k in by_month})
    heat = []
    for y in years:
        cells = "".join(f'<td style="{_heat(by_month.get(f"{y}-{m:02d}"))}">{sg(by_month[f"{y}-{m:02d}"], 1) if f"{y}-{m:02d}" in by_month else ""}</td>' for m in range(1, 13))
        yv = next(x["return_pct"] for x in S["years"] if x["year"] == y)
        heat.append(f"<tr><td>{y}</td>{cells}<td><b>{sg(yv, 1)}</b></td></tr>")
    etf_rows = [f'<tr><td>{e(x["etf"])}</td><td>{x["n"]}</td><td>{x["won"]}</td><td class="{cls(x["pnl"])}">{money(x["pnl"])}</td></tr>' for x in S["by_etf"]]
    rec_rows = [f'<tr><td>{day(r["peak_date"])}</td><td>{day(r["trough_date"])}</td><td>{day(r["recovery_date"]) if r["recovered"] else "open"}</td>'
                f'<td>{r["calendar_days"]} days</td><td class="neg">{sg(-r["drawdown_pct"])}</td></tr>' for r in S["recovery"]]
    alt_rows = [f'<tr class="{"hl" if hl else ""}"><td class="l">{e(n)}</td><td>{r}</td><td>{dd_}</td><td>{sh}</td><td class="l txt">{e(v)}</td></tr>'
                for n, r, dd_, sh, v, hl in ALTERNATIVES]
    ss = S["exposure"]["sessions"]; tot = sum(ss.values())
    time_rows = [f"<tr><td>{lab}</td><td>{ss.get(k, 0)}</td><td>{ss.get(k, 0) / tot * 100:.0f}%</td></tr>" for k, lab in
                 [("trade", "In a trade"), ("cash_window", "Reserved window, trend check failed (cash)"), ("cooldown", "Cooldown after a window"),
                  ("no_etf", "Waiting: newest theme has no ETF"), ("no_report", "Before the first report")] if ss.get(k)]
    body = f"""<div class="eyebrow">Backtest</div>
<h1>Backtest, {day(a['first_session'])} – {day(a['prices'])}</h1>
<p class="sub">$100,000 start, one trade at a time with 25% of equity, after 10 bp per order; {a['reports']:,} daily reports, {a['sessions']:,} U.S. sessions.
The frozen engine's results; an independent price-and-position replay matched every daily value.</p>
<div class="grid" style="margin-top:14px">{tiles}</div>
<h2>Net P&amp;L</h2>
<div class="legend"><span><i style="background:var(--fx)"></i>Net P&amp;L, thousands of USD</span></div>
<div class="chart"><canvas id="ceq"></canvas></div>
<h3>Drawdown from the running high</h3>
<div class="chart xs"><canvas id="cdd"></canvas></div>
<h2>Risk</h2>
<div class="grid2"><div>{table(["Measure", "Value"], [f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in risk_rows])}</div>
<div><h3 style="margin-top:0">Compared with holding SPY</h3>
{table(["", "RetailPulse", "SPY"], [f"<tr><td>Net return</td><td>{sg(st['total_net_return_pct'])}</td><td>{sg(spy['total'])}</td></tr>",
                                     f"<tr><td>Return / yr</td><td>{sg(st['cagr_pct'])}</td><td>{sg(spy['cagr'])}</td></tr>",
                                     f"<tr><td>Volatility</td><td>{st['annualized_daily_volatility_pct']:.2f}%</td><td>{spy['vol']:.2f}%</td></tr>",
                                     f"<tr><td>Max drawdown</td><td class=neg>{sg(st['max_drawdown_pct'])}</td><td class=neg>{sg(spy['maxdd'])}</td></tr>",
                                     f"<tr><td>Sharpe</td><td>{st['sharpe_zero_rate']:.2f}</td><td>{spy['sharpe']:.2f}</td></tr>"])}
<p class="note">SPY with dividends reinvested, fully invested; RetailPulse averaged {S['exposure']['avg_close_pct']:.0f}% invested.</p></div></div>
<h2>Calendar returns</h2>
<div class="grid2"><div>{table(["Year", "Net return", "Max drawdown in year"], yrs)}</div>
<div><h3 style="margin-top:0">Where the time went</h3>{table(["State", "Sessions", "Share"], time_rows)}</div></div>
<h3>Monthly returns</h3>
{table(["Year"] + [date(2000, m, 1).strftime("%b") for m in range(1, 13)] + ["Year"], heat, "heat")}
<h2>P&amp;L by ETF</h2>
{table(["ETF", "Trades", "Won", "Net P&amp;L"], etf_rows)}
<h2>Longest recoveries</h2>
{table(["Previous high", "Low point", "New high", "Duration", "Depth"], rec_rows)}
<h2>Alternatives tested</h2>
<p class="sub">Each version changes one rule and keeps the same signals; figures to 20 Nov 2026 (the strategy was flat from then to {day(a['prices'])}).</p>
{table(["Version ", "Net return", "Max drawdown", "Sharpe", "Verdict "], alt_rows)}
<p class="note">* Earlier study on 1,192 reports (August–October 2023 and May 2024 missing); the second figure is that study's version of RetailPulse.</p>"""
    charts = ("var D=window.D;C('ceq',{type:'line',data:{labels:D.d,datasets:[line('Net P&L',D.v,'#2a78d6',1.8)]},options:base('k',1)});"
              "C('cdd',{type:'line',data:{labels:D.d,datasets:[line('Drawdown',D.dd,'#dc2626',1.2,'rgba(220,38,38,.12)')]},options:base('%')});")
    return shell("RetailPulse — Backtest", "backtest", body, chart_data, charts)


# ----------------------------------------------------------------------------- Trades
def page_trades(S: dict, signals: list[dict]) -> str:
    rows = []
    for t in reversed(S["trades"]):
        rows.append(f'<tr class="{"hl" if t["status"] == "open" else ""}"><td>{t["n"]}</td><td>{day(t["report_date"])}</td><td class="l txt">{e(title_of(t["theme"]))}</td>'
                    f'<td class="l">{e(t["positions"])}</td><td>{day(t["entry_date"])}</td><td>{day(t["exit_date"]) if t["status"] == "closed" else "open"}</td>'
                    f'<td class="{cls(t["basket_return_pct"])}">{sg(t["basket_return_pct"])}</td><td class="{cls(t["net_pnl_usd"])}">{money(t["net_pnl_usd"])}</td>'
                    f'<td class="{cls(t["account_return_pct"])}">{sg(t["account_return_pct"])}</td><td>${t["equity_after_usd"]:,.0f}</td>'
                    f'<td class="l">{e(t["entry_prices"])}</td><td class="l">{e(t["exit_prices"])}</td></tr>')
    sig_rows = [f'<tr><td>{day(s["report_date"])}</td><td class="l txt">{e(title_of(s["heading"])) or "—"}</td><td class="l">{e(s["mapped"]) or "—"}{(" " + e(s["direction"])) if s["direction"] else ""}</td>'
                f'<td class="l"><span class="pill {OUTCOME_PILL.get(s["outcome"], "")}">{e(s["outcome"])}</span></td><td class="l txt">{e(s["detail"])}</td></tr>' for s in reversed(signals)]
    body = f"""<div class="eyebrow">Trades</div>
<h1>Every trade</h1>
<p class="sub">{len(S['trades'])} trades from {day(S['asof']['first_session'])} to {day(S['asof']['prices'])}, newest first. Prices are dividend-adjusted opening prices; P&amp;L is after 10 bp per order.</p>
<p class="dl"><a href="{BASE}/data/trades.csv">trades.csv</a><a href="{BASE}/data/signals.csv">signals.csv</a><a href="{BASE}/data/daily_nav.csv">daily_nav.csv</a><a href="{BASE}/data/monthly.csv">monthly.csv</a><a href="/data/discretionary-ai/{SID}.json">state.json</a></p>
<input class="filter" id="f1" placeholder="Filter trades, e.g. XLE or 2025" oninput="flt('f1','t1')">
{table(["#", "Report", "Theme ", "Position ", "Entry", "Exit", "ETF return", "Net P&amp;L", "% of equity", "Equity after", "Entry price ", "Exit price "], rows, tid="t1")}
<h2>Every theme</h2>
<p class="sub">All {len(signals):,} fourth themes of the <i>What Retail Is Playing</i> section and what the strategy did with each.</p>
<details><summary>Show all themes</summary>
<input class="filter" id="f2" placeholder="Filter themes, e.g. Bitcoin or traded" oninput="flt('f2','t2')">
{table(["Report", "Theme ", "ETF ", "Outcome ", "Detail "], sig_rows, tid="t2")}
</details>
<script>function flt(i,t){{var q=document.getElementById(i).value.toLowerCase();document.querySelectorAll('#'+t+' tbody tr').forEach(function(r){{r.style.display=r.textContent.toLowerCase().indexOf(q)>-1?'':'none'}})}}</script>"""
    return shell("RetailPulse — Trades", "trades", body)


# ----------------------------------------------------------------------------- registry + hub
def registry_entry(S: dict) -> dict:
    per = {p["label"]: p for p in S["periods"]}
    st, d = S["stats"], S["decision"]
    if S["open_trade"]:
        sig = f"Holding {S['open_trade']['positions']} since {day(S['open_trade']['entry_date'])}."
    elif d["action"] == "wait" and d["status"] == "free":
        sig = (f"Flat since {day(S['flat_since'])}. Newest theme: “{title_of(d['newest_heading'])}”, which has no ETF, "
               f"so no trade at the {day(d['session'], False)} open.")
    elif d["action"] == "reserve":
        sig = f"New window at the {day(d['session'], False)} open: {d['newest_mapped']} if its trend check passes."
    else:
        sig = f"Waiting at the {day(d['session'], False)} open ({d['why']})."
    return dict(
        id=SID, name=NAME, group="Equities", eyebrow="Equities · US sector ETFs",
        tagline="Buys the sector ETF behind the day's retail theme from the AI-written What Retail Is Playing report, "
                "only when its 20-day trend agrees; holds ten trading days with 25% of capital and otherwise sits in cash.",
        assets=["US sector & index ETFs (17)", "Cash"], horizon="10 trading days", rebalance="Daily signal check",
        status="Paper-tracked", live_since=S["asof"]["paper_start"], asof=S["asof"]["prices"],
        stats=[dict(label="YTD", value=per["Year to date"]["value"], unit="%"),
               dict(label="Since inception (2022)", value=per["Since inception"]["value"], unit="%"),
               dict(label="Backtest Sharpe", value=st["sharpe_zero_rate"], unit=""),
               dict(label="Max drawdown", value=st["max_drawdown_pct"], unit="%")],
        compare=dict(ytd=per["Year to date"]["value"], since_live=per["Since paper tracking"]["value"], ann=st["cagr_pct"],
                     vol=st["annualized_daily_volatility_pct"], sharpe=st["sharpe_zero_rate"], maxdd=st["max_drawdown_pct"]),
        signal=sig, signal_asof=S["asof"]["newest_report"],
        tabs=[dict(id=k, label=v, url=f"{BASE}/{k}/index.html") for k, v in TABS],
        feed=f"/data/discretionary-ai/{SID}.json", research=REPORTS_URL,
        updated=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"))


def patch_hub(hub: str, reg: dict) -> str:
    """Replace only the hub's embedded registry copy and its no-script list."""
    blob = json.dumps(reg, separators=(",", ":")).replace("</", "<\\/")
    new, n1 = re.subn(r"<script>window\.__DAI__=\{.*?\};</script>", lambda m: f"<script>window.__DAI__={blob};</script>", hub, count=1, flags=re.S)
    links = " · ".join(f'<a class="text-vr-gold" href="{s["tabs"][0]["url"]}">{e(s["name"])}</a>' for s in reg["strategies"])
    new, n2 = re.subn(r'(<noscript><p class="text-vr-muted">Strategies: ).*?(</p></noscript>)', lambda m: m.group(1) + links + m.group(2), new, count=1, flags=re.S)
    if n1 != 1 or n2 != 1:
        raise SystemExit(f"Hub layout not recognised (registry blocks {n1}, no-script blocks {n2}); not publishing.")
    return new


def redirect_page() -> str:
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>{NAME} — ZembiHF</title>'
            f'<meta http-equiv="refresh" content="0;url=/discretionary-ai/#{SID}/now"><link rel="canonical" href="/discretionary-ai/#{SID}/now">'
            f'</head><body><a href="/discretionary-ai/#{SID}/now">{NAME}</a></body></html>')


# ----------------------------------------------------------------------------- build / deploy
def build(state_dir: Path) -> tuple[dict, dict]:
    S = json.loads((state_dir / "state.json").read_text())
    import csv
    with (state_dir / "signals.csv").open(newline="") as f:
        signals = list(csv.DictReader(f))
    if BUILD.exists():
        shutil.rmtree(BUILD)
    pages = {f"discretionary-ai/{SID}/now/index.html": page_now(S),
             f"discretionary-ai/{SID}/strategy/index.html": page_strategy(),
             f"discretionary-ai/{SID}/backtest/index.html": page_backtest(S),
             f"discretionary-ai/{SID}/trades/index.html": page_trades(S, signals),
             f"discretionary-ai/{SID}/index.html": redirect_page()}
    files = {f"discretionary-ai/{SID}/data/{n}": (state_dir / n).read_bytes() for n in ["trades.csv", "signals.csv", "daily_nav.csv", "monthly.csv"]}
    files[f"data/discretionary-ai/{SID}.json"] = (state_dir / "state.json").read_bytes()
    out = {**{k: v.encode() for k, v in pages.items()}, **files}
    for k, v in out.items():
        p = BUILD / k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(v)
    return S, out


def ctype(k: str) -> dict:
    if k.endswith(".html"):
        return HTML_H
    if k.endswith(".json"):
        return {"ContentType": "application/json", "CacheControl": "public, max-age=60, must-revalidate"}
    if k.endswith(".csv"):
        return {"ContentType": "text/csv; charset=utf-8", "CacheControl": "public, max-age=300"}
    return {}


def deploy(S: dict, files: dict) -> None:
    import boto3
    sess = boto3.Session(aws_access_key_id=os.environ.get("AWS_Key") or os.environ.get("AWS_ACCESS_KEY_ID"),
                         aws_secret_access_key=os.environ.get("AWS_Pass") or os.environ.get("AWS_SECRET_ACCESS_KEY"))
    c, cf = sess.client("s3"), sess.client("cloudfront")
    get = lambda k: c.get_object(Bucket=BUCKET, Key=f"{PREFIX}/{k}")["Body"].read()  # noqa: E731
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        reg = json.loads(get("data/discretionary-ai/registry.json"))
    except c.exceptions.NoSuchKey:
        reg = {"strategies": []}
    others = [x for x in reg.get("strategies", []) if x.get("id") != SID]
    reg["strategies"] = others + [registry_entry(S)]
    reg["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    files["data/discretionary-ai/registry.json"] = json.dumps(reg, indent=1).encode()
    files["discretionary-ai/index.html"] = patch_hub(get("discretionary-ai/index.html").decode(), reg).encode()
    for k in ["data/discretionary-ai/registry.json", "discretionary-ai/index.html"]:
        p = BUILD / k; p.parent.mkdir(parents=True, exist_ok=True); p.write_bytes(files[k])
    print("registry keeps", [x["id"] for x in others], "+", SID)
    for k in files:
        try:
            old = get(k)
        except c.exceptions.NoSuchKey:
            continue
        c.put_object(Bucket=BUCKET, Key=f"{PREFIX}/backups/{stamp}-{SID}/{k}", Body=old, **ctype(k))
    for k, v in files.items():
        c.put_object(Bucket=BUCKET, Key=f"{PREFIX}/{k}", Body=v, **ctype(k))
        print("put", k, len(v))
    inv = cf.create_invalidation(DistributionId=DIST, InvalidationBatch={
        "Paths": {"Quantity": 2, "Items": ["/discretionary-ai/*", "/data/discretionary-ai/*"]}, "CallerReference": f"{SID}-{stamp}"})
    print("backups under", f"{PREFIX}/backups/{stamp}-{SID}/", "| invalidation", inv["Invalidation"]["Id"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--state", type=Path, default=STRAT / "site" / "build" / "state")
    ap.add_argument("--deploy", action="store_true")
    a = ap.parse_args()
    S, files = build(a.state.resolve())
    print("built", len(files), "files into", BUILD)
    if a.deploy:
        deploy(S, files)


if __name__ == "__main__":
    main()
