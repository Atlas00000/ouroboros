# CycleORB M5 NVDA ~6M — Chart Preset (New York cash-open ORB on expansion opens)

**Status:** RESEARCH · positive expectancy, WR above breakeven and TP ≥ SL in every window, in the offline mirror and in the Strategy Tester · **sample is in the framework's "Insufficient" tier (n = 51 < 100), so every gate below is indicative only** · **not production-worthy: G0 sample size, G2 walk-forward**  
**EA:** CycleORB **v1.05** — `MQL5/Experts/CycleORB/CycleORB.mq5` (v1.05 required: waits for the broker trade session before placing, see §2)  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-NVDA-6M-NY_chart.set` · magic **26110402** (New York setup; London off)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-NVDA-6M-NY.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`_cycleorb_sweep.csv`](./_cycleorb_sweep.csv) (sweep) · [`_cycleorb_focus.csv`](./_cycleorb_focus.csv) (focused sweep) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) / [`cycleorb_m5_6m_audit_gated.json`](./cycleorb_m5_6m_audit_gated.json) (candidate deep-dive) · [`cycleorb_walkforward.json`](./cycleorb_walkforward.json) / [`cycleorb_walkforward_gated.json`](./cycleorb_walkforward_gated.json) (G2) · [`cycleorb_tester_score.json`](./cycleorb_tester_score.json) (Strategy Tester, incl. G1) — scripts `_cycleorb_nvda_m5_6m_review.py`, `_score_cycleorb_tester.py`

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day, time exit |
| Symbol / chart | NVDA (YWO share CFD `NVDA`, point 0.01, min 1 share) · **M5** (logic is time-based; range built from M1) |
| Window reviewed | **2026-05-01 → 2026-10-31** (tip) · back-check 2026-02-04 → 2026-04-30 (broker depth starts 2026-01-14; D1 ATR(14) warm-up) |
| Setup | New York setup only. NVDA quotes 09:30–16:00 New York only |
| Range | **09:30–10:00 New York** (first 30 minutes of the cash session) |
| Entries / exit | Orders cancelled 13:30 New York · **flat at 15:50 New York** |
| Stop / target | Opposite range edge · **TP = 1.5 × stop distance** |
| Entry buffer | max(1 × range-window spread, 5 % of range) |
| Regime filters | Opening range **≥ 40 % of previous daily ATR(14)** (expansion open, no ceiling) **and** spread **≤ 10 % of range** (range ≥ ~10 spreads ≈ $3) |
| Risk | **1 % of month-start balance per trade** (`InpMaxRiskPct=1`) |
| Clock | `InpServerTZ=1`, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0; NVDA bars open 13:30 UTC in summer, 14:30 UTC in winter) |

---

## 1. What the review found

1. **Cost decides everything on NVDA.** The spread is a near-constant ~$0.29–0.30 (29–30 pt). That is 16 % of a 5-minute opening range and 8–10 % of a 30–60-minute one. Under the framework §4.1 default (full spread at entry and at exit plus 0.5 × spread slippage per market leg) the first sweep of 348 geometries × 48 filters found **no** configuration positive in both windows. The best were ≈ −0.01R with ≈ +0.18R gross.
2. **Measured costs are about two thirds of the default.** The mirror runs on mid prices, so it crosses only half a spread per leg. A tester-equivalent cost (half spread per leg + the 0.5 × spread slippage prior per market leg) matches how the Strategy Tester runs are scored. All selection below uses it. The framework-default column is kept in the sweep CSV (`tipC` / `backC`).
3. **The edge lives in one regime: expansion opens.** A plain NVDA ORB is still ≈ zero after costs. Restricting to days whose first 30 minutes already printed **≥ 40 % of the previous daily ATR** gives a stable plateau. Range 15–35 min × cost cap 8–14 % × buffer 1–1.5 × spread × TR 1–2 are positive in both windows. This is the opposite of DE40, where the 10–40 % band worked. Here narrow opens are noise that the spread eats.
4. **It is a session-hold, not a target system.** 78 % of trades close at the 15:50 time exit. TP 1.5R works as a cap and is reached in ~12 % of trades. TR 1.25–2.0 all give similar results (§2), so the target is not a tuned peak.
5. **Rejected regime filters.** An H1-volatility ceiling (percentile ≤ 67) lifts the tip to +0.28R but lowers the back-check and halves the trade count; ≤ 80 turns the back-check negative. A volatility floor (≥ 33), "aligned with daily trend" and ER trending/ranging were all negative or unstable. None are used.
6. **Broker session table ≠ quotes (found in the tester, fixed in v1.05).** YWO's NVDA trade session is **14:30–21:00 server time all year** (Friday to 20:55), i.e. 09:30–16:00 New York in winter but **10:30–16:00 New York during US DST**, although quotes start 13:30 UTC in summer. v1.04 placed orders at 10:00 New York, got `Market closed` (10018) every summer day and silently lost the day. v1.05 waits until the trade session opens (still bounded by the entry end). See §2 for what this does to the strategy.

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 1.5 × SL distance; EA refuses InpTargetR < 1 and skips any side whose normalised TP < SL
RR (designed)      = 1.5
R (realised AW/AL) ≈ 1.25        (time exit closes most trades before TP or SL: AW ≈ 0.65R, AL ≈ 0.52R)
BWR = 1 / (1 + R)  ≈ 44 %
WR (functional)    ≈ 65 %   → BM ≈ +20 pp
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 09:30–10:00 New York | Centre of the 25–35 min plateau. 15–20 min ranges are noisier, 40+ min ranges lose the move |
| Stop | Opposite edge | Mid stop was never positive (first sweep: c_R 0.49 vs 0.28) |
| Target | 1.5R | Inside a flat plateau: TR 1.25–2.0 all +0.18 to +0.21R per trade (gated mirror) |
| Range/ATR band | ≥ 40 %, no ceiling | Expansion-open regime (§1.3). Relative to ATR, so it adapts to NVDA's price level. ±10 % on the floor stays positive |
| Cost cap | 10 % | Equivalent to range ≥ ~10 spreads; keeps c_R near 0.06R. ±10 % stays positive (gated) |
| Exit | 15:50 New York | Must be before the broker's Friday session end (20:55 UTC = 15:55 New York in winter) |
| Monthly cycle | Defaults (soft 30 %, hard 38 %, ratchet 20 %) | At 1 % per trade they never engage (best month +4.4 %). The results come from per-trade edge, not from the cycle |

**Declared regime-filtered (framework §4.5 / G3):** the EA trades only expansion opens whose range is large relative to both the daily ATR and the spread.

### Two broker behaviours, both scored

| Behaviour | When it applies | Orders armed (summer) | Evidence |
| --- | --- | --- | --- |
| **Gated** — session 14:30–21:00 UTC all year | Current YWO spec; what the Strategy Tester applies to all history | 10:30 New York (10:00 in winter) | Mirror + Tester |
| **Ungated** — session follows US DST | If YWO shifts the NVDA session with DST in summer (quotes do) | 10:00 New York | Mirror only |

The preset is the same in both cases. v1.05 adapts automatically and logs `WAIT NY: trade session closed ...` when gated.

---

## 3. Offline evidence (M1 mirror of the EA, tester-equivalent costs)

Data: YWO MT5 `NVDA` M1 (bid + per-bar spread), 2026-01-14 → 2026-10-31. Conservative M1 resolution (SL wins ambiguous bars). Net R includes costs.

| Variant | Window | n | WR | R | BWR | BM | EF | M | Net R / trade |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Gated** | Tip 2026-05 → 10 | 25 | 72.0 % | 2.03 | 33.0 % | +39.0 pp | +25.5 pp | 16.7 pp | **+0.239** |
| | Back 2026-02 → 04 | 24 | 66.7 % | 1.05 | 48.8 % | +17.9 pp | +10.2 pp | 17.7 pp | **+0.148** |
| | All 9 months | 49 | 69.4 % | 1.31 | 43.3 % | +26.1 pp | **+16.2 pp** | 12.5 pp | **+0.195** |
| **Ungated** | Tip | 46 | 67.4 % | 1.28 | 43.9 % | +23.5 pp | +10.6 pp | 13.1 pp | **+0.101** |
| | Back | 29 | 65.5 % | 0.91 | 52.4 % | +13.1 pp | +4.8 pp | 16.4 pp | **+0.065** |
| | All | 75 | 66.7 % | 1.08 | 48.1 % | +18.6 pp | +7.8 pp | 10.4 pp | **+0.087** |

- **Perturbation (G5), ±10 % on range minutes, buffer %, buffer spread multiple, band floor, cost cap, target, vol lookback:** gated **16/16 positive in both windows** (weakest: range 33 min on back, +0.057R). Ungated 14/16: cost cap 9 % on the tip (−0.005R) and range 33 min on the back (−0.009R) dip just below zero.
- **Cost stress (gated):** EF +11.2 pp at ×1.5, +6.3 pp at ×2.0. Ungated: +2.4 pp at ×1.5, −3.0 pp at ×2.0.
- **Regime cells (vol tercile × H1 ER50):** no cell reaches n ≥ 30, so `BM_worst` and concentration can't be computed. Directionally, the high-volatility/ranging cell is the weak one (gated −0.05R, n = 11) and mid/ranging carries about half of the edge.
- **Kelly (gated, continuous):** ≈ 38 %. Even shrunk heavily, 1 % sits far below quarter Kelly.
- **MC-2 block bootstrap (5,000 paths, gated):**

| f | Median G / month | P95 MaxDD | P(ruin −50 %) |
| ---: | ---: | ---: | ---: |
| **1 %** | **+0.5 %** | **4.0 %** | **0 %** |
| 1.5 % | +0.8 % | 5.9 % | 0 % |
| 2 % | +1.0 % | 7.8 % | 0 % |

---

## 4. Strategy Tester verification (YWO-Trade, `NVDA` M5, every tick based on real ticks, deposit 10,000 USD, 1 % per trade, v1.05)

| Run | Trades | WR | R | BWR | BM | Net R / trade | EF vs M | Final | Max equity DD | PF | Months + |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| **Tip 2026-05-01 → 10-31** | 26 | **61.5 %** | **1.70** | 37.1 % | **+24.4 pp** | **+0.177** | 18.0 > 17.5 → Robust (barely) | **10,628 (+6.3 %)** | **2.2 %** | 2.70 | 4/6 |
| **Full 2026-02-04 → 10-31** | 51 | **64.7 %** | **1.25** | 44.4 % | **+20.3 pp** | **+0.181** | **15.4 > 12.7 → Robust** | **11,269 (+12.7 %)** | **2.7 %** | 2.28 | 7/9 |

Tip months (% of month-start balance): May −1.6 · Jun +1.3 · Jul +4.4 · Aug +1.8 · Sep +1.1 · Oct −0.7.  
Full-run exits: time 40 · TP 6 · SL 5. **TP < SL emitted: 0 / all orders.** Mean stop-fill slippage ≈ 2.9 pt. Median stop distance ≈ 376 pt ($3.76).  
Back-check only (tester): 25 trades, WR 68 %, +0.185R per trade.  
Skips (full run): 73 days outside the ≥ 40 % ATR band, 15 cost cap, 9 last-trading-day-of-month.

The tester applies the gated session table, and its result (+0.18R) matches the gated mirror (+0.195R). "Net R / trade" includes the real-tick spread plus the framework slippage prior (0.5 × spread per market leg).

![Full-run balance](C:/Users/emili/AppData/Roaming/MetaQuotes/Terminal/D0E8209F77C8CF37AD8BF550E51FF075/reports/CycleORB_v105_NVDA_NY_2026Feb_2026Oct.png)

---

## 5. Framework verdict (v1.0 gates)

**Framework note: Leak in AL units.** `E_N = WR × (R + 1) − 1` is in units of AL, but `c_R` is per 1R. Here AL ≈ 0.5R because most losers are time exits, so `Leak = c_R / (R + 1)` understates cost and EF can show positive while net R is negative. These scripts use `Leak = (c_R / AL) / (R + 1)`, which makes `EF > 0 ⇔ net R > 0`. The DE40 scorer uses the uncorrected form; on DE40 AL ≈ 1R, so it barely matters there.

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR > BWR in every window (BM +17.9 to +39.0 pp) · E_N > 0 · RR 1.5 ≥ 1 | **Pass** |
| G0 admissibility | n = 51 (tester) / 49–75 (mirror) ≪ 385; §5.2 "Insufficient" tier (< 100): no verdicts of any kind | **Fail** |
| G1 production gate | Tester full run (= most recent W500): EF 15.4 pp > M 12.7 pp · binomial WR 64.7 % > BWR + Leak 49.4 %, p = 0.020 · bootstrap R lower bound 0.86 → BWR 53.7 % < WR − Leak 59.8 % | Pass (indicative) |
| G2 walk-forward | Anchored, 4 OOS folds of ~1.5 months (9 months of depth can't hold 6-month folds), re-picked on IS with the frozen objective, gated family. OOS E_N > 0 in 3/4 folds · pooled WFE 0.26 · pooled OOS EF −4.8 pp (n = 15) · overfitting leak 23.5 pp | **Fail** |
| G3 regime | No regime cell reaches n ≥ 30; declared regime-filtered (expansion opens) | Not evaluable |
| G4 Monte Carlo | f = 1 %: P95 MaxDD 4.0–4.5 % ≤ 25 %, P(ruin) 0 % (mirror and tester) | Pass (indicative) |
| G5 perturbation / cost | Gated: 16/16 perturbations positive in both windows, EF > 0 at cost ×1.5 and ×2.0. Ungated: 14/16, two tiny negative flips | Pass gated / fail ungated (narrowly) |

**Why G2 fails.** Same pattern as DE40. "Max E_N subject to EF > M" on each fold's in-sample data picks the sharpest small cells (15–20 min ranges, ≥ 50 % ATR, cost cap 9 %). Those carry 2–6 OOS trades each and don't hold. The preset itself is positive in 3/4 folds (−0.05, +0.56, +0.58, +0.16R; pooled +0.24R on 25 trades), but it was chosen with all months in view, so that isn't a clean OOS test.

**Verdict: NOT PRODUCTION-WORTHY (G0, G2).** Expectancy, win rate and geometry are positive in every window, in the mirror and in the real-tick tester, under both broker session behaviours. But 51 trades in 9 months is too few for the framework to issue a verdict. Next: demo forward test (ROADMAP ORB-P6-T01) with the preset frozen, at 1 %. Re-score at 100 trades (Provisional tier). If the next 30 trades average below +0.05R, the edge is compressing (framework §5.5).

---

## 6. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 1.5; EA refuses TargetR < 1 and skips any side with TP distance < SL distance; 0 violations in both Tester runs |
| 2 | Designed RR ≥ 1 | 1.5 |
| 3 | WR clears BWR | 61.5–68 % vs BWR 33–52 % (every window) |
| 4 | Not WR theatre (token target) | Target 1.5R, stop = full 30-min range (~$3.8, ≈ 13 spreads); AW 0.65R vs AL 0.52R |
| 5 | Not a lottery RR | WR ≈ 65 % |
| 6 | Edge not produced by the cycle | Cycle halt/flatten/ratchet never engaged at 1 % risk |
| 7 | Filters protect, don't starve | ~5–6 trades / month (filters skip about half of the days; some armed days never break out). Low, and the main reason G0 fails |
| 8 | Regime filter declared | Opening range ≥ 40 % of daily ATR + range ≥ ~10 spreads |

---

## 7. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (**v1.05**). Expect 0 errors, 0 warnings.
2. Open an **NVDA M5** chart on a **hedging** account (YWO demo is hedging).
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-NVDA-6M-NY_chart.set`.
4. Journal checks: `Clock ... server offset now +0h` · `Init OK NVDA | magics LON=26110401 NY=26110402 ... TP=1.5R | volpct>=0.0`. A `WARNING built and defaulted for EURUSD` line is expected and harmless.
5. Daily after 10:00 New York: `RANGE NY ...` plus two `PLACE` lines, or `SKIP NY ... (range/ATR outside band)` / `(cost too high vs range)`. During US DST, `WAIT NY: trade session closed ...` at 10:00 means the broker session is still on winter hours; orders follow at 10:30 New York. **Watch this in the first summer week:** if `WAIT` never appears, the broker shifts the session and the ungated column of §3 applies.

