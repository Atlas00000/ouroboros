# EURUSD Profit Extractor — Approach (BMRG, max-utilisation)

**Status:** RESEARCH · offline-tested 2026-10-30 (§0) → direction set; MT5 Tester blotter pending  
**Not:** production sign-off · champion-derived · claimed live edge · AOS_LIVE  
**EA:** BMRG (Bollinger Mean-Reversion Grid) — source `MQL5/Experts/BMRG/BMRG.mq5` **v1.28**  
**Symbol / TF:** EURUSD · M15 primary (M5 / H1 as throughput stack)  
**Framework:** `docs/framework/unified_edge_framework.md` (Stage 3 mandate override declared in §1)  
**Ouroboros inputs:** [`PROFILE.md`](./PROFILE.md) · [`regime-audit.md`](./regime-audit.md) · [`BMRG_M15_chart_preset.md`](./BMRG_M15_chart_preset.md) · `tester_magic_261018{15,17}_score.json`

---

## 0. Offline result and direction (2026-10-30)

**Simulator:** `server/scripts/bmrg_eurusd_profit_extractor_sim.py` → [`profit_extractor_offline.json`](./profit_extractor_offline.json)  
**Data:** Ouroboros M1 EURUSD, 2025-01-01 → 2026-10-07 (21.2 months) · M15/M5/H1 resampled · SL/TP resolved on M1 · 20 pt cost per leg · server time assumed `Europe/Athens` (UTC+2/+3); **wrong, the broker clock is UTC, see §0.2**  
**Calibration:** the P2 light sleeve replayed offline gives n 146 · WR 49.3% · E_N +0.041, vs the real Tester blotter (magic 26101817) n 120 · WR 47.5% · E_N +0.060. Same sign and size, so the simulator is fit for direction, not for final numbers.

### Direction

**Core = BMRG M15 grid inside the 12:00–20:00 server session, plus a small fade-confirm instance for the off-session hours.** Size at **4% per basket** (no skips) or **6% per basket** if Tuesday is skipped.

| Candidate (M15) | Baskets / month | E_N | Kelly | f per basket | Median G / month | P95 MaxDD | P(ruin −50%) | 21-month path | Worst month |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Split grid — no skips** | 21.5 | +0.058 | 0.10 | **4%** | **+2.3%** | 44% | 0.5% | ×1.50 | −9% |
| **Session grid, skip Tue** | 13.5 | +0.084 | 0.13 | **6%** | **+3.3%** | 49% | 1.0% | ×1.84 | −16% |
| Session grid, all days | 14.7 | +0.068 | 0.11 | 4% | +2.2% | 39% | 0.05% | ×1.47 | −9% |
| Session single-leg, all days | 17.3 | +0.046 | 0.04 | 2% | +1.3% | 49% | 1.4% | ×1.30 | −17% |
| Fade-confirm 2.8σ, all bars | 10.2 | +0.041 | 0.04 | 4% | +1.4% | 42% | 0.4% | ×1.38 | −6% |

f is the best risk fraction that keeps P95 MaxDD ≤ 50% and P(ruin) ≤ 5% (block-bootstrap Monte Carlo, 2,000 paths). Going above the chosen f breaks the DD limit before growth improves much. For example, the split grid at 6% gives a median of +3.3%/month but a P95 MaxDD of 58%.

### Rejected offline (loses money over 21 months)

| Approach (no session filter) | Baskets / month | E_N | Mean basket R |
| --- | ---: | ---: | ---: |
| A — ATR regime split (good grid + bad fade) | 26.6 | −0.044 | −0.032 |
| A — mid-exit variant | 79.7 | −0.079 | −0.019 |
| B — deep 5-level mid-exit grid | 80.8 | −0.054 | −0.006 |
| C — σ ladder 2.0 / 2.4 / 2.8 | 60.0 | −0.046 | −0.048 |
| A + D — A on M5 + M15 + H1 | 106.7 | −0.063 | −0.045 |
| Reference: one instance, 24h, no gates | 23.7 | −0.002 | −0.002 |

