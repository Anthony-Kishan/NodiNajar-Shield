/**
 * Climate Shield data types and the two rules the browser re-runs live:
 *  - plan(): same rules as src/compute/planner.py (tests/test_planner cases are mirrored in the docs)
 *  - checkGrounding(): same rule as src/agent/grounding.py
 * No numbers are invented here; everything is read from the pipeline JSON files.
 */

export interface Driver { feature: string; label: string; value: number; effect: number }
export interface Scenario { p: number; drivers: Driver[] }
export interface ModelScore { n: number; positives: number; brier: number | null; precision: number | null; recall: number | null; auc: number | null; f1?: number | null; average_precision?: number | null }
export interface Backtest { tested_passes: number[]; models: Record<string, ModelScore>; best: string; dropped?: string[] }
export interface WatchRow { share: number; flagged: number; caught: number; losses: number; precision: number; recall: number; f1: number }
export interface HazardSegment { id: string; side: string; centre: [number, number]; p: number | null; lost_so_far_m?: number; trend_m_per_12d?: number; rank?: number; watch?: "top10" | "top20" | null; drivers?: Driver[] }
export interface HazardFile {
  version?: number; label: string; model: string; model_text?: string; n_rows: number; n_segments?: number; base_rate: number; status: string; from_pass: string;
  features: { name: string; label: string }[];
  backtest: Backtest; backtest_without_outlook: Backtest | null; learned_beats_baselines: boolean;
  segments?: HazardSegment[]; limits?: string[];
  stretches: { id: string; level: string; scenarios: { river_rising: Scenario; river_not_rising: Scenario } | null }[];
}
export interface ExposureRow {
  id: string; advance_expected_m: number | null; advance_high_m: number | null; homes: number; people_est: number;
  homes_in_expected_zone: number; homes_in_high_zone: number; people_in_high_zone_est: number;
  nearest_home_m: number | null; assets: Record<string, number>;
}
export interface ExposureFile {
  household_size: number; household_source: string; horizon: string | null; assets_source: string | null;
  stretches: ExposureRow[]; totals: { homes: number; people_est: number; homes_in_high_zone: number; people_in_high_zone_est: number };
}
export interface PriorityRow { id: string; level: string; p: number; priority: string; escalated: boolean; people_est: number; people_in_high_zone_est: number }
export interface StrategyResult { text: string; expected_people_covered: number; crews_to: string[] }
export interface SiteAssignment { id: string; places: number; unplaced: number; sites: { site: string; km: number; people: number; lat: number; lon: number }[] }
export interface PrioritiesFile {
  scenario: string; scenario_from: string; generated: string; stretches: PriorityRow[]; budget_crore?: number;
  assumptions?: { cost_crore_per_m: number; stretch_m: number; site_capacity: number; max_walk_km: number; sources: Record<string, string> };
  comparison?: { strategies: Record<string, StrategyResult>; optimal_expected_people: number; greedy_share_of_optimal: number | null };
  shelter_sites?: { capacity_per_site: number; max_km: number; assignments: SiteAssignment[]; unplaced_people: number; sites_used: number } | null;
}
export interface OutlookDay { date: string; q: number; q_p25: number | null; q_p75: number | null; clim_p50: number | null; clim_p90: number | null; pct: number | null; band: string; forecast: boolean }
export interface Gauge { name: string; lat: number; lon: number; today: OutlookDay; trend_7d: { trend: string; change_pct: number | null }; peak: { date: string; q: number; band: string; days_ahead: number }; days: OutlookDay[] }
export interface OutlookFile {
  source: string; fetched_utc: string; status: string; gauges: Gauge[];
  river: { trend: string; band: string; gauge: string };
  basin_rain: { days: number; median_mm: number | null; max_mm: number | null; wettest: string | null; points: { name: string; total_mm: number }[] };
}

// ---------------- planner (mirror of src/compute/planner.py) ----------------
export const NEAR_WEIGHT = 0.25;
export const COST_CRORE_PER_M = 0.01; // Tk 1 lakh per metre of emergency geobag work (BWDB, Jamalpur, June 2025)
export const STRETCH_M = 500;
export interface PlanInput { id: string; p: number; people_est: number; people_in_high_zone_est: number }
export interface PlanAction { id: string; action: "geobags" | "evacuate"; expected_people: number; places?: number }
export interface Plan { crews: number; crews_funded: number; shelter: number; actions: PlanAction[]; expected_people_covered: number; expected_people_total: number; share_covered: number | null; shelter_unused: number }
export interface PlanOptions { budgetCrore?: number | null; compliance?: number; effectiveness?: number; order?: string[] }

const r1 = (x: number) => Math.round(x * 10) / 10;
const byId = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0);

