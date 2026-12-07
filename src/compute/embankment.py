"""
Embankment Guard, engine A: how close is the river to each embankment, and how fast is it coming?

An embankment fails from the river side long before it overtops: the outer bank
migrates toward it, the toe is undercut, a section slides. The erosion engine
already measures the outer bank on every NISAR pass, so for every 250 m section of
an embankment we measure:

  setback_m       distance from the section to the nearest outer bank line, on every
                  pass; "now" is the larger of the last two passes (confirmed)
  closing_m_per_12d   Theil-Sen trend of the setback (negative = river approaching)
  days_to_contact setback / closing speed, when the river is approaching
  bank_p          hazard of the bank segment in front (hazard v2, new land lost)

Status rules (fixed, tested):
  red    setback <= RED_M, or the river is approaching and would reach the section
         within RED_DAYS
  amber  setback <= AMBER_M, or approaching and would reach it within AMBER_DAYS,
         or the bank in front is on the hazard watch list
  green  otherwise
A change smaller than the bank-line noise floor (bankpanel.noise) is not called a trend.

Engine B (src/compute/insar.py) adds millimetre settlement from NISAR interferometry
when the interferogram stack is processed. Deterministic, no AI.
"""
from __future__ import annotations

import math

import numpy as np

from src.compute.forecast import theil_sen

SECTION_M = 250.0
RED_M, AMBER_M = 100.0, 300.0
RED_DAYS, AMBER_DAYS = 60, 180
MAX_SEARCH_M = 3000.0


def _project(lines_ll: list[list[list[float]]], to_xy) -> list[np.ndarray]:
    out = []
    for line in lines_ll:
        if len(line) < 2:
            continue
        x, y = to_xy.transform([p[0] for p in line], [p[1] for p in line])
        out.append(np.column_stack([x, y]))
    return out


