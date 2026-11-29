# CycleORB M5 EURUSD ~6M — Chart Preset (New York ORB, regime-filtered)

**Status:** RESEARCH · positive edge on the 6-month tip and the 24-month Tester run · **not production-worthy yet** (G0 sample size, G2 walk-forward open; see §5)  
**Not:** production sign-off · live claim  
**EA:** CycleORB **v1.03** — `MQL5/Experts/CycleORB/CycleORB.mq5` (v1.03 required: TP ≥ SL guard + range-window spread)  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-EURUSD-6M-NY_chart.set` · magics **26110201 / 26110202** (NY = 26110202)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-EURUSD-6M-NY.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) (offline, `server/scripts/cycleorb_eurusd_m5_6m_audit.py`) · [`cycleorb_tester_score.json`](./cycleorb_tester_score.json) (Tester, `_score_cycleorb_tester.py`)

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day |
| Symbol / chart | EURUSD · **M5** (logic is time-based; the range is built from M1 data) |
| Window reviewed | **2026-05-01 → 2026-10-31** (tip) · back-check 2024-11 → 2026-04 |
| Setup | **New York only.** London off |
| Range | 08:00–08:30 New York local (12:00–12:30 UTC summer, 13:00–13:30 UTC winter) |
| Entries / exit | Orders cancelled 11:30 NY · flat at 15:00 NY |
| Stop / target | Opposite range edge · **TP = 2.0 × stop distance** |
| Regime filter | Range must be **17.5–35 % of the previous daily ATR(14)** |
| Risk | **1 % of month-start balance per trade** (`InpMaxRiskPct=1`) |
| Clock | `InpServerTZ=1` fixed, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0) |

---

## 1. What the review found

1. **Every earlier CycleORB run traded the wrong hours.** The EA defaults to a GMT+2/+3 server. YWO-Trade is UTC+0 (bars match Ouroboros UTC bars, see `eurusd_profit_extractor_approach.md` §0.2), so the "08:00" ranges were really ~10:00–11:00 local time. The v1.01 FAIL reviews (`tester/REVIEW_*_v101.md`) tested a different strategy than designed. The preset fixes this with a fixed offset of 0; no code change was needed.
2. **The plain breakout has no edge on EURUSD.** On the correct clock, all 48 geometries (London/NY × start × length × exit × stop mode) lose after a 20-pt cost in the 18-month back-check. The last 6 months were kinder to breakouts, but that is a regime, not an edge.
3. **The edge lives in one regime: an active NY open.** When the 08:00–08:30 NY range is at least ~15 % of the daily ATR, the breakout is positive in both windows; below that it loses in both (−0.36R / −0.32R per trade for ranges < 15 % ATR). The range closes exactly at the 08:30 US data release, so a wide pre-release range plus the release move is what the setup trades.
4. **London has no stable region.** Signs flip between the tip and the back-check at every setting tested. London stays off (consistent with v1.01's London PF 0.71).
5. **v1.02 cost filter bug (fixed in v1.03).** The EA measured spread on the live tick at 08:30:00, the release spike (56–85 pt observed). On the 6-month tip that skipped 7 days, **6 of them 2R winners**, and inflated the entry buffer. v1.03 uses the average M1 spread over the range window for both the cost filter and the buffer.

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 2.0 × SL distance; EA refuses InpTargetR < 1 and skips any side whose normalised TP < SL
RR (designed)      = 2.0
R (realised)       ≈ 1.6–1.7   (time exits at 15:00 NY cut some winners short — RR − R gap ≈ 0.3)
BWR = 1 / (1 + R)  ≈ 37 %
Target WR          ≈ 45–50 %   → functional win rate, BM ≈ +8 to +11 pp
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 08:00 + 30 min NY | Ends at the 08:30 release. **Don't lengthen past 08:30**: a 33-min range (includes the release spike) flips the tip negative |
| Stop | Opposite edge | More stable than mid in both windows |
| Target | 2.0R | Centre of a positive plateau (1.5R and 2.5R also positive in both windows) |
| Range/ATR band | 17.5–35 % | Middle of the 15–20 % floor plateau; ±10 % on either bound stays positive |
| Extra regime filters | **None** | H1 trend (ER50 ≥ 0.3), D1 ATR rank, D1 trend alignment, NR4/inside day all flip sign between windows at this floor — adding them would fit noise |
| Cost cap | 10 % (unchanged) | Never binds with v1.03 (range ≥ ~80 pt vs ~6 pt spread) |
| Monthly cycle | Defaults (soft 30 %, hard 38 %, ratchet 20 %) | At 1 % per trade they do not engage (best month +6.5 %) — results are per-trade edge, not cycle truncation |

**Declared regime-filtered (framework §4.5 / G3):** the EA only trades days where the NY opening range is wide relative to the daily ATR. The band is relative to ATR, so it adapts as volatility changes.

---

## 3. Offline evidence (M1 mirror of the EA, 20-pt round-turn cost as Leak)

Data: Ouroboros M1 (UTC) to 2026-10-07. WR / R on gross R; costs enter once as `Leak = c_R / (R + 1)`.

| Window | n | WR | R | BWR | BM | Leak | EF | M | Net R / trade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tip 2026-05 → 10-07 | 47 | 57.4 % | 1.52 | 39.7 % | +17.7 pp | 6.8 pp | **+11.0 pp** | 13.6 pp | **+0.255** |
| Back 2024-11 → 2026-04 | 154 | 46.1 % | 1.68 | 37.3 % | +8.8 pp | 5.0 pp | **+3.8 pp** | 7.8 pp | **+0.090** |
| All | 201 | 48.8 % | 1.64 | 37.9 % | +10.9 pp | 5.4 pp | +5.4 pp | 6.9 pp | +0.128 |

- **Perturbation (G5):** range/ATR min ±10 %, max ±10 %, target 1.5R / 2.5R, range 27 min, buffer 4.5 % / 5.5 %: all positive in both windows. Only exception: range 33 min on the tip (−0.09R), which pulls the release spike into the range (structural, see §2).
- **Cost stress (all):** EF +2.7 pp at ×1.5 · −0.01 pp at ×2.0 → cost headroom ends near 40 pt round turn.
- **Regime cells (vol tercile × H1 trend, n ≥ 30):** BM_worst = +6.7 pp (mid-vol/ranging) · concentration 69 % (≤ 70 %).
- **MC-2 block bootstrap (5,000 paths, f per trade):**

| f | Median G / month | P95 MaxDD | P(ruin −50 %) |
| ---: | ---: | ---: | ---: |
| **1 %** | **+1.1 %** | **22.8 %** | **0 %** |
| 2 % | +2.0 % | 42.0 % | 0.4 % |
| 3 % | +2.7 % | 56.6 % | 3.2 % |

Continuous Kelly ≈ 7 % per trade; 1 % meets the framework default (P95 MaxDD ≤ 25 %). 2 % is the mandate option if a ~40 % drawdown is acceptable (matches the EA's 38 % hard flatten).

---

## 4. Strategy Tester verification (YWO-Trade, M5, every tick based on real ticks, deposit 10,000, 1 % per trade)

Real ticks exist from 2025-06-04; earlier months are generated ticks.

| Run | Trades | WR | R | BWR | Net R / trade (tester) | +20-pt prior EF | Final | Max equity DD | PF | Months + |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **v1.03 tip 2026-05-01 → 10-31** | 53 | **47.2 %** | **1.73** | 36.6 % | **+0.250** | +4.2 pp | **11,368 (+13.7 %)** | **4.7 %** | 1.54 | 4/6 |
| **v1.03 2024-11-01 → 2026-10-31** | 199 | 44.7 % | 1.70 | 37.0 % | **+0.197** | +2.3 pp | **14,531 (+45.3 %)** | 12.5 % | 1.38 | 17/24 |
| v1.02 tip (live-tick spread) | 46 | 45.7 % | 1.60 | 38.5 % | +0.157 | +0.8 pp | 10,707 (+7.1 %) | 5.0 % | 1.33 | 4/6 |

Tip months (v1.03, % of month-start balance): May −2.3 · Jun +5.1 · Jul +3.4 · Aug +2.0 · Sep +5.6 · Oct −0.6.  
Tip exits: SL 23 · TP 16 · time 14. **TP < SL emitted: 0 / all orders.** Mean stop-fill slippage in the tester ≈ 3 pt.

24-month split (v1.03, tester net R / trade): generated ticks 2024-11 → 2025-06 **+0.058** (n 48, WR 37.5 %) · real ticks 2025-06 → 2026-04 **+0.235** (n 98) · tip **+0.250** (n 53).

"Tester" R already includes spread and tester slippage. The "+20-pt prior" column adds the Ouroboros 20-pt cost on top. That double-counts the ~6-pt spread, so it is a deliberately pessimistic bound; live results should land between the two.

---

## 5. Framework verdict (v1.0 gates)

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR > BWR in every window (BM +7.7 pp over 24 months, +10.6 pp tip) · E_N > 0 | **Pass** |
| G0 admissibility | n = 199 < 385 (Standard tier) | **Fail** — provisional evidence only |
| G1 production gate | Tester costs: EF 7.7 pp > M 6.8 pp (24 months). With the extra 20-pt prior: EF +2.3 pp < M → Fragile | **Open** |
| G2 walk-forward | Not run. Selected on the tip; the back-check was used to reject unstable regions, so it is not a clean OOS | **Open** |
| G3 regime | BM_worst +6.7 pp > 0 · concentration 69 % · declared regime-filtered | **Pass** (borderline concentration) |
| G4 Monte Carlo | f = 1 %: P95 MaxDD 22.8 % ≤ 25 %, P(ruin) 0 % | **Pass at 1 %** |
| G5 perturbation / cost | 19/20 perturbed runs positive; one structural flip (33-min range) · EF > 0 at cost ×1.5 | **Pass on cost**, strict fail on one perturbation |

**Verdict: NOT PRODUCTION-WORTHY yet (G0, G1, G2 open).** It's the first CycleORB configuration with a positive per-trade edge in every window tested, on the correct clock. Next: demo forward test (ROADMAP ORB-P6-T01) and a walk-forward once ≥ 385 events exist.

---

## 6. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 2.0; EA refuses TargetR < 1 and skips any side with TP distance < SL distance; 0 violations across all four Tester runs |
| 2 | Designed RR ≥ 1 | 2.0 |
| 3 | WR clears BWR | 44.7–47.2 % vs BWR 36.6–37.0 % |
| 4 | Not WR theatre (token target) | Target 2R; realised R 1.7 |
| 5 | Not a lottery RR | 2R, WR ≈ 45 %+ |
| 6 | Edge not produced by the cycle | Cycle halt/flatten/ratchet never engaged at 1 % risk |
| 7 | Filters protect, don't starve | ~9 trades / month |
| 8 | Regime filter declared | Range 17.5–35 % of daily ATR (active NY open) |

---

## 7. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (v1.03). Expect 0 errors, 0 warnings.
2. Open an **EURUSD M5** chart on a **hedging** account.
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-EURUSD-6M-NY_chart.set`.
4. Check the Journal: `Clock ... server offset now +0h` · `Init OK ... magics LON=26110201 NY=26110202 ... TP=2.0R`. On a live/demo account a `WARNING server offset mismatch` line means the broker is not UTC+0; change `InpServerFixedOffsetH`.
5. Daily: `RANGE NY ... spread=..pt (live ..pt)` at 08:30 NY, or `SKIP NY ... (range/ATR outside band)`.

**Tester:** `MQL5\Experts\CycleORB\tester\run_v103_NY6M_2026MayOct.ini` / `run_v103_NY6M_2024Nov_2026Oct.ini` (terminal must be closed; `terminal64.exe /config:<ini>`). Score: `py -3.12 research/assets/EURUSD/_score_cycleorb_tester.py`.

---

## 8. Limitations and non-claims

- Small sample: 53 tip trades, 199 over 24 months. Each month is 5–17 trades, so monthly numbers are noisy.
- The weakest stretch (Nov 2024 → May 2025) is on generated ticks; the edge there is thin (+0.06R per trade).
- The tip was used for selection. Treat the tip numbers as in-sample.
- No news calendar: the setup *depends* on the 08:30 release, but very high-impact days (NFP, CPI) are not separated. Worth a per-event-type review once more trades exist.
- `InpCommissionPoints=0` assumes a spread-only account. On a raw-spread account set the real commission; the cost headroom ends near ~40 pt round turn.
