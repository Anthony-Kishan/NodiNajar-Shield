"""
Response planner: with limited crews, money and shelter, where do they protect
the most people?

Resources (planning inputs set by the user, not data):
  crews        teams that can place emergency geobags on one 500 m stretch per 12-day cycle
  budget       emergency protection money (Tk crore). Geobag dumping costs about Tk 1 lakh
               per metre (BWDB, Kasari Doba, Jamalpur, June 2025: 210 m for Tk 2.10 crore),
               so one 500 m stretch costs about Tk 5 crore. Protected stretches =
               min(crews, budget / cost of one stretch).
  shelter      evacuation places. With shelter sites (schools and other public buildings
               from OpenStreetMap), each site holds SITE_CAPACITY people (flood evacuation
               centres in Bangladesh average 200 to 250 people, CCCM Cluster assessment,
               2022) and people walk at most max_km.
  compliance   share of people who actually leave when offered a place (1.0 = everyone).
  effectiveness share of the expected loss that geobags prevent (1.0 = all of it).

Expected people protected on a stretch = P(new land lost) x people in the high-end
forecast zone (or NEAR_WEIGHT x people in the stretch when nobody is in the zone).

Rules (fixed in tests/test_shield.py):
  * crews go to the stretches with the highest expected people (one stretch each;
    this order is optimal for crews alone);
  * shelter places then go to the remaining stretches with the highest probability
    first, because each place protects p people in expectation. (v1 sorted shelter
    by expected people per stretch, which can put places on a big stretch with a low
    probability while a small, likely stretch waits; fixed in v2.)
  * optimal() solves crews and shelter together as a mixed-integer program
    (scipy.optimize.milp) so the greedy plan can be checked against the true optimum.

The web app runs the same greedy rules in TypeScript (webapp/lib/shield.ts) so the
sliders respond instantly.
"""
from __future__ import annotations

import math

import numpy as np

NEAR_WEIGHT = 0.25
COST_CRORE_PER_M = 0.01          # Tk 1 lakh per metre of emergency geobag work
STRETCH_M = 500.0
SITE_CAPACITY = 250              # people per evacuation site
MAX_WALK_KM = 3.0

SOURCES = {
    "geobag_cost": "BSS, 12 Jun 2025: WDB geobag dumping, 210 m at Kasari Doba (Jamalpur) for Tk 2.10 crore",
    "site_capacity": "CCCM Cluster, Evacuation Centre Assessment, Bangladesh north-eastern flood 2022: "
                     "average capacity about 200 to 250 people per centre",
}


def expected_people(s: dict) -> float:
    zone = s.get("people_in_high_zone_est") or 0
    near = s.get("people_est") or 0
    return s["p"] * (zone if zone else NEAR_WEIGHT * near)


def stretches_affordable(crews: int, budget_crore: float | None, cost_crore_per_m: float = COST_CRORE_PER_M,
                         stretch_m: float = STRETCH_M) -> int:
    if budget_crore is None:
        return crews
    return min(crews, int(math.floor(budget_crore / (cost_crore_per_m * stretch_m) + 1e-9)))


def _check(crews: int, shelter: int, compliance: float, effectiveness: float, budget_crore: float | None) -> None:
    if crews < 0 or shelter < 0:
        raise ValueError("crews and shelter must be >= 0")
    if not 0 <= compliance <= 1 or not 0 <= effectiveness <= 1:
        raise ValueError("compliance and effectiveness must be between 0 and 1")
    if budget_crore is not None and budget_crore < 0:
        raise ValueError("budget must be >= 0")


def _need(s: dict, compliance: float) -> int:
    return int(math.ceil((s.get("people_in_high_zone_est") or 0) * compliance - 1e-9))


