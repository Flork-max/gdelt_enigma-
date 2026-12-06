#!/usr/bin/env python3
"""
Build a Pakistan gazetteer for clean_gdelt.py.

Inputs (all local files, nothing is downloaded here):
  --geonames   GeoNames PK.txt (tab separated dump for Pakistan)
  --adm2       geoBoundaries PAK-ADM2.geojson (districts)
  --adm3       geoBoundaries PAK-ADM3.geojson (tehsils)
  --curated    existing gazetteer.csv (hand checked rows are kept first)
  --out        output csv

Every place gets a district (and tehsil when known) by point in polygon.
The CSV keeps the columns clean_gdelt.py already needs (name, latitude,
longitude, aliases) and adds province, district, tehsil, location_type,
population and source.

Limits worth knowing:
  * geoBoundaries ADM2 is older than the newest district splits, so a place
    in a newly created district is filed under its old parent district,
    unless GeoNames lists the place itself as a district (ADM2).
  * Alternate names come from GeoNames and are not hand checked.
"""

import argparse
import csv
import json
import re
import sys
import unicodedata
from pathlib import Path

import pandas as pd
import shapely
from shapely.geometry import shape
from shapely.strtree import STRtree

# GeoNames admin1 codes in the Pakistan dump
PROVINCE = {
    "01": "Federally Administered Tribal Areas",
    "02": "Balochistan",
    "03": "Khyber Pakhtunkhwa",
    "04": "Punjab",
    "05": "Sindh",
    "06": "Azad Kashmir",
    "07": "Gilgit-Baltistan",
    "08": "Islamabad",
}

COLUMNS = [
    "location_id", "name", "province", "district", "division", "tehsil",
    "location_type", "latitude", "longitude", "population", "aliases",
    "source",
]

GN_COLS = [
    "id", "name", "ascii", "alt", "lat", "lon", "fclass", "fcode", "cc",
    "cc2", "a1", "a2", "a3", "a4", "pop", "elev", "dem", "tz", "mod",
]

# populated place codes we keep (abandoned, destroyed, historical are dropped)
KEEP_P = {"PPL", "PPLX", "PPLA", "PPLA2", "PPLA3", "PPLA4", "PPLC",
          "PPLL", "PPLS", "PPLF", "PPLR"}
KEEP_A = {"ADM1", "ADM2", "ADM3", "ADM4", "ADMD"}

URDU = re.compile(r"[؀-ۿ]")
LATIN = re.compile(r"^[A-Za-z][A-Za-z .'\-]*$")


def clean(text):
    return " ".join(str(text or "").split())


def tidy_boundary_name(text):
    """geoBoundaries ADM3 names are upper case; make them readable."""
    text = clean(str(text or "").replace("_", " "))
    return text.title() if text.isupper() else text


