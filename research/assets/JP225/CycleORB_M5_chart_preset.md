# CycleORB M5 JP225 ~6M — Chart Preset (Tokyo first-hour ORB, regime-filtered)

**Status:** RESEARCH · positive expectancy, WR above breakeven and TP ≥ SL in every window · robust on the 17-month tester run and the 32-month offline sample, **fragile on the 6-month tip alone** (n = 48) · **not production-worthy: G0 sample size and G2 walk-forward fail** (see §5)  
**EA:** CycleORB **v1.06** — `MQL5/Experts/CycleORB/CycleORB.mq5` (v1.06 required: Tokyo setup `InpTky*`)  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-JP225-6M-TKY_chart.set` · magic **26110503** (Tokyo setup; London and NY off)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-JP225-6M-TKY.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) (sweep) · [`_cycleorb_focus.csv`](./_cycleorb_focus.csv) (Tokyo neighbourhood) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) (candidate deep-dive) · [`cycleorb_walkforward.json`](./cycleorb_walkforward.json) (G2) · [`cycleorb_tester_score.json`](./cycleorb_tester_score.json) (Strategy Tester, incl. G1) — scripts `_cycleorb_jp225_m5_6m_review.py`, `_score_cycleorb_tester.py`

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day, time exit |
| Symbol / chart | JP225 (YWO ticker **`JPN225`**, Nikkei 225 CFD, JPY) · **M5** (logic is time-based; range built from M1) |
| Window reviewed | **2026-05-01 → 2026-10-31** (tip) · back-check 2024-03-01 → 2026-04-30 (M1 depth starts 2024-01) |
| Setup | **Tokyo setup** (new in v1.06). Tokyo clock = UTC+9 all year, so 09:00 JST = 00:00 UTC on the YWO server |
| Range | **09:00–10:00 JST** (TSE first hour) |
| Entries / exit | Orders cancelled **11:30 JST** (TSE lunch) · **flat at 15:25 JST** (TSE close 15:30) |
| Stop / target | Opposite range edge · **TP = 1.75 × stop distance** |
| Regime filters | Range **25–60 % of previous daily ATR(14)** **and** H1 ATR(20) percentile over 500 H1 bars **≥ 33** (not the low-vol tercile) |
| Risk | **1 % of month-start balance per trade** (`InpMaxRiskPct=1`) |
| Clock | `InpServerTZ=1`, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0) |
| Lots | 1 lot = 1 JPY per index point; broker max **100 lots per order** (`InpMaxLot=100`). At 1 % risk the cap binds above ~30k USD cycle capital (risk is then under-, never over-sized) |

---

## 1. What the review found

1. **Only the Tokyo cash open has an edge.** 102 geometries × 10 range/ATR bands × 9 regime filters × 7 targets = 64,260 variants. 2,234 have EF > 0 in both the tip and the back-check, and **all 2,234 are Tokyo**. No London (07:00 / 08:00) or New York (08:00 / 09:30) variant is positive in both windows, and every unfiltered London/NY baseline is negative in both. Outside Tokyo hours the spread is also wider (14 vs 10 JPY).
2. **Range length matters most.** 15- and 30-min Tokyo ranges are negative (opening-auction noise). The full first hour (09:00–10:00) is the stable cell. 45 min is close; 75 min falls apart (entries come too late).
3. **The unfiltered breakout is about break-even.** The edge lives on days with a wide first hour (≥ 25 % of daily ATR) and H1 volatility that is not in its low tercile. Without the band, the share of the Tokyo family that is positive in both windows drops from 59 % to 39 %.
4. **Opposite-edge stop over mid stop** for the WR / return mix. A mid stop pays more per trade in the back-check (+0.28R) but fell to 43 % WR and four losing months in Jul–Oct 2026. The opposite edge keeps a 50–60 % WR and stayed positive in the tip.
5. **The afternoon session (12:30 JST) and a 16:55 JST exit** are both worse than the morning range with a 15:25 flat.

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 1.75 × SL distance; EA refuses InpTargetR < 1 and skips any side whose normalised TP < SL
RR (designed)      = 1.75
R (realised)       ≈ 1.3–1.7   (the 15:25 time exit closes ~70 % of trades before TP or SL, mostly in profit)
BWR = 1 / (1 + R)  ≈ 37–44 %
WR (functional)    ≈ 50–60 %   → BM ≈ +13 to +15 pp
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 09:00–10:00 JST | Most stable cell. 54 and 66 min (±10 %) stay positive in both windows |
| Stop | Opposite edge | WR ~57 % vs ~47 % for mid at similar total R. Matches the "functional win rate" goal and survived the Jul–Oct 2026 stretch |
| Target | 1.75R | Flat plateau: 1.5R–4R all give +0.09 to +0.12R per trade because the time exit does most of the work. 1.75R keeps TP reachable (11 % of trades) without shrinking R |
| Range/ATR band | 25–60 % | Drops thin opens (< 25 %) that chop through both sides and opens that already used up the day's range (> 60 %) |
| Vol filter | H1 ATR(20) percentile ≥ 33 | The framework's own §4.5 tercile line ("not low-vol"), not fitted. ±10 % (29.7 / 36.3) both stay positive |
| Monthly cycle | Defaults (soft 30 %, hard 38 %, ratchet 20 %) | At 1 % per trade they never engage (best month +5.5 %). The results come from per-trade edge, not cycle truncation |

**Declared regime-filtered (framework §4.5 / G3):** the EA only trades days where the Tokyo first hour is a normal-to-wide fraction of the daily ATR and recent H1 volatility is at least mid-tercile. Both filters are relative, so they adapt as Nikkei volatility changes (the index went 38k → 69k in this sample).

---

## 3. Offline evidence (M1 mirror of the EA, framework §4.1 default costs as Leak)

Data: YWO MT5 `JPN225` M1 (bid + per-bar spread), 2024-03-01 → 2026-10-31. Conservative M1 resolution (SL wins ambiguous bars). Costs: entry + exit spread + 0.5 × spread slippage per market leg.

| Window | n | WR | R | BWR | BM | Leak | EF | M | Net R / trade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tip 2026-05 → 10 | 46 | 50.0 % | 1.78 | 36.0 % | +14.0 pp | 1.7 pp | +12.3 pp | 13.9 pp | **+0.136** |
| Back 2024-03 → 2026-04 | 136 | 59.6 % | 1.13 | 47.0 % | +12.6 pp | 3.4 pp | +9.2 pp | 8.1 pp | **+0.118** |
| All 32 months | 182 | 57.1 % | 1.26 | 44.2 % | +13.0 pp | 2.9 pp | **+10.1 pp** | 7.1 pp | **+0.122** |

- **Perturbation (G5):** range 54 / 66 min, buffer ±10 %, band low/high ±10 %, target ±10 %, vol floor ±10 % → **12/12 positive in both windows** (24/24 checks). Weakest: 66-min range on the back-check (+0.017R).
- **Cost stress:** EF +8.7 pp at ×1.5, +7.3 pp at ×2.0 (stops are ~550–700 JPY against a 10 JPY spread).
- **Regime cells (vol tercile × H1 ER50, n ≥ 30):** high/ranging BM +9.4 pp, mid/ranging BM +16.5 pp → **BM_worst +9.4 pp**, concentration 42 % (≤ 70 %). Trending cells are too small to score (n = 13 each), but both are positive.
- **Loss streak:** observed 7 vs expected 6.1 → under the 1.5× `DEPENDENCE` threshold.
- **Kelly:** continuous ≈ 16 %. Pessimistic edge (WR shrunk by M to 50 %, R 1.26) ≈ 10 % → quarter Kelly ≈ 2.6 %. **1 % is below quarter Kelly** (conservative).
- **MC-2 block bootstrap (5,000 paths, offline event vector):**

| f | Median G / month | P95 MaxDD | P(ruin −50 %) |
| ---: | ---: | ---: | ---: |
| **1 %** | **+0.7 %** | **11.4 %** | **0 %** |
| 1.5 % | +1.0 % | 16.7 % | 0 % |
| 2 % | +1.4 % | 21.8 % | 0 % |

---

## 4. Strategy Tester verification (YWO-Trade, `JPN225` M5, every tick based on real ticks, deposit 10,000 USD, 1 % per trade)

Real ticks start 2025-06-04, so the longest tester window is 2025-06 → 2026-10.

| Run | Trades | WR | R | BWR | BM | Net R / trade | EF vs M | Final | Max equity DD | PF | Months + |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| **Tip 2026-05-01 → 10-31** | 48 | **50.0 %** | **1.72** | 36.7 % | **+13.3 pp** | **+0.161** | 12.7 < 13.6 → Fragile | **10,862 (+8.6 %)** | **3.1 %** | 1.70 | 4/6 |
| **Full 2025-06-01 → 2026-10-31** | 106 | **54.7 %** | **1.47** | 40.4 % | **+14.3 pp** | **+0.172** | **13.5 > 9.3 → Robust** | **12,221 (+22.2 %)** | **4.2 %** | 1.76 | 13/17 |

Tip months (% of month-start balance): May +3.3 · Jun +3.7 · Jul +1.4 · Aug −1.1 · Sep −0.5 · Oct +1.7.  
Full-run exits: time 77 · SL 17 · TP 12. **TP < SL emitted: 0 / all orders.** No margin rejections or failed orders. Mean stop-fill slippage ≈ 3 JPY. Median stop distance ≈ 565 JPY. Lots 13–100 (100 = broker cap, reached on the narrowest qualifying ranges).  
Back-check only (2025-06 → 2026-04, tester): 58 trades, WR 58.6 %, R 1.29, +0.18R per trade.  
Days skipped by the regime filters (full run): range/ATR band 141 · H1 vol floor 78.

"Net R / trade" includes the real-tick spread plus the framework slippage prior (0.5 × spread per market leg). The prior costs ~0.01–0.02R per trade.

![Full-run balance](C:/Users/emili/AppData/Roaming/MetaQuotes/Terminal/D0E8209F77C8CF37AD8BF550E51FF075/reports/CycleORB_v106_JP225_TKY_2025Jun_2026Oct.png)

---

## 5. Framework verdict (v1.0 gates)

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR > BWR in every window (BM +13.3 pp tip, +14.3 pp 17-month tester, +13.0 pp 32-month offline) · E_N > 0 · RR 1.75 ≥ 1 | **Pass** |
| G0 admissibility | n = 106 (tester) / 182 (offline) < 385 | **Fail** (Provisional tier) |
| G1 production gate | Tester, 17 months: EF 13.5 pp > M 9.3 pp · one-sided binomial WR 54.7 % > BWR + Leak 41.3 %, p = 0.004 · bootstrap R lower bound 1.12 → BWR 47.2 % < WR − Leak 53.9 % | **Pass** (tip alone: EF 12.7 < M 13.6, fragile at n = 48) |
| G2 walk-forward | Anchored, 4 × 6-month OOS folds (2024-11 → 2026-10), parameters re-picked on IS with the frozen objective. OOS E_N > 0 in **4/4 folds** · pooled WFE 0.29 (< 0.5) · pooled OOS EF +1.9 pp · overfitting leak 13.4 pp | **Fail** (WFE) |
| G3 regime | BM_worst +9.4 pp > 0 · concentration 42 % · declared regime-filtered | **Pass** |
| G4 Monte Carlo | f = 1 %: P95 MaxDD 5.5 % (tester) / 11.4 % (offline) ≤ 25 %, P(ruin) 0 % | **Pass at 1 %** |
| G5 perturbation / cost | 12/12 perturbations positive in both windows · EF > 0 at cost ×1.5 and ×2.0 | **Pass** |

**Why G2 fails.** G2 tests the selection *procedure*, not this preset. On each fold's in-sample data, "max E_N subject to EF > M" picks the sharpest cell (mid stop, 2.5–3R, 45-min range). Those picks keep a positive OOS E_N but shrink from +0.57 to +0.17 (WFE 0.29). The preset's own per-fold results are positive in 3/4 folds (pooled OOS n = 145, WR 55.9 %, EF +8.3 pp > M 8.0 pp). Its weak fold is 2024-11 → 2025-04 (−0.15R per trade). That is not a clean OOS, because the preset was chosen with all 32 months in view. Read it as "a stable region exists; picking the in-sample peak overfits".

**Verdict: NOT PRODUCTION-WORTHY (G0, G2).** Every other gate passes on the full sample. Per-trade edge is positive in every window, in both the offline mirror and the tester. Unlike DE40, the last 6 months are not the weakest stretch (+0.16R per trade tester tip vs +0.18R before). Next: demo forward test (ROADMAP ORB-P6-T01) with the preset frozen, to collect the clean out-of-sample events G0/G2 need. Watch for compression (framework §5.5): if the next 50 trades land below +0.05R per trade, investigate regime first (§9.3).

---

## 6. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 1.75; EA refuses TargetR < 1 and skips any side with TP distance < SL distance; 0 violations in both tester runs |
| 2 | Designed RR ≥ 1 | 1.75 |
| 3 | WR clears BWR | 50.0–59.6 % vs BWR 36.0–47.0 % |
| 4 | Not WR theatre (token target) | Target 1.75R; realised R 1.3–1.7 (winners average 0.8R, losers 0.5R, because time exits cut most losers before the stop) |
| 5 | Not a lottery RR | WR ≈ 55 %, 11 % of trades reach TP |
| 6 | Edge not produced by the cycle | Cycle halt/flatten/ratchet never engaged at 1 % risk |
| 7 | Filters protect, don't starve | ~6–8 trades / month (filters skip ~60 % of days) |
| 8 | Regime filter declared | Range 25–60 % of daily ATR + H1 vol percentile ≥ 33 |

---

## 7. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (**v1.06**). Expect 0 errors, 0 warnings.
2. Open a **JPN225 M5** chart on a **hedging** account (YWO demo is hedging).
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-JP225-6M-TKY_chart.set`.
4. Journal checks: `Clock ... server offset now +0h` · `Init OK JPN225 | magics LON=26110501 NY=26110502 TKY=26110503 ... TP=1.75R | volpct>=33.0`. A `WARNING built and defaulted for EURUSD` line is expected and harmless. On a live/demo account, `WARNING server offset mismatch` means the broker is not UTC+0; change `InpServerFixedOffsetH`.
5. Daily at 10:00 JST (01:00 UTC): `RANGE TKY ...` plus two `PLACE` lines, or `SKIP TKY ... (range/ATR outside band)` / `volpct=.. (H1 vol below regime floor)`. Unfilled orders are deleted at 11:30 JST; open positions close at 15:25 JST (06:25 UTC).

