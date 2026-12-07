"""
Embankment Guard outputs: embankments.json and embankments.geojson for the web app.

    python tools/fetch_embankments.py          # data/embankments.geojson (OSM, or your own drawing)
    python tools/fetch_gunw.py --stack DIR     # optional: data/gunw_stack.npz (NISAR interferograms)
    python -m src.pipeline.export_embankments

Engine A (always): setback from the moving river bank, closing speed, days to contact.
Engine B (when data/gunw_stack.npz exists): settlement in mm/yr per section from SBAS.
Without embankment geometry the output says so and lists the steps; nothing is invented.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np

from src.compute import embankment as em
from src.compute import insar

ROOT = Path(__file__).resolve().parents[2]


def _load(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def settlement(stack_path: Path, sections: list[dict], epsg: int) -> dict:
    from pyproj import Transformer
    z = np.load(stack_path, allow_pickle=False)
    pairs_txt = [tuple(p) for p in z["pairs"].tolist()]
    dates = sorted({d for p in pairs_txt for d in p})
    t = np.array([(date(int(d[:4]), int(d[4:6]), int(d[6:])) - date(int(dates[0][:4]), int(dates[0][4:6]),
                                                                      int(dates[0][6:]))).days for d in dates], float)
    pairs = [(dates.index(a), dates.index(b)) for a, b in pairs_txt]
    disp = insar.sbas(insar.phase_to_mm(z["phase"]), pairs, t)
    disp = insar.mask_low_coherence(disp, z["coherence"])
    vel = insar.velocity_mm_yr(disp, t)
    x, y = z["x"], z["y"]
    to_xy = Transformer.from_crs(4326, int(z["epsg"]), always_xy=True)
    rates = []
    for s in sections:
        cx, cy = to_xy.transform(*s["centre"])
        ix = np.abs(x - cx) <= em.SECTION_M / 2
        iy = np.abs(y - cy) <= 60
        v = vel[np.ix_(iy, ix)]
        v = v[np.isfinite(v)]
        rates.append(round(float(np.median(v)), 1) if v.size >= 5 else None)
    by_emb: dict[str, list[int]] = {}
    for i, s in enumerate(sections):
        by_emb.setdefault(s["embankment"], []).append(i)
    for idx in by_emb.values():
        for a in insar.section_anomaly([rates[i] for i in idx]):
            s = sections[idx[a["i"]]]
            s["settlement_mm_yr"] = a["rate"]
            s["settlement_neighbours_mm_yr"] = a["neighbours"]
            s["settlement_status"] = a["status"]
    return {"interferograms": len(pairs), "dates": dates, "method": "SBAS least squares (Berardino et al. 2002), "
            f"coherence >= {insar.MIN_COHERENCE}, NISAR L-band wavelength {insar.NISAR_L_WAVELENGTH_M} m"}


def main() -> None:
    data, raw = ROOT / "webapp" / "public" / "data", ROOT / "data"
    emb = _load(raw / "embankments.geojson")
    man = _load(data / "manifest.json")
    panel = _load(data / "bankpanel.json")
    hazard = _load(data / "hazard.json")
    banks = _load(data / "banklines.geojson")["features"]
    homes = [f["geometry"]["coordinates"] for f in (_load(data / "homes.geojson") or {"features": []})["features"]]
    dates = [p["date"] for p in man["passes"]]
    base = {"generated": date.today().isoformat(), "status": "PROVISIONAL", "dates": dates,
            "events": "GT006 and GT017 in ground_truth/events.csv (Chauhali embankment breaches, 2026)"}
    if not emb or not emb.get("features"):
        out = {**base, "ready": False, "sections": [], "counts": {},
               "steps": ["python tools/fetch_embankments.py  (OpenStreetMap; or draw the lines in geojson.io and save "
                         "data/embankments.geojson)", "python -m src.pipeline.export_embankments"]}
        (data / "embankments.json").write_text(json.dumps(out))
        (data / "embankments.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": []}))
        print("embankments: no data/embankments.geojson yet; wrote an empty embankments.json with the steps")
        return
    g = em.guard(emb["features"], banks, dates, hazard.get("segments", []), panel["noise"]["sigma_m"],
                 panel["epsg"], homes)
    out = {**base, "ready": True, "source": sorted({(f.get("properties") or {}).get("source") or "user drawing"
                                                     for f in emb["features"]}),
           "embankments": len(emb["features"]), "sections": g["sections"], "counts": g["counts"],
           "section_m": g["section_m"], "rules": g["rules"], "detectable_change_m": g["detectable_change_m"],
           "settlement": None}
    stack = raw / "gunw_stack.npz"
    if stack.exists():
        out["settlement"] = settlement(stack, out["sections"], panel["epsg"])
    feats = g["geojson"]["features"]
    by_id = {s["id"]: s for s in out["sections"]}
    for f in feats:
        s = by_id[f["properties"]["id"]]
        f["properties"].update({"days": s["days_to_contact"], "closing": s["closing_m_per_12d"],
                                "settle": s.get("settlement_status")})
    (data / "embankments.json").write_text(json.dumps(out))
    (data / "embankments.geojson").write_text(json.dumps(g["geojson"]))
    print(f"embankments: {len(out['sections'])} sections of {g['section_m']:g} m, {g['counts']}"
          + (f", settlement from {out['settlement']['interferograms']} interferograms" if out["settlement"] else ""))


if __name__ == "__main__":
    main()
