"""Checks for the backfill window, the Supabase cursor and the retry rows."""

import os
import unittest
from datetime import date, timedelta
from types import SimpleNamespace
from unittest import mock

import httpx

import clean_gdelt


def args(**values):
    base = dict(mode="live", lookback_days=2, start_date=date(2025, 10, 1),
                end_date=None, chunk_days=10, database_cursor=None)
    base.update(values)
    return SimpleNamespace(**base)


class WindowTests(unittest.TestCase):

    def test_live_window_ends_tomorrow(self):
        start, end = clean_gdelt.query_window(args())
        self.assertEqual(end - start, timedelta(days=2))
        self.assertGreater(end, date.today())

    def test_backfill_starts_at_start_date(self):
        start, end = clean_gdelt.query_window(args(mode="backfill"))
        self.assertEqual((start, end), (date(2025, 10, 1), date(2025, 10, 11)))

    def test_backfill_continues_from_the_cursor(self):
        start, end = clean_gdelt.query_window(
            args(mode="backfill", database_cursor=date(2026, 1, 5)))
        self.assertEqual((start, end), (date(2026, 1, 5), date(2026, 1, 15)))

    def test_backfill_never_goes_past_tomorrow_or_end_date(self):
        _, end = clean_gdelt.query_window(
            args(mode="backfill", database_cursor=date.today()))
        self.assertEqual(end, date.today() + timedelta(days=1))
        _, end = clean_gdelt.query_window(
            args(mode="backfill", end_date=date(2025, 10, 4)))
        self.assertEqual(end, date(2025, 10, 4))


class SupabaseTests(unittest.TestCase):

    def make(self, handler):
        env = {"SUPABASE_URL": "https://example.supabase.co",
               "SUPABASE_KEY": "sb_secret_test"}
        with mock.patch.dict(os.environ, env):
            client = httpx.Client(transport=httpx.MockTransport(handler))
            return clean_gdelt.Supabase(client)

    def test_backfill_cursor_is_newest_backfill_day_minus_one(self):
        seen = {}

        def handler(request):
            seen["params"] = dict(request.url.params)
            return httpx.Response(200, json=[{"event_date": "2025-11-20"}])

        cursor = self.make(handler).backfill_cursor(date(2025, 10, 1))
        self.assertEqual(cursor, date(2025, 11, 19))
        self.assertEqual(seen["params"]["payload->>run_mode"], "eq.backfill")
        self.assertEqual(seen["params"]["review_status"], "in.(kept,discarded)")

    def test_backfill_cursor_none_when_nothing_done(self):
        database = self.make(lambda request: httpx.Response(200, json=[]))
        self.assertIsNone(database.backfill_cursor(date(2025, 10, 1)))

    def test_retry_rows_are_rebuilt_from_saved_payload(self):
        seen = {}

        def handler(request):
            seen["params"] = dict(request.url.params)
            return httpx.Response(200, json=[{
                "event_id": 42,
                "article_url": "https://news.example/a",
                "payload": {
                    "event_date": "2026-12-01",
                    "gdelt_location": "Bannu, Punjab, Pakistan",
                    "gdelt_latitude": 31.28,
                    "district": "stale value that must not come back",
                },
            }])

        rows = self.make(handler).retry_rows(["review_location"], 10)
        self.assertEqual(rows[0]["event_id"], "42")
        self.assertEqual(rows[0]["gdelt_location"], "Bannu, Punjab, Pakistan")
        self.assertNotIn("district", rows[0])
        self.assertEqual(seen["params"]["retry_after"], "lt.now")

    def test_retry_can_ignore_the_wait(self):
        seen = {}

        def handler(request):
            seen["params"] = dict(request.url.params)
            return httpx.Response(200, json=[])

        self.make(handler).retry_rows(["review_location"], 10, ignore_wait=True)
        self.assertNotIn("retry_after", seen["params"])


if __name__ == "__main__":
    unittest.main()