### What the offline test changed

1. **The session filter is where the edge is, not the ATR regime.** The same M15 fade goes from about zero (24h) to +0.046R per trade inside 12:00–20:00 server time. The ATR p90 split didn't rescue 24h trading.
2. **More trades don't mean more profit here.** The highest-throughput setups (B, A + D at 80–107 baskets/month) all lose. Throughput only pays where the per-trade edge is positive.
3. **Grid depth helps inside the session.** Three levels at 0.5σ steps raise Kelly from 0.04 to about 0.11, because adds at deeper σ win more often in the session.
4. **Tuesday is the clearest bad cell.** Across every sleeve family it's negative (no-gates reference, 12:00–20:00 on Tuesday: n 40, −0.33R per trade). Keeping Tuesday ("no skips") costs about 1 percentage point of median monthly growth at the same DD.
5. **Regime tags didn't separate the edge reliably.** D1/H1 regime × side cells were noisy and often contradicted §7.1. For example, fading rallies in D1 uptrends was profitable. Keep the regime join as a diagnostic, not a sizing rule, until a Tester blotter confirms it.
6. **The fade-confirm high-σ fade is the most stable "bad hours" instance.** It's mildly positive in every session except Tuesday, which is why it covers the off-session hours.

Realistic ceiling for BMRG on EURUSD with this mandate: **about +2–3% median per month with 40–50% P95 drawdown.** Bigger monthly targets need a stronger per-trade edge, not more size or more positions.

### 0.2 Strategy Tester result (2026-10-31) — supersedes the offline numbers above

**Clock correction:** YWO-Trade server time is **UTC+0**. Tester bar closes match Ouroboros UTC bars exactly (401/401 samples), not UTC+2/+3 as §0 assumed. "12:00–20:00 Athens" in the offline runs was really about **10:00–18:00 on the broker clock**. The first tester pass at 12:00–20:00 broker time lost money (PE1 $4,796, 2026 −0.098R). With the simulator on UTC it reproduces the tester (n 204 vs 202, 2025 +0.052 vs +0.065, 2026 −0.071 vs −0.098).

**Session on the broker clock (offline, grid TP 2×, 2025 / 2026 mean R):** 09–17 +0.047 / +0.153 · **10–18 +0.108 / +0.084** · 10–20 +0.119 / +0.059 · 11–19 +0.058 / −0.030 · 12–20 +0.052 / −0.071. 10–18 is the centre of the region that holds in both years.

**Tester, EURUSD M15, 2025.01.01 → 2026.10.07, every tick, deposit 5,000, 4% per basket** (scorer: `_score_extractor_reports.py` → [`extractor_tester_score.json`](./extractor_tester_score.json)):

| Preset | Final | Net | Max equity DD | PF | Baskets / month | 2025 / 2026 mean R | Worst month |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| **PE1 session grid 10–18, TP 2× (no skips)** | **9,454.66** | **+89%** | **24.0%** | 1.18 | 9.6 | **+0.111 / +0.058** | −8.3% |
| PE2 off-session fade-confirm 18→10 | 5,261.07 | +5% | 10.9% | 1.07 | 5.3 | +0.018 / +0.004 | −7.3% |
| PE3 = PE1 with Tuesday off | 7,592.25 | +52% | 40.2% | 1.13 | 9.2 | +0.070 / +0.062 | −12.7% |
| PE1 + PE2 (summed monthly returns, approx.) | ×2.02 | +102% | 16% (monthly) | — | 14.9 | — | −10.3% |

**Read:**
- **PE1 is the direction.** Positive in both years, about +3.4% mean per month, 24% equity DD at 4% per basket. Tuesday is positive inside 10–18 (+0.13R), so no skips is the better choice; PE3 is worse on return and DD.
- **PE2 adds little.** It covers the off-session hours at near-zero edge. Keep it only if "no skips" must cover all hours.
- **Caveats:**
  - The 10–18 window was chosen after looking at both years, so 2026 is no longer a clean out-of-sample check.
  - The tester spread is 4–6 points versus the 20-point cost prior; live costs could be higher.
  - With 24% DD at 4% per basket there is headroom under the 50% mandate. Re-run the Monte Carlo on the tester basket vector before sizing up.

