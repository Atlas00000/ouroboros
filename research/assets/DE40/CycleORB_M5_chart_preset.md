# CycleORB M5 DE40 ~6M — Chart Preset (Frankfurt first-hour ORB, regime-filtered)

**Status:** RESEARCH · positive expectancy, WR above breakeven and TP ≥ SL in every window · robust on the 17-month sample, **fragile on the 6-month tip alone** · G0 waived by request · **not production-worthy: G2 walk-forward fails** (see §5)  
**EA:** CycleORB **v1.04** — `MQL5/Experts/CycleORB/CycleORB.mq5` (v1.04 required: H1 volatility regime filter `InpMinVolPct`)  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-DE40-6M-FRA_chart.set` · magic **26110301** (London/Frankfurt setup; NY off)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-DE40-6M-FRA.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) (sweep) · [`_cycleorb_focus.csv`](./_cycleorb_focus.csv) (focused sweep) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) (candidate deep-dive) · [`cycleorb_walkforward.json`](./cycleorb_walkforward.json) (G2) · [`cycleorb_tester_score.json`](./cycleorb_tester_score.json) (Strategy Tester, incl. G1) — scripts `_cycleorb_de40_m5_6m_review.py`, `_score_cycleorb_tester.py`

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day, time exit |
| Symbol / chart | DE40 (YWO ticker **`DE30`**, "Germany 40 Index") · **M5** (logic is time-based; range built from M1) |
| Window reviewed | **2026-05-01 → 2026-10-31** (tip) · back-check 2025-06-05 (broker depth start) → 2026-04-30 |
| Setup | "London" setup only. London clock = Frankfurt clock − 1 h all year (EU DST), so it tracks Xetra exactly |
| Range | **09:15–10:15 Frankfurt** (08:15 + 60 min London) |
| Entries / exit | Orders cancelled 12:30 Frankfurt · **flat at 17:00 Frankfurt** (before the 17:30 close, when the spread widens 0.84 → 4.1 pt) |
| Stop / target | Opposite range edge · **TP = 2.5 × stop distance** |
| Regime filters | Range **10–40 % of previous daily ATR(14)** **and** H1 ATR(20) percentile over 500 H1 bars **≥ 33** (not the low-vol tercile) |
| Risk | **1 % of month-start balance per trade** (`InpMaxRiskPct=1`) |
| Clock | `InpServerTZ=1`, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0, verified: last tick time = UTC now) |

---

## 1. What the review found

1. **The plain DAX opening-range breakout has no edge here.** 124 geometries (Frankfurt 09:00 / 09:15 open, US 08:00 / 09:30 open, 15 / 30 / 60-min ranges, three exits, opposite/mid stop, three buffers) are roughly zero or flip sign between the tip and the back-check without filters.
2. **Spread decides the session.** `DE30` costs 0.84 pt only during Xetra hours (09:00–17:30 Frankfurt). Outside it is 4.1 pt (10.2 pt overnight). Ranges and exits are kept inside cash hours.
3. **Range length matters most.** 60-min ranges are positive in both windows in 41 % of the full sweep vs 10 % for 15-min ranges. The 15-min range catches opening-auction noise, and the wide 60-min stop survives it.
4. **The edge lives in one regime: H1 volatility not in its low tercile.** Without the vol filter only 27 % of the focused family is positive in both windows; with it, 46–66 %. Daily-trend side-only orders, H1 ER trending/ranging and "not high vol" add nothing stable (trending starves to ~1 trade/month) and were dropped.
5. **New York setup is off.** Both US windows (08:00 data, 09:30 cash open) flip sign between windows.

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 2.5 × SL distance; EA refuses InpTargetR < 1 and skips any side whose normalised TP < SL
RR (designed)      = 2.5
R (realised)       ≈ 1.5–1.6   (time exit at 17:00 Frankfurt closes ~45 % of trades before TP or SL)
BWR = 1 / (1 + R)  ≈ 39 %
WR (functional)    ≈ 49–50 %   → BM ≈ +10 pp
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 09:15–10:15 Frankfurt | Ranges ending 10:15 are the most stable cell (09:00+75 min behaves the same). It skips the opening auction and includes the 10:00 EZ data slot |
| Stop | Opposite edge | Higher WR than mid (~50 % vs ~40 %) at the same expectancy — matches the "functional win rate" goal |
| Target | 2.5R | Inside a flat plateau: 2.25R–3.5R all give +0.20 to +0.26R per trade. Not a tuned peak |
| Range/ATR band | 10–40 % | Drops dead opens (< 10 %) and opens that already used up the day's range (> 40 %). Same total R as no band with about half the drawdown |
| Vol filter | H1 ATR(20) percentile ≥ 33 | The framework's own §4.5 tercile line ("not low-vol"), not fitted. ±10 % (30 / 36.3) both stay positive |
| Monthly cycle | Defaults (soft 30 %, hard 38 %, ratchet 20 %) | At 1 % per trade they never engage (best month +4.4 %). The results come from per-trade edge, not cycle truncation |

**Declared regime-filtered (framework §4.5 / G3):** the EA only trades days where recent H1 volatility is at least mid-tercile and the first-hour range is a normal fraction of the daily ATR. Both filters are relative, so they adapt as DAX volatility changes.

---

## 3. Offline evidence (M1 mirror of the EA, framework §4.1 default costs as Leak)

Data: YWO MT5 `DE30` M1 (bid + per-bar spread), 2025-06-05 → 2026-10-31. Conservative M1 resolution (SL wins ambiguous bars). Costs: entry + exit spread + 0.5 × spread slippage per market leg.

| Window | n | WR | R | BWR | BM | Leak | EF | M | Net R / trade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tip 2026-05 → 10 | 46 | 47.8 % | 1.41 | 41.5 % | +6.3 pp | 1.0 pp | +5.3 pp | 13.9 pp | **+0.118** |
| Back 2025-06 → 2026-04 | 75 | 52.0 % | 1.64 | 37.9 % | +14.1 pp | 1.8 pp | +12.3 pp | 11.0 pp | **+0.272** |
| All 17 months | 121 | 50.4 % | 1.54 | 39.4 % | +11.0 pp | 1.4 pp | **+9.6 pp** | 8.8 pp | **+0.214** |

- **Perturbation (G5):** range 54 / 66 min, buffer ±10 %, band low/high ±10 %, target ±10 %, vol floor ±10 % → **12/12 positive in both windows** (24/24 checks). Weakest: 54-min range on the tip (+0.049R).
- **Cost stress:** EF +8.8 pp at ×1.5, +8.0 pp at ×2.0 (stops are ~95–150 pt against a 0.84 pt spread).
- **Regime cells (vol tercile × H1 ER50, n ≥ 30):** high/ranging BM +7.8 pp, mid/ranging BM +10.9 pp → **BM_worst +7.9 pp**, concentration 58 % (≤ 70 %).
- **Kelly:** continuous ≈ 12 %. Pessimistic edge (WR shrunk by M) ≈ 3 % → quarter–half Kelly ≈ 0.8–1.6 %. **1 % sits in that band.**
- **MC-2 block bootstrap (5,000 paths):**

| f | Median G / month | P95 MaxDD | P(ruin −50 %) |
| ---: | ---: | ---: | ---: |
| **1 %** | **+1.6 %** | **8.5 %** | **0 %** |
| 1.5 % | +2.3 % | 12.6 % | 0 % |
| 2 % | +3.0 % | 16.6 % | 0 % |

---

## 4. Strategy Tester verification (YWO-Trade, `DE30` M5, every tick based on real ticks, deposit 10,000 USD, 1 % per trade)

Real ticks are available for the whole window (from 2025-06-05).

| Run | Trades | WR | R | BWR | BM | Net R / trade | EF vs M | Final | Max equity DD | PF | Months + |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| **Tip 2026-05-01 → 10-31** | 47 | **44.7 %** | **1.46** | 40.7 % | **+4.0 pp** | **+0.086** | 3.7 < 13.7 → Fragile | **10,466 (+4.7 %)** | **6.2 %** | 1.20 | 3/6 (worst −0.3 %) |
| **Full 2025-06-05 → 2026-10-31** | 120 | **49.2 %** | **1.57** | 38.9 % | **+10.2 pp** | **+0.222** | **9.7 > 8.8 → Robust** | **13,118 (+31.2 %)** | **6.4 %** | 1.50 | 12/16 |

Tip months (% of month-start balance): May +0.4 · Jun +3.2 · Jul +0.1 · Aug −0.3 · Sep +1.1 · Oct +0.0.  
Full-run exits: time 53 · SL 49 · TP 18. **TP < SL emitted: 0 / all orders.** Mean stop-fill slippage ≈ 1.25 pt. Median stop distance ≈ 94 pt.  
Back-check only (2025-06 → 2026-04, tester): 73 trades, WR 52.1 %, R 1.66, +0.31R per trade.  
June 2025 has no trades: the H1 vol percentile needs ~3 weeks of broker history at the data start.

"Net R / trade" includes the real-tick spread plus the framework slippage prior (0.5 × spread per market leg). The prior costs only ~0.01R per trade here.

![Full-run balance](C:/Users/emili/AppData/Roaming/MetaQuotes/Terminal/D0E8209F77C8CF37AD8BF550E51FF075/reports/CycleORB_v104_DE40_FRA_2025Jun_2026Oct.png)

---

## 5. Framework verdict (v1.0 gates)

G0 (sample size ≥ 385, and the §5.2 rule that provisional samples cannot pass gates) is **waived by request**. The other gates are scored on the available 120–121 events.

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR > BWR in every window (BM +4.0 pp tip, +10.2 pp 17 months) · E_N > 0 · RR 2.5 ≥ 1 | **Pass** |
| G0 admissibility | n = 120 < 385 | **Waived** |
| G1 production gate | Tester, 17 months (= the most recent W500, since n < 500): EF 9.7 pp > M 8.8 pp · one-sided binomial WR 49.2 % > BWR + Leak 39.4 %, p = 0.019 · bootstrap R lower bound 1.28 → BWR 43.9 % < WR − Leak 48.7 % | **Pass** |
| G2 walk-forward | Anchored, 4 OOS folds of ~3 months (6-month folds don't fit in 17 months of depth), parameters re-picked on IS with the frozen objective. OOS E_N > 0 in 2/4 folds · pooled WFE 0.18 · pooled OOS EF +3.8 pp · overfitting leak 19.8 pp | **Fail** |
| G3 regime | BM_worst +7.9 pp > 0 · concentration 58 % · declared regime-filtered | **Pass** |
| G4 Monte Carlo | f = 1 %: P95 MaxDD 8.5–9.5 % ≤ 25 %, P(ruin) 0 % | **Pass at 1 %** |
| G5 perturbation / cost | 12/12 perturbations positive in both windows · EF > 0 at cost ×1.5 and ×2.0 | **Pass** |

**Why G2 fails.** G2 tests the selection *procedure*, not this preset. On each fold's in-sample data, "max E_N subject to EF > M" chases the sharpest cell (09:00 + 75 min, mid stop, 3R). Those picks collapse out of sample (IS E_N +0.75 → OOS +0.14). The preset was chosen differently, from the centre of a stable plateau, and its own per-fold results are positive in **4/4 folds** (pooled +0.21R per trade, EF +8.2 pp). That isn't a clean OOS, though, because the preset was chosen with all 17 months in view. Read this as "a stable region exists; picking the in-sample peak overfits".

**Verdict: NOT PRODUCTION-WORTHY (G2).** With G0 waived, every other gate passes on the full sample. Positive per-trade edge in every window, in both the offline mirror and the tester. The last 6 months are the weakest stretch (+0.09R per trade vs +0.31R before; G1 on the tip alone would fail). Next: demo forward test (ROADMAP ORB-P6-T01) with the preset frozen. That gives the clean out-of-sample evidence G2 can't produce from 17 months of history. Watch the tip: if the next 50 trades land below +0.05R per trade, the edge is compressing (framework §5.5).

---

## 6. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 2.5; EA refuses TargetR < 1 and skips any side with TP distance < SL distance; 0 violations in both Tester runs |
| 2 | Designed RR ≥ 1 | 2.5 |
| 3 | WR clears BWR | 44.7–52.1 % vs BWR 37.6–40.7 % |
| 4 | Not WR theatre (token target) | Target 2.5R; realised R 1.5–1.6 |
| 5 | Not a lottery RR | WR ≈ 49 %, 15 % of trades reach TP |
| 6 | Edge not produced by the cycle | Cycle halt/flatten/ratchet never engaged at 1 % risk |
| 7 | Filters protect, don't starve | ~7–8 trades / month (filters skip ~60 % of days) |
| 8 | Regime filter declared | Range 10–40 % of daily ATR + H1 vol percentile ≥ 33 |

---

## 7. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (v1.04). Expect 0 errors, 0 warnings.
2. Open a **DE30 M5** chart on a **hedging** account (YWO demo is hedging).
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-DE40-6M-FRA_chart.set`.
4. Journal checks: `Clock ... server offset now +0h` · `Init OK DE30 | magics LON=26110301 ... TP=2.5R | volpct>=33.0`. A `WARNING built and defaulted for EURUSD` line is expected and harmless. On a live/demo account, `WARNING server offset mismatch` means the broker is not UTC+0; change `InpServerFixedOffsetH`.
5. Daily at 10:15 Frankfurt: `RANGE LON ...` plus two `PLACE` lines, or `SKIP LON ... (range/ATR outside band)` / `volpct=.. (H1 vol below regime floor)`.

**Tester:** `MQL5\Experts\CycleORB\tester\run_v104_DE40_FRA_2026MayOct.ini` / `run_v104_DE40_FRA_2025Jun_2026Oct.ini` (terminal must be closed; `terminal64.exe /config:<ini>`). Score: `py -3.12 research/assets/DE40/_score_cycleorb_tester.py`.

---

## 8. Limitations and non-claims

- Small sample: 47 tip trades, 120 over 17 months (broker depth starts 2025-06-05). Each month is 5–10 trades, so monthly numbers are noisy.
- The tip is the weakest window. Selection used both windows, so neither is a clean out-of-sample test.
- No news calendar: ECB days and the 10:00 EZ data slot are not separated.
- `InpCommissionPoints=0` assumes the spread-only YWO account. On a commission account set the real round-turn commission in points (1 index pt = 100 points).
- Holidays: the EA trades whenever the broker quotes. Xetra-closed days with thin CFD quotes usually fail the range/ATR or vol filter, but this is not guaranteed.
