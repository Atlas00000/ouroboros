"""CycleORB (AAPL = YWO `Apple`, M5 chart) — 6-month review + parameter sweep, scored with the unified edge framework.

Data comes straight from the running MT5 terminal (YWO-Trade, server clock = UTC+0):
  M1 bid bars with per-bar spread, broker D1 bars. `Apple` is quoted only in US cash hours (09:30-15:59 New York),
  contract = 1 share, spread-only account (no commission), spread ~0.30 USD all session.
  Broker history before 2025-06-18 is stamped UTC+3 and is shifted to UTC here. The Strategy Tester replays the raw
  stamps, so tester runs with InpServerFixedOffsetH=0 are only valid from 2025-06-18.

Per-trade mirror of CycleORB v1.04, New York setup (same rules as the DE40 review script):
  range = M1 high/low over [start, start+minutes) New York time; spread = range-window mean M1 spread
  filters: range % of previous D1 ATR(14) in band; spread % of range <= cost cap; optional H1 ATR(20) percentile
  (500 H1 bars) at range end >= floor (EA InpMinVolPct)
  OCO stops at hi + buf / lo - buf, buf = max(spread_mult x spread, pct x range); SL = opposite edge (or mid);
  TP = TargetR x SL distance, TargetR >= 1 (never TP < SL); pending cancelled at entry end, flat at exit.
Mid-price path, conservative M1 resolution (SL wins ambiguous bars). Costs = framework section 4.1 defaults
(entry + exit spread + 0.5 x spread slippage per market leg), measured per event, entering once as Leak.
Generic pieces (framework score, Monte Carlo, D1/H1 context) are imported from the DE40 review script.

Windows: tip = last 6 complete months (2026-05-01 -> 2026-10-31) = the review;
         back = 2024-02-15 (D1 ATR + H1 percentile warm-up after the 2024-01 depth start) -> 2026-04-30.

Usage:
  py -3.12 research/assets/AAPL/_cycleorb_aapl_m5_6m_review.py           # sweep (EA filters + research regimes)
  py -3.12 research/assets/AAPL/_cycleorb_aapl_m5_6m_review.py focus     # long ranges x relative volume x trend side
  py -3.12 research/assets/AAPL/_cycleorb_aapl_m5_6m_review.py detail    # candidate deep-dive (CANDIDATE below)
  py -3.12 research/assets/AAPL/_cycleorb_aapl_m5_6m_review.py wf        # anchored walk-forward (G2)
2026-11 review: sweep + focus found no variant positive in both windows, so detail / wf were not run
(CANDIDATE is a baseline placeholder). Findings: CycleORB_M5_review.md.
"""

from __future__ import annotations

import itertools
import json
import sys
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import MetaTrader5 as mt5
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parents[1] / "DE40"))
from _cycleorb_de40_m5_6m_review import daily_ctx, first, h1_ctx, last_trading_days, monte_carlo, score  # noqa: E402

