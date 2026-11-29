"""CycleORB (JP225 = YWO `JPN225`, M5 chart) — 6-month review + parameter sweep, scored with the unified edge framework.

Data comes straight from the running MT5 terminal (YWO-Trade, server clock = UTC+0):
  M1 bid bars with per-bar spread, broker D1 bars (as the EA's iATR sees them). Cached to %TEMP% after the first load.

Mirror of CycleORB per-trade logic (v1.05 adds the Tokyo setup):
  range = M1 high/low over [start, start+minutes) local time; spread = range-window mean M1 spread
  filters: range % of previous D1 ATR(14) in band; spread % of range <= cost cap; optional H1 ATR(20) percentile floor
  OCO stops at hi + buf / lo - buf, buf = max(2 x spread, pct x range); skip a side already through
  SL = opposite edge (or mid); TP = TargetR x SL distance, TargetR >= 1 (never TP < SL)
  pending cancelled at entry end, position closed at exit; one trade per setup per day; no last-day entries
Price path is mid (bid + spread/2). Conservative M1 resolution: SL wins any bar where both are touched,
the fill bar can only stop out (or win if it closes beyond TP), OCO double trigger in one bar = loss.

Framework (docs/framework/unified_edge_framework.md v1.0):
  gross pnl_R on mid; c_R = (entry + exit spread + 0.5 x spread per market leg) / risk (section 4.1 defaults,
  spread measured per event); costs enter once as Leak; EF = BM - Leak vs M.
  Regime tags (section 4.5) on H1: ATR(20) percentile tercile (500-bar rank) + ER(50) >= 0.3.

Windows: tip = last 6 complete months (2026-05-01 -> 2026-10-31) = the review;
         back = 2024-03-01 (M1 depth starts 2024-01) -> 2026-04-30, the out-of-sample check.

Usage:
  py -3.12 research/assets/JP225/_cycleorb_jp225_m5_6m_review.py           # sweep (Tokyo / London / New York)
  py -3.12 research/assets/JP225/_cycleorb_jp225_m5_6m_review.py focus     # Tokyo-open family x EA regime filters
  py -3.12 research/assets/JP225/_cycleorb_jp225_m5_6m_review.py detail    # candidate deep-dive (CANDIDATE below)
  py -3.12 research/assets/JP225/_cycleorb_jp225_m5_6m_review.py wf        # anchored walk-forward (G2)
"""

from __future__ import annotations

import itertools
import json
import os
import sys
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

SYMBOL = "JPN225"
POINT = 0.01
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-01", tz="UTC"))
BACK = (pd.Timestamp("2024-03-01", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
ZONES = {"TKY": ZoneInfo("Asia/Tokyo"), "LON": ZoneInfo("Europe/London"), "NY": ZoneInfo("America/New_York")}
TARGETS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
ATR_BANDS = ((0, 1000), (5, 30), (10, 30), (10, 40), (15, 40), (20, 40), (10, 60), (15, 60), (20, 60), (25, 60))
REGIMES = ("none", "volpct25", "volpct33", "volpct50", "volmax67", "volmax80", "aligned", "trending", "ranging")
EA_REGIMES = ("none", "volpct25", "volpct33", "volpct50")  # implementable with InpMinVolPct
COST_CAP_PCT = 10.0
HERE = Path(__file__).parent
CACHE = Path(os.environ.get("TEMP", HERE)) / "cycleorb_jpn225_m1_d1.pkl"
OUT = HERE / "cycleorb_m5_6m_review.json"


@dataclass(frozen=True)
class Geom:
    zone: str
    start: str
    minutes: int
    entry_end: str
    exit_at: str
    stop: str = "opp"  # opp | mid
    buf_pct: float = 5.0
    buf_spread_mult: float = 2.0

    @property
    def key(self) -> str:
        return f"{self.zone} {self.start}+{self.minutes} ee{self.entry_end} x{self.exit_at} {self.stop} buf{self.buf_pct:g}"


@dataclass(frozen=True)
class Candidate:
    geom: Geom
    band: tuple[float, float]
    regime: str
    target: float


def hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# ----------------------------------------------------------------- data
def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if CACHE.exists() and "--refresh" not in sys.argv:
        return pd.read_pickle(CACHE)
    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        frm, to = datetime(2024, 1, 1, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC)
        m1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, frm, to))
        d1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_D1, frm, to))
    finally:
        mt5.shutdown()
    for df in (m1, d1):
        df.index = pd.to_datetime(df.pop("time"), unit="s", utc=True)
    out = (m1[["open", "high", "low", "close", "spread"]].astype(float), d1[["open", "high", "low", "close"]])
    pd.to_pickle(out, CACHE)
    return out


