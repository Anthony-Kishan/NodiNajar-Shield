"""Tests for Embankment Guard (setback engine and InSAR SBAS), the full-bank panel and hazard v2."""
import math

import numpy as np
import pytest

from src.compute import bankpanel as bp
from src.compute import embankment as em
from src.compute import hazard_v2 as h2
from src.compute import insar

DATES = ["2026-06-18", "2026-06-30", "2026-07-12", "2026-07-24", "2026-08-17", "2026-08-29", "2026-09-10", "2026-09-22"]


# ---------------- bank panel ----------------

def test_segment_history_and_jump_rule():
    pos = [{r: 1000.0 for r in range(10)}, {r: 950.0 for r in range(10)}, {r: 500.0 for r in range(10)}]
    h = bp.segment_history(pos, "west", 0)
    assert h == [0.0, 50.0, None]  # 500 m in one go is a channel switch, not erosion
    pos_e = [{r: 1000.0 for r in range(10)}, {r: 1040.0 for r in range(10)}]
    assert bp.segment_history(pos_e, "east", 0) == [0.0, 40.0]


def test_common_mode_removed_and_noise_floor():
    hs = [[0, 10, -60, 20], [0, 12, -55, 25], [0, 8, -70, 300]]
    cm = bp.common_mode(hs, ["west"] * 3)["west"]
    assert cm == [10.0, -70.0, 80.0]
    fixed = [bp.remove_common_mode(h, cm) for h in hs]
    assert fixed[2][-1] == 300 - 20  # the moving segment keeps its own movement
    assert max(abs(v) for v in fixed[0]) <= 5
    nf = bp.noise_floor(np.array([[1.0, -1.0, 2.0, -2.0, 0.0]]))
    assert nf["detectable_95_m"] == pytest.approx(1.96 * nf["sigma_m"], abs=0.11)


# ---------------- hazard v2 ----------------

def _seg(i, side, h):
    return {"id": f"S{i}", "side": side, "s0": i * 10, "centre": [89.7, 24.0 + i * 0.005], "history_m": h,
            "corrected_m": h, "map_id": None}


def test_label_is_new_land_not_bounce_back():
    # dips 80 m at pass 2 (measurement), comes back: no new land is lost
    bounce = _seg(0, "west", [0, 40, -40, 40, 40, 40, 40, 40])
    # keeps eroding after the warning
    erode = _seg(1, "west", [0, 20, 40, 60, 90, 110, 120, 125])
    rows = {(r["id"], r["k"]): r for r in h2.build_rows([bounce, erode], DATES)}
    assert rows[("S0", 2)]["y"] == 0
    assert rows[("S1", 2)]["y"] == 1 and rows[("S1", 2)]["new_land_m"] == pytest.approx(80.0)


def test_watch_capture_counts():
    y = np.array([1, 0, 0, 1, 0, 0, 0, 0, 0, 0])
    s = np.array([0.9, 0.8, 0.1, 0.2, 0, 0, 0, 0, 0, 0])
    w = h2.watch_capture(y, s, 0.2)
    assert w["flagged"] == 2 and w["caught"] == 1 and w["recall"] == 0.5


def test_hazard_v2_end_to_end_ranks_eroding_bank_higher():
    rng = np.random.default_rng(0)
    segs = []
    for i in range(80):
        rate = 25.0 if i % 8 == 0 else 0.0
        h = [round(float(rate * k + rng.normal(0, 6)), 1) for k in range(8)]
        h[0] = 0.0
        segs.append(_seg(i, "west" if i < 40 else "east", h))
    out = h2.train_and_predict(segs, DATES, permutations=20)
    p = {s["id"]: s["p"] for s in out["segments"]}
    assert p["S0"] > p["S1"] and out["evaluation"]["models"]["logistic"]["auc"] > 0.8
    assert out["backtest"]["models"]["logistic"]["n"] == out["n_rows"]


# ---------------- Embankment Guard A ----------------

def test_sections_and_distance():
    line = np.array([[0.0, 0.0], [0.0, 1000.0]])
    s = em.sections(line, 250)
    assert len(s) == 4 and s[0]["xy"][1] == pytest.approx(125.0)
    d, near = em.point_to_lines(np.array([300.0, 500.0]), [line])
    assert d == pytest.approx(300.0) and near[1] == pytest.approx(500.0)


def test_status_rules():
    assert em.status(80, -5, None, False) == "red"
    assert em.status(500, -20, 50, False) == "red"
    assert em.status(250, 0, None, False) == "amber"
    assert em.status(800, 0, None, True) == "amber"
    assert em.status(800, 1, None, False) == "green"
    assert em.status(None, None, None, False) == "unknown"


