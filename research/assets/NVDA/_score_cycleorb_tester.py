"""Score CycleORB v1.04 Strategy Tester journals (NVDA, New York expansion-open preset) against the unified framework.

One position per day -> one trade event. 1R = lots x |requested entry - initial SL| (from the PLACE line);
pnl_R = price move x filled volume / (lots x stop distance). Tester P&L already includes the real-tick spread.
A framework default prior (section 4.1: 0.5 x spread slippage per market-order leg) is applied on top as Leak,
using the range-window spread from the RANGE line. Leak is in AL units (see score() in the review script).

Usage: py -3.12 research/assets/NVDA/_score_cycleorb_tester.py
"""

from __future__ import annotations

import json
import re
import sys
from math import comb
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from _cycleorb_nvda_m5_6m_review import POINT, monte_carlo, score  # noqa: E402

TESTER = Path(
    r"C:\Users\emili\AppData\Roaming\MetaQuotes\Terminal\D0E8209F77C8CF37AD8BF550E51FF075"
    r"\MQL5\Experts\CycleORB\tester"
)
RUNS = {w: TESTER / f"run_v105_NVDA_NY_{w}_journal.log" for w in ("2026MayOct", "2026Feb_2026Oct")}
TIP_START = pd.Timestamp("2026-05-01")
OUT = Path(__file__).with_name("cycleorb_tester_score.json")

TS = r"(\d{4}\.\d{2}\.\d{2} \d{2}:\d{2}:\d{2})"
RX_RANGE = re.compile(r"RANGE NY .* spread=([\d.]+)pt")
RX_PLACE = re.compile(TS + r".*PLACE (BUY|SELL)_STOP lots=([\d.]+) @([\d.]+) sl=([\d.]+) tp=([\d.]+)")
RX_DEAL = re.compile(TS + r"\s+deal #\d+ (buy|sell) ([\d.]+) NVDA at ([\d.]+) done")
RX_KIND = re.compile(r"(take profit triggered|stop loss triggered|CLOSE position .*\((.*)\))")
RX_CYCLE = re.compile(r"CYCLE_(?:END|PARTIAL) (\d{6}) capital=([\d.]+) realized=(-?[\d.]+).*pnl=(-?[\d.]+)%")
RX_SKIP = re.compile(r"SKIP NY .*\(([^)]*)\)\s*$|SKIP NY: (.*)")


def parse(path: Path) -> tuple[pd.DataFrame, dict]:
    places: dict[str, dict] = {}
    trades, cycles, skips = [], [], {}
    tp_lt_sl, spread_pts = 0, 0.0
    open_pos, last_kind = None, None
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if m := RX_RANGE.search(line):
            spread_pts = float(m.group(1))
            continue
        if m := RX_PLACE.search(line):
            side, lots, px, sl, tp = m.group(2), *map(float, m.group(3, 4, 5, 6))
            tp_lt_sl += abs(tp - px) < abs(px - sl)
            places[side] = {"lots": lots, "price": px, "sl": sl, "tp": tp, "spread": spread_pts * POINT}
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
                dist = abs(o["price"] - o["sl"])
                legs = 1 if last_kind == "TP" else 2
                trades.append({
                    "open": o["open"], "close": t, "side": o["side"], "risk_pts": dist / POINT,
                    "entry_slip_pts": (o["entry"] - o["price"]) * o["side"] / POINT,
                    "R": (px - o["entry"]) * o["side"] * vol / (o["lots"] * dist),
                    "c_R": (0.5 * o["spread"] * legs) / dist,
                    "exit": last_kind or "TIME",  # EA logs "CLOSE ... (NY time exit)" after the closing deal
                })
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


