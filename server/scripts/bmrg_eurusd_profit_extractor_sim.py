"""EURUSD Profit Extractor — offline BMRG sleeve simulator (research only).

Mirrors BMRG v1.28 decision logic on closed bars (shift 1 → next bar open):
  - entry when close is beyond mid ± (BBDev + k × step) × σ, k = open legs
  - one side per instance, same-side grid adds, flat lot per level
  - TP_Points > 0 → per-leg SL/TP; TP_Points = 0 → basket closes on mid cross
  - ATR (SMA of TR, points) min / max gates on every entry and add
  - optional fade confirm on the flat book
SL/TP are resolved on M1 (both hit in one M1 bar → SL). Costs: 20 pt RT per leg.

Approach + mandate: research/assets/EURUSD/eurusd_profit_extractor_approach.md

Usage (from repo root):
  py -3.12 server/scripts/bmrg_eurusd_profit_extractor_sim.py [--refresh]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

_SERVER = Path(__file__).resolve().parents[1]
if str(_SERVER) not in sys.path:
    sys.path.insert(0, str(_SERVER))
os.chdir(_SERVER)

from app.analytics.bars import load_ohlcv  # noqa: E402
from app.analytics.regimes import MODEL_VERSION as REGIME_MODEL  # noqa: E402
from app.analytics.regimes import regime_feature_frame  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402

SYMBOL = "EURUSD"
SERVER_TZ = "UTC"  # YWO-Trade server bars match Ouroboros UTC bars exactly (checked 2026-10-31)
POINT = 0.00001
COST_RT_PTS = 20.0
START = pd.Timestamp("2025-01-01", tz="UTC")
TIP_START = pd.Timestamp("2026-05-01", tz="UTC")
LOOKBACK_DAYS = 720
F_GRID = (0.01, 0.02, 0.03, 0.04, 0.06, 0.08, 0.12)
DD_LIMIT = 0.50
RUIN_LIMIT = 0.05
MC_ITERS = 2000
MC_BLOCK = 20

REPO = Path(__file__).resolve().parents[2]
OUT_PATH = REPO / "research" / "assets" / "EURUSD" / "profit_extractor_offline.json"
CACHE = Path(tempfile.gettempdir()) / "ouroboros_eurusd_profit_extractor_bars.pkl"


@dataclass(frozen=True)
class Sleeve:
    name: str
    family: str
    tf: str
    bb_dev: float
    sl_pts: float
    tp_pts: float  # 0 = mid-exit basket
    max_levels: int = 1
    step_sigma: float = 0.5
    atr_min: float = 0.0
    atr_max: float = 0.0
    allow_buy: bool = True
    allow_sell: bool = True
    fade_confirm: bool = False
    fade_max_bars: int = 3
    session: tuple[int, int] | None = None  # server hours [start, end)
    skip_dows: tuple[int, ...] = ()  # Mon=0 … Sun=6 (server time)
    cooldown: int = 0
    weight: float = 1.0  # basket risk = weight × f × equity
    cost_pts: float = COST_RT_PTS  # round-trip cost per leg
    bb_period: int = 20
    bbw_min: float = 0.0  # min BB width % ((upper − lower) / mid × 100)
    skip_hours: tuple[int, ...] = ()  # server hours
    drift_r: float = 0.0  # anti-drift: session move ≥ drift_r × SL against the fade; 0 = off
    drift_mode: str = "block"  # "block" | "downsize"
    drift_size: float = 1 / 3  # basket weight factor when downsizing
    sl_atr: float = 0.0  # > 0 → SL = sl_atr × ATR at entry (EA change needed)
    tp_atr: float = 0.0  # > 0 → TP = tp_atr × ATR at entry


# --------------------------------------------------------------------------- data


def _ns(s: pd.Series) -> np.ndarray:
    return (
        pd.to_datetime(s, utc=True)
        .dt.tz_localize(None)
        .to_numpy(dtype="datetime64[ns]")
        .astype(np.int64)
    )


def load_data(refresh: bool) -> dict[str, pd.DataFrame]:
    if CACHE.exists() and not refresh:
        return pd.read_pickle(CACHE)
    get_settings.cache_clear()
    session = get_session_factory()()
    try:
        data = {
            tf: load_ohlcv(session, SYMBOL, tf, lookback_days=LOOKBACK_DAYS)
            for tf in ("M1", "H1", "D1")
        }
    finally:
        session.close()
    for df in data.values():
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
        for col in ("open", "high", "low", "close"):
            df[col] = df[col].astype(float)
    pd.to_pickle(data, CACHE)
    return data


def resample(m1: pd.DataFrame, rule: str) -> pd.DataFrame:
    return (
        m1.set_index("ts")
        .sort_index()
        .resample(rule)
        .agg({"open": "first", "high": "max", "low": "min", "close": "last"})
        .dropna(subset=["open", "close"])
        .reset_index()
    )


def indicators(bars: pd.DataFrame, period: int = 20) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """iBands(period, PRICE_CLOSE) + iATR(14) as MT5 computes them (SMA, population σ)."""
    c = bars["close"]
    mid = c.rolling(period).mean()
    sd = c.rolling(period).std(ddof=0)
    prev = c.shift(1)
    tr = pd.concat(
        [bars["high"] - bars["low"], (bars["high"] - prev).abs(), (bars["low"] - prev).abs()],
        axis=1,
    ).max(axis=1)
    atr_pts = tr.rolling(14).mean() / POINT
    return mid.to_numpy(), sd.to_numpy(), atr_pts.to_numpy()


# --------------------------------------------------------------------------- engine


def simulate(sl: Sleeve, bars: pd.DataFrame, ind, m1: dict[str, np.ndarray]) -> list[dict]:
    """Return one record per basket cycle (first leg open → book flat)."""
    ts = _ns(bars["ts"])
    srv = pd.to_datetime(bars["ts"], utc=True).dt.tz_convert(SERVER_TZ)
    srv_hour = srv.dt.hour.to_numpy()
    srv_dow = srv.dt.dayofweek.to_numpy()
    last_entry_bar = -(10**9)
    o = bars["open"].to_numpy()
    c = bars["close"].to_numpy()
    mid, sd, atr = ind
    m1_ts, m1o, m1h, m1l = m1["ts"], m1["open"], m1["high"], m1["low"]
    bstart = np.searchsorted(m1_ts, ts, side="left")
    bend = np.append(bstart[1:], len(m1_ts))

    mid_exit = sl.tp_pts == 0 and sl.tp_atr == 0

    sess_start = sl.session[0] if sl.session else 0
    day = srv.dt.date
    in_sess = srv_hour >= sess_start
    sess_open = (
        pd.Series(np.where(in_sess, o, np.nan)).groupby(day.to_numpy()).transform("first").to_numpy()
    )
    sess_open = np.where(in_sess, sess_open, np.nan)

    legs: list[dict] = []
    basket: dict | None = None
    baskets: list[dict] = []
    fade: dict | None = None

    def close_leg(lg: dict, px: float, t_ns: int) -> None:
        pnl = lg["side"] * (px - lg["entry"]) / POINT - sl.cost_pts
        basket["pnl_pts"] += pnl
        basket["close_ns"] = max(basket["close_ns"], t_ns)

    def finalize() -> None:
        nonlocal basket
        basket["pnl_R"] = basket["pnl_pts"] / (sl.max_levels * basket["sl_pts"])
        baskets.append(basket)
        basket = None

    def exit_px(lg: dict, a: int, b: int) -> tuple[float, int] | None:
        lo, hi = m1l[a:b], m1h[a:b]
        if lg["side"] == 1:
            hs = lo <= lg["sl"]
            ht = hi >= lg["tp"] if lg["tp"] else np.zeros_like(hs)
        else:
            hs = hi >= lg["sl"]
            ht = lo <= lg["tp"] if lg["tp"] else np.zeros_like(hs)
        hit = hs | ht
        if not hit.any():
            return None
        j = int(np.argmax(hit))
        op = m1o[a + j]
        if hs[j]:
            gapped = op < lg["sl"] if lg["side"] == 1 else op > lg["sl"]
            return (op if gapped else lg["sl"]), int(m1_ts[a + j])
        gapped = op > lg["tp"] if lg["side"] == 1 else op < lg["tp"]
        return (op if gapped else lg["tp"]), int(m1_ts[a + j])

    t0 = max(int(np.searchsorted(ts, int(_ns(pd.Series([START]))[0]))), 25)
    n = len(ts)
    for t in range(t0, n - 1):
        # 1) broker SL/TP during bar t
        a, b = bstart[t], bend[t]
        if legs and b > a:
            still = []
            for lg in legs:
                hit = exit_px(lg, a, b)
                if hit is None:
                    still.append(lg)
                else:
                    close_leg(lg, hit[0], hit[1])
            legs = still
            if not legs and basket is not None:
                finalize()

        # 2) closed-bar decision at close of t → act at open of t+1
        if np.isnan(sd[t]) or np.isnan(atr[t]) or sd[t] <= 0:
            continue
        side_open = legs[0]["side"] if legs else 0

        if mid_exit and side_open:
            if (side_open == 1 and c[t] >= mid[t]) or (side_open == -1 and c[t] <= mid[t]):
                for lg in legs:
                    close_leg(lg, o[t + 1], int(ts[t + 1]))
                legs = []
                finalize()
                continue

        k = len(legs)
        if k >= sl.max_levels:
            continue
        dev = sl.bb_dev + k * sl.step_sigma
        buy_hit = sl.allow_buy and c[t] <= mid[t] - dev * sd[t]
        sell_hit = sl.allow_sell and c[t] >= mid[t] + dev * sd[t]

        want = 0
        if side_open == 0 and sl.fade_confirm:
            if fade is not None:
                fade["age"] += 1
                if fade["age"] > sl.fade_max_bars:
                    fade = None
            if buy_hit and sell_hit:
                fade = None
            elif fade is not None:
                fs = fade["side"]
                lvl = mid[t] - fs * sl.bb_dev * sd[t]
                if (fs == 1 and sell_hit) or (fs == -1 and buy_hit):
                    fade = {"side": -fs, "age": 0}
                elif fade["age"] >= 1 and (
                    (fs == 1 and lvl < c[t] < mid[t]) or (fs == -1 and mid[t] < c[t] < lvl)
                ):
                    want = fs
                    fade = None
            elif buy_hit:
                fade = {"side": 1, "age": 0}
            elif sell_hit:
                fade = {"side": -1, "age": 0}
        else:
            if side_open:
                fade = None
            if side_open == 0:
                want = 1 if buy_hit else (-1 if sell_hit else 0)
            elif side_open == 1 and buy_hit:
                want = 1
            elif side_open == -1 and sell_hit:
                want = -1
        if not want:
            continue
        if sl.atr_min and atr[t] < sl.atr_min:
            continue
        if sl.atr_max and atr[t] > sl.atr_max:
            continue
        if sl.session and not (sl.session[0] <= srv_hour[t + 1] < sl.session[1]):
            continue
        if srv_dow[t + 1] in sl.skip_dows:
            continue
        if sl.cooldown and t - last_entry_bar < sl.cooldown:
            continue
        if srv_hour[t + 1] in sl.skip_hours:
            continue
        if sl.bbw_min and 200.0 * sl.bb_dev * sd[t] / abs(mid[t]) < sl.bbw_min:
            continue

        sl_pts = sl.sl_atr * atr[t] if sl.sl_atr else sl.sl_pts
        tp_pts = sl.tp_atr * atr[t] if sl.tp_atr else sl.tp_pts
        size = 1.0
        if sl.drift_r and not np.isnan(sess_open[t]):
            drift = (c[t] - sess_open[t]) / POINT
            thr = sl.drift_r * sl_pts
            if (want == 1 and drift <= -thr) or (want == -1 and drift >= thr):
                if sl.drift_mode == "block":
                    continue
                size = sl.drift_size

        last_entry_bar = t + 1
        entry = o[t + 1]
        legs.append(
            {
                "side": want,
                "entry": entry,
                "sl": entry - want * sl_pts * POINT,
                "tp": (entry + want * tp_pts * POINT) if tp_pts else 0.0,
            }
        )
        if basket is None:
            basket = {
                "sleeve": sl.name,
                "family": sl.family,
                "tf": sl.tf,
                "side": "buy" if want == 1 else "sell",
                "open_ns": int(ts[t + 1]),
                "close_ns": int(ts[t + 1]),
                "legs": 0,
                "pnl_pts": 0.0,
                "atr_pts": float(atr[t]),
                "srv_hour": int(srv_hour[t + 1]),
                "srv_dow": int(srv_dow[t + 1]),
                "weight": sl.weight * size,
                "sl_pts": float(sl_pts),
            }
        basket["legs"] += 1

    if legs and basket is not None:
        for lg in legs:
            close_leg(lg, c[-1], int(ts[-1]))
        finalize()
    return baskets


# --------------------------------------------------------------------------- scoring


def stats(r: np.ndarray) -> dict:
    r = np.asarray(r, dtype=float)
    n = len(r)
    wins, losses = r[r > 0], r[r < 0]
    if n == 0 or len(wins) == 0 or len(losses) == 0:
        return {"n": n}
    wr = len(wins) / (len(wins) + len(losses))
    aw, al = float(wins.mean()), float(-losses.mean())
    big_r = aw / al
    bwr = 1.0 / (1.0 + big_r)
    var = float(r.var())
    return {
        "n": n,
        "WR": round(wr, 4),
        "R": round(big_r, 3),
        "BWR": round(bwr, 4),
        "BM_net_pp": round(100 * (wr - bwr), 2),
        "M_pp": round(100 * 1.96 * np.sqrt(wr * (1 - wr) / n), 2),
        "E_N": round(wr * (big_r + 1) - 1, 4),
        "mean_R": round(float(r.mean()), 4),
        "sum_R": round(float(r.sum()), 2),
        "kelly_f": round(float(r.mean()) / var, 4) if var > 0 else None,
    }


def equity_path(ev: pd.DataFrame, f: float) -> tuple[pd.Series, float]:
    """Closed-basket equity with concurrent risk sized at each basket's open."""
    timeline = [(t, 0, i) for i, t in zip(ev.index, ev["open_ns"])]
    timeline += [(t, 1, i) for i, t in zip(ev.index, ev["close_ns"])]
    timeline.sort()
    eq, peak, max_dd = 1.0, 1.0, 0.0
    risk: dict[int, float] = {}
    pts_t, pts_e = [], []
    for t, kind, i in timeline:
        if kind == 0:
            risk[i] = f * ev.at[i, "weight"] * eq
            continue
        eq = max(eq + ev.at[i, "pnl_R"] * risk.pop(i), 0.0)
        peak = max(peak, eq)
        max_dd = max(max_dd, 1 - eq / peak if peak > 0 else 1.0)
        pts_t.append(t)
        pts_e.append(eq)
    s = pd.Series(pts_e, index=pd.to_datetime(pts_t, utc=True))
    return s, max_dd


