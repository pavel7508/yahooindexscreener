import unittest
from unittest.mock import patch
import pandas as pd
from backend.scanner import closed_quote, screen
from backend.monthly import _schedule

class ScannerTests(unittest.TestCase):
    def test_completed_periods_ignore_live_candle_and_missing_session(self):
        dates = _schedule("2026-12-11").index[-23:]
        history = pd.DataFrame({"Close": [100.] * 21 + [110., 999.]}, index=dates)
        row = closed_quote(history, "TEST", "2026-12-10")
        self.assertAlmostEqual(row["1D %"], 10.)
        self.assertAlmostEqual(row["1M %"], 10.)
        self.assertEqual(row["Poslední cena"], 110.)
        missing = history.drop(dates[-3])
        self.assertIsNone(closed_quote(missing, "TEST", "2026-12-10")["1D %"])
        self.assertIsNone(closed_quote(history.iloc[:-2], "TEST", "2026-12-10")["1D %"])

    def test_positive_benchmark_boundary_sorting_optional_3d_and_skipped(self):
        benchmark = {"1D %": 2., "Datum dat": "2026-12-10"}
        rows = [{"Ticker": ticker, "1D %": value, "3D %": three, "Datum dat": day}
                for ticker, value, three, day in [("A",7.,1.,"2026-12-10"),
                ("B",9.,-1.,"2026-12-10"),("C",-1.,2.,"2026-12-10"),
                ("D",10.,1.,"2026-12-09"),("E",None,1.,"2026-12-10")]]
        result, skipped = screen(rows, benchmark, 5.)
        self.assertEqual([r["Ticker"] for r in result], ["B","A"])
        self.assertEqual(skipped, 2)
        self.assertEqual([r["Ticker"] for r in screen(rows,benchmark,5.,True)[0]], ["A"])
        with self.assertRaises(ValueError):
            screen([], {"1D %":None}, 5.)

    def test_all_supported_etfs_deduplication_counts_and_no_monthly_request(self):
        import scanner_ui as ui
        instruments = [{"ticker":"AAPL","provider_symbol":"AAPL"}]
        def quote(symbol, session):
            return {"Ticker":symbol,"1D %":1. if symbol=="^NDX" else 7.,
                    "3D %":1.,"5D %":2.,"1M %":8.,"Datum dat":session}
        with patch.object(ui,"completed_session",return_value="2026-12-10"), \
             patch.object(ui,"holdings_data",return_value={"rows":[{"Ticker":"AAPL","Název":"Apple"}]}) as holdings, \
             patch.object(ui,"quote_data",side_effect=quote) as prices, \
             patch.object(ui,"catalog_data",return_value=(instruments,None,None)):
            result = ui.run_scan(5.,False)
            self.assertEqual(holdings.call_count, result["total_etfs"])
            self.assertGreaterEqual(holdings.call_count, 23)
            self.assertEqual(result["unique"],1)
            self.assertEqual(prices.call_count,2)
            self.assertEqual(result["rows"][0]["1M %"],8.)

    def test_scanner_and_monthly_share_one_history_download(self):
        import market_watchlist_ui as ui
        from backend.monthly import calculate_monthly
        history = pd.DataFrame({"Close":[100.] * 21 + [110.]}, index=_schedule("2026-12-10").index[-22:])
        ui.quote_data.clear()
        ui.scanner_history.clear()
        ui.monthly_data.clear()
        def monthly(symbol, session, downloader):
            return calculate_monthly(downloader(symbol), symbol, session)
        try:
            with patch("yfinance.download",return_value=history) as download, patch.object(ui,"load_monthly",side_effect=monthly):
                quote = ui.quote_data("TEST","2026-12-10")
                month = ui.monthly_data("TEST","2026-12-10")
                self.assertEqual(download.call_count,1)
                self.assertEqual(quote["1M %"],month["1M %"])
                ui.quote_data("TEST","2026-12-10")
                self.assertEqual(download.call_count,1)
        finally:
            ui.quote_data.clear()
            ui.scanner_history.clear()
            ui.monthly_data.clear()
