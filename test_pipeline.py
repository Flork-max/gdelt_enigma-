"""End-to-end check of main() with the network and the LLM replaced."""

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import clean_gdelt
from clean_gdelt import ArticleResult

GAZETTEER = """name,latitude,longitude,province,district,tehsil,location_type,population,aliases
Bannu,32.9,70.6,Khyber Pakhtunkhwa,Bannu,,district,0,
Nushki,29.5,66.0,Balochistan,Nushki,,district,0,
"""

ARTICLES = {
    "https://news.example/attack": "Gunmen attacked a convoy in Bannu district.",
    "https://news.example/navy": "The Navy celebrated its annual day with a parade.",
    "https://news.example/unknown": "Militants fired on a post near Atlantis.",
}


def event(event_id, url):
    return {
        "event_id": str(event_id),
        "event_date": "2026-12-04",
        "gdelt_added_at_utc": "20261204120000",
        "event_code": "190",
        "event_root_code": "19",
        "gdelt_location": "Islamabad, Islamabad, Pakistan",
        "gdelt_location_type": "4",
        "gdelt_latitude": 33.7,
        "gdelt_longitude": 73.1,
        "article_url": url,
    }


class FakeChain:

    calls = 0

    def __init__(self, client, chain):
        self.rate_limits = {"groq:test": {"limit-requests": "1000"}}

    def classify(self, article):
        FakeChain.calls += 1
        place = "Bannu district" if "Bannu" in article else "Atlantis"
        quote = article.split(".")[0] + "."
        return (
            ArticleResult(
                relevance="in_scope",
                incident_place=place,
                location_evidence=quote,
                location_confidence="high",
            ),
            "fake",
            "fake-model",
        )


async def fake_fetch_all(url_map):
    return {
        key: {
            "fetch_status": "ok",
            "article": ARTICLES[url],
            "final_url": url,
            "article_source_url": "",
            "article_source_title": "",
            "recovery_status": "not_needed",
            "recovery_source_url": "",
            "recovery_source_title": "",
            "recovery_final_url": "",
            "fetch_error": "",
        }
        for key, url in url_map.items()
    }


class PipelineTests(unittest.TestCase):

    def run_main(self, events, *extra):
        FakeChain.calls = 0
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / "events.json").write_text(json.dumps(events))
            (folder / "gaz.csv").write_text(GAZETTEER)
            argv = [
                "clean_gdelt.py", str(folder / "events.json"),
                "--gazetteer", str(folder / "gaz.csv"),
                "--output", str(folder / "cleaned.csv"),
                "--review-output", str(folder / "review.csv"),
                *extra,
            ]
            with mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(clean_gdelt, "ModelChain", FakeChain), \
                    mock.patch.object(clean_gdelt, "fetch_all", fake_fetch_all):
                code = clean_gdelt.main()
            def read(name):
                with (folder / name).open(encoding="utf-8-sig") as file:
                    return list(csv.DictReader(file))

            return code, read("cleaned.csv"), read("review.csv")

    def test_district_is_filled_and_prefilter_saves_llm_calls(self):
        events = [
            event(1, "https://news.example/attack"),
            event(2, "https://news.example/attack"),
            event(3, "https://news.example/navy"),
            event(4, "https://news.example/unknown"),
        ]
        code, kept, review = self.run_main(events, "--max-articles", "3")
        self.assertEqual(code, 0)
        # the attack article is one LLM call for two rows; navy never reaches
        # the LLM; the unknown place goes to review
        self.assertEqual(FakeChain.calls, 2)
        self.assertEqual(len(kept), 2)
        self.assertEqual({row["district"] for row in kept}, {"Bannu"})
        self.assertEqual(kept[0]["province"], "Khyber Pakhtunkhwa")
        self.assertEqual(kept[0]["location_resolution_status"], "resolved")
        reasons = {row["event_id"]: row["review_reason"] for row in review}
        self.assertEqual(reasons["3"], "prefilter_no_conflict_terms")
        self.assertEqual(reasons["4"], "place_not_in_gazetteer")

    def test_prefilter_can_be_switched_off(self):
        events = [event(3, "https://news.example/navy")]
        self.run_main(events, "--no-prefilter")
        self.assertEqual(FakeChain.calls, 1)

    def test_max_articles_counts_articles_not_rows(self):
        events = [event(1, "https://news.example/attack"),
                  event(2, "https://news.example/attack"),
                  event(4, "https://news.example/unknown")]
        _, kept, review = self.run_main(events, "--max-articles", "1")
        self.assertEqual(len(kept) + len(review), 2)  # both rows of article 1

    def test_select_rows_old_behaviour_without_max_articles(self):
        rows = [event(i, f"https://x/{i}") for i in range(5)]
        self.assertEqual(len(clean_gdelt.select_rows(rows, 3)), 3)


if __name__ == "__main__":
    unittest.main()
