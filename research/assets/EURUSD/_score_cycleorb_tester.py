"""Score CycleORB v1.02 / v1.03 Strategy Tester journals (EURUSD, NY preset) against the unified framework.

v1.02 measured spread on the live tick at range end (often a US data-release spike);
v1.03 uses the range-window average M1 spread for the cost filter and entry buffer.

One position per day -> one trade event. 1R = lots x |requested entry - initial SL| (from the PLACE line).
Tester P&L already includes the spread; the Ouroboros 20-pt round-turn prior is applied on top as Leak
(conservative, same convention as the other EURUSD scorecards).

Usage: py -3.12 research/assets/EURUSD/_score_cycleorb_v102.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "server" / "scripts"))
from cycleorb_eurusd_m5_6m_audit import COST_RT_PTS, POINT, score

TESTER = Path(
    r"C:\Users\emili\AppData\Roaming\MetaQuotes\Terminal\D0E8209F77C8CF37AD8BF550E51FF075"
    r"\MQL5\Experts\CycleORB\tester"
)
RUNS = {
    f"{v}_{w}": TESTER / f"run_{v}_NY6M_{w}_journal.log"
    for v in ("v102", "v103")
    for w in ("2026MayOct", "2024Nov_2026Oct")
}
TIP_START = pd.Timestamp("2026-05-01")
REAL_TICKS_FROM = pd.Timestamp("2025-06-04")
CONTRACT = 100_000
OUT = Path(__file__).with_name("cycleorb_tester_score.json")

TS = r"(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2})"
RX_PLACE = re.compile(TS + r".*PLACE (BUY|SELL)_STOP lots=([\d.]+) @([\d.]+) sl=([\d.]+) tp=([\d.]+)")
RX_DEAL = re.compile(TS + r"\s+deal #\d+ (buy|sell) ([\d.]+) EURUSD at ([\d.]+) done")
RX_KIND = re.compile(r"(take profit triggered|stop loss triggered|CLOSE position .*\((.*)\))")
RX_CYCLE = re.compile(r"CYCLE_(?:END|PARTIAL) (\d{6}) capital=([\d.]+) realized=(-?[\d.]+).*pnl=(-?[\d.]+)%")
RX_SKIP = re.compile(r"SKIP NY .*\((.*)\)|SKIP NY: (.*)")


def parse(path: Path) -> tuple[pd.DataFrame, dict]:
    places: dict[str, dict] = {}
    trades, cycles, skips = [], [], {}
    tp_lt_sl = 0
    open_pos, last_kind = None, None
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if m := RX_PLACE.search(line):
            side, lots, px, sl, tp = m.group(2), *map(float, m.group(3, 4, 5, 6))
            tp_lt_sl += abs(tp - px) < abs(px - sl)
            places[side] = {"lots": lots, "price": px, "sl": sl, "tp": tp}
            continue
        if m := RX_KIND.search(line):
            last_kind = "TP" if "take profit" in m.group(1) else "SL" if "stop loss" in m.group(1) else m.group(2)
            continue
        if m := RX_DEAL.search(line):
            t, side, vol, px = pd.Timestamp(m.group(1).replace(".", "-")), m.group(2), float(m.group(3)), float(m.group(4))
            if open_pos is None:
                p = places[side.upper()]
                open_pos = {"open": t, "side": 1 if side == "buy" else -1, "vol": vol, "entry": px, **p}
                last_kind = None
            else:
                o = open_pos
                risk_ccy = o["lots"] * abs(o["price"] - o["sl"]) * CONTRACT
                pnl = (px - o["entry"]) * o["side"] * vol * CONTRACT
                trades.append(
                    {
                        "open": o["open"],
                        "close": t,
                        "side": o["side"],
                        "risk_pts": abs(o["price"] - o["sl"]) / POINT,
                        "entry_slip_pts": (o["entry"] - o["price"]) * o["side"] / POINT,
                        "R": pnl / risk_ccy,
                        "c_R": COST_RT_PTS * POINT / abs(o["price"] - o["sl"]),
                        "exit": last_kind or "other",
                    }
                )
                open_pos = None
            continue
        if m := RX_CYCLE.search(line):
            cycles.append({"month": m.group(1), "pnl_pct": float(m.group(4))})
            continue
        if m := RX_SKIP.search(line):
            why = m.group(1) or m.group(2)
            why = "cycle/last day" if "cycle" in why or "last trading day" in why else why
            skips[why] = skips.get(why, 0) + 1
    df = pd.DataFrame(trades)
    df["month"] = df["open"].dt.strftime("%Y-%m")
    return df, {"tp_lt_sl_emitted": int(tp_lt_sl), "cycles": cycles, "skips": skips}


def framework(df: pd.DataFrame) -> dict:
    gross, c = df["R"].to_numpy(float), df["c_R"].to_numpy(float)
    return {
        "with_20pt_leak": score(gross, c),
        "tester_only": {k: v for k, v in score(gross, np.zeros_like(c)).items() if k in ("EF_pp", "zone", "mean_net_R", "PF_net")},
    }


def main() -> int:
    result = {}
    for name, path in RUNS.items():
        df, meta = parse(path)
        windows = {"all": df}
        if df["open"].min() < TIP_START:
            windows = {
                "back_generated_ticks": df[df["open"] < REAL_TICKS_FROM],
                "back_real_ticks": df[(df["open"] >= REAL_TICKS_FROM) & (df["open"] < TIP_START)],
                "tip": df[df["open"] >= TIP_START],
                "all": df,
            }
        months = df.groupby("month")["R"].sum()
        result[name] = {
            "journal": str(path),
            **meta,
            "trades": len(df),
            "exits": df["exit"].value_counts().to_dict(),
            "median_risk_pts": round(float(df["risk_pts"].median()), 1),
            "mean_entry_slip_pts": round(float(df["entry_slip_pts"].mean()), 2),
            "windows": {k: framework(v) for k, v in windows.items() if len(v)},
            "monthly_R": {k: round(float(v), 2) for k, v in months.items()},
            "months_positive": f"{int((months > 0).sum())}/{len(months)}",
        }
    OUT.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    for name, r in result.items():
        print(f"\n=== {name}: trades {r['trades']} exits {r['exits']} TP<SL emitted {r['tp_lt_sl_emitted']} "
              f"months+ {r['months_positive']} median risk {r['median_risk_pts']}pt slip {r['mean_entry_slip_pts']}pt")
        print("skips", r["skips"])
        for w, s in r["windows"].items():
            print(f"  {w:<22} {s['with_20pt_leak']}  tester-only {s['tester_only']}")
        print("  cycle pnl%:", [(c["month"], c["pnl_pct"]) for c in r["cycles"]])
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
