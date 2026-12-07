"""
Independent check with a second sensor: did the watch-list stretches really lose land?

Radar measured the bank; the model was tested on radar labels. This tool checks the
same stretches with an optical satellite (ESA Sentinel-2 L2A, free, no account):
it traces the outer bank on the clearest scene before the monsoon and the clearest
scene after it, and measures how far the bank moved in every 500 m segment of
webapp/public/data/bankpanel.json. Then it scores the hazard watch list against it.

    pip install pystac-client rasterio numpy pyproj
    python tools/s2_bankcheck.py --before 2026-03-01/2026-05-31 --after 2026-10-15/2026-12-31
    python -m src.pipeline.export_evidence        # adds the result to the Evidence page

Method (deterministic):
  * scenes from the Earth Search STAC (AWS open data), cloud cover < 10 % over the box;
  * water = MNDWI (green - SWIR1) / (green + SWIR1) > 0, SCL cloud/shadow masked;
  * per 50 m row band, the outermost water pixel on each side (same rule as the radar
    engine), median per 500 m segment;
  * a segment "lost land" if the post-monsoon bank is >= 30 m further inland than the
    pre-monsoon bank (20 m pixels: 30 m is 1.5 pixels; treat 30-60 m as uncertain).
Output: data/s2_bankcheck.json.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
STAC = "https://earth-search.aws.element84.com/v1"
BOX = (89.60, 24.00, 89.92, 24.72)  # west, south, east, north
THRESH_M = 30.0


def best_scene(dates: str):
    from pystac_client import Client
    items = list(Client.open(STAC).search(collections=["sentinel-2-l2a"], bbox=BOX, datetime=dates,
                                          query={"eo:cloud_cover": {"lt": 10}}).items())
    if not items:
        raise SystemExit(f"no clear Sentinel-2 scene in {dates}")
    return sorted(items, key=lambda i: i.properties["eo:cloud_cover"])[0]


def water_mask(item, epsg: int, bounds: tuple[float, float, float, float], res: float = 20.0):
    """MNDWI water mask resampled onto a common grid (EPSG `epsg`, bounds xmin, ymin, xmax, ymax)."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT
    from rasterio.transform import from_origin
    xmin, ymin, xmax, ymax = bounds
    w, h = int((xmax - xmin) / res), int((ymax - ymin) / res)
    tr = from_origin(xmin, ymax, res, res)

    def band(key):
        with rasterio.open(item.assets[key].href) as src, WarpedVRT(src, crs=f"EPSG:{epsg}", transform=tr, width=w, height=h,
                                                                      resampling=Resampling.bilinear) as v:
            return v.read(1).astype("float32")
    g, s = band("green"), band("swir16")
    scl = band("scl")
    m = (g - s) / np.maximum(g + s, 1e-6) > 0
    cloud = np.isin(np.round(scl), (3, 8, 9, 10))
    return m, cloud, xmin, ymax, res


def bank_x(mask, cloud, xmin, ymax, res, y, side):
    row = int((ymax - y) / res)
    if not 0 <= row < mask.shape[0] or cloud[row].mean() > 0.2:
        return None
    cols = np.where(mask[row])[0]
    if cols.size == 0:
        return None
    c = cols.min() if side == "west" else cols.max()
    return xmin + (c + 0.5) * res


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--before", required=True, help="date range for the pre-monsoon scene, e.g. 2026-03-01/2026-05-31")
    ap.add_argument("--after", required=True, help="date range for the post-monsoon scene")
    a = ap.parse_args()
    from pyproj import Transformer
    data = ROOT / "webapp" / "public" / "data"
    panel = json.loads((data / "bankpanel.json").read_text())
    hazard = json.loads((data / "hazard.json").read_text())
    epsg = panel["epsg"]
    t = Transformer.from_crs(4326, epsg, always_xy=True)
    x0, y0 = t.transform(BOX[0], BOX[1])
    x1, y1 = t.transform(BOX[2], BOX[3])
    bounds = (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
    pre, post = best_scene(a.before), best_scene(a.after)
    mb = water_mask(pre, epsg, bounds)
    ma = water_mask(post, epsg, bounds)
    watch = {s["id"]: s.get("watch") for s in hazard.get("segments", [])}
    rows = []
    for s in panel["segments"]:
        _, yc = t.transform(*s["centre"])
        moves = []
        for dy in np.arange(-225, 226, 50):
            xb = bank_x(*mb, yc + dy, s["side"])
            xa = bank_x(*ma, yc + dy, s["side"])
            if xb is not None and xa is not None:
                moves.append((xb - xa) if s["side"] == "west" else (xa - xb))
        if len(moves) < 6:
            continue
        mv = float(np.median(moves))
        rows.append({"id": s["id"], "side": s["side"], "optical_move_m": round(mv, 1), "lost": mv >= THRESH_M,
                     "on_watch": bool(watch.get(s["id"]))})
    lost = [r for r in rows if r["lost"]]
    caught = [r for r in lost if r["on_watch"]]
    flagged = [r for r in rows if r["on_watch"]]
    out = {"sensor": "ESA Sentinel-2 L2A via Earth Search (AWS open data)",
           "before": {"id": pre.id, "date": pre.properties["datetime"][:10], "cloud": pre.properties["eo:cloud_cover"]},
           "after": {"id": post.id, "date": post.properties["datetime"][:10], "cloud": post.properties["eo:cloud_cover"]},
           "segments_measured": len(rows), "lost_land": len(lost), "watch_list_size": len(flagged),
           "caught_by_watch_list": len(caught), "recall": round(len(caught) / len(lost), 3) if lost else None,
           "precision": round(len(caught) / len(flagged), 3) if flagged else None,
           "base_rate": round(len(lost) / len(rows), 3) if rows else None, "threshold_m": THRESH_M, "rows": rows}
    p = ROOT / "data" / "s2_bankcheck.json"
    p.write_text(json.dumps(out))
    print(f"{len(rows)} segments, {len(lost)} lost land by Sentinel-2; watch list caught {len(caught)} "
          f"(precision {out['precision']}, base rate {out['base_rate']}) -> {p}")


if __name__ == "__main__":
    main()