### 0.1 Edge-per-trade sweep (2025 in-sample · 2026 out-of-sample)

**Runner:** `server/scripts/bmrg_eurusd_edge_sweep.py` → [`edge_sweep_offline.json`](./edge_sweep_offline.json). One lever at a time against the session grid (TP 1.25× SL), judged by mean net R per basket in each year.

**The year split changed the picture.** The session grid with TP 1.25× made +0.060R per basket in 2025 and **−0.009R in 2026**, so the §0 direction rested on 2025. The no-skip split was +0.041R in 2025 and +0.003R in 2026.

| Lever | Result (2025 / 2026, mean R per basket) | Verdict |
| --- | --- | --- |
| **Wider target, TP 2× SL (770)** | +0.045 / **+0.121** | **Keep.** Positive in both years; TP 1.5×–2.5× all positive in both (stable region). 3× breaks in 2026 |
| Lower cost, 10 pt instead of 20 | +0.074 / +0.007 (TP 1.25×) | **Keep.** About +0.015R per 10 points in both years. Needs a raw-spread account |
| Wider stops (600 / 800 pts) | +0.004 / −0.106 · −0.091 / −0.140 | Reject. Worse in both years |
| Fade-confirm on the first grid leg (2.2 / 2.5 / 2.8σ) | Negative 2025, positive 2026 | Reject. Flips sign between years |
| Anti-drift (block or ⅓ size at 0.5 / 1.0 / 1.5R session move) | Best 1.5R block: +0.056 / +0.005 | Reject. Never beats the baseline |
| ATR-scaled SL/TP (5 / 6.5 / 8 × ATR) | ≤ +0.002 in both years | Reject. Also needs an EA change |
| BB period 30 | +0.023 / +0.011 | Reject. Weaker than period 20 |
| BB-width minimum (p25 = 0.145%) | +0.053 / +0.020 alone; mixed when combined with TP 2× | Optional. Not needed |
| Hour-of-day cells | Flip sign between years (17:00: +0.42 / −0.29) | Reject. Noise |
| Tuesday (grid sleeve) | +0.045 / −0.068 | Weak. Stronger on single-leg sleeves (§0) |

**Combined (full 21 months, Monte Carlo at P95 MaxDD ≤ 50%):**

| Candidate | Cost | 2025 / 2026 mean R | Baskets / month | f per basket | Median G / month | P95 MaxDD | 2026-only median G / month |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Session grid TP 1.25× (old PE-1) | 20 | +0.060 / −0.009 | 14.7 | 4% | +2.2% | 38% | −0.2% |
| **Session grid TP 2×** | 20 | +0.045 / +0.121 | 10.2 | 4% | **+2.7%** | 37% | +3.7% |
| **Split: grid TP 2× + off-session FC (no skips)** | 20 | +0.027 / +0.082 | 16.9 | 4% | **+2.5%** | 43% | +2.7% |
| Session grid TP 2× | 10 | +0.061 / +0.137 | 10.2 | 6% | +4.6% | 49% | +6.0% |
| Split: grid TP 2× + off-session FC | 10 | +0.038 / +0.093 | 16.9 | 4% | +3.2% | 39% | +3.4% |

**Direction update:** switch the session grid target from 1.25× to **2× the stop (TP 770 on SL 385)**, and trade on the lowest-cost account available. The win rate drops to about 42–49%, but each winner pays twice the stop, and this is the only change that held up in both years. 2026 is a 9-month sample, so treat its numbers as a check, not a forecast.

---

## 1. Mandate

