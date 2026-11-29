"""CycleORB (US500 = YWO `SPX500`, M5 chart) — 6-month review + parameter sweep, scored with the unified edge framework.

Data: MT5 terminal (YWO-Trade), cached once to `_us500_m1d1.pkl` (M1 bid bars with per-bar spread, broker D1 bars).
  `SPX500` is a cash-index CFD quoted ~23 h a day (daily halt 17:00-18:00 New York), 1 lot = 1 index point x 1 USD,
  min 0.1 lot, spread-only account. Tick data shows the M1 spread field is the real quote: 0.60-0.74 before 10:00 NY,
  0.54 from 10:00 NY to the cash close.
  Feed switch 2025-06-18: before it, bars are stamped UTC+2/+3 (daily halt at server 24:00 / 01:00) and the spread
  is ~0.06-0.10 (a different, much tighter feed). Those bars are re-stamped to UTC here (offset read from the halt,
  which is always 17:00 New York) and re-priced with the current feed's median spread per New York hour, so the
  long window is scored at today's costs. The Strategy Tester replays the raw stamps: tester runs are valid from
  2025-06-18 only.

Per-trade mirror of CycleORB v1.06 (same rules as the DE40 / TSLA review scripts):
  range = M1 high/low over [start, start+minutes) local time; spread = range-window mean M1 spread
  filters: range % of previous D1 ATR(14) in band; spread % of range <= cost cap; optional H1 ATR(20) percentile
  (500 H1 bars) at range end >= floor (EA InpMinVolPct); optional trend side (EA InpTrendSideOnly, D1 SMA20)
  OCO stops at hi + buf / lo - buf, buf = max(spread_mult x spread, pct x range); SL = opposite edge (or mid);
  TP = TargetR x SL distance, TargetR >= 1 (never TP < SL); pending cancelled at entry end, flat at exit.
Mid-price path, conservative M1 resolution (SL wins ambiguous bars). Costs = framework section 4.1 defaults
(entry + exit spread + 0.5 x spread slippage per market leg), measured per event, entering once as Leak.

Windows: tip  = last 6 complete months (2026-05-01 -> 2026-10-31) = the review;
         back = 2025-07-01 -> 2026-04-30 (current feed, tester-valid);
         long = 2023-02-01 -> 2025-06-17 (re-stamped old feed at current-feed costs), confirmation only.

Usage:
  py -3.12 research/assets/US500/_cycleorb_us500_m5_6m_review.py check     # clock re-stamp sanity check
  py -3.12 research/assets/US500/_cycleorb_us500_m5_6m_review.py           # sweep
  py -3.12 research/assets/US500/_cycleorb_us500_m5_6m_review.py detail    # candidate deep-dive (CANDIDATE below)
  py -3.12 research/assets/US500/_cycleorb_us500_m5_6m_review.py wf        # anchored walk-forward (G2)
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

SYMBOL = "SPX500"
POINT = 0.01
ZONES = {"LON": ZoneInfo("Europe/London"), "NY": ZoneInfo("America/New_York")}
NY = ZONES["NY"]
SWITCH = pd.Timestamp("2025-06-18", tz="UTC")  # broker feed / clock switch to UTC+0
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-01", tz="UTC"))
BACK = (pd.Timestamp("2025-07-01", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
LONG = (pd.Timestamp("2023-02-01", tz="UTC"), SWITCH)
WINDOWS = {"tip": TIP, "back": BACK, "long": LONG}
TARGETS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)
ATR_BANDS = ((0, 1000), (10, 40), (15, 50), (20, 60), (25, 80), (30, 100))
COST_CAPS = (10.0, 15.0, 20.0)
REGIMES = ("none", "volpct25", "volpct33", "volpct50")  # EA InpMinVolPct
HERE = Path(__file__).parent
CACHE = HERE / "_us500_m1d1.pkl"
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
    trend_side: bool = False  # EA InpTrendSideOnly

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


# ----------------------------------------------------------------- data
def restamp_offsets(idx: pd.DatetimeIndex) -> np.ndarray:
    """Hours to subtract from each pre-switch bar: read from the daily halt, which always starts at 17:00 New York."""
    ts = idx.as_unit("ns").asi8
    gap = np.diff(ts)
    mask = (gap >= 30 * 60e9) & (gap <= 3 * 3600e9)
    halt_start = ts[:-1][mask] + 60_000_000_000
    offs = np.full(halt_start.size, np.nan)
    for i, t in enumerate(halt_start):
        for k in range(4):
            ny = pd.Timestamp(t - k * 3600 * 10**9, tz="UTC").tz_convert(NY)
            if ny.hour == 17 and ny.minute == 0:
                offs[i] = k
                break
    offs = pd.Series(offs).ffill().bfill().to_numpy()
    j = np.minimum(np.searchsorted(halt_start, ts, side="right"), halt_start.size - 1)
    return offs[j]


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not CACHE.exists():
        raise SystemExit(f"no cache ({CACHE})")
    data = pd.read_pickle(CACHE)
    m1, d1 = data["m1"].copy(), data["d1"]
    old = m1.index < SWITCH
    shift = np.zeros(len(m1))
    shift[old] = restamp_offsets(m1.index[old])
    m1.index = m1.index - pd.to_timedelta(shift, unit="h")
    m1 = m1[~m1.index.duplicated(keep="last")].sort_index()
    old = m1.index < SWITCH
    ny_hour = m1.index.tz_convert(NY).hour
    ref = m1.loc[m1.index >= BACK[0], "spread"].groupby(ny_hour[m1.index >= BACK[0]]).median()
    m1.loc[old, "spread"] = ref.reindex(ny_hour[old]).fillna(ref.max()).to_numpy()
    return m1, d1


def check_main() -> int:
    m1, _ = load()
    ny = m1.index.tz_convert(NY)
    absret = (m1["close"] - m1["open"]).abs()
    for name, (lo, hi) in WINDOWS.items():
        sel = (m1.index >= lo) & (m1.index < hi) & (ny.dayofweek < 5)
        prof = absret[sel].groupby(ny[sel].hour * 60 + ny[sel].minute).mean()
        top = prof.sort_values(ascending=False).head(5)
        print(f"{name:<5} top |M1 move| NY minutes:", [f"{int(k)//60:02d}:{int(k)%60:02d}={v:.2f}" for k, v in top.items()])
        sp = m1.loc[sel, "spread"].groupby(ny[sel].hour).median()
        print(f"      median spread by NY hour: {sp.round(0).to_dict()}")
    return 0


# ----------------------------------------------------------------- simulation
def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom, targets=TARGETS) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    half = sp_pts * POINT / 2
    o, h, l, c = (m1[k].to_numpy() + half for k in ("open", "high", "low", "close"))  # mid prices
    h_ts = hctx.index.as_unit("ns").asi8
    h_pct, h_vol, h_trend, h_er = (hctx[k].to_numpy() for k in ("atr_pct", "vol", "trend", "er50"))
    d_idx = {d: i for i, d in enumerate(dctx.index)}
    d_atr, d_trend = dctx["atr_prev"].to_numpy(), dctx["trend_prev"].to_numpy()
    tz = ZONES[g.zone]
    rs, rm, ee, ex = hhmm(g.start), g.minutes, hhmm(g.entry_end), hhmm(g.exit_at)
    last_days = last_trading_days(m1.index)
    rows = []

    def utc_ns(day, minutes):
        return pd.Timestamp(datetime(day.year, day.month, day.day, minutes // 60, minutes % 60, tzinfo=tz)).value

    def hx(t):
        return max(0, int(np.searchsorted(h_ts, t, side="right")) - 1)

    for day in pd.date_range(LONG[0].date(), (TIP[1] - pd.Timedelta(days=1)).date(), freq="D"):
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
        buf = max(g.buf_spread_mult * spread, rng * g.buf_pct / 100)
        mid = (hi + lo) / 2
        be, se = hi + buf, lo - buf
        bsl, ssl = (mid, mid) if g.stop == "mid" else (lo, hi)
        trend_prev = d_trend[di]
        j = hx(t_re)
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": day.dayofweek,
            "range_pts": rng, "atr_pct": 100 * rng / atr, "cost_pct": 100 * spread / rng,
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
        if risk <= 0:
            rows.append(row)
            continue
        k = hx(ts[f])
        s_entry = sp_pts[f] * POINT
        row.update({"filled": True, "side": side, "risk_pts": risk, "aligned": bool(side == trend_prev),
                    "vol": h_vol[k], "trend": h_trend[k], "er50": h_er[k]})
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
    for tr in targets:
        for k in ("R", "K", "C"):
            if f"{k}{tr}" not in df:
                df[f"{k}{tr}"] = np.nan
    df["ts"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    return df


# ----------------------------------------------------------------- selection + scoring
def trades(df: pd.DataFrame, band: tuple[float, float], cost_cap: float, window: tuple, regime: str = "none") -> pd.DataFrame:
    t = df[df["filled"] & (df["atr_pct"] >= band[0]) & (df["atr_pct"] <= band[1]) & (df["cost_pct"] <= cost_cap)]
    t = t[(t["ts"] >= window[0]) & (t["ts"] < window[1])]
    if regime.startswith("volpct"):
        t = t[t["vol_pct_re"] >= float(regime[6:]) / 100]
    return t


def ev(t: pd.DataFrame, tr: float) -> dict:
    return score(t[f"R{tr}"].to_numpy(float), t[f"C{tr}"].to_numpy(float))


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


def grid() -> list[Geom]:
    ny = [Geom("NY", start, mins, "11:30", ex, stop, pct, mult, ts)
          for start, mins, ex, stop, (mult, pct), ts in itertools.product(
              ("09:30", "09:45", "10:00"), (5, 15, 30, 60), ("12:00", "14:00", "15:55"), ("opp", "mid"),
              ((1.0, 0.0), (2.0, 5.0), (1.0, 10.0)), (False, True))]
    lon = [Geom("LON", "08:00", mins, "11:00", ex, stop, 5.0, 2.0, ts)
           for mins, ex, stop, ts in itertools.product((30, 60), ("12:00", "16:00"), ("opp", "mid"), (False, True))]
    return ny + lon


def sweep_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")
    rows = []
    for gi, g in enumerate(grid()):
        df = simulate(m1, dctx, hctx, g)
        for band, cap, regime in itertools.product(ATR_BANDS, COST_CAPS, REGIMES):
            ts = {w: trades(df, band, cap, win, regime) for w, win in WINDOWS.items()}
            for tr in TARGETS:
                s = {w: ev(t, tr) for w, t in ts.items()}
                r = {"key": g.key, **asdict(g), "band": str(band), "cap": cap, "regime": regime, "TR": tr}
                for w, x in s.items():
                    r.update({f"n_{w}": x.get("n", 0), f"net_{w}": x.get("net_R", np.nan), f"wr_{w}": x.get("WR", np.nan),
                              f"ef_{w}": x.get("EF_pp", np.nan), f"m_{w}": x.get("M_pp", np.nan), f"r_{w}": x.get("R", np.nan)})
                rows.append(r)
        if gi % 50 == 0:
            print(f"  {gi}/{len(grid())} geometries", flush=True)
    df = pd.DataFrame(rows)
    df["both"] = ((df.ef_tip > 0) & (df.ef_back > 0) & (df.net_tip > 0) & (df.net_back > 0)
                  & (df.n_tip >= 30) & (df.n_back >= 60))
    df["all3"] = df.both & (df.ef_long > 0) & (df.net_long > 0) & (df.n_long >= 120)
    df.to_csv(HERE / "_cycleorb_sweep.csv", index=False)

    pd.set_option("display.width", 260)
    base = df[(df.band == "(0, 1000)") & (df.cap == 20.0) & (df.regime == "none") & (df.TR == 2.0) & ~df.trend_side]
    print("\nBaseline (no band, cap 20, no regime, TR 2):\n", base.sort_values("net_tip", ascending=False)[
        ["key", "n_tip", "net_tip", "n_back", "net_back", "n_long", "net_long", "wr_tip"]].head(25).to_string())
    for col in ("zone", "start", "minutes", "exit_at", "stop", "buf_pct", "trend_side", "band", "cap", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), share_all3=("all3", "mean"), med_tip=("net_tip", "median"),
                                  med_back=("net_back", "median"), med_long=("net_long", "median")).round(3).to_string(), "\n")
    good = df[df.all3].copy()
    good["worst"] = good[["net_tip", "net_back", "net_long"]].min(axis=1)
    print(f"{len(df)} variants; positive in tip+back: {int(df.both.sum())}; also long: {len(good)}")
    print(good.sort_values("worst", ascending=False)[
        ["key", "band", "cap", "regime", "TR", "n_tip", "wr_tip", "net_tip", "n_back", "wr_back", "net_back",
         "n_long", "wr_long", "net_long", "ef_back", "m_back"]].head(60).to_string())
    OUT.write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "symbol": SYMBOL,
                               "windows": {k: [str(x) for x in v] for k, v in WINDOWS.items()},
                               "variants_total": len(df), "tip_back_positive": int(df.both.sum()), "all3_positive": len(good),
                               "top_all3": good.sort_values("worst", ascending=False).head(200).to_dict("records")},
                              default=str), encoding="utf-8")
    print("wrote", OUT)
    return 0


# ----------------------------------------------------------------- candidate deep-dive
CANDIDATE = Candidate(Geom("NY", "10:00", 60, "12:00", "15:00", "opp", 5.0, 2.0, True), (10, 40), 15.0, "none", 2.0)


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


def g1_g4_extra(gross: np.ndarray, c: np.ndarray, months: int, s: dict, f: float = 0.01, seed: int = 7) -> dict:
    """Framework 5.2 / 7.1: one-sided binomial WR > BWR + Leak, bootstrap 95% CI of R; 7.3 MC-3 stress at f."""
    from scipy.stats import binomtest

    rng = np.random.default_rng(seed)
    wins, n = int((gross > 0).sum()), int((gross != 0).sum())
    p_binom = binomtest(wins, n, s["BWR"] + s["Leak_pp"] / 100, alternative="greater").pvalue
    rs = []
    for _ in range(10000):
        x = rng.choice(gross, gross.size)
        w, lo = x[x > 0], x[x < 0]
        if w.size and lo.size:
            rs.append(w.mean() / -lo.mean())
    r_lo, r_hi = np.percentile(rs, [2.5, 97.5])
    # MC-3: WR shrunk by M (that share of wins become average losses, -AL), wins x 0.9, costs x 1.5, then MC-2 block bootstrap
    g = gross.copy()
    win_idx = np.flatnonzero(g > 0)
    g[rng.choice(win_idx, int(round(s["M_pp"] / 100 * n)), replace=False)] = -s["AL"]
    g = np.where(g > 0, 0.9 * g, g)
    mc3 = monte_carlo(g - 1.5 * c, f, months)
    eq = []
    for i in range(5000):
        st = np.random.default_rng(seed + i).integers(0, max(1, g.size - 19), size=int(np.ceil(g.size / 20)))
        path = np.concatenate([(g - 1.5 * c)[j:j + 20] for j in st])[:g.size]
        eq.append(float(np.prod(1 + f * path)))
    return {"binom_p": round(float(p_binom), 5), "R_CI95": [round(float(r_lo), 3), round(float(r_hi), 3)],
            "BWR_at_R_lo": round(float(1 / (1 + r_lo)), 4), "WR_minus_Leak": round(s["WR"] - s["Leak_pp"] / 100, 4),
            "mc3_f": f, "mc3": mc3, "mc3_median_terminal": round(float(np.median(eq)), 4)}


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

    cur = (BACK[0], TIP[1])
    for name, win in (*WINDOWS.items(), ("current", cur), ("all", (LONG[0], TIP[1]))):
        t = sel(base, win)
        out[name] = ev(t, tr)
        out[name]["exits"] = t[f"K{tr}"].value_counts().to_dict()
        out[name]["trades_per_month"] = round(len(t) / max(1, t["month"].nunique()), 1)
        out[name]["median_risk_pts"] = round(float(t["risk_pts"].median()), 2)
        print(f"{name:<7} {fmt(out[name])} E_N={out[name]['E_N']:+.3f} c_R={out[name]['c_R']:.3f} exits={out[name]['exits']} "
              f"tpm={out[name]['trades_per_month']} risk={out[name]['median_risk_pts']}pt")

    t_all, t_cur, t_tip = sel(base, (LONG[0], TIP[1])), sel(base, cur), sel(base, TIP)
    out["months_tip"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_tip.groupby("month")}
    out["months_current"] = {m: round(float((g[f"R{tr}"] - g[f"C{tr}"]).sum()), 2) for m, g in t_cur.groupby("month")}
    out["years_all"] = {y: round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3) for y, g in t_all.groupby(t_all["month"].str[:4])}
    print("monthly net R (tip):", out["months_tip"])
    print("monthly net R (current feed):", out["months_current"])
    print("net R / trade by year (all):", out["years_all"])

    pert = {}
    for k, df in sims.items():
        if k != "base":
            pert[k] = {w: ev(sel(df, win), tr)["net_R"] for w, win in WINDOWS.items()}
    lo, hi = cand.band
    band_moves = ((("band_lo-10%", (lo * 0.9, hi)), ("band_lo+10%", (lo * 1.1, hi))) if lo > 0 else ()) + \
                 ((("band_hi-10%", (lo, hi * 0.9)), ("band_hi+10%", (lo, hi * 1.1))) if hi < 1000 else ())
    for k, b in band_moves:
        pert[k] = {w: ev(sel(base, win, band=b), tr)["net_R"] for w, win in WINDOWS.items()}
    for k, x in (("cap-10%", cand.cost_cap * 0.9), ("cap+10%", cand.cost_cap * 1.1)):
        pert[k] = {w: ev(sel(base, win, cap=x), tr)["net_R"] for w, win in WINDOWS.items()}
    for k, x in (("target-10%", round(tr * 0.9, 3)), ("target+10%", round(tr * 1.1, 3))):
        if x >= 1.0:
            pert[k] = {w: ev(sel(base, win), x)["net_R"] for w, win in WINDOWS.items()}
    if cand.regime.startswith("volpct"):
        v = float(cand.regime[6:])
        for k, x in (("volpct-10%", v * 0.9), ("volpct+10%", v * 1.1)):
            pert[k] = {w: ev(sel(base, win, regime=f"volpct{x:g}"), tr)["net_R"] for w, win in WINDOWS.items()}
    out["perturbation_net_R"] = pert
    for k, v in pert.items():
        print(f"  perturb {k:<13} tip {v['tip']:+.3f}  back {v['back']:+.3f}  long {v['long']:+.3f}")

    out["targets_current"] = {x: ev(t_cur, x) for x in targets if x >= 1.0}
    out["targets_all"] = {x: ev(t_all, x) for x in targets if x >= 1.0}
    for x in out["targets_all"]:
        print(f"  TR {x:<5} current {fmt(out['targets_current'][x])} | all {fmt(out['targets_all'][x])}")

    gross, c = t_all[f"R{tr}"].to_numpy(float), t_all[f"C{tr}"].to_numpy(float)
    out["cost_stress"] = {f"x{m}": score(gross, c * m)["EF_pp"] for m in (1.5, 2.0)}
    out["regime"] = regime_cells(t_all, tr)
    print("cost stress EF:", out["cost_stress"], "| BM_worst", out["regime"]["BM_worst_pp"], "conc", out["regime"]["concentration"])
    for k, v in out["regime"]["cells"].items():
        print(f"  cell {k:<14} {fmt(v)} share={v['share_E']}")

    for name, t in (("current", t_cur), ("all", t_all)):
        net = (t[f"R{tr}"] - t[f"C{tr}"]).to_numpy(float)
        months = t["month"].nunique()
        out[f"kelly_cont_{name}"] = round(float(net.mean()) / float(net.std(ddof=1)) ** 2, 4)
        out[f"mc2_{name}"] = [monte_carlo(net, f, months) for f in (0.005, 0.01, 0.015, 0.02)]
        print(f"Kelly (continuous, {name}):", out[f"kelly_cont_{name}"])
        for r in out[f"mc2_{name}"]:
            print(f"  MC-2 {name}", r)
    out["g1_g4_extra"] = g1_g4_extra(gross, c, t_all["month"].nunique(), out["all"])
    print("G1/G4 extra:", out["g1_g4_extra"])
    out["dow_all_netR"] = {int(k): round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3) for k, g in t_all.groupby("dow")}
    out["side_all_netR"] = {int(k): round(float((g[f"R{tr}"] - g[f"C{tr}"]).mean()), 3) for k, g in t_all.groupby("side")}
    print("DOW net R (all):", out["dow_all_netR"], "| side:", out["side_all_netR"])

    (HERE / "cycleorb_m5_6m_audit.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print("wrote", HERE / "cycleorb_m5_6m_audit.json")
    return 0


# ----------------------------------------------------------------- walk-forward (G2)
WF_OOS = [pd.Timestamp(d, tz="UTC") for d in ("2024-05-01", "2024-11-01", "2025-05-01", "2025-11-01", "2026-05-01", "2026-11-01")]


def walkforward_main() -> int:
    """Framework G2 (section 7.2): anchored IS from 2023-02, five contiguous 6-month OOS folds, parameters re-selected
    per fold on IS only with the frozen objective max E_N s.t. EF > M (n_IS >= 100); fallback max E_N s.t. EF > 0."""
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    pools = {}
    for g in dict.fromkeys(grid() + [CANDIDATE.geom]):
        df = simulate(m1, dctx, hctx, g)
        for band, cap, regime in itertools.product(ATR_BANDS, COST_CAPS, REGIMES):
            pools[(g, band, cap, regime)] = trades(df, band, cap, (LONG[0], TIP[1]), regime)
    preset = (CANDIDATE.geom, CANDIDATE.band, CANDIDATE.cost_cap, CANDIDATE.regime)

    folds, is_all, oos_all, preset_oos = [], [], [], []
    for lo, hi in itertools.pairwise(WF_OOS):
        best = None
        for key, t in pools.items():
            t_is = t[t["ts"] < lo]
            if len(t_is) < 100:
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
              f"\n   preset OOS {fmt(folds[-1]['preset_OOS'])}", flush=True)

    def pooled(parts):
        x = pd.concat(parts)
        return score(x["R"].to_numpy(float), x["C"].to_numpy(float))

    p_is, p_oos, p_pre = pooled(is_all), pooled(oos_all), pooled(preset_oos)
    out = {"folds": folds, "pooled_IS": p_is, "pooled_OOS": p_oos, "pooled_preset_OOS": p_pre,
           "WFE": round(p_oos["E_N"] / p_is["E_N"], 3) if p_is["E_N"] > 0 else None,
           "share_folds_OOS_E_N_pos": sum(f["OOS"].get("E_N", -1) > 0 for f in folds) / len(folds),
           "share_folds_preset_OOS_E_N_pos": sum(f["preset_OOS"].get("E_N", -1) > 0 for f in folds) / len(folds),
           "overfit_leak_pp": None}
    if out["WFE"] is not None:
        out["overfit_leak_pp"] = round((1 - out["WFE"]) * p_is["BM_pp"], 2)
    out["G2_pass"] = bool(out["share_folds_OOS_E_N_pos"] >= 0.75 and (out["WFE"] or 0) >= 0.5 and p_oos["EF_pp"] > 0)
    print(f"\npooled IS  {fmt(p_is)} E_N={p_is['E_N']:+.3f}\npooled OOS {fmt(p_oos)} E_N={p_oos['E_N']:+.3f}"
          f"\npreset OOS {fmt(p_pre)} E_N={p_pre['E_N']:+.3f}\nWFE={out['WFE']} folds E_N>0: {out['share_folds_OOS_E_N_pos']:.2f}"
          f" (preset {out['share_folds_preset_OOS_E_N_pos']:.2f}) overfit leak {out['overfit_leak_pp']}pp"
          f" -> G2 {'PASS' if out['G2_pass'] else 'FAIL'}")
    (HERE / "cycleorb_walkforward.json").write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if sys.argv[1:] else "sweep"
    raise SystemExit({"check": check_main, "sweep": sweep_main, "detail": detail_main, "wf": walkforward_main}[mode]())
