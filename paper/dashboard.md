# Quiet Money | GitHub paper portfolio

**SIMULATED ONLY — no broker or real orders.**
Executed with completed daily bars, next-session hypothetical opening fills,
75 bps assumed cost EACH way, and stop-first when OHLC order is unknown.
The strategy is unvalidated. This is NOT an investment performance claim.

| Metric | Value |
|---|---:|
| Latest evaluation date | 2026-12-31 |
| Initial bankroll | $25.00 |
| Marked portfolio equity | $22.42 |
| Cash | $5.68 |
| Total net P&L (marked) | $-2.58 |
| Total return | -10.34% |
| SPY passive return (observed period) | -3.63% |
| Return minus SPY (percentage points) | -6.71 |
| Current week net P&L (marked) | $-0.30 |
| Weekly target (not guaranteed) | +$100.00 |
| Progress against weekly target | -0.3% |
| Realized P&L | $-2.08 |
| Unrealized P&L, price marks | $-0.50 |
| Closed trades | 7 |
| Winning trades | 2 |
| Closed-trade win rate | 28.6% |
| Max snapshot-to-snapshot drawdown | 13.07% |
| Open positions | 2 |
| Pending next-session entries | 0 |
| Price feed errors | 0 |
| Stale position marks | NMFC, NMRK |
| Forward research signals logged | 11 |
| Shadow outcomes resolved | 9 |

## Open positions

| Ticker | Shares | Entry | Stop | Target | Opened |
|---|---:|---:|---:|---:|---|
| NMFC | 1 | $6.3573 | $5.8487 | $7.3745 | 2026-12-29 |
| NMRK | 1 | $10.8810 | $10.0105 | $12.6220 | 2026-12-22 |

## Pending signals

| Ticker | Recorded session | Close when signaled |
|---|---|---:|
| None | — | — |

## Most recent closed paper trades

| Ticker | Entry | Exit | Shares | Net P&L | Exit trigger |
|---|---|---|---:|---:|---|
| WVE | 2026-12-18 | 2026-12-18 | 4 | $-1.05 | protective_stop |
| ASYS | 2026-12-15 | 2026-12-17 | 1 | $+1.95 | profit_target |
| LCID | 2026-12-14 | 2026-12-14 | 4 | $-1.07 | protective_stop |
| RERE | 2026-12-01 | 2026-12-08 | 2 | $-0.72 | protective_stop |
| POWW | 2026-11-24 | 2026-12-03 | 5 | $+0.84 | time_exit |
| AMPX | 2026-11-13 | 2026-11-16 | 1 | $-0.89 | gap_through_stop |
| ACHR | 2026-11-13 | 2026-11-13 | 3 | $-1.14 | protective_stop |

## Evidence and operating rules

- Generated from a GitHub Actions scheduled run; portfolio history is committed to the `paper-state` branch.
- Market scans use price/volume data only; financial company research is separately available in the research radar.
- Cash-only, whole-share, long-only portfolio; 2 open slots and 60% maximum nominal exposure per position.
- Stops are simulated from daily OHLC. Actual gap losses and broker execution may be worse.
- Broken/stale OHLC bars, provider outages, and an unavailable position price must not invent an order or price.
- A first-day equity snapshot is not evidence of strategy quality. Independent out-of-sample testing, more trades, and liquidity/quotes are required before real-money consideration.
- A +$100 weekly target from $25 starting capital would be a 400% weekly return; it is an aspirational measurement, not a plausible guarantee.