| Constraint | Value |
| --- | --- |
| Objective | Maximise **monthly** profit on EURUSD |
| Drawdown | High DD allowed |
| Positions | Multiple concurrent positions allowed |
| Skips | **No skips** — every regime has a sleeve that trades it |
| Basis | BMRG mechanics + inputs only. **Not** based on Harvest champion or existing presets |
| Regimes | Explicit good regime vs bad regime handling |
| Goal | Maximise position count and capital utilisation |

This matches the original BMRG brief (`concept.md`: "account-flipping research … maximising trade opportunities and profit extraction").

**Framework override (declared):** the default Stage 3 constraints (`P95 MaxDD ≤ 25%`, quarter–half Kelly) are replaced for this mandate by:

```text
maximise E[ln(C_T / C_0)]  subject to  P95 MaxDD ≤ 50%,  P(ruin at −50%) ≤ 5%
operating f ≤ 1 × Kelly per independent basket (never above)
```

Everything else (event definition, cost model, EF, Monte Carlo) stays normative.

### Core thesis

The riskiest approach that still **maximises** profit is not "no-stop grid + max lots". With a thin per-trade edge, that has negative expected log growth. The real levers are:

1. **Throughput** — more partially-independent baskets per month.
2. **Size** — total basket risk near (not above) Kelly.
3. **Regime split** — complementary good/bad instances so 100% of bars are covered.

---

## 2. BMRG levers (verified in source)

| Lever | Behaviour |
| --- | --- |
| Entry | Closed bar beyond `mid ± (BBDev + level × LevelStepSigma) × σ` → market order |
| Sides | One side per instance; opposite signals ignored while a basket is open |
| Grid | `MaxLevels` / `MaxEntries` add same-side legs at deeper σ. **Flat lot per level** (no multiplier) |
| Exit (geometry) | `TP_Points > 0` → per-leg broker SL/TP; `TP ≥ SL` enforced at init |
| Exit (meanrev) | `TP_Points = 0` → whole basket closes when close crosses mid |
| Sizing | Fixed lot or risk % (requires SL); capped by `MaxLot` |
| Regime gates | ATR **min and max**; BB-width **min and max** |
| Stacking | Distinct `InpMagic` per instance on a hedging account |
| Direction | `AllowBuy` / `AllowSell` → buy-only and sell-only instances can hold opposite baskets |
| Fade confirm | `UseFadeConfirm` waits for a reclaim close (delays entry, does not drop the setup permanently) |
| AOS | L2 withhold / L3 halt = skips (OFF for this mandate). L4 size mod = sizing only (allowed) |

Gates that count as skips and are **off** in this mandate: session filter, weekday filter, `CooldownBars`, `MaxLossStreak`, `MaxDailyLossPct`, `MaxDailyEntries`, AOS L2/L3. `EquityHaltPct` is kept only as the monthly ruin fuse (§4E). `MaxSpread` stays as an execution guard (rollover spikes).

---

## 3. Regime definition (BMRG-native)

EURUSD M15 ATR (points): p50 ≈ 46 · p75 ≈ 58 · p90 ≈ 74 (from `BMRG_M15_chart_preset.md`).

| Regime | BMRG rule | Ouroboros meaning |
| --- | --- | --- |
| **Good** | ATR ≤ 74 (optionally narrow BB width) | `ranging` → meanrev MATCH |
| **Bad** | ATR > 74 | `high_volatility` → FRAGILE (Oct 2026: 95.5% of H1 bars) |

**No-skip coverage:** instance G uses `ATRMaxPoints = 74`, instance B uses `ATRMinPoints = 74`. Together they cover every bar; each regime gets its own behaviour instead of a skip.

---

## 4. Approaches (ranked)

> Original brainstorm. The offline test (§0) rejected A–D as designed (24h trading loses). Kept for the record.

### A. Regime-split full throttle — **pick**

| Input | Good instance (G) | Bad instance (B) |
| --- | --- | --- |
| ATR gate | max 74 | min 74 |
| BBDev | 2.0 | 2.6–3.0 |
| MaxLevels / MaxEntries | 3 / 3 · step 0.5σ | 1 / 1 |
| Exit | mid-exit basket **or** TP ≥ 1.25 × SL | SL 500–600 · TP ≥ SL |
| Fade confirm | off | **on** |
| Size | full `f` per basket (split across legs) | ≈ ⅓ of G |
| Session / weekdays / cooldown / pauses | off / all / 0 / off | same |