export function expectedPeople(s: PlanInput): number {
  const zone = s.people_in_high_zone_est || 0;
  const near = s.people_est || 0;
  return s.p * (zone ? zone : NEAR_WEIGHT * near);
}

export function stretchesAffordable(crews: number, budgetCrore?: number | null): number {
  if (budgetCrore == null) return crews;
  return Math.min(crews, Math.floor(budgetCrore / (COST_CRORE_PER_M * STRETCH_M) + 1e-9));
}

/** Crews to the highest expected people; shelter places then to the most likely stretches first. */
export function plan(stretches: PlanInput[], crews: number, shelter: number, opt: PlanOptions = {}): Plan {
  const compliance = opt.compliance ?? 1, eff = opt.effectiveness ?? 1;
  const nCrew = stretchesAffordable(crews, opt.budgetCrore);
  const map = new Map(stretches.map((s) => [s.id, s]));
  const order = opt.order ?? [...stretches].sort((a, b) => expectedPeople(b) - expectedPeople(a) || byId(a.id, b.id)).map((s) => s.id);
  const crewIds = order.filter((i) => map.has(i) && expectedPeople(map.get(i)!) > 0).slice(0, nCrew);
  const taken = new Set(crewIds);
  const actions: PlanAction[] = crewIds.map((i) => ({ id: i, action: "geobags", expected_people: r1(expectedPeople(map.get(i)!) * eff) }));
  let left = shelter;
  const rest = stretches.filter((s) => !taken.has(s.id) && s.p > 0)
    .sort((a, b) => b.p - a.p || (b.people_in_high_zone_est || 0) - (a.people_in_high_zone_est || 0) || byId(a.id, b.id));
  for (const s of rest) {
    if (left <= 0) break;
    const need = Math.ceil((s.people_in_high_zone_est || 0) * compliance - 1e-9);
    const give = Math.min(need, left);
    if (give > 0) {
      left -= give;
      actions.push({ id: s.id, action: "evacuate", places: give, expected_people: r1(s.p * give) });
    }
  }
  const covered = actions.reduce((a, x) => a + x.expected_people, 0);
  const total = stretches.reduce((a, s) => a + expectedPeople(s), 0);
  return { crews, crews_funded: nCrew, shelter, actions, expected_people_covered: r1(covered), expected_people_total: r1(total),
    share_covered: total ? Math.round((covered / total) * 1000) / 1000 : null, shelter_unused: left };
}

export const STRATEGY_TEXT: Record<string, string> = {
  nodinajar: "NodiNajar: chance of new land loss × people in the way",
  latest_visible_loss: "React to the biggest bank loss in the last pass",
  most_people: "Protect the most populated stretches, ignoring the river",
  even_spread: "Spread crews evenly along the bank",
};

export function strategyOrders(stretches: PlanInput[], recentMove: Map<string, number>): Record<string, string[]> {
  const ids = stretches.map((s) => s.id).sort(byId);
  const people = (s: PlanInput) => (s.people_in_high_zone_est || 0) || NEAR_WEIGHT * (s.people_est || 0);
  const step = Math.max(1, Math.floor(ids.length / 5));
  const spread = [...ids.filter((_, k) => k % step === 0), ...ids.filter((_, k) => k % step !== 0)];
  return {
    nodinajar: [...stretches].sort((a, b) => expectedPeople(b) - expectedPeople(a) || byId(a.id, b.id)).map((s) => s.id),
    latest_visible_loss: [...ids].sort((a, b) => (recentMove.get(b) ?? 0) - (recentMove.get(a) ?? 0) || byId(a, b)),
    most_people: [...stretches].sort((a, b) => people(b) - people(a) || byId(a.id, b.id)).map((s) => s.id),
    even_spread: spread,
  };
}