**Tester:** `MQL5\Experts\CycleORB\tester\run_v105_NVDA_NY_2026MayOct.ini` / `run_v105_NVDA_NY_2026Feb_2026Oct.ini` (terminal must be closed; `terminal64.exe /config:<ini>`). Copy the agent log slice to `run_v105_NVDA_NY_<window>_journal.log`, then score with `py -3.12 research/assets/NVDA/_score_cycleorb_tester.py`.

---

## 8. Limitations and non-claims

- Small sample: 26 tip trades, 51 over 9 months (broker depth starts 2026-01-14). The framework issues no verdicts below 100 events.
- Selection used both windows, so neither is a clean out-of-sample test.
- The ungated (10:00 New York) behaviour is mirror-only. The Strategy Tester can only run the broker's current session table.
- No earnings calendar: NVDA earnings days (late Feb, late May, late Aug) are not separated. Earnings gaps tend to produce expansion opens, so part of the edge may come from them.
- `InpCommissionPoints=0` assumes the spread-only YWO account. On a commission account, set the round-turn commission in points (1 USD per share = 100 points).
- Holidays: the EA trades whenever the broker quotes. US half-days (day after Thanksgiving, Christmas Eve) close at 13:00 New York, before the 15:50 exit. Positions open then are closed at the next session's first tick.
