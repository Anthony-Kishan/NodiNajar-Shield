"""
Full-bank panel: bank position for every 500 m of both outer banks on every pass.

Why this exists. The first hazard model trained only on the 38 stretches the map
shows, and those were chosen because they moved. A model trained on stretches
picked for moving learns little about the ones that stay put, and its scores look
better than they would on the whole river. This module rebuilds the bank position
for every 500 m segment of both banks from the saved bank lines
(webapp/public/data/banklines.geojson), so the model sees stable and moving bank
alike.

It also measures two things the first version assumed:

1. Common mode. On some passes the whole bank line shifts together (on 17 Aug
   2026 the west bank median moved 75 m toward the river and back on the next
   pass). Land does not do that; a different water level or radar threshold does.
   We remove, per pass and per bank, the median change of all segments, so what is
   left is movement of one segment relative to the rest of the bank.
2. Noise floor. After removing the common mode, the robust spread (1.4826 x MAD)
   of 12-day changes is the measurement noise of one interval. The smallest change
   we can call real at 95% is 1.96 x that spread.

Deterministic, tested, no AI.
"""
from __future__ import annotations

import math

import numpy as np

ROW_M = 50.0          # bank lines were drawn every 5 image rows of 10 m
SEG_ROWS = 10         # 10 rows of 50 m = one 500 m segment
MAX_JUMP_M = 400.0    # same rules as src/compute/bankline.segment_retreat
MAX_SPREAD_M = 150.0
MIN_ROWS = 6
MIN_PASSES = 5


def utm_epsg_for(lon: float, lat: float) -> int:
    zone = int(math.floor((lon + 180) / 6)) + 1
    return (32600 if lat >= 0 else 32700) + zone


def pick_grid_epsg(polygon_lonlat: list[list[float]], candidates: tuple[int, ...]) -> int:
    """The projected CRS in which a segment polygon is an axis-aligned rectangle (the radar grid's CRS)."""
    from pyproj import Transformer
    best, err = candidates[0], float("inf")
    for e in candidates:
        t = Transformer.from_crs(4326, e, always_xy=True)
        x, y = t.transform(*zip(*polygon_lonlat[:4]))
        skew = abs(y[0] - y[1]) + abs(x[1] - x[2]) + abs(y[2] - y[3]) + abs(x[3] - x[0])
        if skew < err:
            best, err = e, skew
    return best


def extreme_by_row(lines: list[list[tuple[float, float]]], side: str, origin_y: float,
                   row_m: float = ROW_M) -> dict[int, float]:
    """Outermost bank easting per row band: westmost point for the west bank, eastmost for the east."""
    out: dict[int, float] = {}
    pick = min if side == "west" else max
    for line in lines:
        for x, y in line:
            r = int(math.floor((y - origin_y) / row_m))
            out[r] = pick(out[r], x) if r in out else x
    return out


def segment_history(pos: list[dict[int, float]], side: str, s0: int, seg_rows: int = SEG_ROWS) -> list[float | None]:
    """
    Outward bank movement since the first pass (m, positive = into the land) for the
    segment whose first row band is s0, on every pass. None where the bank switched
    channel (|median| > MAX_JUMP_M or rows disagree by > MAX_SPREAD_M) or too few rows.
    """
    sign = -1.0 if side == "west" else 1.0
    d0 = pos[0]
    out: list[float | None] = []
    for d in pos:
        v = np.array([sign * (d[r] - d0[r]) for r in range(s0, s0 + seg_rows) if r in d and r in d0])
        if v.size < MIN_ROWS:
            out.append(None)
            continue
        med = float(np.median(v))
        spread = float(np.percentile(v, 75) - np.percentile(v, 25))
        out.append(None if abs(med) > MAX_JUMP_M or spread > MAX_SPREAD_M else round(med, 1))
    return out


def common_mode(histories: list[list[float | None]], sides: list[str]) -> dict[str, list[float]]:
    """Per bank side, the median change of all segments in each interval (m)."""
    h = np.array([[np.nan if v is None else v for v in r] for r in histories], dtype=float)
    d = np.diff(h, axis=1)
    out = {}
    for s in sorted(set(sides)):
        m = np.array([x == s for x in sides])
        with np.errstate(all="ignore"):
            c = np.nanmedian(d[m], axis=0) if m.any() else np.zeros(d.shape[1])
        out[s] = [0.0 if not np.isfinite(v) else round(float(v), 1) for v in c]
    return out


def remove_common_mode(history: list[float | None], cm: list[float]) -> list[float | None]:
    """History with the bank-wide shift of every interval taken out (cumulative)."""
    shift = np.concatenate([[0.0], np.cumsum(cm)])
    return [None if v is None else round(v - float(shift[i]), 1) for i, v in enumerate(history)]


