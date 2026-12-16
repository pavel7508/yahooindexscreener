"""Relative strength calculations on strictly aligned completed sessions."""
import math
import pandas as pd
from backend.monthly import _schedule, calculate_monthly


def closed_quote(history, symbol, session):
    row = {"Ticker": symbol, "Datum dat": session, "Poslední cena": None,
           "1D %": None, "3D %": None, "5D %": None, "1M %": None, "Stav": "Chybí data"}
    if history is None or history.empty:
        return row
    frame = history
    if isinstance(frame.columns, pd.MultiIndex):
        if symbol not in frame.columns.get_level_values(0):
            return row
        frame = frame[symbol]
    if "Close" not in frame:
        return row
    close = pd.to_numeric(frame["Close"], errors="coerce").copy()
    index = pd.DatetimeIndex(close.index)
    if index.tz is not None:
        index = index.tz_convert("America/New_York").tz_localize(None)
    close.index = index.normalize()
    close = close.sort_index()
    close = close[~close.index.duplicated(keep="last")]
    sessions = _schedule(session).index
    values = close.reindex(sessions)
    valid = lambda x: pd.notna(x) and math.isfinite(x) and x > 0
    if not valid(values.iloc[-1]):
        return row
    row["Poslední cena"] = float(values.iloc[-1])
    for days in (1, 3, 5):
        window = values.iloc[-days-1:]
        if len(window) == days + 1 and window.map(valid).all():
            row[f"{days}D %"] = float((window.iloc[-1] / window.iloc[0] - 1) * 100)
    row["1M %"] = calculate_monthly(history, symbol, session)["1M %"]
    row["Stav"] = "OK" if row["1D %"] is not None else "Neúplná historie"
    return row


def screen(rows, benchmark, threshold, positive_3d=False):
    if benchmark.get("1D %") is None or not math.isfinite(benchmark["1D %"]):
        raise ValueError("NASDAQ nemá dostupná data pro požadovanou dokončenou seanci.")
    candidates, skipped = [], 0
    for row in rows:
        value = row.get("1D %")
        three = row.get("3D %")
        if (row.get("Datum dat") != benchmark["Datum dat"] or value is None
                or not math.isfinite(value) or (positive_3d and (three is None or not math.isfinite(three)))):
            skipped += 1
            continue
        strength = value - benchmark["1D %"]
        if value > 0 and strength >= threshold and (not positive_3d or three > 0):
            candidates.append({**row, "RS (p. b.)": strength})
    return sorted(candidates, key=lambda row: (-row["RS (p. b.)"], row["Ticker"])), skipped
