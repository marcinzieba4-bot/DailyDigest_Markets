"""RetailPulse live state: what the strategy holds, what it will do at the next open, and how it has done.

Reads a completed `extended-history` run directory (prices, reports, frozen schedule and the frozen
engine's unhedged25 ledgers), replays the frozen reservation clock with every session's state logged,
and writes state.json plus CSV downloads for the zembihf.xyz pages. It never changes a rule: the
replay must reproduce the run's reserved windows and funded baskets exactly, or it stops.

    python site/live_state.py --root <completed run dir> --out site/build/state
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import importlib.util
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

STRAT = Path(__file__).resolve().parents[1]
CAPITAL = 100_000.0
NAME, SID = "RetailPulse", "retailpulse"
UNIVERSE = ["SPY", "QQQ", "XLK", "XLC", "XLF", "XLE", "XLI", "XLY", "XLP", "XLV", "XLB", "XLRE", "XLU", "SOXX", "EPOL", "GLD", "IEF"]
ETF_NAME = {"SPY": "S&P 500", "QQQ": "Nasdaq-100", "XLK": "Technology", "XLC": "Communication services", "XLF": "Financials",
            "XLE": "Energy", "XLI": "Industrials", "XLY": "Consumer discretionary", "XLP": "Consumer staples", "XLV": "Health care",
            "XLB": "Materials", "XLRE": "Real estate", "XLU": "Utilities", "SOXX": "Semiconductors", "EPOL": "Poland",
            "GLD": "Gold", "IEF": "7–10y Treasuries"}
# NYSE full-day closures used only to name the next sessions after the last price bar.
NYSE_HOLIDAYS = {"2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19", "2026-07-03", "2026-09-07",
                 "2026-11-26", "2026-12-25", "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
                 "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"}
REASON = {
    "etf_no_confident_proxy": "no ETF in the universe clearly represents it", "no_mapping": "no ETF in the universe clearly represents it",
    "etf_crypto_exclusion": "crypto: no crypto ETF in the universe", "unsupported_crypto_exclusion": "crypto: no crypto ETF in the universe",
    "etf_pure_oil_exclusion": "pure oil/crude: energy stocks are not used as a stand-in",
    "options_exclusion": "an options trade, which is not replicated", "etf_small_cap_breadth_exclusion": "small caps: no small-cap ETF in the universe",
    "complete_unsupported_futures_identity_exclusion": "a commodity future with no ETF in the universe",
    "etf_foreign_region_exclusion": "a foreign market with no ETF in the universe", "etf_silver_exclusion": "silver: no silver ETF in the universe",
    "private_ipo_exclusion": "a private company or IPO", "etf_private_ipo_exclusion": "a private company or IPO",
    "direction_ambiguity_exclusion": "no clear long or short direction", "nondirectional_exclusion": "no tradable direction (cash, volatility or an event)",
    "relative_leg_exclusion": "a relative (A versus B) trade", "etf_pure_copper_exclusion": "pure copper: no copper ETF in the universe",
    "mixed_direction_exclusion": "mixes long and short ideas", "non_target_reference_exclusion": "only names an excluded company",
}


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def read(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def future_sessions(last: str, n: int) -> list[str]:
    out, d = [], dt.date.fromisoformat(last)
    while len(out) < n:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and d.isoformat() not in NYSE_HOLIDAYS:
            out.append(d.isoformat())
    return out


def scheduled_exit(calendar: list[str], entry: str) -> str:
    """Tenth subsequent session, capped at 21 calendar days (frozen rule)."""
    i = calendar.index(entry); target = i + 10
    deadline = dt.date.fromisoformat(entry) + dt.timedelta(days=21)
    while dt.date.fromisoformat(calendar[target]) > deadline:
        target -= 1
    return calendar[target]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--out", type=Path, default=STRAT / "site" / "build" / "state")
    ap.add_argument("--paper-start", default="2026-12-09", help="first session of paper tracking on the site")
    a = ap.parse_args()
    root, out = a.root.resolve(), a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(root / "engine"))
    import data as helper  # frozen completed-bar helper, read-only
    helper.ROOT = root
    D = helper.Data(root)
    metrics_mod = load("rp_metrics", STRAT / "ci" / "stoploss_sensitivity.py")  # verified risk-statistic definitions

    prep = json.loads((root / "inputs/main_archive_replay_prepared.json").read_text())
    start, end = prep["start"], prep["end"]
    months = set(json.loads((root / "source/archive_inventory.json").read_text())["available_months"])
    items, _ = helper.load_items(D, "archive_replay", "etf", start)
    raw = {r["report_date"]: r for r in read(root / "inputs/archival_replay_etf_items.csv") if r["slot"] == "4"}
    days = [d for d in D.days if d <= end]

    # ---- replay the frozen clock, logging every session ------------------------------------------
    events = defaultdict(list)
    for row in items:
        first = next((d for d in D.days if d > row["report_date"] and helper.opening(d) > helper.stamp(row["available_at"])), None)
        if first:
            events[first].append(row)
    latest = None; reserved_until = None; last_exit = -1000; last_report = None
    state, latest_on, opps, window = {}, {}, [], None
    for day in days:
        i = D.index[day]
        for row in events.get(day, []):
            if latest is None or row["report_date"] > latest["report_date"]:
                latest = row
        if day < start:
            continue
        latest_on[day] = latest["report_date"] if latest else None
        if reserved_until is not None and i >= reserved_until:
            reserved_until = None; last_exit = i
        if day[:7] not in months:
            state[day] = "missing_month"; continue
        if reserved_until is not None:
            state[day] = "trade" if window["funded"] else "cash_window"; continue
        if i <= last_exit + 1:
            state[day] = "cooldown"; continue
        if latest is None:
            state[day] = "no_report"; continue
        if latest["report_date"] == last_report:
            state[day] = "report_used"; continue
        if (dt.date.fromisoformat(day) - dt.date.fromisoformat(latest["report_date"])).days > 4:
            state[day] = "report_stale"; continue
        if not latest["legs"]:
            state[day] = "no_etf"; continue
        if not any(t.get("source_eligible") is not False and D.eligible(t["symbol"], day, "etf")[0] for t in latest["legs"]):
            state[day] = "illiquid"; continue
        exit_day, kind, censored = helper.expiry(D, day, end)
        legs, audit = helper.qualify(D, latest, day, len(opps) + 1, "etf")
        window = dict(date=day, report=latest["report_date"], funded=bool(legs), legs=legs, audit=audit, censored=censored,
                      exit=exit_day)
        opps.append(window)
        state[day] = "trade" if legs else "cash_window"
        last_report = latest["report_date"]
        reserved_until = D.index[exit_day] if not censored else len(D.days) + 1
    assert [(o["date"], o["report"]) for o in opps] == [(o["date"], o["report_date"]) for o in prep["etf_opportunities"]], "clock replay mismatch"
    assert [o["date"] for o in opps if o["funded"]] == [c["entry_date"] for c in prep["cohorts"]["etf_own"]], "funded baskets mismatch"

    # ---- frozen engine ledgers ----------------------------------------------------------------------
    daily_rows = read(root / "results/archive_replay_unhedged25_daily.csv")
    bask_rows = read(root / "results/archive_replay_unhedged25_baskets.csv")
    src_rows = read(root / "results/archive_replay_unhedged25_source_trades.csv")
    daily = [dict(date=r["date"], nav=float(r["nav"]), daily_return=float(r["daily_return"])) for r in daily_rows]
    assert daily[-1]["date"] == end
    legs_by = defaultdict(list)
    for t in src_rows:
        legs_by[t["basket_id"]].append(t)
    baskets = []
    for b in bask_rows:
        L = legs_by[b["basket_id"]]
        baskets.append(dict(basket_id=b["basket_id"], report_date=b["report_date"], entry_date=b["entry_date"], exit_date=b["exit_date"],
                            exit_kind=b["exit_kind"], open=b["terminal_censored"] == "True", entry_nav=float(b["entry_nav"]),
                            net=float(b["net_pnl"]), fees=float(b["transaction_cost"]), gross=float(b["source_gross_pnl"]),
                            stopped=False, positions=" + ".join(("Long " if int(t["direction"]) > 0 else "Short ") + t["symbol"] for t in L),
                            legs=[dict(symbol=t["symbol"], direction=int(t["direction"]), entry_price=float(t["entry_price"]),
                                       exit_price=float(t["exit_price"]), notional=float(t["entry_notional"]), gross=float(t["gross_pnl"])) for t in L],
                            basket_return=float(np.mean([int(t["direction"]) * (float(t["exit_price"]) / float(t["entry_price"]) - 1) for t in L]))))
    m = metrics_mod.risk_metrics(daily, baskets)
    years = metrics_mod.year_windows(daily)
    episodes = metrics_mod.recovery_episodes(daily)

    # ---- performance periods --------------------------------------------------------------------------
    nav = {r["date"]: r["nav"] for r in daily}
    dates = [r["date"] for r in daily]
    def base_before(cut):  # nav at the last close strictly before `cut` (or the start)
        prior = [d for d in dates if d < cut]
        return (nav[prior[-1]], prior[-1]) if prior else (1.0, None)
    last = dates[-1]; L = dt.date.fromisoformat(last)
    q_start = dt.date(L.year, 3 * ((L.month - 1) // 3) + 1, 1)
    yago = (L - dt.timedelta(days=365)).isoformat()
    periods = []
    for label, cut, note in [("Month to date", L.replace(day=1).isoformat(), "since 1 " + L.strftime("%b")),
                             ("Quarter to date", q_start.isoformat(), "since 1 " + q_start.strftime("%b")),
                             ("Year to date", f"{L.year}-01-01", f"since 1 Jan {L.year}"),
                             ("Last 12 months", (L - dt.timedelta(days=364)).isoformat(), "since " + (L - dt.timedelta(days=364)).strftime("%-d %b %Y"))]:
        b, bd = base_before(cut)
        periods.append(dict(label=label, value=(nav[last] / b - 1) * 100, note=note, base_date=bd))
    peak_i = int(np.argmax([r["nav"] for r in daily]))
    periods.append(dict(label="Since inception", value=(nav[last] - 1) * 100, note=f"since {dt.date.fromisoformat(dates[0]):%-d %b %Y}",
                        cagr=m["cagr_pct"], drawdown_now=(nav[last] / max(r["nav"] for r in daily) - 1) * 100,
                        peak_date=daily[peak_i]["date"], first_trade=baskets[0]["entry_date"]))
    paper = [d for d in dates if d >= a.paper_start]
    periods.append(dict(label="Since paper tracking", value=((nav[last] / base_before(a.paper_start)[0]) - 1) * 100 if paper else None,
                        note=f"from {dt.date.fromisoformat(a.paper_start):%-d %b %Y}", started=bool(paper)))

    # ---- what happens at the next open -------------------------------------------------------------
    nxt = future_sessions(last, 1)[0]
    calendar = list(D.days) + future_sessions(D.days[-1], 40)
    reports_ready = [r for r in items if helper.stamp(r["available_at"]) < helper.opening(nxt)]
    newest = max(reports_ready, key=lambda r: r["report_date"])
    last_idx = len(D.days)  # the next session's position in the price calendar
    open_basket = next((b for b in baskets if b["open"]), None)
    if open_basket:
        exit_on = scheduled_exit(calendar, open_basket["entry_date"])
        status = "trade" if exit_on > nxt else "exit_today"
    elif reserved_until is not None and window and window["censored"]:
        exit_on = scheduled_exit(calendar, window["date"])
        status = "cash_window" if exit_on > nxt else "window_ends_today"
    elif last_idx <= last_exit + 1:
        status, exit_on = "cooldown", None
    else:
        status, exit_on = "free", None
    newest_raw = raw[newest["report_date"]]
    decision = dict(session=nxt, status=status, scheduled_exit=exit_on, newest_report=newest["report_date"],
                    newest_heading=newest_raw["heading"].strip(), newest_mapped=newest_raw["mapped_symbols"],
                    newest_direction=newest_raw["crowd_direction"], newest_reason=REASON.get(newest_raw["mapping_rule"], newest_raw["mapping_rule"]))
    if status == "free":
        age = (dt.date.fromisoformat(nxt) - dt.date.fromisoformat(newest["report_date"])).days
        if newest["report_date"] == last_report:
            decision.update(action="wait", why="the newest report was already used")
        elif age > 4:
            decision.update(action="wait", why="the newest report is more than four days old")
        elif not newest["legs"]:
            decision.update(action="wait", why=f"the newest theme has no ETF: {decision['newest_reason']}")
        else:
            decision.update(action="reserve", why="a new mapped theme reserves a ten-session window at the open")
    else:
        decision.update(action={"trade": "hold", "exit_today": "exit", "cash_window": "wait", "window_ends_today": "wait",
                                "cooldown": "wait"}[status], why=status)

    # ---- indicator watchlist (all 17 ETFs, as of the last close) --------------------------------------
    watch = []
    for s in UNIVERSE:
        rows = [D.rows[s][d] for d in D.days[-21:]]
        closes = [r["adjclose"] for r in rows[-20:]]
        sma = sum(closes) / 20; c = closes[-1]
        dv = float(np.median([r["close"] * r["volume"] for r in rows[-20:]]))
        r5 = c / rows[-6]["adjclose"] - 1; r20 = c / rows[-21]["adjclose"] - 1
        watch.append(dict(symbol=s, name=ETF_NAME[s], close=rows[-1]["close"], sma20_gap_pct=(c / sma - 1) * 100,
                          trend="above" if c > sma else "below", long_ok=c > sma, short_ok=c < sma,
                          median_dollar_volume_musd=dv / 1e6, liquid=dv >= 10e6, ret5_pct=r5 * 100, ret20_pct=r20 * 100))

    # ---- every Part 4 theme and what the strategy did with it ------------------------------------------
    used = {o["report"]: o for o in opps}
    latest_days = defaultdict(list)
    for d, rep in latest_on.items():
        if rep:
            latest_days[rep].append(d)
    WHY = {"trade": "the strategy was in a trade", "cash_window": "a reserved window was running", "cooldown": "the strategy was in its cooldown",
           "report_used": "already used", "report_stale": "too old", "missing_month": "no report month"}
    signals = []
    for rep in sorted(raw):
        r = raw[rep]; o = used.get(rep)
        if not r["heading"].strip():
            outcome, detail = "no Part 4", "the report had fewer than four topics"
        elif r["mapping_status"] != "mapped":
            outcome, detail = "no ETF", REASON.get(r["mapping_rule"], r["mapping_rule"])
        elif o and o["funded"]:
            outcome, detail = "traded", f"entered {o['date']}"
        elif o:
            a0 = o["audit"][0]
            outcome, detail = "trend check failed", f"window {o['date']}: last close {a0['prior_close']:.2f} vs 20-day average {a0['prior_sma20']:.2f}"
        else:
            st = [state.get(d) for d in latest_days.get(rep, [])]
            busy = [s for s in st if s in WHY]
            if not latest_days.get(rep):
                outcome, detail = ("pending", f"first usable at the {dt.date.fromisoformat(nxt):%-d %b} open") if rep == newest["report_date"] else ("replaced", "a newer report arrived before the next open")
            else:
                outcome, detail = "skipped", WHY.get(busy[0], busy[0]) if busy else "not eligible"
        signals.append(dict(report_date=rep, heading=r["heading"].strip(), mapped=r["mapped_symbols"],
                            direction="long" if r["crowd_direction"] == "1" else "short" if r["crowd_direction"] == "-1" else "",
                            outcome=outcome, detail=detail))
    if decision["action"] == "wait" and decision["status"] == "free":
        signals[-1].update(outcome="no ETF" if not newest["legs"] else signals[-1]["outcome"])

    # ---- sessions by state, recent run ------------------------------------------------------------------
    ss = Counter(state[d] for d in state)
    flat_since = None
    for d in reversed(dates):
        if state.get(d) == "trade":
            break
        flat_since = d

    # ---- trades table ---------------------------------------------------------------------------------
    heads = {k: v["heading"].strip() for k, v in raw.items()}
    trades = []
    for n, b in enumerate(baskets, 1):
        trades.append(dict(n=n, report_date=b["report_date"], theme=heads.get(b["report_date"], ""), entry_date=b["entry_date"],
                           exit_date=b["exit_date"], status="open" if b["open"] else "closed", positions=b["positions"],
                           entry_prices=" | ".join(f"{l['symbol']} {l['entry_price']:.2f}" for l in b["legs"]),
                           exit_prices=" | ".join(f"{l['symbol']} {l['exit_price']:.2f}" for l in b["legs"]),
                           equity_at_entry_usd=round(b["entry_nav"] * CAPITAL, 2), notional_usd=round(sum(l["notional"] for l in b["legs"]) * CAPITAL, 2),
                           basket_return_pct=round(b["basket_return"] * 100, 4), costs_usd=round(b["fees"] * CAPITAL, 2),
                           net_pnl_usd=round(b["net"] * CAPITAL, 2), account_return_pct=round(b["net"] / b["entry_nav"] * 100, 4)))
    eq = 1.0
    for t, b in zip(trades, baskets):
        eq += b["net"]; t["equity_after_usd"] = round(eq * CAPITAL, 2)

    # ---- monthly returns, SPY, exposure ----------------------------------------------------------------
    month_end = {}
    for r in daily:
        month_end[r["date"][:7]] = r["nav"]
    monthly, prev = [], 1.0
    for k in sorted(month_end):
        monthly.append(dict(month=k, return_pct=(month_end[k] / prev - 1) * 100)); prev = month_end[k]
    spy_r = np.array([float(r["spy_daily_return"]) for r in daily_rows[1:]])
    spy_eq = np.cumprod(1 + spy_r)
    yrs = (L - dt.date.fromisoformat(dates[0])).days / 365.25
    spy = dict(total=(spy_eq[-1] - 1) * 100, cagr=(spy_eq[-1] ** (1 / yrs) - 1) * 100, vol=spy_r.std(ddof=1) * 252 ** 0.5 * 100,
               maxdd=float((spy_eq / np.maximum.accumulate(np.r_[1.0, spy_eq])[1:] - 1).min() * 100),
               sharpe=spy_r.mean() / spy_r.std(ddof=1) * 252 ** 0.5)
    expo = [float(r["gross_exposure_close"]) for r in daily_rows]
    by_etf = defaultdict(lambda: dict(n=0, won=0, pnl=0.0))
    for b in baskets:
        k = b["positions"].replace("Long ", "").replace("Short ", "-")
        by_etf[k]["n"] += 1; by_etf[k]["won"] += b["net"] > 0; by_etf[k]["pnl"] += b["net"] * CAPITAL

    S = dict(
        strategy=dict(id=SID, name=NAME, internal="mapp_strategy", version="1.0", schedule="absolute_reserved", policy="unhedged25"),
        asof=dict(prices=last, newest_report=newest["report_date"], next_session=nxt, following_session=future_sessions(last, 2)[1], built_utc=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"),
                  first_session=dates[0], reports=len(raw), sessions=len(dates), paper_start=a.paper_start),
        decision=decision, flat_since=flat_since, open_trade=next((t for t in trades if t["status"] == "open"), None),
        last_trade=trades[-1] if trades else None, periods=periods,
        stats={k: v for k, v in m.items()}, spy=spy, years=years, monthly=monthly,
        exposure=dict(avg_close_pct=float(np.mean(expo)) * 100, max_pct=float(max(expo)) * 100,
                      sessions=dict(ss), active_pct=ss.get("trade", 0) / len(state) * 100, windows=len(opps), funded=sum(o["funded"] for o in opps)),
        recovery=[e for e in sorted(episodes, key=lambda e: -e["calendar_days"])[:5]],
        by_etf=[dict(etf=k, **v) for k, v in sorted(by_etf.items(), key=lambda kv: -kv[1]["pnl"])],
        watchlist=watch, recent_signals=signals[-20:], trades=trades,
        equity=[dict(date=r["date"], nav_usd=round(r["nav"] * CAPITAL, 2)) for r in daily],
    )
    (out / "state.json").write_text(json.dumps(S, indent=1, default=float, allow_nan=False))
    for name, rows in [("trades.csv", trades), ("signals.csv", signals), ("monthly.csv", monthly),
                       ("daily_nav.csv", [dict(date=r["date"], nav_usd=round(r["nav"] * CAPITAL, 2), daily_return=r["daily_return"]) for r in daily])]:
        with (out / name).open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(json.dumps(dict(prices=last, next_session=nxt, decision=decision, trades=len(trades), open=bool(S["open_trade"]),
                          ytd=periods[2]["value"], since_inception=periods[4]["value"]), indent=1))


if __name__ == "__main__":
    main()