def gate_g1(df: pd.DataFrame, iters: int = 10_000, seed: int = 11) -> dict:
    """Framework G1 (section 7.1): EF > M, one-sided binomial WR > BWR + Leak, bootstrap lower bound of R."""
    gross, c = df["R"].to_numpy(float), df["c_R"].to_numpy(float)
    s = score(gross, c)
    wins, n = int((gross > 0).sum()), int((gross != 0).sum())
    p0 = s["BWR"] + s["Leak_pp"] / 100
    p_value = sum(comb(n, k) * p0 ** k * (1 - p0) ** (n - k) for k in range(wins, n + 1))
    rng = np.random.default_rng(seed)
    rs = []
    for _ in range(iters):
        x = gross[rng.integers(0, gross.size, gross.size)]
        w, lo = x[x > 0], x[x < 0]
        if w.size and lo.size:
            rs.append(w.mean() / -lo.mean())
    r_lo = float(np.percentile(rs, 2.5))
    bwr_lo = 1 / (1 + r_lo)
    wr_minus_leak = s["WR"] - s["Leak_pp"] / 100
    return {
        "EF_pp": s["EF_pp"], "M_pp": float(s["M_pp"]), "ef_gt_m": bool(s["EF_pp"] > s["M_pp"]),
        "binomial_p": round(p_value, 4), "binomial_pass": bool(p_value < 0.05),
        "R_boot_lo95": round(r_lo, 3), "BWR_at_R_lo": round(bwr_lo, 4), "WR_minus_Leak": round(wr_minus_leak, 4),
        "bootstrap_pass": bool(bwr_lo < wr_minus_leak),
        "pass": bool(s["EF_pp"] > s["M_pp"] and p_value < 0.05 and bwr_lo < wr_minus_leak),
    }


def framework(df: pd.DataFrame) -> dict:
    gross, c = df["R"].to_numpy(float), df["c_R"].to_numpy(float)
    tester_only = score(gross, np.zeros_like(c))
    return {"with_slippage_prior": score(gross, c),
            "tester_only": {k: tester_only[k] for k in ("n", "WR", "R", "BWR", "BM_pp", "E_N", "EF_pp", "M_pp", "zone", "net_R", "PF_net")}}


def main() -> int:
    result = {}
    for name, path in RUNS.items():
        if not path.exists():
            print("missing", path)
            continue
        df, meta = parse(path)
        windows = {"all": df}
        if df["open"].min() < TIP_START:
            windows = {"back": df[df["open"] < TIP_START], "tip": df[df["open"] >= TIP_START], "all": df}
        months = df.groupby("month")["R"].sum()
        net = (df["R"] - df["c_R"]).to_numpy(float)
        result[name] = {
            "journal": str(path), **meta, "trades": len(df),
            "exits": df["exit"].value_counts().to_dict(),
            "median_risk_pts": round(float(df["risk_pts"].median()), 1),
            "mean_entry_slip_pts": round(float(df["entry_slip_pts"].mean()), 2),
            "windows": {k: framework(v) for k, v in windows.items() if len(v)},
            "monthly_R": {k: round(float(v), 2) for k, v in months.items()},
            "months_positive": f"{int((months > 0).sum())}/{len(months)}",
            "kelly_cont": round(float(net.mean() / net.std(ddof=1) ** 2), 4),
            "mc2": [monte_carlo(net, f, len(months)) for f in (0.01, 0.015, 0.02)],
            "g1": {k: gate_g1(v) for k, v in windows.items() if len(v)},
        }
    OUT.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    for name, r in result.items():
        print(f"\n=== {name}: trades {r['trades']} exits {r['exits']} TP<SL emitted {r['tp_lt_sl_emitted']} "
              f"months+ {r['months_positive']} median risk {r['median_risk_pts']}pt slip {r['mean_entry_slip_pts']}pt")
        print("skips", r["skips"])
        for w, s in r["windows"].items():
            print(f"  {w:<5} prior {s['with_slippage_prior']}\n        tester-only {s['tester_only']}")
        print("  monthly R:", r["monthly_R"])
        print("  cycle pnl%:", [(c["month"], c["pnl_pct"]) for c in r["cycles"]])
        print("  kelly", r["kelly_cont"], "MC-2", r["mc2"])
        for w, g in r["g1"].items():
            print(f"  G1 {w:<5} {g}")
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
