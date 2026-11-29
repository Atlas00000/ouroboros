# US500 research dossier

YWO ticker **`SPX500`** (`Indices\SPX500`): S&P 500 cash-index CFD, 1 lot = 1 USD per point, min 0.1 lot, spread 0.54–0.74, server clock UTC+0 since 2025-06-18 (older history stamped UTC+2/+3, different feed).

| File | Contents |
| --- | --- |
| [`CycleORB_M5_chart_preset.md`](./CycleORB_M5_chart_preset.md) | CycleORB v1.06 M5 ~6m chart preset (NY 10:00+60 ORB, 2R, D1 trend side + range/ATR band) — RESEARCH, G0/G2/G4 fail |
| [`cycleorb_m5_6m_review.json`](./cycleorb_m5_6m_review.json) | CycleORB sweep summary (193,536 variants; top variants positive in tip, back and long windows) |
| [`_cycleorb_focus.csv`](./_cycleorb_focus.csv) | Entry-end × exit × band × target focus grid around the candidate |
| [`cycleorb_m5_6m_audit.json`](./cycleorb_m5_6m_audit.json) · [`cycleorb_walkforward.json`](./cycleorb_walkforward.json) | Candidate deep-dive (perturbation, regime cells, Kelly, MC-2/MC-3) · G2 walk-forward |
| `_cycleorb_us500_m5_6m_review.py` | Offline M1 mirror of the EA + sweep / detail / walk-forward (`check` mode verifies the clock re-stamp) |
| `_us500_m1d1.pkl` | Cached MT5 M1 + D1 bars, 2023-01-03 → 2026-11-03 |

**MT5 presets:** `Experts/CycleORB/Presets/CycleORB-M5-US500-6M-NY_chart.set` · Tester `Profiles/Tester/ORB/CycleORB-M5-US500-6M-NY.set` · tester configs `Experts/CycleORB/tester/run_v106_US500_NY_*.ini`