def monthly_returns(path: pd.Series) -> pd.Series:
    me = path.resample("ME").last().ffill()
    prev = me.shift(1).fillna(1.0)
    return (me / prev - 1).rename(lambda d: d.strftime("%Y-%m"))


def monte_carlo(x: np.ndarray, f: float, months: float, rng: np.random.Generator) -> dict:
    """MC-2 block bootstrap of weighted basket R, sequential compounding."""
    n = len(x)
    nb = int(np.ceil(n / MC_BLOCK))
    starts = rng.integers(0, max(n - MC_BLOCK, 1), size=(MC_ITERS, nb))
    idx = (starts[:, :, None] + np.arange(MC_BLOCK)[None, None, :]).reshape(MC_ITERS, -1)[:, :n]
    rets = np.clip(1 + f * x[idx], 0.0, None)
    eq = np.cumprod(rets, axis=1)
    peak = np.maximum.accumulate(np.maximum(eq, 1.0), axis=1)
    dd = (1 - eq / peak).max(axis=1)
    ruin = (eq.min(axis=1) <= 0.5).mean()
    g = np.where(eq[:, -1] > 0, eq[:, -1] ** (1 / months) - 1, -1.0)
    return {
        "median_G_month": round(float(np.median(g)), 4),
        "p05_G_month": round(float(np.quantile(g, 0.05)), 4),
        "P95_MaxDD": round(float(np.quantile(dd, 0.95)), 4),
        "P_ruin_50": round(float(ruin), 4),
    }


