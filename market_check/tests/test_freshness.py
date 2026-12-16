import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
import json
import pandas as pd
from backend.service import check_freshness, load_snapshot, update_snapshot
import market_watchlist_ui as ui

class FreshnessTests(unittest.TestCase):
    def row(self, date="2026-12-14", price=100):
        return {"Ticker":"TEST","Datum dat":date,"Poslední cena":price,"1D %":1.,"3D %":2.,"5D %":3.,"Stav":"OK"}

    def setUp(self):
        ui.quote_data.clear()
        ui._last_quotes.clear()

    def tearDown(self):
        ui.quote_data.clear()
        ui._last_quotes.clear()

    def test_stale_price_preserved_and_calendar_failure_not_ok(self):
        row=check_freshness(self.row(),"2026-12-15")
        self.assertEqual(row["Poslední cena"],100)
        self.assertIn("2026-12-15",row["Stav"])
        self.assertNotEqual(row["Stav"],"OK")
        with patch("backend.service.expected_session",side_effect=RuntimeError()):
            self.assertNotEqual(check_freshness(self.row())["Stav"],"OK")

    def test_disk_snapshot_rechecked_at_display(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/"snapshot.json"
            path.write_text(json.dumps({"rows":[self.row()],"updated_at":"2026-12-14T22:00:00+00:00"}))
            with patch("backend.service.CACHE",path),patch("backend.service.expected_session",return_value="2026-12-15"):
                frame,_=load_snapshot()
                self.assertNotEqual(frame.iloc[0]["Stav"],"OK")
                self.assertEqual(frame.iloc[0]["Poslední cena"],100)

    def test_failed_attempt_short_cache_and_recovery(self):
        failure={**self.row(),"Poslední cena":None,"Stav":"Chybí data"}
        with patch.object(ui,"expected_session",return_value="2026-12-15"),patch.object(ui,"download_quote",side_effect=[failure,self.row("2026-12-15")]) as fetch:
            self.assertIsNone(ui.quote_data("TEST")["Poslední cena"])
            self.assertIsNone(ui.quote_data("TEST")["Poslední cena"])
            self.assertEqual(fetch.call_count,1)
            # Expire only the short cache: no failed value may remain in the long cache.
            ui._quote_attempt.clear()
            self.assertEqual(ui.quote_data("TEST")["Stav"],"OK")
            self.assertEqual(fetch.call_count,2)

    def test_good_cached_quote_rolls_over_and_failure_keeps_price(self):
        with patch.object(ui,"expected_session",return_value="2026-12-14"),patch.object(ui,"download_quote",return_value=self.row()):
            self.assertEqual(ui.quote_data("TEST")["Stav"],"OK")
        failure={**self.row(),"Poslední cena":None,"Stav":"Chybí data"}
        with patch.object(ui,"expected_session",return_value="2026-12-15"),patch.object(ui,"download_quote",return_value=failure) as fetch:
            row=ui.quote_data("TEST")
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(row["Poslední cena"],100)
            self.assertNotEqual(row["Stav"],"OK")

    def test_stale_answer_retried_and_never_replaces_newer_price(self):
        with patch.object(ui,"expected_session",return_value="2026-12-15"),patch.object(ui,"download_quote",return_value=self.row("2026-12-15",110)):
            ui.quote_data("TEST")
        ui.quote_data.clear()
        with patch.object(ui,"expected_session",return_value="2026-12-15"),patch.object(ui,"download_quote",return_value=self.row()) as fetch:
            row=ui.quote_data("TEST")
            self.assertEqual(row["Poslední cena"],110)
            self.assertNotEqual(row["Stav"],"OK")
            ui._quote_attempt.clear()
            ui.quote_data("TEST")
            self.assertEqual(fetch.call_count,2)

    def test_snapshot_refresh_does_not_downgrade_or_lose_valid_prices(self):
        history = pd.DataFrame({"Close":[100.,101.,102.,103.,104.,105.]},
                               index=pd.bdate_range(end="2026-12-14",periods=6))
        for previous in (self.row("2026-12-15",110),self.row(None,None)):
            with self.subTest(previous=previous),TemporaryDirectory() as directory:
                path=Path(directory)/"snapshot.json"
                prior={**previous,"Skupina":"Test"}
                path.write_text(json.dumps({"rows":[prior],"updated_at":"2026-12-14T22:00:00+00:00"}))
                with patch("backend.service.CACHE",path),patch("backend.service.expected_session",return_value="2026-12-15"),patch("yfinance.download",return_value=history):
                    frame,_=update_snapshot({"Test":["TEST"]})
                expected=110 if previous["Poslední cena"] is not None else 105
                self.assertEqual(frame.iloc[0]["Poslední cena"],expected)
                self.assertNotEqual(frame.iloc[0]["Stav"],"OK")