SYMBOL = "Apple"
POINT = 0.01
NY = ZoneInfo("America/New_York")
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-01", tz="UTC"))
BACK = (pd.Timestamp("2024-02-15", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
CLOCK_SWITCH = pd.Timestamp("2025-06-18", tz="UTC")  # broker history stamps: UTC+3 before, UTC+0 from here
TARGETS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)
ATR_BANDS = ((0, 1000), (10, 40), (15, 50), (20, 60), (25, 80), (30, 100))
COST_CAPS = (10.0, 15.0, 20.0)
REGIMES = ("none", "volpct25", "volpct33", "volpct50")  # EA v1.04 can run these
RESEARCH_REGIMES = ("aligned", "not_high_vol", "trending", "ranging")  # would need new EA code
HERE = Path(__file__).parent
OUT = HERE / "cycleorb_m5_6m_review.json"
CACHE = HERE / "_apple_m1_d1_cache.pkl"  # delete to re-pull from MT5


@dataclass(frozen=True)
class Geom:
    start: str
    minutes: int
    entry_end: str
    exit_at: str
    stop: str = "opp"  # opp | mid
    buf_pct: float = 5.0
    buf_spread_mult: float = 2.0
    trend_side: bool = False  # EA v1.05 InpTrendSideOnly: arm only the side of the previous D1 close vs SMA(20)
    gated: bool = False  # YWO trade session 14:30-21:00 UTC all year: orders wait until 14:30 UTC (10:30 NY in US DST)

    @property
    def key(self) -> str:
        return (f"NY {self.start}+{self.minutes} ee{self.entry_end} x{self.exit_at} {self.stop} buf{self.buf_spread_mult:g}s/{self.buf_pct:g}%"
                + (" trendside" if self.trend_side else "") + (" gated" if self.gated else ""))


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
def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if CACHE.exists():
        return pd.read_pickle(CACHE)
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
    # Broker history before CLOCK_SWITCH is stamped UTC+3 (cash open 16:30 / 17:30); shift it to true UTC.
    # D1 bars keep their dates: the whole cash session sits inside one calendar day either way.
    old = m1.index < CLOCK_SWITCH
    m1.index = m1.index.where(~old, m1.index - pd.Timedelta(hours=3))
    data = (m1[["open", "high", "low", "close", "spread", "tick_volume"]].astype(float),
            d1[["open", "high", "low", "close"]])
    pd.to_pickle(data, CACHE)
    return data


# ----------------------------------------------------------------- simulation
def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom, targets=TARGETS) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    tv = m1["tick_volume"].to_numpy()
    half = sp_pts * POINT / 2
    o, h, l, c = (m1[k].to_numpy() + half for k in ("open", "high", "low", "close"))  # mid prices
    rs, rm, ee, ex = hhmm(g.start), g.minutes, hhmm(g.entry_end), hhmm(g.exit_at)
    last_days = last_trading_days(m1.index)
    rows = []
    h_ts = hctx.index.as_unit("ns").asi8
    h_rows = hctx.to_dict("records")

    def h_asof(t_ns):  # last completed H1 bar at t_ns (DataFrame.asof is ~100x slower)
        return h_rows[max(0, int(np.searchsorted(h_ts, t_ns, side="right")) - 1)]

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
        hx_re = h_asof(t_re)
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": day.dayofweek,
            "range_pts": rng / POINT, "atr_pct": 100 * rng / atr, "cost_pct": 100 * spread / rng,
            "trend_prev": trend_prev, "vol_pct_re": hx_re["atr_pct"], "filled": False,
            "tv": tv[i_rs:i_re].sum(),
        }
        i_pl = i_re
        if g.gated:
            t_open = pd.Timestamp(day.date(), tz="UTC").value + (14 * 60 + 30) * 60 * 10**9
            i_pl = max(i_re, int(np.searchsorted(ts, t_open)))
            if i_pl >= i_ee:
                rows.append(row)
                continue
        open0 = o[i_pl]
        hb = first(h[i_pl:i_ee] >= be) if open0 < be and (not g.trend_side or trend_prev > 0) else -1
        sb = first(l[i_pl:i_ee] <= se) if open0 > se and (not g.trend_side or trend_prev < 0) else -1
        if hb < 0 and sb < 0:
            rows.append(row)
            continue
        double = hb >= 0 and sb >= 0 and hb == sb
        if hb >= 0 and (sb < 0 or hb <= sb):
            side, f, entry, sl = 1, i_pl + hb, max(be, o[i_pl + hb]), bsl
        else:
            side, f, entry, sl = -1, i_pl + sb, min(se, o[i_pl + sb]), ssl
        risk = (entry - sl) * side
        if risk <= 0:
            rows.append(row)
            continue
        hx = h_asof(ts[f])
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
        for tr in targets:
            tp_bar = 0 if fill_close >= tr * risk else (first(fav >= tr * risk) + 1 if (fav >= tr * risk).any() else -1)
            if sl_bar >= 0 and (tp_bar < 0 or sl_bar <= tp_bar):
                gross, kind, legs, s_exit = -1.0, "SL", 2, sp_pts[min(f + sl_bar, i_ex - 1)] * POINT
            elif tp_bar >= 0:
                gross, kind, legs, s_exit = tr, "TP", 1, sp_pts[min(f + tp_bar, i_ex - 1)] * POINT
            else:
                gross, kind, legs, s_exit = (exit_mid - entry) * side / risk, "TIME", 2, sp_pts[i_ex] * POINT
            cost = s_entry + s_exit + 0.5 * s_entry + (0.5 * s_exit if legs == 2 else 0.0)
            # Realistic crossing vs mid: half spread per leg + 0.5 x spread slippage per market leg
            real = s_entry + (s_exit if legs == 2 else 0.5 * s_exit)
            row[f"R{tr}"], row[f"K{tr}"], row[f"C{tr}"], row[f"Q{tr}"] = gross, kind, cost / risk, real / risk
        rows.append(row)
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    # Relative opening volume: range-window tick volume vs the mean of the previous 20 evaluated days
    df["relvol"] = df["tv"] / df["tv"].shift(1).rolling(20, min_periods=10).mean()
    return df


