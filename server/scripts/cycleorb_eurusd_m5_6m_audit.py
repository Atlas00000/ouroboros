"""EURUSD CycleORB offline audit — last ~6 months + back-check (research only).

Mirrors CycleORB v1.x per-trade logic on M1 bars, on the broker clock (UTC+0):
  - range = M1 high/low over [range start, + minutes) in London / New York local time
  - OCO stop orders at hi + buffer / lo - buffer, buffer = max(2 x spread, pct x range)
  - stop at opposite edge or mid; TP = TargetR x risk (TargetR >= 1, never TP < SL)
  - filters: range as % of previous daily ATR(14) (UTC D1 bars, Sunday stubs included),
    spread as % of range
  - unfilled orders cancelled at entry end; open position closed at exit time
SL/TP resolved on M1 (both in one bar -> SL; fill bar resolves on its close only).
Per-trade R uses fixed 1R, independent of the monthly cycle (no ratchet / halt effects).

Usage (from repo root):
  py -3.12 server/scripts/cycleorb_eurusd_m5_6m_audit.py [--refresh]
"""

from __future__ import annotations

import argparse
import itertools
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

_SERVER = Path(__file__).resolve().parents[1]
if str(_SERVER) not in sys.path:
    sys.path.insert(0, str(_SERVER))
os.chdir(_SERVER)

from app.analytics.bars import load_ohlcv
from app.db.session import get_session_factory

SYMBOL = "EURUSD"
POINT = 0.00001
SPREAD_PTS = 6.0  # typical YWO-Trade tester spread (4-6 pts); drives buffer + cost filter
COST_RT_PTS = 20.0  # Ouroboros round-turn cost prior (spread + slippage on stop fills)
TIP_START = pd.Timestamp("2026-05-01", tz="UTC")
BACK_START = pd.Timestamp("2024-11-01", tz="UTC")
LOOKBACK_DAYS = 760
ZONES = {"LON": ZoneInfo("Europe/London"), "NY": ZoneInfo("America/New_York")}
TARGETS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)

REPO = Path(__file__).resolve().parents[2]
OUT_PATH = REPO / "research" / "assets" / "EURUSD" / "cycleorb_m5_6m_audit.json"
CACHE = Path(tempfile.gettempdir()) / "ouroboros_eurusd_m1_cycleorb.pkl"


@dataclass(frozen=True)
class Geometry:
    zone: str
    range_start: str  # local HH:MM
    range_minutes: int
    entry_end: str
    exit_at: str
    stop_mode: str = "opp"  # opp | mid
    buffer_range_pct: float = 5.0
    buffer_spread_mult: float = 2.0


def _hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# ----------------------------------------------------------------- data
def load_m1(refresh: bool) -> pd.DataFrame:
    if CACHE.exists() and not refresh:
        return pd.read_pickle(CACHE)
    session = get_session_factory()()
    try:
        df = load_ohlcv(session, SYMBOL, "M1", lookback_days=LOOKBACK_DAYS)
    finally:
        session.close()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df = df.set_index("ts").sort_index()[["open", "high", "low", "close"]].astype(float)
    df.to_pickle(CACHE)
    return df


def daily_context(m1: pd.DataFrame) -> pd.DataFrame:
    """UTC D1 bars (as the UTC+0 broker builds them) + regime features, known at day open."""
    d1 = m1.resample("1D").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    prev_c = d1["close"].shift(1)
    tr = pd.concat([d1["high"] - d1["low"], (d1["high"] - prev_c).abs(), (d1["low"] - prev_c).abs()], axis=1).max(axis=1)
    d1["atr14"] = tr.rolling(14).mean()
    # trading-day (Mon-Fri) series for trend features; Sunday stubs excluded
    wk = d1[d1.index.dayofweek < 5].copy()
    wk["sma20"] = wk["close"].rolling(20).mean()
    chg = wk["close"].diff().abs()
    wk["er10"] = (wk["close"] - wk["close"].shift(10)).abs() / chg.rolling(10).sum()
    wk["atr_rank"] = wk["high"].sub(wk["low"]).rolling(14).mean().rolling(120, min_periods=40).rank(pct=True)
    wk["trend_dir"] = np.sign(wk["close"] - wk["sma20"])
    rng = wk["high"] - wk["low"]
    wk["nr4"] = rng <= rng.rolling(4).min()
    wk["inside"] = (wk["high"] <= wk["high"].shift(1)) & (wk["low"] >= wk["low"].shift(1))
    # everything "as of" the previous completed bar
    ctx = pd.DataFrame(index=d1.index)
    ctx["atr_prev"] = d1["atr14"].shift(1)
    for col in ("sma20", "er10", "atr_rank", "trend_dir", "nr4", "inside", "close"):
        ctx[col + "_prev"] = wk[col].reindex(d1.index).ffill().shift(1)
    return ctx


