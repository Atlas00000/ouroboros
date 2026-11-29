"""CycleORB v1.03 preset study — EURUSD, YWO-Trade, M5 chart.

Replicates the EA's trade logic (Setup.mqh) on broker M1 bars, sweeps its inputs with
TargetR >= 1 only, and scores every set with docs/framework/unified_edge_framework.md.

Broker clock (verified from NFP spikes and the NY 17:00 rollover spread spike):
London time (GMT/BST) through 2025, fixed UTC from 2026. Bars are converted to UTC here.

Fill model: buy stops trigger on ask (bid high + bar spread), sell stops on bid; SL wins any
bar where SL and TP are both touched, including the fill bar. Gaps fill at the bar open.

Bar spreads are floored at SPREAD_FLOOR_PTS (history before 2025 often records 0).
Costs (framework 4.1): c_R = spread_in + spread_out + 0.5 x spread per market leg
(entry stop, SL stop, time exit; TP is a limit). Gross outcomes are mid-based; `net` is the
order-price outcome a zero-slippage tester would show.

Usage:
    python _cycleorb_m5_preset_study.py sweep     # simulate grid 2023-09..2026-10, cache results
    python _cycleorb_m5_preset_study.py select    # walk-forward + candidate table
    python _cycleorb_m5_preset_study.py holdout   # PRESET + neighbours on 2020-09..2023-08
    python _cycleorb_m5_preset_study.py stage3    # Kelly + Monte Carlo on 2020-09..2026-10
"""
from __future__ import annotations

import itertools
import json
import sys
from datetime import date, datetime, timedelta
from multiprocessing import Pool
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
CACHE = ROOT / "data" / "cache"
BARS_PKL = CACHE / "eurusd_m1_d1_2023_2026.pkl"
SWEEP_PKL = CACHE / "cycleorb_sweep.pkl"

SYMBOL = "EURUSD"
POINT = 1e-5
START = datetime(2023, 9, 1)
END = datetime(2026, 11, 1)
UTC_CUTOVER = pd.Timestamp("2026-01-01")
LON, NY = ZoneInfo("Europe/London"), ZoneInfo("America/New_York")

REVIEW_FROM = pd.Timestamp("2026-05-01")  # last 6 months
FOLDS = [  # anchored walk-forward, 6-month OOS (framework 7.2)
    ("2024-11-01", "2025-05-01"),
    ("2025-05-01", "2025-11-01"),
    ("2025-11-01", "2026-05-01"),
    ("2026-05-01", "2026-11-01"),
]

TARGETS = [1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0]
STOP_MODES = ["opp", "mid"]
BUFFERS = [(0.0, 0.0), (1.0, 0.0), (2.0, 5.0), (2.0, 10.0), (3.0, 10.0)]
FILTERS = list(itertools.product([0.0, 10.0, 15.0], [35.0, 50.0, 1000.0], [10.0, 20.0, 1000.0]))
SESSIONS = {
    "LON": dict(tz=LON, starts=["07:00", "08:00"], minutes=[15, 30, 60],
                entry_ends=["10:00", "11:00", "12:00"], exits=["12:00", "14:00", "16:00"]),
    "NY": dict(tz=NY, starts=["08:00", "08:30", "09:30"], minutes=[15, 30, 60],
               entry_ends=["11:00", "11:30", "12:30"], exits=["13:00", "15:00", "16:00"]),
}
WR_MIN = 0.45  # "functional" win-rate floor for the preset
# Broker history stores spread 0 on most bars before 2025; framework 4.1 default = median session
# spread, measured at 5 points for 06:00-09:00 UTC in 2025-2026.
SPREAD_FLOOR_PTS = 5

# Chosen set: (session, range start, range minutes, entry end, exit, stop mode, buffer), filter, target
PRESET = (("LON", "07:00", 60, "11:00", "14:00", "opp", (2.0, 10.0)), (18.0, 1000.0, 20.0), 3.0)
HOLDOUT = (datetime(2020, 9, 1), datetime(2023, 9, 1))  # pre-sample check; informed MinRangeATR 15 -> 18
HOLDOUT_PKL = CACHE / "eurusd_m1_d1_2020_2023.pkl"


