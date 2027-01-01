"""Reusing saved results, counting model errors and capping retries."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx

import clean_gdelt
import test_pipeline
from test_pipeline import FakeChain, event

URL = "https://news.example/attack"
GROUP = clean_gdelt.article_group_id(URL)


def record(status, retry_after=None, **payload):
    return {"review_status": status, "retry_after": retry_after,
            "payload": {"duplicate_group_id": GROUP, **payload}}


class ReuseTests(unittest.TestCase):

    def check(self, records, **kwargs):
        return clean_gdelt.reuse_saved_results(
            [event(9, URL)], {GROUP: records}, "live", **kwargs)

    def test_finished_article_is_copied_but_keeps_its_own_event_fields(self):
        rows, copies = self.check([record(
            "kept", district="Bannu", latitude=32.9, event_id="1",
            gdelt_location="old event location")])
        self.assertEqual(rows, [])
        self.assertEqual(copies[0]["event_id"], "9")
        self.assertEqual(copies[0]["latitude"], 32.9)
        self.assertEqual(copies[0]["payload"]["district"], "Bannu")
        self.assertEqual(copies[0]["payload"]["event_id"], "9")
        self.assertEqual(copies[0]["payload"]["gdelt_location"],
                         "Islamabad, Islamabad, Pakistan")

    def test_waiting_article_is_not_fetched_again(self):
        later = "2999-01-01T00:00:00+00:00"
        rows, copies = self.check([record("inaccessible", later, attempts=2)])
        self.assertEqual(rows, [])
        self.assertEqual(copies[0]["retry_after"], later)

    def test_due_article_is_retried_and_remembers_attempts(self):
        due = "2000-01-01T00:00:00+00:00"
        rows, copies = self.check([record("inaccessible", due, attempts=3)])
        self.assertEqual(copies, [])
        self.assertEqual(rows[0]["attempts"], 3)

    def test_ignore_wait_retries_a_waiting_article(self):
        rows, _ = self.check(
            [record("review_location", clean_gdelt.NEVER_RETRY)],
            ignore_wait=True)
        self.assertEqual(len(rows), 1)


class FailingChain(FakeChain):

    def classify(self, article):
        FakeChain.calls += 1
        raise RuntimeError("quota")


class MainTests(unittest.TestCase):

    run_main = test_pipeline.PipelineTests.run_main

    def test_one_failed_article_with_many_rows_does_not_stop_the_run(self):
        events = [event(i, URL) for i in range(1, 11)]
        events.append(event(11, "https://news.example/unknown"))
        with mock.patch("test_pipeline.FakeChain", FailingChain):
            _, _, review = self.run_main(
                events, "--max-model-errors-in-a-row", "2")
        self.assertEqual(len(review), 11)

    def test_saved_article_is_reused_on_a_later_run(self):
        writes = []

        def handler(request):
            if request.method == "POST":
                writes.append(request.content)
                return httpx.Response(201)
            if "payload->>duplicate_group_id" in request.url.params:
                return httpx.Response(200, json=[record(
                    "kept", district="Bannu")])
            return httpx.Response(200, json=[])

        client = httpx.Client(transport=httpx.MockTransport(handler))
        env = {"SUPABASE_URL": "https://example.supabase.co",
               "SUPABASE_KEY": "sb_secret_test"}
        with tempfile.TemporaryDirectory() as folder:
            events = Path(folder, "events.json")
            events.write_text(json.dumps([event(9, URL)]))
            gazetteer = Path(folder, "gaz.csv")
            gazetteer.write_text(test_pipeline.GAZETTEER)
            argv = ["clean_gdelt.py", str(events), "--gazetteer",
                    str(gazetteer), "--save-supabase"]
            FakeChain.calls = 0
            with mock.patch.dict(os.environ, env), \
                    mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(clean_gdelt, "ModelChain", FakeChain), \
                    mock.patch.object(clean_gdelt.httpx, "Client",
                                      lambda **kwargs: client):
                code = clean_gdelt.main()
        self.assertEqual(code, 0)
        self.assertEqual(FakeChain.calls, 0)
        self.assertEqual(len(writes), 1)


if __name__ == "__main__":
    unittest.main()
