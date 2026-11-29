# CycleORB v1.03 — EURUSD M5 preset: London pre-open range (LON0700)

**Scored under:** Unified Edge Framework v1.0 · **Broker:** YWO-Trade (hedging, spread-only, commission 0)
**Preset:** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-EURUSD-LON0700.set` (tester copy: `MQL5/Profiles/Tester/ORB/`)
**Study code:** [`_cycleorb_m5_preset_study.py`](./_cycleorb_m5_preset_study.py) · bar cache in `data/cache/` (git-ignored)

## Verdict

| Window | n | WR | R | BWR | BM | EF | M | E_N net | Tester-equiv. R/trade | Zone |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| **Last 6 months** (2026-05..10) | 84 | **60.7%** | 1.55 | 39.2% | +21.5pp | +17.0pp | 10.2pp | **+0.398** | **+0.381** | Robust (provisional tier, n < 100) |
| Last 12 months (2025-11..2026-10) | 169 | 53.3% | 1.35 | 42.6% | +10.6pp | +5.9pp | 7.4pp | +0.116 | +0.168 | Fragile |
| 6 years (2020-09..2026-10) | 1086 | 46.8% | 1.48 | 40.3% | +6.5pp | +2.8pp | 3.0pp | +0.052 | +0.104 | Fragile (EF ≈ M) |

**Strategy Tester confirmation** (real ticks, $10k, 0.5% risk; `reports/CycleORB_LON0700_*.htm`):

| Window | Trades | WR | R | Mean R/trade | Net profit | Max balance DD | PF |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2026-05..10 | 85 | 57.6% | 1.53 | +0.374 | +$1,648.68 (+16.5%) | 4.04% | 2.14 |
| 2025-11..2026-10 | 170 | 51.2% | 1.32 | +0.163 | +$1,401.11 (+14.0%) | 7.29% | 1.40 |

Exits over the 6 months: 52 time, 26 SL, 7 TP. The replica matches the tester on 84/84 shared days, always on
the same side, with per-trade R correlation 0.996 and mean |ΔR| 0.02. The tester takes one extra trade
(2026-08-05, a filter edge case).

Expectancy, win rate above breakeven, and geometry are positive in every window and in all six yearly
blocks on a tester-equivalent basis. The design does not cap them: TP is 3 × SL, the monthly cycle
guards never bind at 0.5% risk, and no session or weekday filter sits on top.
Under the framework's strict gates the 6-year edge is **near frontier** (EF 2.8pp vs M 3.0pp), so the
verdict is **NOT PRODUCTION-WORTHY yet**. Run it at reduced size (0.5%) and promote it only after 100
live/demo events with `EF > M` (framework §9.4).

## Geometry (never TP < SL)

- Range: 07:00–08:00 London local (Frankfurt open to London open), M1 high/low.
- Entry: OCO stop orders at range edge ± max(2 × spread, 10% of range); unfilled orders cancelled 11:00.
- Stop: opposite range edge (`InpStopMode=0`). Target: `InpTargetR=3.0` → TP distance = 3 × SL distance.
  The EA refuses `TargetR < 1` at init and skips any order whose TP distance < SL distance.
- Time exit 14:00 London. Exit mix over 6 years: **TP 6.5% · SL 43.3% · time exit 50.2%** — the 3R target is
  a cap; realised payoff R = 1.48 comes from trend days held to 14:00. `RR − R` gap = 1.5 is by design;
  monitor it against this baseline, not against zero.

## Regime filter

`InpMinRangeATRPct=18`: the 07:00–08:00 range must be ≥ 18% of the previous daily ATR(14). It skips
compressed, directionless pre-London sessions and also keeps 1R wide enough that spread is a small
fraction of risk (mean c_R ≈ 0.09R). Values 15–22 form a plateau. 18 is its centre and the best on both the
2020–23 and 2023–26 data.

Framework §4.5 regime cells (D1 ATR(20) percentile tercile × D1 ER(50) ≥ 0.3), 6 years, cells n ≥ 30:

| Cell | n | BM |
| --- | ---: | ---: |
| low vol · range | 558 | +6.2pp |
| mid vol · range | 166 | +3.0pp |
| high vol · range | 293 | +6.6pp |

`BM_worst = +3.0pp > 0`, and no cell carries more than 70% of E_N, so G3 passes. Trend cells have n < 30 but
all have positive BM. ATR-percentile and ER bins are all positive. **No additional regime filter is needed.**
Adding one would fit noise, so the EA code is unchanged.

## Year by year (preset, framework costs / tester-equivalent)

| Period | n | WR | R | E_N net | net R/trade |
| --- | ---: | ---: | ---: | ---: | ---: |
| 2020-09..2021-09 | 194 | 42.8% | 1.49 | −0.036 | +0.028 |
| 2021-09..2022-09 | 176 | 47.7% | 1.46 | +0.080 | +0.119 |
| 2022-09..2023-09 | 180 | 45.0% | 1.49 | +0.037 | +0.079 |
| 2023-09..2024-09 | 167 | 44.9% | 1.65 | +0.067 | +0.128 |
| 2024-09..2025-09 | 164 | 48.8% | 1.44 | +0.070 | +0.120 |
| 2025-09..2026-10 | 205 | 51.2% | 1.40 | +0.102 | +0.155 |

Last 6 months by month (n / WR / net R per trade): May 16 / 75% / +0.35 · Jun 17 / 41% / −0.04 ·
Jul 13 / 69% / +0.93 · Aug 10 / 30% / +0.10 · Sep 13 / 62% / +0.16 · Oct 15 / 80% / +0.80.

## Framework gate scorecard

| Gate | Result | Evidence |
| --- | --- | --- |
| G0 admissibility | Pass | n = 1086 (Standard tier); 1R = hard stop; costs per event (spread floored, below) |
| G1 production | **Fail (near frontier)** | 6y EF 2.8pp ≤ M 3.0pp; last 6M EF 17.0pp > M 10.2pp |
| G2 walk-forward | **Fail as a procedure** | Re-optimising the full grid each fold: pooled WFE ≤ 0.07 (chases 15-min-range peaks). The fixed preset: 2020–23 E_N net +0.014 at MinATR 15 (pre-holdout choice) vs +0.024 at 18 |
| G3 regime | Pass | BM_worst +3.0pp, not concentrated |
| G4 Monte Carlo | Pass at f = 0.5% only on MC-2 realistic costs; MC-3 stress fails | see sizing |
| G5 perturbation / cost | Pass | all 13 one-at-a-time ±10% variants E_N > 0 on both datasets; EF > 0 at costs ×1.5 and ×2.0 |

## Sizing (Stage 3)

Half Kelly of the pessimistic edge is 2.9%, but the survival constraint (MC-2 P95 MaxDD ≤ 25%) binds first:

| Risk / trade | MC-2 P95 MaxDD (framework costs) | MC-2 P95 MaxDD (realistic costs) | Median growth / yr |
| ---: | ---: | ---: | ---: |
| **0.5%** | 26.6% | 21.8% | +3.3% .. +6.2% |
| 1.0% | 48.3% | 38.5% | +5.8% .. +11.9% |

Preset: `InpMaxRiskPct=0.5` (cap binds; `InpRiskDivisor=8` only shrinks risk after a ~22% monthly drawdown).
Worst losing streak 10, versus 11.1 expected (no `DEPENDENCE` flag). About 15 trades a month.

## What was rejected

- **New York session:** no set reached EF > M with WR ≥ 45%. Walk-forward OOS was negative in 3 of 4 folds.
- **London 08:00 range** (the EA default): negative after costs in both datasets.
- **Stop at range middle:** WR drops to 28–35%, negative after costs.
- **Exit 12:00:** cuts the trend-day winners, negative after costs.

## Method and known limitations

1. **Broker clock.** NFP spikes and the NY 17:00 rollover spread spike show the server ran on London time
   (GMT/BST) through 2025 and on fixed UTC from 2026. The EA default (GMT+2/+3) would place every window 2–3h late,
   so the preset uses `InpServerTZ=1`, offset 0. Fixed 0 is exact from 2025-11 onward. In the Strategy Tester
   only windows from 2025-11 are clock-correct.
2. **Replica + Tester.** The 6-year history comes from a bar-level replica of `Setup.mqh` on broker M1 bars.
   Fills trigger on ask for buys and bid for sells, SL wins any bar where both levels are touched, and the D1 ATR
   includes the broker's Sunday bars. The replica was checked against real-tick Tester runs
   (`tester/run_LON0700_2026MayOct.ini`, `tester/run_LON0700_2025Nov_2026Oct.ini`); see the Verdict section.
   The tester does not model slippage on stop fills, so live results will be slightly below it.
3. **Spread data.** History stores spread 0 on most bars before 2025. Every bar is floored at 5 points, the
   measured 2025–26 London-morning median (framework §4.1 default).
4. **Framework cost model is conservative.** It charges spread at entry and exit on top of mid-price gross,
   plus 0.5 × spread slippage per market leg: about 3 spreads per trade versus 1 spread plus slippage in reality.
   "Tester-equivalent" and "realistic" columns are shown so the gap is visible.
5. **Holdout use.** 2020-09..2023-08 was first run untouched (at MinRangeATR 15). It then informed the move to 18,
   so it is no longer a clean out-of-sample set. The next clean evidence is forward/demo trading.

## Live monitoring (framework §9)

Baseline frequency about 44 events per 90 days (`FREQUENCY_STALL` below 22). Watch W100/W250 EF against M,
mean c_R (validated ≈ 0.09R; audit if > 0.135R), and the `RR − R` gap (baseline 1.5; audit if it widens past 1.9).

## Reproduce

```
python research/assets/EURUSD/_cycleorb_m5_preset_study.py sweep
python research/assets/EURUSD/_cycleorb_m5_preset_study.py select
python research/assets/EURUSD/_cycleorb_m5_preset_study.py holdout
python research/assets/EURUSD/_cycleorb_m5_preset_study.py stage3
```
