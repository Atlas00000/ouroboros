"""CycleORB JP225 (YWO `JPN225`) preset — offline monthly test, M1 mirror of the EA (same logic as the 6-month review).

Preset = CANDIDATE in _cycleorb_jp225_m5_6m_review.py (= Presets/CycleORB-M5-JP225-6M-TKY_chart.set).
Per month: trades, WR, exits, gross / net R after framework section 4.1 default costs, and month P&L % at the preset's 1 %
risk (InpMaxRiskPct=1 caps risk below budget/8, so month % = net R x 1 % of month-start capital; cycle guards never engage).

Usage: py -3.12 research/assets/JP225/_cycleorb_jp225_monthly.py [YYYY-MM-DD from] [YYYY-MM-DD to, exclusive] [--refresh]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from _cycleorb_jp225_m5_6m_review import CANDIDATE, daily_ctx, ev, h1_ctx, load, simulate, trades  # noqa: E402

RISK_PCT = 1.0
HERE = Path(__file__).parent


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]  # load() reads --refresh itself
    frm = pd.Timestamp(args[0] if args else "2026-01-01", tz="UTC")
    to = pd.Timestamp(args[1] if len(args) > 1 else "2026-11-01", tz="UTC")
    c = CANDIDATE
    tr = c.target
    m1, d1 = load()
    df = simulate(m1, daily_ctx(d1), h1_ctx(m1), c.geom)
    t = trades(df, c.band, (frm, to), c.regime)
    days = df[(df["ts"] >= frm) & (df["ts"] < to)]

    rows = []
    for month in pd.period_range(frm, to - pd.Timedelta(days=1), freq="M").strftime("%Y-%m"):
        g = t[t["month"] == month]
        net = (g[f"R{tr}"] - g[f"C{tr}"]).to_numpy(float)
        k = g[f"K{tr}"].value_counts()
        rows.append({
            "month": month, "sessions": int((days["month"] == month).sum()), "trades": len(g),
            "WR": round(float((g[f"R{tr}"] > 0).mean()), 3) if len(g) else None,
            "TP": int(k.get("TP", 0)), "SL": int(k.get("SL", 0)), "TIME": int(k.get("TIME", 0)),
            "gross_R": round(float(g[f"R{tr}"].sum()), 2), "net_R": round(float(net.sum()), 2),
            "pnl_pct": round(float(net.sum()) * RISK_PCT, 2),
        })
    mon = pd.DataFrame(rows)

    net_all = (t[f"R{tr}"] - t[f"C{tr}"]).to_numpy(float)
    eq = np.cumprod(1 + RISK_PCT / 100 * net_all)
    peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
    total = ev(t, tr)
    summary = {
        "preset": f"{c.geom.key} atr{c.band} {c.regime} TR{tr}", "window": [str(frm.date()), str(to.date())],
        "framework": total, "months_positive": int((mon["net_R"] > 0).sum()), "months": len(mon),
        "sum_pnl_pct_simple": round(float(mon["pnl_pct"].sum()), 2),
        "compounded_pct": round(100 * (eq[-1] - 1), 2) if eq.size else 0.0,
        "max_dd_pct_trade_close": round(100 * float((1 - eq / peak).max()), 2) if eq.size else 0.0,
        "data_last_bar": str(m1.index.max()),
    }

    pd.set_option("display.width", 200)
    print(f"CycleORB JPN225 preset [{summary['preset']}]  {frm.date()} -> {to.date()}  (M1 data to {summary['data_last_bar']})\n")
    print(mon.to_string(index=False), "\n")
    print(f"total: n={total['n']} WR={100 * total['WR']:.1f}% R={total['R']:.2f} BWR={100 * total['BWR']:.1f}% "
          f"BM={total['BM_pp']:+.1f}pp Leak={total['Leak_pp']:.1f}pp EF={total['EF_pp']:+.1f}pp M={total['M_pp']:.1f}pp "
          f"zone={total['zone']} net={total['net_R']:+.3f}R/trade PF={total['PF_net']}")
    print(f"months positive {summary['months_positive']}/{summary['months']} | P&L at {RISK_PCT:g}% risk: "
          f"sum {summary['sum_pnl_pct_simple']:+.2f}%  compounded {summary['compounded_pct']:+.2f}%  "
          f"max DD (trade closes) {summary['max_dd_pct_trade_close']:.2f}%")
    out = HERE / f"cycleorb_monthly_{frm:%Y%m}_{(to - pd.Timedelta(days=1)):%Y%m}.json"
    out.write_text(json.dumps({"summary": summary, "months": rows}, indent=1, default=str), encoding="utf-8")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