# --------------------------------------------------------------------------- sleeves


def build_sleeves(tf_params: dict[str, dict]) -> dict[str, Sleeve]:
    out: dict[str, Sleeve] = {}

    def add(s: Sleeve) -> None:
        out[s.name] = s

    for tf, p in tf_params.items():
        sl_g, tp_g = p["sl_good"], p["tp_good"]
        sl_b = p["sl_bad"]
        split = p["atr_p90"]
        for side, ab, as_ in (("buy", True, False), ("sell", False, True)):
            add(Sleeve(f"A_G_{side}_{tf}", f"A_good_{tf}", tf, 2.0, sl_g, tp_g, 3, 0.5,
                       atr_max=split, allow_buy=ab, allow_sell=as_))
            add(Sleeve(f"A_Gmid_{side}_{tf}", f"A_good_mid_{tf}", tf, 2.0, sl_g, 0, 3, 0.5,
                       atr_max=split, allow_buy=ab, allow_sell=as_))
            add(Sleeve(f"A_B_{side}_{tf}", f"A_bad_{tf}", tf, 2.8, sl_b, sl_b, 1,
                       atr_min=split, allow_buy=ab, allow_sell=as_, fade_confirm=True,
                       weight=1 / 3))
        if tf == "M15":
            # Calibration: P2 light chart sleeve (Tester magic 26101817) geometry + filters
            add(Sleeve("CAL_P2_M15", "CAL_P2_M15", tf, 2.3, 300, 375, 1, atr_max=74,
                       session=(12, 20), skip_dows=(1,), cooldown=3))
            add(Sleeve("S_in_M15", "S_in_M15", tf, 2.0, sl_g, tp_g, 1, session=(12, 20)))
            add(Sleeve("S_in_grid_M15", "S_in_grid_M15", tf, 2.0, sl_g, tp_g, 3, 0.5,
                       session=(12, 20)))
            add(Sleeve("S_in_grid_noTue_M15", "S_in_grid_noTue_M15", tf, 2.0, sl_g, tp_g, 3, 0.5,
                       session=(12, 20), skip_dows=(1,)))
            add(Sleeve("S_off_FC_M15", "S_off_FC_M15", tf, 2.8, sl_b, sl_b, 1,
                       fade_confirm=True, session=(20, 24), weight=1 / 3))
            add(Sleeve("S_off_FC2_M15", "S_off_FC_M15", tf, 2.8, sl_b, sl_b, 1,
                       fade_confirm=True, session=(0, 12), weight=1 / 3))
            for side, ab, as_ in (("buy", True, False), ("sell", False, True)):
                add(Sleeve(f"FC_all_{side}_M15", "FC_all_M15", tf, 2.8, sl_b, sl_b, 1,
                           allow_buy=ab, allow_sell=as_, fade_confirm=True))
                add(Sleeve(f"FC22_all_{side}_M15", "FC22_all_M15", tf, 2.2, sl_g, tp_g, 1,
                           allow_buy=ab, allow_sell=as_, fade_confirm=True))
            add(Sleeve("REF_M15", "REF_M15", tf, 2.0, sl_g, tp_g, 1))
            add(Sleeve("B_grid_M15", "B_grid_M15", tf, 2.0, round(sl_g * 1.5 / 5) * 5, 0, 5, 0.45))
            for dev in (2.0, 2.4, 2.8):
                add(Sleeve(f"C_ladder{dev:.1f}_M15", "C_ladder_M15", tf, dev, sl_g, tp_g, 1))
    return out


