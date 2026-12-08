"""
Erosion-hazard model v2: which 500 m of bank will lose new land in the coming weeks.

What changed from v1 (src/compute/hazard.py) and why
-----------------------------------------------------
v1 trained on the 38 map stretches (picked because they moved) and labelled
"the bank line moved >= 30 m inland by the next pass". Two problems showed up
when we tested it on the whole bank (src/compute/bankpanel.py):

* The bank line has measurement noise (about 14 m per 12-day interval) and a
  bank-wide shift on some passes (17 Aug 2026: -75 m on the west bank, then +95 m).
  Most late-season "moves >= 30 m" were the line coming back after that dip, not
  new land lost. A model can predict a bounce-back very well; it is not erosion.
* Stretches picked because they moved make every score look better.

v2 therefore
1. uses every 500 m of both outer banks (about 260 segments),
2. removes the bank-wide shift of each pass (common mode),
3. labels erosion as NEW land: the confirmed bank position at the end (the
   smaller of the last two passes, the same "land that stays lost" rule as the
   season map) is at least ADVANCE_M further inland than the furthest the bank
   had reached when the warning was issued,
4. scores every model with spatial cross-validation: the bank is cut into 5 km
   blocks and each block is predicted by a model that never saw it,
5. ships a small logistic model on three physical signals (land lost so far,
   trend, land lost by the neighbours) and keeps gradient-boosted trees as a
   challenger that is promoted only if it wins on held-out blocks,
6. reports the decision metric authorities need: if you can watch only the top
   X% of the bank, what share of the new land loss falls inside your watch list.

The probabilities come from a statistical model fitted to one monsoon (2026,
eight NISAR passes). They rank the bank well; they are not yet precise
percentages, and the output says so.
"""
from __future__ import annotations

import math
from datetime import date

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from src.compute.forecast import theil_sen

ADVANCE_M = 30.0
SEED = 7
ISSUE_PASSES = (2, 3)      # warning issued at these passes (2 earlier intervals needed), outcome at the end of the season
END_PASSES = 2             # confirmed end position = smaller of the last two passes
BLOCK_SEGMENTS = 10        # 10 x 500 m = 5 km spatial blocks for cross-validation
N_FOLDS = 5
WATCH_SHARES = (0.1, 0.2, 0.3)
HORIZON_TEXT = "before the end of the monsoon season (about 60 to 85 days ahead in the test)"

FEATURES = [
    ("lost_so_far_m", "land lost so far this season, furthest bank position (m)"),
    ("trend_m_per_12d", "trend of the bank so far (m per 12 days, Theil-Sen)"),
    ("neighbours_lost_m", "land lost so far by the 2 km of bank either side (m)"),
]
LABELS = dict(FEATURES)
# Candidate inputs for the shipped model, scored with the same spatial test; the best
# AUC wins and ties go to the smaller set. The table is published with the result.
FEATURE_SETS = (
    ("lost_so_far_m",),
    ("lost_so_far_m", "neighbours_lost_m"),
    ("lost_so_far_m", "trend_m_per_12d"),
    ("lost_so_far_m", "trend_m_per_12d", "neighbours_lost_m"),
)
CHALLENGER = [
    ("position_m", "bank position now (m)"),
    ("last_change_m", "change in the last interval (m)"),
    ("prev_change_m", "change in the interval before (m)"),
    ("trend_m_per_12d", "trend so far (m per 12 days)"),
    ("lost_so_far_m", "land lost so far (m)"),
    ("neighbours_position_m", "neighbours' bank position (m)"),
    ("bay_m", "how far this segment sits behind its neighbours (m)"),
    ("neighbours_last_change_m", "neighbours' change in the last interval (m)"),
    ("neighbours_lost_m", "neighbours' land lost so far (m)"),
    ("east_bank", "east bank (1) or west bank (0)"),
]


