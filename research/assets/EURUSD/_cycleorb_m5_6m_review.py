"""CycleORB (EURUSD, M5 chart) — 6-month review + parameter sweep, scored with the unified edge framework.

Data comes straight from the running MT5 terminal (YWO-Trade, server clock = UTC+0):
  M1 bid bars with per-bar spread, broker D1 bars (Sunday stubs included, as the EA's iATR sees them).

Mirror of CycleORB v1.03 per-trade logic:
  range = M1 high/low over [start, start+minutes) local time; spread = range-window mean M1 spread
  filters: range % of previous D1 ATR(14) in band; spread % of range <= cost cap
  OCO stops at hi + buf / lo - buf, buf = max(2 x spread, pct x range); skip a side already through
  SL = opposite edge (or mid); TP = TargetR x SL distance, TargetR >= 1 (never TP < SL)
  pending cancelled at entry end, position closed at exit; one trade per setup per day; no last-day entries
Price path is mid (bid + spread/2). Conservative M1 resolution: SL wins any bar where both are touched,
the fill bar can only stop out (or win if it closes beyond TP), OCO double trigger in one bar = loss.

Framework (docs/framework/unified_edge_framework.md):
  gross pnl_R on mid; c_R = (2 x spread + 0.5 x spread per market leg) / risk  (section 4.1 defaults,
  spread measured per event); costs enter once as Leak; EF = BM - Leak vs M.
  Regime tags (section 4.5) on H1: ATR(20) percentile tercile (500-bar rank) + ER(50) >= 0.3.

Windows: tip = last 6 complete months (2026-05-01 -> 2026-10-31) = the review;
         back = 2024-11-01 -> 2026-04-30, untouched by selection (out-of-sample check).

Usage: py -3.12 research/assets/EURUSD/_cycleorb_m5_6m_review.py
"""

from __future__ import annotations

import itertools
import json
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

SYMBOL = "EURUSD"
POINT = 0.00001
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-01", tz="UTC"))
BACK = (pd.Timestamp("2024-11-01", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
ZONES = {"LON": ZoneInfo("Europe/London"), "NY": ZoneInfo("America/New_York")}
TARGETS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5)
ATR_BANDS = ((0, 1000), (10, 35), (15, 35), (20, 35), (10, 50), (15, 50), (20, 50))
COST_CAP_PCT = 10.0
OUT = Path(__file__).with_name("cycleorb_m5_6m_review.json")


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


def hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


# ----------------------------------------------------------------- data
def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        frm, to = datetime(2024, 9, 1, tzinfo=UTC), datetime(2026, 11, 2, tzinfo=UTC)
        m1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, frm, to))
        d1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_D1, datetime(2024, 6, 1, tzinfo=UTC), to))
    finally:
        mt5.shutdown()
    for df in (m1, d1):
        df.index = pd.to_datetime(df.pop("time"), unit="s", utc=True)
    return m1[["open", "high", "low", "close", "spread"]].astype(float), d1[["open", "high", "low", "close"]]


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
    return set(wd.groupby(wd.dt.to_period("M")).max())


# ----------------------------------------------------------------- simulation
def first(mask: np.ndarray) -> int:
    i = np.flatnonzero(mask)
    return int(i[0]) if i.size else -1


