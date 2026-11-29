# CycleORB M5 UK100 ~6M — Chart Preset (London cash-open ORB, regime-filtered)

**Status:** RESEARCH · expectancy, win rate and payoff are positive in both windows, and TP is never shorter than SL · full-sample EF beats its uncertainty margin · **not production-worthy: n = 94 is below the framework's 100-event floor** (broker M1 starts 2025-12-17)  
**EA:** CycleORB **v1.06** — `MQL5/Experts/CycleORB/CycleORB.mq5`  
**Preset (chart):** `MQL5/Experts/CycleORB/Presets/CycleORB-M5-UK100-6M-LON_chart.set` · magic **26110801** (London setup; New York and Tokyo off)  
**Preset (tester):** `MQL5/Profiles/Tester/ORB/CycleORB-M5-UK100-6M-LON.set` (identical)  
**Framework:** `docs/framework/unified_edge_framework.md` v1.0  
**Evidence:** [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) · [`_cycleorb_sweep.csv`](./_cycleorb_sweep.csv) · [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) — script `_cycleorb_uk100_m5_6m_review.py`

| Field | Value |
| --- | --- |
| Class | Opening-range breakout, OCO stop orders, fixed RR, one trade per day, time exit |
| Symbol / chart | UK100 (YWO ticker **`UK100`**, FTSE CFD, GBP) · **M5** (logic is time-based; the range is built from M1) |
| Window reviewed | **2026-05-01 → 2026-11-03** (tip, last six months) · back-check **2025-12-17 → 2026-04-30** (all broker M1 before the tip) |
| Setup | London only. LSE cash is 08:00–16:30 London |
| Range | **08:15–09:15 London** |
| Entries / exit | Unfilled orders cancelled **11:30 London** · **flat at 16:25 London** |
| Stop / target | Opposite range edge · **TP = 2.5 × stop distance** |
| Regime filters | Range **10–50 % of previous daily ATR(14)** **and** H1 ATR(20) percentile over 500 H1 bars **≥ 33** |
| Risk | **1 % of month-start balance per trade** (`InpMaxRiskPct=1`) |
| Clock | `InpServerTZ=1`, `InpServerFixedOffsetH=0` (YWO-Trade server = UTC+0) |

---

## 1. What the review found

Data: YWO `UK100` M1 with per-bar spread, 2025-12-17 → 2026-11-03 (298,582 bars). Cash-session spread is **120 points (1.20 index points)** from 08:00–16:00 London, 140 points after 17:00, and about 740 points overnight. The two largest M1 bursts are **08:00 London** (cash open) and **14:30 London** (US cash open).

77,616 variants (264 session geometries × range/ATR bands × cost caps × volatility floors × targets from 1.0R to 3.0R). A variant counted only when both windows had net expectancy above zero, win rate above the breakeven frontier, designed RR ≥ 1, and a functional mix (win rate 38–65 %, realised payoff ≥ 0.9).