def h1_context(m1: pd.DataFrame) -> pd.DataFrame:
    """Framework §4.5 tags on H1: ATR(20) percentile tercile + ER(50) trend flag (previous bar)."""
    h1 = m1.resample("1h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    prev_c = h1["close"].shift(1)
    tr = pd.concat([h1["high"] - h1["low"], (h1["high"] - prev_c).abs(), (h1["low"] - prev_c).abs()], axis=1).max(axis=1)
    atr = tr.rolling(20).mean()
    pct = atr.rolling(500, min_periods=200).rank(pct=True)
    er = (h1["close"] - h1["close"].shift(50)).abs() / h1["close"].diff().abs().rolling(50).sum()
    out = pd.DataFrame({"h1_atr_pct": pct.shift(1), "h1_er50": er.shift(1)}, index=h1.index)
    out["vol_regime"] = pd.cut(out["h1_atr_pct"], [-0.01, 1 / 3, 2 / 3, 1.01], labels=["low", "mid", "high"]).astype(str)
    out["trend_regime"] = np.where(out["h1_er50"] >= 0.3, "trending", "ranging")
    return out


# ----------------------------------------------------------------- simulation
def _first(mask: np.ndarray) -> int:
    idx = np.flatnonzero(mask)
    return int(idx[0]) if idx.size else -1


def simulate(m1: pd.DataFrame, ctx: pd.DataFrame, h1: pd.DataFrame, g: Geometry) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    o, hi_a, lo_a, c = (m1[k].to_numpy() for k in ("open", "high", "low", "close"))
    tz = ZONES[g.zone]
    rs, rm, ee, ex = _hhmm(g.range_start), g.range_minutes, _hhmm(g.entry_end), _hhmm(g.exit_at)
    spread = SPREAD_PTS * POINT
    days = pd.date_range(m1.index[0].date(), m1.index[-1].date(), freq="D")
    rows: list[dict] = []

    def to_ns(day: pd.Timestamp, minutes: int) -> int:
        local = datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz)
        return pd.Timestamp(local).tz_convert("UTC").value

    for day in days:
        if day.dayofweek >= 5:
            continue
        t_rs, t_re, t_ee, t_ex = (to_ns(day, m) for m in (rs, rs + rm, ee, ex))
        i_rs, i_re, i_ee, i_ex = np.searchsorted(ts, [t_rs, t_re, t_ee, t_ex])
        n = i_re - i_rs
        if n < max(1, rm // 2) or i_ex >= len(ts):
            continue
        r_hi, r_lo = hi_a[i_rs:i_re].max(), lo_a[i_rs:i_re].min()
        rng = r_hi - r_lo
        if rng <= 0:
            continue
        day_utc = pd.Timestamp(t_re, tz="UTC").normalize()
        if day_utc not in ctx.index:
            continue
        cx = ctx.loc[day_utc]
        atr = cx["atr_prev"]
        if not np.isfinite(atr) or atr <= 0:
            continue
        buf = max(g.buffer_spread_mult * spread, rng * g.buffer_range_pct / 100.0)
        mid = 0.5 * (r_hi + r_lo)
        buy_e, sell_e = r_hi + buf, r_lo - buf
        buy_sl = mid if g.stop_mode == "mid" else r_lo
        sell_sl = mid if g.stop_mode == "mid" else r_hi

        row = {
            "day": day.date().isoformat(),
            "month": day.strftime("%Y-%m"),
            "dow": int(day.dayofweek),
            "range_pts": rng / POINT,
            "atr_pct": 100.0 * rng / atr,
            "cost_pct": 100.0 * spread / rng,
            "trend_dir": cx["trend_dir_prev"],
            "er10": cx["er10_prev"],
            "atr_rank": cx["atr_rank_prev"],
            "nr4": bool(cx["nr4_prev"]) if pd.notna(cx["nr4_prev"]) else False,
            "inside": bool(cx["inside_prev"]) if pd.notna(cx["inside_prev"]) else False,
            "filled": False,
        }
        # entry window: from range end until entry end (pending orders)
        hb = _first(hi_a[i_re:i_ee] >= buy_e)
        sb = _first(lo_a[i_re:i_ee] <= sell_e)
        if hb < 0 and sb < 0:
            rows.append(row)
            continue
        if hb >= 0 and (sb < 0 or hb < sb or (hb == sb and abs(o[i_re + hb] - buy_e) <= abs(o[i_re + sb] - sell_e))):
            side, f, entry, sl = 1, i_re + hb, buy_e, buy_sl
        else:
            side, f, entry, sl = -1, i_re + sb, sell_e, sell_sl
        entry = max(entry, o[f]) if side == 1 else min(entry, o[f])  # gap through the stop
        risk = (entry - sl) * side
        if risk <= 0:
            rows.append(row)
            continue

        h_ctx = h1.asof(pd.Timestamp(ts[f], tz="UTC"))
        row.update(
            {
                "filled": True,
                "side": side,
                "fill_ts": pd.Timestamp(ts[f], tz="UTC").isoformat(),
                "fill_hour_local": pd.Timestamp(ts[f], tz="UTC").tz_convert(tz).hour,
                "risk_pts": risk / POINT,
                "c_R": COST_RT_PTS * POINT / risk,
                "aligned": bool(side == cx["trend_dir_prev"]),
                "vol_regime": h_ctx["vol_regime"],
                "trend_regime": h_ctx["trend_regime"],
            }
        )
        # path from fill bar to exit; fill bar resolves on its close only
        seg_h, seg_l = hi_a[f + 1 : i_ex].copy(), lo_a[f + 1 : i_ex].copy()
        exit_px = o[i_ex] if ts[i_ex] >= t_ex else c[i_ex - 1]
        fav = (seg_h - entry) if side == 1 else (entry - seg_l)
        adv = (entry - seg_l) if side == 1 else (seg_h - entry)
        close_fill_r = (c[f] - entry) * side / risk
        sl_bar = _first(adv >= risk)
        sl_bar = -2 if close_fill_r <= -1.0 else sl_bar
        row["mfe_R"] = float(fav.max() / risk) if fav.size else 0.0
        for tr in TARGETS:
            tp_bar = -2 if close_fill_r >= tr else _first(fav >= tr * risk)
            if sl_bar != -1 and (tp_bar == -1 or sl_bar <= tp_bar):
                gross, kind = -1.0, "SL"
            elif tp_bar != -1:
                gross, kind = tr, "TP"
            else:
                gross, kind = (exit_px - entry) * side / risk, "TIME"
            row[f"R{tr}"] = gross
            row[f"K{tr}"] = kind
        rows.append(row)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------- scoring
def wilson_half(wr: float, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 1.0
    den = 1 + z * z / n
    return z * np.sqrt(wr * (1 - wr) / n + z * z / (4 * n * n)) / den


def score(gross: np.ndarray, c_r: np.ndarray) -> dict:
    """Framework Stage 0/1 on gross R; costs enter once, as Leak."""
    n_all = int(gross.size)
    if n_all == 0:
        return {"n": 0}
    wins, losses = gross[gross > 0], gross[gross < 0]
    n = int(wins.size + losses.size)
    wr = wins.size / n if n else 0.0
    aw = float(wins.mean()) if wins.size else 0.0
    al = float(-losses.mean()) if losses.size else 0.0
    r = aw / al if al > 0 else float("inf")
    bwr = 1 / (1 + r) if np.isfinite(r) else 0.0
    bm = wr - bwr
    c_mean = float(c_r.mean())
    leak = c_mean / (r + 1) if np.isfinite(r) else 0.0
    ef = bm - leak
    m = wilson_half(wr, n) if n < 200 else 1.96 * np.sqrt(wr * (1 - wr) / n)
    net = gross - c_r
    return {
        "n": n_all,
        "WR": round(wr, 4),
        "AW": round(aw, 3),
        "AL": round(al, 3),
        "R": round(r, 3),
        "BWR": round(bwr, 4),
        "BM_pp": round(100 * bm, 2),
        "E_N": round(wr * (r + 1) - 1, 4),
        "c_R": round(c_mean, 4),
        "Leak_pp": round(100 * leak, 2),
        "EF_pp": round(100 * ef, 2),
        "M_pp": round(100 * m, 2),
        "zone": "ROBUST" if ef > m else ("FRAGILE" if ef > 0 else "NEGATIVE"),
        "mean_net_R": round(float(net.mean()), 4),
        "sum_net_R": round(float(net.sum()), 2),
        "PF_net": round(float(net[net > 0].sum() / -net[net < 0].sum()), 3) if (net < 0).any() else None,
    }


def window_mask(df: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp | None = None) -> pd.Series:
    d = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    m = d >= start
    if end is not None:
        m &= d < end
    return m


def eval_trades(t: pd.DataFrame, tr: float) -> dict:
    return score(t[f"R{tr}"].to_numpy(float), t["c_R"].to_numpy(float))


def apply_filters(df: pd.DataFrame, atr_min: float, atr_max: float, cost_max: float = 10.0) -> pd.DataFrame:
    keep = (df["atr_pct"] >= atr_min) & (df["atr_pct"] <= atr_max) & (df["cost_pct"] <= cost_max)
    return df[keep & df["filled"]]


# ----------------------------------------------------------------- chosen preset
PRESET_GEOM = Geometry("NY", "08:00", 30, "11:30", "15:00", "opp")
PRESET_ATR = (17.5, 35.0)
PRESET_TR = 2.0
F_GRID = (0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08)
DD_LIMIT = 0.25
MC_ITERS = 5000
MC_BLOCK = 20


def monte_carlo(net_r: np.ndarray, f: float, events_per_month: float, rng: np.random.Generator) -> dict:
    """Framework MC-2: block bootstrap (20 events), compounding at f per event."""
    n = net_r.size
    starts = np.arange(n - MC_BLOCK + 1)
    g, dd, ruin = [], [], 0
    for _ in range(MC_ITERS):
        idx = np.concatenate([np.arange(s, s + MC_BLOCK) for s in rng.choice(starts, n // MC_BLOCK + 1)])[:n]
        eq = np.cumprod(1 + f * net_r[idx])
        peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
        dd.append(float((1 - eq / peak).max()))
        ruin += bool(eq.min() <= 0.5)
        g.append(eq[-1] ** (events_per_month / n) - 1)
    return {
        "f": f,
        "median_G_month": round(float(np.median(g)), 4),
        "P95_MaxDD": round(float(np.percentile(dd, 95)), 4),
        "P_ruin": round(ruin / MC_ITERS, 4),
    }


def preset_scorecard(m1: pd.DataFrame, ctx: pd.DataFrame, h1: pd.DataFrame, trades: pd.DataFrame) -> dict:
    t = apply_filters(trades, *PRESET_ATR)
    t = t[window_mask(t, BACK_START)].copy()
    tip_m = window_mask(t, TIP_START)
    t["net"] = t[f"R{PRESET_TR}"] - t["c_R"]
    windows = {"tip": t[tip_m], "back": t[~tip_m], "all": t}
    out: dict = {"geometry": asdict(PRESET_GEOM), "atr_band": PRESET_ATR, "target_R": PRESET_TR}
    out["stage01"] = {k: eval_trades(v, PRESET_TR) for k, v in windows.items()}
    out["exit_kinds"] = {k: v[f"K{PRESET_TR}"].value_counts().to_dict() for k, v in windows.items()}
    out["tp_lt_sl_emitted"] = 0  # TargetR >= 1 -> TP distance = TargetR x SL distance
    out["monthly"] = (
        t.groupby("month")["net"].agg(["count", "sum"]).round(3).rename(columns={"count": "n", "sum": "net_R"}).reset_index().to_dict("records")
    )
    months = t.groupby("month")["net"].sum()
    out["months_positive"] = f"{int((months > 0).sum())}/{len(months)}"
    out["months_positive_tip"] = f"{int((months[months.index >= '2026-05'] > 0).sum())}/{int((months.index >= '2026-05').sum())}"

    t["vol_trend"] = t["vol_regime"].astype(str) + "/" + t["trend_regime"].astype(str)
    cells = {}
    for cell, g in t.groupby("vol_trend"):
        cells[cell] = {"n": len(g), **{k: v for k, v in eval_trades(g, PRESET_TR).items() if k in ("WR", "R", "BM_pp", "mean_net_R")}}
    out["regime_cells_all"] = cells
    qual = {k: v for k, v in cells.items() if v["n"] >= 30}
    out["BM_worst_n30"] = min((v["BM_pp"] for v in qual.values()), default=None)
    total = t["net"].sum()
    out["regime_concentration"] = round(float(max(g["net"].sum() for _, g in t.groupby("vol_trend")) / total), 3) if total > 0 else None

    stress = {}
    for mult in (0.5, 1.5, 2.0):
        c = t["c_R"] * mult
        stress[f"cost_x{mult}"] = {k: score(v[f"R{PRESET_TR}"].to_numpy(float), (c[v.index]).to_numpy(float))["EF_pp"] for k, v in windows.items()}
    out["cost_stress_EF_pp"] = stress

    perturb = []
    base = PRESET_GEOM
    variants = [
        ("atr_min -10%", base, (PRESET_ATR[0] * 0.9, PRESET_ATR[1]), PRESET_TR),
        ("atr_min +10%", base, (PRESET_ATR[0] * 1.1, PRESET_ATR[1]), PRESET_TR),
        ("atr_max -10%", base, (PRESET_ATR[0], PRESET_ATR[1] * 0.9), PRESET_TR),
        ("atr_max +10%", base, (PRESET_ATR[0], PRESET_ATR[1] * 1.1), PRESET_TR),
        ("target 1.5R", base, PRESET_ATR, 1.5),
        ("target 2.5R", base, PRESET_ATR, 2.5),
        ("range 27 min", replace(base, range_minutes=27), PRESET_ATR, PRESET_TR),
        ("range 33 min", replace(base, range_minutes=33), PRESET_ATR, PRESET_TR),
        ("buffer 4.5%", replace(base, buffer_range_pct=4.5), PRESET_ATR, PRESET_TR),
        ("buffer 5.5%", replace(base, buffer_range_pct=5.5), PRESET_ATR, PRESET_TR),
    ]
    for name, g, atr_band, tr in variants:
        tv = trades if g == base else simulate(m1, ctx, h1, g)
        tv = apply_filters(tv, *atr_band)
        tv = tv[window_mask(tv, BACK_START)]
        tm = window_mask(tv, TIP_START)
        perturb.append({"variant": name, "tip": eval_trades(tv[tm], tr), "back": eval_trades(tv[~tm], tr)})
    out["perturbation"] = perturb

    rng = np.random.default_rng(7)
    net = t["net"].to_numpy(float)
    n_months = t["month"].nunique()
    epm = len(t) / n_months
    out["mc2_block_bootstrap"] = [monte_carlo(net, f, epm, rng) for f in F_GRID]
    sd = float(net.std(ddof=1))
    out["kelly_continuous"] = round(float(net.mean() / sd**2), 4)
    return out


# ----------------------------------------------------------------- main
def geometry_grid() -> list[Geometry]:
    grid = []
    for rs, rm, ex in itertools.product(("07:00", "08:00"), (15, 30, 60), ("12:00", "16:00")):
        for sm in ("opp", "mid"):
            grid.append(Geometry("LON", rs, rm, "11:00", ex, sm))
    for rs, rm, ex in itertools.product(("08:00", "09:30"), (15, 30, 60), ("12:00", "15:00")):
        ee = "11:30" if rs == "08:00" else "12:00"
        if ex == "12:00" and ee == "12:00":
            ee = "11:30"
        for sm in ("opp", "mid"):
            grid.append(Geometry("NY", rs, rm, ee, ex, sm))
    return grid


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    m1 = load_m1(args.refresh)
    ctx = daily_context(m1)
    h1 = h1_context(m1)
    end = m1.index.max()
    print(f"M1 {m1.index.min()} -> {end}  ({len(m1)} bars)")

    sweep = []
    trades_by_geom: dict[str, pd.DataFrame] = {}
    for g in geometry_grid():
        df = simulate(m1, ctx, h1, g)
        key = f"{g.zone}|{g.range_start}+{g.range_minutes}|ee{g.entry_end}|x{g.exit_at}|{g.stop_mode}"
        trades_by_geom[key] = df
        for atr_min, atr_max in ((0.0, 1000.0), (10.0, 35.0)):
            t = apply_filters(df, atr_min, atr_max)
            tip = t[window_mask(t, TIP_START)]
            back = t[window_mask(t, BACK_START, TIP_START)]
            for tr in TARGETS:
                st, sb = eval_trades(tip, tr), eval_trades(back, tr)
                sweep.append(
                    {
                        "key": key,
                        "geometry": asdict(g),
                        "atr_band": [atr_min, atr_max],
                        "target_R": tr,
                        "tip": st,
                        "back": sb,
                    }
                )

    def fmt(s: dict) -> str:
        if not s.get("n"):
            return "n=0"
        return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f} netR={s['mean_net_R']:+.3f}"

    ranked = sorted(sweep, key=lambda x: x["tip"].get("mean_net_R", -9), reverse=True)
    print("\nTop 40 by tip mean net R (tip = 2026-05-01 -> end, back = 2024-11 -> 2026-04):")
    for s in ranked[:40]:
        print(f"{s['key']:<40} atr{s['atr_band']} TR{s['target_R']:<4} tip[{fmt(s['tip'])}]  back[{fmt(s['back'])}]")

    both = [s for s in sweep if s["tip"].get("n", 0) >= 60 and s["back"].get("n", 0) >= 150
            and s["tip"]["mean_net_R"] > 0 and s["back"]["mean_net_R"] > 0]
    print(f"\nPositive in BOTH windows (tip n>=60, back n>=150): {len(both)}")
    for s in sorted(both, key=lambda x: min(x["tip"]["mean_net_R"], x["back"]["mean_net_R"]), reverse=True)[:40]:
        print(f"{s['key']:<40} atr{s['atr_band']} TR{s['target_R']:<4} tip[{fmt(s['tip'])}]  back[{fmt(s['back'])}]")

    key = "NY|08:00+30|ee11:30|x15:00|opp"
    card = preset_scorecard(m1, ctx, h1, trades_by_geom[key])
    print("\nPRESET scorecard:")
    print(json.dumps({k: card[k] for k in ("stage01", "exit_kinds", "months_positive", "months_positive_tip",
                                            "BM_worst_n30", "regime_concentration", "cost_stress_EF_pp",
                                            "mc2_block_bootstrap", "kelly_continuous")}, indent=1, default=str))
    for p in card["perturbation"]:
        print(f"  {p['variant']:<14} tip[{fmt(p['tip'])}]  back[{fmt(p['back'])}]")

    OUT_PATH.write_text(
        json.dumps(
            {
                "preset": card,
                "generated_at": datetime.now(UTC).isoformat(),
                "symbol": SYMBOL,
                "ea": "CycleORB v1.x (offline mirror)",
                "clock": "broker server = UTC+0 (YWO-Trade); sessions in London / New York local time",
                "windows": {"tip": [str(TIP_START), str(end)], "back": [str(BACK_START), str(TIP_START)]},
                "cost_rt_pts": COST_RT_PTS,
                "spread_pts": SPREAD_PTS,
                "rule": "never TP < SL (TargetR >= 1)",
                "sweep": sweep,
            },
            indent=1,
            default=str,
        ),
        encoding="utf-8",
    )
    pd.to_pickle(trades_by_geom, Path(tempfile.gettempdir()) / "cycleorb_trades_by_geom.pkl")
    print("wrote", OUT_PATH)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
