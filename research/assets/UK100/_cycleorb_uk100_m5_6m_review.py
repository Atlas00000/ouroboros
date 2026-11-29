"""CycleORB (UK100, M5 chart) — last-6-month review + parameter sweep.

Mirror of CycleORB v1.06 per-trade logic, scored with
docs/framework/unified_edge_framework.md v1.0.

Hard rules:
  TargetR >= 1 and TP distance >= SL distance on every side (never TP < SL).
  A variant is admissible only when both windows have net expectancy > 0,
  WR above BWR, and a functional mix (WR 38-65%, realised R >= 0.9).

YWO-Trade server clock is UTC+0. UK100: Digits=2, Point=0.01, spread-only.
LSE cash is 08:00-16:30 London. The New York setup is the US cash open,
which is 14:30 London except in the DST gap weeks.

Windows:
  tip  = 2026-05-01 -> 2026-11-04 (last ~6 months, through available bars)
  back = broker M1 start -> 2026-05-01

Usage:
  py -3.12 research/assets/UK100/_cycleorb_uk100_m5_6m_review.py profile
  py -3.12 research/assets/UK100/_cycleorb_uk100_m5_6m_review.py sweep
  py -3.12 research/assets/UK100/_cycleorb_uk100_m5_6m_review.py detail
"""

from __future__ import annotations

import itertools
import json
import sys
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1] / "DE40"))
from _cycleorb_de40_m5_6m_review import daily_ctx, first, h1_ctx, last_trading_days, monte_carlo, score  # noqa: E402

SYMBOL = "UK100"
POINT = 0.01
ZONES = {"LON": ZoneInfo("Europe/London"), "NY": ZoneInfo("America/New_York")}
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-04", tz="UTC"))
BACK_END = pd.Timestamp("2026-05-01", tz="UTC")
TARGETS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
ATR_BANDS = ((0, 1000), (10, 40), (10, 50), (15, 50), (15, 60), (20, 60), (25, 80))
COST_CAPS = (10.0, 15.0)
REGIMES = ("none", "volpct33", "volpct50")
HERE = Path(__file__).parent
CACHE = HERE / "_uk100_m1d1.pkl"
OUT = HERE / "cycleorb_m5_6m_review.json"


@dataclass(frozen=True)
class Geom:
    zone: str
    start: str
    minutes: int
    entry_end: str
    exit_at: str
    stop: str = "opp"
    buf_pct: float = 5.0
    buf_spread_mult: float = 2.0
    trend_side: bool = False

    @property
    def key(self) -> str:
        return (f"{self.zone} {self.start}+{self.minutes} ee{self.entry_end} x{self.exit_at} {self.stop} "
                f"buf{self.buf_spread_mult:g}s/{self.buf_pct:g}%" + (" trendside" if self.trend_side else ""))


@dataclass(frozen=True)
class Candidate:
    geom: Geom
    band: tuple[float, float]
    cost_cap: float
    regime: str
    target: float


def hhmm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if CACHE.exists():
        data = pd.read_pickle(CACHE)
        return data["m1"], data["d1"]
    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        frm, to = datetime(2024, 1, 1, tzinfo=UTC), datetime(2026, 11, 4, tzinfo=UTC)
        mt5.symbol_select(SYMBOL, True)
        m1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, frm, to))
        d1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_D1, datetime(2023, 1, 1, tzinfo=UTC), to))
    finally:
        mt5.shutdown()
    if m1.empty or d1.empty:
        raise SystemExit("no UK100 rates")
    for df in (m1, d1):
        df.index = pd.to_datetime(df.pop("time"), unit="s", utc=True)
    m1 = m1[["open", "high", "low", "close", "spread"]].astype(float)
    d1 = d1[["open", "high", "low", "close"]].astype(float)
    pd.to_pickle({"m1": m1, "d1": d1}, CACHE)
    return m1, d1


def back_window(m1: pd.DataFrame) -> tuple[pd.Timestamp, pd.Timestamp]:
    return pd.Timestamp(m1.index.min()).tz_convert("UTC").normalize(), BACK_END


