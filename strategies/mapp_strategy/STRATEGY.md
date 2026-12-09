# RetailPulse

**Trades the sector behind what retail investors are buying, once its trend agrees.** RetailPulse reads the AI-written *What Retail Is Playing* report each day and maps its fourth theme to one of 17 ETFs. It buys that ETF only when the ETF is above its 20-day average, holds it for ten trading days and otherwise stays in cash.

Strategy document v1.0 · 9 December 2026 · backtest 3 January 2022 – 8 December 2026 · internal name `mapp_strategy`, fixed 25% unhedged version. Model output, not investment advice.

## 1. Summary

**What it trades.** One position at a time in a fixed universe of 17 U.S.-listed ETFs: SPY, QQQ, XLK, XLC, XLF, XLE, XLI, XLY, XLP, XLV, XLB, XLRE, XLU, SOXX, EPOL, GLD and IEF. Each trade uses 25% of equity and lasts ten trading sessions. The rest of the account stays in cash.

**Where the ideas come from.** *What Retail Is Playing* is a section of the AI-written DailyDigest Markets report. An AI analyst reads news, price moves and social-media attention and names four themes retail investors are trading. RetailPulse takes the fourth theme only.

**What makes it a strategy rather than a reading list:**

- a fixed theme-to-ETF map, with no judgment at trade time
- a liquidity check and a 20-day trend check before any order
- one trade at a time, sized at 25% of equity, never increased after losses
- a fixed ten-session holding period with a 21-calendar-day cap
- a waiting period that stops the strategy from jumping straight into the next theme after a rejected or finished trade

**Backtest, 3 January 2022 – 8 December 2026, after costs:**

| | Net return | Return / yr | Volatility | Sharpe | Sortino | Max drawdown |
|---|---:|---:|---:|---:|---:|---:|
| RetailPulse | +22.31% | +4.17% | 3.57% | 1.17 | 1.78 | −3.55% |
| SPY, buy and hold | +61.55% | +10.22% | 17.55% | 0.64 | | −24.50% |

RetailPulse was in a trade in 44% of sessions and averaged 11% of equity invested. It returned less than the S&P 500 but with a seventh of its drawdown and a daily correlation of 0.32 with it.

## 2. The signal source

The DailyDigest Markets report is produced by an AI analyst every weekday, and since 31 October 2026 at weekends too. Its *What Retail Is Playing* section lists four themes that retail investors are trading or discussing, each with a heading and a short note on why retail is there and where the idea breaks.

RetailPulse uses only the **fourth theme**. The rules were built and tested on that slot and are kept fixed; the other three themes are not used. Only the heading decides the trade. The body text is not read, and two tests on 631 themes found that reading its tone would not have improved results (section 5).

A report counts as available at 23:59:59 New York time on its printed date. The strategy acts on it at the next market opening.

## 3. Trading rules

1. **Newest report only.** At each U.S. market opening, the strategy looks at the newest available report. That report must be at most four calendar days old and not used before.
2. **Map the theme.** The fourth theme's heading is mapped to the 17-ETF universe with a fixed dictionary. Individual stocks go through a 153-stock crosswalk (for example NVDA → SOXX, TSLA → XLY, XOM → XLE, JPM → XLF), and several stocks in one sector count once. Themes with no faithful ETF are skipped. These include crypto, pure oil or silver, options trades, small caps, foreign markets other than Poland, private companies and IPOs, and themes with no clear direction. About half of all themes are skipped this way.
3. **Direction.** The trade is long unless the heading explicitly says short, bearish or inverse.
4. **Liquidity check.** The ETF must have an opening price and a median daily dollar volume of at least $10 million over the previous 20 sessions.
5. **Reserve the window.** A mapped, liquid theme reserves a ten-session window *before* the trend check. Each report can reserve only one window.
6. **Trend check.** A long needs the ETF's last completed close strictly above the average of its last 20 closes; a short needs it strictly below. If the check fails, the window stays reserved and the money stays in cash until the window ends.
7. **Size and enter.** Buy at the opening with 25% of current equity, including the entry fee, split equally across the mapped ETFs. Share counts stay fixed while the trade is open.
8. **Exit.** Sell at the opening of the tenth trading session after entry, never later than 21 calendar days after entry. There is no stop-loss and no profit target.
9. **Cooldown.** After a window ends, skip that session and the next one before a new window can start.

Costs in the backtest: 10 basis points per order, 3% a year on any short, no interest on cash. Prices are dividend- and split-adjusted; the opening price is scaled by the same adjustment as the close.

## 4. Sizing and risk

- **Position size.** 25% of equity per trade, one trade at a time. The most invested at any close was 28.8%. There is no leverage.
- **Loss per trade.** A basket that falls 15% costs about 3.75% of equity. The worst trade in the backtest was GLD in November 2026: −11.5% on the ETF and −2.9% of equity.
- **No stop-loss, by design.** The ten-session exit already caps how long a loser runs. Fixed stops at −5%, −8% and −10% did not improve results (section 5).
- **The trend check is the main risk control.** It kept the strategy out of most of the 2022 bear market. In 2022 the strategy was in a trade only 24% of the time and lost at most 2.8%.
- **Idle cash.** About 89% of the account is in cash on average. The backtest gives it no interest. Held in Treasury bills or a money-market fund, every 1% of yield would add roughly 0.9% a year.

