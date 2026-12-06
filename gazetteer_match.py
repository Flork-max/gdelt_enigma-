"""
Match a place string from the LLM to a district.

The LLM returns text like "Reko Diq, Chagai district, Balochistan" or
"Bannu". This module turns that into one gazetteer row (with district and
province) or says honestly why it could not.

Rules, in plain words:
  1. Split the text into parts and spot province names ("Balochistan", "KP").
  2. Look every part up in the gazetteer (exact after cleaning, then a
     careful fuzzy match for spelling differences).
  3. Use the province and any district named in the text to cut down the
     candidates.
  4. A district name beats a city, a city beats a tehsil, a tehsil beats a
     village. Several villages with the same name in different districts stay
     "ambiguous" unless one is clearly the big one.
  5. If everything left sits in one district, the answer is that district,
     even when several villages share the name.

Nothing here guesses from GDELT's own coordinates; those were wrong in
many rows we checked (for example Bannu placed in Punjab).
"""

import csv
import difflib
import gzip
import math
import re
import unicodedata
from collections import defaultdict, namedtuple
from pathlib import Path

Loc = namedtuple(
    "Loc",
    "name latitude longitude province district tehsil type population",
)

STOP_WORDS = {
    "district", "districts", "tehsil", "tehsils", "town", "city", "the",
    "of", "area", "areas", "village", "taluka", "subdivision", "sub",
    "division", "ward", "union", "council", "uc", "valley", "port",
    "agency", "tribal",
}

PROVINCES = {
    "balochistan": "Balochistan",
    "baluchistan": "Balochistan",
    "khyber pakhtunkhwa": "Khyber Pakhtunkhwa",
    "khyber pakhtoonkhwa": "Khyber Pakhtunkhwa",
    "kpk": "Khyber Pakhtunkhwa",
    "kp": "Khyber Pakhtunkhwa",
    "nwfp": "Khyber Pakhtunkhwa",
    "punjab": "Punjab",
    "sindh": "Sindh",
    "sind": "Sindh",
    "gilgit baltistan": "Gilgit-Baltistan",
    "azad kashmir": "Azad Kashmir",
    "azad jammu kashmir": "Azad Kashmir",
    "ajk": "Azad Kashmir",
    "ict": "Islamabad",
}

# common short forms used in Pakistani news
SHORT_FORMS = {
    "dg khan": "dera ghazi khan",
    "d g khan": "dera ghazi khan",
    "di khan": "dera ismail khan",
    "d i khan": "dera ismail khan",
    "dik": "dera ismail khan",
    "pindi": "rawalpindi",
}

TIER = {
    "district": 4,
    "capital": 3,
    "city": 3,
    "tehsil": 2,
    "admin_area": 2,
    "place": 0,
}

SPECIFICITY = {  # smaller area = higher number
    "place": 3, "city": 3, "capital": 3, "tehsil": 2, "admin_area": 2,
    "district": 1,
}

SPLIT = re.compile(
    r"\s*(?:,|;|\||\(|\)|/|\s[-–—]\s|\bin\b|\bnear\b|\bof\b"
    r"|[’']s\b)\s*",
    re.IGNORECASE,
)


