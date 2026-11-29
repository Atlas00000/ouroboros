"""CycleORB (XOM = YWO `Exxon`, M5 chart) — 6-month review + parameter sweep, scored with the unified edge framework.

Data comes from the MT5 terminal (YWO-Trade, server clock = UTC+0), cached once to `_xom_m1d1.pkl`:
  M1 bid bars with per-bar spread, broker D1 bars. `Exxon` is quoted only in US cash hours (09:30-15:59 New York),
  contract = 1 share, min volume 1 share, spread-only account (no commission), spread ~0.36 USD quoted.
  Broker history before 2025-06-09 is stamped UTC+3 (cash open at 16:30 / 17:30). Those days are detected from
  the first bar of the day and shifted to UTC here. The Strategy Tester replays the raw stamps, so tester runs
  with InpServerFixedOffsetH=0 are only valid from the switch day printed by `fetch`.
  The same old history records a 0-1 point spread (not real); it is replaced by the measured 2025-06+ median spread
  for that New York minute (~0.29 USD, 0.43 USD in the 09:30 bar). M1 depth starts 2024-07; there are no bars at
  all 2026-05-12 -> 2026-06-30 (broker gap), so the tip holds 7 May sessions + July-October.

Per-trade mirror of CycleORB v1.06, New York setup:
  range = M1 bid high/low over [start, start+minutes) New York time; spread = range-window mean M1 spread
  filters: range % of previous D1 ATR(14) in band; spread % of range <= cost cap; optional H1 ATR(20) percentile
  (500 H1 bars) at range end >= floor (EA InpMinVolPct)
  OCO stops at hi + buf / lo - buf, buf = max(spread_mult x spread, pct x range); SL = opposite edge (or mid);
  TP = level +/- TargetR x (level - SL), TargetR >= 1 (never TP < SL); pending cancelled at entry end, flat at exit.
Bid/ask path as in MT5 (ask = bid + bar spread): buy stops, sell SL and sell TP trigger on the ask, the rest on the
bid. Conservative M1 resolution (SL wins ambiguous bars). Gross R is measured on mid; costs (framework section 4.1)
= measured spread crossing (half spread per leg) + default slippage 0.5 x spread per market leg, entering as Leak.

Windows: tip = last 6 complete months (2026-05-01 -> 2026-10-31) = the review;
         back = 2024-09-01 (D1 ATR + H1 percentile warm-up after the 2024-07 M1 depth start) -> 2026-04-30.

Usage:
  py -3.12 research/assets/XOM/_cycleorb_xom_m5_6m_review.py fetch     # pull + cache MT5 data (needs terminal)
  py -3.12 research/assets/XOM/_cycleorb_xom_m5_6m_review.py           # sweep (add `gated` for the 14:30 UTC session)
  py -3.12 research/assets/XOM/_cycleorb_xom_m5_6m_review.py detail    # candidate deep-dive (CANDIDATE below)
  py -3.12 research/assets/XOM/_cycleorb_xom_m5_6m_review.py wf        # anchored walk-forward (G2)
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
from _cycleorb_de40_m5_6m_review import (
    daily_ctx,
    first,
    h1_ctx,
    last_trading_days,
    monte_carlo,
    score,
)

SYMBOL = "Exxon"
POINT = 0.01
NY = ZoneInfo("America/New_York")
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-01", tz="UTC"))
BACK = (pd.Timestamp("2024-09-01", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
SPREAD_SWITCH = pd.Timestamp("2025-06-09", tz="UTC")  # first day with a real recorded spread
TARGETS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)
ATR_BANDS = ((0, 1000), (10, 40), (15, 50), (20, 60), (25, 80), (30, 100), (40, 150))
COST_CAPS = (10.0, 15.0, 20.0, 30.0, 100.0)
REGIMES = ("none", "volpct25", "volpct33", "volpct50")  # EA v1.04 can run these
RESEARCH_REGIMES = ("aligned", "not_high_vol", "trending", "ranging")  # aligned ~ InpTrendSideOnly; others need new EA code
HERE = Path(__file__).parent
CACHE = HERE / "_xom_m1d1.pkl"
OUT = HERE / "cycleorb_m5_6m_review.json"


@dataclass(frozen=True)
class Geom:
    start: str
    minutes: int
    entry_end: str
    exit_at: str
    stop: str = "opp"  # opp | mid
    buf_pct: float = 5.0
    buf_spread_mult: float = 2.0
    arm_utc: str = ""  # broker trade-session open (server = UTC); orders cannot be armed before it. "" = range end

    @property
    def key(self) -> str:
        return (f"NY {self.start}+{self.minutes} ee{self.entry_end} x{self.exit_at} {self.stop} buf{self.buf_spread_mult:g}s/{self.buf_pct:g}%"
                + (f" arm>={self.arm_utc}Z" if self.arm_utc else ""))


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


# ----------------------------------------------------------------- data
def fetch_main() -> int:
    import MetaTrader5 as mt5

    if not mt5.initialize(timeout=120000):
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        mt5.symbol_select(SYMBOL, True)
        mt5.copy_rates_from_pos(SYMBOL, mt5.TIMEFRAME_M1, 0, 50000)  # triggers history sync to now
        frm, to = datetime(2024, 1, 1, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC)
        m1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, frm, to))
        d1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_D1, frm, to))
    finally:
        mt5.shutdown()
    for df in (m1, d1):
        df.index = pd.to_datetime(df.pop("time"), unit="s", utc=True)
    m1 = m1[["open", "high", "low", "close", "spread"]].astype(float)
    d1 = d1[["open", "high", "low", "close"]]
    pd.to_pickle({"m1": m1, "d1": d1}, CACHE)
    first_bar = m1.index.to_series().groupby(m1.index.date).min()
    shifted = first_bar[first_bar.dt.hour >= 16]
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars) | D1 {len(d1)} bars")
    print(f"UTC+3-stamped days: {len(shifted)}, last {shifted.index.max()} | first true-UTC day after: "
          f"{first_bar[first_bar.index > shifted.index.max()].index.min()}")
    print("wrote", CACHE)
    return 0


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not CACHE.exists():
        raise SystemExit(f"no cache, run `fetch` first ({CACHE})")
    data = pd.read_pickle(CACHE)
    m1, d1 = data["m1"], data["d1"]
    # Days whose first bar is at/after 16:00 are stamped UTC+3 (cash open 16:30 / 17:30): shift them to true UTC.
    # D1 bars keep their dates: the whole cash session sits inside one calendar day either way.
    day = m1.index.normalize()
    first_hour = pd.Series(m1.index.hour, index=m1.index).groupby(day).transform("min")
    old = (first_hour >= 16).to_numpy()
    m1 = m1.copy()
    m1.index = m1.index.where(~old, m1.index - pd.Timedelta(hours=3))
    m1 = m1.sort_index()
    ny = m1.index.tz_convert(NY)
    minute = pd.Series(ny.hour * 60 + ny.minute, index=m1.index)
    real = m1.index >= SPREAD_SWITCH
    profile = m1.loc[real, "spread"].groupby(minute[real]).median()
    m1.loc[~real, "spread"] = minute[~real].map(profile).fillna(profile.median()).to_numpy()
    return m1, d1


# ----------------------------------------------------------------- simulation
def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom, targets=TARGETS) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    sp = sp_pts * POINT
    o, h, l, c = (m1[k].to_numpy() for k in ("open", "high", "low", "close"))  # bid
    ao, ah, al, ac = o + sp, h + sp, l + sp, c + sp  # ask
    rs, rm, ee, ex = hhmm(g.start), g.minutes, hhmm(g.entry_end), hhmm(g.exit_at)
    last_days = last_trading_days(m1.index)
    rows = []

    def utc_ns(day, minutes):
        return pd.Timestamp(datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=NY)).value

    for day in pd.date_range(BACK[0].date(), (TIP[1] - pd.Timedelta(days=1)).date(), freq="D"):
        if day.dayofweek >= 5:
            continue
        t_rs, t_re, t_ee, t_ex = (utc_ns(day, m) for m in (rs, rs + rm, ee, ex))
        i_rs, i_re, i_ee, i_ex = np.searchsorted(ts, [t_rs, t_re, t_ee, t_ex])
        if i_re - i_rs < max(1, rm // 2) or i_ex >= len(ts) or i_ee <= i_re:
            continue
        if pd.Timestamp(ts[i_rs], tz="UTC").tz_convert(NY).date() != day.date():  # no quotes that day
            continue
        i_arm = i_re
        if g.arm_utc:  # EA v1.05+: evaluation waits for the trade session; the range itself is unchanged
            a = hhmm(g.arm_utc)
            t_arm = pd.Timestamp(datetime(day.year, day.month, day.day, a // 60, a % 60, tzinfo=UTC)).value
            i_arm = max(i_re, int(np.searchsorted(ts, t_arm)))
        if i_ee <= i_arm:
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
        hx_re = hctx.asof(pd.Timestamp(t_re, tz="UTC"))
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": day.dayofweek,
            "range_pts": rng / POINT, "atr_pct": 100 * rng / atr, "cost_pct": 100 * spread / rng,
            "trend_prev": trend_prev, "vol_pct_re": hx_re["atr_pct"], "filled": False,
        }
        # EA room check at arming: buy stop needs ask below the level, sell stop needs bid above it
        hb = first(ah[i_arm:i_ee] >= be) if ao[i_arm] < be else -1
        sb = first(l[i_arm:i_ee] <= se) if o[i_arm] > se else -1
        if hb < 0 and sb < 0:
            rows.append(row)
            continue
        double = hb >= 0 and sb >= 0 and hb == sb
        if hb >= 0 and (sb < 0 or hb <= sb):
            side, f, level, sl = 1, i_arm + hb, be, bsl
            entry = max(be, ao[f])
        else:
            side, f, level, sl = -1, i_arm + sb, se, ssl
            entry = min(se, o[f])
        risk = (entry - sl) * side
        if risk <= 0:
            rows.append(row)
            continue
        hx = hctx.asof(pd.Timestamp(ts[f], tz="UTC"))
        s_entry = sp[f]
        row.update({
            "filled": True, "side": side, "fill_ts": pd.Timestamp(ts[f], tz="UTC").isoformat(),
            "risk_pts": risk / POINT, "aligned": bool(side == row["trend_prev"]),
            "vol": hx["vol"], "trend": hx["trend"], "er50": hx["er50"],
        })
        k = slice(f + 1, i_ex)
        if side == 1:  # long closes on the bid
            fav, adv_px, fill_sl, close_f, x_open, time_px = h[k], l[k], l[f] <= sl, c[f], o[k], o[i_ex]
            sl_hit = adv_px <= sl
        else:  # short closes on the ask
            fav, adv_px, fill_sl, close_f, x_open, time_px = al[k], ah[k], ah[f] >= sl, ac[f], ao[k], ao[i_ex]
            sl_hit = adv_px >= sl
        sl_bar = 0 if (double or fill_sl) else (first(sl_hit) + 1 if sl_hit.any() else -1)
        row["mfe_R"] = float(((fav - entry) * side).max() / risk) if fav.size else 0.0
        for tr in targets:
            tp = level + tr * (level - sl)  # EA: TP from the order level, TargetR x stop distance
            tp_hit = (fav - tp) * side >= 0
            tp_bar = 0 if (close_f - tp) * side >= 0 else (first(tp_hit) + 1 if tp_hit.any() else -1)
            if sl_bar >= 0 and (tp_bar < 0 or sl_bar <= tp_bar):
                gap = x_open[sl_bar - 1] if sl_bar > 0 else sl
                exit_px = min(sl, gap) if side == 1 else max(sl, gap)
                kind, market, s_exit = "SL", True, sp[min(f + sl_bar, i_ex - 1)]
            elif tp_bar >= 0:
                exit_px, kind, market, s_exit = tp, "TP", False, sp[min(f + tp_bar, i_ex - 1)]
            else:
                exit_px, kind, market, s_exit = time_px, "TIME", True, sp[i_ex]
            crossing = (s_entry + s_exit) / 2  # bid/ask fills vs mid
            gross = ((exit_px - entry) * side + crossing) / risk
            cost = crossing + 0.5 * s_entry + (0.5 * s_exit if market else 0.0)
            row[f"R{tr}"], row[f"K{tr}"], row[f"C{tr}"] = gross, kind, cost / risk
        rows.append(row)
    df = pd.DataFrame(rows)
    for tr in targets:  # a geometry with no fills still needs the outcome columns
        for k in ("R", "K", "C"):
            if f"{k}{tr}" not in df:
                df[f"{k}{tr}"] = np.nan
    if not df["filled"].any():
        print("no fills:", g.key)
    df["ts"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    return df


# ----------------------------------------------------------------- selection + scoring
def trades(df: pd.DataFrame, band: tuple[float, float], cost_cap: float, window: tuple, regime: str = "none") -> pd.DataFrame:
    t = df[df["filled"] & (df["atr_pct"] >= band[0]) & (df["atr_pct"] <= band[1]) & (df["cost_pct"] <= cost_cap)]
    t = t[(t["ts"] >= window[0]) & (t["ts"] < window[1])]
    if regime.startswith("volpct"):  # EA InpMinVolPct
        t = t[t["vol_pct_re"] >= float(regime[6:]) / 100]
    elif regime == "aligned":  # astype: an empty object column would otherwise select columns, not rows
        t = t[t["aligned"].astype(bool)]
    elif regime in ("trending", "ranging"):
        t = t[t["trend"] == regime]
    elif regime == "not_low_vol":
        t = t[t["vol"] != "low"]
    elif regime == "not_high_vol":
        t = t[t["vol"] != "high"]
    return t


def ev(t: pd.DataFrame, tr: float) -> dict:
    return score(t[f"R{tr}"].to_numpy(float), t[f"C{tr}"].to_numpy(float))


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


GATED = "gated" in sys.argv  # broker trade session 14:30-21:00 UTC all year (Friday to 20:55), as YWO's US shares
ARM = "14:30" if GATED else ""
SFX = "_gated" if GATED else ""


def grid() -> list[Geom]:
    """Same geometries with and without the session gate, so the two sweeps join on the ungated key.
    Exits stop at 15:50: the broker's Friday session ends 15:55 New York in winter."""
    return [Geom(start, mins, ee, ex, stop, pct, mult, ARM)
            for start, mins, ee, ex, stop, (mult, pct) in itertools.product(
                ("09:30", "09:45", "10:00", "10:30"), (15, 30, 60, 90), ("11:30", "13:00"), ("12:00", "14:00", "15:50"),
                ("opp", "mid"), ((1.0, 0.0), (2.0, 5.0), (1.0, 10.0)))
            if hhmm(start) + mins < hhmm(ee) < hhmm(ex)]