def sections(line_xy: np.ndarray, length_m: float = SECTION_M) -> list[dict]:
    """Cut a polyline into sections of length_m; returns centre point and direction of each."""
    seg = np.diff(line_xy, axis=0)
    seg_len = np.hypot(seg[:, 0], seg[:, 1])
    cum = np.concatenate([[0.0], np.cumsum(seg_len)])
    total = cum[-1]
    out = []
    n = max(1, int(total // length_m))
    for i in range(n):
        s = (i + 0.5) * total / n
        j = min(int(np.searchsorted(cum, s, side="right") - 1), len(seg) - 1)
        f = (s - cum[j]) / seg_len[j] if seg_len[j] else 0.0
        pt = line_xy[j] + f * seg[j]
        d = seg[j] / seg_len[j] if seg_len[j] else np.array([0.0, 1.0])
        out.append({"i": i, "xy": pt, "dir": d, "from_m": round(i * total / n, 1), "to_m": round((i + 1) * total / n, 1)})
    return out


def point_to_lines(pt: np.ndarray, lines: list[np.ndarray]) -> tuple[float, np.ndarray | None]:
    """Shortest distance from a point to a set of polylines, and the nearest point."""
    best, near = math.inf, None
    for ln in lines:
        a, b = ln[:-1], ln[1:]
        ab = b - a
        L2 = (ab ** 2).sum(axis=1)
        L2[L2 == 0] = 1e-9
        t = np.clip(((pt - a) * ab).sum(axis=1) / L2, 0, 1)
        proj = a + ab * t[:, None]
        d = np.hypot(*(proj - pt).T)
        k = int(np.argmin(d))
        if d[k] < best:
            best, near = float(d[k]), proj[k]
    return best, near


def status(setback: float | None, closing: float | None, days: float | None, on_watch: bool) -> str:
    if setback is None:
        return "unknown"
    if setback <= RED_M or (days is not None and days <= RED_DAYS):
        return "red"
    if setback <= AMBER_M or (days is not None and days <= AMBER_DAYS) or on_watch:
        return "amber"
    return "green"


def guard(embankments: list[dict], bank_features: list[dict], dates: list[str], hazard_segments: list[dict],
          noise_sigma_m: float, epsg: int, homes_ll: list[list[float]] | None = None,
          section_m: float = SECTION_M) -> dict:
    """
    embankments: GeoJSON LineString features (name / osm id in properties).
    bank_features: bank-line features with properties pass, side.
    hazard_segments: hazard v2 segments (id, side, centre [lon, lat], p, watch).
    """
    from datetime import date as _d

    from pyproj import Transformer
    to_xy = Transformer.from_crs(4326, epsg, always_xy=True)
    to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)
    t_days = [(_d.fromisoformat(d) - _d.fromisoformat(dates[0])).days for d in dates]
    banks = {}
    for f in bank_features:
        p = f["properties"]
        banks.setdefault(p["pass"], []).append(f["geometry"]["coordinates"])
    banks_xy = {k: _project(v, to_xy) for k, v in banks.items()}
    hz = [s for s in hazard_segments if s.get("p") is not None and s.get("centre")]
    hz_xy = np.array(to_xy.transform([s["centre"][0] for s in hz], [s["centre"][1] for s in hz])).T if hz else np.zeros((0, 2))
    homes_xy = (np.array(to_xy.transform([h[0] for h in homes_ll], [h[1] for h in homes_ll])).T
                if homes_ll else np.zeros((0, 2)))
    detect = 1.96 * noise_sigma_m

    out_sections, feats = [], []
    for e_idx, feat in enumerate(embankments):
        geom = feat["geometry"]
        parts = [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"]
        name = (feat.get("properties") or {}).get("name") or f"Embankment {e_idx + 1}"
        for part in _project(parts, to_xy):
            for sc in sections(part, section_m):
                series, near_pts = [], []
                for k in range(len(dates)):
                    d, near = point_to_lines(sc["xy"], banks_xy.get(k, []))
                    ok = d <= MAX_SEARCH_M
                    series.append(round(d, 1) if ok else None)
                    near_pts.append(near if ok else None)
                pts = [(t_days[k], v) for k, v in enumerate(series) if v is not None]
                # confirmed setback: the larger of the last two measured passes (the river must hold
                # its position on two passes, the same "land that stays lost" rule as the season map)
                last_two = [v for v in series if v is not None][-2:]
                setback = max(last_two) if last_two else None
                latest = last_two[-1] if last_two else None
                closing = days = None
                if len(pts) >= 3:
                    slope = theil_sen([p[0] for p in pts], [p[1] for p in pts])["slope"]
                    change = slope * (pts[-1][0] - pts[0][0])
                    closing = round(slope * 12, 1)
                    if change <= -detect and slope < 0 and setback is not None:
                        days = round(setback / -slope)
                bank_p, bank_id, on_watch = None, None, False
                ref = next((p for p in reversed(near_pts) if p is not None), None)
                if ref is not None and len(hz_xy):
                    j = int(np.argmin(np.hypot(*(hz_xy - ref).T)))
                    if math.hypot(*(hz_xy[j] - ref)) <= 600:
                        bank_p, bank_id, on_watch = hz[j]["p"], hz[j]["id"], bool(hz[j].get("watch"))
                behind = 0
                if len(homes_xy) and setback is not None:
                    behind = int((np.hypot(*(homes_xy - sc["xy"]).T) <= 500).sum())
                st = status(setback, closing, days, on_watch)
                lon, lat = to_ll.transform(*sc["xy"])
                row = {"id": f"E{e_idx + 1:02d}-{sc['i'] + 1:03d}", "embankment": name, "from_m": sc["from_m"],
                       "to_m": sc["to_m"], "centre": [round(lon, 5), round(lat, 5)], "setback_m": series,
                       "setback_now_m": setback, "setback_latest_pass_m": latest, "closing_m_per_12d": closing, "days_to_contact": days,
                       "bank_segment": bank_id, "bank_p": bank_p, "homes_within_500m": behind, "status": st}
                out_sections.append(row)
                a = sc["xy"] - sc["dir"] * section_m / 2
                b = sc["xy"] + sc["dir"] * section_m / 2
                (la, pa), (lb, pb) = to_ll.transform(a[0], a[1]), to_ll.transform(b[0], b[1])
                feats.append({"type": "Feature", "properties": {"id": row["id"], "status": st, "setback": setback},
                              "geometry": {"type": "LineString", "coordinates": [[round(la, 6), round(pa, 6)],
                                                                                 [round(lb, 6), round(pb, 6)]]}})
    counts = {s: sum(1 for r in out_sections if r["status"] == s) for s in ("red", "amber", "green", "unknown")}
    return {"sections": out_sections, "geojson": {"type": "FeatureCollection", "features": feats},
            "counts": counts, "section_m": section_m, "detectable_change_m": round(detect, 1),
            "rules": {"red": f"setback <= {RED_M:g} m or contact within {RED_DAYS} days",
                      "amber": f"setback <= {AMBER_M:g} m, contact within {AMBER_DAYS} days, or the bank in front "
                               "is on the hazard watch list",
                      "trend": f"a closing trend counts only if the setback fell by more than {detect:.0f} m "
                               "(the 95% bank-line noise floor) over the season"}}