- **Why:** concentrates capital where the fade works, keeps exposure in bad months.
- **Dies when:** a trend starts under the ATR split, so G fills 3 levels and all stop out together.

### B. Deep grid, mid-exit basket — max capital utilisation

- One instance, `MaxLevels 5`, step 0.4–0.5σ, `TP = 0`, per-leg fixed SL, all gates off.
- Highest hit rate and margin usage. Legs are near-perfectly correlated at the stop, so a band ride costs 5 × per-leg risk.
- Mid-exit was `costs_fragile` on M5 historically. Must be re-tested on M15.

### C. σ ladder across magics

- Three single-level instances at BBDev 2.0 / 2.4 / 2.8, each with its own SL/TP.
- Grid-like layering, but each leg is managed independently (shallow leg can bank while deep legs run).
- Cleaner attribution than B, similar tail.

### D. Both sides × multi-timeframe — the throughput lever

- Buy-only + sell-only instances; run on M5 + M15 + H1.
- Adds partially independent baskets. Grid levels do **not** (same excursion).

### E. Monthly burn budget (capital framing)

- Treat each month as its own account: high risk % on equity, compound in-month.
- `EquityHaltPct` = max accepted monthly loss (e.g. 40–50%). Reset allocation next month.
- Caps the worst month without touching signal logic.

### F. No-stop fixed-lot grid — riskiest, **rejected**

- `SL = 0`, `TP = 0`, deep grid, mid-only exit.
- Wins ~90% of months, wipes the account in one trending month. Negative expected log growth with this edge.

---

## 5. Sizing ceiling (Kelly)

Monthly expectation ≈ baskets/month × edge per basket (R) × risk per basket.

Kelly: \( f^* = WR - \frac{1-WR}{R} \)

| BMRG EURUSD M15 sample | n | WR | R | Kelly \(f^*\) |
| --- | ---: | ---: | ---: | ---: |
| P2 light, tip 2026.05→10.07 | 43 | 46.5% | 1.23 | ≈ 3.1% |
| P2 light, YTD 2026 | 73 | 49.3% | 1.22 | ≈ 7.7% |
| P2 light, 2025.01→2026.10 | 120 | 47.5% | 1.23 | ≈ 4.8% |

- Growth peaks at 1 × Kelly, ≈ 0 at 2 × Kelly, negative beyond.
- **Max risk ≈ 3–6% per basket, not per leg.** A 3-level grid → ≈ 1–2% per leg (framework §1.3: a basket is one event).
- Honest caveat: at framework standards (Kelly of WR shrunk by M), n = 120 gives a non-positive pessimistic Kelly. The mandate accepts this risk explicitly; it is not evidence of edge.

**Worked example (A + D stack, assumptions not evidence):** ~30 independent baskets/month × 0.08R × 4% ≈ **+10%/month expected**, monthly σ ≈ ±25% → expect −30% to −40% months.

---

## 6. Not possible with inputs alone (code changes)

| Idea | Needs |
| --- | --- |
| Lot multiplier per grid level (linear 1×/2×/3× or martingale) | `Risk.mqh` change. Martingale changes outcome distribution; it is not edge (`concept.md` §5) |
| Regime-switched parameters in one instance | Multi-param config — use two instances instead (§3) |
| Breakout / trend mode in bad regime | New signal path — out of BMRG class |
| Basket money target | `Basket.mqh` change |
| Reading an external Ouroboros gate / size file | New input + Common\Files reader (§7.4) |

---

## 7. Ouroboros enhancements

What Ouroboros adds: a regime vocabulary per trade (not per month), size/side decisions from evidence, and a live nowcast. All research / advisory — never an execution signal.

### 7.1 Evidence: monthly tags vs BMRG results (tip window)