def normalize_key(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.casefold()
    text = re.sub(r"[’'`´]", "", text)
    text = re.sub(r"[\W_]+", " ", text, flags=re.UNICODE)
    words = text.split()
    kept = [w for w in words if w not in STOP_WORDS]
    key = " ".join(kept or words)
    return SHORT_FORMS.get(key, key)


def _float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class Gazetteer:

    def __init__(self):
        self.index = defaultdict(list)
        self.by_initial = defaultdict(set)
        self.rows = 0

    # ---------------------------------------------------------------- load
    def add(self, loc, names):
        self.rows += 1
        for name in names:
            key = normalize_key(name)
            if not key:
                continue
            bucket = self.index[key]
            if loc not in bucket:
                bucket.append(loc)
                self.by_initial[key[0]].add(key)

    @classmethod
    def from_csv(cls, path):
        gazetteer = cls()
        path = Path(path)
        opener = (
            (lambda: gzip.open(path, "rt", newline="", encoding="utf-8-sig"))
            if path.suffix == ".gz"
            else (lambda: path.open(newline="", encoding="utf-8-sig"))
        )
        with opener() as file:
            reader = csv.DictReader(file)
            needed = {"name", "latitude", "longitude"}
            if not reader.fieldnames or not needed.issubset(reader.fieldnames):
                raise ValueError(
                    "Gazetteer needs name, latitude, longitude columns"
                )
            for line_number, row in enumerate(reader, start=2):
                name = " ".join(str(row["name"] or "").split())
                if not name:
                    raise ValueError(
                        f"Gazetteer line {line_number}: name is empty"
                    )
                try:
                    latitude = float(row["latitude"])
                    longitude = float(row["longitude"])
                except (TypeError, ValueError) as exc:
                    raise ValueError(
                        f"Gazetteer line {line_number}: invalid coordinates"
                    ) from exc
                if not (
                    math.isfinite(latitude) and -90 <= latitude <= 90
                    and math.isfinite(longitude) and -180 <= longitude <= 180
                ):
                    raise ValueError(
                        f"Gazetteer line {line_number}: coordinates out of range"
                    )
                loc = Loc(
                    name=name,
                    latitude=latitude,
                    longitude=longitude,
                    province=(row.get("province") or "").strip(),
                    district=(row.get("district") or "").strip(),
                    tehsil=(row.get("tehsil") or "").strip(),
                    type=(row.get("location_type") or "place").strip()
                    or "place",
                    population=int(_float(row.get("population"))),
                )
                aliases = (row.get("aliases") or "").split("|")
                gazetteer.add(loc, [name, *aliases])
        if not gazetteer.index:
            raise ValueError("Gazetteer has no places")
        return gazetteer

    # ------------------------------------------------------------- lookup
    def lookup(self, key):
        """Exact candidates for one cleaned key, else a careful fuzzy match."""
        if key in self.index:
            return list(self.index[key]), "exact"
        if len(key) < 5:
            return [], ""
        pool = [
            k for k in self.by_initial.get(key[0], ())
            if abs(len(k) - len(key)) <= 2
        ]
        close = difflib.get_close_matches(key, pool, n=2, cutoff=0.85)
        if len(close) == 1 or (
            len(close) == 2
            and difflib.SequenceMatcher(None, key, close[0]).ratio()
            - difflib.SequenceMatcher(None, key, close[1]).ratio() >= 0.04
        ):
            return list(self.index[close[0]]), "fuzzy"
        return [], ""

    # ------------------------------------------------------------ resolve
    def resolve(self, place):
        """
        Return a dict:
          status   resolved | ambiguous | province_only | not_in_gazetteer
          location a Loc, or None
          level    place | tehsil | district | ""
          method   exact | fuzzy | ""
          province the province found (also when only the province matched)
        """
        parts = [p for p in SPLIT.split(str(place or "")) if p and p.strip()]
        province_hint = ""
        place_parts = []
        for part in parts:
            key = normalize_key(part)
            if key in PROVINCES:
                province_hint = province_hint or PROVINCES[key]
            elif key not in {"pakistan", ""}:
                place_parts.append(part)

        found = []  # (key, candidates, method)
        for part in place_parts:
            key = normalize_key(part)
            candidates, method = self.lookup(key)
            candidates = [c for c in candidates if c.type != "province"]
            if candidates:
                found.append((key, candidates, method))

        if not found:
            if province_hint:
                return {"status": "province_only", "location": None,
                        "level": "", "method": "", "province": province_hint}
            return {"status": "not_in_gazetteer", "location": None,
                    "level": "", "method": "", "province": ""}

        # districts named in the text help to cut down the other parts
        district_hints = set()
        for key, candidates, _ in found:
            names = {c.district for c in candidates
                     if c.type == "district" and normalize_key(c.name) == key}
            if len(names) == 1:
                district_hints |= names

        results = []
        for key, candidates, method in found:
            candidates = self._filter(candidates, province_hint, district_hints)
            outcome = self._pick(candidates, key)
            if outcome:
                outcome["method"] = method
                results.append(outcome)

        # keep only answers that agree with a district named in the text; if
        # the specific place disagrees, fall back to the named district
        if district_hints:
            agreeing = [r for r in results
                        if r["location"].district in district_hints]
            if not agreeing:
                agreeing = [
                    {"status": "resolved", "location": c, "level": "district",
                     "method": "exact"}
                    for _, candidates, _ in found
                    for c in candidates
                    if c.type == "district" and c.district in district_hints
                ][:1]
            results = agreeing

        if not results:
            return {"status": "ambiguous", "location": None, "level": "",
                    "method": "", "province": province_hint}

        # the most specific part that resolved wins
        results.sort(key=lambda r: SPECIFICITY.get(r["location"].type, 3),
                     reverse=True)
        best = results[0]
        best["province"] = best["location"].province or province_hint
        return best

    @staticmethod
    def _filter(candidates, province, districts):
        if province:
            narrowed = [c for c in candidates if c.province == province]
            candidates = narrowed or candidates
        if districts:
            narrowed = [c for c in candidates if c.district in districts]
            candidates = narrowed or candidates
        return candidates

    @staticmethod
    def _pick(candidates, key=""):
        """Choose one row, or None when it is truly ambiguous."""
        if not candidates:
            return None
        top_tier = max(TIER.get(c.type, 0) for c in candidates)
        top = [c for c in candidates if TIER.get(c.type, 0) == top_tier]
        # a row whose own name is the searched name beats one that only has
        # it as an alias (e.g. "Karachi" vs "Karachi South District")
        named = [c for c in top if normalize_key(c.name) == key]
        top = named or top
        districts = {(c.province, c.district) for c in top}
        if len(districts) > 1:
            ranked = sorted(top, key=lambda c: c.population, reverse=True)
            first, second = ranked[0], ranked[1]
            if not (first.population >= 5000
                    and first.population >= 5 * max(second.population, 1)):
                return None
            top = [first]
        loc = max(top, key=lambda c: c.population)
        level = {"district": "district", "tehsil": "tehsil",
                 "admin_area": "tehsil"}.get(loc.type, "place")
        return {"status": "resolved", "location": loc, "level": level}