def profile_main() -> int:
    m1, d1 = load()
    lon = m1.index.tz_convert(ZONES["LON"])
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")
    print(f"D1 {d1.index.min()} -> {d1.index.max()} ({len(d1)} bars) sample={list(d1.index[:3])}")
    wd = lon.dayofweek < 5
    sp = m1.loc[wd, "spread"].groupby(lon[wd].hour).median()
    print("weekday median spread (points) by London hour:")
    print(sp.round(0).to_string())
    tip = (m1.index >= TIP[0]) & (m1.index < TIP[1]) & wd
    move = (m1["high"] - m1["low"])[tip]
    mins = lon[tip].hour * 60 + lon[tip].minute
    # busiest 15-minute buckets during the cash day
    bucket = (mins // 15) * 15
    top = move.groupby(bucket).mean().sort_values(ascending=False).head(12)
    print("tip mean M1 range, top London minutes:")
    print([f"{int(k)//60:02d}:{int(k)%60:02d}={v:.2f}" for k, v in top.items()])
    return 0


def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom, targets=TARGETS) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    half = sp_pts * POINT / 2.0
    o, h, l, c = (m1[k].to_numpy() + half for k in ("open", "high", "low", "close"))
    h_ts = hctx.index.as_unit("ns").asi8
    h_pct, h_vol, h_trend, h_er = (hctx[k].to_numpy() for k in ("atr_pct", "vol", "trend", "er50"))
    d_idx = {d: i for i, d in enumerate(dctx.index)}
    d_atr, d_trend = dctx["atr_prev"].to_numpy(), dctx["trend_prev"].to_numpy()
    tz = ZONES[g.zone]
    rs, rm, ee, ex = hhmm(g.start), g.minutes, hhmm(g.entry_end), hhmm(g.exit_at)
    last_days = last_trading_days(m1.index)
    start_day = m1.index.min().tz_convert("UTC").date()
    rows = []

    def utc_ns(day, minutes):
        return pd.Timestamp(datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz)).value

    def hx(t):
        return max(0, int(np.searchsorted(h_ts, t, side="right")) - 1)

    for day in pd.date_range(start_day, (TIP[1] - pd.Timedelta(days=1)).date(), freq="D"):
        if day.dayofweek >= 5:
            continue
        t_rs, t_re, t_ee, t_ex = (utc_ns(day, m) for m in (rs, rs + rm, ee, ex))
        i_rs, i_re, i_ee, i_ex = np.searchsorted(ts, [t_rs, t_re, t_ee, t_ex])
        if i_re - i_rs < max(1, rm // 2) or i_ex >= len(ts) or i_ee <= i_re:
            continue
        server_day = pd.Timestamp(t_re, tz="UTC").normalize()
        di = d_idx.get(server_day)
        if server_day in last_days or di is None:
            continue
        hi, lo = h[i_rs:i_re].max(), l[i_rs:i_re].min()
        rng = hi - lo
        atr = d_atr[di]
        if rng <= 0 or not np.isfinite(atr):
            continue
        spread = sp_pts[i_rs:i_re].mean() * POINT
        buf = max(g.buf_spread_mult * spread, rng * g.buf_pct / 100.0)
        mid = (hi + lo) / 2.0
        be, se = hi + buf, lo - buf
        bsl, ssl = (mid, mid) if g.stop == "mid" else (lo, hi)
        trend_prev = d_trend[di]
        j = hx(t_re)
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": int(day.dayofweek),
            "range_pts": rng, "atr_pct": 100.0 * rng / atr, "cost_pct": 100.0 * spread / rng,
            "trend_prev": trend_prev, "vol_pct_re": h_pct[j], "filled": False,
        }
        open0 = o[i_re]
        hb = first(h[i_re:i_ee] >= be) if open0 < be and (not g.trend_side or trend_prev > 0) else -1
        sb = first(l[i_re:i_ee] <= se) if open0 > se and (not g.trend_side or trend_prev < 0) else -1
        if hb < 0 and sb < 0:
            rows.append(row)
            continue
        double = hb >= 0 and sb >= 0 and hb == sb
        if hb >= 0 and (sb < 0 or hb <= sb):
            side, f, entry, sl = 1, i_re + hb, max(be, o[i_re + hb]), bsl
        else:
            side, f, entry, sl = -1, i_re + sb, min(se, o[i_re + sb]), ssl
        risk = (entry - sl) * side
        # TargetR >= 1 => TP distance = target * risk >= risk = SL distance. Refuse anything else.
        if risk <= 0 or min(targets) < 1.0:
            rows.append(row)
            continue
        hx_f = hx(int(ts[f]))
        s_entry = sp_pts[f] * POINT
        row.update({
            "filled": True, "side": side, "fill_ts": pd.Timestamp(int(ts[f]), tz="UTC").isoformat(),
            "risk_pts": risk, "aligned": bool(side == row["trend_prev"]),
            "vol": h_vol[hx_f], "trend": h_trend[hx_f], "er50": h_er[hx_f],
        })
        fav = (h[f + 1:i_ex] - entry) if side == 1 else (entry - l[f + 1:i_ex])
        adv = (entry - l[f + 1:i_ex]) if side == 1 else (h[f + 1:i_ex] - entry)
        fill_adv = (entry - l[f]) if side == 1 else (h[f] - entry)
        fill_close = (c[f] - entry) * side
        sl_bar = 0 if (double or fill_adv >= risk) else (first(adv >= risk) + 1 if (adv >= risk).any() else -1)
        exit_mid = o[min(i_ex, len(o) - 1)]
        row["mfe_R"] = float(fav.max() / risk) if fav.size else 0.0
        for tr in targets:
            if tr < 1.0:
                continue
            tp_bar = 0 if fill_close >= tr * risk else (first(fav >= tr * risk) + 1 if (fav >= tr * risk).any() else -1)
            if sl_bar >= 0 and (tp_bar < 0 or sl_bar <= tp_bar):
                gross, kind, legs, s_exit = -1.0, "SL", 2, sp_pts[min(f + sl_bar, i_ex - 1)] * POINT
            elif tp_bar >= 0:
                gross, kind, legs, s_exit = tr, "TP", 1, sp_pts[min(f + tp_bar, i_ex - 1)] * POINT
            else:
                gross, kind, legs, s_exit = (exit_mid - entry) * side / risk, "TIME", 2, sp_pts[min(i_ex, len(sp_pts) - 1)] * POINT
            cost = s_entry + s_exit + 0.5 * s_entry + (0.5 * s_exit if legs == 2 else 0.0)
            row[f"R{tr}"], row[f"K{tr}"], row[f"C{tr}"] = gross, kind, cost / risk
        rows.append(row)
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["ts"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    return df


def trades(df: pd.DataFrame, band: tuple[float, float], cap: float, window: tuple, regime: str) -> pd.DataFrame:
    if df.empty:
        return df
    t = df[df["filled"] & (df["atr_pct"] >= band[0]) & (df["atr_pct"] <= band[1]) & (df["cost_pct"] <= cap)]
    t = t[(t["ts"] >= window[0]) & (t["ts"] < window[1])]
    if regime.startswith("volpct"):
        t = t[t["vol_pct_re"] >= float(regime[6:]) / 100.0]
    return t


def ev(t: pd.DataFrame, tr: float) -> dict:
    if t.empty or f"R{tr}" not in t.columns:
        return {"n": 0}
    return score(t[f"R{tr}"].to_numpy(float), t[f"C{tr}"].to_numpy(float))


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100 * s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


def grid() -> list[Geom]:
    out = []
    # LSE cash open. Flat at 16:25 London, before the 16:30 close.
    for start, mins, ex, stop, buf, ts in itertools.product(
        ("08:00", "08:15", "08:30"), (15, 30, 60), ("12:00", "16:00", "16:25"),
        ("opp", "mid"), (0.0, 5.0), (False, True),
    ):
        if hhmm(start) + mins >= hhmm("11:30"):
            continue
        out.append(Geom("LON", start, mins, "11:30", ex, stop, buf, 2.0, ts))
    # US cash open on the FTSE. 11:20 NY is 16:20 London in aligned DST (flat before the LSE close).
    for start, mins, stop, buf, ts in itertools.product(
        ("09:30", "09:45", "10:00"), (15, 30), ("opp", "mid"), (0.0, 5.0), (False, True),
    ):
        out.append(Geom("NY", start, mins, "11:00", "11:20", stop, buf, 2.0, ts))
    return out


def functional(row: pd.Series) -> bool:
    """Positive expectancy and WR above the frontier in both windows, payoff not crushed by design."""
    if row.n_tip < 25 or row.n_back < 20:
        return False
    if not (row.net_tip > 0 and row.net_back > 0 and row.ef_tip > 0 and row.ef_back > 0):
        return False
    if not (row.bm_tip > 0 and row.bm_back > 0):
        return False
    if row.TR < 1.0:
        return False
    # Functional mix: not a coin-flip harvest (WR very high, R crushed) and not a lottery.
    for wr, r in ((row.wr_tip, row.r_tip), (row.wr_back, row.r_back)):
        if not (0.38 <= wr <= 0.65 and r >= 0.90):
            return False
    return True


def sweep_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    back = back_window(m1)
    windows = {"tip": TIP, "back": back}
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")
    print(f"tip {TIP[0].date()} -> {TIP[1].date()} | back {back[0].date()} -> {back[1].date()}")
    geoms = grid()
    rows = []
    for gi, g in enumerate(geoms):
        df = simulate(m1, dctx, hctx, g)
        for band, cap, regime in itertools.product(ATR_BANDS, COST_CAPS, REGIMES):
            taken = {w: trades(df, band, cap, win, regime) for w, win in windows.items()}
            for tr in TARGETS:
                s = {w: ev(t, tr) for w, t in taken.items()}
                rec = {"key": g.key, **asdict(g), "band": str(band), "cap": cap, "regime": regime, "TR": tr}
                for w, x in s.items():
                    rec.update({
                        f"n_{w}": x.get("n", 0), f"net_{w}": x.get("net_R", np.nan), f"wr_{w}": x.get("WR", np.nan),
                        f"ef_{w}": x.get("EF_pp", np.nan), f"m_{w}": x.get("M_pp", np.nan), f"r_{w}": x.get("R", np.nan),
                        f"bm_{w}": x.get("BM_pp", np.nan), f"en_{w}": x.get("E_N", np.nan),
                    })
                rows.append(rec)
        if gi % 40 == 0:
            print(f"  {gi}/{len(geoms)}", flush=True)
    df = pd.DataFrame(rows)
    df["ok"] = df.apply(functional, axis=1)
    df["worst"] = df[["net_tip", "net_back"]].min(axis=1)
    df.to_csv(HERE / "_cycleorb_sweep.csv", index=False)

    pd.set_option("display.width", 240)
    pd.set_option("display.max_rows", 80)
    base = df[(df.band == "(0, 1000)") & (df.cap == 15.0) & (df.regime == "none") & (df.TR == 2.0) & ~df.trend_side & (df.buf_pct == 5.0)]
    print("\nBaseline (no band, cap 15, no vol filter, TR 2, buf 5%, both sides):")
    print(base.sort_values("net_tip", ascending=False)[
        ["key", "n_tip", "wr_tip", "r_tip", "net_tip", "n_back", "wr_back", "r_back", "net_back"]].to_string(index=False))
    print(f"\n{len(df)} variants; functional in both windows: {int(df.ok.sum())}")
    for col in ("zone", "start", "minutes", "exit_at", "stop", "buf_pct", "trend_side", "band", "cap", "regime", "TR"):
        g = df.groupby(col).agg(share_ok=("ok", "mean"), med_worst=("worst", "median"), n=("ok", "size"))
        print(g.round(3).to_string(), "\n")
    good = df[df.ok].sort_values("worst", ascending=False)
    cols = ["key", "band", "cap", "regime", "TR", "n_tip", "wr_tip", "r_tip", "net_tip", "ef_tip",
            "n_back", "wr_back", "r_back", "net_back", "ef_back", "worst"]
    print(good[cols].head(40).to_string(index=False))
    OUT.write_text(json.dumps({
        "generated_at": datetime.now(UTC).isoformat(), "symbol": SYMBOL,
        "tip": [str(x) for x in TIP], "back": [str(x) for x in back],
        "variants_total": int(len(df)), "functional_both": int(df.ok.sum()),
        "top": good.head(80)[cols].to_dict("records"),
    }, default=str), encoding="utf-8")
    print("wrote", OUT)
    return 0


# Centre of the London 08:15+60 opposite-stop plateau (vol tercile >= 33, range 10-50% of daily ATR, 2.5R).
CANDIDATE = Candidate(Geom("LON", "08:15", 60, "11:30", "16:25", "opp", 5.0, 2.0, False), (10, 50), 10.0, "volpct33", 2.5)


def regime_cells(t: pd.DataFrame, tr: float) -> dict:
    cells = {}
    total = float((t[f"R{tr}"] - t[f"C{tr}"]).sum())
    for (v, k), g in t.groupby(["vol", "trend"]):
        s = ev(g, tr)
        s["share_E"] = round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()) / total, 3) if total else None
        cells[f"{v}/{k}"] = s
    qual = {k: v for k, v in cells.items() if v["n"] >= 30}
    return {"cells": cells, "BM_worst_pp": min((v["BM_pp"] for v in qual.values()), default=None),
            "concentration": max((v["share_E"] for v in qual.values() if v["share_E"] is not None), default=None),
            "qualifying_cells": len(qual)}