| Month | H1 meanrev | D1 regime | P0 (26101815) sum R · WR | P2 (26101817) sum R · WR |
| --- | --- | --- | --- | --- |
| 2026-05 | MATCH | ranging · MATCH | −1.03 · 40% | −0.01 · 44% |
| 2026-06 | MATCH | high_vol · FRAGILE | +0.10 · 45% | −0.14 · 44% |
| 2026-07 | MATCH | ranging · MATCH | −3.28 · 30% | **+2.02 · 57%** |
| 2026-08 | MATCH | **trending_up · MISMATCH** | **−5.05 · 14%** | −0.41 · 43% |
| 2026-09 | MATCH | **trending_down · MISMATCH** | −3.28 · 30% | +0.23 · 45% |

**Read:**

- **H1 monthly MATCH doesn't separate good from bad months.** It was MATCH in all five months.
- **D1 trending months were the worst for P0.** P2's best month was a D1-ranging month.
- **Hypothesis:** for an intraday fade, the D1 trend state is the "bad regime" signal (intraday band rides on the trend side), not H1 high-vol alone.
- n is 7–11 per month, so this is a lead to test, not a finding. Monthly boards are ex-post (`regime-audit.md` takeaway 6).

### 7.2 Trade-level regime join (first build)

Tag every BMRG trade at entry with Ouroboros labels, then compute regime-conditioned BM (framework §4.5 / Gate G3).

- **Template:** `ops/analytics/dv_entry_gate_replay.py` already parses a Tester log, loads bars, runs `regime_feature_frame`, and maps via `fit.mapper`. Adapt it for BMRG `[TRADE] OPEN` lines (regex pattern already in `research/assets/XAUUSD/_bad_window_factors.py`).
- **Tags per trade:** H1 + D1 confirmed regime, vol percentile, trend ER, meanrev fit tag, side, ATR at entry, session hour.
- **Output cells:** `regime × side` → n, WR, R, BM, E_N, sum R.
- **Decisions it drives:**
  - which cells get G-instance size vs B-instance size
  - whether the ATR 74 split or a D1-trend split separates edge better
  - whether trend-side fades survive in D1 trends (§7.3)

### 7.3 D1 trend → side permission (no-skip)

If §7.2 confirms the hypothesis, handle D1 trends **without skipping**:

- D1 `trending_up` → buy-only instances at full size (fade dips with the trend), sell instances at B size.
- D1 `trending_down` → mirror.
- Implemented with `AllowBuy` / `AllowSell` on the existing buy-only / sell-only instances (approach D). Switch weekly from the D1 nowcast, not from the calendar month.

The existing `fit.entry_gate` anti-drift rule (block fades against a one-way session move ≥ 1R) is the intraday version of the same idea. Replay it on the BMRG blotter as a **size-down** rule, not a block.

### 7.4 Nowcast-driven sizing (later, needs EA change)

Map the live fit tag to a lot multiplier instead of an on/off gate:

| Fit tag (H1 nowcast + D1 state) | Multiplier |
| --- | ---: |
| MATCH + D1 ranging | 1.0 |
| FRAGILE (high_vol) | 0.33 (B-instance behaviour) |
| MISMATCH (D1 trend) | trend side 1.0 · counter side 0.33 |

The EA would read a small file exported from `GET /v1/fit` / `GET /v1/state` into `Common\Files`. Until that exists, weekly manual preset rotation is the no-code version.

**Current state (2026-10-07 nowcast):** EURUSD confirmed `high_volatility`, meanrev FRAGILE 51% → today is a **bad-regime** period; the B instance would carry most of the activity.

### 7.5 Character inputs from `profile.v1`

