"""
Flood embankments and river-protection lines in the AOI from OpenStreetMap (Overpass API).

    python tools/fetch_embankments.py          # writes data/embankments.geojson
    python -m src.pipeline.export_embankments  # Embankment Guard: setback, closing speed, status

Tags searched: man_made=dyke, man_made=embankment, embankment=yes, dike=yes,
flood_protection=*, and ways named "... Embankment" / "... bandh" / "... Bãdh"
(the Brahmaputra Right Embankment is often mapped as a road along its crest).
If OSM is incomplete, draw the embankment in geojson.io, export as GeoJSON LineStrings
and save it as data/embankments.geojson (properties: name, source) - the engine reads
either. Data (c) OpenStreetMap contributors, ODbL. Standard library only.
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
BOX = (24.00, 89.60, 24.72, 89.92)  # south, west, north, east
NAME_RE = ("(^|[^A-Za-z])([Ee]mbankment|[Bb]andh|[Bb]adh|[Bb]eri ?[Bb]a(n)?dh|WAPDA|[Ww]apda|BRE|[Dd]am|[Dd]yke)([^A-Za-z]|$)"
           "|ওয়াপদা|বেড়ি|বাঁধ|ড্যাম")
FILTERS = [
    'way["man_made"="dyke"]', 'way["man_made"="embankment"]', 'way["embankment"]', 'way["dike"]',
    'way["flood_protection"]', f'way["name"~"{NAME_RE}"]', f'way["name:en"~"{NAME_RE}"]', f'way["alt_name"~"{NAME_RE}"]',
]


def _post(url: str, query: str) -> dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query}).encode(),
                                 headers={"User-Agent": "NodiNajar-Shield/1.0 (hackathon research)",
                                          "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=200) as r:
            body = r.read()
            status = r.status
    except urllib.error.HTTPError as ex:
        raise RuntimeError(f"HTTP {ex.code}: {ex.read()[:200]!r}") from None
    try:
        return json.loads(body)
    except ValueError:
        raise RuntimeError(f"HTTP {status}, not JSON ({len(body)} bytes): {body[:200]!r}") from None


def fetch(query: str) -> list[dict] | None:
    """Try every mirror, backing off 20 s, 60 s, 120 s when all are busy. None if all attempts fail."""
    for wait in (0, 20, 60, 120):
        if wait:
            print(f"  all servers busy; waiting {wait} s")
            time.sleep(wait)
        for url in OVERPASS:
            try:
                j = _post(url, query)
                if j.get("remark") and not j.get("elements"):
                    raise RuntimeError(f"server remark: {j['remark'][:200]}")
                print(f"  {url}: {len(j.get('elements', []))} ways")
                return j.get("elements", [])
            except Exception as ex:  # report and try the next mirror
                print(f"  {url}: {str(ex)[:120]}")
    return None


def tiles(box, n=3):
    """Split the box along latitude so heavy name searches stay small."""
    s, w, nn, e = box
    step = (nn - s) / n
    return [(round(s + i * step, 4), w, round(s + (i + 1) * step, 4), e) for i in range(n)]


def main() -> None:
    out_path = ROOT / "data" / "embankments.geojson"
    elements, seen, failed = [], set(), []
    for f in FILTERS:
        heavy = "name" in f
        # name searches are heavy: only on roads and lines (embankment crests are usually roads), in 3 tiles
        f2 = f.replace('way[', 'way["highway"][') if heavy else f
        for (s, w, n, e) in (tiles(BOX) if heavy else [BOX]):
            q = f"[out:json][timeout:90];{f2}({s},{w},{n},{e});out geom tags;"
            print(f"query: {q}")
            got = fetch(q)
            if got is None:
                failed.append(q)
                continue
            for el in got:
                if el["id"] not in seen:
                    seen.add(el["id"])
                    elements.append(el)
    # keep lines from earlier runs and hand-traced lines (they are not lost when a query fails)
    keep = []
    if out_path.exists():
        for f in json.loads(out_path.read_text()).get("features", []):
            osm = (f.get("properties") or {}).get("osm", "")
            if not osm.startswith("way/") or int(osm[4:]) not in seen:
                keep.append(f)
    j = {"elements": elements}
    feats = []
    for el in j["elements"]:
        g = el.get("geometry") or []
        if len(g) < 2:
            continue
        t = el.get("tags", {})
        if any(k in t for k in ("building", "amenity", "police", "landuse", "leisure")):
            continue  # a place whose name contains "bandh" (e.g. Bangabandhu), not an embankment
        feats.append({"type": "Feature",
                      "properties": {"name": t.get("name:en") or t.get("name") or "", "osm": f"way/{el['id']}",
                                     "tags": {k: v for k, v in t.items() if k in ("man_made", "embankment", "dike", "flood_protection",
                                                                                   "highway", "name:en", "alt_name")},
                                     "source": "OpenStreetMap contributors (ODbL)"},
                      "geometry": {"type": "LineString", "coordinates": [[p["lon"], p["lat"]] for p in g]}})
    feats += keep
    out = out_path
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    km = 0.0
    for f in feats:
        c = f["geometry"]["coordinates"]
        for (x1, y1), (x2, y2) in zip(c[:-1], c[1:]):
            km += (((x2 - x1) * 101.3) ** 2 + ((y2 - y1) * 110.9) ** 2) ** 0.5  # km per degree at 24 N
    print(f"{len(feats)} embankment ways ({len(keep)} kept from before), about {km:.0f} km -> {out}")
    if failed:
        print(f"\n{len(failed)} queries failed (servers busy). Run again later; nothing found so far is lost. "
              "Or paste a failed query into https://overpass-turbo.eu and export GeoJSON:")
        for q in failed:
            print("  " + q)
    print("\nFor review (Akib): name | OSM id | tags | km")
    for f in sorted(feats, key=lambda f: -len(f["geometry"]["coordinates"])):
        c = f["geometry"]["coordinates"]
        k = sum((((x2 - x1) * 101.3) ** 2 + ((y2 - y1) * 110.9) ** 2) ** 0.5 for (x1, y1), (x2, y2) in zip(c[:-1], c[1:]))
        p = f["properties"]
        print(f"  {p.get('name') or '(no name)'} | {p.get('osm', 'drawn')} | {p.get('tags', {})} | {k:.1f}")


if __name__ == "__main__":
    main()