def daily_ctx(d1: pd.DataFrame) -> pd.DataFrame:
    """Per broker D1 bar: values of the PREVIOUS completed bar (what the EA can know at the session)."""
    pc = d1["close"].shift(1)
    tr = pd.concat([d1["high"] - d1["low"], (d1["high"] - pc).abs(), (d1["low"] - pc).abs()], axis=1).max(axis=1)
    ctx = pd.DataFrame(index=d1.index)
    ctx["atr_prev"] = tr.rolling(14).mean().shift(1)  # MT5 iATR = SMA(TR), CopyBuffer shift 1
    ctx["trend_prev"] = np.sign(d1["close"] - d1["close"].rolling(20).mean()).shift(1)
    return ctx


def h1_ctx(m1: pd.DataFrame) -> pd.DataFrame:
    h1 = m1.resample("1h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    pc = h1["close"].shift(1)
    tr = pd.concat([h1["high"] - h1["low"], (h1["high"] - pc).abs(), (h1["low"] - pc).abs()], axis=1).max(axis=1)
    pct = tr.rolling(20).mean().rolling(500, min_periods=200).rank(pct=True)
    er = (h1["close"] - h1["close"].shift(50)).abs() / h1["close"].diff().abs().rolling(50).sum()
    out = pd.DataFrame({"atr_pct": pct, "er50": er})
    out.index = out.index + pd.Timedelta(hours=1)  # stamp = bar close, so asof() only sees completed bars
    out["vol"] = pd.cut(out["atr_pct"], [-0.01, 1 / 3, 2 / 3, 1.01], labels=["low", "mid", "high"]).astype(str)
    out["trend"] = np.where(out["er50"] >= 0.3, "trending", "ranging")
    return out


def last_trading_days(index: pd.DatetimeIndex) -> set:
    wd = pd.Series(index.normalize().unique())
    wd = wd[wd.dt.dayofweek < 5]
    return set(wd.groupby(wd.dt.strftime("%Y-%m")).max())


# ----------------------------------------------------------------- simulation
def first(mask: np.ndarray) -> int:
    i = np.flatnonzero(mask)
    return int(i[0]) if i.size else -1


def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom, targets=TARGETS) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    half = sp_pts * POINT / 2
    o, h, l, c = (m1[k].to_numpy() + half for k in ("open", "high", "low", "close"))  # mid prices
    tz = ZONES[g.zone]
    rs, rm, ee, ex = hhmm(g.start), g.minutes, hhmm(g.entry_end), hhmm(g.exit_at)
    last_days = last_trading_days(m1.index)
    h_ts = hctx.index.as_unit("ns").asi8
    h_pct, h_vol, h_trend, h_er = (hctx[k].to_numpy() for k in ("atr_pct", "vol", "trend", "er50"))
    rows = []

    def h_at(t_ns):  # last completed H1 bar at t (asof)
        return max(0, int(np.searchsorted(h_ts, t_ns, side="right")) - 1)

    def utc_ns(day, minutes):
        return pd.Timestamp(datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz)).value

    for day in pd.date_range(BACK[0].date(), (TIP[1] - pd.Timedelta(days=1)).date(), freq="D"):
        if day.dayofweek >= 5:
            continue
        t_rs, t_re, t_ee, t_ex = (utc_ns(day, m) for m in (rs, rs + rm, ee, ex))
        i_rs, i_re, i_ee, i_ex = np.searchsorted(ts, [t_rs, t_re, t_ee, t_ex])
        if i_re - i_rs < max(1, rm // 2) or i_ex >= len(ts) or i_ee <= i_re:
            continue
        server_day = pd.Timestamp(t_re, tz="UTC").normalize()
        if server_day in last_days or server_day not in dctx.index:
            continue
        hi, lo = h[i_rs:i_re].max(), l[i_rs:i_re].min()
        rng = hi - lo
        atr = dctx.at[server_day, "atr_prev"]
        if rng <= 0 or not np.isfinite(atr):
            continue
        spread = sp_pts[i_rs:i_re].mean() * POINT
        buf = max(g.buf_spread_mult * spread, rng * g.buf_pct / 100)
        mid = (hi + lo) / 2
        be, se = hi + buf, lo - buf
        bsl, ssl = (mid, mid) if g.stop == "mid" else (lo, hi)
        trend_prev = dctx.at[server_day, "trend_prev"]
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": day.dayofweek,
            "range_pts": rng, "atr_pct": 100 * rng / atr, "cost_pct": 100 * spread / rng,
            "trend_prev": trend_prev, "vol_pct_re": h_pct[h_at(t_re)], "filled": False,
        }
        open0 = o[i_re]
        hb = first(h[i_re:i_ee] >= be) if open0 < be else -1
        sb = first(l[i_re:i_ee] <= se) if open0 > se else -1
        if hb < 0 and sb < 0:
            rows.append(row)
            continue
        double = hb >= 0 and sb >= 0 and hb == sb
        if hb >= 0 and (sb < 0 or hb <= sb):
            side, f, entry, sl = 1, i_re + hb, max(be, o[i_re + hb]), bsl
        else:
            side, f, entry, sl = -1, i_re + sb, min(se, o[i_re + sb]), ssl
        risk = (entry - sl) * side
        if risk <= 0:
            rows.append(row)
            continue
        hx = h_at(ts[f])
        s_entry = sp_pts[f] * POINT
        row.update({
            "filled": True, "side": side, "fill_ts": pd.Timestamp(ts[f], tz="UTC").isoformat(),
            "risk_pts": risk, "aligned": bool(side == row["trend_prev"]),
            "vol": h_vol[hx], "trend": h_trend[hx], "er50": h_er[hx],
        })
        fav = (h[f + 1:i_ex] - entry) if side == 1 else (entry - l[f + 1:i_ex])
        adv = (entry - l[f + 1:i_ex]) if side == 1 else (h[f + 1:i_ex] - entry)
        fill_adv = (entry - l[f]) if side == 1 else (h[f] - entry)
        fill_close = (c[f] - entry) * side
        sl_bar = 0 if (double or fill_adv >= risk) else (first(adv >= risk) + 1 if (adv >= risk).any() else -1)
        exit_mid = o[i_ex]
        row["mfe_R"] = float(fav.max() / risk) if fav.size else 0.0
        for tr in targets:
            tp_bar = 0 if fill_close >= tr * risk else (first(fav >= tr * risk) + 1 if (fav >= tr * risk).any() else -1)
            if sl_bar >= 0 and (tp_bar < 0 or sl_bar <= tp_bar):
                gross, kind, legs, s_exit = -1.0, "SL", 2, sp_pts[min(f + sl_bar, i_ex - 1)] * POINT
            elif tp_bar >= 0:
                gross, kind, legs, s_exit = tr, "TP", 1, sp_pts[min(f + tp_bar, i_ex - 1)] * POINT
            else:
                gross, kind, legs, s_exit = (exit_mid - entry) * side / risk, "TIME", 2, sp_pts[i_ex] * POINT
            cost = s_entry + s_exit + 0.5 * s_entry + (0.5 * s_exit if legs == 2 else 0.0)
            row[f"R{tr}"], row[f"K{tr}"], row[f"C{tr}"] = gross, kind, cost / risk
        rows.append(row)
    df = pd.DataFrame(rows)
    for col in ("side", "fill_ts", "risk_pts", "aligned", "vol", "trend", "er50", "mfe_R",
                *(f"{p}{tr}" for tr in targets for p in "RKC")):
        if col not in df:
            df[col] = np.nan
    df["ts"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    return df


# ----------------------------------------------------------------- framework scoring
def wilson_half(wr: float, n: int, z: float = 1.96) -> float:
    if n == 0:
        return 1.0
    return z * np.sqrt(wr * (1 - wr) / n + z * z / (4 * n * n)) / (1 + z * z / n)


def score(gross: np.ndarray, c_r: np.ndarray) -> dict:
    if gross.size == 0:
        return {"n": 0}
    wins, losses = gross[gross > 0], gross[gross < 0]
    n = wins.size + losses.size
    wr = wins.size / n if n else 0.0
    aw = float(wins.mean()) if wins.size else 0.0
    al = float(-losses.mean()) if losses.size else 0.0
    r = aw / al if al > 0 else 99.0
    bwr = 1 / (1 + r)
    leak = float(c_r.mean()) / (r + 1)
    ef = wr - bwr - leak
    m = wilson_half(wr, n) if n < 200 else 1.96 * np.sqrt(wr * (1 - wr) / n)
    net = gross - c_r
    return {
        "n": int(gross.size), "WR": round(wr, 4), "AW": round(aw, 3), "AL": round(al, 3), "R": round(r, 3),
        "BWR": round(bwr, 4), "BM_pp": round(100 * (wr - bwr), 2), "E_N": round(wr * (r + 1) - 1, 4),
        "c_R": round(float(c_r.mean()), 4), "Leak_pp": round(100 * leak, 2), "EF_pp": round(100 * ef, 2),
        "M_pp": round(100 * m, 2), "zone": "ROBUST" if ef > m else ("FRAGILE" if ef > 0 else "NEGATIVE"),
        "net_R": round(float(net.mean()), 4), "sum_net_R": round(float(net.sum()), 2),
        "PF_net": round(float(net[net > 0].sum() / -net[net < 0].sum()), 3) if (net < 0).any() else None,
    }


def trades(df: pd.DataFrame, band: tuple[float, float], window: tuple, regime: str = "none") -> pd.DataFrame:
    t = df[df["filled"] & (df["atr_pct"] >= band[0]) & (df["atr_pct"] <= band[1]) & (df["cost_pct"] <= COST_CAP_PCT)]
    t = t[(t["ts"] >= window[0]) & (t["ts"] < window[1])]
    if regime.startswith("volpct"):  # EA InpMinVolPct: H1 ATR(20) percentile at range end >= x
        t = t[t["vol_pct_re"] >= float(regime[6:]) / 100]
    elif regime.startswith("volmax"):  # research only: H1 ATR(20) percentile at range end <= x
        t = t[t["vol_pct_re"] <= float(regime[6:]) / 100]
    elif regime == "aligned":
        t = t[t["aligned"].astype(bool)]
    elif regime == "trending":
        t = t[t["trend"] == "trending"]
    elif regime == "ranging":
        t = t[t["trend"] == "ranging"]
    return t


def ev(t: pd.DataFrame, tr: float) -> dict:
    return score(t[f"R{tr}"].to_numpy(float), t[f"C{tr}"].to_numpy(float))


# ----------------------------------------------------------------- sweep grid
def grid() -> list[Geom]:
    out = []
    # Tokyo cash: 09:00-11:30 / 12:30-15:30 JST, no DST (09:00 JST = 00:00 UTC all year)
    for mins, ex, stop, buf in itertools.product((15, 30, 60), ("11:30", "15:25", "16:55"), ("opp", "mid"), (0.0, 5.0, 10.0)):
        out.append(Geom("TKY", "09:00", mins, "11:00" if ex == "11:30" else "11:30", ex, stop, buf))
    for mins, ex, stop in itertools.product((15, 30), ("15:25", "16:55"), ("opp", "mid")):
        out.append(Geom("TKY", "12:30", mins, "14:30", ex, stop, 5.0))
    # Europe: 07:00 London = 08:00 Frankfurt pre-market, 08:00 London = Xetra open
    for start, mins, ex, stop in itertools.product(("07:00", "08:00"), (15, 30, 60), ("12:00", "16:00"), ("opp", "mid")):
        out.append(Geom("LON", start, mins, "11:30", ex, stop, 5.0))
    # US: data (08:00-08:30) and cash open (09:30); CFD break at 21:00 UTC, flat by 15:55 NY
    for start, mins, ex, stop in itertools.product(("08:00", "09:30"), (15, 30), ("11:30", "15:55"), ("opp", "mid")):
        out.append(Geom("NY", start, mins, "11:00", ex, stop, 5.0))
    return out


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


def sweep_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")

    sweep = []
    for gi, g in enumerate(grid()):
        df = simulate(m1, dctx, hctx, g)
        df["filled"] = df["filled"].astype(bool)
        for band, regime in itertools.product(ATR_BANDS, REGIMES):
            t_tip, t_back = trades(df, band, TIP, regime), trades(df, band, BACK, regime)
            for tr in TARGETS:
                sweep.append({"geom": asdict(g), "key": g.key, "band": band, "regime": regime, "TR": tr,
                              "tip": ev(t_tip, tr), "back": ev(t_back, tr)})
        print(f"  [{gi + 1}/{len(grid())}] {g.key}", flush=True)

    def ok(s, n_tip=40, n_back=150):
        return s["tip"].get("n", 0) >= n_tip and s["back"].get("n", 0) >= n_back and s["tip"]["EF_pp"] > 0 and s["back"]["EF_pp"] > 0

    print("\nBaseline (no band, no regime) per geometry, TR 1.5 / 2.0:")
    for s in sweep:
        if s["band"] == (0, 1000) and s["regime"] == "none" and s["TR"] in (1.5, 2.0):
            print(f"  {s['key']:<44} TR{s['TR']:<4} tip[{fmt(s['tip'])}] back[{fmt(s['back'])}]")

    both = [s for s in sweep if ok(s)]
    print(f"\n{len(sweep)} variants; EF > 0 in BOTH tip (n>=40) and back (n>=150): {len(both)}")
    by_zone = pd.Series([s["geom"]["zone"] for s in both]).value_counts().to_dict() if both else {}
    print("by zone:", by_zone)
    for s in sorted(both, key=lambda x: min(x["tip"]["net_R"], x["back"]["net_R"]), reverse=True)[:80]:
        print(f"{s['key']:<44} atr{s['band']!s:<10} {s['regime']:<9} TR{s['TR']:<4} tip[{fmt(s['tip'])}] back[{fmt(s['back'])}]")

    baseline = [s for s in sweep if tuple(s["band"]) == (0, 1000) and s["regime"] == "none"]
    OUT.write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "symbol": SYMBOL, "tip": [str(x) for x in TIP],
                               "back": [str(x) for x in BACK], "variants_total": len(sweep), "both_positive_total": len(both),
                               "both_positive_by_zone": by_zone, "baseline": baseline, "both_positive": both}, default=str),
                   encoding="utf-8")
    print("wrote", OUT)
    return 0