def interval_changes(histories: list[list[float | None]]) -> np.ndarray:
    h = np.array([[np.nan if v is None else v for v in r] for r in histories], dtype=float)
    return np.diff(h, axis=1)


def noise_floor(changes: np.ndarray) -> dict:
    """Robust noise of one interval's change and the smallest change detectable at 95%."""
    a = changes[np.isfinite(changes)]
    if a.size == 0:
        return {"n": 0}
    sigma = 1.4826 * float(np.median(np.abs(a - np.median(a))))
    return {"n": int(a.size), "sigma_m": round(sigma, 1), "detectable_95_m": round(1.96 * sigma, 1),
            "abs_change_percentiles_m": {str(p): round(float(np.percentile(np.abs(a), p)), 1) for p in (50, 75, 90, 95)}}


def build(bank_features: list[dict], segment_features: list[dict], n_passes: int) -> dict:
    """
    Full-bank panel from bank-line and segment GeoJSON features.
    Returns segments (id, side, centre, raw and corrected histories), the common mode and the noise floor.
    """
    from pyproj import Transformer
    poly = segment_features[0]["geometry"]["coordinates"][0]
    lon0, lat0 = poly[0]
    z = utm_epsg_for(lon0, lat0)
    epsg = pick_grid_epsg(poly, (z - 1, z, z + 1))
    to_xy = Transformer.from_crs(4326, epsg, always_xy=True)
    to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)
    _, ys = to_xy.transform(*zip(*poly[:4]))
    origin_y = min(ys) % (ROW_M * SEG_ROWS)

    lines: dict[tuple[int, str], list] = {}
    for f in bank_features:
        p = f["properties"]
        x, y = to_xy.transform(*zip(*f["geometry"]["coordinates"]))
        lines.setdefault((p["pass"], p["side"]), []).append(list(zip(x, y)))
    pos = {s: [extreme_by_row(lines.get((k, s), []), s, origin_y) for k in range(n_passes)] for s in ("west", "east")}

    # map existing map stretches (C###) to (side, first row band)
    known = {}
    for f in segment_features:
        _, ys = to_xy.transform(*zip(*f["geometry"]["coordinates"][0][:4]))
        known[(f["properties"]["side"], int(round((min(ys) - origin_y) / ROW_M)))] = f["properties"]["id"]

    segs = []
    for side in ("west", "east"):
        rows = sorted(set(r for d in pos[side] for r in d))
        if not rows:
            continue
        start = rows[0] - rows[0] % SEG_ROWS
        for s0 in range(rows[-1] - rows[-1] % SEG_ROWS, start - 1, -SEG_ROWS):  # north to south
            h = segment_history(pos[side], side, s0)
            if sum(v is not None for v in h) < MIN_PASSES:
                continue
            xs = [pos[side][0].get(r) for r in range(s0, s0 + SEG_ROWS) if pos[side][0].get(r) is not None]
            yc = origin_y + (s0 + SEG_ROWS / 2) * ROW_M
            lon, lat = to_ll.transform(float(np.median(xs)) if xs else 0.0, yc)
            segs.append({"side": side, "s0": s0, "centre": [round(lon, 5), round(lat, 5)], "history_m": h,
                         "map_id": known.get((side, s0)), "source": "rebuilt from bank lines"})
    # map stretches the rebuild could not follow (bank line switched channel on too many
    # passes at 50 m row resolution) keep their own measured history from the radar engine
    have = {s["map_id"] for s in segs if s["map_id"]}
    for (side, s0), mid in known.items():
        if mid in have:
            continue
        f = next(x for x in segment_features if x["properties"]["id"] == mid)
        h = f["properties"].get("history_m") or []
        if len(h) == n_passes and sum(v is not None for v in h) >= 3:
            segs.append({"side": side, "s0": s0, "centre": f["properties"].get("centre"), "history_m": h,
                         "map_id": mid, "source": "radar engine segment (rebuild skipped)"})
    for side in ("west", "east"):
        i = 0
        for s in segs:
            if s["side"] == side and not s["map_id"]:
                i += 1
                s["id"] = f"{side[0].upper()}{i:03d}"
            elif s["side"] == side:
                s["id"] = s["map_id"]

    sides = [s["side"] for s in segs]
    cm = common_mode([s["history_m"] for s in segs], sides)
    for s in segs:
        s["corrected_m"] = remove_common_mode(s["history_m"], cm[s["side"]])
    raw_noise = noise_floor(interval_changes([s["history_m"] for s in segs]))
    corr_noise = noise_floor(interval_changes([s["corrected_m"] for s in segs]))
    return {"epsg": epsg, "segments": segs, "common_mode_m": cm,
            "noise_raw": raw_noise, "noise": corr_noise}