def _days(dates: list[str]) -> list[int]:
    d0 = date.fromisoformat(dates[0])
    return [(date.fromisoformat(d) - d0).days for d in dates]


def _neighbours(index: dict, seg: dict, key: str, k: int, fn) -> float:
    vals = []
    for d in (-20, -10, 10, 20):  # 1 km and 2 km either side (row bands of 50 m)
        o = index.get((seg["side"], seg["s0"] + d))
        if o is None:
            continue
        h = o[key]
        if sum(v is not None for v in h[: k + 1]) >= 3:
            vals.append(fn(h, k))
    return float(np.mean(vals)) if vals else 0.0


def segment_features(seg: dict, index: dict, dates: list[str], k: int, key: str = "corrected_m") -> dict | None:
    """
    Feature values for one segment at pass k. Passes where the bank line switched channel
    are skipped; at least 3 measured passes up to k are needed, including k or k-1.
    """
    h = seg[key]
    t_all = _days(dates)
    pts = [(t_all[i], h[i], i) for i in range(k + 1) if h[i] is not None]
    if k < 2 or len(pts) < 3 or pts[-1][2] < k - 1:
        return None
    t, v = [p[0] for p in pts], [p[1] for p in pts]
    rate = theil_sen(t, v)["slope"] * 12
    now = v[-1]

    def _nb_pos(hh, kk):
        m = [x for x in hh[: kk + 1] if x is not None]
        return m[-1]

    def _nb_lost(hh, kk):
        return max(x for x in hh[: kk + 1] if x is not None)

    def _nb_last(hh, kk):
        m = [x for x in hh[: kk + 1] if x is not None]
        return m[-1] - m[-2]

    nb_pos = _neighbours(index, seg, key, k, _nb_pos)
    return {
        "position_m": now, "last_change_m": v[-1] - v[-2], "prev_change_m": v[-2] - v[-3],
        "trend_m_per_12d": rate, "lost_so_far_m": max(v),
        "neighbours_position_m": nb_pos, "bay_m": now - nb_pos,
        "neighbours_last_change_m": _neighbours(index, seg, key, k, _nb_last),
        "neighbours_lost_m": _neighbours(index, seg, key, k, _nb_lost),
        "east_bank": 1.0 if seg["side"] == "east" else 0.0,
    }


def _one(name: str, v: float) -> float:
    if name == "trend_m_per_12d":
        return float(np.clip(v, -50, 150))
    return math.log1p(max(v, 0.0))  # land lost has a long right tail


def _transform(f: dict, names: tuple[str, ...]) -> list[float]:
    """Model inputs: log of land lost (own and neighbours'), clipped trend."""
    return [_one(n, f[n]) for n in names]


def build_rows(segs: list[dict], dates: list[str], issues=ISSUE_PASSES, key: str = "corrected_m") -> list[dict]:
    """One row per segment and warning pass; label = new land lost >= ADVANCE_M by the end."""
    index = {(s["side"], s["s0"]): s for s in segs}
    n = len(dates)
    rows = []
    for k in issues:
        for s in segs:
            h = s[key]
            tail = h[n - END_PASSES:]
            if any(v is None for v in tail):
                continue
            f = segment_features(s, index, dates, k, key)
            if f is None:
                continue
            end = min(tail)
            rows.append({"id": s["id"], "k": k, "block": s["s0"] // (10 * BLOCK_SEGMENTS) * 2 + (s["side"] == "east"),
                         "f": f, "y": int(end - f["lost_so_far_m"] >= ADVANCE_M),
                         "new_land_m": round(end - f["lost_so_far_m"], 1)})
    return rows


def ship_model():
    return make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=2000))


def challenger_model():
    return HistGradientBoostingClassifier(max_depth=2, max_iter=100, learning_rate=0.05, min_samples_leaf=10,
                                          l2_regularization=1.0, random_state=SEED)