# ----------------------------------------------------------------- selection + scoring
def trades(df: pd.DataFrame, band: tuple[float, float], cost_cap: float, window: tuple, regime: str = "none") -> pd.DataFrame:
    t = df[df["filled"] & (df["atr_pct"] >= band[0]) & (df["atr_pct"] <= band[1]) & (df["cost_pct"] <= cost_cap)]
    t = t[(t["ts"] >= window[0]) & (t["ts"] < window[1])]
    for r in regime.split("+"):  # filters combine with "+", e.g. "aligned+rv1.2"
        if r.startswith("volpct"):  # EA InpMinVolPct
            t = t[t["vol_pct_re"] >= float(r[6:]) / 100]
        elif r.startswith("rv"):  # relative opening volume floor
            t = t[t["relvol"] >= float(r[2:])]
        elif r == "aligned":
            t = t[t["aligned"]]
        elif r in ("trending", "ranging"):
            t = t[t["trend"] == r]
        elif r == "not_low_vol":
            t = t[t["vol"] != "low"]
        elif r == "not_high_vol":
            t = t[t["vol"] != "high"]
    return t


def ev(t: pd.DataFrame, tr: float) -> dict:
    if t.empty or f"R{tr}" not in t:
        return {"n": 0}
    return score(t[f"R{tr}"].to_numpy(float), t[f"C{tr}"].to_numpy(float))


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


def grid() -> list[Geom]:
    return [Geom(start, mins, "11:30", ex, stop, pct, mult)
            for start, mins, ex, stop, (mult, pct) in itertools.product(
                ("09:30", "09:45", "10:00"), (15, 30, 45, 60), ("12:30", "14:00", "15:55"), ("opp", "mid"),
                ((1.0, 0.0), (2.0, 5.0), (1.0, 10.0)))]