def sweep_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")

    rows = []
    for g in grid():
        df = simulate(m1, dctx, hctx, g)
        for band, cap, regime in itertools.product(ATR_BANDS, COST_CAPS, REGIMES + RESEARCH_REGIMES):
            t_tip, t_back = trades(df, band, cap, TIP, regime), trades(df, band, cap, BACK, regime)
            for tr in TARGETS:
                tip, back = ev(t_tip, tr), ev(t_back, tr)
                rows.append({"key": g.key, "geo": replace(g, arm_utc="").key, **asdict(g),
                             "band": str(band), "cap": cap, "regime": regime, "TR": tr,
                             "nt": tip.get("n", 0), "nb": back.get("n", 0),
                             "tip": tip.get("net_R", np.nan), "back": back.get("net_R", np.nan),
                             "wrt": tip.get("WR", np.nan), "wrb": back.get("WR", np.nan),
                             "eft": tip.get("EF_pp", np.nan), "efb": back.get("EF_pp", np.nan),
                             "mt": tip.get("M_pp", np.nan), "mb": back.get("M_pp", np.nan),
                             "rt": tip.get("R", np.nan), "rb": back.get("R", np.nan)})
    df = pd.DataFrame(rows)
    # Expectancy must be positive in true R after costs as well as above the frontier: with many time exits AL << 1R,
    # so EF (which reads c_R in AL units) can be positive while the net R per trade is negative.
    df["both"] = ((df.eft > 0) & (df.efb > 0) & (df.tip > 0) & (df.back > 0) & (df.nt >= 30) & (df.nb >= 120))
    df["pooled"] = (df.tip * df.nt + df.back * df.nb) / (df.nt + df.nb)
    df.to_csv(HERE / f"_cycleorb_sweep{SFX}.csv", index=False)

    pd.set_option("display.width", 250)
    base = df[(df.band == "(0, 1000)") & (df.cap == 20.0) & (df.regime == "none") & (df.TR == 2.0)]
    print("\nBaseline (no band, cap 20, no regime, TR 2):\n",
          base.sort_values("pooled", ascending=False)[["key", "nt", "tip", "nb", "back", "wrt", "wrb"]].head(25).to_string())
    for col in ("start", "minutes", "exit_at", "stop", "buf_pct", "band", "cap", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), med_pooled=("pooled", "median"),
                                  nt=("nt", "median"), nb=("nb", "median")).round(3).to_string(), "\n")
    both = df[df.both].copy()
    both["worst"] = both[["tip", "back"]].min(axis=1)
    print(f"{len(df)} variants; EF > 0 and net R > 0 in both windows (n_tip>=30, n_back>=120): {len(both)}")
    print(both.sort_values("worst", ascending=False)[
        ["key", "band", "cap", "regime", "TR", "nt", "wrt", "rt", "tip", "nb", "wrb", "rb", "back", "efb", "mb"]].head(60).to_string())
    OUT.with_stem(OUT.stem + SFX).write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "symbol": SYMBOL,
                               "gated": GATED, "tip": [str(x) for x in TIP], "back": [str(x) for x in BACK],
                               "variants_total": len(df), "both_positive_total": int(df.both.sum()),
                               "top_both": both.sort_values("worst", ascending=False).head(200).to_dict("records")},
                              default=str), encoding="utf-8")
    print("wrote", OUT)
    return 0


