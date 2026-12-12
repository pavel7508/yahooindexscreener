"""Watchlist-only 21-session returns, shared on disk across browser sessions."""
from functools import lru_cache
from hashlib import sha256
import json
import math
from pathlib import Path
from threading import RLock
from uuid import uuid4

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parents[1] / "data" / "monthly"
_lock = RLock()


@lru_cache(maxsize=32)
def _schedule(day):
    import pandas_market_calendars as mcal
    end = pd.Timestamp(day)
    return mcal.get_calendar("NYSE").schedule(
        start_date=end - pd.Timedelta(days=100), end_date=end
    )


def completed_session(now=None):
    """Use actual UTC closes, including holidays, early closes and DST."""
    stamp = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    if stamp.tzinfo is None:
        raise ValueError("An explicit timezone is required")
    schedule = _schedule(str(stamp.tz_convert("America/New_York").date()))
    finished = schedule.loc[schedule["market_close"] <= stamp]
    return str(finished.index[-1].date())


def calculate_monthly(history, symbol, session):
    result = {"1M %": None, "Datum 1M": None, "Stav 1M": "Chybí data"}
    if history is None or history.empty:
        return result
    frame = history
    if isinstance(frame.columns, pd.MultiIndex):
        if symbol not in frame.columns.get_level_values(0):
            return result
        frame = frame[symbol]
    if "Close" not in frame:
        return result
    close = pd.to_numeric(frame["Close"], errors="coerce").copy()
    index = pd.DatetimeIndex(close.index)
    if index.tz is not None:
        index = index.tz_convert("America/New_York").tz_localize(None)
    close.index = index.normalize()
    close = close.sort_index()
    close = close[~close.index.duplicated(keep="last")]
    close = close.loc[close.index <= pd.Timestamp(session)].dropna()
    if close.empty:
        return result
    result["Datum 1M"] = str(close.index[-1].date())
    if result["Datum 1M"] != session:
        result["Stav 1M"] = "Starší data"
        return result
    # Reindex to sessions rather than silently spanning missing trading candles.
    sessions = _schedule(session).index[-22:]
    values = close.reindex(sessions)
    if len(values) != 22 or not values.map(lambda x: pd.notna(x) and math.isfinite(x) and x > 0).all():
        result["Stav 1M"] = "Krátká nebo neúplná historie"
        return result
    result.update({"1M %": float((values.iloc[-1] / values.iloc[0] - 1) * 100),
                   "Stav 1M": "OK"})
    return result


def load_monthly(symbol, session, downloader=None, cache_dir=CACHE_DIR, now=None):
    """Successful/short-history results survive restarts until the next session.

    Temporary failures retry after five minutes instead of freezing a failed
    download for a whole trading day. No background scheduler is required.
    """
    stamp = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    path = Path(cache_dir) / (sha256(symbol.encode("utf-8")).hexdigest() + ".json")
    with _lock:
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if cached.get("version") == 1 and cached.get("session") == session:
                result = cached["result"]
                age = stamp.timestamp() - cached["fetched_at"]
                if result["Datum 1M"] == session or 0 <= age < 300:
                    return result
        except (OSError, ValueError, KeyError, TypeError):
            pass
        try:
            if downloader is None:
                import yfinance as yf
                downloader = yf.download
            history = downloader(symbol, period="3mo", interval="1d", group_by="ticker",
                                 auto_adjust=False, threads=False, progress=False, timeout=15)
            result = calculate_monthly(history, symbol, session)
        except Exception:
            result = {"1M %": None, "Datum 1M": None, "Stav 1M": "Data nedostupná"}
        payload = {"version": 1, "session": session, "fetched_at": stamp.timestamp(), "result": result}
        temporary = path.with_suffix(f".{uuid4().hex}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
            temporary.replace(path)
        except OSError:
            # Prices remain usable even when the filesystem is unavailable.
            result = {**result, "Stav 1M": result["Stav 1M"] + " · cache nelze uložit"}
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
        return result
