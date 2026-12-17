"""One-time, rate-limited backfill of shelter coordinates from DUSIB detail pages.

Only latitude and longitude are extracted; the page (which lists contacts) is
never written anywhere. Coordinates are normalised: swapped pairs are fixed,
zeros and out-of-Delhi values are recorded as missing with a reason.
Usage: python scripts/fetch_coords.py <sanitised_report.html> <out.json>
"""
import json, re, sys, time, urllib.request

BASE = "https://www.delhishelterboard.in/occupancy-report/ns-detail.php?nsid={}"
LAT_OK, LNG_OK = (28.35, 28.95), (76.80, 77.40)

def grab(nsid):
    req = urllib.request.Request(BASE.format(nsid), headers={"User-Agent": "Mozilla/5.0 (WarmHandoff hackathon; one-time coordinate backfill)"})
    with urllib.request.urlopen(req, timeout=20) as r:
        html = r.read().decode("utf-8", "ignore")
    lat = re.search(r"\blat\s*=\s*['\"]?(-?[\d.]+)", html)
    lng = re.search(r"\blng\s*=\s*['\"]?(-?[\d.]+)", html)
    return (float(lat.group(1)) if lat else None, float(lng.group(1)) if lng else None)

def normalise(lat, lng):
    inside = lambda a, b: LAT_OK[0] <= a <= LAT_OK[1] and LNG_OK[0] <= b <= LNG_OK[1]
    if lat is None or lng is None:
        return None, None, "missing"
    if lat == 0 or lng == 0:
        return None, None, "zero"
    if inside(lat, lng):
        return lat, lng, "dusib"
    if inside(lng, lat):
        return lng, lat, "dusib_swapped"
    return None, None, "outside_delhi"

def main(report, out):
    html = open(report, encoding="utf-8").read()
    nsids = sorted({int(n) for n in re.findall(r'data-nsid="(\d+)"', html)})
    result = {}
    for i, n in enumerate(nsids):
        try:
            lat, lng, src = normalise(*grab(n))
        except Exception as e:  # network errors are recorded, not fatal
            lat, lng, src = None, None, f"error:{type(e).__name__}"
        result[str(n)] = {"lat": lat, "lng": lng, "source": src}
        if i % 25 == 0:
            print(i, n, src, flush=True)
        time.sleep(1.5)
    json.dump(result, open(out, "w"), indent=1, sort_keys=True)
    print("done", len(result))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