FOCUS_BANDS = ((0, 1000), (20, 60), (25, 60), (30, 60), (25, 80), (25, 1000))
FOCUS_REGIMES = ("none", "volpct25", "volpct33")
FOCUS_TARGETS = (1.5, 1.75, 2.0, 2.5, 3.0)


def focus_geoms() -> list[Geom]:
    return [Geom("TKY", "09:00", mins, ee, ex, stop, 5.0)
            for mins, ee, ex, stop in itertools.product((45, 60, 75), ("11:00", "11:30"), ("14:55", "15:25"), ("opp", "mid"))]


def focus_main() -> int:
    """Tokyo first-hour family x EA-implementable regime filters (range/ATR band, H1 vol percentile floor)."""
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    rows = []
    for g in focus_geoms():
        df = simulate(m1, dctx, hctx, g)
        for band, regime in itertools.product(FOCUS_BANDS, FOCUS_REGIMES):
            t_tip, t_back = trades(df, band, TIP, regime), trades(df, band, BACK, regime)
            for tr in FOCUS_TARGETS:
                tip, back = ev(t_tip, tr), ev(t_back, tr)
                rows.append({"key": g.key, "mins": g.minutes, "ee": g.entry_end, "exit": g.exit_at, "stop": g.stop,
                             "band": str(band), "regime": regime, "TR": tr,
                             "nt": tip.get("n", 0), "nb": back.get("n", 0), "tip": tip.get("net_R", np.nan),
                             "back": back.get("net_R", np.nan), "wrt": tip.get("WR", np.nan), "wrb": back.get("WR", np.nan),
                             "eft": tip.get("EF_pp", np.nan), "efb": back.get("EF_pp", np.nan)})
    df = pd.DataFrame(rows)
    df["both"] = (df.tip > 0) & (df.back > 0)
    df["pooled"] = (df.tip * df.nt + df.back * df.nb) / (df.nt + df.nb)
    df.to_csv(HERE / "_cycleorb_focus.csv", index=False)
    pd.set_option("display.width", 250)
    for col in ("mins", "ee", "exit", "stop", "band", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), med_pooled=("pooled", "median"),
                                  nt=("nt", "median"), nb=("nb", "median")).round(3).to_string(), "\n")
    print(df.pivot_table(index=["stop", "band"], columns=["regime", "TR"], values="pooled", aggfunc="median").round(3).to_string())
    return 0


