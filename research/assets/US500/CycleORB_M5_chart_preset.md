# CycleORB M5 US500 ~6M — Chart Preset (New York 10:00–11:00 ORB, trend-side regime filter)

**Status:** RESEARCH / forward-test candidate · positive expectancy, WR above breakeven and TP ≥ SL in every window (offline mirror) · full sample in the **Robust** zone (EF > M) · **not production-worthy: G0, G2, G4 (MC-3) fail**  
**EA:** CycleORB **v1.06** — `MQL5/Experts/CycleORB/CycleORB.mq5` (unchanged, no code edits needed)  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-US500-6M-NY_chart.set` · magic **26110902** (New York setup; London/Tokyo off)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-US500-6M-NY.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) (sweep) · [`_cycleorb_focus.csv`](./_cycleorb_focus.csv) (entry-end × exit focus) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) (candidate deep-dive) · [`cycleorb_walkforward.json`](./cycleorb_walkforward.json) (G2) — script `_cycleorb_us500_m5_6m_review.py`

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day, time exit |
| Symbol / chart | US500 (YWO ticker **`SPX500`**, `Indices`) · **M5** (logic is time-based; range built from M1) · 1 lot = 1 USD per index point, min 0.1, max 100 lots · spread 0.74 before 10:00 NY, 0.54 after · no commission |
| Window reviewed | **2026-05-01 → 2026-10-31** (tip) · back-check 2025-07-01 → 2026-04-30 · long check 2023-02-01 → 2025-06-17 |
| Range | **10:00–11:00 New York** (first full hour after the 09:30 open) |
| Entries / exit | Orders cancelled **12:00 NY** · **flat 15:00 NY** |
| Stop / target | Opposite range edge · **TP = 2.0 × stop distance** |
| Regime filters | **Trade only the side of the previous D1 close vs D1 SMA(20)** (`InpTrendSideOnly`) · range **10–40 % of previous daily ATR(14)** · spread ≤ 15 % of range |
| Risk | **1 % of month-start balance per trade** (`InpMaxRiskPct=1.0`) |
| Clock | `InpServerTZ=1`, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0) |

---

## 1. What the review found

1. **The plain US500 opening-range breakout loses money after costs.** Across 448 geometries × 72 filter sets × 6 targets (193,536 variants), the median is −0.08 to −0.10R per trade in every window. Only 221 variants (0.1 %) are positive in all three windows, about what chance would produce.
2. **The 09:30 open is noise; the 10:00–11:00 hour is not.** Ranges starting 09:30 are negative in nearly every cell. Ranges starting 10:00 are the only start with a consistent positive region. The London-open setup (08:00 London) is negative on the tip and was left off.
3. **The edge only exists in the direction of the daily trend.** Without `InpTrendSideOnly`, every 10:00 + 60 min variant in the focus grid is negative in at least one window. With it, the whole block (entries until 11:30–12:00, exits 13:30–15:55, 1.5–3R) is positive in all three windows. Shorts in a down-regime carry more per trade (+0.37R) than longs in an up-regime (+0.11R).
4. **The H1 volatility floor (`InpMinVolPct`) hurts this family** and is off. The range-width band (10–40 % of daily ATR) is the second regime filter: it drops dead hours and hours that already used most of the day's range.
5. **Spread is affordable here.** Cost is 0.07–0.10R per trade (0.54–0.74 spread vs a 17–22 point stop). The 15 % cost cap never binds: ±10 % changes nothing.

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 2.0 × SL distance; EA refuses InpTargetR < 1 and skips any side whose normalised TP < SL
RR (designed)      = 2.0
R (realised)       ≈ 1.36  (67 % of trades close at the 15:00 time exit, 10 % reach TP, 23 % stop out)
BWR = 1 / (1 + R)  ≈ 42.4 %
WR (functional)    ≈ 57.8 % (all) · 57.4 % (current feed) · 47.8 % (tip)   → BM ≈ +15 pp
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 10:00–11:00 NY | Only start time with a stable region. 09:30 starts catch the opening whipsaw |
| Stop | Opposite edge | Mid stop is worse in the median cell (−0.14R vs −0.07R in the long window) |
| Target | 2.0R | Inside a flat plateau: 1R–4R are all positive (+0.11 to +0.18R on the full sample). 2R keeps WR near 58 % |
| Entry end / exit | 12:00 / 15:00 | Centre of the positive block (11:30–12:00 × 13:30–15:55). 12:00 gives ~30 % more fills than 11:30 |
| Trend side | On (D1 SMA 20) | Turns a negative family positive in every window (see §1.3) |
| Range/ATR band | 10–40 % | ±10 % on either edge stays positive in all windows |
| Monthly cycle | Defaults (soft 30 %, hard 38 %, ratchet 20 %) | At 1 % per trade they never engage. Results come from per-trade edge, not cycle truncation |

**Declared regime-filtered (framework §4.5 / G3):** the EA only arms the side that agrees with the previous daily close vs its 20-day SMA, and only on days whose 10:00–11:00 range is a normal fraction of the daily ATR. Both filters are relative, so they adapt to the index's level and volatility.

---

## 3. Offline evidence (M1 mirror of the EA, framework §4.1 default costs as Leak)

Data: YWO MT5 `SPX500` M1 (bid + per-bar spread, checked against tick data), 2023-01-03 → 2026-11-03. Conservative M1 resolution (SL wins ambiguous bars). Costs: entry + exit spread + 0.5 × spread slippage per market leg.

**Broker history note.** On 2025-06-18 the broker switched feed and clock. Before it, bars are stamped UTC+2/+3 and the spread was 0.06–0.10. The long window re-stamps those bars to UTC (offset read from the daily 17:00 New York halt; verified: the largest one-minute moves land on 08:30, 09:30, 10:00 and 15:59 New York). It is also re-priced with today's spread per New York hour, so it is scored at current costs. It is a confirmation window, not tester-reproducible.

| Window | n | WR | R | BWR | BM | Leak | EF | M | Net R / trade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tip 2026-05 → 10 | 23 | 47.8 % | 1.94 | 34.0 % | +13.8 pp | 2.7 pp | +11.1 pp | 18.9 pp | **+0.186** |
| Back 2025-07 → 2026-04 | 45 | 62.2 % | 1.34 | 42.7 % | +19.5 pp | 3.0 pp | +16.5 pp | 13.6 pp | **+0.251** |
| Long 2023-02 → 2025-06 | 152 | 57.9 % | 1.30 | 43.5 % | +14.4 pp | 4.3 pp | +10.1 pp | 7.8 pp | **+0.127** |
| Current feed 2025-07 → 2026-10 | 68 | 57.4 % | 1.52 | 39.7 % | +17.6 pp | 2.9 pp | +14.7 pp | 11.4 pp | **+0.229** |
| **All 2023-02 → 2026-10** | **225** | **57.8 %** | **1.36** | **42.4 %** | **+15.4 pp** | **3.9 pp** | **+11.6 pp** | **6.5 pp** | **+0.161** |

Tip months (net R): May +0.9 · Jun +2.6 · Jul −0.1 · Aug −0.3 · Sep −1.5 · Oct +2.5 (3/6 positive, +4.3R ≈ +4.3 % at 1 %). About 4 trades per month (5 over the full sample). Positive months: 8/10 back, 17/29 long, 28/45 overall. Net R per trade by year: 2023 +0.20 · 2024 +0.02 · 2025 +0.27 · 2026 +0.14.

- **Perturbation (G5):** range length, buffer %, buffer spread multiple, band low/high, cost cap and target, each ±10 % → **16/16 positive in all three windows** (48/48 checks). Weakest: range length +10 % on the tip (+0.043R).
- **Cost stress:** EF +9.6 pp at ×1.5, +7.7 pp at ×2.0.
- **Statistics (G1):** one-sided binomial WR > BWR + Leak p = 0.0003. Bootstrap 95 % CI of R 1.15–1.61; at the lower bound BWR is 46.4 %, still below WR − Leak = 53.9 %.
- **Regime cells (H1 vol tercile × ER50, n ≥ 30):** low/ranging BM +15.7 pp, low/trending +12.7 pp, mid/ranging +8.6 pp → **BM_worst +8.6 pp**, concentration 39 % (≤ 70 %).
- **Tails / dependence:** loss skew +0.41, largest loss 1.5 % of gross profit (no `TAIL_RISK`). Worst losing streak 6 vs 6.3 expected (no `DEPENDENCE`).
- **Kelly:** continuous ≈ 17 %. Pessimistic edge (WR shrunk by M to 51.4 %) ≈ 15 % binary → quarter Kelly ≈ 4 %. The preset uses **1 %** because G0/G2/G4 fail (see §4).
- **Monte Carlo (5,000 paths, 20-trade blocks, 45 months):**

| f | MC-2 median G / month | MC-2 P95 MaxDD | MC-3 stress median terminal | MC-3 P95 MaxDD | P(ruin −50 %) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0.5 % | +0.39 % | 4.5 % | 0.96 × C₀ | 15.7 % | 0 % |
| **1 %** | **+0.77 %** | **8.8 %** | **0.91 × C₀** | **29.2 %** | **0 %** |
| 2 % | +1.49 % | 17.3 % | — | — | 0 % |

MC-3 = WR shrunk by M, wins × 0.9, costs × 1.5. On the current feed alone, MC-2 at 1 % gives +1.09 % per month with P95 MaxDD 5.3 %.

---

## 4. Framework verdict (v1.0 gates)

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR > BWR in every window (BM +13.8 to +19.5 pp) · E_N > 0 · RR 2.0 ≥ 1 · TP ≥ SL | **Pass** |
| G0 admissibility | n = 225 < 385 (Provisional tier); only 68 trades on the tester-valid feed | **Fail** |
| G1 production gate | EF 11.6 pp > M 6.5 pp (Robust) · binomial p = 0.0003 · bootstrap R lower bound keeps it positive. No W500 yet | **Pass on the numbers** (not eligible until G0) |
| G2 walk-forward | Anchored from 2023-02, 5 × 6-month OOS folds, parameters re-picked on IS with the frozen objective. OOS E_N > 0 in 4/5 folds · pooled OOS EF +2.4 pp · **WFE 0.39 < 0.5** · overfitting leak 9.1 pp. The preset's own folds: 5/5 positive, pooled OOS +0.20R | **Fail** (WFE) |
| G3 regime | BM_worst +8.6 pp > 0 · concentration 39 % · declared regime-filtered | **Pass** |
| G4 Monte Carlo | MC-2 at 1 %: P95 MaxDD 8.8 % ≤ 25 %, median G > 0, P(ruin) 0 %. MC-3: P(ruin) 0 % but median terminal 0.91 × C₀ < C₀ | **Fail** (MC-3) |
| G5 perturbation / cost | 16/16 perturbations positive in all windows · EF > 0 at cost × 1.5 | **Pass** |

**Why G2 fails.** On early folds, "max E_N subject to EF > M" picks sharp cells (09:45 + 5 min, 3R) that lose out of sample. From the 2025-11 fold on, the blind re-selection picks this preset's family itself (10:00 + 60, trend side, 10–40 % band). The preset comes from the centre of a plateau chosen with all data in view, so its 5/5 fold result is not a clean out-of-sample test.

**Why MC-3 fails.** About 0.16R per trade of edge is not enough to absorb all three stresses at once (≈ −0.11R from shrinking WR by 6.5 pp, −0.05R from 10 % smaller wins, −0.05R from 50 % higher costs). Any one stress alone leaves it positive.

**Verdict: NOT PRODUCTION-WORTHY (G0, G2, G4).** Expectancy, win rate and geometry are positive in every window, with TP ≥ SL enforced. Neither the target nor the filters are tuned to a narrow peak: the stable region passes perturbation, cost, regime and MC-2 checks. But the sample is small (4–5 trades a month) and the edge does not survive the combined pessimistic stress. Next: demo forward test (ROADMAP ORB-P6-T01) with the preset frozen, then re-score at 100 trades. If the next 30 trades average below +0.05R, the edge is compressing (framework §5.5): drop to 0.5 %.

---

## 5. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 2.0; EA refuses TargetR < 1 and skips any side with TP distance < SL distance |
| 2 | Designed RR ≥ 1 | 2.0 |
| 3 | WR clears BWR | 47.8–62.2 % vs BWR 34.0–43.5 % |
| 4 | Not WR theatre (token target) | Target 2R; realised R 1.3–1.9 |
| 5 | Not a lottery RR | WR ≈ 58 %, 10 % of trades reach TP, the rest resolve at stop or time exit |
| 6 | Edge not produced by the cycle | Cycle halt/flatten/ratchet never engage at 1 % risk |
| 7 | Filters protect, don't starve | ~4–5 trades / month (trend side arms one side only; band and fills drop the rest) |
| 8 | Regime filter declared | D1 trend side (SMA 20) + range 10–40 % of daily ATR + spread ≤ 15 % of range |

---

## 6. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (v1.06). Expect 0 errors, 0 warnings.
2. Open an **SPX500 M5** chart on a **hedging** account (YWO demo is hedging).
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-US500-6M-NY_chart.set`.
4. Journal checks: `Clock ... server offset now +0h` · `Init OK SPX500` with NY magic 26110902, `TP=2.00R`, `trendside=on(SMA20)`. A `WARNING built and defaulted for EURUSD` line is expected and harmless.
5. Daily at 11:00 New York: `RANGE NY ... trend=1` (or `-1`) plus **one** `PLACE` line (the trend side), or `SKIP NY ... (range/ATR outside band)` / `(D1 close on its SMA, no trend side)`.

