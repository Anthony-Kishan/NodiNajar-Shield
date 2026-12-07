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
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
BOX = (24.00, 89.60, 24.72, 89.92)  # south, west, north, east
FILTERS = [
    'way["man_made"="dyke"]', 'way["man_made"="embankment"]', 'way["embankment"="yes"]', 'way["dike"="yes"]',
    'way["flood_protection"]', 'way["name"~"[Ee]mbankment|[Bb]andh|[Bb]adh|বাঁধ"]',
]


def main() -> None:
    s, w, n, e = BOX
    q = "[out:json][timeout:120];(" + "".join(f"{f}({s},{w},{n},{e});" for f in FILTERS) + ");out geom tags;"
    last = None
    for url in OVERPASS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "NodiNajar-Shield/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r:
                j = json.loads(r.read())
            break
        except Exception as ex:  # try the mirror
            last = ex
    else:
        sys.exit(f"Overpass not reachable: {last}")
    feats = []
    for el in j["elements"]:
        g = el.get("geometry") or []
        if len(g) < 2:
            continue
        t = el.get("tags", {})
        feats.append({"type": "Feature",
                      "properties": {"name": t.get("name:en") or t.get("name") or "", "osm": f"way/{el['id']}",
                                     "tags": {k: v for k, v in t.items() if k in ("man_made", "embankment", "dike",
                                                                                   "flood_protection", "highway")},
                                     "source": "OpenStreetMap contributors (ODbL)"},
                      "geometry": {"type": "LineString", "coordinates": [[p["lon"], p["lat"]] for p in g]}})
    out = ROOT / "data" / "embankments.geojson"
    out.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    km = 0.0
    for f in feats:
        c = f["geometry"]["coordinates"]
        for (x1, y1), (x2, y2) in zip(c[:-1], c[1:]):
            km += (((x2 - x1) * 101.3) ** 2 + ((y2 - y1) * 110.9) ** 2) ** 0.5  # km per degree at 24 N
    print(f"{len(feats)} embankment ways, about {km:.0f} km -> {out}")


if __name__ == "__main__":
    main()