def portfolios(names: list[str]) -> dict[str, list[str]]:
    def pick(*prefixes: str) -> list[str]:
        return [n for n in names if any(n.startswith(p) for p in prefixes)]

    return {
        "CAL_P2_M15 (tester calibration)": ["CAL_P2_M15"],
        "S_in_M15 (session 12-20, all days)": ["S_in_M15"],
        "S_in_grid_M15 (session grid L3)": ["S_in_grid_M15"],
        "S_split (in-session + off-session FC)": ["S_in_M15", "S_off_FC_M15", "S_off_FC2_M15"],
        "S_split_grid (no skips)": ["S_in_grid_M15", "S_off_FC_M15", "S_off_FC2_M15"],
        "S_in_grid_noTue_M15 (skip Tue)": ["S_in_grid_noTue_M15"],
        "FC_all_M15 (fade-confirm 2.8σ, all bars)": pick("FC_all_"),
        "FC22_all_M15 (fade-confirm 2.2σ, all bars)": pick("FC22_all_"),
        "REF_M15 (one instance, no gates)": ["REF_M15"],
        "A_M15 (good TP legs + bad)": pick("A_G_buy_M15", "A_G_sell_M15", "A_B_buy_M15", "A_B_sell_M15"),
        "A_good_only_M15": pick("A_G_buy_M15", "A_G_sell_M15"),
        "A_mid_M15 (good mid-exit + bad)": pick("A_Gmid_buy_M15", "A_Gmid_sell_M15", "A_B_buy_M15", "A_B_sell_M15"),
        "B_grid_M15": ["B_grid_M15"],
        "C_ladder_M15": pick("C_ladder"),
        "A+D (A on M5+M15+H1)": pick("A_G_buy", "A_G_sell", "A_B_buy", "A_B_sell"),
    }