def _matrix(rows: list[dict], which: str, names: tuple[str, ...] = FEATURE_SETS[-1]) -> np.ndarray:
    if which == "ship":
        return np.array([_transform(r["f"], names) for r in rows])
    return np.array([[r["f"][n] for n, _ in CHALLENGER] for r in rows])


def out_of_block(rows: list[dict], which: str, y: np.ndarray | None = None,
                 names: tuple[str, ...] = FEATURE_SETS[-1]) -> np.ndarray:
    """Out-of-fold probabilities with spatial blocks (a block is never in its own training set)."""
    x = _matrix(rows, which, names)
    y = np.array([r["y"] for r in rows]) if y is None else y
    g = np.array([r["block"] for r in rows])
    p = np.zeros(len(rows))
    for tr, te in GroupKFold(n_splits=N_FOLDS).split(x, y, g):
        if len(set(y[tr].tolist())) < 2:
            p[te] = y[tr].mean()
            continue
        m = ship_model() if which == "ship" else challenger_model()
        m.fit(x[tr], y[tr])
        p[te] = m.predict_proba(x[te])[:, 1]
    return p


def watch_capture(y: np.ndarray, score: np.ndarray, share: float) -> dict:
    """Flag the top `share` of segments by score; precision, recall (= share of losses caught) and F1."""
    n = len(y)
    k = max(1, int(round(share * n)))
    order = np.lexsort((np.arange(n), -score))[:k]
    flag = np.zeros(n, bool)
    flag[order] = True
    tp = int((flag & (y == 1)).sum())
    pos = int(y.sum())
    prec = tp / k
    rec = tp / pos if pos else 0.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return {"share": share, "flagged": k, "caught": tp, "losses": pos,
            "precision": round(prec, 3), "recall": round(rec, 3), "f1": round(f1, 3)}


def scores(y: np.ndarray, s: np.ndarray, is_probability: bool) -> dict:
    out = {"n": int(len(y)), "positives": int(y.sum()),
           "auc": round(float(roc_auc_score(y, s)), 3) if len(set(s.tolist())) > 1 else 0.5,
           "average_precision": round(float(average_precision_score(y, s)), 3),
           "brier": round(float(brier_score_loss(y, s)), 4) if is_probability else None}
    w = watch_capture(y, s, 0.2)
    out.update({"precision": w["precision"], "recall": w["recall"], "f1": w["f1"], "at": "top 20% of bank flagged"})
    out["watch"] = [watch_capture(y, s, q) for q in WATCH_SHARES]
    return out


def bootstrap_ci(y: np.ndarray, s: np.ndarray, n: int = 1000, seed: int = SEED) -> dict:
    rng = np.random.default_rng(seed)
    auc, ap, cap = [], [], []
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        if 0 < y[i].sum() < len(i):
            auc.append(roc_auc_score(y[i], s[i]))
            ap.append(average_precision_score(y[i], s[i]))
            cap.append(watch_capture(y[i], s[i], 0.2)["recall"])
    f = lambda a: [round(float(np.percentile(a, 2.5)), 3), round(float(np.percentile(a, 97.5)), 3)]
    return {"auc_95": f(auc), "average_precision_95": f(ap), "recall_top20_95": f(cap), "resamples": len(auc)}


def permutation_p(rows: list[dict], observed_auc: float, names: tuple[str, ...], n: int = 200,
                  seed: int = SEED) -> float:
    """Share of label shuffles (refit each time, same spatial folds) that reach the observed AUC."""
    rng = np.random.default_rng(seed)
    y = np.array([r["y"] for r in rows])
    hits = 0
    for _ in range(n):
        yp = rng.permutation(y)
        p = out_of_block(rows, "ship", yp, names)
        if len(set(p.tolist())) > 1 and roc_auc_score(yp, p) >= observed_auc:
            hits += 1
    return round((hits + 1) / (n + 1), 4)


