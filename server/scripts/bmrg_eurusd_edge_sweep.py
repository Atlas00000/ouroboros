"""EURUSD Profit Extractor — per-trade edge sweep (offline, research only).

One lever at a time against the session-grid baseline, scored in-sample on 2025
and out-of-sample on 2026. A variant only counts when it beats the baseline in both.

Usage (from repo root):
  py -3.12 server/scripts/bmrg_eurusd_edge_sweep.py
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bmrg_eurusd_profit_extractor_sim import (  # noqa: E402
    REPO,
    Sleeve,
    _ns,
    indicators,
    load_data,
    resample,
    simulate,
    stats,
)

OOS_START = pd.Timestamp("2026-01-01", tz="UTC")
OUT_PATH = REPO / "research" / "assets" / "EURUSD" / "edge_sweep_offline.json"

BASE = Sleeve(
    "BASE", "BASE", "M15", 2.0, 385, 480, max_levels=3, step_sigma=0.5, session=(12, 20)
)


def variants(bbw_q: dict[str, float]) -> list[tuple[str, str, Sleeve]]:
    v: list[tuple[str, str, Sleeve]] = [("base", "baseline", BASE)]

    # Test 1 — cost × stop scale
    for cost in (10, 15, 20, 30):
        for sl, tp in ((385, 480), (600, 750), (800, 1000)):
            v.append(("t1_cost", f"cost{cost}_sl{sl}", replace(BASE, cost_pts=cost, sl_pts=sl, tp_pts=tp)))

    # Test 2 — fade confirm on the first leg + grid adds
    for dev in (2.2, 2.5, 2.8):
        v.append(("t2_confirm", f"fc_grid_{dev}", replace(BASE, bb_dev=dev, fade_confirm=True)))
        v.append(("t2_confirm", f"nofc_grid_{dev}", replace(BASE, bb_dev=dev)))

    # Test 3 — anti-drift vs session open
    for r in (0.5, 1.0, 1.5):
        v.append(("t3_drift", f"drift{r}_block", replace(BASE, drift_r=r, drift_mode="block")))
        v.append(("t3_drift", f"drift{r}_third", replace(BASE, drift_r=r, drift_mode="downsize")))

    # Test 4 — exits: fixed TP multiple, ATR-scaled SL/TP
    for m in (1.0, 1.25, 1.5, 2.0):
        v.append(("t4_exits", f"tp{m}x", replace(BASE, tp_pts=int(round(385 * m / 5) * 5))))
    for k in (5.0, 6.5, 8.0):
        v.append(("t4_exits", f"atr_sl{k}_tp{k * 1.25:.2f}",
                  replace(BASE, sl_atr=k, tp_atr=k * 1.25)))

    # Test 5 — signal: BB period, minimum band width
    v.append(("t5_signal", "bb30", replace(BASE, bb_period=30)))
    for q, val in bbw_q.items():
        v.append(("t5_signal", f"bbw_min_{q}", replace(BASE, bbw_min=val)))
    return v


def split_stats(ev: pd.DataFrame) -> dict:
    if ev.empty:
        return {"IS": {"n": 0}, "OOS": {"n": 0}}
    x = ev["pnl_R"] * ev["weight"]
    is_mask = ev["open_ts"] < OOS_START
    return {"IS": stats(x[is_mask].to_numpy()), "OOS": stats(x[~is_mask].to_numpy())}


def cells(ev: pd.DataFrame, key: str) -> list[dict]:
    out = []
    for (k, oos), g in ev.groupby([key, ev["open_ts"] >= OOS_START]):
        r = (g["pnl_R"] * g["weight"]).to_numpy()
        out.append({key: int(k), "period": "OOS" if oos else "IS", "n": len(r),
                    "mean_R": round(float(r.mean()), 3)})
    return out


def main() -> int:
    data = load_data(refresh=False)
    m1 = data["M1"].sort_values("ts").reset_index(drop=True)
    m1_arr = {
        "ts": _ns(m1["ts"]),
        "open": m1["open"].to_numpy(),
        "high": m1["high"].to_numpy(),
        "low": m1["low"].to_numpy(),
    }
    bars = resample(m1, "15min")
    ind_cache = {p: indicators(bars, p) for p in (20, 30)}

    mid, sd, _ = ind_cache[20]
    bbw = 200.0 * 2.0 * sd / np.abs(mid)
    bbw = bbw[~np.isnan(bbw)]
    bbw_q = {f"p{int(q * 100)}": round(float(np.quantile(bbw, q)), 4) for q in (0.1, 0.25, 0.4)}

    rows = []
    base_ev = None
    for test, label, sl in variants(bbw_q):
        ev = pd.DataFrame(simulate(sl, bars, ind_cache[sl.bb_period], m1_arr))
        if not ev.empty:
            ev["open_ts"] = pd.to_datetime(ev["open_ns"], utc=True)
        if label == "baseline":
            base_ev = ev
        s = split_stats(ev)
        rows.append({"test": test, "variant": label, "config": asdict(sl), **s})

    base = rows[0]
    for r in rows:
        beat = all(
            r[p].get("mean_R") is not None and r[p]["mean_R"] > base[p]["mean_R"]
            for p in ("IS", "OOS")
        )
        r["beats_base_IS_and_OOS"] = beat

    out = {
        "generated_at": datetime.now(UTC).isoformat(),
        "baseline": asdict(BASE),
        "IS": "2025-01-01 → 2025-12-31",
        "OOS": f"{OOS_START.date()} → data end",
        "bbw_quantiles_pct": bbw_q,
        "rows": rows,
        "base_hour_cells": cells(base_ev, "srv_hour"),
        "base_dow_cells": cells(base_ev, "srv_dow"),
        "notes": [
            "mean_R = net basket R (cost included) × weight; basket 1R = MaxLevels × SL.",
            "ATR-scaled SL/TP and BB-width min on the first entry need EA support to deploy "
            "(ATR SL/TP: code change; BBw min: existing input).",
        ],
    }
    OUT_PATH.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")

    print(f"wrote {OUT_PATH}")
    print(f"{'test':11s} {'variant':22s} {'n_IS':>5s} {'mR_IS':>7s} {'kIS':>6s} {'n_OOS':>5s} "
          f"{'mR_OOS':>7s} {'kOOS':>6s}  beats")
    for r in rows:
        i, o = r["IS"], r["OOS"]
        print(
            f"{r['test']:11s} {r['variant']:22s} {i.get('n', 0):5d} {i.get('mean_R', float('nan')):7.3f} "
            f"{(i.get('kelly_f') or float('nan')):6.3f} {o.get('n', 0):5d} "
            f"{o.get('mean_R', float('nan')):7.3f} {(o.get('kelly_f') or float('nan')):6.3f}  "
            f"{'YES' if r['beats_base_IS_and_OOS'] else ''}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
