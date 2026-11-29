"""Score EURUSD Profit Extractor Tester reports (PE1–PE3) per basket event.

Basket = all legs from first open until the book is flat again (framework §1.3).
mean_R is in 4%-of-balance units (PE1/PE3 full basket risk; PE2 trades are 1/3 of it),
so it is directly comparable with the offline sweep's weighted R.

Usage: py -3.12 research/assets/EURUSD/_score_extractor_reports.py
"""

from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(r"C:\Users\emili\AppData\Roaming\MetaQuotes\Terminal\D0E8209F77C8CF37AD8BF550E51FF075")
RUNS = {"PE1": 26103001, "PE2": 26103002, "PE3": 26103003}
BASKET_RISK = 0.04
OOS_START = pd.Timestamp("2026-01-01")
OUT = Path(__file__).with_name("extractor_tester_score.json")


class _Rows(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._row is not None and self._cell is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def _num(s: str) -> float:
    s = s.replace("\xa0", "").replace(" ", "")
    m = re.match(r"^-?[\d.]+", s)
    return float(m.group(0)) if m else float("nan")


def read_report(path: Path) -> tuple[pd.DataFrame, dict]:
    raw = path.read_bytes()
    txt = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("utf-8", "replace")
    p = _Rows()
    p.feed(txt)

    summary = {}
    for row in p.rows:
        for i, cell in enumerate(row[:-1]):
            if cell in ("Total Net Profit:", "Profit Factor:", "Balance Drawdown Maximal:",
                        "Equity Drawdown Maximal:", "Total Trades:"):
                summary[cell.rstrip(":")] = row[i + 1]

    start = next(i for i, r in enumerate(p.rows) if r[:2] == ["Time", "Deal"])
    deals = [r for r in p.rows[start + 1:] if len(r) >= 12 and re.match(r"^\d{4}\.\d{2}\.\d{2}", r[0])]
    df = pd.DataFrame([r[:13] for r in deals], columns=[
        "time", "deal", "symbol", "type", "direction", "volume", "price", "order",
        "commission", "swap", "profit", "balance", "comment"][: len(deals[0][:13])])
    df["time"] = pd.to_datetime(df["time"], format="%Y.%m.%d %H:%M:%S")
    for c in ("commission", "swap", "profit", "balance"):
        df[c] = df[c].map(_num)
    return df, summary


def baskets(df: pd.DataFrame) -> pd.DataFrame:
    out, open_n, cur, bal = [], 0, None, float(df["balance"].iloc[0])
    for r in df.itertuples():
        if r.type == "balance":
            bal = r.balance
            continue
        cash = r.commission + r.swap + r.profit
        if r.direction == "in":
            if open_n == 0:
                cur = {"open": r.time, "bal_open": bal, "pnl": 0.0, "legs": 0, "side": r.type}
            open_n += 1
            cur["legs"] += 1
            cur["pnl"] += cash
        elif r.direction in ("out", "out_by", "in/out"):
            open_n -= 1
            cur["pnl"] += cash
            bal = r.balance
            if open_n == 0:
                cur["close"] = r.time
                out.append(cur)
    b = pd.DataFrame(out)
    b["R"] = b["pnl"] / (BASKET_RISK * b["bal_open"])
    return b


def stats(r: np.ndarray) -> dict:
    n = len(r)
    if n == 0:
        return {"n": 0}
    var = float(r.var())
    return {
        "n": n,
        "WR": round(float((r > 0).mean()), 3),
        "mean_R": round(float(r.mean()), 4),
        "sum_R": round(float(r.sum()), 2),
        "kelly_f": round(float(r.mean()) / var, 4) if var > 0 else None,
    }


def balance_path(df: pd.DataFrame) -> pd.Series:
    s = df.loc[df["type"] != "balance"].set_index("time")["balance"]
    return s[~s.index.duplicated(keep="last")]


def main() -> int:
    result, monthly = {}, {}
    for name, magic in RUNS.items():
        df, summary = read_report(DATA / f"extractor_{name}_EURUSD_M15.htm")
        b = baskets(df)
        is_m = b["open"] < OOS_START
        path = balance_path(df)
        peak = path.cummax()
        me = path.resample("ME").last().ffill()
        mret = me.pct_change().fillna(me.iloc[0] / 5000.0 - 1)
        monthly[name] = mret
        result[name] = {
            "magic": magic,
            "final_balance": round(float(path.iloc[-1]), 2),
            "report_summary": summary,
            "closed_MaxDD": round(float((1 - path / peak).max()), 4),
            "baskets": len(b),
            "baskets_per_month": round(len(b) / 21.2, 1),
            "avg_legs": round(float(b["legs"].mean()), 2),
            "full": stats(b["R"].to_numpy()),
            "2025": stats(b.loc[is_m, "R"].to_numpy()),
            "2026": stats(b.loc[~is_m, "R"].to_numpy()),
            "tuesday": stats(b.loc[b["open"].dt.dayofweek == 1, "R"].to_numpy()),
            "mean_month": round(float(mret.mean()), 4),
            "worst_month": round(float(mret.min()), 4),
            "pct_pos_months": round(float((mret > 0).mean()), 3),
            "monthly_return": {k.strftime("%Y-%m"): round(float(v), 4) for k, v in mret.items()},
        }

    combo = (monthly["PE1"].add(monthly["PE2"], fill_value=0.0))
    eq = (1 + combo).cumprod()
    result["PE1+PE2 (approx, summed monthly returns)"] = {
        "mean_month": round(float(combo.mean()), 4),
        "worst_month": round(float(combo.min()), 4),
        "final_multiple": round(float(eq.iloc[-1]), 3),
        "monthly_MaxDD": round(float((1 - eq / eq.cummax()).max()), 4),
    }
    OUT.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(json.dumps({k: {kk: v[kk] for kk in v if kk not in ("monthly_return", "report_summary")}
                      for k, v in result.items()}, indent=1, default=str))
    for k in RUNS:
        print(k, result[k]["report_summary"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
