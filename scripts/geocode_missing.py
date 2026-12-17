"""Fill missing shelter coordinates with Amazon Location geocoding (IntendedUse=Storage).

Only results inside Delhi, at neighbourhood level or finer, are kept, and they
are labelled "geocoded" with the match score so the UI can say "approximate".
Usage: python scripts/geocode_missing.py <sanitised_report.html> <coords.json>
"""
import json, re, sys, time
import boto3

LAT, LNG = (28.35, 28.95), (76.80, 77.40)
OK_TYPES = {"PointOfInterest", "Street", "Intersection", "PointAddress", "InterpolatedAddress",
            "SubBlock", "Block", "SubDistrict", "District", "Locality"}

def clean(name):
    name = re.sub(r"\((?:\d+ Tents?|Tent-\d+|Women|Men|Ladies|Lady|Male|Female|Family|Drug addicts?|New Open|Open on[^)]*)\)", "", name, flags=re.I)
    name = re.sub(r"\(.*?NS Code.*?\)|behind NS \d+|NS Code No\.?.*", "", name, flags=re.I)
    name = re.sub(r"\b(?:Ground|First|Second|Third|IInd) Floor\b|\(?[GFS]\.?F\.?\)?", "", name)
    return re.sub(r"\s+", " ", name).strip(" ,-") + ", Delhi"

def main(report, coords_path):
    html = open(report, encoding="utf-8").read()
    sys.path.insert(0, "backend/src")
    from datetime import datetime, timezone
    from warmhandoff.ingest.parse import parse_report
    rep = parse_report(html, datetime.now(timezone.utc))
    coords = json.load(open(coords_path))
    geo = boto3.Session(profile_name="winterhacks", region_name="ap-southeast-2").client("geo-places")
    done = kept = 0
    for s in rep.shelters:
        c = coords.get(str(s.nsid), {})
        if c.get("lat") is not None:
            continue
        q = clean(s.name)
        r = geo.geocode(QueryText=q, IntendedUse="Storage", MaxResults=1, Filter={"IncludeCountries": ["IND"]})
        done += 1
        items = r.get("ResultItems", [])
        if items:
            it = items[0]
            lng, lat = it["Position"]
            score = it.get("MatchScores", {}).get("Overall", 0)
            if LAT[0] <= lat <= LAT[1] and LNG[0] <= lng <= LNG[1] and it.get("PlaceType") in OK_TYPES and score >= 0.6:
                coords[str(s.nsid)] = {"lat": round(lat, 6), "lng": round(lng, 6), "source": "geocoded",
                                       "score": round(score, 2), "was": c.get("source", "missing")}
                kept += 1
        time.sleep(0.2)
    for v in coords.values():
        if v.get("lat") is not None:
            v["lat"], v["lng"] = round(v["lat"], 6), round(v["lng"], 6)
    json.dump(coords, open(coords_path, "w"), indent=1, sort_keys=True)
    print("queried", done, "kept", kept)

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
