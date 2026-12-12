from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import pandas as pd

from backend.monthly import _schedule, calculate_monthly, completed_session, load_monthly
from backend.watchlists import equal_weight_summary


class MonthlyTests(unittest.TestCase):
    def history(self, session="2026-12-10"):
        index = _schedule(session).index[-22:]
        return pd.DataFrame({"Close": [100.0] * 21 + [110.0]}, index=index)

    def test_calendar_close_weekend_holiday_early_close_and_dst(self):
        cases = {
            "2026-12-10T20:59:59Z": "2026-12-09",
            "2026-12-10T21:00:00Z": "2026-12-10",
            "2026-12-12T12:00:00Z": "2026-12-11",
            "2026-11-26T23:00:00Z": "2026-11-25",
            "2026-11-27T17:59:59Z": "2026-11-25",
            "2026-11-27T18:00:00Z": "2026-11-27",
            "2026-07-07T20:00:00Z": "2026-07-07",
        }
        for now, expected in cases.items():
            with self.subTest(now=now):
                self.assertEqual(completed_session(now), expected)

    def test_21_sessions_and_unfinished_candle(self):
        history = self.history()
        history.loc[pd.Timestamp("2026-12-11"), "Close"] = 999
        row = calculate_monthly(history, "TEST", "2026-12-10")
        self.assertAlmostEqual(row["1M %"], 10.0)
        self.assertEqual(row["Datum 1M"], "2026-12-10")
        self.assertEqual(row["Stav 1M"], "OK")

    def test_multiindex_timezone_and_duplicates(self):
        history = self.history()
        history.index = history.index.tz_localize("America/New_York")
        history = pd.concat([history.iloc[:1], history])
        history.columns = pd.MultiIndex.from_tuples([("TEST", "Close")])
        self.assertAlmostEqual(calculate_monthly(history, "TEST", "2026-12-10")["1M %"], 10)

    def test_short_gapped_invalid_and_stale_history(self):
        history = self.history()
        for sample in (history.iloc[1:], history.drop(history.index[5])):
            self.assertIsNone(calculate_monthly(sample, "TEST", "2026-12-10")["1M %"])
        for value in (0, float("inf"), None, -100):
            sample = history.copy()
            sample.iloc[0, 0] = value
            self.assertIsNone(calculate_monthly(sample, "TEST", "2026-12-10")["1M %"])
        row = calculate_monthly(history.iloc[:-1], "TEST", "2026-12-10")
        self.assertIsNone(row["1M %"])
        self.assertEqual(row["Stav 1M"], "Starší data")
        self.assertIsNone(calculate_monthly(pd.DataFrame(), "TEST", "2026-12-10")["1M %"])

    def test_persistent_shared_cache_and_next_session(self):
        with TemporaryDirectory() as directory:
            fetch = Mock(return_value=self.history())
            args = dict(downloader=fetch, cache_dir=directory, now="2026-12-10T22:00:00Z")
            first = load_monthly("TEST", "2026-12-10", **args)
            with ThreadPoolExecutor(max_workers=3) as pool:
                repeated = list(pool.map(lambda _: load_monthly("TEST", "2026-12-10", **args), range(3)))
            self.assertTrue(all(row == first for row in repeated))
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(fetch.call_args.kwargs["period"], "3mo")
            fetch.return_value = self.history("2026-12-11")
            load_monthly("TEST", "2026-12-11", **args)
            self.assertEqual(fetch.call_count, 2)
            load_monthly("OTHER", "2026-12-11", **args)
            self.assertEqual(fetch.call_count, 3)

    def test_failures_retry_and_corrupt_cache(self):
        with TemporaryDirectory() as directory:
            fetch = Mock(side_effect=TimeoutError())
            args = dict(downloader=fetch, cache_dir=directory)
            first = load_monthly("TEST", "2026-12-10", now="2026-12-10T22:00:00Z", **args)
            self.assertIsNone(first["1M %"])
            load_monthly("TEST", "2026-12-10", now="2026-12-10T22:04:59Z", **args)
            self.assertEqual(fetch.call_count, 1)
            fetch.side_effect = None
            fetch.return_value = self.history()
            result = load_monthly("TEST", "2026-12-10", now="2026-12-10T22:05:00Z", **args)
            self.assertEqual(result["Stav 1M"], "OK")
            self.assertEqual(fetch.call_count, 2)
            next(Path(directory).glob("*.json")).write_text("invalid json")
            load_monthly("TEST", "2026-12-10", now="2026-12-10T22:06:00Z", **args)
            self.assertEqual(fetch.call_count, 3)

    def test_monthly_equal_weight_excludes_missing_includes_zero(self):
        frame = pd.DataFrame({"1M %": [10, -4, 0, None, float("inf")]})
        self.assertEqual(equal_weight_summary(frame)[21], {"value": 2.0, "count": 3, "total": 5})

    def test_streamlit_cache_shared_and_keyed_by_completed_session(self):
        from market_watchlist_ui import monthly_data
        monthly_data.clear()
        try:
            with patch("market_watchlist_ui.load_monthly", return_value={"1M %": 10}) as fetch:
                monthly_data("TEST", "2026-12-10")
                monthly_data("TEST", "2026-12-10")
                self.assertEqual(fetch.call_count, 1)
                monthly_data("TEST", "2026-12-11")
                self.assertEqual(fetch.call_count, 2)
        finally:
            monthly_data.clear()