| Input | Value | Use |
| --- | --- | --- |
| Regime history (H1) | ranging 46% · high_vol 26% · trends 28% | Expected time split G vs B |
| Monthly H1 board | meanrev MATCH 19/26 · FRAGILE 6/26, not clustered | Plan for ~1 bad month in 4 when setting the monthly burn budget |
| Event sensitivity | CPI 1.53 × ATR · central bank 1.22 × ATR | Widen SL / B-size around these events instead of skipping |
| Peers | GBPUSD ρ +0.84 · USDJPY −0.59 | GBPUSD BMRG is not diversification; only weakly correlated pairs add independent n |
| ATR percentile 30d | 100 (Oct) | Re-derive the ATR 74 split monthly from ATR percentiles, not a fixed point value |

### 7.6 Scoring loop

1. Tester runs per instance (distinct magics) → blotter.
2. Aggregate grid legs into **one event per basket** (framework §1.3), else WR is inflated.
3. Regime join (§7.2) → cell table.
4. Stage 3 block-bootstrap Monte Carlo (MC-2 / MC-3) at candidate `f` → pick `f` maximising median G within the §1 mandate.
5. Monthly: refresh regime audit + Kelly at current W-window; rotate presets.

---

## 8. Test plan (next)

Superseded by the offline result (§0). Approaches A–D are not taken to the Tester.

### Tester instances (EURUSD M15 · every tick · currency · hedging · deposit 5,000)

| Input | PE-1 session grid (no skips) | PE-2 off-session fade-confirm | PE-3 session grid, skip Tue |
| --- | --- | --- | --- |
| Magic | 26103001 | 26103002 | 26103003 |
| BBPeriod / BBDev | 20 / 2.0 | 20 / 2.8 | 20 / 2.0 |
| MaxLevels / MaxEntries / LevelStepSigma | 3 / 3 / 0.5 | 1 / 1 / — | 3 / 3 / 0.5 |
| SL / TP points | 385 / **770** (§0.1) | 770 / 770 | 385 / **770** (§0.1) |
| UseFadeConfirm | false | **true** (MaxBars 3, InsideMid true) | false |
| LotMode / RiskPercent per leg | Risk% / **1.33** | Risk% / **1.33** | Risk% / **1.33** |
| Time filter (broker = UTC) | **10:00 → 18:00** (§0.2) | **18:00 → 10:00** (wraps midnight) | **10:00 → 18:00** |
| Weekdays | Mon–Fri | Mon–Fri | **Tue off** |
| ATR / BB-width regime | off | off | off |
| CooldownBars | 0 | 0 | 0 |
| MaxSpread | 30 | 30 | 30 |
| MaxExposurePct / MinFreeMarginPct / MaxBasketLossPct | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| EquityHaltPct | 50 | 50 | 50 |
| MaxDailyLossPct / MaxDailyEntries / MaxLossStreak | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| MaxLot | 50 | 50 | 50 |
| AOS | off | off | off |

PE-1 + PE-2 together = the no-skip split book (4% per basket). PE-3 alone = the skip-Tue comparison. With TP 2× keep PE-3 at 4% per basket too (RiskPercent 1.33), since Tuesday was only weakly negative for the grid in §0.1. The default `MaxBasketLossPct = 3` would block grid adds, so it must be 0.

| Step | Deliverable | Accept |
| --- | --- | --- |
| 1 | Run PE-1, PE-2, PE-3 on 2025.01.01 → 2026.10.07 | Logs per magic |
| 2 | Score per basket event (legs grouped) + monthly return + MaxDD | E_N within ±0.03 of §0; same sign |
| 3 | Re-run offline MC at blotter E_N / variance | Chosen f still meets §1 |
| 4 | Regime + session join on the blotter (§7.2) | Confirm Tuesday and session cells |

---

## 9. Explicit non-claims

- Probe and Kelly numbers are design priors, not a blotter verdict.
- Small-n monthly joins (§7.1) are hypotheses.
- Removing the session filter has historically pushed EURUSD M15 WR below BWR (`BMRG_M15_chart_preset.md` §3), and the offline test confirms it (§0). Off-session hours only run the small fade-confirm instance.
- Offline equity is closed-basket; floating DD inside open grid baskets is larger. No swap modelled. Server-time offset is assumed.
- Fit tags and monthly boards are research context, not execution signals or profit claims.