# ----------------------------------------------------------------- candidate deep-dive
CANDIDATE = Candidate(Geom("TKY", "09:00", 60, "11:30", "15:25", "opp", 5.0), (25, 60), "volpct33", 1.75)


def regime_cells(t: pd.DataFrame, tr: float) -> dict:
    cells = {}
    total = float((t[f"R{tr}"] - t[f"C{tr}"]).sum())
    for (v, k), g in t.groupby(["vol", "trend"]):
        s = ev(g, tr)
        s["share_E"] = round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()) / total, 3) if total else None
        cells[f"{v}/{k}"] = s
    qual = {k: v for k, v in cells.items() if v["n"] >= 30}
    return {"cells": cells, "BM_worst_pp": min((v["BM_pp"] for v in qual.values()), default=None),
            "concentration": max((v["share_E"] for v in qual.values() if v["share_E"] is not None), default=None)}


def monte_carlo(net_r: np.ndarray, f: float, months: float, iters: int = 5000, block: int = 20, seed: int = 7) -> dict:
    rng = np.random.default_rng(seed)
    n = net_r.size
    dds, gs, ruin = [], [], 0
    for _ in range(iters):
        starts = rng.integers(0, max(1, n - block + 1), size=int(np.ceil(n / block)))
        path = np.concatenate([net_r[s:s + block] for s in starts])[:n]
        eq = np.cumprod(1 + f * path)
        peak = np.maximum.accumulate(np.concatenate([[1.0], eq]))[1:]
        dds.append(float((1 - eq / peak).max()))
        ruin += bool((eq <= 0.5).any())
        gs.append(float(eq[-1] ** (1 / months) - 1))
    return {"f": f, "median_G_month": round(float(np.median(gs)), 4), "P95_MaxDD": round(float(np.percentile(dds, 95)), 4),
            "P_ruin": round(ruin / iters, 4)}