def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    half = sp_pts * POINT / 2
    o, h, l, c = (m1[k].to_numpy() + half for k in ("open", "high", "low", "close"))  # mid prices
    tz = ZONES[g.zone]
    rs, rm, ee, ex = hhmm(g.start), g.minutes, hhmm(g.entry_end), hhmm(g.exit_at)
    last_days = last_trading_days(m1.index)
    rows = []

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
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": day.dayofweek,
            "range_pts": rng / POINT, "atr_pct": 100 * rng / atr, "cost_pct": 100 * spread / rng,
            "trend_prev": dctx.at[server_day, "trend_prev"], "filled": False,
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
        hx = hctx.asof(pd.Timestamp(ts[f], tz="UTC"))
        s_entry = sp_pts[f] * POINT
        row.update({
            "filled": True, "side": side, "fill_ts": pd.Timestamp(ts[f], tz="UTC").isoformat(),
            "risk_pts": risk / POINT, "aligned": bool(side == row["trend_prev"]),
            "vol": hx["vol"], "trend": hx["trend"], "er50": hx["er50"],
        })
        fav = (h[f + 1:i_ex] - entry) if side == 1 else (entry - l[f + 1:i_ex])
        adv = (entry - l[f + 1:i_ex]) if side == 1 else (h[f + 1:i_ex] - entry)
        fill_adv = (entry - l[f]) if side == 1 else (h[f] - entry)
        fill_close = (c[f] - entry) * side
        sl_bar = 0 if (double or fill_adv >= risk) else (first(adv >= risk) + 1 if (adv >= risk).any() else -1)
        exit_mid = o[i_ex]
        row["mfe_R"] = float(fav.max() / risk) if fav.size else 0.0
        for tr in TARGETS:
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
    if regime == "aligned":
        t = t[t["aligned"]]
    elif regime == "trending":
        t = t[t["trend"] == "trending"]
    elif regime == "ranging":
        t = t[t["trend"] == "ranging"]
    elif regime == "not_low_vol":
        t = t[t["vol"] != "low"]
    return t


def ev(t: pd.DataFrame, tr: float) -> dict:
    return score(t[f"R{tr}"].to_numpy(float), t[f"C{tr}"].to_numpy(float))


# ----------------------------------------------------------------- sweep grid
def grid() -> list[Geom]:
    out = []
    for start, mins, ex, stop, buf in itertools.product(("07:00", "08:00"), (15, 30, 60), ("12:00", "16:00"), ("opp", "mid"), (0.0, 5.0, 10.0)):
        out.append(Geom("LON", start, mins, "11:00", ex, stop, buf))
    for start, mins, ex, stop, buf in itertools.product(("08:00", "09:30"), (15, 30, 60), ("12:00", "15:00"), ("opp", "mid"), (0.0, 5.0, 10.0)):
        ee = "11:30" if ex == "15:00" else "11:00"
        out.append(Geom("NY", start, mins, ee, ex, stop, buf))
    return out


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


def main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars); spread pts median {m1['spread'].median():.0f}")

    sims, sweep = {}, []
    for g in grid():
        df = simulate(m1, dctx, hctx, g)
        sims[g.key] = df
        for band, regime, tr in itertools.product(ATR_BANDS, ("none", "aligned", "trending", "ranging", "not_low_vol"), TARGETS):
            tip, back = ev(trades(df, band, TIP, regime), tr), ev(trades(df, band, BACK, regime), tr)
            sweep.append({"geom": asdict(g), "key": g.key, "band": band, "regime": regime, "TR": tr, "tip": tip, "back": back})
    pd.to_pickle(sims, Path(__file__).with_name("_cycleorb_sims.pkl"))

    def ok(s, n_tip=40, n_back=120):
        return s["tip"].get("n", 0) >= n_tip and s["back"].get("n", 0) >= n_back and s["tip"]["EF_pp"] > 0 and s["back"]["EF_pp"] > 0

    both = [s for s in sweep if ok(s)]
    print(f"\n{len(sweep)} variants; EF > 0 in BOTH tip (n>=40) and back (n>=120): {len(both)}")
    for s in sorted(both, key=lambda x: min(x["tip"]["net_R"], x["back"]["net_R"]), reverse=True)[:60]:
        print(f"{s['key']:<44} atr{s['band']!s:<10} {s['regime']:<11} TR{s['TR']:<4} tip[{fmt(s['tip'])}] back[{fmt(s['back'])}]")

    OUT.write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "tip": [str(x) for x in TIP],
                               "back": [str(x) for x in BACK], "sweep": sweep}, default=str), encoding="utf-8")
    print("wrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