1. **The unfiltered London breakout is flat to negative.** The best plain geometry (08:15 + 60 min, opposite stop, 2R, no band, no volatility floor) is +0.02R on the tip and −0.07R on the back-check.
2. **The edge is the same session once low volatility is removed.** Requiring H1 ATR percentile ≥ 33 (the framework's low-tercile line, not a fitted cutoff) is what turns the 08:15 first hour positive in both windows. Raising the floor to 50 still pays, with fewer trades. A daily-trend side filter starves the book (under 1 % of that family stays positive in both windows) and is off.
3. **Skip the opening print, hold to the cash close.** 15-minute ranges are the auction noise at 08:00. 60-minute ranges are the stable length. Starting at 08:15 beats 08:00 and 08:30. Flat at 12:00 gives the target away. Flat at 16:25, just before the 16:30 cash close, keeps the payoff. The 16:00 flat is the same region, a little more win rate and a little less payoff.
4. **The US-open breakout does not survive both windows.** New York 09:30 / 09:45 / 10:00 ranges are off.
5. **Payoff is not capped below the stop.** Targets from 1.75R to 3.0R are positive across the 08:15 + 60 min opposite-stop neighbourhood. 2.5R is the centre of that plateau (1.0R is the weak end: higher win rate, about half the expectancy).

---

## 2. Geometry and regime (framework Stage 0)

```text
never TP < SL      → TP = 2.5 × SL distance; EA refuses TargetR < 1 and skips any side whose TP distance < SL distance
RR (designed)      = 2.5
R (realised)       ≈ 1.79    (the 16:25 time exit closes about half the trades before TP or SL)
BWR = 1 / (1 + R)  ≈ 35.9 %
WR                 ≈ 54 %    → BM ≈ +18 pp
E_N                ≈ +0.51 R before costs, about +0.32 R after costs
```

| Piece | Choice | Why |
| --- | --- | --- |
| Range | 08:15–09:15 London | Skips the 08:00 auction print. This start has the highest share of variants positive in both windows |
| Stop | Opposite edge | Higher share of stable variants than a mid-range stop, and a win rate near 54 % rather than a low-win-rate 3R spike |
| Target | 2.5R | Inside 1.75R–3.0R, all positive on this geometry. 2.5R is the peak of that plateau, not a one-cell outlier |
| Range/ATR band | 10–50 % | Drops a dead open and an open that has already used half the day's range. The same geometry with no band is still positive (+0.17R tip, +0.24R back) |
| Vol filter | H1 ATR(20) percentile ≥ 33 | Without it this geometry is ~0. With the floor at 30 or 36 (the ±10 % neighbours) both windows stay positive |
| Both sides | On | Longs pay more (+0.51R) than shorts (+0.15R). Shorts are still positive, so the book is not cut to one side |
| Monthly cycle | Defaults, 1 % risk | Worst month is −3.2R, about −3 % at 1 % risk. Halt, flatten and ratchet never engage |

**Declared regime-filtered (framework §4.5):** trades only when the first hour is 10–50 % of the previous daily ATR and recent H1 volatility is at least the mid tercile.

---

## 3. Offline evidence

Mirror of the v1.06 order rules on M1 mid prices. Ambiguous bars count as a stop. Costs are the framework §4.1 defaults: entry spread + exit spread + 0.5 × spread slippage on each market leg. `UK100` is spread-only (`InpCommissionPoints=0`).

| Window | n | WR | R | BWR | BM | Leak | EF | M | Net R / trade | Zone |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Tip 2026-05 → 11-03 | 53 | 54.7 % | 1.79 | 35.8 % | +18.9 pp | 3.4 pp | +15.5 pp | 12.9 pp | **+0.320** | Robust |
| Back 2025-12 → 2026-04 | 41 | 53.7 % | 1.78 | 35.9 % | +17.7 pp | 3.5 pp | +14.2 pp | 14.6 pp | **+0.316** | Fragile (EF just under M) |
| All | 94 | 54.3 % | 1.79 | 35.9 % | +18.4 pp | 3.5 pp | **+14.9 pp** | 9.9 pp | **+0.318** | Robust |

Exits on the full sample: time 48 · SL 31 · TP 15. **TP distance below SL distance: 0.** Median stop ≈ 38 index points against a 1.20 cash spread, so cost is about 0.10R per trade. Profit factor after costs 1.77. Largest win +2.45R, largest loss −1.21R (under 2 % of gross profit).

Months, net R: Jan −2.4 · Feb +13.5 · Mar +5.0 · Apr −3.2 · May +5.5 · Jun +6.5 · Jul −0.6 · Aug −2.2 · Sep +6.4 · Oct +0.6 · Nov +0.8 (three sessions). **7 of 11 months positive.** February is twelve separate trades, not one outlier.

- **Perturbation:** range 54 / 66 min, buffer ±10 %, band edges ±10 %, cost cap ±10 %, target ±10 % (floor 1.0), vol floor ±10 % → **12/12 positive in both windows.** Weakest neighbour is the vol floor at 30 on the tip (+0.20R).
- **Cost stress:** EF +13.2 pp at ×1.5, +11.5 pp at ×2.0.
- **Regime cells with n ≥ 30:** high-vol/ranging BM positive, mid-vol/ranging BM positive → **BM_worst +15.3 pp**, concentration 41 % (limit 70 %).
- **Kelly:** continuous ≈ 18 %. Pessimistic binary Kelly (win rate shrunk by M) ≈ 13 %, so quarter–half Kelly is about 3–7 %. **1 % is below that band on purpose** — the sample is still under 100 events.
- **MC-2 block bootstrap, 5,000 paths, at 1 % risk:** median growth **+2.9 % per month**, P95 max drawdown **8.7 %**, probability of a −50 % ruin **0**.

Tuesday is the weak weekday (−0.22R per trade). It is not filtered. The sample per weekday is too small, and dropping a day would be a new rule fitted on the same ten months.

---

## 4. Framework verdict (v1.0)

Section 5.2: under 100 events, no gate verdict. This sample has 94.

| Gate | Result | Status |
| --- | --- | --- |
| Stage 0 | WR 54 % > BWR 36 % in both windows · E_N > 0 · designed RR 2.5 ≥ 1 · realised R ≈ 1.79 | **Holds on the sample** |
| G0 admissibility | n = 94 < 100, and far below 385 | **Fail** |
| G1 production gate | Not scored. Full-sample EF 14.9 pp > M 9.9 pp; the back window alone is 14.2 < 14.6 | **Not eligible** |
| G2 walk-forward | Four 6-month OOS folds do not fit in 10.5 months of broker history | **Not eligible** |
| G3 regime | BM_worst +15.3 pp · concentration 41 % · declared regime-filtered | **Would pass** |
| G4 Monte Carlo | f = 1 %: P95 MaxDD 8.7 % ≤ 25 %, median G > 0, P(ruin) 0 | **Would pass at 1 %** |
| G5 perturbation / cost | 12/12 neighbours positive in both windows · EF > 0 at cost ×1.5 and ×2.0 | **Would pass** |

**Verdict: NOT PRODUCTION-WORTHY (G0).** The preset is the centre of a region that stays positive when the range, the target, the buffer and the volatility floor each move 10 %. It is a chart preset for forward observation, not a production sign-off. The next evidence that can move G0 is live or tester trades on top of these 94, not another cut of the same ten months.

---

## 5. Design-not-restricted checklist

| # | Rule | This preset |
| ---: | --- | --- |
| 1 | Never TP < SL | TargetR 2.5. The EA refuses TargetR < 1 and skips any side whose TP distance is shorter than its SL distance. 0 violations in the mirror |
| 2 | Designed RR ≥ 1 | 2.5 |
| 3 | Win rate clears the breakeven rate | 53.7–54.7 % vs BWR ≈ 35.9 % |
| 4 | Payoff is not crushed to buy win rate | Realised R ≈ 1.79. The 1.0R target on the same trades earns about half as much |
| 5 | Not a low-win-rate lottery | WR ≈ 54 %, 15 of 94 trades reach the 2.5R target, 31 stop out, 48 exit on time |
| 6 | Edge is not the monthly cycle | Worst month −3.2R. At 1 % risk the halt and ratchet never arm |
| 7 | Filters select a regime, they do not empty the book | About 8 trades / month. The same session with no volatility floor is the one that goes flat |
| 8 | Regime filter is declared | Range 10–50 % of daily ATR, and H1 volatility percentile ≥ 33 |

---

## 6. Load path

1. Compile `Experts\CycleORB\CycleORB.mq5` (v1.06). Expect 0 errors, 0 warnings.
2. Open a **UK100 M5** chart on a hedging account.
3. Attach `CycleORB`, Inputs → Load → `Experts\CycleORB\Presets\CycleORB-M5-UK100-6M-LON_chart.set`.
4. Journal: `Clock ... server offset now +0h` · `Init OK UK100 | magics LON=26110801 ... TP=2.5R | volpct>=33.0`. A `WARNING built and defaulted for EURUSD` line is expected. `WARNING server offset mismatch` means the broker is not UTC+0; set `InpServerFixedOffsetH`.
5. Each cash day at 09:15 London: `RANGE LON ...` and two `PLACE` lines, or `SKIP LON ... (range/ATR outside band)` / `volpct=.. (H1 vol below regime floor)`.

**Tester (terminal must be closed):** `tester\run_v106_UK100_LON_2026MayNov.ini` and `tester\run_v106_UK100_LON_2025Dec_2026Nov.ini`. These were not run for this review; the terminal was in use. The numbers above are the M1 mirror.

---

## 7. Limitations

- Broker M1 starts 2025-12-17. There is no 2023–2025 confirmation sample.
- The Strategy Tester has not replayed this preset yet. Treat the mirror as the research record until a real-tick run agrees.
- November 2026 in the tip is three sessions (+0.8R). Dropping them does not flip the tip.
- Research only. Not a production allocation.