// ---------------- grounding (mirror of src/agent/grounding.py) ----------------
const NUM = /(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?/g;
const toAscii = (s: string) => s.replace(/[০-৯]/g, (d) => String("০১২৩৪৫৬৭৮৯".indexOf(d)));

export function numbersIn(text: string): number[] {
  return (toAscii(text).match(NUM) ?? []).map((m) => Number(m.replace(/,/g, ""))).filter((v) => Number.isFinite(v));
}

export function checkGrounding(answer: string, evidence: string[]): { grounded: boolean; ungrounded: number[] } {
  const ev = new Set<number>();
  for (const e of evidence) for (const v of numbersIn(e)) {
    for (const x of [r1(v), Math.round(v), r1(Math.abs(v)), Math.round(Math.abs(v))]) ev.add(x);
    if (Math.abs(v) > 0 && Math.abs(v) <= 1) { ev.add(r1(100 * Math.abs(v))); ev.add(Math.round(100 * Math.abs(v))); }
  }
  const allowed = (v: number) => (v >= 0 && v <= 12 && Number.isInteger(v)) || (v >= 1900 && v <= 2100 && Number.isInteger(v));
  const bad = [...new Set(numbersIn(answer))].filter((v) => !allowed(v) && !ev.has(r1(v)) && !ev.has(Math.abs(r1(v)))).sort((a, b) => a - b);
  return { grounded: bad.length === 0, ungrounded: bad };
}

export const pct = (p: number) => `${Math.round(p * 100)}%`;
export const MODEL_NAMES: Record<string, string> = {
  logistic: "Logistic regression", gboost: "Boosted trees (challenger)", base_rate: "Guess the average",
  lost_so_far: "Land lost so far (rule)", trend: "Trend line (rule)", persistence: "Last move repeats",
};

// ---------------- evidence (validation.json) and Embankment Guard (embankments.json) ----------------
export interface WaterDate { date: string; pixels_compared: number; cloud_or_partial_skipped: number; agreement_pct: number; all_land_baseline_pct: number; water_iou_pct: number; water_precision_pct: number; water_recall_pct: number; water_f1: number; kappa: number }
export interface EvidenceModel extends ModelScore { auc: number; watch: WatchRow[]; average_precision: number }
export interface NewsReplayRow { event: string; place: string; event_date: string; stretch: string; source: string; url: string; detected_date: string | null; detected_lead_days: number | null; watch_from: string | null; watch_lead_days: number | null; watch_outcome: string }
export interface S2Check {
  check: string; large_losses?: { radar_at_least_m: number; segments: number; optical_also_lost: number; optical_median_m: number | null; optical_median_where_radar_under_30_m: number | null }; before: { date: string }; after: { date: string }; bank_shift_removed_m: Record<string, number>;
  score: { segments: number; spearman_rho?: number; p_value?: number; radar_lost?: number; optical_lost?: number; both_lost?: number; median_abs_difference_m?: number;
    lost_land?: number; watch_list_size?: number; caught_by_watch_list?: number; base_rate?: number | null; precision?: number | null; recall?: number | null; auc?: number };
}
export interface ValidationFile {
  generated: string; status: string;
  rejected_signals: { signal: string; auc: number; verdict: string; n?: number; positives?: number }[];
  second_sensor: { measure: S2Check | null; forecast: S2Check | null } | null;
  water: { reference: string; how: string; grid: string; dates: WaterDate[]; reading: string };
  bank_noise: { sigma_m: number; detectable_95_m: number; sigma_raw_m: number; intervals: number; percentiles_m: Record<string, number>; common_mode_m: Record<string, number[]>; dates: string[]; segments: number; threshold_m: number };
  model: {
    label: string; method: string; features: string[]; feature_selection: { features: string[]; auc: number; brier: number; chosen: boolean }[];
    models: Record<string, EvidenceModel>; ci: { auc_95: [number, number]; average_precision_95: [number, number]; recall_top20_95: [number, number]; resamples: number };
    permutation_p: number; calibration: { from: number; to: number; n: number; mean_p: number; observed: number }[]; challenger_promoted: boolean; limits: string[];
    v1_as_reported: { rows: number; stretches: number; auc: number; brier: number; base_brier: number; why_replaced: string };
  };
  season_replay: Record<string, { date: string; n: number; watch_ids: string[]; lost_new_land: string[]; caught: string[] }>;
  news_replay: NewsReplayRow[];
  news_scorecard: { counts: Record<string, number>; on_bank: number; hit_rate: number; median_lead_days: number } | null;
  decision_replay: { issued: string; stretches_considered: number; people_on_stretches_that_lost_land: number; outcome: string; by_crews: Record<string, number>[] };
  planner: { comparison: PrioritiesFile["comparison"]; assumptions: PrioritiesFile["assumptions"]; optimality_sweep: { crews: number; shelter: number; greedy: number; optimal: number }[]; worst_greedy_share_of_optimal: number | null };
}
export interface EmbankmentSection {
  id: string; embankment: string; from_m: number; to_m: number; centre: [number, number]; setback_m: (number | null)[]; setback_now_m: number | null; setback_latest_pass_m?: number | null;
  closing_m_per_12d: number | null; days_to_contact: number | null; bank_segment: string | null; bank_p: number | null; homes_within_500m: number;
  status: "red" | "amber" | "green" | "unknown"; settlement_mm_yr?: number | null; settlement_status?: string;
}
export interface EmbankmentsFile {
  generated: string; status: string; dates: string[]; ready: boolean; steps?: string[]; events: string; source?: string[]; embankments?: number;
  sections: EmbankmentSection[]; counts: Record<string, number>; section_m?: number; rules?: Record<string, string>; detectable_change_m?: number;
  settlement: { interferograms: number; dates: string[]; method: string } | null;
}