def detail_main() -> int:
    cand = CANDIDATE
    args = [a for a in sys.argv[2:] if not a.startswith("--")]
    if len(args) >= 5:  # detail <stop> <band_lo> <band_hi> <regime> <target> [minutes]
        geom = replace(cand.geom, stop=args[0], minutes=int(args[5]) if len(args) > 5 else cand.geom.minutes)
        cand = Candidate(geom, (float(args[1]), float(args[2])), args[3], float(args[4]))
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    perturb_geoms = {
        "base": cand.geom,
        "minutes-10%": replace(cand.geom, minutes=round(cand.geom.minutes * 0.9)),
        "minutes+10%": replace(cand.geom, minutes=round(cand.geom.minutes * 1.1)),
        "buf-10%": replace(cand.geom, buf_pct=cand.geom.buf_pct * 0.9),
        "buf+10%": replace(cand.geom, buf_pct=cand.geom.buf_pct * 1.1),
    }
    targets = tuple(sorted({cand.target, round(cand.target * 0.9, 3), round(cand.target * 1.1, 3), *TARGETS, 3.5, 4.0}))
    sims = {k: simulate(m1, dctx, hctx, g, targets) for k, g in perturb_geoms.items()}
    base = sims["base"]
    tr = cand.target
    out = {"candidate": {"geom": asdict(cand.geom), "band": cand.band, "regime": cand.regime, "target": tr}}

    full = (BACK[0], TIP[1])
    for name, win in (("tip", TIP), ("back", BACK), ("all", full)):
        t = trades(base, cand.band, win, cand.regime)
        out[name] = ev(t, tr)
        out[name]["exits"] = t[f"K{tr}"].value_counts().to_dict()
        out[name]["trades_per_month"] = round(len(t) / max(1, t["month"].nunique()), 1)
        out[name]["months_positive"] = f"{int(((t[f'R{tr}'] - t[f'C{tr}']).groupby(t['month']).sum() > 0).sum())}/{t['month'].nunique()}"
        print(f"{name:<5} {fmt(out[name])} E_N={out[name]['E_N']:+.3f} exits={out[name]['exits']} "
              f"tpm={out[name]['trades_per_month']} months+={out[name]['months_positive']}")

    t_all = trades(base, cand.band, full, cand.regime)
    t_tip = trades(base, cand.band, TIP, cand.regime)
    out["months_tip"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_tip.groupby("month")}
    out["months_all"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_all.groupby("month")}
    print("monthly net R (tip):", out["months_tip"])
    print("monthly net R (all):", out["months_all"])

    pert = {}
    for k, df in sims.items():
        if k != "base":
            pert[k] = {w: ev(trades(df, cand.band, win, cand.regime), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    for k, b in (("band_lo-10%", (cand.band[0] * 0.9, cand.band[1])), ("band_lo+10%", (cand.band[0] * 1.1, cand.band[1])),
                 ("band_hi-10%", (cand.band[0], cand.band[1] * 0.9)), ("band_hi+10%", (cand.band[0], cand.band[1] * 1.1))):
        pert[k] = {w: ev(trades(base, b, win, cand.regime), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    for k, x in (("target-10%", round(tr * 0.9, 3)), ("target+10%", round(tr * 1.1, 3))):
        if x >= 1.0:
            pert[k] = {w: ev(trades(base, cand.band, win, cand.regime), x)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    if cand.regime.startswith("volpct"):
        v = float(cand.regime[6:])
        for k, x in (("volpct-10%", v * 0.9), ("volpct+10%", v * 1.1)):
            pert[k] = {w: ev(trades(base, cand.band, win, f"volpct{x:g}"), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    out["perturbation_net_R"] = pert
    for k, v in pert.items():
        print(f"  perturb {k:<12} tip {v['tip']:+.3f}  back {v['back']:+.3f}")

    out["targets_all"] = {x: ev(t_all, x) for x in targets if x >= 1.0}
    for x, s in out["targets_all"].items():
        print(f"  TR {x:<5} {fmt(s)} E_N={s['E_N']:+.3f}")

    gross, c = t_all[f"R{tr}"].to_numpy(float), t_all[f"C{tr}"].to_numpy(float)
    out["cost_stress"] = {f"x{m}": score(gross, c * m)["EF_pp"] for m in (1.5, 2.0)}
    out["regime"] = regime_cells(t_all, tr)
    print("cost stress EF:", out["cost_stress"], "| BM_worst", out["regime"]["BM_worst_pp"], "conc", out["regime"]["concentration"])
    for k, v in out["regime"]["cells"].items():
        print(f"  cell {k:<14} {fmt(v)} share={v['share_E']}")

    net = gross - c
    wr, n = out["all"]["WR"], out["all"]["n"]
    out["loss_streak"] = {"observed": int(max((len(list(g)) for k, g in itertools.groupby(gross < 0) if k), default=0)),
                          "expected": round(float(np.log(n) / np.log(1 / (1 - wr))), 1)}
    months = t_all["month"].nunique()
    sigma = float(net.std(ddof=1))
    out["kelly_cont"] = round(float(net.mean()) / sigma ** 2, 4)
    out["mc2"] = [monte_carlo(net, f, months) for f in (0.005, 0.01, 0.015, 0.02)]
    print("loss streak:", out["loss_streak"], "| Kelly (continuous):", out["kelly_cont"])
    for r in out["mc2"]:
        print("  MC-2", r)
    t_tip_dow = t_tip.groupby("dow").apply(lambda g: round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3))
    out["dow_tip_netR"] = {int(k): v for k, v in t_tip_dow.items()}

    path = HERE / next((a[6:] for a in sys.argv if a.startswith("--out=")), "cycleorb_m5_6m_audit.json")
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print("wrote", path)
    return 0


# 4 x 6-month OOS folds (framework section 7.2), anchored IS from 2024-03
WF_OOS = [pd.Timestamp(d, tz="UTC") for d in ("2024-11-01", "2025-05-01", "2025-11-01", "2026-05-01", "2026-11-01")]


def walkforward_main() -> int:
    """Framework G2: anchored IS; parameters re-selected per fold on IS only with the frozen objective
    max E_N s.t. EF > M (n_IS >= 30); fallback max E_N s.t. EF > 0, flagged."""
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    pools = {}
    for g in focus_geoms():
        df = simulate(m1, dctx, hctx, g)
        for band, regime in itertools.product(FOCUS_BANDS, FOCUS_REGIMES):
            pools[(g, band, regime)] = trades(df, band, (BACK[0], TIP[1]), regime)
    preset = (CANDIDATE.geom, CANDIDATE.band, CANDIDATE.regime)

    folds, is_all, oos_all, preset_oos = [], [], [], []
    for lo, hi in itertools.pairwise(WF_OOS):
        best = None
        for key, t in pools.items():
            t_is = t[t["ts"] < lo]
            if len(t_is) < 30:
                continue
            for tr in FOCUS_TARGETS:
                s = ev(t_is, tr)
                rank = (s["EF_pp"] > s["M_pp"], s["EF_pp"] > 0, s["E_N"])
                if best is None or rank > best[0]:
                    best = (rank, key, tr, s)
        (rank, key, tr, s_is) = best
        t = pools[key]
        t_is, t_oos = t[t["ts"] < lo], t[(t["ts"] >= lo) & (t["ts"] < hi)]
        s_oos = ev(t_oos, tr)
        is_all.append(t_is[[f"R{tr}", f"C{tr}"]].set_axis(["R", "C"], axis=1))
        oos_all.append(t_oos[[f"R{tr}", f"C{tr}"]].set_axis(["R", "C"], axis=1))
        p = pools[preset]
        p_oos = p[(p["ts"] >= lo) & (p["ts"] < hi)]
        preset_oos.append(p_oos[[f"R{CANDIDATE.target}", f"C{CANDIDATE.target}"]].set_axis(["R", "C"], axis=1))
        g, band, regime = key
        folds.append({"oos": [str(lo.date()), str(hi.date())], "selected": f"{g.key} atr{band} {regime} TR{tr}",
                      "IS_robust": bool(rank[0]), "IS": s_is, "OOS": s_oos, "preset_OOS": ev(p_oos, CANDIDATE.target)})
        print(f"OOS {lo.date()}..{hi.date()} pick [{folds[-1]['selected']}] IS-robust={rank[0]}\n"
              f"   IS  {fmt(s_is)} E_N={s_is['E_N']:+.3f}\n   OOS {fmt(s_oos)} E_N={s_oos.get('E_N', 0):+.3f}"
              f"\n   preset OOS {fmt(folds[-1]['preset_OOS'])}")

    def pooled(parts):
        x = pd.concat(parts)
        return score(x["R"].to_numpy(float), x["C"].to_numpy(float))

    p_is, p_oos, p_pre = pooled(is_all), pooled(oos_all), pooled(preset_oos)
    out = {"folds": folds, "pooled_IS": p_is, "pooled_OOS": p_oos, "pooled_preset_OOS": p_pre,
           "WFE": round(p_oos["E_N"] / p_is["E_N"], 3) if p_is["E_N"] > 0 else None,
           "share_folds_OOS_E_N_pos": sum(f["OOS"].get("E_N", -1) > 0 for f in folds) / len(folds),
           "overfit_leak_pp": None}
    if out["WFE"] is not None:
        out["overfit_leak_pp"] = round((1 - out["WFE"]) * p_is["BM_pp"], 2)
    out["G2_pass"] = bool(out["share_folds_OOS_E_N_pos"] >= 0.75 and (out["WFE"] or 0) >= 0.5 and p_oos["EF_pp"] > 0)
    print(f"\npooled IS  {fmt(p_is)} E_N={p_is['E_N']:+.3f}\npooled OOS {fmt(p_oos)} E_N={p_oos['E_N']:+.3f}"
          f"\npreset OOS {fmt(p_pre)} E_N={p_pre['E_N']:+.3f}\nWFE={out['WFE']} folds E_N>0: {out['share_folds_OOS_E_N_pos']:.2f}"
          f" overfit leak {out['overfit_leak_pp']}pp -> G2 {'PASS' if out['G2_pass'] else 'FAIL'}")
    (HERE / "cycleorb_walkforward.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    mode = next((a for a in sys.argv[1:] if not a.startswith("--")), "sweep")
    raise SystemExit({"sweep": sweep_main, "focus": focus_main, "detail": detail_main, "wf": walkforward_main}[mode]())
