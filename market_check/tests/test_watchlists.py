import unittest
import pandas as pd
from backend.watchlists import (normalize_state, active_watchlist, create_watchlist,
                                rename_watchlist, delete_watchlist, equal_weight_summary)


class WatchlistsTests(unittest.TestCase):
    def test_migration_preserves_tickers_and_deduplicates(self):
        state = normalize_state(["AAPL", "BRK.B", "AAPL", "<bad>"])
        self.assertEqual(active_watchlist(state)["tickers"], ["AAPL", "BRK.B"])
        self.assertEqual(active_watchlist(state)["name"], "Můj watchlist")
        self.assertEqual(normalize_state(state), state)

    def test_create_rename_delete_and_last_list(self):
        original = normalize_state(["AAPL"])
        created = create_watchlist(original, " Growth ")
        key = created["active_id"]
        self.assertEqual(active_watchlist(original)["tickers"], ["AAPL"])
        self.assertEqual(active_watchlist(created)["tickers"], [])
        renamed = rename_watchlist(created, "Tech")
        self.assertEqual(renamed["active_id"], key)
        self.assertEqual(active_watchlist(renamed)["name"], "Tech")
        deleted = delete_watchlist(renamed)
        self.assertEqual(active_watchlist(deleted)["tickers"], ["AAPL"])
        empty = delete_watchlist(deleted)
        self.assertEqual(empty["watchlists"], [])
        self.assertIsNone(empty["active_id"])
        self.assertEqual(normalize_state(empty), empty)
        self.assertEqual(active_watchlist(create_watchlist(empty, "New"))["name"], "New")

    def test_name_validation(self):
        state = normalize_state([])
        for name in ("", "  ", "x"*61, "MŮJ WATCHLIST"):
            with self.assertRaises(ValueError):
                create_watchlist(state, name)
        self.assertEqual(active_watchlist(rename_watchlist(state, "Můj watchlist"))["name"], "Můj watchlist")

    def test_restore_active_id_and_invalid_payload(self):
        state = create_watchlist(normalize_state(["AAPL"]), "Second")
        self.assertEqual(normalize_state(state)["active_id"], state["active_id"])
        state["active_id"] = "missing"
        self.assertEqual(normalize_state(state)["active_id"], "main")
        self.assertEqual(normalize_state(None)["version"], 2)

    def test_equal_weight_independent_period_counts(self):
        frame = pd.DataFrame({"1D %": [4, -1, 3], "3D %": [None, 0, 6], "5D %": [float("inf"), None, None]})
        result = equal_weight_summary(frame)
        self.assertEqual(result[1], {"value": 2.0, "count": 3, "total": 3})
        self.assertEqual(result[3], {"value": 3.0, "count": 2, "total": 3})
        self.assertEqual(result[5], {"value": None, "count": 0, "total": 3})
        self.assertIsNone(equal_weight_summary(pd.DataFrame())[1]["value"])

    def test_price_cache_is_shared_across_watchlists(self):
        from market_watchlist_ui import quote_data
        from unittest.mock import patch
        state = create_watchlist(normalize_state(["AAPL"]), "Second")
        active_watchlist(state)["tickers"] = ["AAPL"]
        quote_data.clear()
        try:
            with patch("market_watchlist_ui.download_quote", return_value={"Ticker": "AAPL"}) as fetch:
                for watchlist in state["watchlists"]:
                    for ticker in watchlist["tickers"]:
                        quote_data(ticker)
                self.assertEqual(fetch.call_count, 1)
        finally:
            quote_data.clear()