def plan(stretches: list[dict], crews: int, shelter: int, budget_crore: float | None = None,
         compliance: float = 1.0, effectiveness: float = 1.0, order: list[str] | None = None) -> dict:
    """
    Greedy plan. stretches: [{"id", "p", "people_est", "people_in_high_zone_est"}].
    `order` (optional) is the crew priority of another strategy (used by compare()).
    """
    _check(crews, shelter, compliance, effectiveness, budget_crore)
    n_crew = stretches_affordable(crews, budget_crore)
    by_id = {s["id"]: s for s in stretches}
    if order is None:
        order = [s["id"] for s in sorted(stretches, key=lambda s: (-expected_people(s), s["id"]))]
    crew_ids = [i for i in order if expected_people(by_id[i]) > 0][:n_crew]
    actions = [{"id": i, "action": "geobags", "expected_people": round(expected_people(by_id[i]) * effectiveness, 1)}
               for i in crew_ids]
    left = shelter
    rest = sorted((s for s in stretches if s["id"] not in set(crew_ids) and s["p"] > 0),
                  key=lambda s: (-s["p"], -(s.get("people_in_high_zone_est") or 0), s["id"]))
    for s in rest:
        if left <= 0:
            break
        give = min(_need(s, compliance), left)
        if give > 0:
            left -= give
            actions.append({"id": s["id"], "action": "evacuate", "places": give,
                            "expected_people": round(s["p"] * give, 1)})
    covered = sum(a["expected_people"] for a in actions)
    total = sum(expected_people(s) for s in stretches)
    return {"crews": crews, "crews_funded": n_crew, "budget_crore": budget_crore, "shelter": shelter,
            "compliance": compliance, "effectiveness": effectiveness, "actions": actions,
            "expected_people_covered": round(covered, 1), "expected_people_total": round(total, 1),
            "share_covered": round(covered / total, 3) if total else None, "shelter_unused": left}


def optimal(stretches: list[dict], crews: int, shelter: int, budget_crore: float | None = None,
            compliance: float = 1.0, effectiveness: float = 1.0) -> dict:
    """
    Exact optimum of the same problem as a mixed-integer program:
      maximise  sum_i eff*EV_i*x_i + p_i*s_i
      subject to sum x_i <= funded crews, sum s_i <= shelter, s_i <= need_i*(1-x_i),
                 x_i in {0,1}, s_i integer >= 0.
    """
    from scipy.optimize import Bounds, LinearConstraint, milp
    _check(crews, shelter, compliance, effectiveness, budget_crore)
    n_crew = stretches_affordable(crews, budget_crore)
    n = len(stretches)
    if n == 0:
        return {"expected_people_covered": 0.0, "actions": []}
    ev = np.array([expected_people(s) * effectiveness for s in stretches])
    p = np.array([s["p"] for s in stretches], dtype=float)
    need = np.array([_need(s, compliance) for s in stretches], dtype=float)
    c = -np.concatenate([ev, p])
    a = np.zeros((2 + n, 2 * n))
    a[0, :n] = 1
    a[1, n:] = 1
    for i in range(n):
        a[2 + i, i] = need[i]
        a[2 + i, n + i] = 1
    ub = np.concatenate([[n_crew, shelter], need])
    res = milp(c, constraints=LinearConstraint(a, -np.inf, ub), integrality=np.ones(2 * n),
               bounds=Bounds(np.zeros(2 * n), np.concatenate([np.ones(n), need])))
    if not res.success:
        raise RuntimeError(res.message)
    x, s = np.round(res.x[:n]).astype(int), np.round(res.x[n:]).astype(int)
    actions = [{"id": stretches[i]["id"], "action": "geobags", "expected_people": round(ev[i], 1)}
               for i in range(n) if x[i]]
    actions += [{"id": stretches[i]["id"], "action": "evacuate", "places": int(s[i]),
                 "expected_people": round(p[i] * s[i], 1)} for i in range(n) if s[i] > 0]
    return {"expected_people_covered": round(-float(res.fun), 1), "actions": actions}