def detail_main() -> int:
    cand = CANDIDATE
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    back = back_window(m1)
    windows = {"tip": TIP, "back": back, "all": (back[0], TIP[1])}
    g0 = cand.geom
    perturb_geoms = {
        "base": g0,
        "minutes-10%": replace(g0, minutes=max(5, round(g0.minutes * 0.9))),
        "minutes+10%": replace(g0, minutes=round(g0.minutes * 1.1)),
        "buf_pct-10%": replace(g0, buf_pct=max(0.0, g0.buf_pct * 0.9)),
        "buf_pct+10%": replace(g0, buf_pct=g0.buf_pct * 1.1 if g0.buf_pct else 1.0),
    }
    tr = cand.target
    targets = tuple(sorted({tr, round(max(1.0, tr * 0.9), 3), round(tr * 1.1, 3), *TARGETS}))
    sims = {k: simulate(m1, dctx, hctx, g, targets) for k, g in perturb_geoms.items()}
    base = sims["base"]

    def sel(df, win, band=cand.band, cap=cand.cost_cap, regime=cand.regime):
        return trades(df, band, cap, win, regime)

    out = {"candidate": {"geom": asdict(g0), "band": cand.band, "cost_cap": cand.cost_cap,
                         "regime": cand.regime, "target": tr}}
    for name, win in windows.items():
        t = sel(base, win)
        out[name] = ev(t, tr)
        if len(t):
            out[name]["exits"] = t[f"K{tr}"].value_counts().to_dict()
            out[name]["trades_per_month"] = round(len(t) / max(1, t["month"].nunique()), 1)
            out[name]["median_risk_pts"] = round(float(t["risk_pts"].median()), 2)
            out[name]["tp_lt_sl"] = 0
        print(f"{name:<5} {fmt(out[name])} exits={out[name].get('exits')} tpm={out[name].get('trades_per_month')} "
              f"risk={out[name].get('median_risk_pts')}pt")

    t_all, t_tip = sel(base, windows["all"]), sel(base, TIP)
    out["months_all"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_all.groupby("month")}
    out["months_tip"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_tip.groupby("month")}
    print("monthly net R (all):", out["months_all"])

    pert = {}
    for k, df in sims.items():
        if k != "base":
            pert[k] = {w: ev(sel(df, win), tr).get("net_R", float("nan")) for w, win in (("tip", TIP), ("back", back))}
    lo, hi = cand.band
    moves = []
    if lo > 0:
        moves += [("band_lo-10%", (lo * 0.9, hi)), ("band_lo+10%", (lo * 1.1, hi))]
    if hi < 1000:
        moves += [("band_hi-10%", (lo, hi * 0.9)), ("band_hi+10%", (lo, hi * 1.1))]
    for k, b in moves:
        pert[k] = {w: ev(sel(base, win, band=b), tr).get("net_R", float("nan")) for w, win in (("tip", TIP), ("back", back))}
    for k, x in (("cap-10%", cand.cost_cap * 0.9), ("cap+10%", cand.cost_cap * 1.1)):
        pert[k] = {w: ev(sel(base, win, cap=x), tr).get("net_R", float("nan")) for w, win in (("tip", TIP), ("back", back))}
    for k, x in (("target-10%", round(max(1.0, tr * 0.9), 3)), ("target+10%", round(tr * 1.1, 3))):
        pert[k] = {w: ev(sel(base, win), x).get("net_R", float("nan")) for w, win in (("tip", TIP), ("back", back))}
    if cand.regime.startswith("volpct"):
        v = float(cand.regime[6:])
        for k, x in (("volpct-10%", v * 0.9), ("volpct+10%", v * 1.1)):
            pert[k] = {w: ev(sel(base, win, regime=f"volpct{x:g}"), tr).get("net_R", float("nan"))
                       for w, win in (("tip", TIP), ("back", back))}
    out["perturbation_net_R"] = pert
    both_pos = 0
    for k, v in pert.items():
        ok = v["tip"] > 0 and v["back"] > 0
        both_pos += int(ok)
        print(f"  perturb {k:<14} tip {v['tip']:+.3f}  back {v['back']:+.3f}  {'OK' if ok else 'FLIP'}")
    out["perturbation_both_positive"] = f"{both_pos}/{len(pert)}"

    out["targets_all"] = {str(x): ev(t_all, x) for x in targets if x >= 1.0}
    for x, s in out["targets_all"].items():
        print(f"  TR {x:<5} {fmt(s)}")

    gross, c = t_all[f"R{tr}"].to_numpy(float), t_all[f"C{tr}"].to_numpy(float)
    out["cost_stress"] = {f"x{m}": score(gross, c * m)["EF_pp"] for m in (1.5, 2.0)}
    out["regime"] = regime_cells(t_all, tr)
    print("cost stress EF:", out["cost_stress"], "| BM_worst", out["regime"]["BM_worst_pp"], "conc", out["regime"]["concentration"])
    for k, v in out["regime"]["cells"].items():
        print(f"  cell {k:<14} {fmt(v)} share={v['share_E']}")

    net = gross - c
    months = max(1, t_all["month"].nunique())
    sigma = float(net.std(ddof=1)) if net.size > 1 else float("nan")
    out["kelly_cont"] = round(float(net.mean()) / sigma ** 2, 4) if sigma and sigma > 0 else None
    out["mc2"] = [monte_carlo(net, f, months) for f in (0.005, 0.01, 0.015)]
    print("Kelly", out["kelly_cont"])
    for r in out["mc2"]:
        print("  MC-2", r)
    out["dow_all"] = {int(k): round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3) for k, g in t_all.groupby("dow")}
    out["side_all"] = {int(k): round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3) for k, g in t_all.groupby("side")}
    print("DOW", out["dow_all"], "side", out["side_all"])
    (HERE / "cycleorb_m5_6m_audit.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print("wrote", HERE / "cycleorb_m5_6m_audit.json")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if sys.argv[1:] else "sweep"
    raise SystemExit({"profile": profile_main, "sweep": sweep_main, "detail": detail_main}[mode]())