# --------------------------------------------------------------------------- data
def server_offset_hours(day: pd.Timestamp) -> int:
    if day >= UTC_CUTOVER:
        return 0
    return int(LON.utcoffset(day.to_pydatetime().replace(hour=12)).total_seconds() // 3600)


def load_bars(start: datetime = START, end: datetime = END, pkl: Path = BARS_PKL) -> dict:
    if pkl.exists():
        return pd.read_pickle(pkl)
    import MetaTrader5 as mt5

    if not mt5.initialize():
        raise RuntimeError(mt5.last_error())
    m1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_M1, start, end))
    d1 = pd.DataFrame(mt5.copy_rates_range(SYMBOL, mt5.TIMEFRAME_D1, start - timedelta(days=500), end))
    mt5.shutdown()

    server = pd.to_datetime(m1.time, unit="s")
    days = server.dt.normalize()
    offs = {d: server_offset_hours(d) for d in days.unique()}
    utc = m1.time.to_numpy() - days.map(offs).to_numpy() * 3600

    d1["day"] = pd.to_datetime(d1.time, unit="s")
    prev_close = d1.close.shift(1)
    tr = np.maximum(d1.high - d1.low, np.maximum((d1.high - prev_close).abs(), (d1.low - prev_close).abs()))
    d1["atr14"] = tr.rolling(14).mean()  # iATR(D1,14) incl. broker Sunday bars, as the EA sees it

    wk = d1[d1.day.dt.dayofweek < 5].copy()  # regime tags: weekday bars only
    prev_close = wk.close.shift(1)
    tr = np.maximum(wk.high - wk.low, np.maximum((wk.high - prev_close).abs(), (wk.low - prev_close).abs()))
    wk["atr20"] = tr.rolling(20).mean()
    wk["atr_pct"] = wk.atr20.rolling(252, min_periods=100).rank(pct=True)
    change = (wk.close - wk.close.shift(50)).abs()
    path = wk.close.diff().abs().rolling(50).sum()
    wk["er50"] = change / path

    bars = dict(
        start=start, end=end,
        t=utc.astype(np.int64), o=m1.open.to_numpy(), h=m1.high.to_numpy(), l=m1.low.to_numpy(),
        s=m1.spread.to_numpy() * POINT,
        d1=d1[["day", "atr14"]].reset_index(drop=True),
        regime=wk[["day", "atr_pct", "er50"]].reset_index(drop=True),
    )
    CACHE.mkdir(parents=True, exist_ok=True)
    pd.to_pickle(bars, pkl)
    return bars


def utc_ts(local_day: date, hhmm: str, tz: ZoneInfo) -> int:
    h, m = map(int, hhmm.split(":"))
    return int(datetime(local_day.year, local_day.month, local_day.day, h, m, tzinfo=tz).timestamp())


def last_weekday_of_month(d: date) -> bool:
    nxt = d + timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt.month != d.month


# --------------------------------------------------------------------------- simulation
B: dict = {}


def _init(bars: dict) -> None:
    B.update(start=START, end=END)
    B.update(bars)
    B["s"] = np.maximum(B["s"], SPREAD_FLOOR_PTS * POINT)
    B["d1_days"] = B["d1"].day.to_numpy().astype("datetime64[s]").astype(np.int64)
    B["d1_atr"] = B["d1"].atr14.to_numpy()
    B["rg_days"] = B["regime"].day.to_numpy().astype("datetime64[s]").astype(np.int64)


def simulate(cfg: tuple) -> tuple:
    """One timing/stop/buffer config -> per-trade arrays (all targets at once)."""
    sess, start, minutes, entry_end, exit_at, stop_mode, (buf_mult, buf_pct) = cfg
    tz = SESSIONS[sess]["tz"]
    t, o, h, l, s = B["t"], B["o"], B["h"], B["l"], B["s"]
    rows = []
    day = B["start"].date()
    while day < B["end"].date():
        if day.weekday() < 5:
            rows.append(_sim_day(day, tz, start, minutes, entry_end, exit_at, stop_mode,
                                 buf_mult, buf_pct, t, o, h, l, s))
        day += timedelta(days=1)
    rows = [r for r in rows if r is not None]
    cols = ["t_entry", "atr_pct", "cost_pct", "rg_atr", "rg_er", "buy"]
    base = {c: np.array([r[i] for r in rows]) for i, c in enumerate(cols)}
    for k in ("net", "gross", "cR"):
        base[k] = np.array([r[6][k] for r in rows]).reshape(len(rows), len(TARGETS))
    return cfg, base


