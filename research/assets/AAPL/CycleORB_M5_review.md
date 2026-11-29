# CycleORB M5 AAPL ~6M — Review (research preset only)

**Status:** **NO-GO for production.** No CycleORB configuration on AAPL has positive expectancy after costs in both the last 6 months and the 2024–2026 back-check. A **research preset fitted to the 6-month tip only** was issued on request (§5). It is **NOT production-worthy**: its back-check loses, and in the real-tick tester its tip edge is ≈ 0 after the framework slippage prior.
**EA:** CycleORB v1.05+ (`MQL5/Experts/CycleORB`), New York setup. The research preset needs `InpTrendSideOnly` (v1.05).
**Framework:** `docs/framework/unified_edge_framework.md` v1.0.
**Evidence:** [`_cycleorb_sweep.log`](./_cycleorb_sweep.log) (full sweep) · [`_cycleorb_focus.log`](./_cycleorb_focus.log) + [`_cycleorb_focus.csv`](./_cycleorb_focus.csv) (focused sweep) · [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) · script [`_cycleorb_aapl_m5_6m_review.py`](./_cycleorb_aapl_m5_6m_review.py).

| Field | Value |
| --- | --- |
| Symbol | YWO-Trade `Apple` (contract 1 share, min 1 lot, max 100, spread-only, no commission) |
| Session quoted | US cash hours only, 09:30–15:59 New York |
| Spread | ~0.29 USD in 2025–2026 (≈ 8.5 bps); ~0.05 USD in 2024 |
| Window reviewed | Tip **2026-05-01 → 2026-10-31** · back-check 2024-02-15 → 2026-04-30 |
| Method | M1 mirror of the EA per-trade logic (same as the DE40 review), conservative M1 resolution, costs measured per event |

---

## 1. Findings

1. **The breakout's gross edge is small and doesn't persist.** Before costs, a plain 09:30 opening-range breakout makes +0.10 to +0.15R per trade on the tip but only +0.01 to +0.02R over the 26-month back-check.
2. **Costs exceed it.** Per-trade cost on realistic crossing is 0.09–0.11R in the back window and 0.14–0.19R on the tip. On the framework §4.1 defaults it is 0.13–0.17R and 0.21–0.28R. The spread rose about 6× from 2024 to 2025–26, and stops are typically 3–4 USD.
3. **No filter fixes it.** Results by sweep:

| Sweep | Variants | Positive in both windows |
| --- | ---: | ---: |
| Full: range start 09:30 / 09:45 / 10:00; 15–60 min ranges; 3 exits; opposite/mid stop; 3 buffers; 6 range/ATR bands; 3 cost caps; 8 regimes (H1 vol percentile 25/33/50, daily trend side, vol tercile, ER trending/ranging); TargetR 1–3 | 186,624 | **4** (needs a filter the EA lacks, about +0.02R, 32 tip trades — noise) |
| Focused: 30–120 min ranges (wider stops); relative opening volume; trend side; combinations; scored on framework **and** realistic costs | 9,600 | **0** under either cost model |

4. **Tip-only winners are overfits.** 9 % of focused variants are positive on the tip alone, up to +0.18R per trade and 60–70 % WR (mostly the trend-side filter, 1–1.25R target). **Every one** of them is negative in the back-check (−0.05 to −0.12R per trade).
5. **A fade won't work either.** Its gross edge would be about minus the breakout's (≈ 0 over 26 months), so it would still pay the same costs.

## 2. Framework verdict

| Stage / gate | Result |
| --- | --- |
| Stage 0 (`WR > BWR`, TP ≥ SL) | Geometry is valid (TargetR ≥ 1, never TP < SL), and gross WR sits near the frontier (back ≈ 44–50 % against BWR ≈ 43–45 %). Net expectancy after costs is negative |
| Stage 1 (`EF > M`) | `EF ≤ 0` after costs in every configuration that keeps n ≥ 100 in the back window → **Negative zone** |
| G2 walk-forward | Not run (no candidate). The tip-vs-back flip above already shows what G2 would find |
| Verdict | **Reject for CycleORB on AAPL at this broker** (framework §4.6 "Negative") |

**Unit note for the scoring engine:** with many time exits, AL ≪ 1R. `EF` (which reads `c_R` in AL units) can then be positive while net R per trade is negative. So this review required both `EF > 0` and net R > 0.

## 3. Data caveats

- Broker M1 history **before 2025-06-18 is stamped UTC+3**, and UTC+0 after. The script shifts it. The Strategy Tester replays raw stamps, so any CycleORB tester run on `Apple` with `InpServerFixedOffsetH=0` is only valid **from 2025-06-18**.
- Tick volume (used for relative volume) changes level at the same date. The 20-day relative measure is distorted for about a month after it.
- The 2024 spread (~0.05 USD) flatters the early back window. Even so, the back window is negative.

## 4. What would change the verdict

- **A lower-cost venue.** At about 0.05 USD spread (the 2024 level), costs fall to about 0.03R per trade. Even then the long-run gross edge (+0.01–0.02R) is too thin. → AAPL opening-range breakout is not worth pursuing.
- AAPL's own profile reads mean-reversion-leaning on H1. Mean-reversion EAs (BMRG card in this folder) are the better fit for this symbol.

