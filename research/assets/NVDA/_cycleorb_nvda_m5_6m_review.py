"""CycleORB (NVDA, YWO `NVDA` share CFD, M5 chart) — 6-month review + parameter sweep, scored with the unified edge framework.

Data comes straight from the running MT5 terminal (YWO-Trade, server clock = UTC+0). NVDA quotes only US cash hours
(09:30-16:00 New York), M1 bid bars carry the per-bar spread (~29-30 pt = $0.29-0.30, near constant).

Mirror of CycleORB v1.04 per-trade logic (New York setup; London setup is unused on a US share):
  range = M1 high/low over [start, start+minutes) New York time; spread = range-window mean M1 spread
  filters: range % of previous D1 ATR(14) in band; spread % of range <= cost cap;
           optional H1 ATR(20) percentile at range end >= floor (EA InpMinVolPct, lookback VOL_LOOKBACK bars)
  OCO stops at hi + buf / lo - buf, buf = max(mult x spread, pct x range); skip a side already through
  SL = opposite edge (or mid); TP = TargetR x SL distance, TargetR >= 1 (never TP < SL)
  pending cancelled at entry end, position closed at exit; one trade per day; no last-day-of-month entries
Price path is mid (bid + spread/2). Conservative M1 resolution: SL wins any bar where both are touched,
the fill bar can only stop out (or win if it closes beyond TP), OCO double trigger in one bar = loss.

Framework (docs/framework/unified_edge_framework.md v1.0): gross pnl_R on mid; c_R = (entry + exit spread
+ 0.5 x spread per market leg) / risk (section 4.1 defaults, spread measured per event) enters once as Leak.
Regime tags (section 4.5) on H1: ATR(20) percentile tercile + ER(50) >= 0.3.

Windows: tip = last 6 complete months (2026-05-01 -> 2026-10-31) = the review;
         back = 2026-02-04 (broker depth 2026-01-14 + D1 ATR warm-up) -> 2026-04-30, the out-of-sample check.
VOL_LOOKBACK = 200 H1 bars (~29 sessions): the EA needs the full lookback before the filter can pass, and broker
history is too short for 500 (NVDA prints ~7 H1 bars a day).

Usage:
  py -3.12 research/assets/NVDA/_cycleorb_nvda_m5_6m_review.py           # sweep
  py -3.12 research/assets/NVDA/_cycleorb_nvda_m5_6m_review.py focus     # stable family x regime filters
  py -3.12 research/assets/NVDA/_cycleorb_nvda_m5_6m_review.py detail    # candidate deep-dive (CANDIDATE below)
  py -3.12 research/assets/NVDA/_cycleorb_nvda_m5_6m_review.py wf        # anchored walk-forward (G2)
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
from _cycleorb_de40_m5_6m_review import first, hhmm, monte_carlo  # noqa: E402
from _cycleorb_de40_m5_6m_review import score as _score  # noqa: E402


def score(gross: np.ndarray, c_r: np.ndarray) -> dict:
    """Framework score with Leak in AL units: E_N is per AL, c_R is per 1R, so Leak = (c_R / AL) / (R + 1).
    Time exits make AL < 1R here; without the rescale EF overstates the edge and disagrees with net R."""
    s = _score(gross, c_r)
    if not s.get("n") or s["AL"] <= 0:
        return s
    leak = float(c_r.mean()) / s["AL"] / (s["R"] + 1)
    ef = s["WR"] - s["BWR"] - leak
    s["Leak_pp"], s["EF_pp"] = round(100 * leak, 2), round(100 * ef, 2)
    s["zone"] = "ROBUST" if ef > s["M_pp"] / 100 else ("FRAGILE" if ef > 0 else "NEGATIVE")
    return s

SYMBOL = "NVDA"
POINT = 0.01
TIP = (pd.Timestamp("2026-05-01", tz="UTC"), pd.Timestamp("2026-11-01", tz="UTC"))
BACK = (pd.Timestamp("2026-02-04", tz="UTC"), pd.Timestamp("2026-05-01", tz="UTC"))
NY = ZoneInfo("America/New_York")
VOL_LOOKBACK = 200
TARGETS = (1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)
HERE = Path(__file__).parent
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
        return (f"NY {self.start}+{self.minutes} ee{self.entry_end} x{self.exit_at} {self.stop} buf{self.buf_pct:g}/{self.buf_spread_mult:g}sp"
                + (f" arm>={self.arm_utc}Z" if self.arm_utc else ""))


@dataclass(frozen=True)
class Filt:
    band: tuple[float, float] = (0, 1000)
    cost_cap: float = 10.0
    regime: str = "none"  # none | volpctNN | trending | ranging | not_low_vol | not_high_vol | aligned


@dataclass(frozen=True)
class Candidate:
    geom: Geom
    filt: Filt
    target: float


# ----------------------------------------------------------------- data
def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    if not mt5.initialize():
        raise SystemExit(f"MT5 initialize failed: {mt5.last_error()}")
    try:
        frm, to = datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 11, 3, tzinfo=UTC)
        m1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, frm, to))
        d1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_D1, frm, to))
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


def h1_ctx(m1: pd.DataFrame, lookback: int = VOL_LOOKBACK) -> pd.DataFrame:
    h1 = m1.resample("1h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
    pc = h1["close"].shift(1)
    tr = pd.concat([h1["high"] - h1["low"], (h1["high"] - pc).abs(), (h1["low"] - pc).abs()], axis=1).max(axis=1)
    pct = tr.rolling(20).mean().rolling(lookback).rank(pct=True)  # EA: full lookback required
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
def simulate(m1: pd.DataFrame, dctx: pd.DataFrame, hctx: pd.DataFrame, g: Geom, targets=TARGETS) -> pd.DataFrame:
    ts = m1.index.as_unit("ns").asi8
    sp_pts = m1["spread"].to_numpy()
    half = sp_pts * POINT / 2
    o, h, l, c = (m1[k].to_numpy() + half for k in ("open", "high", "low", "close"))  # mid prices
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
        if i_re - i_rs < max(1, rm // 2) or i_ex >= len(ts) or ts[i_rs] >= t_re:
            continue
        i_arm = i_re
        if g.arm_utc:  # EA v1.05: evaluation waits for the trade session; the range itself is unchanged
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
        hx_re = hctx.asof(pd.Timestamp(t_re, tz="UTC"))
        row = {
            "day": day.date().isoformat(), "month": day.strftime("%Y-%m"), "dow": day.dayofweek,
            "range_pts": rng / POINT, "atr_pct": 100 * rng / atr, "cost_pct": 100 * spread / rng,
            "trend_prev": dctx.at[server_day, "trend_prev"], "vol_pct_re": hx_re["atr_pct"], "filled": False,
        }
        open0 = o[i_arm]
        hb = first(h[i_arm:i_ee] >= be) if open0 < be else -1
        sb = first(l[i_arm:i_ee] <= se) if open0 > se else -1
        if hb < 0 and sb < 0:
            rows.append(row)
            continue
        double = hb >= 0 and sb >= 0 and hb == sb
        if hb >= 0 and (sb < 0 or hb <= sb):
            side, f, entry, sl = 1, i_arm + hb, max(be, o[i_arm + hb]), bsl
        else:
            side, f, entry, sl = -1, i_arm + sb, min(se, o[i_arm + sb]), ssl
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
        for tr in targets:
            tp_bar = 0 if fill_close >= tr * risk else (first(fav >= tr * risk) + 1 if (fav >= tr * risk).any() else -1)
            if sl_bar >= 0 and (tp_bar < 0 or sl_bar <= tp_bar):
                gross, kind, legs, s_exit = -1.0, "SL", 2, sp_pts[min(f + sl_bar, i_ex - 1)] * POINT
            elif tp_bar >= 0:
                gross, kind, legs, s_exit = tr, "TP", 1, sp_pts[min(f + tp_bar, i_ex - 1)] * POINT
            else:
                gross, kind, legs, s_exit = (exit_mid - entry) * side / risk, "TIME", 2, sp_pts[i_ex] * POINT
            slip = 0.5 * s_entry + (0.5 * s_exit if legs == 2 else 0.0)
            row[f"R{tr}"], row[f"K{tr}"] = gross, kind
            row[f"C{tr}"] = (s_entry + s_exit + slip) / risk  # framework 4.1 default: full spread per leg
            row[f"T{tr}"] = (0.5 * s_entry + 0.5 * s_exit + slip) / risk  # tester-equivalent: half spread crossed per leg
        rows.append(row)
    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC")
    return df


# ----------------------------------------------------------------- framework scoring
def trades(df: pd.DataFrame, flt: Filt, window: tuple) -> pd.DataFrame:
    t = df[df["filled"] & (df["atr_pct"] >= flt.band[0]) & (df["atr_pct"] <= flt.band[1]) & (df["cost_pct"] <= flt.cost_cap)]
    t = t[(t["ts"] >= window[0]) & (t["ts"] < window[1])]
    r = flt.regime
    if r.startswith("volpct"):  # EA InpMinVolPct: H1 ATR(20) percentile at range end >= x
        t = t[t["vol_pct_re"] >= float(r[6:]) / 100]
    elif r.startswith("vol") and "-" in r:  # volLO-HI: EA InpMinVolPct <= percentile <= InpMaxVolPct
        lo, hi = (float(x) / 100 for x in r[3:].split("-"))
        t = t[(t["vol_pct_re"] >= lo) & (t["vol_pct_re"] <= hi)]
    elif r == "aligned":
        t = t[t["aligned"]]
    elif r in ("trending", "ranging"):
        t = t[t["trend"] == r]
    elif r == "not_low_vol":
        t = t[t["vol"] != "low"]
    elif r == "not_high_vol":
        t = t[t["vol"] != "high"]
    return t


COST = "T"  # "T" tester-equivalent (selection, matches the Tester + slippage prior scoring) | "C" framework default


def ev(t: pd.DataFrame, tr: float, cost: str | None = None) -> dict:
    return score(t[f"R{tr}"].to_numpy(float), t[f"{cost or COST}{tr}"].to_numpy(float))


def fmt(s: dict) -> str:
    if not s.get("n"):
        return "n=0"
    return f"n={s['n']:3d} WR={100*s['WR']:5.1f} R={s['R']:4.2f} EF={s['EF_pp']:6.2f}/M{s['M_pp']:5.2f} net={s['net_R']:+.3f}"


# ----------------------------------------------------------------- sweep
def grid() -> list[Geom]:
    out = []
    # first pass (348 geoms, 10:00 starts, mid stops, buf 0/5/10) showed 10:00 and mid stop never positive, buf_pct inert
    for start, mins, (ee, ex), mult in itertools.product(
            ("09:30",), (15, 30, 45, 60, 90), (("11:30", "12:00"), ("13:30", "15:55"), ("15:00", "15:55")), (1.0, 2.0)):
        if hhmm(start) + mins < hhmm(ee):
            out.append(Geom(start, mins, ee, ex, "opp", 5.0, mult))
    return out


# EA-implementable regimes only: range/ATR band, cost cap, H1 vol percentile floor / ceiling
SWEEP_FILTERS = [Filt(b, cc, r) for b, cc, r in itertools.product(
    ((0, 1000), (10, 40), (15, 60), (20, 60), (0, 40)), (8.0, 10.0, 12.0, 15.0, 25.0),
    ("none", "volpct33", "vol0-67", "vol33-100", "vol0-80", "vol20-100"))]


def sweep_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    print(f"M1 {m1.index.min()} -> {m1.index.max()} ({len(m1)} bars)")
    rows = []
    geoms = grid()
    for i, g in enumerate(geoms):
        df = simulate(m1, dctx, hctx, g)
        for flt in SWEEP_FILTERS:
            t_tip, t_back = trades(df, flt, TIP), trades(df, flt, BACK)
            if len(t_tip) < 30 or len(t_back) < 12:
                continue
            for tr in (1.0, 1.25, 1.5, 2.0, 2.5, 3.0):
                tip, back = ev(t_tip, tr), ev(t_back, tr)
                rows.append({"key": g.key, **asdict(g), "band": str(flt.band), "cap": flt.cost_cap, "regime": flt.regime,
                             "TR": tr, "nt": tip["n"], "nb": back["n"], "tip": tip["net_R"], "back": back["net_R"],
                             "wrt": tip["WR"], "wrb": back["WR"], "Rt": tip["R"], "eft": tip["EF_pp"], "efb": back["EF_pp"],
                             "mt": tip["M_pp"], "crt": tip["c_R"],
                             "tipC": ev(t_tip, tr, "C")["net_R"], "backC": ev(t_back, tr, "C")["net_R"]})
        if i % 40 == 0:
            print(f"  {i}/{len(geoms)} geoms")
    df = pd.DataFrame(rows)
    df["both"] = (df.eft > 0) & (df.efb > 0)
    df["pooled"] = (df.tip * df.nt + df.back * df.nb) / (df.nt + df.nb)
    df.to_csv(HERE / "_cycleorb_sweep.csv", index=False)
    pd.set_option("display.width", 250)
    print(f"\n{len(df)} variants; EF > 0 in both windows: {df.both.mean():.1%}")
    for col in ("minutes", "entry_end", "buf_spread_mult", "band", "cap", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), med_pooled=("pooled", "median"), med_tip=("tip", "median"),
                                  med_back=("back", "median"), nt=("nt", "median"), crt=("crt", "median")).round(3).to_string(), "\n")
    best = df[df.both & (df.nt >= 40)].assign(worst=lambda x: x[["tip", "back"]].min(axis=1)).sort_values("worst", ascending=False)
    print(best.head(60)[["key", "band", "cap", "regime", "TR", "nt", "nb", "wrt", "wrb", "Rt", "tip", "back", "eft", "efb", "mt",
                         "crt", "tipC", "backC"]].to_string())
    return 0


# ----------------------------------------------------------------- focus (filled in after the sweep)
def focus_main() -> int:
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    geoms = [Geom(s, mins, ee, ex, stop, buf, mult) for s, mins, (ee, ex), stop, buf, mult in itertools.product(
        *FOCUS_GEOM) if hhmm(s) + mins < hhmm(ee)]
    rows = []
    for g in geoms:
        df = simulate(m1, dctx, hctx, g)
        for b, cc, r, tr in itertools.product(*FOCUS_FILT):
            flt = Filt(b, cc, r)
            tip, back = ev(trades(df, flt, TIP), tr), ev(trades(df, flt, BACK), tr)
            rows.append({"key": g.key, **asdict(g), "band": str(b), "cap": cc, "regime": r, "TR": tr,
                         "nt": tip.get("n", 0), "nb": back.get("n", 0), "tip": tip.get("net_R", np.nan),
                         "back": back.get("net_R", np.nan), "wrt": tip.get("WR", np.nan), "wrb": back.get("WR", np.nan),
                         "eft": tip.get("EF_pp", np.nan), "efb": back.get("EF_pp", np.nan)})
    df = pd.DataFrame(rows)
    df["both"] = (df.eft > 0) & (df.efb > 0)
    df["pooled"] = (df.tip * df.nt + df.back * df.nb) / (df.nt + df.nb)
    df.to_csv(HERE / "_cycleorb_focus.csv", index=False)
    pd.set_option("display.width", 250)
    for col in ("minutes", "entry_end", "buf_spread_mult", "band", "cap", "regime", "TR"):
        print(df.groupby(col).agg(share_both=("both", "mean"), med_pooled=("pooled", "median"),
                                  nt=("nt", "median"), nb=("nb", "median")).round(3).to_string(), "\n")
    for b in ("(0, 1000)", "(40, 1000)"):
        x = df[(df.band == b) & (df.regime == "none") & (df.TR == 1.5)]
        print(f"pooled net R, band {b}, regime none, TR 1.5 -> (minutes, entry_end) x (buf mult, cap)")
        print(x.pivot_table(index=["minutes", "entry_end"], columns=["buf_spread_mult", "cap"], values="pooled").round(3).to_string(), "\n")
        print(x.pivot_table(index=["minutes", "entry_end"], columns=["buf_spread_mult", "cap"], values="nt").to_string(), "\n")
    best = df[df.both & (df.nt >= 40)].assign(worst=lambda x: x[["tip", "back"]].min(axis=1)).sort_values("worst", ascending=False)
    print(best.head(40)[["key", "band", "cap", "regime", "TR", "nt", "nb", "wrt", "wrb", "tip", "back", "eft", "efb"]].to_string())
    return 0


# sweep 2: only cost cap 10 (range >= ~10 spreads) is positive in both windows -> map that boundary and its
# scale-free twin (range % of daily ATR floor)
FOCUS_GEOM = (("09:30",), (15, 20, 25, 30, 35, 40), (("13:30", "15:55"), ("15:00", "15:55")),
              ("opp",), (5.0,), (1.0, 1.5, 2.0))
FOCUS_FILT = (((0, 1000), (30, 1000), (40, 1000), (50, 1000)), (8.0, 9.0, 10.0, 11.0, 12.0, 14.0),
              ("none", "vol0-80", "vol20-100"),
              (1.0, 1.25, 1.5, 2.0))


# ----------------------------------------------------------------- walk-forward (G2)
WF_OOS = [pd.Timestamp(d, tz="UTC") for d in ("2026-05-01", "2026-06-15", "2026-08-01", "2026-09-15", "2026-11-01")]


def walkforward_main() -> int:
    """Framework G2 (section 7.2) at reduced fold length: ~9 months of broker depth cannot hold 4 x 6-month OOS folds.
    Anchored IS from the data start; parameters re-selected per fold on IS only with the frozen objective
    max E_N s.t. EF > M (n_IS >= 20); fallback max E_N s.t. EF > 0, flagged."""
    arm = "14:30" if "gated" in sys.argv else ""  # broker session table applied to every candidate
    m1, d1 = load()
    dctx, hctx = daily_ctx(d1), h1_ctx(m1)
    geoms = [Geom(s, mins, ee, "15:50", stop, buf, mult, arm) for s, mins, (ee, _), stop, buf, mult in itertools.product(
        *FOCUS_GEOM) if hhmm(s) + mins < hhmm(ee)]
    filts = [Filt(b, cc, r) for b, cc, r in itertools.product(*FOCUS_FILT[:3])]
    global CANDIDATE
    CANDIDATE = replace(CANDIDATE, geom=replace(CANDIDATE.geom, arm_utc=arm))
    targets = FOCUS_FILT[3]
    full = (BACK[0], TIP[1])
    pools = {}
    for g in geoms:
        df = simulate(m1, dctx, hctx, g)
        for flt in filts:
            pools[(g, flt)] = trades(df, flt, full)
    if (CANDIDATE.geom, CANDIDATE.filt) not in pools:
        pools[(CANDIDATE.geom, CANDIDATE.filt)] = trades(simulate(m1, dctx, hctx, CANDIDATE.geom), CANDIDATE.filt, full)
    preset = (CANDIDATE.geom, CANDIDATE.filt)

    folds, is_all, oos_all, preset_oos = [], [], [], []
    for lo, hi in itertools.pairwise(WF_OOS):
        best = None
        for key, t in pools.items():
            t_is = t[t["ts"] < lo]
            if len(t_is) < 20:
                continue
            for tr in targets:
                s = ev(t_is, tr)
                rank = (s["EF_pp"] > s["M_pp"], s["EF_pp"] > 0, s["E_N"])
                if best is None or rank > best[0]:
                    best = (rank, key, tr, s)
        (rank, key, tr, s_is) = best
        t = pools[key]
        t_is, t_oos = t[t["ts"] < lo], t[(t["ts"] >= lo) & (t["ts"] < hi)]
        s_oos = ev(t_oos, tr) if len(t_oos) else {"n": 0, "E_N": 0.0}
        is_all.append(t_is[[f"R{tr}", f"{COST}{tr}"]].set_axis(["R", "C"], axis=1))
        oos_all.append(t_oos[[f"R{tr}", f"{COST}{tr}"]].set_axis(["R", "C"], axis=1))
        p = pools[preset]
        p_oos = p[(p["ts"] >= lo) & (p["ts"] < hi)]
        preset_oos.append(p_oos[[f"R{CANDIDATE.target}", f"{COST}{CANDIDATE.target}"]].set_axis(["R", "C"], axis=1))
        g, flt = key
        folds.append({"oos": [str(lo.date()), str(hi.date())], "selected": f"{g.key} {flt} TR{tr}",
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
    (HERE / ("cycleorb_walkforward_gated.json" if arm else "cycleorb_walkforward.json")).write_text(
        json.dumps(out, indent=1, default=str), encoding="utf-8")
    return 0


# ----------------------------------------------------------------- candidate deep-dive
# centre of the focus plateau: band >= 40 % ATR x minutes 15-35 x cap 8-14 x buf 1-1.5 sp x TR 1-2 all positive
# exit 15:50: the broker's Friday session ends 20:55 UTC = 15:55 New York in winter
CANDIDATE = Candidate(Geom("09:30", 30, "13:30", "15:50", "opp", 5.0, 1.0), Filt((40, 1000), 10.0, "none"), 1.5)


def regime_cells(t: pd.DataFrame, tr: float) -> dict:
    cells = {}
    total = float((t[f"R{tr}"] - t[f"{COST}{tr}"]).sum())
    for (v, k), g in t.groupby(["vol", "trend"]):
        s = ev(g, tr)
        s["share_E"] = round(float((g[f"R{tr}"] - g[f"{COST}{tr}"]).sum()) / total, 3) if total else None
        cells[f"{v}/{k}"] = s
    qual = {k: v for k, v in cells.items() if v["n"] >= 30}
    return {"cells": cells, "BM_worst_pp": min((v["BM_pp"] for v in qual.values()), default=None),
            "concentration": max((v["share_E"] for v in qual.values() if v["share_E"] is not None), default=None)}


def detail_main() -> int:
    cand = CANDIDATE
    gated = "gated" in sys.argv  # broker session table 14:30-21:00 UTC all year (what the Strategy Tester applies)
    if gated:
        cand = replace(cand, geom=replace(cand.geom, arm_utc="14:30"))
    m1, d1 = load()
    dctx = daily_ctx(d1)
    hctxs = {VOL_LOOKBACK: h1_ctx(m1)}
    for lb in (round(VOL_LOOKBACK * 0.9), round(VOL_LOOKBACK * 1.1)):
        hctxs[lb] = h1_ctx(m1, lb)
    g = cand.geom
    perturb_geoms = {
        "base": g,
        "minutes-10%": replace(g, minutes=round(g.minutes * 0.9)),
        "minutes+10%": replace(g, minutes=round(g.minutes * 1.1)),
        "buf_pct-10%": replace(g, buf_pct=g.buf_pct * 0.9),
        "buf_pct+10%": replace(g, buf_pct=g.buf_pct * 1.1),
        "buf_mult-10%": replace(g, buf_spread_mult=g.buf_spread_mult * 0.9),
        "buf_mult+10%": replace(g, buf_spread_mult=g.buf_spread_mult * 1.1),
    }
    tr = cand.target
    targets = tuple(sorted({tr, round(tr * 0.9, 3), round(tr * 1.1, 3), *TARGETS, 3.5}))
    sims = {k: simulate(m1, dctx, hctxs[VOL_LOOKBACK], pg, targets) for k, pg in perturb_geoms.items()}
    for lb in list(hctxs)[1:]:
        sims[f"vol_lookback={lb}"] = simulate(m1, dctx, hctxs[lb], g, targets)
    base = sims["base"]
    f0 = cand.filt
    out = {"candidate": {"geom": asdict(g), "filt": asdict(f0), "target": tr, "vol_lookback": VOL_LOOKBACK}}
    full = (BACK[0], TIP[1])
    for name, win in (("tip", TIP), ("back", BACK), ("all", full)):
        t = trades(base, f0, win)
        out[name] = ev(t, tr)
        out[name]["exits"] = t[f"K{tr}"].value_counts().to_dict()
        out[name]["trades_per_month"] = round(len(t) / max(1, t["month"].nunique()), 1)
        out[name]["median_risk_pts"] = round(float(t["risk_pts"].median()), 1)
        print(f"{name:<5} {fmt(out[name])} exits={out[name]['exits']} risk~{out[name]['median_risk_pts']}pt")

    t_all, t_tip = trades(base, f0, full), trades(base, f0, TIP)
    out["months_all"] = {m: round(float((x[f"R{tr}"] - x[f"{COST}{tr}"]).sum()), 2) for m, x in t_all.groupby("month")}
    print("monthly net R (all):", out["months_all"])

    def nets(df, flt, x=tr):
        return {w: ev(trades(df, flt, win), x)["net_R"] for w, win in (("tip", TIP), ("back", BACK))}

    pert = {k: nets(df, f0) for k, df in sims.items() if k != "base"}
    lo, hi = f0.band
    for k, b in (("band_lo-10%", (lo * 0.9, hi)), ("band_lo+10%", (lo * 1.1, hi)),
                 ("band_hi-10%", (lo, hi * 0.9)), ("band_hi+10%", (lo, hi * 1.1))):
        pert[k] = nets(base, replace(f0, band=b))
    for k, cc in (("cost_cap-10%", f0.cost_cap * 0.9), ("cost_cap+10%", f0.cost_cap * 1.1)):
        pert[k] = nets(base, replace(f0, cost_cap=cc))
    for k, x in (("target-10%", round(tr * 0.9, 3)), ("target+10%", round(tr * 1.1, 3))):
        if x >= 1.0:  # never TP < SL
            pert[k] = nets(base, f0, x)
    if f0.regime.startswith("volpct"):
        v = float(f0.regime[6:])
        for k, x in (("volpct-10%", v * 0.9), ("volpct+10%", v * 1.1)):
            pert[k] = nets(base, replace(f0, regime=f"volpct{x:g}"))
    out["perturbation_net_R"] = pert
    for k, v in pert.items():
        print(f"  perturb {k:<20} tip {v['tip']:+.3f}  back {v['back']:+.3f}")

    out["targets_all"] = {x: ev(t_all, x) for x in targets if x >= 1.0}
    for x, s in out["targets_all"].items():
        print(f"  TR {x:<5} {fmt(s)}")

    gross, c = t_all[f"R{tr}"].to_numpy(float), t_all[f"{COST}{tr}"].to_numpy(float)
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
    out["dow_tip_netR"] = {int(k): round(float((x[f"R{tr}"] - x[f"{COST}{tr}"]).mean()), 3) for k, x in t_tip.groupby("dow")}
    path = HERE / ("cycleorb_m5_6m_audit_gated.json" if gated else "cycleorb_m5_6m_audit.json")
    path.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print("wrote", path)
    return 0


if __name__ == "__main__":
    mode = sys.argv[1] if sys.argv[1:] else "sweep"
    raise SystemExit({"sweep": sweep_main, "focus": focus_main, "detail": detail_main, "wf": walkforward_main}[mode]())