# ----------------------------------------------------------------- candidate deep-dive
# No positive candidate exists on XOM. Research preset = least-negative EA-runnable cell that is identical with and
# without the 14:30 UTC session gate (range ends 10:30 NY); TargetR 1.0-3.0 give the same result (12:00 exit first)
CANDIDATE = Candidate(Geom("09:30", 60, "11:30", "12:00", "opp", 0.0, 1.0), (40, 150), 30.0, "none", 1.5)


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


def detail_main() -> int:
    cand = CANDIDATE
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    g0 = cand.geom
    perturb_geoms = {
        "base": g0,
        "minutes-10%": replace(g0, minutes=max(1, round(g0.minutes * 0.9))),
        "minutes+10%": replace(g0, minutes=round(g0.minutes * 1.1)),
        "buf_pct-10%": replace(g0, buf_pct=g0.buf_pct * 0.9),
        "buf_pct+10%": replace(g0, buf_pct=g0.buf_pct * 1.1),
        "buf_mult-10%": replace(g0, buf_spread_mult=g0.buf_spread_mult * 0.9),
        "buf_mult+10%": replace(g0, buf_spread_mult=g0.buf_spread_mult * 1.1),
    }
    tr = cand.target
    targets = tuple(sorted({tr, round(tr * 0.9, 3), round(tr * 1.1, 3), *TARGETS, 3.5, 4.0}))
    sims = {k: simulate(m1, dctx, hctx, g, targets) for k, g in perturb_geoms.items()}
    base = sims["base"]
    out = {"candidate": {"geom": asdict(g0), "band": cand.band, "cost_cap": cand.cost_cap, "regime": cand.regime, "target": tr}}

    def sel(df, win, band=cand.band, cap=cand.cost_cap, regime=cand.regime):
        return trades(df, band, cap, win, regime)

    full = (BACK[0], TIP[1])
    for name, win in (("tip", TIP), ("back", BACK), ("all", full)):
        t = sel(base, win)
        out[name] = ev(t, tr)
        out[name]["exits"] = t[f"K{tr}"].value_counts().to_dict()
        out[name]["trades_per_month"] = round(len(t) / max(1, t["month"].nunique()), 1)
        out[name]["median_risk_pts"] = round(float(t["risk_pts"].median()), 1)
        print(f"{name:<5} {fmt(out[name])} E_N={out[name]['E_N']:+.3f} c_R={out[name]['c_R']:.3f} exits={out[name]['exits']} "
              f"tpm={out[name]['trades_per_month']} risk={out[name]['median_risk_pts']}pt")

    t_all, t_tip = sel(base, full), sel(base, TIP)
    out["months_tip"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_tip.groupby("month")}
    out["months_all"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_all.groupby("month")}
    print("monthly net R (tip):", out["months_tip"])
    print("monthly net R (all):", out["months_all"])

    pert = {}
    for k, df in sims.items():
        if k != "base":
            pert[k] = {w: ev(sel(df, win), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    lo, hi = cand.band
    band_moves = ((("band_lo-10%", (lo * 0.9, hi)), ("band_lo+10%", (lo * 1.1, hi))) if lo > 0 else ()) + \
                 ((("band_hi-10%", (lo, hi * 0.9)), ("band_hi+10%", (lo, hi * 1.1))) if hi < 1000 else ())
    for k, b in band_moves:
        pert[k] = {w: ev(sel(base, win, band=b), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    for k, x in (("cap-10%", cand.cost_cap * 0.9), ("cap+10%", cand.cost_cap * 1.1)):
        pert[k] = {w: ev(sel(base, win, cap=x), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    for k, x in (("target-10%", round(tr * 0.9, 3)), ("target+10%", round(tr * 1.1, 3))):
        if x >= 1.0:
            pert[k] = {w: ev(sel(base, win), x)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    if cand.regime.startswith("volpct"):
        v = float(cand.regime[6:])
        for k, x in (("volpct-10%", v * 0.9), ("volpct+10%", v * 1.1)):
            pert[k] = {w: ev(sel(base, win, regime=f"volpct{x:g}"), tr)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}
    out["perturbation_net_R"] = pert
    for k, v in pert.items():
        print(f"  perturb {k:<13} tip {v['tip']:+.3f}  back {v['back']:+.3f}")

    out["targets_all"] = {x: ev(t_all, x) for x in targets if x >= 1.0}
    for x, s in out["targets_all"].items():
        print(f"  TR {x:<5} {fmt(s)}")

    gross, c = t_all[f"R{tr}"].to_numpy(float), t_all[f"C{tr}"].to_numpy(float)
    out["cost_stress"] = {f"x{m}": score(gross, c * m)["EF_pp"] for m in (1.5, 2.0)}
    out["regime"] = regime_cells(t_all, tr)
    print("cost stress EF:", out["cost_stress"], "| BM_worst", out["regime"]["BM_worst_pp"], "conc", out["regime"]["concentration"])
    for k, v in out["regime"]["cells"].items():
        print(f"  cell {k:<14} {fmt(v)} share={v['share_E']}")

    net = gross - c
    months = t_all["month"].nunique()
    out["kelly_cont"] = round(float(net.mean()) / float(net.std(ddof=1)) ** 2, 4)
    out["mc2"] = [monte_carlo(net, f, months) for f in (0.005, 0.01, 0.015, 0.02)]
    print("Kelly (continuous):", out["kelly_cont"])
    for r in out["mc2"]:
        print("  MC-2", r)
    out["dow_all_netR"] = {int(k): round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3) for k, g in t_all.groupby("dow")}
    print("DOW net R (all):", out["dow_all_netR"])

    (HERE / "cycleorb_m5_6m_audit.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print("wrote", HERE / "cycleorb_m5_6m_audit.json")
    return 0


# ----------------------------------------------------------------- walk-forward (G2)
# 26 months of usable M1 cannot hold 4 x 6-month OOS folds after an IS warm-up: 4 folds of 5-7 months (framework 7.2 minimum fold count kept)
WF_OOS = [pd.Timestamp(d, tz="UTC") for d in ("2025-01-01", "2025-06-01", "2025-11-01", "2026-04-01", "2026-11-01")]


def walkforward_main() -> int:
    """Framework G2 (section 7.2): anchored IS from the data start, 4 contiguous 6-month OOS folds, parameters re-selected
    per fold on IS only with the frozen objective max E_N s.t. EF > M (n_IS >= 60); fallback max E_N s.t. EF > 0."""
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    pools = {}
    for g in grid():
        df = simulate(m1, dctx, hctx, g)
        for band, cap, regime in itertools.product(ATR_BANDS, COST_CAPS, REGIMES):
            pools[(g, band, cap, regime)] = trades(df, band, cap, (BACK[0], TIP[1]), regime)
    preset = (CANDIDATE.geom, CANDIDATE.band, CANDIDATE.cost_cap, CANDIDATE.regime)

    folds, is_all, oos_all, preset_oos = [], [], [], []
    for lo, hi in itertools.pairwise(WF_OOS):
        best = None
        for key, t in pools.items():
            t_is = t[t["ts"] < lo]
            if len(t_is) < 60:
                continue
            for tr in TARGETS:
                s = ev(t_is, tr)
                rank = (s["EF_pp"] > s["M_pp"], s["EF_pp"] > 0, s["E_N"])
                if best is None or rank > best[0]:
                    best = (rank, key, tr, s)
        rank, key, tr, s_is = best
        t = pools[key]
        t_is, t_oos = t[t["ts"] < lo], t[(t["ts"] >= lo) & (t["ts"] < hi)]
        s_oos = ev(t_oos, tr)
        is_all.append(t_is[[f"R{tr}", f"C{tr}"]].set_axis(["R", "C"], axis=1))
        oos_all.append(t_oos[[f"R{tr}", f"C{tr}"]].set_axis(["R", "C"], axis=1))
        p = pools[preset]
        p_oos = p[(p["ts"] >= lo) & (p["ts"] < hi)]
        preset_oos.append(p_oos[[f"R{CANDIDATE.target}", f"C{CANDIDATE.target}"]].set_axis(["R", "C"], axis=1))
        g, band, cap, regime = key
        folds.append({"oos": [str(lo.date()), str(hi.date())], "selected": f"{g.key} atr{band} cap{cap:g} {regime} TR{tr}",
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
    mode = sys.argv[1] if sys.argv[1:] else "sweep"
    raise SystemExit({"fetch": fetch_main, "sweep": sweep_main, "detail": detail_main, "wf": walkforward_main}[mode]())