def test_guard_sees_river_closing_in():
    from pyproj import Transformer
    epsg = 32646
    to_ll = Transformer.from_crs(epsg, 4326, always_xy=True)
    x0, y0 = 180000.0, 2700000.0
    emb_ll = [list(to_ll.transform(x0, y0 + d)) for d in (0, 1000)]
    banks = []
    for k in range(8):  # east-bank line 600 m west of the embankment, moving 60 m closer each pass
        bx = x0 - 600 + 60 * k
        banks.append({"type": "Feature", "properties": {"pass": k, "side": "east"},
                      "geometry": {"type": "LineString",
                                   "coordinates": [list(to_ll.transform(bx, y0 + d)) for d in (-500, 1500)]}})
    g = em.guard([{"type": "Feature", "properties": {"name": "Test"},
                   "geometry": {"type": "LineString", "coordinates": emb_ll}}], banks, DATES, [], 14.0, epsg)
    s = g["sections"][0]
    assert s["setback_now_m"] == pytest.approx(240.0, abs=1)  # confirmed: larger of the last two passes
    assert s["setback_latest_pass_m"] == pytest.approx(180.0, abs=1)
    assert s["closing_m_per_12d"] < -30 and s["days_to_contact"] is not None and s["days_to_contact"] < 90
    assert s["status"] in ("red", "amber") and len(g["geojson"]["features"]) == 4


# ---------------- Embankment Guard B: InSAR ----------------

def test_phase_to_mm_sign_and_scale():
    lam = insar.NISAR_L_WAVELENGTH_M
    assert insar.phase_to_mm(np.array([2 * math.pi]))[0] == pytest.approx(-lam / 2 * 1000)


def test_sbas_recovers_displacement_from_redundant_pairs():
    t = np.array([0, 12, 24, 36, 48, 60], float)
    truth = np.array([0, -2, -4, -7, -9, -12], float)  # mm, sinking
    pairs = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5), (0, 2), (1, 3), (2, 4), (3, 5), (0, 3)]
    ifg = np.array([truth[j] - truth[i] for i, j in pairs])[:, None]
    est = insar.sbas(ifg, pairs, t)[:, 0]
    assert np.allclose(est, truth, atol=1e-6)
    v = insar.velocity_mm_yr(est[:, None], t)[0]
    assert v == pytest.approx(-72.0, rel=0.08)


def test_coherence_mask_and_section_anomaly():
    disp = np.zeros((3, 2))
    coh = np.array([[0.9, 0.1]] * 3)
    m = insar.mask_low_coherence(disp, coh)
    assert np.isnan(m[:, 1]).all() and not np.isnan(m[:, 0]).any()
    a = insar.section_anomaly([-2, -3, -2, -30, -2, -3, None])
    assert a[3]["status"] == "red" and a[0]["status"] == "green" and a[6]["status"] == "unknown"


# ---------------- Sentinel-2 second-sensor check (tools/s2_bankcheck.py) ----------------

def _s2():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("s2", Path(__file__).resolve().parents[1] / "tools" / "s2_bankcheck.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_s2_bank_ignores_ponds_outside_window_and_edges():
    s2 = _s2()
    row = np.zeros(400, bool)
    row[50:55] = True      # a pond far west, outside the window
    row[200:300] = True    # main river
    cloud = np.zeros(400, bool)
    assert s2.bank_x(row, cloud, 120, 380, "west") == 200
    assert s2.bank_x(row, cloud, 120, 380, "east") == 299
    assert s2.bank_x(row, cloud, 220, 380, "west") is None   # water at the window edge
    cloud[150] = True
    assert s2.bank_x(row, cloud, 120, 380, "west") is None   # cloud in the window


def test_s2_segment_move_and_shift():
    s2 = _s2()
    h, w = 30, 400
    before, after = np.zeros((h, w), bool), np.zeros((h, w), bool)
    before[:, 200:300] = True
    after[:, 197:300] = True   # west bank moved 3 px = 60 m into the land
    cl = np.zeros((h, w), bool)
    mv = s2.segment_move((before, cl), (after, cl), list(range(5, 25)), 250, "west", res=20, window_m=1500)
    assert mv == pytest.approx(60.0)
    rows = [{"side": "west", "move_m": 60.0}, {"side": "west", "move_m": 20.0}, {"side": "west", "move_m": 20.0},
            {"side": "east", "move_m": 5.0}]
    shift = s2.remove_shift(rows)
    assert shift["west"] == 20.0 and rows[0]["lost"] and not rows[1]["lost"]


def test_s2_scores():
    s2 = _s2()
    rows = [{"lost": True, "on_watch": True, "p": 0.3}, {"lost": False, "on_watch": False, "p": 0.01},
            {"lost": True, "on_watch": False, "p": 0.1}, {"lost": False, "on_watch": True, "p": 0.2}]
    f = s2.score_forecast(rows)
    assert f["caught_by_watch_list"] == 1 and f["precision"] == 0.5 and f["base_rate"] == 0.5
    m = s2.score_measure([{"move_corrected_m": v, "radar_m": v + 5} for v in (0, 10, 40, 80, 120, 5)])
    assert m["spearman_rho"] == 1.0 and m["both_lost"] == 3
