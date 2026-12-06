import csv
import tempfile
import unittest
from pathlib import Path

from gazetteer_match import Gazetteer, normalize_key

HEADER = [
    "location_id", "name", "province", "district", "division", "tehsil",
    "location_type", "latitude", "longitude", "population", "aliases",
    "source",
]

ROWS = [
    # name, province, district, tehsil, type, lat, lon, population, aliases
    ("Bannu", "Khyber Pakhtunkhwa", "Bannu", "", "district", 32.9, 70.6, 0, ""),
    ("Bannu", "Punjab", "Faisalabad", "Jaranwala", "place", 31.28, 73.25, 0, ""),
    ("Mastung", "Balochistan", "Mastung", "", "district", 29.8, 66.8, 0, ""),
    ("Nushki", "Balochistan", "Nushki", "", "district", 29.5, 66.0, 0, ""),
    ("Reko Diq", "Balochistan", "Chagai", "Taftan", "place", 28.97, 62.43, 0, ""),
    ("Panwan", "Punjab", "Narowal", "Shakargarh", "place", 31.5, 74.8, 0, ""),
    ("Panwan", "Balochistan", "Gwadar", "Jiwani", "place", 25.1, 61.7, 0, ""),
    ("Dera Ismail Khan", "Khyber Pakhtunkhwa", "Dera Ismail Khan", "", "district", 31.8, 70.9, 0, "DI Khan"),
    ("Karachi", "Sindh", "Karachi", "", "district", 24.8, 67.0, 0, ""),
    ("Karachi South District", "Sindh", "Karachi South", "", "district", 24.8, 67.0, 0, "Karachi"),
    ("Orangi Town", "Sindh", "Karachi", "Orangi", "tehsil", 24.95, 66.99, 0, ""),
    ("Gulberg", "Sindh", "Karachi", "", "place", 24.9, 67.0, 0, ""),
    ("Gulberg", "Punjab", "Rawalpindi", "", "place", 33.6, 73.0, 0, ""),
    ("Peshawar", "Khyber Pakhtunkhwa", "Peshawar", "", "district", 34.0, 71.5, 0, ""),
    ("Rawalpindi", "Punjab", "Rawalpindi", "", "district", 33.6, 73.0, 0, ""),
    ("Big Town", "Punjab", "Lahore", "", "place", 31.5, 74.3, 90000, ""),
    ("Big Town", "Sindh", "Sukkur", "", "place", 27.7, 68.8, 800, ""),
    ("Sametown", "Sindh", "Sukkur", "", "place", 27.7, 68.8, 0, ""),
    ("Sametown", "Sindh", "Sukkur", "", "place", 27.8, 68.9, 0, ""),
]


def make_gazetteer():
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".csv", newline="", delete=False, encoding="utf-8"
    )
    with handle as file:
        writer = csv.writer(file)
        writer.writerow(HEADER)
        for index, row in enumerate(ROWS):
            name, province, district, tehsil, kind, lat, lon, pop, alias = row
            writer.writerow([f"T{index}", name, province, district, "", tehsil,
                             kind, lat, lon, pop, alias, "test"])
    try:
        return Gazetteer.from_csv(handle.name)
    finally:
        Path(handle.name).unlink()


class NormalizeTests(unittest.TestCase):

    def test_strips_filler_words_and_accents(self):
        self.assertEqual(normalize_key("Bannu District"), "bannu")
        self.assertEqual(normalize_key("Bājaur Agency"), "bajaur")
        self.assertEqual(normalize_key("D.G. Khan"), "dera ghazi khan")


class ResolveTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.g = make_gazetteer()

    def test_district_name_beats_village_with_same_name(self):
        result = self.g.resolve("Bannu")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["location"].district, "Bannu")
        self.assertEqual(result["location"].province, "Khyber Pakhtunkhwa")

    def test_extra_words_and_province_are_understood(self):
        result = self.g.resolve("Mastung district, Balochistan, Pakistan")
        self.assertEqual(result["location"].district, "Mastung")

    def test_place_inside_named_district(self):
        result = self.g.resolve("Reko Diq, Chagai district, Balochistan")
        self.assertEqual(result["location"].district, "Chagai")
        self.assertEqual(result["level"], "place")

    def test_same_village_name_in_two_districts_is_ambiguous(self):
        self.assertEqual(self.g.resolve("Panwan")["status"], "ambiguous")

    def test_province_hint_breaks_the_tie(self):
        result = self.g.resolve("Panwan, Balochistan")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["location"].district, "Gwadar")

    def test_same_name_twice_in_one_district_resolves_to_the_district(self):
        result = self.g.resolve("Sametown")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["location"].district, "Sukkur")

    def test_clearly_biggest_place_wins(self):
        result = self.g.resolve("Big Town")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["location"].district, "Lahore")

    def test_short_form_and_possessive(self):
        self.assertEqual(
            self.g.resolve("DI Khan")["location"].district, "Dera Ismail Khan")
        result = self.g.resolve("Karachi's Orangi Town")
        self.assertEqual(result["location"].name, "Orangi Town")

    def test_row_with_the_exact_name_beats_alias_match(self):
        self.assertEqual(
            self.g.resolve("Karachi")["location"].district, "Karachi")

    def test_named_district_disambiguates_a_village(self):
        result = self.g.resolve("Gulberg, Rawalpindi")
        self.assertEqual(result["location"].district, "Rawalpindi")

    def test_village_outside_named_district_falls_back_to_district(self):
        result = self.g.resolve("Sametown, Peshawar")
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["location"].district, "Peshawar")
        self.assertEqual(result["level"], "district")

    def test_spelling_variant_is_matched_carefully(self):
        result = self.g.resolve("Mastong")
        self.assertEqual(result["location"].district, "Mastung")
        self.assertEqual(result["method"], "fuzzy")

    def test_province_only_and_unknown(self):
        self.assertEqual(self.g.resolve("Balochistan")["status"], "province_only")
        self.assertEqual(self.g.resolve("Atlantis")["status"], "not_in_gazetteer")
        self.assertEqual(self.g.resolve("")["status"], "not_in_gazetteer")


if __name__ == "__main__":
    unittest.main()