## 5. Why this version

Every alternative below kept the same signals and changed one rule. None beat the chosen version on both return and risk-adjusted return. Figures run to 20 November 2026 unless marked; the strategy was flat from then to 8 December, so the totals are unchanged.

| Version | Net return | Max drawdown | Sharpe | Verdict |
|---|---:|---:|---:|---|
| **RetailPulse (chosen)** | **+22.31%** | **−3.55%** | **1.17** | reference |
| Add a fixed-dollar SPY short hedge | +7.98% | −4.32% | 0.55 | hedge cost more than it saved |
| Add a daily beta SPY hedge | +0.78% | −7.11% | 0.07 | worse on every measure |
| −5% stop-loss (resting order) | +19.25% | −3.97% | 1.09 | sold dips that recovered |
| −8% stop-loss (resting order) | +22.01% | −2.93% | 1.19 | gain comes from one trade |
| −10% stop-loss (resting order) | +20.08% | −3.55% | 1.08 | worse |
| −5% / −8% / −10% stop on the daily close | +20.46% to +20.93% | −3.24% to −3.55% | 1.10–1.15 | worse |
| Skip themes whose text is unfavourable | +21.33% | −3.55% | 1.21 | no reliable edge |
| Trade only themes whose text is favourable | +13.11% | −3.55% | 1.20 | drops the best trades |
| Remove GLD from the universe | +21.05% | −2.98% | 1.04 | worse; gold themes that passed the trend check beat SPY 68% of the time |
| Free the window when the trend check fails * | +13.55% vs +19.05% | −8.56% vs −3.55% | | more trades, worse results |
| Sector-versus-SPY trend check instead of the 20-day average * | +18.71% vs +19.05% | −3.55% | | no better |

\* Earlier study on 1,192 reports, with August–October 2023 and May 2024 missing. The second figure is that study's version of RetailPulse.

## 6. Backtest results

| Metric | Value |
|---|---:|
| Ending equity, from $100,000 | $122,305 |
| Net return / return per year | +22.31% / +4.17% |
| Volatility / downside deviation | 3.57% / 2.34% |
| Sharpe / Sortino / Calmar | 1.17 / 1.78 / 1.17 |
| Maximum drawdown | −3.55% (20 Nov 2026) |
| Worst day | −1.93% (3 Sep 2024) |
| Daily 95% / 99% value at risk | 0.35% / 0.64% |
| Trades, win rate, profit factor | 55, 69.1%, 2.60 |
| Average winner / loser | +$954 / −$821 |
| Median / longest recovery to a new high | 13.5 / 242 days |
| Months up / down / flat | 36 / 15 / 9 |
| Trading costs | $3,021 |

| Year | Net return | Max drawdown in year | Trades entered |
|---|---:|---:|---:|
| 2022 | +2.86% | −2.79% | 6 |
| 2023 | +3.11% | −2.93% | 13 |
| 2024 | +2.65% | −2.98% | 13 |
| 2025 | +3.01% | −2.15% | 14 |
| 2026 to 8 Dec | +9.07% | −3.55% | 9 |

Where the profit came from: XLK, XLE and SOXX produced 85% of net P&L, and 2026 produced 46% of it. Where the time went: 44% of sessions in a trade, 31% in reserved windows whose ETF failed the trend check, 15% in cooldowns and 10% waiting for a theme with an ETF.

## 7. Daily operation

1. **Evening (New York).** The day's DailyDigest Markets report is published.
2. **Before the next open.** The strategy reads the newest report's fourth theme, maps it, and checks liquidity and the 20-day trend from the previous close.
3. **At the open.** It reserves a window and buys if all checks pass, or waits. An open trade is sold at the opening of its tenth session.

The *What is on now* page shows the decision for the next opening, the latest themes and what happened to each, the trend and liquidity of all 17 ETFs, and performance over the month, quarter, year, last 12 months and since inception. Paper tracking on the site starts on 9 December 2026; earlier figures are the backtest.

## 8. Limitations

- **Concentrated results.** Three ETFs and one year produced most of the profit. An earlier analysis found no evidence that the entry timing beats random timing; returns come mainly from which sector each theme points to.
- **Small sample.** 55 trades in almost five years; a few trades move the totals noticeably.
- **Retrospective reports.** The 2022–2026 reports are current reconstructions. Treating each as available at the end of its printed date is a simulation assumption, not a record of live trading.
- **Long idle spells.** When the newest themes have no ETF (crypto, foreign markets, small caps), the strategy waits. It was flat from 20 November to 8 December 2026 for that reason.
- **No out-of-sample period.** The rules were fixed before the full-history run and no parameter was optimized, but no part of the history was held back.
- **Costs and fills.** Orders fill at the adjusted opening price with a 10 bp cost. Real spreads, slippage and taxes can differ.

## 9. Sources and reproduction

Code and ledgers are in the DailyDigest_Markets repository under `strategies/mapp_strategy`. The backtest comes from `python mapp_strategy.py extended-history --start 2022-01-01 --end <last session> --workers 12`, which fetches the public report archive and one Yahoo price download, checks both, and runs the frozen engine. `site/live_state.py` replays that run to produce the *What is on now* state, and `site/build_site.py` builds and publishes the pages.