def _sim_day(day, tz, start, minutes, entry_end, exit_at, stop_mode, buf_mult, buf_pct, t, o, h, l, s):
    rs = utc_ts(day, start, tz)
    re = rs + minutes * 60
    ee, ex = utc_ts(day, entry_end, tz), utc_ts(day, exit_at, tz)
    i_rs, i_re, i_ee, i_ex = np.searchsorted(t, [rs, re, ee, ex])
    n = i_re - i_rs
    if n < max(1, minutes // 2) or i_re >= i_ee or i_ex >= len(t):
        return None

    server_eval = pd.Timestamp(t[i_re], unit="s")
    server_eval += pd.Timedelta(hours=server_offset_hours(server_eval.normalize()))
    if last_weekday_of_month(server_eval.date()):
        return None  # InpNoEntryLastDay
    sday = int(server_eval.normalize().timestamp())
    k = np.searchsorted(B["d1_days"], sday) - 1  # CopyBuffer shift 1
    atr = B["d1_atr"][k] if k >= 0 else np.nan
    if not atr > 0:
        return None

    hi, lo = h[i_rs:i_re].max(), l[i_rs:i_re].min()
    rng = hi - lo
    if rng <= 0:
        return None
    spread = s[i_rs:i_re].mean() if s[i_rs:i_re].sum() > 0 else s[i_re]
    atr_pct = 100 * rng / atr
    cost_pct = 100 * spread / rng

    buf = max(buf_mult * spread, rng * buf_pct / 100)
    mid = (hi + lo) / 2
    buy_e, sell_e = round(hi + buf, 5), round(lo - buf, 5)
    buy_sl = round(mid if stop_mode == "mid" else lo, 5)
    sell_sl = round(mid if stop_mode == "mid" else hi, 5)

    bid0, ask0 = o[i_re], o[i_re] + s[i_re]
    buy_ok, sell_ok = buy_e > ask0, sell_e < bid0
    if not (buy_ok or sell_ok):
        return None
    win = slice(i_re, i_ee)
    jb = np.argmax(h[win] + s[win] >= buy_e) if buy_ok and (h[win] + s[win] >= buy_e).any() else None
    js = np.argmax(l[win] <= sell_e) if sell_ok and (l[win] <= sell_e).any() else None
    if jb is None and js is None:
        return None
    if jb is not None and js is not None and jb == js:
        j = i_re + jb
        is_buy = abs(buy_e - (o[j] + s[j])) <= abs(o[j] - sell_e)
    else:
        is_buy = js is None or (jb is not None and jb < js)
    j = i_re + (jb if is_buy else js)

    if is_buy:
        entry, sl = buy_e, buy_sl
        fill = max(entry, o[j] + s[j])
    else:
        entry, sl = sell_e, sell_sl
        fill = min(entry, o[j])
    rd = abs(entry - sl)
    if rd <= 0:
        return None

    p = slice(j, i_ex)
    if is_buy:
        sl_hit = l[p] <= sl
        fav = np.maximum.accumulate(h[p])
    else:
        sl_hit = h[p] + s[p] >= sl
        fav = -np.minimum.accumulate(l[p] + s[p])
    k_sl = np.argmax(sl_hit) if sl_hit.any() else None
    s_in = s[j]

    out = {"net": [], "gross": [], "cR": []}
    for r in TARGETS:
        tp = round(entry + r * rd, 5) if is_buy else round(entry - r * rd, 5)
        tp_hit = fav >= (tp if is_buy else -tp)
        k_tp = np.argmax(tp_hit) if tp_hit.any() else None
        if k_tp is not None and (k_sl is None or k_tp < k_sl):
            px, kx, market_exit = tp, j + k_tp, False
        elif k_sl is not None:
            kx = j + k_sl
            px = min(sl, o[kx]) if is_buy else max(sl, o[kx] + s[kx])
            market_exit = True
        else:
            kx = i_ex
            px = o[kx] if is_buy else o[kx] + s[kx]
            market_exit = True
        net = (px - fill) / rd if is_buy else (fill - px) / rd
        s_out = s[kx]
        gross = net + 0.5 * (s_in + s_out) / rd
        c_r = (s_in + s_out + 0.5 * s_in + (0.5 * s_out if market_exit else 0.0)) / rd
        out["net"].append(net)
        out["gross"].append(gross)
        out["cR"].append(c_r)

    rk = np.searchsorted(B["rg_days"], sday) - 1
    rg = B["regime"].iloc[rk] if rk >= 0 else None
    return (t[j], atr_pct, cost_pct, rg.atr_pct if rg is not None else np.nan,
            rg.er50 if rg is not None else np.nan, is_buy, out)


def grid() -> list[tuple]:
    cfgs = []
    for sess, g in SESSIONS.items():
        for st, mins, ee, ex, sm, buf in itertools.product(
                g["starts"], g["minutes"], g["entry_ends"], g["exits"], STOP_MODES, BUFFERS):
            h, m = map(int, st.split(":"))
            eh, em = map(int, ee.split(":"))
            if h * 60 + m + mins < eh * 60 + em:
                cfgs.append((sess, st, mins, ee, ex, sm, buf))
    return cfgs


def run_sweep() -> None:
    bars = load_bars()
    cfgs = grid()
    print(f"simulating {len(cfgs)} configs")
    with Pool(initializer=_init, initargs=(bars,)) as pool:
        res = dict(pool.map(simulate, cfgs, chunksize=4))
    pd.to_pickle(res, SWEEP_PKL)
    print(f"saved {SWEEP_PKL}")


# --------------------------------------------------------------------------- framework metrics
def wilson_half(wr: float, n: int, z: float = 1.96) -> float:
    if n == 0:
        return np.nan
    den = 1 + z * z / n
    return z * np.sqrt(wr * (1 - wr) / n + z * z / (4 * n * n)) / den


def metrics(gross: np.ndarray, c_r: np.ndarray, net: np.ndarray) -> dict:
    n = len(gross)
    wins, losses = gross[gross > 0], gross[gross < 0]
    if n == 0 or len(wins) == 0 or len(losses) == 0:
        return dict(n=n, ok=False)
    wr = len(wins) / (len(wins) + len(losses))
    aw, al = wins.mean(), -losses.mean()
    r = aw / al
    bwr = 1 / (1 + r)
    bm = wr - bwr
    leak = c_r.mean() / (r + 1)
    m = wilson_half(wr, n) if n < 200 else 1.96 * np.sqrt(wr * (1 - wr) / n)
    e_n = wr * (r + 1) - 1
    return dict(
        n=n, ok=True, WR=wr, AW=aw, AL=al, R=r, BWR=bwr, BM=bm, Leak=leak, EF=bm - leak, M=m,
        E_N=e_n, E_N_net=e_n - c_r.mean() / al, c_R=c_r.mean(),
        exp_net_R=net.mean(), WR_net=(net > 0).mean(),
        PF_net=net[net > 0].sum() / -net[net < 0].sum() if (net < 0).any() else np.inf,
    )


def regime_cells(tr: dict, sel: np.ndarray, ti: int) -> list[dict]:
    atr_t = np.digitize(tr["rg_atr"][sel], [1 / 3, 2 / 3])
    trend = tr["rg_er"][sel] >= 0.3
    g, c, nt = tr["gross"][sel, ti], tr["cR"][sel, ti], tr["net"][sel, ti]
    cells = []
    for a, lab in enumerate(["low", "mid", "high"]):
        for tf, tl in [(True, "trend"), (False, "range")]:
            mk = (atr_t == a) & (trend == tf)
            mm = metrics(g[mk], c[mk], nt[mk])
            mm.update(vol=lab, trend=tl)
            cells.append(mm)
    return cells


# --------------------------------------------------------------------------- selection
def window_mask(t_entry: np.ndarray, frm: str | pd.Timestamp, to: str | pd.Timestamp) -> np.ndarray:
    a = int(pd.Timestamp(frm).timestamp())
    b = int(pd.Timestamp(to).timestamp())
    return (t_entry >= a) & (t_entry < b)


def score_all(res: dict, frm, to) -> pd.DataFrame:
    rows = []
    for cfg, tr in res.items():
        if len(tr["t_entry"]) == 0:
            continue
        w = window_mask(tr["t_entry"], frm, to)
        for fmin, fmax, fcost in FILTERS:
            f = w & (tr["atr_pct"] >= fmin) & (tr["atr_pct"] <= fmax) & (tr["cost_pct"] <= fcost)
            if f.sum() < 30:
                continue
            for ti, r in enumerate(TARGETS):
                m = metrics(tr["gross"][f, ti], tr["cR"][f, ti], tr["net"][f, ti])
                if m["ok"]:
                    rows.append(dict(cfg=cfg, sess=cfg[0], filt=(fmin, fmax, fcost), target=r, **m))
    return pd.DataFrame(rows)


def eligible(df: pd.DataFrame, months: float) -> pd.DataFrame:
    return df[(df.EF > df.M) & (df.WR >= WR_MIN) & (df.n >= 8 * months)]


def walk_forward(res: dict) -> list[dict]:
    out = []
    for frm, to in FOLDS:
        months = (pd.Timestamp(frm) - pd.Timestamp(START)).days / 30.4
        is_df = eligible(score_all(res, START, frm), months)
        oos = score_all(res, frm, to)
        fold = dict(oos_from=frm, oos_to=to)
        for sess in SESSIONS:
            cand = is_df[is_df.sess == sess].sort_values("E_N_net", ascending=False)
            if cand.empty:
                fold[sess] = None
                continue
            best = cand.iloc[0]
            o = oos[(oos.cfg == best.cfg) & (oos.filt == best.filt) & (oos.target == best.target)]
            fold[sess] = dict(cfg=best.cfg, filt=best.filt, target=best.target,
                              IS={k: best[k] for k in ("n", "WR", "R", "E_N_net", "EF", "M")},
                              OOS=o.iloc[0][["n", "WR", "R", "E_N_net", "EF", "M"]].to_dict() if len(o) else None)
        out.append(fold)
    return out


def run_select() -> None:
    res = pd.read_pickle(SWEEP_PKL)
    full = score_all(res, START, END)
    review = score_all(res, REVIEW_FROM, END)
    key = ["cfg", "filt", "target"]
    both = full.merge(review, on=key, suffixes=("", "_6m"))
    cand = eligible(both, 38)
    cand = cand[(cand.EF_6m > 0) & (cand.WR_6m >= WR_MIN)]
    cols = ["sess", "cfg", "filt", "target", "n", "WR", "R", "E_N_net", "EF", "M", "exp_net_R",
            "n_6m", "WR_6m", "R_6m", "E_N_net_6m", "EF_6m", "M_6m", "exp_net_R_6m"]
    pd.set_option("display.width", 250)
    pd.set_option("display.max_columns", 30)
    for sess in SESSIONS:
        top = cand[cand.sess == sess].sort_values("E_N_net", ascending=False).head(15)
        print(f"\n=== {sess}: top full-sample sets also positive in last 6 months ===")
        print(top[cols].round(3).to_string(index=False))
    wf = walk_forward(res)
    print("\n=== walk-forward ===")
    for f in wf:
        print(json.dumps(f, default=str))
    pd.to_pickle(dict(full=full, review=review, wf=wf), CACHE / "cycleorb_select.pkl")


def neighbours(cfg: tuple) -> list[tuple]:
    """cfg plus every grid config that differs from it in exactly one input."""
    g = SESSIONS[cfg[0]]
    axes = [g["starts"], g["minutes"], g["entry_ends"], g["exits"], STOP_MODES, BUFFERS]
    out = [cfg]
    for i, values in enumerate(axes):
        for v in values:
            if v != cfg[i + 1]:
                out.append(cfg[:i + 1] + (v,) + cfg[i + 2:])
    return out


def filtered(tr: dict, filt: tuple, frm=None, to=None) -> np.ndarray:
    f = (tr["atr_pct"] >= filt[0]) & (tr["atr_pct"] <= filt[1]) & (tr["cost_pct"] <= filt[2])
    if frm is not None:
        f &= window_mask(tr["t_entry"], frm, to)
    return f


def run_holdout() -> None:
    cfg, filt, target = PRESET
    ti = TARGETS.index(target)
    bars = load_bars(*HOLDOUT, HOLDOUT_PKL)
    with Pool(initializer=_init, initargs=(bars,)) as pool:
        res = dict(pool.map(simulate, neighbours(cfg)))
    tr = res[cfg]
    f = filtered(tr, filt)
    print("=== holdout 2020-09 .. 2023-08, preset by target ===")
    for i, r in enumerate(TARGETS):
        m = metrics(tr["gross"][f, i], tr["cR"][f, i], tr["net"][f, i])
        print(f"T={r:<5} n={m['n']} WR={m['WR']:.3f} R={m['R']:.2f} E_N_net={m['E_N_net']:+.3f} "
              f"EF={m['EF']:+.3f} M={m['M']:.3f} netR={m['exp_net_R']:+.3f}")
    print("=== holdout 6-month blocks (preset) ===")
    for a, b in zip(pd.date_range(HOLDOUT[0], HOLDOUT[1], freq="6MS")[:-1],
                    pd.date_range(HOLDOUT[0], HOLDOUT[1], freq="6MS")[1:]):
        w = filtered(tr, filt, a, b)
        m = metrics(tr["gross"][w, ti], tr["cR"][w, ti], tr["net"][w, ti])
        print(f"{a:%Y-%m} n={m['n']} WR={m['WR']:.2f} E_N_net={m['E_N_net']:+.3f}")
    print("=== holdout one-step neighbours ===")
    for c, t in res.items():
        w = filtered(t, filt)
        m = metrics(t["gross"][w, ti], t["cR"][w, ti], t["net"][w, ti])
        print(c[1:], f"n={m['n']} WR={m['WR']:.2f} E_N_net={m['E_N_net']:+.3f} EF-M={m['EF'] - m['M']:+.3f}")
    pd.to_pickle(res, CACHE / "cycleorb_holdout.pkl")


def mc_paths(pnl_r: np.ndarray, f: float, rng: np.random.Generator, block: int | None,
             iters: int = 5000) -> dict:
    """Framework 7.3: equity paths at risk fraction f; block=None -> shuffle (MC-1)."""
    n = len(pnl_r)
    if block is None:
        idx = np.argsort(rng.random((iters, n)), axis=1)
    else:
        starts = rng.integers(0, n - block + 1, (iters, -(-n // block)))
        idx = (starts[:, :, None] + np.arange(block)).reshape(iters, -1)[:, :n]
    eq = np.cumprod(1 + f * pnl_r[idx], axis=1)
    peak = np.maximum.accumulate(np.maximum(eq, 1.0), axis=1)
    max_dd = (1 - eq / peak).max(axis=1)
    return dict(p95_dd=np.quantile(max_dd, 0.95), med_terminal=np.median(eq[:, -1]),
                p_ruin=(eq.min(axis=1) <= 0.5).mean())


def run_stage3() -> None:
    cfg, filt, target = PRESET
    ti = TARGETS.index(target)
    parts = [pd.read_pickle(CACHE / "cycleorb_holdout.pkl")[cfg], pd.read_pickle(SWEEP_PKL)[cfg]]
    tr = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}  # 2020-09 .. 2026-10
    f = filtered(tr, filt)
    gross, c_r = tr["gross"][f, ti], tr["cR"][f, ti]
    pnl = gross - c_r
    m = metrics(gross, c_r, tr["net"][f, ti])
    years = (END - HOLDOUT[0]).days / 365.25

    p = m["WR"] - m["M"]  # Kelly of the pessimistic edge (framework 6.5)
    kelly_bin = (m["R"] * p - (1 - p)) / m["R"]
    kelly_cont = pnl.mean() / pnl.var()
    print(f"OOS n={m['n']} WR={m['WR']:.3f} R={m['R']:.2f} mean pnl_R={pnl.mean():+.3f} sd={pnl.std():.3f}")
    print(f"Kelly binary (WR-M)={kelly_bin:.4f}  continuous={kelly_cont:.4f}  "
          f"quarter..half binary = {kelly_bin / 4:.4f}..{kelly_bin / 2:.4f}")

    stressed = gross * 1.0
    wins = stressed > 0
    stressed[wins] *= 0.9  # R degraded 10%
    flip = np.flatnonzero(wins)
    rng = np.random.default_rng(7)
    n_flip = int(round(m["M"] * len(stressed)))  # WR shrunk by M
    stressed[rng.choice(flip, n_flip, replace=False)] = -m["AL"]
    stressed -= 1.5 * c_r  # costs +50%

    losses = (pnl < 0).astype(int)
    streak = max(len(s) for s in "".join(map(str, losses)).split("0"))
    expected = np.log(len(pnl)) / np.log(1 / (1 - m["WR"]))
    print(f"worst losing streak={streak}  expected~{expected:.1f}  DEPENDENCE flag at >{1.5 * expected:.1f}")

    for frac in (0.005, 0.0075, 0.01, 0.015, 0.02, 0.03):
        out = []
        for name, vec, block in (("MC1", pnl, None), ("MC2", pnl, 20), ("MC3", stressed, 20)):
            r = mc_paths(vec, frac, rng, block)
            g = r["med_terminal"] ** (1 / years) - 1
            out.append(f"{name} P95DD={r['p95_dd']:.3f} medG/yr={g:+.3f} ruin={r['p_ruin']:.4f}")
        print(f"f={frac:.3f} | " + " | ".join(out))


if __name__ == "__main__":
    {"sweep": run_sweep, "select": run_select, "holdout": run_holdout,
     "stage3": run_stage3}[sys.argv[1]]()
