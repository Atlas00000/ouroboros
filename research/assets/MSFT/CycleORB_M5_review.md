# CycleORB M5 MSFT ~6M — Review (research preset only)

**Status:** **NO-GO for production.** No CycleORB configuration on MSFT is positive after framework costs in both the last 6 months and the 2024–2026 back-check, under either broker-session behaviour. A **research preset** of the best EA-runnable cell was issued on request (§6). It is **NOT production-worthy**: negative on framework costs, about +0.03R per trade on realistic costs only.
**EA:** CycleORB **v1.07** (`MQL5/Experts/CycleORB`), New York setup. v1.07 fixes the TP ≥ SL check so TargetR = 1 sides aren't skipped by float noise (§6).
**Framework:** `docs/framework/unified_edge_framework.md` v1.0.
**Evidence:** [`_cycleorb_sweep.log`](./_cycleorb_sweep.log) · [`_cycleorb_sweep_gated.log`](./_cycleorb_sweep_gated.log) (full sweeps) · [`_cycleorb_focus.log`](./_cycleorb_focus.log) · [`_cycleorb_focus_gated.log`](./_cycleorb_focus_gated.log) + CSVs (focused sweeps) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) / [`_realistic`](./cycleorb_m5_6m_audit_realistic.json) / [`_gated_realistic`](./cycleorb_m5_6m_audit_gated_realistic.json) (best-cell deep-dive) · script [`_cycleorb_msft_m5_6m_review.py`](./_cycleorb_msft_m5_6m_review.py).

| Field | Value |
| --- | --- |
| Symbol | YWO-Trade `Microsoft` (`Shares\US`, contract 1 share, min 1, step 0.01, spread-only, no commission, hedging account) |
| Session quoted | US cash hours only, 09:30–15:59 New York |
| Spread | ~0.33 USD median (0.29–0.66) at ~520 USD ≈ 6.3 bps |
| Window reviewed | Tip **2026-05-01 → 2026-10-31** · back-check 2024-02-15 → 2026-04-30 |
| Method | M1 mirror of the EA per-trade logic (same as the TSLA / AAPL reviews), conservative M1 resolution (SL wins ambiguous bars), costs measured per event |

---

## 1. Findings

1. **The opening-range breakout has no gross edge on MSFT.** Before costs, plain breakouts (09:30 / 09:45 / 10:00 start, 15–120 min ranges) make **−0.08 to +0.03R** per trade in both windows. WR at a 1R target is ~50 %, which is a coin flip.
2. **Costs make it negative.** On the framework §4.1 defaults the spread costs **0.10–0.28R per trade** (median stop 2.4–8 USD against a 0.33 USD spread).
3. **No filter or geometry fixes it.**

| Sweep | Variants | Positive in both windows, framework costs | … realistic costs |
| --- | ---: | ---: | ---: |
| Full: start 09:30 / 09:45 / 10:00; 5–60 min ranges; 3 exits; opposite/mid stop; 3 buffers; 6 range/ATR bands; 3 cost caps; 8 regimes (H1 vol percentile 25/33/50, daily trend side, vol tercile, ER trending/ranging); TargetR 1–3. Orders arm at range end | 186,624 | **0** | — |
| Same, orders arm no earlier than 14:30 UTC (YWO US-share session, see §3) | 186,624 | **0** | — |
| Focused: cost caps 7 / 10 % (wide ranges only), 15–90 min ranges, entries to 13:30. Orders arm at range end | 5,676 | **0** | 12 (0.2 %) |
| Same, session-gated | 2,796 | **0** | 1 (0.04 %) |

"Realistic" = half spread per crossing from mid plus the framework's 0.5 × spread slippage prior per market leg. This is how tester runs were scored in the NVDA / AAPL / TSLA reviews (about 2/3 of the framework default).

4. **Tip-only winners are chance.** Only 0.1 % (ungated) and 0.01 % (gated) of full-sweep variants are positive on the tip alone. Every one of them is negative in the back-check.
5. **The best EA-runnable cell is breakeven, not an edge** (§2).
6. **A fade won't work either.** Its gross edge is minus the breakout's (≈ 0), and it would pay the same spread.