# --------------------------------------------------------------------------- main


def regime_lookup(df: pd.DataFrame, tf: str, dur: pd.Timedelta) -> pd.DataFrame:
    feat = regime_feature_frame(df, tf)
    out = pd.DataFrame(
        {
            "avail": (pd.to_datetime(feat["ts"], utc=True) + dur).astype("datetime64[ns, UTC]"),
            f"regime_{tf}": feat["confirmed_regime"].astype("string"),
        }
    ).dropna()
    return out.sort_values("avail")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true", help="reload bars from Postgres")
    args = ap.parse_args()

    data = load_data(args.refresh)
    m1 = data["M1"].sort_values("ts").reset_index(drop=True)
    m1_arr = {
        "ts": _ns(m1["ts"]),
        "open": m1["open"].to_numpy(),
        "high": m1["high"].to_numpy(),
        "low": m1["low"].to_numpy(),
    }
    bars = {"M5": resample(m1, "5min"), "M15": resample(m1, "15min"), "H1": resample(m1, "1h")}
    inds = {tf: indicators(b) for tf, b in bars.items()}

    tf_params: dict[str, dict] = {}
    for tf, b in bars.items():
        win = (b["ts"] >= START).to_numpy()
        atr = inds[tf][2][win]
        atr = atr[~np.isnan(atr)]
        p50, p90 = float(np.quantile(atr, 0.5)), float(np.quantile(atr, 0.9))
        sl_good = max(int(round(6.5 * p50 / 5) * 5), 100)
        tf_params[tf] = {
            "atr_p50": round(p50, 1),
            "atr_p90": round(p90, 1),
            "sl_good": sl_good,
            "tp_good": int(round(sl_good * 1.25 / 5) * 5),
            "sl_bad": 2 * sl_good,
        }

    sleeves = build_sleeves(tf_params)
    events = []
    for s in sleeves.values():
        events += simulate(s, bars[s.tf], inds[s.tf], m1_arr)
    ev = pd.DataFrame(events)
    ev["open_ts"] = pd.to_datetime(ev["open_ns"], utc=True).astype("datetime64[ns, UTC]")
    ev["month"] = ev["open_ts"].dt.strftime("%Y-%m")

    ev = ev.sort_values("open_ts").reset_index(drop=True)
    for tf, dur in (("H1", pd.Timedelta(hours=1)), ("D1", pd.Timedelta(days=1))):
        ev = pd.merge_asof(
            ev, regime_lookup(data[tf], tf, dur), left_on="open_ts", right_on="avail",
            direction="backward",
        ).drop(columns="avail")

    data_end = m1["ts"].iloc[-1]
    months = max((data_end - START).days / 30.44, 1.0)

    sleeve_stats = {}
    for name, g in ev.groupby("sleeve"):
        tip = g[g["open_ts"] >= TIP_START]
        sleeve_stats[name] = {
            "config": asdict(sleeves[name]),
            "full": stats(g["pnl_R"].to_numpy()),
            "tip": stats(tip["pnl_R"].to_numpy()),
            "baskets_per_month": round(len(g) / months, 1),
            "avg_legs": round(float(g["legs"].mean()), 2),
        }

    cells = {}
    for key in ("regime_D1", "regime_H1"):
        rows = []
        for (fam, reg, side), g in ev.groupby(["family", key, "side"], dropna=False):
            r = g["pnl_R"].to_numpy()
            rows.append(
                {
                    "family": fam, "regime": str(reg), "side": side, "n": len(r),
                    "WR": round(float((r > 0).mean()), 3), "mean_R": round(float(r.mean()), 3),
                    "sum_R": round(float(r.sum()), 2),
                }
            )
        cells[key] = rows

    bucket = pd.cut(ev["srv_hour"], [0, 8, 12, 20, 24], right=False,
                    labels=["00-08", "08-12", "12-20", "20-24"])
    session_cells = []
    for (fam, b, dow), g in ev.assign(bucket=bucket).groupby(
        ["family", "bucket", ev["srv_dow"] == 1], observed=True
    ):
        r = g["pnl_R"].to_numpy()
        session_cells.append(
            {
                "family": fam, "srv_hours": str(b), "tuesday": bool(dow), "n": len(r),
                "WR": round(float((r > 0).mean()), 3), "mean_R": round(float(r.mean()), 3),
                "sum_R": round(float(r.sum()), 2),
            }
        )
    cells["session"] = session_cells

    rng = np.random.default_rng(7)
    port_out = {}
    for pname, members in portfolios(list(sleeves)).items():
        pe = ev[ev["sleeve"].isin(members)].sort_values("close_ns").reset_index(drop=True)
        if pe.empty:
            continue
        x = (pe["pnl_R"] * pe["weight"]).to_numpy()
        grid = []
        for f in F_GRID:
            mc = monte_carlo(x, f, months, rng)
            path, mdd = equity_path(pe, f)
            mr = monthly_returns(path)
            grid.append(
                {
                    "f": f, **mc,
                    "path_final_x": round(float(path.iloc[-1]), 3),
                    "path_MaxDD_closed": round(mdd, 4),
                    "path_mean_month": round(float(mr.mean()), 4),
                    "path_worst_month": round(float(mr.min()), 4),
                    "path_pct_pos_months": round(float((mr > 0).mean()), 3),
                }
            )
        ok = [g for g in grid if g["P95_MaxDD"] <= DD_LIMIT and g["P_ruin_50"] <= RUIN_LIMIT]
        best = max(ok, key=lambda g: g["median_G_month"]) if ok else None
        monthly_r = (
            pe.assign(wR=pe["pnl_R"] * pe["weight"]).groupby("month")["wR"].sum().round(2).to_dict()
        )
        port_out[pname] = {
            "members": members,
            "baskets": len(pe),
            "baskets_per_month": round(len(pe) / months, 1),
            "stats_weighted_R": stats(x),
            "f_grid": grid,
            "chosen_f": best,
            "monthly_sum_R": monthly_r,
        }

    out = {
        "generated_at": datetime.now(UTC).isoformat(),
        "symbol": SYMBOL,
        "window": {"start": str(START), "end": str(data_end), "months": round(months, 1)},
        "tip_start": str(TIP_START),
        "cost_rt_pts_per_leg": COST_RT_PTS,
        "regime_model": REGIME_MODEL,
        "mandate": {"DD_limit_P95": DD_LIMIT, "P_ruin_50_max": RUIN_LIMIT},
        "tf_params": tf_params,
        "sleeves": sleeve_stats,
        "portfolios": port_out,
        "regime_cells": cells,
        "notes": [
            "Offline replay of BMRG v1.28 logic; not a Strategy Tester blotter.",
            "SL/TP resolved on M1; same-M1 SL+TP counts as SL; gaps fill at M1 open.",
            "Basket 1R = MaxLevels × SL_pts (declared max basket risk, framework §1.3).",
            "Equity is closed-basket; floating DD inside open baskets is larger.",
            "No swap, no spread filter, no session/weekday filter (mandate: no skips).",
        ],
    }
    OUT_PATH.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")

    print(json.dumps({"wrote": str(OUT_PATH), "window": out["window"], "tf_params": tf_params}, indent=2))
    for name, s in sorted(sleeve_stats.items()):
        print(f"{name:22s} full={s['full']} tip={s['tip'].get('mean_R')} bpm={s['baskets_per_month']}")
    for pname, p in port_out.items():
        print(f"\n{pname}: baskets/mo={p['baskets_per_month']} stats={p['stats_weighted_R']}")
        print(f"  chosen={p['chosen_f']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