def calibration(y: np.ndarray, p: np.ndarray, bins=(0, 0.02, 0.05, 0.1, 0.2, 1.0)) -> list[dict]:
    out = []
    for lo, hi in zip(bins[:-1], bins[1:]):
        m = (p >= lo) & (p < hi if hi < 1 else p <= hi)
        if m.any():
            out.append({"from": lo, "to": hi, "n": int(m.sum()), "mean_p": round(float(p[m].mean()), 3),
                        "observed": round(float(y[m].mean()), 3)})
    return out


def select_features(rows: list[dict]) -> tuple[tuple[str, ...], list[dict]]:
    y = np.array([r["y"] for r in rows])
    table = []
    for names in FEATURE_SETS:
        p = out_of_block(rows, "ship", None, names)
        table.append({"features": list(names), "auc": round(float(roc_auc_score(y, p)), 3),
                      "brier": round(float(brier_score_loss(y, p)), 4)})
    best = max(range(len(table)), key=lambda i: (table[i]["auc"], -len(FEATURE_SETS[i])))
    for i, t in enumerate(table):
        t["chosen"] = i == best
    return FEATURE_SETS[best], table


def evaluate(rows: list[dict], permutations: int = 200) -> dict:
    y = np.array([r["y"] for r in rows])
    names, table = select_features(rows)
    ship = out_of_block(rows, "ship", None, names)
    chal = out_of_block(rows, "challenger")
    lost = np.array([r["f"]["lost_so_far_m"] for r in rows])
    trend = np.array([r["f"]["trend_m_per_12d"] for r in rows])
    g = np.array([r["block"] for r in rows])
    base = np.zeros(len(rows))
    for tr, te in GroupKFold(n_splits=N_FOLDS).split(base, y, g):
        base[te] = y[tr].mean()
    models = {
        "logistic": scores(y, ship, True),
        "gboost": scores(y, chal, True),
        "base_rate": {**scores(y, base, True), "auc": 0.5},
        "lost_so_far": scores(y, lost, False),
        "trend": scores(y, trend, False),
    }
    learned = {k: models[k] for k in ("logistic", "gboost")}
    best = max(learned, key=lambda k: (learned[k]["auc"], -learned[k]["brier"]))
    return {
        "method": f"Spatial cross-validation, {N_FOLDS} folds of 5 km bank blocks; warnings issued at passes "
                  f"{list(ISSUE_PASSES)}, outcome = new land lost >= {ADVANCE_M:g} m {HORIZON_TEXT}",
        "models": models, "best": best,
        "shipped": "logistic", "challenger": "gboost",
        "challenger_promoted": best == "gboost" and models["gboost"]["brier"] < models["logistic"]["brier"],
        "features_chosen": list(names), "feature_selection": table,
        "ci": bootstrap_ci(y, ship),
        "permutation_p": permutation_p(rows, models["logistic"]["auc"], names, permutations),
        "calibration": calibration(y, ship),
        "by_issue_pass": {str(k): {"n": int(sum(r["k"] == k for r in rows)),
                                    "positives": int(sum(r["y"] for r in rows if r["k"] == k))}
                          for k in ISSUE_PASSES},
    }


def drivers(model, x: np.ndarray, f: dict, background: np.ndarray, names: tuple[str, ...]) -> list[dict]:
    """Effect of each signal: probability change when it is set to the training median."""
    base = float(model.predict_proba(x[None, :])[0, 1])
    med = np.median(background, axis=0)
    out = []
    for j, name in enumerate(names):
        label = LABELS[name]
        z = x.copy()
        z[j] = med[j]
        out.append({"feature": name, "label": label, "value": round(float(f[name]), 1),
                    "effect": round(base - float(model.predict_proba(z[None, :])[0, 1]), 3)})
    return sorted(out, key=lambda d: -abs(d["effect"]))