## 2. Best EA-runnable cell — why it is not a production preset

The best cell the EA can run without code changes is range 09:45–10:00 NY, entries until 13:30, flat 14:00, opposite-edge stop, buffer = 1 × spread, range 20–60 % of D1 ATR(14), cost cap 10 %, TP = 1.0 × SL (TP ≥ SL holds).

| Window / cost | n | WR | R | BWR | EF | M | Net R / trade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Tip, framework costs | 33 | 69.7 % | 0.78 | 56.2 % | +1.9 pp | 15.0 pp | **−0.017** |
| Back, framework costs | 228 | 52.6 % | 1.14 | 46.7 % | +1.2 pp | 6.5 pp | **−0.008** |
| All, framework costs | 261 | 54.8 % | 1.09 | 47.8 % | +1.4 pp | 6.0 pp | **−0.009** |
| All, realistic costs | 261 | 54.8 % | 1.09 | 47.8 % | +3.3 pp | 6.0 pp | +0.032 |
| Tip, realistic, session-gated | 19 | 73.7 % | 0.62 | 61.7 % | +3.7 pp | 18.5 pp | −0.002 |

WR and geometry clear the frontier, but net expectancy after framework costs is negative. On realistic costs it is +0.03R at best, which is Fragile (EF < M). It fails as a preset on every robustness check:

- **Target is not a plateau.** 1.0R makes +0.032R per trade (realistic), 1.25R makes +0.008R, and 1.5R makes −0.001R. Gated, everything from 1.25R up is negative. 1R is the edge of a slope, not a stable region.
- **Perturbation (G5):** 3 of 13 ±10 % moves flip negative even on realistic costs (range 16.5 min, band floor 18 %, cost cap 11 %: tip −0.05R). Gated, 9 of 13 are ≤ 0 on the tip.
- **Regime (G3):** all the edge sits in H1-ranging days (ER50 < 0.3). Mid/ranging alone carries 105 % of the total, and every trending cell is negative → `REGIME_CONCENTRATED`. The EA has no ER filter. Adding one for a +0.03R cell would be fitting noise: in the focused sweep only 0.8 % of "ranging" variants are positive in both windows.
- **Cost headroom:** EF −0.3 pp at cost × 2.0, even from the realistic base.
- **Growth:** MC-2 at 0.5 % risk gives a median of +0.12 % per month (P95 MaxDD 11 %). Gated it is +0.04 % per month.

## 3. Data and session caveats

- **Broker history gap:** `Microsoft` has **no bars or ticks from 2026-05-12 to 2026-06-30**, and a forced re-sync didn't fill it. The "6-month" tip is really 2026-05-01 → 05-11 plus July–October (~4.3 months). The Strategy Tester has the same gap.
- **UTC+3 stamps before 2025-06-18:** the script shifts them to UTC. Tester runs on `Microsoft` with `InpServerFixedOffsetH=0` are only valid from 2025-06-18.
- **Trade session:** YWO's `Apple` and `NVDA` trade sessions are 14:30–21:00 UTC all year (tester-confirmed). During US DST that delays orders to 10:30 New York. `Microsoft`'s table can't be read offline. Both behaviours were swept, and both are NO-GO.

## 4. Framework verdict

| Stage / gate | Result |
| --- | --- |
| Stage 0 (`WR > BWR`, TP ≥ SL) | Geometry valid (TargetR ≥ 1, EA never emits TP < SL). Gross WR sits on the frontier, and net expectancy after framework costs is ≤ 0 |
| Stage 1 (`EF > M`, net R > 0) | Net R ≤ 0 in every configuration with n ≥ 100 in the back window → **Negative zone** |
| G2 walk-forward | Not run (no candidate). Tip-vs-back flips already show the outcome |
| G3 regime | Best cell `REGIME_CONCENTRATED` in an H1-ranging regime the EA can't select |
| Verdict | **Reject CycleORB on MSFT at this broker** (framework §4.6 "Negative") |