def load_polygons(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    names, geoms = [], []
    for feature in data["features"]:
        names.append(tidy_boundary_name(feature["properties"]["shapeName"]))
        geoms.append(shape(feature["geometry"]))
    return names, geoms


def assign(points, names, geoms, max_gap_deg=0.25):
    """
    Return one polygon name per point.

    A point inside a polygon takes that polygon. A point outside every
    polygon (coast, small border errors) takes the nearest polygon if it is
    closer than max_gap_deg, otherwise "".
    """
    tree = STRtree(geoms)
    result = [""] * len(points)

    inside_point, inside_poly = tree.query(points, predicate="within")
    for p, g in zip(inside_point, inside_poly):
        if not result[p]:
            result[p] = names[g]

    missing = [i for i, value in enumerate(result) if not value]
    for i in missing:
        g = tree.nearest(points[i])
        if g is not None and shapely.distance(points[i], geoms[g]) <= max_gap_deg:
            result[i] = names[g]

    return result


def plain_key(text):
    """Accent free, lower case, without words like District or Agency."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    words = re.sub(r"[\W_]+", " ", text.casefold()).split()
    return " ".join(w for w in words if w not in {"district", "agency", "tribal", "area"})


def plain_title(text):
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    words = [w for w in clean(text).split() if w.casefold() not in {"district", "agency"}]
    return " ".join(words)


def good_alias(value, own_name):
    value = clean(value)
    if not value or value.casefold() == own_name.casefold():
        return False
    if len(value) > 40 or re.search(r"\d", value):
        return False
    return bool(URDU.search(value) or LATIN.match(value))


def build_aliases(row):
    seen, out = set(), []
    for candidate in [row["ascii"], *str(row["alt"]).split(",")]:
        candidate = clean(candidate)
        if good_alias(candidate, row["name"]) and candidate.casefold() not in seen:
            seen.add(candidate.casefold())
            out.append(candidate)
        if len(out) >= 8:
            break
    return "|".join(out)


def location_type(fcode):
    if fcode == "PPLC":
        return "capital"
    if fcode.startswith("PPLA"):
        return "city"
    if fcode.startswith("ADM"):
        return {"ADM1": "province", "ADM2": "district", "ADM3": "tehsil"}.get(
            fcode, "admin_area")
    return "place"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--geonames", required=True, type=Path)
    parser.add_argument("--adm2", required=True, type=Path)
    parser.add_argument("--adm3", required=True, type=Path)
    parser.add_argument("--curated", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()

    gn = pd.read_csv(
        args.geonames, sep="\t", header=None, names=GN_COLS,
        dtype=str, keep_default_na=False, quoting=csv.QUOTE_NONE,
    )
    gn["lat"] = pd.to_numeric(gn["lat"])
    gn["lon"] = pd.to_numeric(gn["lon"])
    gn["pop"] = pd.to_numeric(gn["pop"], errors="coerce").fillna(0).astype(int)

    keep = (
        ((gn["fclass"] == "P") & gn["fcode"].isin(KEEP_P))
        | ((gn["fclass"] == "A") & gn["fcode"].isin(KEEP_A))
    )
    gn = gn[keep & (gn["cc"] == "PK")].reset_index(drop=True)
    print(f"GeoNames features kept: {len(gn)}", file=sys.stderr)

    d_names, d_geoms = load_polygons(args.adm2)
    t_names, t_geoms = load_polygons(args.adm3)

    points = shapely.points(gn["lon"].to_numpy(), gn["lat"].to_numpy())
    gn["district"] = assign(points, d_names, d_geoms)
    gn["tehsil"] = assign(points, t_names, t_geoms)

    # A GeoNames ADM2 feature is a district. Use the polygon's spelling when
    # it is the same district (so labels stay consistent everywhere); keep its
    # own name when the polygons are too old to know it (e.g. newer districts).
    polygon_district = {plain_key(n): n for n in d_names}
    is_district = (gn["fcode"] == "ADM2") & (gn["fclass"] == "A")
    gn.loc[is_district, "district"] = [
        polygon_district.get(plain_key(n), plain_title(n))
        for n in gn.loc[is_district, "name"]
    ]

    rows = []

    curated_keys = set()
    if args.curated and args.curated.exists():
        with args.curated.open(newline="", encoding="utf-8-sig") as file:
            for row in csv.DictReader(file):
                row = {column: row.get(column, "") for column in COLUMNS}
                row["population"] = row["population"] or ""
                row["source"] = row["source"] or "curated"
                rows.append(row)
                curated_keys.add(
                    (clean(row["name"]).casefold(), clean(row["district"]).casefold())
                )

    # district and tehsil polygons themselves (name matches like "Khuzdar")
    tehsil_points = shapely.points(
        [g.representative_point().x for g in t_geoms],
        [g.representative_point().y for g in t_geoms],
    )
    tehsil_district = assign(tehsil_points, d_names, d_geoms)
    tehsil_district_of = dict(zip(t_names, tehsil_district))

    for kind, names, geoms in (("district", d_names, d_geoms),
                               ("tehsil", t_names, t_geoms)):
        for name, geom in zip(names, geoms):
            c = geom.representative_point()
            rows.append({
                "location_id": "",
                "name": name,
                "province": "",
                "district": (name if kind == "district"
                             else tehsil_district_of.get(name, "")),
                "division": "",
                "tehsil": name if kind == "tehsil" else "",
                "location_type": kind,
                "latitude": round(c.y, 5),
                "longitude": round(c.x, 5),
                "population": "",
                "aliases": "",
                "source": "geoBoundaries",
            })

    for row in gn.itertuples(index=False):
        row = row._asdict()
        rows.append({
            "location_id": f"GN-{row['id']}",
            "name": clean(row["name"]),
            "province": PROVINCE.get(row["a1"], ""),
            "district": row["district"],
            "division": "",
            "tehsil": row["tehsil"],
            "location_type": location_type(row["fcode"]),
            "latitude": round(row["lat"], 5),
            "longitude": round(row["lon"], 5),
            "population": row["pop"] or "",
            "aliases": build_aliases(row),
            "source": "GeoNames",
        })

    # collapse repeats: same name in the same district and tehsil
    best = {}
    for row in rows:
        key = (clean(row["name"]).casefold(), clean(row["district"]).casefold(),
               clean(row["tehsil"]).casefold(), row["source"] == "curated")
        old = best.get(key)
        if old is None or int(row["population"] or 0) > int(old["population"] or 0):
            best[key] = row
    rows = list(best.values())

    # Province per district = the most common GeoNames province among the
    # places inside it. This is more reliable than each place's own code,
    # because the polygons and GeoNames disagree at some borders.
    province_votes = {}
    for row in rows:
        if row["source"] == "GeoNames" and row["province"] and row["district"]:
            votes = province_votes.setdefault(row["district"], {})
            votes[row["province"]] = votes.get(row["province"], 0) + 1
    province_of = {d: max(v, key=v.get) for d, v in province_votes.items()}
    for row in rows:
        if row["source"] == "curated":
            continue
        if row["district"] in province_of:
            row["province"] = province_of[row["district"]]
        if row["province"] == "Islamabad Capital Territory":
            row["province"] = "Islamabad"

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Wrote {len(rows)} rows to {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
