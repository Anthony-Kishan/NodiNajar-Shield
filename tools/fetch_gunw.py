"""
NISAR interferograms (L2 GUNW) over the embankments, for Embankment Guard engine B.

    pip install asf_search h5py
    export EARTHDATA_USERNAME=... EARTHDATA_PASSWORD=...     # or ~/.netrc for urs.earthdata.nasa.gov
    python tools/fetch_gunw.py --list                        # what exists for track 69 / frame 14
    python tools/fetch_gunw.py --download --out cache/gunw   # download (large files)
    python tools/fetch_gunw.py --stack cache/gunw            # crop to the embankments, write data/gunw_stack.npz
    python -m src.pipeline.export_embankments                # adds settlement (mm/yr) per section

The HDF5 layout of NISAR GUNW products is read by dataset name (unwrappedPhase,
coherenceMagnitude, connectedComponents, and the x/y coordinate vectors), so
check one file with tools/inspect_h5.py first and adjust NAMES below if a
product version renames them.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
TRACK, FRAME = 69, 14
NAMES = {"phase": "unwrappedPhase", "coh": "coherenceMagnitude", "x": "xCoordinates", "y": "yCoordinates",
         "cc": "connectedComponents"}


def _search():
    import asf_search as asf
    return asf.search(platform="NISAR", processingLevel="GUNW", relativeOrbit=TRACK, frame=FRAME,
                      intersectsWith="POLYGON((89.60 24.00,89.92 24.00,89.92 24.72,89.60 24.72,89.60 24.00))")


def _find(f, leaf):
    hits = []
    f.visit(lambda n: hits.append(n) if n.split("/")[-1] == leaf else None)
    if not hits:
        raise KeyError(f"{leaf} not found; run tools/inspect_h5.py on the file")
    return f[sorted(hits, key=len)[0]]


def stack(folder: Path, pad_m: float = 600.0) -> Path:
    import h5py
    from pyproj import Transformer
    emb = json.loads((ROOT / "data" / "embankments.geojson").read_text())["features"]
    files = sorted(folder.glob("*.h5"))
    if not files:
        raise SystemExit(f"no .h5 files in {folder}")
    phases, cohs, pairs, dates = [], [], [], set()
    x = y = None
    for p in files:
        with h5py.File(p, "r") as f:
            ph = _find(f, NAMES["phase"])
            co = _find(f, NAMES["coh"])
            xs, ys = _find(f, NAMES["x"])[()], _find(f, NAMES["y"])[()]
            epsg = int(next((v for k, v in ph.parent.attrs.items() if "epsg" in k.lower()), 32646))
            if x is None:
                t = Transformer.from_crs(4326, epsg, always_xy=True)
                ex, ey = [], []
                for fe in emb:
                    a, b = t.transform(*zip(*fe["geometry"]["coordinates"]))
                    ex += list(a)
                    ey += list(b)
                cx = (xs >= min(ex) - pad_m) & (xs <= max(ex) + pad_m)
                cy = (ys >= min(ey) - pad_m) & (ys <= max(ey) + pad_m)
                x, y = xs[cx], ys[cy]
            phases.append(ph[()][np.ix_(cy, cx)])
            cohs.append(co[()][np.ix_(cy, cx)])
            d1, d2 = p.stem.split("_")[-4][:8], p.stem.split("_")[-3][:8]  # reference / secondary start dates
            pairs.append((d1, d2))
            dates.update([d1, d2])
    out = ROOT / "data" / "gunw_stack.npz"
    np.savez_compressed(out, phase=np.array(phases, np.float32), coherence=np.array(cohs, np.float32), x=x, y=y,
                        pairs=np.array(pairs), epsg=epsg)
    print(f"{len(files)} interferograms, {len(dates)} dates, grid {len(y)} x {len(x)} -> {out}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "cache" / "gunw"))
    ap.add_argument("--stack")
    a = ap.parse_args()
    if a.list or a.download:
        res = _search()
        for r in res:
            print(r.properties.get("fileID"), r.properties.get("startTime"))
        print(f"{len(res)} GUNW products")
        if a.download:
            import asf_search as asf
            sess = asf.ASFSession().auth_with_creds(os.environ["EARTHDATA_USERNAME"], os.environ["EARTHDATA_PASSWORD"])
            Path(a.out).mkdir(parents=True, exist_ok=True)
            res.download(path=a.out, session=sess)
    if a.stack:
        stack(Path(a.stack))


if __name__ == "__main__":
    main()