def strategy_orders(stretches: list[dict], recent_move: dict[str, float] | None = None) -> dict[str, list[str]]:
    """Crew priority of NodiNajar and of the ways crews are sent without it."""
    ids = sorted(s["id"] for s in stretches)
    recent_move = recent_move or {}
    people = lambda s: (s.get("people_in_high_zone_est") or 0) or NEAR_WEIGHT * (s.get("people_est") or 0)
    n = len(ids)
    step = max(1, n // 5)
    spread = [ids[i] for i in range(0, n, step)] + [i for k, i in enumerate(ids) if k % step]
    return {
        "nodinajar": [s["id"] for s in sorted(stretches, key=lambda s: (-expected_people(s), s["id"]))],
        "latest_visible_loss": sorted(ids, key=lambda i: (-recent_move.get(i, 0.0), i)),
        "most_people": [s["id"] for s in sorted(stretches, key=lambda s: (-people(s), s["id"]))],
        "even_spread": spread,
    }


STRATEGY_TEXT = {
    "nodinajar": "NodiNajar: probability of new land loss x people in the way",
    "latest_visible_loss": "React to the stretches that lost the most bank in the last pass",
    "most_people": "Protect the most populated stretches, ignoring the river",
    "even_spread": "Spread crews evenly along the bank",
}


def compare(stretches: list[dict], crews: int, shelter: int, budget_crore: float | None = None,
            compliance: float = 1.0, effectiveness: float = 1.0,
            recent_move: dict[str, float] | None = None) -> dict:
    """Expected people protected by each strategy on the same budget, plus the exact optimum."""
    out = {}
    for name, order in strategy_orders(stretches, recent_move).items():
        r = plan(stretches, crews, shelter, budget_crore, compliance, effectiveness, order=order)
        out[name] = {"text": STRATEGY_TEXT[name], "expected_people_covered": r["expected_people_covered"],
                     "crews_to": [a["id"] for a in r["actions"] if a["action"] == "geobags"]}
    opt = optimal(stretches, crews, shelter, budget_crore, compliance, effectiveness)
    g = out["nodinajar"]["expected_people_covered"]
    return {"crews": crews, "shelter": shelter, "budget_crore": budget_crore, "compliance": compliance,
            "effectiveness": effectiveness, "strategies": out,
            "optimal_expected_people": opt["expected_people_covered"],
            "greedy_share_of_optimal": round(g / opt["expected_people_covered"], 3) if opt["expected_people_covered"] else None}


def _km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def assign_sites(stretches: list[dict], sites: list[dict], evacuate: list[dict], capacity: int = SITE_CAPACITY,
                 max_km: float = MAX_WALK_KM) -> dict:
    """
    Where evacuees go: for each evacuate action (highest probability first), fill the
    nearest sites within max_km that still have room. Sites: [{"name","lat","lon",("capacity")}].
    stretches need a "centre" [lon, lat]. People who cannot reach a site with room are reported.
    """
    cen = {s["id"]: s.get("centre") for s in stretches}
    p = {s["id"]: s["p"] for s in stretches}
    room = [int(st.get("capacity") or capacity) for st in sites]
    out, stranded = [], 0
    for a in sorted(evacuate, key=lambda a: (-p.get(a["id"], 0), a["id"])):
        c = cen.get(a["id"])
        if not c:
            stranded += a["places"]
            continue
        near = sorted(((_km(c[1], c[0], st["lat"], st["lon"]), j) for j, st in enumerate(sites)))
        left, goes = a["places"], []
        for d, j in near:
            if d > max_km or left <= 0:
                break
            take = min(room[j], left)
            if take > 0:
                room[j] -= take
                left -= take
                goes.append({"site": sites[j].get("name") or sites[j].get("kind", "site"), "km": round(d, 2),
                             "people": take, "lat": sites[j]["lat"], "lon": sites[j]["lon"]})
        stranded += left
        out.append({"id": a["id"], "places": a["places"], "sites": goes, "unplaced": left})
    return {"capacity_per_site": capacity, "max_km": max_km, "assignments": out, "unplaced_people": stranded,
            "sites_used": len({(g["lat"], g["lon"]) for a in out for g in a["sites"]})}
