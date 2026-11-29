from app.db.session import get_engine
from sqlalchemy import text
e = get_engine()
with e.connect() as c:
    for tf in ("H1", "D1", "M1"):
        row = c.execute(text("SELECT count(*), min(ts), max(ts) FROM bars WHERE symbol=:s AND timeframe=:tf"), {"s": "USDCAD", "tf": tf}).fetchone()
        print(tf, row)