**Tester:** `MQL5\Experts\CycleORB\tester\run_v106_JP225_TKY_2026MayOct.ini` / `run_v106_JP225_TKY_2025Jun_2026Oct.ini` (terminal must be closed; `terminal64.exe /config:<ini>`). Score: `py -3.12 research/assets/JP225/_score_cycleorb_tester.py`. Offline: `py -3.12 research/assets/JP225/_cycleorb_jp225_m5_6m_review.py [sweep|focus|detail|wf]` (M1 cached in `%TEMP%`; add `--refresh` to reload from MT5).

---

## 8. Limitations and non-claims

- Small sample: 48 tip trades, 106 over 17 tester months, 182 over 32 offline months. Each month is 5–9 trades, so monthly numbers are noisy.
- Selection used both windows, so neither is a clean out-of-sample test.
- No news calendar: BoJ days and Japanese data at 08:50 JST (before the range) are not separated.
- Japanese holidays: the EA trades whenever the broker quotes. TSE-closed days with thin CFD quotes usually fail the range/ATR band, but this is not guaranteed.
- Lot cap: 100 lots per order on YWO. Above ~30k USD cycle capital at 1 % risk, wide-range days are under-risked. Use `InpCycleCapital` / `InpMaxRiskPct` so `risk / (0.0063 USD × stop JPY)` stays ≤ 100.
- `InpCommissionPoints=0` assumes the spread-only YWO account. On a commission account set the real round-turn commission in points (1 JPY = 100 points).
- The 15:25 JST flat is before the TSE close auction; the CFD keeps quoting afterwards. Holding later (16:55 JST) was tested and is worse.
