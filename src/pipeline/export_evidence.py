"""
Evidence file for the Validation page, the docs and the assistant: validation.json.

    python -m src.pipeline.export_evidence   # after export_shield

Answers five questions with numbers computed here from pipeline outputs:
  1. Are the radar water maps right?          NISAR vs NASA OPERA DSWx-HLS, with the
                                              "everything is land" baseline and kappa.
  2. How noisy is the measured bank?          noise floor and bank-wide shifts (bankpanel.json).
  3. Does the model predict new land loss?    spatial cross-validation (hazard.json v2), and
                                              what v1 claimed vs what holds on the whole bank.
  4. Would it have warned before the news?    replay of the 2026 season: watch list issued on
                                              12 and 24 Jul (out-of-block probabilities only),
                                              checked against dated newspaper reports.
  5. Do the plans protect more people?        replay: crews placed on 12 Jul by each strategy,
                                              scored by the people on stretches that then lost
                                              new land; greedy vs exact optimum.
Deterministic; nothing here is written by a language model.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from src.compute import hazard_v2 as h2
from src.compute import planner as pl

ROOT = Path(__file__).resolve().parents[2]
LATENCY_DAYS = 7  # radar pass to published product, same as the news scorecard


def _load(p: Path):
    return json.loads(p.read_text()) if p.exists() else None


def water_metrics(by_date: dict) -> list[dict]:
    """Confusion-matrix metrics from the shares stored by tools/dswx_check.py."""
    out = []
    for d, r in by_date.items():
        dw, nw, found = r["dswx_water_pct"] / 100, r["nisar_water_pct"] / 100, r["dswx_water_found_by_nisar_pct"] / 100
        tp = dw * found
        fn = dw - tp
        fp = max(nw - tp, 0.0)
        tn = 1 - tp - fn - fp
        po = tp + tn
        pe = nw * dw + (1 - nw) * (1 - dw)
        prec = tp / nw if nw else 0.0
        rec = found
        out.append({
            "date": d, "pixels_compared": r["n_compared"],
            "cloud_or_partial_skipped": r["n_cloud_skipped"] + r["n_partial_skipped"],
            "agreement_pct": r["agreement_pct"],
            "all_land_baseline_pct": round((1 - dw) * 100, 1),
            "water_iou_pct": r["water_iou_pct"],
            "water_precision_pct": round(prec * 100, 1), "water_recall_pct": round(rec * 100, 1),
            "water_f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0,
            "kappa": round((po - pe) / (1 - pe), 3) if pe < 1 else None,
        })
    return out


def season_replay(segs: list[dict], dates: list[str], names: tuple[str, ...]) -> dict:
    """Out-of-block probability for every segment at each warning pass (the model never saw that block)."""
    rows = h2.build_rows(segs, dates)
    p = h2.out_of_block(rows, "ship", None, names)
    out = {}
    for k in h2.ISSUE_PASSES:
        idx = [i for i, r in enumerate(rows) if r["k"] == k]
        order = sorted(idx, key=lambda i: (-p[i], rows[i]["id"]))
        cut = max(1, round(0.2 * len(order)))
        watch = {rows[i]["id"] for i in order[:cut]}
        out[k] = {"date": dates[k], "n": len(idx), "watch_ids": sorted(watch),
                  "p": {rows[i]["id"]: round(float(p[i]), 3) for i in idx},
                  "lost_new_land": sorted(rows[i]["id"] for i in idx if rows[i]["y"] == 1),
                  "caught": sorted(rows[i]["id"] for i in idx if rows[i]["y"] == 1 and rows[i]["id"] in watch)}
    return out


def news_replay(replay: dict, scorecard: dict) -> list[dict]:
    """Would the v2 watch list have named the stretch before the newspaper reported the loss?"""
    out = []
    for e in scorecard.get("events", []):
        sid = e.get("stretch")
        if e["outcome"] not in ("warned", "late") or not sid:
            continue
        ev_date = date.fromisoformat(e["date"])
        first = None
        for k in sorted(replay):
            if sid in replay[k]["watch_ids"]:
                first = replay[k]["date"]
                break
        v1_flag = e.get("flag_date")
        row = {"event": e["id"], "place": e["meta"].get("place"), "event_date": e["date"], "stretch": sid,
               "source": e["meta"].get("source_name"), "url": e["meta"].get("source_url"),
               "detected_date": v1_flag, "detected_lead_days": e.get("lead_days"), "watch_from": first}
        if first:
            avail = date.fromisoformat(first) + timedelta(days=LATENCY_DAYS)
            row["watch_lead_days"] = (ev_date - avail).days
            row["watch_outcome"] = "warned" if row["watch_lead_days"] >= 0 else "late"
        else:
            row["watch_lead_days"], row["watch_outcome"] = None, "not on watch list"
        out.append(row)
    return out


def decision_replay(replay: dict, exposure: dict, bankpanel: dict, crews_list=(3, 5, 8)) -> dict:
    """Crews placed on the issue date by each strategy; scored by people on stretches that then lost new land."""
    k = min(replay)
    r = replay[k]
    people = {s["id"]: s["people_est"] for s in exposure["stretches"]}
    ids = sorted(i for i in people if i in r["p"])
    hist = {s["id"]: s["corrected_m"] for s in bankpanel["segments"]}

    def last_change(i):
        h = [v for v in hist.get(i, [])[: k + 1] if v is not None]
        return h[-1] - h[-2] if len(h) >= 2 else 0.0

    scores = {
        "nodinajar": {i: r["p"][i] * people[i] for i in ids},
        "latest_visible_loss": {i: last_change(i) for i in ids},
        "most_people": {i: float(people[i]) for i in ids},
    }
    lost = set(r["lost_new_land"])
    at_risk = sum(people[i] for i in ids if i in lost)
    res = {"issued": r["date"], "stretches_considered": len(ids), "people_on_stretches_that_lost_land": at_risk,
           "outcome": "people living on map stretches whose bank then lost at least 30 m of new land by 22 Sep",
           "by_crews": []}
    step = max(1, len(ids) // 8)
    spread = ids[::step]
    for n in crews_list:
        row = {"crews": n}
        for name, sc in scores.items():
            pick = sorted(ids, key=lambda i: (-sc[i], i))[:n]
            row[name] = sum(people[i] for i in pick if i in lost)
        row["even_spread"] = sum(people[i] for i in spread[:n] if i in lost)
        res["by_crews"].append(row)
    return res


def channel_width_test(data: Path, segs: list[dict], dates: list[str]) -> dict | None:
    """
    Tested and rejected signal: width of open water against the bank (main channel attacking
    the bank vs a char in between), from the radar water masks. Reported, not used.
    """
    try:
        from PIL import Image
        from pyproj import Transformer
        from sklearn.metrics import roc_auc_score

        from src.compute import bankpanel as bp
    except ImportError:
        return None
    man = _load(data / "manifest.json")
    banks = _load(data / "banklines.geojson")["features"]
    segf = _load(data / "segments.geojson")["features"]
    poly = segf[0]["geometry"]["coordinates"][0]
    epsg = bp.pick_grid_epsg(poly, (32645, 32646, 32647))
    t = Transformer.from_crs(4326, epsg, always_xy=True)
    xs, ys = t.transform(*zip(*man["corners"]))
    xmin, ymax = xs[0], ys[0]
    px = man["pixel_m"] * man["display_step"]
    masks = [np.array(Image.open(data / p["water"]))[..., 3] > 0 for p in man["passes"]]
    _, yy = t.transform(*zip(*poly[:4]))
    oy = min(yy) % 500
    lines: dict = {}
    for f in banks:
        q = f["properties"]
        x, y = t.transform(*zip(*f["geometry"]["coordinates"]))
        lines.setdefault((q["pass"], q["side"]), []).append(list(zip(x, y)))
    pos = {s: [bp.extreme_by_row(lines.get((k, s), []), s, oy) for k in range(len(dates))] for s in ("west", "east")}

    def width(k, side, s0):
        vals = []
        for r in range(s0, s0 + 10):
            xb = pos[side][k].get(r)
            if xb is None:
                continue
            row, col = int((ymax - (oy + (r + 0.5) * 50)) / px), int((xb - xmin) / px)
            w = masks[k]
            if not (0 <= row < w.shape[0] and 0 <= col < w.shape[1]):
                continue
            step, c, gap, n = (1 if side == "west" else -1), col, 0, 0
            for _ in range(400):
                c += step
                if not 0 <= c < w.shape[1]:
                    break
                if w[row, c]:
                    n, gap = n + 1, 0
                else:
                    gap += 1
                    if gap >= 3:
                        break
            vals.append(n * px)
        return float(np.median(vals)) if len(vals) >= 4 else None

    idx = {s["id"]: s for s in segs}
    yv, wv = [], []
    for r in h2.build_rows(segs, dates):
        s = idx[r["id"]]
        w = width(r["k"], s["side"], s["s0"])
        if w is not None:
            yv.append(r["y"])
            wv.append(w)
    yv, wv = np.array(yv), np.array(wv)
    if yv.sum() == 0:
        return None
    return {"signal": "width of open water against the bank (main channel at the bank)", "n": int(len(yv)),
            "positives": int(yv.sum()), "auc": round(float(roc_auc_score(yv, wv)), 3),
            "median_m_lost": float(np.median(wv[yv == 1])), "median_m_not_lost": float(np.median(wv[yv == 0])),
            "verdict": "not used: no better than chance on this season"}


def s2_summary(s2: dict | None) -> dict | None:
    """Sentinel-2 check without the per-segment rows; for the measurement check, agreement on large radar losses."""
    if not s2:
        return None
    out = {k: v for k, v in s2.items() if k != "rows"}
    if s2.get("check") == "measure":
        rows = [r for r in s2["rows"] if r.get("radar_m") is not None]
        big = [r for r in rows if r["radar_m"] >= 100]
        small = [r["move_corrected_m"] for r in rows if r["radar_m"] < 30]
        out["large_losses"] = {"radar_at_least_m": 100, "segments": len(big),
                               "optical_also_lost": sum(r["move_corrected_m"] >= 30 for r in big),
                               "optical_median_m": float(np.median([r["move_corrected_m"] for r in big])) if big else None,
                               "optical_median_where_radar_under_30_m": float(np.median(small)) if small else None}
    return out


def main() -> None:
    data, raw = ROOT / "webapp" / "public" / "data", ROOT / "data"
    hazard = _load(data / "hazard.json")
    v1 = _load(data / "hazard_v1.json")
    panel = _load(data / "bankpanel.json")
    pri = _load(data / "priorities.json")
    exposure = _load(data / "exposure.json")
    scorecard = _load(data / "scorecard.json") or {}
    dswx = _load(raw / "dswx_check_2026-11-13.json") or _load(data / "dswx_check.json")

    segs = [dict(s, map_id=None) for s in panel["segments"]]
    names = tuple(hazard["evaluation"]["features_chosen"])
    replay = season_replay(segs, panel["dates"], names)
    ev = hazard["evaluation"]
    m = ev["models"]
    v1b = v1["backtest"]["models"]

    rejected = []
    cw = channel_width_test(data, segs, panel["dates"])
    if cw:
        rejected.append(cw)
    rejected.append({"signal": "gradient-boosted trees on 10 signals (challenger)", "auc": m["gboost"]["auc"],
                     "verdict": "kept as challenger; promoted only if it beats the shipped model on held-out blocks"})
    out = {
        "generated": date.today().isoformat(),
        "rejected_signals": rejected,
        "second_sensor": {c: s2_summary(_load(raw / f"s2_{c}.json")) for c in ("measure", "forecast")},
        "status": "PROVISIONAL (NISAR 2026 data are provisional; one monsoon)",
        "water": {"reference": dswx.get("product") if dswx else None, "how": dswx.get("how") if dswx else None,
                  "grid": dswx.get("grid") if dswx else None,
                  "dates": water_metrics(dswx["by_date"]) if dswx else [],
                  "reading": "Overall agreement is high partly because most of the box is land: a map that says "
                             "'land everywhere' already scores the baseline shown. Water IoU, F1 and kappa are the "
                             "fair measures."},
        "bank_noise": {"sigma_m": panel["noise"]["sigma_m"], "detectable_95_m": panel["noise"]["detectable_95_m"],
                       "sigma_raw_m": panel["noise_raw"]["sigma_m"], "intervals": panel["noise"]["n"],
                       "percentiles_m": panel["noise"]["abs_change_percentiles_m"],
                       "common_mode_m": panel["common_mode_m"], "dates": panel["dates"],
                       "segments": len(panel["segments"]), "threshold_m": h2.ADVANCE_M},
        "model": {
            "label": hazard["label"], "method": ev["method"], "features": ev["features_chosen"],
            "feature_selection": ev["feature_selection"], "models": m, "ci": ev["ci"],
            "permutation_p": ev["permutation_p"], "calibration": ev["calibration"],
            "challenger_promoted": ev["challenger_promoted"], "limits": hazard["limits"],
            "v1_as_reported": {"rows": v1["n_rows"], "stretches": len(v1["stretches"]),
                               "auc": v1b["gboost"]["auc"], "brier": v1b["gboost"]["brier"],
                               "base_brier": v1b["base_rate"]["brier"],
                               "why_replaced": "Trained and tested on the 38 stretches picked because they moved, "
                                               "and most late-season 'moves' were the bank line returning after the "
                                               "17 Aug bank-wide shift. On the whole bank, with new land as the "
                                               "label, a 10-signal boosted model scores the AUC shown for gboost."},
        },
        "season_replay": {str(k): {kk: v for kk, v in r.items() if kk != "p"} for k, r in replay.items()},
        "news_replay": news_replay(replay, scorecard),
        "news_scorecard": scorecard.get("summary"),
        "decision_replay": decision_replay(replay, exposure, panel),
        "planner": {"comparison": pri.get("comparison"), "assumptions": pri.get("assumptions"),
                    "optimality_sweep": pri.get("optimality_sweep"),
                    "worst_greedy_share_of_optimal": min(
                        (r["greedy"] / r["optimal"] for r in pri.get("optimality_sweep", []) if r["optimal"]),
                        default=None)},
    }
    w = out["planner"]["worst_greedy_share_of_optimal"]
    if w is not None:
        out["planner"]["worst_greedy_share_of_optimal"] = round(w, 3)
    (data / "validation.json").write_text(json.dumps(out))
    print(json.dumps({"water": out["water"]["dates"], "noise": out["bank_noise"]["sigma_m"],
                      "news_replay": out["news_replay"], "decision": out["decision_replay"]["by_crews"],
                      "replay": {k: (v["caught"], v["lost_new_land"]) for k, v in out["season_replay"].items()},
                      "worst_greedy": out["planner"]["worst_greedy_share_of_optimal"]}, indent=1))


if __name__ == "__main__":
    main()