def sweep_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")

    rows = []
    geoms = grid()
    for gi, g in enumerate(geoms):
        df = simulate(m1, dctx, hctx, g)
        if "R1.0" not in df:
            print("no fills:", g.key, "days", len(df))
            continue
        f = df[df["filled"]]
        atr, cost = f["atr_pct"].to_numpy(), f["cost_pct"].to_numpy()
        win = {"tip": ((f["ts"] >= TIP[0]) & (f["ts"] < TIP[1])).to_numpy(),
               "back": ((f["ts"] >= BACK[0]) & (f["ts"] < BACK[1])).to_numpy()}
        reg = {r: trades(f, (0, 1e9), 1e9, (BACK[0], TIP[1]), r).index for r in REGIMES + RESEARCH_REGIMES}
        reg = {r: f.index.isin(ix) for r, ix in reg.items()}
        rc = {tr: (f[f"R{tr}"].to_numpy(float), f[f"C{tr}"].to_numpy(float)) for tr in TARGETS}
        for band, cap, regime in itertools.product(ATR_BANDS, COST_CAPS, REGIMES + RESEARCH_REGIMES):
            base_mask = (atr >= band[0]) & (atr <= band[1]) & (cost <= cap) & reg[regime]
            m_tip, m_back = base_mask & win["tip"], base_mask & win["back"]
            for tr in TARGETS:
                r_, c_ = rc[tr]
                tip = score(r_[m_tip], c_[m_tip]) if m_tip.any() else {"n": 0}
                back = score(r_[m_back], c_[m_back]) if m_back.any() else {"n": 0}
                rows.append({"key": g.key, **asdict(g), "band": str(band), "cap": cap, "regime": regime, "TR": tr,
                             "nt": tip.get("n", 0), "nb": back.get("n", 0),
                             "tip": tip.get("net_R", np.nan), "back": back.get("net_R", np.nan),
                             "wrt": tip.get("WR", np.nan), "wrb": back.get("WR", np.nan),
                             "eft": tip.get("EF_pp", np.nan), "efb": back.get("EF_pp", np.nan),
                             "mt": tip.get("M_pp", np.nan), "mb": back.get("M_pp", np.nan),
                             "rt": tip.get("R", np.nan), "rb": back.get("R", np.nan)})
        if (gi + 1) % 20 == 0:
            print(f"  {gi + 1}/{len(geoms)} geometries", flush=True)
    df = pd.DataFrame(rows)
    # Expectancy must be positive in true R after costs as well as above the frontier: with many time exits AL << 1R,
    # so EF (which reads c_R in AL units) can be positive while the net R per trade is negative.
    df["both"] = ((df.eft > 0) & (df.efb > 0) & (df.tip > 0) & (df.back > 0) & (df.nt >= 30) & (df.nb >= 120))
    df["pooled"] = (df.tip * df.nt + df.back * df.nb) / (df.nt + df.nb)
    df.to_csv(HERE / "_cycleorb_sweep.csv", index=False)

    pd.set_option("display.width", 250)
    base = df[(df.band == "(0, 1000)") & (df.cap == 20.0) & (df.regime == "none") & (df.TR == 2.0)]
    print("\nBaseline (no band, cap 20, no regime, TR 2):\n",
          base.sort_values("pooled", ascending=False)[["key", "nt", "tip", "nb", "back", "wrt", "wrb"]].head(25).to_string())
    for col in ("start", "minutes", "exit_at", "stop", "buf_pct", "band", "cap", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), med_pooled=("pooled", "median"),
                                  nt=("nt", "median"), nb=("nb", "median")).round(3).to_string(), "\n")
    both = df[df.both].copy()
    both["worst"] = both[["tip", "back"]].min(axis=1)
    print(f"{len(df)} variants; EF > 0 in both windows (n_tip>=30, n_back>=120): {len(both)}")
    print(both.sort_values("worst", ascending=False)[
        ["key", "band", "cap", "regime", "TR", "nt", "wrt", "rt", "tip", "nb", "wrb", "rb", "back", "efb", "mb"]].head(60).to_string())
    OUT.write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "symbol": SYMBOL,
                               "tip": [str(x) for x in TIP], "back": [str(x) for x in BACK],
                               "variants_total": len(df), "both_positive_total": int(df.both.sum()),
                               "top_both": both.sort_values("worst", ascending=False).head(200).to_dict("records")},
                              default=str), encoding="utf-8")
    print("wrote", OUT)
    return 0


FOCUS_REGIMES = ("none", "aligned", "volpct50", "rv1.0", "rv1.2", "rv1.5", "aligned+rv1.0", "aligned+rv1.2",
                 "aligned+volpct50", "volpct50+rv1.2")