def train_and_predict(segs: list[dict], dates: list[str], map_levels: dict[str, str] | None = None,
                      permutations: int = 200) -> dict:
    """Evaluate, fit the shipped model on every row, and score every segment at the latest pass."""
    rows = build_rows(segs, dates)
    if sum(r["y"] for r in rows) < 5:
        raise ValueError("fewer than 5 segments lost new land; not enough to fit a model")
    ev = evaluate(rows, permutations)
    names = tuple(ev["features_chosen"])
    x_all = _matrix(rows, "ship", names)
    y_all = np.array([r["y"] for r in rows])
    model = ship_model().fit(x_all, y_all)
    coef = model.named_steps["logisticregression"].coef_[0]

    index = {(s["side"], s["s0"]): s for s in segs}
    k = len(dates) - 1
    preds = []
    for s in segs:
        f = segment_features(s, index, dates, k)
        if f is None:
            preds.append({"id": s["id"], "side": s["side"], "centre": s["centre"], "p": None})
            continue
        x = np.array(_transform(f, names))
        p = round(float(model.predict_proba(x[None, :])[0, 1]), 3)
        preds.append({"id": s["id"], "side": s["side"], "centre": s["centre"], "p": p,
                      "lost_so_far_m": round(f["lost_so_far_m"], 1), "trend_m_per_12d": round(f["trend_m_per_12d"], 1),
                      "drivers": drivers(model, x, f, x_all, names)})
    ranked = sorted([q for q in preds if q["p"] is not None], key=lambda q: -q["p"])
    for i, q in enumerate(ranked):
        q["rank"] = i + 1
        q["watch"] = "top10" if i < 0.1 * len(ranked) else "top20" if i < 0.2 * len(ranked) else None

    map_levels = map_levels or {}
    stretches = []
    for q in preds:
        if q["id"] in map_levels:
            sc = None if q["p"] is None else {"p": q["p"], "drivers": q["drivers"]}
            stretches.append({"id": q["id"], "level": map_levels[q["id"]],
                              "scenarios": None if sc is None else {"river_rising": sc, "river_not_rising": sc}})

    m = ev["models"]
    return {
        "version": 2,
        "label": f"P(at least {ADVANCE_M:g} m of new land lost {HORIZON_TEXT.split(' (')[0]})",
        "model": "logistic",
        "model_text": "Logistic regression on physical signals chosen by spatial cross-validation; "
                      "gradient-boosted trees kept as a challenger",
        "coefficients": {n: round(float(c), 3) for n, c in zip(names, coef)},
        "n_rows": len(rows), "n_segments": len(segs), "base_rate": round(float(y_all.mean()), 3),
        "features": [{"name": n, "label": LABELS[n]} for n in names],
        "challenger_features": [{"name": n, "label": lab} for n, lab in CHALLENGER],
        "evaluation": ev,
        # v1-compatible summary used by the web app, the assistant and the MCP server
        "backtest": {"tested_passes": list(ISSUE_PASSES), "best": ev["best"],
                     "models": {kk: {kx: v[kx] for kx in ("n", "positives", "brier", "auc", "precision", "recall", "f1",
                                                          "average_precision")}
                                for kk, v in m.items()}},
        "backtest_without_outlook": None,
        "learned_beats_baselines": m["logistic"]["auc"] > max(m["base_rate"]["auc"], m["trend"]["auc"]),
        "beats_simple_rules": {"lost_so_far": m["logistic"]["auc"] >= m["lost_so_far"]["auc"],
                               "trend": m["logistic"]["auc"] >= m["trend"]["auc"]},
        "from_pass": dates[k], "segments": preds, "stretches": stretches,
        "limits": [
            "One monsoon (2026), eight NISAR passes; few segments lost new land after mid-July, so the 95% intervals are wide.",
            "Probabilities rank the bank; read them as relative risk, not exact chances.",
            "The bank line follows the waterline; bank-wide shifts are removed, local water-level effects are not.",
            "More seasons (NISAR 2027, Sentinel-1 since 2016) are the way to a stronger learned model; the challenger is re-scored on every new pass.",
        ],
    }