---

## 5. Research preset — 6-month tip fit (NOT production)

**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-AAPL-6M-NY-RESEARCH_chart.set` · **(tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-AAPL-6M-NY-RESEARCH.set` (identical) · magic **26110602** (NY).
**Evidence:** [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) (mirror deep-dive) · [`cycleorb_tester_score.json`](./cycleorb_tester_score.json) (tester, incl. G1) · script [`_score_cycleorb_tester.py`](./_score_cycleorb_tester.py).

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 09:30–10:00 New York | Cash open; the most-traded cell of a tip plateau (30–60 min all positive) |
| Entries / exit | Orders cancelled 13:30 · flat 15:55 | Before the 16:00 close (the broker quotes stop at 15:59) |
| Stop / target | Opposite range edge · **TP = 1.1 × stop distance** | Never TP < SL. On the tip, 1.0–1.25R is the positive zone (higher targets give the trend back by the close) |
| Regime filter 1 | **`InpTrendSideOnly`**: arm only the side of the previous D1 close vs D1 SMA(20) | 185 of 208 tip-positive variants use it. AAPL ran up ~20 % in May–Oct 2026; this is trend beta |
| Regime filter 2 | Range 20–80 % of previous daily ATR(14) | Plateau: 15–90 % all positive on the tip |
| Cost cap | Off (`InpMaxCostRangePct=100`) | The spread enters as measured cost instead |
| Risk | **0.5 %** per trade | Half the usual 1 %: the back-check is negative |

**Offline mirror, tip 2026-05 → 10:** 43 trades, WR 69.8 %, R 1.27, BWR 44.0 %. Net +0.05R per trade on framework costs (EF 15.5 pp > M 13.3 pp), +0.13R on realistic costs. 13/13 perturbations (±10 %) stay positive on the tip. Back-check (2024-02 → 2026-04): −0.12R per trade. With the broker session gate (below) the tip has 30 trades, WR 66.7 %, +0.12R realistic.

**Strategy Tester** (YWO-Trade, `Apple` M5, every tick based on real ticks, 10,000 USD, 0.5 % risk):

| Run | Trades | WR | R | BWR | BM | Net R / trade (tester) | Net R / trade (+ slippage prior) | Final | Months + |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Tip 2026-05-01 → 10-31** | 32 | **53.1 %** | 1.10 | 47.7 % | **+5.4 pp** | **+0.06** (PF 1.24) | **−0.02** (PF 0.94) | 10,097 (+1.0 %) | 4/6 |
| 2025-07-01 → 2026-04-30 (part of the 2025-07 → 2026-10 run) | 56 | 30.4 % | 1.10 | 47.6 % | −17.3 pp | — | −0.28 | — | — |
| Full 2025-07-01 → 2026-10-31 | 88 | 38.6 % | 1.11 | 47.4 % | −8.8 pp | — | −0.19 | 9,566 (−4.3 %) | 7/16 |

- TP < SL emitted: **0** in both runs. Tip exits: 23 time exit, 5 TP, 4 SL.
- **Tip framework zone: Fragile** (EF 1.7 pp ≪ M 16.3 pp; G1 fails). WR and geometry clear the frontier, but expectancy is only positive before the framework's 0.5 × spread slippage prior. Measured tester entry slippage is about 1.7 pt vs a prior of about 15 pt per leg.
- **Mirror vs tester:** on the 26 days both traded, sides match and gross R agrees (+0.25 vs +0.23). The tester adds 6 marginal breakouts, mostly stopped out, and misses 4 of the mirror's, mostly winners. That's consistent with buy stops triggering on the ask, not mid. The mirror is optimistic by about 0.06R per trade here.
- **Broker session gate:** YWO's `Apple` trade session is 14:30–21:00 UTC (winter hours) and the tester applies it to all history. During US DST, orders therefore wait until 10:30 New York (`WAIT NY ...` in the journal). Live, from now (EST) until March 2027, orders go in at 10:00 New York, as in the ungated mirror.

**Verdict: research only — NOT PRODUCTION-WORTHY** (G0 n = 32; G1 fails on the tip; G2/back-check negative; G5 cost stress negative). If you run it, run it on demo at ≤ 0.5 %. Stop if the first 30 trades average below 0 net R.

**Load:** compile `CycleORB.mq5` (0 errors / 0 warnings), open an **Apple M5** chart on the hedging account, attach `CycleORB`, then Inputs → Load the chart preset. Journal check: `Init OK Apple | ... TP=1.10R | ... trendside=on(SMA20)`. Daily at 10:00 New York (or 10:30 in DST if gated): `RANGE NY ... trend=±1` plus one `PLACE` line, or `SKIP NY ... (range/ATR outside band)`. **Tester:** `tester/run_v105_AAPL_NY_2026MayOct.ini` / `run_v105_AAPL_NY_2025Jul_2026Oct.ini` (terminal closed; `terminal64.exe /config:<ini>`). Copy the agent log slice to `run_v105_AAPL_NY_<window>_journal.log`, then run `py -3.12 research/assets/AAPL/_score_cycleorb_tester.py`.