**Tester:** `MQL5\Experts\CycleORB\tester\run_v106_US500_NY_2026MayOct.ini` / `run_v106_US500_NY_2025Jul_2026Oct.ini` (terminal must be closed; `terminal64.exe /config:<ini>`). Valid from 2025-06-18 only: earlier broker history is stamped UTC+2/+3 and uses a different spread. Not run yet: the terminal had live experts and a running tester agent during this review.

---

## 7. Limitations and non-claims

- Offline mirror only; no Strategy Tester confirmation yet. The DE40 / NVDA mirrors matched their tester runs within ~0.02R per trade.
- Small sample: 23 tip trades, 68 on the current feed, 225 in total. Monthly numbers are noisy (3–6 trades a month).
- 152 of the 225 trades come from the re-stamped, re-priced pre-2025-06 feed. Its prices are the same index, but its fills cannot be reproduced in the tester.
- The trend-side filter makes results depend on how often the index trends cleanly vs its 20-day SMA. In a choppy market around the SMA it will flip sides often; the per-side numbers (shorts +0.37R, longs +0.11R) come from 2023–2026 only.
- FOMC, CPI and NFP days are not separated (no news calendar in the tester). FOMC statements (14:00 NY) fall inside the holding window.
- US half-days close the cash market at 13:00 New York, before the 15:00 exit. The CFD keeps quoting, so the time exit still applies.
- `InpCommissionPoints=0` assumes the spread-only YWO account. On a commission account set the round-turn commission in points (1 USD per lot = 100 points).
