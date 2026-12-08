"""
Independent check with a second sensor (ESA Sentinel-2, optical, free, no account).

Two checks, two different questions:

  measure   Pre-monsoon scene vs post-monsoon scene. Did the optical satellite see
            the same land loss the radar measured on each 500 m segment?
            (validates the radar measurement, not the forecast)
  forecast  Early-October scene vs late-November/December scene, all after the last
            radar pass (22 Sep 2026). Did the watch list, issued from radar data only,
            name the segments that kept losing land while the flood receded?
            (a forward test on dates the model never saw)

    pip install pystac-client rasterio numpy scipy pyproj
    python tools/s2_bankcheck.py measure  --before 2026-02-15/2026-04-30 --after 2026-11-01/2026-12-08
    python tools/s2_bankcheck.py forecast --before 2026-10-01/2026-10-25 --after 2026-11-20/2026-12-08
    python -m src.pipeline.export_evidence

Method (same rules as the radar engine, src/compute/bankline.py):
  * for each date the clearest day is chosen and every Sentinel-2 tile of that day
    covering the box is mosaicked onto one 20 m grid (EPSG of the radar grid);
  * water = MNDWI > 0; cloud, shadow and no-data (SCL) are masked;
  * main river only (bankline.main_river): ponds and narrow creeks cannot set the bank;
  * per 50 m row band, the outermost main-river pixel within 1.5 km of the segment;
  * bank-wide shift removed (median change per bank side), because water stands at a
    different level on the two dates;
  * "lost land" = corrected movement >= 30 m (1.5 pixels: treat 30 to 60 m as uncertain).
Output: data/s2_<check>.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STAC = "https://earth-search.aws.element84.com/v1"
BOX = (89.60, 24.00, 89.92, 24.72)  # west, south, east, north
RES = 20.0
WINDOW_M = 1500.0
THRESH_M = 30.0


# ---------------- pure functions (tested in tests/test_embankment.py) ----------------

def bank_x(river_row: np.ndarray, cloud_row: np.ndarray, col_lo: int, col_hi: int, side: str) -> int | None:
    """Outermost main-river column inside [col_lo, col_hi) on one row; None if unclear."""
    lo, hi = max(col_lo, 0), min(col_hi, river_row.size)
    if hi - lo < 3 or cloud_row[lo:hi].any():
        return None
    cols = np.flatnonzero(river_row[lo:hi])
    if cols.size == 0:
        return None
    c = int(cols.min() if side == "west" else cols.max()) + lo
    if (side == "west" and c == lo) or (side == "east" and c == hi - 1):
        return None  # water reaches the window edge: the bank is outside the window
    return c


def segment_move(before: tuple, after: tuple, rows: list[int], col_c: int, side: str, res: float = RES,
                 window_m: float = WINDOW_M) -> float | None:
    """Median outward movement (m, + = into the land) over the rows of one segment."""
    w = int(window_m / res)
    moves = []
    for r in rows:
        if not (0 <= r < before[0].shape[0]):
            continue
        xb = bank_x(before[0][r], before[1][r], col_c - w, col_c + w, side)
        xa = bank_x(after[0][r], after[1][r], col_c - w, col_c + w, side)
        if xb is None or xa is None:
            continue
        moves.append((xb - xa) * res if side == "west" else (xa - xb) * res)
    return float(np.median(moves)) if len(moves) >= 5 else None


def remove_shift(rows: list[dict]) -> dict[str, float]:
    """Subtract the median movement per bank side (water level differs between the dates)."""
    shift = {}
    for side in ("west", "east"):
        v = [r["move_m"] for r in rows if r["side"] == side]
        shift[side] = float(np.median(v)) if v else 0.0
    for r in rows:
        r["move_corrected_m"] = round(r["move_m"] - shift[r["side"]], 1)
        r["lost"] = r["move_corrected_m"] >= THRESH_M
    return shift


def score_forecast(rows: list[dict]) -> dict:
    from sklearn.metrics import roc_auc_score
    y = np.array([r["lost"] for r in rows], int)
    w = np.array([bool(r.get("on_watch")) for r in rows])
    p = np.array([r.get("p") or 0.0 for r in rows])
    tp = int((w & (y == 1)).sum())
    out = {"segments": len(rows), "lost_land": int(y.sum()), "watch_list_size": int(w.sum()),
           "caught_by_watch_list": tp, "base_rate": round(float(y.mean()), 3) if len(y) else None,
           "precision": round(tp / w.sum(), 3) if w.sum() else None,
           "recall": round(tp / y.sum(), 3) if y.sum() else None}
    if 0 < y.sum() < len(y):
        out["auc"] = round(float(roc_auc_score(y, p)), 3)
    return out


def score_measure(rows: list[dict]) -> dict:
    from scipy.stats import spearmanr
    pairs = [(r["move_corrected_m"], r["radar_m"]) for r in rows if r.get("radar_m") is not None]
    if len(pairs) < 5:
        return {"segments": len(pairs)}
    o, rd = np.array(pairs).T
    rho, pval = spearmanr(o, rd)
    both = int(((o >= THRESH_M) & (rd >= THRESH_M)).sum())
    return {"segments": len(pairs), "spearman_rho": round(float(rho), 3), "p_value": round(float(pval), 4),
            "radar_lost": int((rd >= THRESH_M).sum()), "optical_lost": int((o >= THRESH_M).sum()),
            "both_lost": both, "median_abs_difference_m": round(float(np.median(np.abs(o - rd))), 1)}


# ---------------- data ----------------

def pick_day(dates: str):
    """All tiles of the clearest day that covers the most of the box."""
    from pystac_client import Client
    items = list(Client.open(STAC).search(collections=["sentinel-2-l2a"], bbox=BOX, datetime=dates,
                                          query={"eo:cloud_cover": {"lt": 20}}).items())
    if not items:
        raise SystemExit(f"no Sentinel-2 scene under 20% cloud in {dates}")
    days: dict[str, list] = {}
    for it in items:
        days.setdefault(it.properties["datetime"][:10], []).append(it)
    best = max(days.items(), key=lambda kv: (len({i.properties.get("s2:mgrs_tile", i.id.split("_")[1]) for i in kv[1]}),
                                             -max(i.properties["eo:cloud_cover"] for i in kv[1])))
    return best[0], best[1]


def mosaic(items, epsg: int, bounds: tuple):
    """MNDWI water and cloud/no-data masks of all tiles of one day on one grid."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.vrt import WarpedVRT
    xmin, ymin, xmax, ymax = bounds
    w, h = int((xmax - xmin) / RES), int((ymax - ymin) / RES)
    tr = from_origin(xmin, ymax, RES, RES)
    water = np.zeros((h, w), bool)
    valid = np.zeros((h, w), bool)
    cloud = np.zeros((h, w), bool)
    for it in items:
        def band(key, rs=Resampling.bilinear):
            with rasterio.open(it.assets[key].href) as src, WarpedVRT(src, crs=f"EPSG:{epsg}", transform=tr, width=w,
                                                                          height=h, resampling=rs, nodata=0) as v:
                return v.read(1).astype("float32")
        g, s, scl = band("green"), band("swir16"), band("scl", Resampling.nearest)
        ok = (scl > 0) & ~valid
        bad = np.isin(scl, (1, 3, 8, 9, 10))
        water[ok] = ((g - s) / np.maximum(g + s, 1e-6) > 0)[ok]
        cloud[ok] = bad[ok]
        valid |= scl > 0
    cloud |= ~valid
    return water, cloud


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("check", choices=("measure", "forecast"))
    ap.add_argument("--before", required=True)
    ap.add_argument("--after", required=True)
    a = ap.parse_args()
    from pyproj import Transformer

    from src.compute.bankline import main_river
    data = ROOT / "webapp" / "public" / "data"
    panel = json.loads((data / "bankpanel.json").read_text())
    hazard = json.loads((data / "hazard.json").read_text())
    epsg = panel["epsg"]
    t = Transformer.from_crs(4326, epsg, always_xy=True)
    xs, ys = t.transform([BOX[0], BOX[2], BOX[0], BOX[2]], [BOX[1], BOX[1], BOX[3], BOX[3]])
    bounds = (min(xs), min(ys), max(xs), max(ys))
    d_before, it_before = pick_day(a.before)
    d_after, it_after = pick_day(a.after)
    print(f"before {d_before} ({len(it_before)} tiles), after {d_after} ({len(it_after)} tiles)")
    wb, cb = mosaic(it_before, epsg, bounds)
    wa, ca = mosaic(it_after, epsg, bounds)
    rb, ra = main_river(wb, RES), main_river(wa, RES)
    hz = {s["id"]: s for s in hazard.get("segments", [])}
    rows = []
    for s in panel["segments"]:
        xc, yc = t.transform(*s["centre"])
        col = int((xc - bounds[0]) / RES)
        rws = [int((bounds[3] - (yc + dy)) / RES) for dy in range(-240, 241, 20)]
        mv = segment_move((rb, cb), (ra, ca), rws, col, s["side"])
        if mv is None:
            continue
        h = [v for v in s["corrected_m"] if v is not None]
        rows.append({"id": s["id"], "side": s["side"], "move_m": round(mv, 1),
                     "radar_m": round(max(h), 1) if h else None,  # land lost by radar over the season
                     "p": hz.get(s["id"], {}).get("p"), "on_watch": bool(hz.get(s["id"], {}).get("watch"))})
    if not rows:
        sys.exit("no segment measured on both dates (clouds or tile gaps); try other date ranges")
    shift = remove_shift(rows)
    score = score_measure(rows) if a.check == "measure" else score_forecast(rows)
    out = {"check": a.check, "sensor": "ESA Sentinel-2 L2A via Earth Search (AWS open data)",
           "before": {"date": d_before, "tiles": [i.id for i in it_before]},
           "after": {"date": d_after, "tiles": [i.id for i in it_after]},
           "bank_shift_removed_m": {k: round(v, 1) for k, v in shift.items()}, "threshold_m": THRESH_M,
           "score": score, "rows": rows}
    p = ROOT / "data" / f"s2_{a.check}.json"
    p.write_text(json.dumps(out))
    print(f"{a.check}: {json.dumps(score)}; bank shift removed {out['bank_shift_removed_m']} -> {p}")


if __name__ == "__main__":
    main()