def focus_main() -> int:
    """Levers that can beat a 0.29 USD spread: long ranges (wide stops), relative opening volume, daily trend side.
    Scored on framework default costs (C) and on realistic crossing costs (Q, about 2/3 of C)."""
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    geoms = [Geom("09:30", mins, "13:30", ex, "opp", pct, mult)
             for mins, ex, (mult, pct) in itertools.product((30, 45, 60, 90, 120), ("14:30", "15:55"),
                                                            ((1.0, 0.0), (2.0, 5.0)))]
    bands = ((0, 1000), (0, 60), (20, 80), (30, 120))
    rows = []
    for g in geoms:
        df = simulate(m1, dctx, hctx, g)
        for band, cap, regime in itertools.product(bands, (10.0, 100.0), FOCUS_REGIMES):
            t_tip, t_back = trades(df, band, cap, TIP, regime), trades(df, band, cap, BACK, regime)
            for tr in TARGETS:
                row = {"key": g.key, "mins": g.minutes, "exit": g.exit_at, "buf": f"{g.buf_spread_mult:g}s/{g.buf_pct:g}%",
                       "band": str(band), "cap": cap, "regime": regime, "TR": tr}
                for w, t in (("t", t_tip), ("b", t_back)):
                    if t.empty:
                        row.update({f"n{w}": 0})
                        continue
                    s = ev(t, tr)
                    q = score(t[f"R{tr}"].to_numpy(float), t[f"Q{tr}"].to_numpy(float))
                    row.update({f"n{w}": s["n"], f"wr{w}": s["WR"], f"r{w}": s["R"], f"ef{w}": s["EF_pp"], f"m{w}": s["M_pp"],
                                f"net{w}": s["net_R"], f"efq{w}": q["EF_pp"], f"netq{w}": q["net_R"]})
                rows.append(row)
    df = pd.DataFrame(rows)
    df["both"] = (df.nt >= 30) & (df.nb >= 100) & (df.eft > 0) & (df.efb > 0) & (df.nett > 0) & (df.netb > 0)
    df["bothq"] = (df.nt >= 30) & (df.nb >= 100) & (df.efqt > 0) & (df.efqb > 0) & (df.netqt > 0) & (df.netqb > 0)
    df["pooled"] = (df.nett * df.nt + df.netb * df.nb) / (df.nt + df.nb)
    df["pooledq"] = (df.netqt * df.nt + df.netqb * df.nb) / (df.nt + df.nb)
    df.to_csv(HERE / "_cycleorb_focus.csv", index=False)
    pd.set_option("display.width", 260)
    for col in ("mins", "exit", "buf", "band", "cap", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), share_bothq=("bothq", "mean"), med_pooled=("pooled", "median"),
                                  med_pooledq=("pooledq", "median"), nt=("nt", "median"), nb=("nb", "median")).round(3).to_string(), "\n")
    print(df.pivot_table(index="regime", columns="mins", values="pooledq", aggfunc="median").round(3).to_string(), "\n")
    cols = ["key", "band", "cap", "regime", "TR", "nt", "wrt", "rt", "nett", "netqt", "nb", "wrb", "rb", "netb", "netqb", "efb", "mb"]
    for flag in ("both", "bothq"):
        x = df[df[flag]].copy()
        x["worst"] = x[["netqt", "netqb"]].min(axis=1)
        print(f"{flag}: {len(x)} of {len(df)}")
        print(x.sort_values("worst", ascending=False)[cols].head(40).to_string(), "\n")
    return 0


# ----------------------------------------------------------------- candidate deep-dive
# 6-month research preset (tip-fitted, back-check negative): trend-side-only 09:30+30 breakout, band 20-80 %, 1.1R
CANDIDATE = Candidate(Geom("09:30", 30, "13:30", "15:55", "opp", 5.0, 2.0, trend_side=True), (20, 80), 100.0, "none", 1.1)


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
        "minutes-10%": replace(g0, minutes=round(g0.minutes * 0.9)),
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
WF_OOS = [pd.Timestamp(d, tz="UTC") for d in ("2024-11-01", "2025-05-01", "2025-11-01", "2026-05-01", "2026-11-01")]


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
    raise SystemExit({"sweep": sweep_main, "focus": focus_main, "detail": detail_main, "wf": walkforward_main}[mode]())
