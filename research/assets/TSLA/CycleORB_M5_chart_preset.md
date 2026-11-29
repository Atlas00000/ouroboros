# CycleORB M5 TSLA ~6M — Chart Preset (New York post-open ORB, regime-filtered)

**Status:** RESEARCH · positive expectancy, WR above breakeven and TP ≥ SL in every window (offline mirror) · **fragile** (EF < M) · **not production-worthy: G0, G1, G2 fail** · **broker-session dependent** (see §4)  
**EA:** CycleORB **v1.06** — `MQL5/Experts/CycleORB/CycleORB.mq5` (compiles 0 errors / 0 warnings)  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-TSLA-6M-NY_chart.set` · magic **26110702** (New York setup; London/Tokyo off)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-TSLA-6M-NY.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) (ungated sweep) · [`cycleorb_m5_6m_review_gated.json`](./cycleorb_m5_6m_review_gated.json) (gated sweep) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) (candidate deep-dive) · [`cycleorb_walkforward.json`](./cycleorb_walkforward.json) (G2) — script `_cycleorb_tsla_m5_6m_review.py`

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day, time exit |
| Symbol / chart | TSLA (YWO ticker **`Tesla`**, `Shares\US`) · **M5** (logic is time-based; range built from M1) · 1 lot = 1 share, min 1 share, spread ≈ 0.30 USD, no commission |
| Window reviewed | **2026-05-01 → 2026-10-31** (tip) · back-check 2024-02-15 → 2026-04-30 |
| Range | **09:45–10:00 New York** (15 min, after the opening-auction whipsaw) |
| Entries / exit | Orders cancelled 11:30 NY · **flat 15:50 NY** (broker Friday session ends 15:55 NY in winter) |
| Stop / target | Opposite range edge · **TP = 2.5 × stop distance** |
| Regime filters | Range **10–40 % of previous daily ATR(14)** · spread **≤ 10 % of range** · H1 ATR(20) percentile over 500 H1 bars **≥ 33** (not the low-vol tercile) |
| Risk | **0.5 % of month-start balance per trade** (`InpMaxRiskPct=0.5`) |
| Clock | `InpServerTZ=1`, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0) |

---

## 1. What the review found

1. **The plain Tesla opening-range breakout loses money over the last 6 months.** Across 216 baseline geometries (09:30 / 09:45 / 10:00 open, 5–60 min ranges, three exits, opposite/mid stop, three buffers; no filters, 2R), even the best are −0.08 to −0.22R per trade on the tip. Only 701 / 186,624 variants (0.4 %) are positive after costs in both windows, close to chance level.
2. **One family is stable: the 09:45–10:00 range, opposite stop, normal-width days, H1 vol not low.** In that cell 100 % of buffer × target variants are positive in both windows. The 5-min range and 14:00 exit neighbours stay positive. The other recurring family (09:30 + 15 min, 25–80 % band, vol ≥ 50) is a narrow island and was discarded.
3. **The 09:30 opening auction is noise.** Ranges starting 09:30 are negative on the tip in nearly every cell. Starting 15 minutes later removes most of the whipsaw.
4. **The edge depends on orders arming at 10:00 New York.** YWO's US-share trade session (found on NVDA) is 14:30–21:00 UTC all year. During US DST that blocks orders until 10:30 New York, and v1.05+ then waits. Under that "gated" session the full sweep has **0 / 186,624** variants positive in both windows. The candidate drops to −0.37R per trade on the tip. None of the ranges ending at or after 10:30 (immune to the gate) is positive in both windows.
5. **Spread matters.** Cost per trade is 0.08–0.18R (spread ≈ 0.30 USD vs a 4–5 USD stop). The 10 % cost cap is binding: a 9 % cap is better and an 11 % cap worse.

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 2.5 × SL distance; EA refuses InpTargetR < 1 and skips any side whose normalised TP < SL
RR (designed)      = 2.5
R (realised)       ≈ 1.5   (43 % of trades close at the 15:50 time exit, 14 % reach TP)
BWR = 1 / (1 + R)  ≈ 39 %
WR (functional)    ≈ 47 % (all) · 56 % (tip)   → BM ≈ +8 pp
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 09:45–10:00 NY | Only start time with a stable cell. 09:30 starts catch the auction. 10:00 starts are negative |
| Stop | Opposite edge | Mid stop is worse in the median cell of the sweep (−0.16R vs −0.07R) |
| Target | 2.5R | Inside a flat plateau: 1.5R–4R all positive (+0.056 to +0.083R), 2.25–2.75R best. Not a tuned peak |
| Range/ATR band | 10–40 % | Drops dead opens and opens that already used most of the day's range |
| Cost cap | 10 % | Drops days where the spread is a big share of the range (narrow, choppy opens) |
| Vol filter | H1 ATR(20) percentile ≥ 33 | Framework §4.5 tercile line ("not low-vol"), not fitted. ±10 % both stay positive |
| Trend side (`InpTrendSideOnly`) | Off | Tested as the "aligned" regime: weaker than the vol filter (67 % vs 100 % of cells positive) |
| Monthly cycle | Defaults (soft 30 %, hard 38 %, ratchet 20 %) | At 0.5 % per trade they never engage. Results come from per-trade edge, not cycle truncation |

**Declared regime-filtered (framework §4.5 / G3):** the EA only trades days where recent H1 volatility is at least mid-tercile and the 15-minute range is a normal fraction of the daily ATR. Both filters are relative, so they adapt as Tesla's volatility changes.

---

## 3. Offline evidence (M1 mirror of the EA, framework §4.1 default costs as Leak)

Data: YWO MT5 `Tesla` M1 (bid + per-bar spread), 2024-01-02 → 2026-11-02. Bars before 2025-06-18 are stamped UTC+3 by the broker and were shifted to UTC. Conservative M1 resolution (SL wins ambiguous bars). Costs: entry + exit spread + 0.5 × spread slippage per market leg. Orders arm at range end (ungated).

| Window | n | WR | R | BWR | BM | Leak | EF | M | Net R / trade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tip 2026-05 → 10 | 39 | 56.4 % | 1.32 | 43.1 % | +13.3 pp | 7.9 pp | +5.3 pp | 14.9 pp | **+0.064** |
| Back 2024-02 → 2026-04 | 219 | 45.7 % | 1.59 | 38.6 % | +7.1 pp | 3.2 pp | +4.0 pp | 6.6 pp | **+0.083** |
| All 2024-02 → 2026-10 | 258 | 47.3 % | 1.54 | 39.4 % | +7.9 pp | 3.9 pp | **+4.1 pp** | 6.1 pp | **+0.080** |

Tip months (net R): May −6.9 · Jun +3.8 · Jul +5.7 · Aug −1.2 · Sep +1.9 · Oct −0.7 (3/6 positive, +2.5R total ≈ +1.2 % at 0.5 %). About 8 trades per month.

- **Perturbation (G5):** range length, buffer %, buffer spread multiple, band low/high, cost cap, target, vol floor, each ±10 % → **16/16 positive in both windows** (32/32 checks). Weakest: band high +10 % on the tip (+0.033R).
- **Cost stress:** EF +2.2 pp at ×1.5, +0.2 pp at ×2.0. Little cost headroom.
- **Regime cells (vol tercile × H1 ER50, n ≥ 30):** high/ranging BM +7.0 pp, high/trending +6.5 pp, mid/ranging +5.4 pp → **BM_worst +5.4 pp**, concentration 27 % (≤ 70 %). Low-vol days are filtered out by design.
- **Kelly:** continuous ≈ 4.8 %. Pessimistic edge (WR shrunk by M to 41.2 %) ≈ 3 % → quarter–half Kelly ≈ 0.75–1.5 %. The framework halves `f` near the frontier (§5.5), so **0.5 %**.
- **MC-2 block bootstrap (5,000 paths, 32 months):**

| f | Median G / month | P95 MaxDD | P(ruin −50 %) |
| ---: | ---: | ---: | ---: |
| **0.5 %** | **+0.32 %** | **12.6 %** | **0 %** |
| 1 % | +0.61 % | 24.0 % | 0 % |
| 1.5 % | +0.86 % | 34.2 % | 0 % |
| 2 % | +1.08 % | 43.4 % | 0.4 % |

- **Winter vs summer (ungated):** EST months n = 85, +0.19R per trade, but almost all from the 2024–25 winter (+22R). The 2023–24 (−3.7R) and 2025–26 (−2.2R) winters are slightly negative. EDT months n = 173, +0.025R.

---

## 4. Broker session — the deciding risk

| Session behaviour | Orders arm at | Tip (n, WR, net R) | Back (n, WR, net R) |
| --- | --- | --- | --- |
| **Ungated** — trade session follows US DST, like the quotes | 10:00 NY all year | 39 · 56 % · **+0.064** | 219 · 46 % · **+0.083** |
| **Gated** — 14:30–21:00 UTC all year (YWO's NVDA spec) | 10:30 NY in summer, 10:00 NY in winter | 18 · 44 % · **−0.369** | 143 · 48 % · +0.135 |

Tesla's session table could not be read offline (the MT5 Python API does not expose it, and there are no Tesla tester or trading logs). The terminal runs live BMRG experts, so it was not closed for a command-line Strategy Tester run.

- **Until 2027-03-08 (US standard time) both behaviours are identical:** 14:30 UTC = 09:30 New York, so orders arm at 10:00. The preset runs as reviewed.
- **From the first US-DST week (March 2027): read the Journal at 10:00 New York.** `WAIT NY: trade session closed ...` means the session is gated. **Disable the preset for the summer** (gated has no edge). If `WAIT` never appears, the ungated rows apply.
- The Strategy Tester applies the broker's current session table to all history. Running the tester `.ini` files (§7) shows which case applies: `WAIT NY` lines in the tester journal in May–October mean gated.

---

## 5. Framework verdict (v1.0 gates)

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR > BWR in every window (BM +13.3 pp tip, +7.1 pp back) · E_N > 0 · RR 2.5 ≥ 1 | **Pass** |
| G0 admissibility | n = 258 < 385 (Provisional tier) | **Fail** |
| G1 production gate | EF 4.1 pp ≤ M 6.1 pp → Fragile | **Fail** |
| G2 walk-forward | Anchored, 4 × 6-month OOS folds, parameters re-picked on IS with the frozen objective. OOS E_N > 0 in 0/4 folds · pooled WFE −0.05 · pooled OOS EF −7.4 pp · overfitting leak 19.8 pp. The preset's own folds: 2/4 positive, pooled +0.11R | **Fail** |
| G3 regime | BM_worst +5.4 pp > 0 · concentration 27 % · declared regime-filtered | **Pass** |
| G4 Monte Carlo | f = 0.5 %: P95 MaxDD 12.6 % ≤ 25 %, P(ruin) 0 % | **Pass at 0.5 %** |
| G5 perturbation / cost | 16/16 perturbations positive in both windows · EF > 0 at cost ×1.5 | **Pass** |

**Why G2 fails.** On each fold's in-sample data, "max E_N subject to EF > M" picks sharp cells (09:30 + 5 / 30 min, mid stop, 2.5–3R). Those collapse out of sample (IS +0.40R → OOS −0.23R per trade). The preset comes from the centre of a stable plateau instead. It was chosen with all the data in view, so its per-fold result is not a clean out-of-sample test.

**Verdict: NOT PRODUCTION-WORTHY (G0, G1, G2).** Expectancy, win rate and geometry are positive in every window, TP ≥ SL is enforced, and the stable region passes perturbation, regime and Monte Carlo checks at 0.5 %. But the edge is small (+0.08R per trade, ~+0.3 % per month at 0.5 %), statistically fragile, and depends on the broker's session table. Next: demo forward test (ROADMAP ORB-P6-T01) with the preset frozen through the winter, when the session question doesn't arise. Re-score at 100 trades. If the next 30 trades average below +0.03R, the edge is compressing (framework §5.5).

---

## 6. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 2.5; EA refuses TargetR < 1 and skips any side with TP distance < SL distance |
| 2 | Designed RR ≥ 1 | 2.5 |
| 3 | WR clears BWR | 45.7–56.4 % vs BWR 38.6–43.1 % |
| 4 | Not WR theatre (token target) | Target 2.5R; realised R 1.3–1.6 |
| 5 | Not a lottery RR | WR ≈ 47 %, 14 % of trades reach TP |
| 6 | Edge not produced by the cycle | Cycle halt/flatten/ratchet never engage at 0.5 % risk |
| 7 | Filters protect, don't starve | ~8 trades / month (~60 % of days filtered out or unfilled) |
| 8 | Regime filter declared | Range 10–40 % of daily ATR + spread ≤ 10 % of range + H1 vol percentile ≥ 33 |

---

## 7. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (v1.06). Expect 0 errors, 0 warnings.
2. Open a **Tesla M5** chart on a **hedging** account (YWO demo is hedging).
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-TSLA-6M-NY_chart.set`.
4. Journal checks: `Clock ... server offset now +0h` · `Init OK Tesla` with NY magic 26110702, `TP=2.5R`, `volpct>=33.0`. A `WARNING built and defaulted for EURUSD` line is expected and harmless.
5. Daily at 10:00 New York: `RANGE NY ...` plus two `PLACE` lines, or `SKIP NY ... (range/ATR outside band)` / `(cost too high vs range)` / `volpct=.. (H1 vol below regime floor)`. During US DST, a `WAIT NY` line means the session is gated (§4).

**Tester:** `MQL5\Experts\CycleORB\tester\run_v106_TSLA_NY_2026MayOct.ini` / `run_v106_TSLA_NY_2025Jun_2026Oct.ini` (terminal must be closed; `terminal64.exe /config:<ini>`). Valid from 2025-06-18 only: earlier broker history is stamped UTC+3. Not yet run (§4).

---

## 8. Limitations and non-claims

- Offline mirror only; no Strategy Tester confirmation yet. The DE40 / NVDA mirrors matched their tester runs within ~0.02R per trade.
- Small sample: 39 tip trades, 258 over 33 months. Monthly numbers are noisy (5–10 trades a month).
- Selection used both windows, so neither is a clean out-of-sample test, and G2 shows parameter re-selection overfits.
- Earnings days and US data releases are not separated (no news calendar in the tester).
- Holidays / half-days: US half-days close at 13:00 New York, before the 15:50 exit. Positions open then are closed at the next session's first tick.
- `InpCommissionPoints=0` assumes the spread-only YWO account. On a commission account set the round-turn commission in points (1 USD = 100 points).