## 5. What would change the verdict

- **A cheaper venue doesn't help enough.** At zero cost the gross edge is still ≈ 0 to +0.03R per trade.
- **MSFT reads mean-reversion-leaning** in its profile (H1 ranging 37.6 % + high-vol 31.3 % vs trending 31 %, see [`PROFILE.md`](./PROFILE.md)). That matches what this review found: the breakout only survives on ranging days, which is not a breakout edge. Mean-reversion EAs are the better fit here (see the BMRG M5 / M15 cards in this folder).

---

## 6. Research preset — best EA-runnable cell (NOT production)

**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-MSFT-6M-NY-RESEARCH_chart.set` · **(tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-MSFT-6M-NY-RESEARCH.set` (identical) · magic base **26111100** (NY = 26111102).

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 09:45–10:00 New York | Best EA-runnable cell of the focused sweep (realistic costs, both windows). Not a plateau: 16.5 min already turns the back-check negative |
| Entries / exit | Orders cancelled 13:30 · flat 14:00 | 14:00 beats 15:50 on the tip at this target (+0.054 vs +0.010R realistic). Back-check is the same for both |
| Stop / target | Opposite range edge · **TP = 1.0 × stop distance** | Never TP < SL. 1R is the only target positive on realistic costs in both session modes |
| Buffer | 1 × range-window mean spread, 0 % of range | Best buffer in the focused sweep. ±10 % doesn't matter |
| Regime filter 1 | Range **20–60 % of previous daily ATR(14)** | Drops dead opens and opens that have already used most of the day's range |
| Regime filter 2 | Spread **≤ 10 % of range** | Range ≥ ~3.3 USD, so cost is 0.07R (back) to 0.13R (tip) per trade on realistic costs |
| Not filterable | H1-ranging days carry the edge, trending days lose | EA has no ER filter. Adding one would fit noise (§2) |
| Risk | **0.5 %** per trade | Half the usual 1 %: negative on framework costs |

**Mirror for the tester window** (2025-07-01 → 2026-10-31, session-gated as the tester will apply): 47 trades, WR 66.0 % vs BWR 52.3 %, R 0.91. Net **−0.053R** per trade on framework costs, **+0.020R** on realistic costs. Exits: 28 time, 11 TP, 8 SL.

**EA fix (v1.07).** `SetupPlaceSide` skipped any side with `|TP − entry| < |entry − SL|`. At TargetR = 1 both distances are equal on the tick grid, and float noise after `NormalizeDouble` could make the test true and drop valid sides at random. The check now allows half a point (`− _Point / 2`). On the tick grid this still rejects any TP shorter than SL. Earlier presets (TargetR ≥ 1.1) behave the same. Compiled 0 errors / 0 warnings.

**Verdict: research only — NOT PRODUCTION-WORTHY** (Stage 1 Negative on framework costs; Fragile on realistic costs; G0 n < 385; G3 regime-concentrated; G5 3/13 perturbations flip). If you run it, run it on **demo at ≤ 0.5 %**. Stop if the first 30 trades average below 0 net R (framework §5.5 "Below frontier").

**Load:** open a **Microsoft M5** chart on the hedging account, attach `CycleORB` (v1.07), then Inputs → Load the chart preset. Journal check: `Init OK Microsoft | magics ... NY=26111102 ... TP=1.00R | volpct>=0.0 | trendside=off(SMA20)`. A `WARNING built and defaulted for EURUSD` line is expected and harmless. Daily at 10:00 New York (10:30 if the session is gated in US DST, shown as `WAIT NY`): `RANGE NY ...` plus two `PLACE` lines, or `SKIP NY ... (range/ATR outside band)` / `(cost too high vs range)`.

**Tester:** `MQL5/Experts/CycleORB/tester/run_v107_MSFT_NY_2026MayOct.ini` / `run_v107_MSFT_NY_2025Jul_2026Oct.ini` (terminal closed; `terminal64.exe /config:<ini>`). Not run: the terminal is running live BMRG experts. The broker gap 2026-05-12 → 06-30 applies to the tester too.
