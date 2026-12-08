"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { ErrorBox, Loading } from "@/components/Bits";
import { IconReset } from "@/components/Icons";
import { Footer } from "@/components/Shell";
import { Bar, People, PersonGlyph, RibbonLegend, Ring, RiverRibbon, probColor } from "@/components/Visuals";
import { useRiver } from "@/lib/data";
import { useJson } from "@/lib/extra";
import { latStr, nf } from "@/lib/format";
import { COST_CRORE_PER_M, STRATEGY_TEXT, STRETCH_M, pct, plan, strategyOrders, type ExposureFile, type HazardFile, type PrioritiesFile } from "@/lib/shield";

function Stepper({ value, set, step, min, max, label, fmt = (v: number) => nf(v) }: { value: number; set: (v: number) => void; step: number; min: number; max: number; label: string; fmt?: (v: number) => string }) {
  return (
    <div className="stepper">
      <button type="button" aria-label={`Less ${label}`} onClick={() => set(Math.max(min, value - step))}>−</button>
      <span className="val num">{fmt(value)}</span>
      <button type="button" aria-label={`More ${label}`} onClick={() => set(Math.min(max, value + step))}>+</button>
    </div>
  );
}

const STRAT_COLOR: Record<string, string> = { nodinajar: "#7356d0", most_people: "#0f6f78", latest_visible_loss: "#d0901c", even_spread: "#9aa5a8" };

export default function PlanPage() {
  const router = useRouter();
  const { data, error } = useRiver();
  const hz = useJson<HazardFile>("hazard.json");
  const ex = useJson<ExposureFile>("exposure.json");
  const pri = useJson<PrioritiesFile>("priorities.json");
  const [crews, setCrews] = useState(5);
  const [budget, setBudget] = useState(25);
  const [shelter, setShelter] = useState(500);
  const [compliance, setCompliance] = useState(100);

  const input = useMemo(() => {
    if (!hz || !ex) return [];
    const e = new Map(ex.stretches.map((x) => [x.id, x]));
    return hz.stretches.filter((s) => s.scenarios && e.has(s.id)).map((s) => ({
      id: s.id, p: s.scenarios!.river_not_rising.p,
      people_est: e.get(s.id)!.people_est, people_in_high_zone_est: e.get(s.id)!.people_in_high_zone_est,
    }));
  }, [hz, ex]);
  const opts = { budgetCrore: budget, compliance: compliance / 100 };
  const result = useMemo(() => plan(input, crews, shelter, opts), [input, crews, shelter, budget, compliance]); // eslint-disable-line react-hooks/exhaustive-deps
  const recent = useMemo(() => {
    const m = new Map<string, number>();
    (data?.segments.features ?? []).forEach((f) => {
      const h = (f.properties.history_m ?? []).filter((v): v is number => v != null);
      m.set(f.properties.id, h.length >= 2 ? h[h.length - 1] - h[h.length - 2] : 0);
    });
    return m;
  }, [data]);
  const strategies = useMemo(() => {
    const orders = strategyOrders(input, recent);
    return Object.entries(orders).map(([k, order]) => ({ k, covered: plan(input, crews, shelter, { ...opts, order }).expected_people_covered }));
  }, [input, recent, crews, shelter, budget, compliance]); // eslint-disable-line react-hooks/exhaustive-deps
  const marks = useMemo(() => new Map(result.actions.map((a) => [a.id, a.action])), [result]);
  const people = useMemo(() => new Map((ex?.stretches ?? []).map((e) => [e.id, e.people_in_high_zone_est || e.people_est])), [ex]);

  if (error) return <ErrorBox error={error} />;
  if (!data || !hz || !ex) return <Loading what="the response plan" />;
  const segs = data.segments.features.map((f) => f.properties);
  const seg = new Map(segs.map((s) => [s.id, s]));
  const exp = new Map(ex.stretches.map((x) => [x.id, x]));
  const prob = new Map(input.map((x) => [x.id, x.p]));
  const watch = new Set((hz.segments ?? []).filter((s) => s.watch).map((s) => s.id));
  const hint = <div className="ribbon-hint">← swipe to see the whole river →</div>;
  const share = result.share_covered ?? 0;
  const crewActs = result.actions.filter((a) => a.action === "geobags");
  const evacActs = result.actions.filter((a) => a.action === "evacuate");
  const stretchCost = COST_CRORE_PER_M * STRETCH_M;
  const best = Math.max(...strategies.map((s) => s.covered), 1);
  const ours = strategies.find((s) => s.k === "nodinajar")?.covered ?? 0;
  const reactive = strategies.find((s) => s.k === "latest_visible_loss")?.covered ?? 0;
  const defaultBudget = pri?.budget_crore ?? 25;
  const isDefault = crews === 5 && shelter === 500 && budget === defaultBudget && compliance === 100;
  const sites = pri?.shelter_sites;

  const resetDefaults = () => {
    setCrews(5);
    setBudget(defaultBudget);
    setShelter(500);
    setCompliance(100);
  };

  return (
    <>
      <main className="page">
        <div className="page-head">
          <div>
            <div className="eyebrow">Response planner</div>
            <h2>Put limited help where it protects the most people</h2>
            <p>Tell NodiNajar what you have this week: crews, money and shelter. It sends each crew to where the chance of new land loss × the people in the way is highest, then fills shelter places on the most likely stretches first.</p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            {watch.size > 0 && <span className="pill blue">{input.filter((x) => watch.has(x.id)).length} of {input.length} map stretches on the watch list</span>}
            {!isDefault && (
              <button type="button" className="btn sm" onClick={resetDefaults}><IconReset /> Reset defaults</button>
            )}
          </div>
        </div>

        <div className="scen-strip">
          <div className="scen-tile"><div className="t-label">People expected to be hit</div><div className="t-val num">{nf(result.expected_people_total)}</div></div>
          <div className="scen-tile"><div className="t-label">Protected by this plan</div><div className="t-val num">{nf(result.expected_people_covered)}</div></div>
          <div className="scen-tile"><div className="t-label">Crews you can pay for</div><div className="t-val num">{result.crews_funded}<small className="muted" style={{ fontSize: 13 }}> of {crews}</small></div></div>
          <div className="scen-tile"><div className="t-label">vs reacting to visible loss</div><div className="t-val num">{reactive ? `+${Math.round(((ours - reactive) / reactive) * 100)}%` : "–"}</div></div>
        </div>

        <section className="grid g-3">
          <div className="card">
            <div className="card-head">
              <div><h3>What you have</h3><p className="sub">Planning inputs you set. Nothing here is measured.</p></div>
            </div>
            <div className="res-block">
              <div className="res-label"><span className="lvl-dot red" /> Geobag crews <span className="dim" style={{ fontWeight: 500 }}>· one 500 m stretch each per 12 days</span></div>
              <Stepper value={crews} set={setCrews} step={1} min={0} max={20} label="crews" />
              <input type="range" min={0} max={20} value={crews} onChange={(e) => setCrews(Number(e.target.value))} aria-label="Geobag crews" style={{ marginTop: 10 }} />
            </div>
            <div className="res-block">
              <div className="res-label"><span className="lvl-dot amber" /> Emergency budget <span className="dim" style={{ fontWeight: 500 }}>· Tk {stretchCost} crore per stretch</span></div>
              <Stepper value={budget} set={setBudget} step={5} min={0} max={100} label="budget" fmt={(v) => `Tk ${v} cr`} />
              <input type="range" min={0} max={100} step={5} value={budget} onChange={(e) => setBudget(Number(e.target.value))} aria-label="Budget in crore taka" style={{ marginTop: 10 }} />
            </div>
            <div className="res-block">
              <div className="res-label"><span className="lvl-dot" style={{ background: "#7356d0" }} /> Shelter places</div>
              <Stepper value={shelter} set={setShelter} step={50} min={0} max={3000} label="shelter places" />
              <input type="range" min={0} max={3000} step={50} value={shelter} onChange={(e) => setShelter(Number(e.target.value))} aria-label="Shelter places" style={{ marginTop: 10 }} />
            </div>
            <div className="res-block">
              <div className="res-label"><span className="lvl-dot green" /> People who actually leave</div>
              <Stepper value={compliance} set={setCompliance} step={10} min={10} max={100} label="compliance" fmt={(v) => `${v}%`} />
              <input type="range" min={10} max={100} step={10} value={compliance} onChange={(e) => setCompliance(Number(e.target.value))} aria-label="Share of people who evacuate" style={{ marginTop: 10 }} />
            </div>
          </div>

          <div className="card tint-people span-2 cover-card">
            <Ring value={share} total={1} size={186} stroke={18} color="#7356d0" label={<><b style={{ fontSize: 38 }}>{pct(share)}</b><span>of people at risk<br />covered</span></>} />
            <div style={{ minWidth: 0 }}>
              <h3 style={{ fontSize: "clamp(20px, 2.2vw, 24px)" }}>This plan reaches {pct(share)} of the expected people at risk</h3>
              <p className="muted" style={{ margin: "4px 0 14px" }}>{nf(result.expected_people_covered, 0)} of {nf(result.expected_people_total, 0)} people the model expects to be hit, weighted by chance.</p>
              <People n={30} filled={Math.round(share * 30)} />
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 16 }}>
                <span className="pill red">{crewActs.length} geobag crews placed</span>
                {result.crews_funded < crews && <span className="pill amber">{crews - result.crews_funded} crews idle: budget</span>}
                <span className="pill violet">{nf(evacActs.reduce((a, x) => a + (x.places ?? 0), 0))} people to shelter</span>
                <span className="pill grey">{nf(result.shelter_unused)} places spare</span>
              </div>
            </div>
          </div>
        </section>

        <section className="card" style={{ marginTop: 18 }}>
          <div className="card-head"><div><h3>Same resources, four ways to use them</h3>
            <p className="sub">Expected people protected with your settings above. Every strategy gets the same crews, budget and shelter.</p></div></div>
          <div style={{ display: "grid", gap: 14 }}>
            {[...strategies].sort((a, b) => b.covered - a.covered).map((s) => (
              <div key={s.k} className="strat-row">
                <div style={{ fontSize: 14 }}>{s.k === "nodinajar" ? <b>{STRATEGY_TEXT[s.k]}</b> : STRATEGY_TEXT[s.k]}</div>
                <Bar value={s.covered} max={best} color={STRAT_COLOR[s.k]} />
                <div className="num" style={{ textAlign: "right", fontWeight: 700 }}>{nf(s.covered)}</div>
              </div>
            ))}
          </div>
          {pri?.comparison && <p className="note" style={{ marginTop: 14 }}>
            Checked against the exact optimum (a mixed-integer program solved in the pipeline): with 5 crews, Tk {pri.budget_crore} crore and 500 places, NodiNajar&apos;s plan reaches {pct(pri.comparison.greedy_share_of_optimal ?? 0)} of the best possible ({nf(pri.comparison.optimal_expected_people, 1)} people).
            When the chances are similar across stretches, &quot;most people&quot; comes close; the river signal matters most when crews are few. The <Link href="/validation/">Evidence page</Link> replays the 2026 season.</p>}
        </section>

        <section className="card" style={{ marginTop: 18 }}>
          <div className="card-head"><div><h3>Where the help goes</h3><p className="sub">Solid ring: geobag crew. Dashed ring: evacuation. Dot colour: chance of new land loss. Tap any stretch for its alert.</p></div></div>
          <div className="ribbon-wrap light">
            <RiverRibbon banklines={data.banklines} segs={segs.filter((s) => prob.has(s.id))} bbox={data.manifest.aoi_bbox} prob={prob} people={people} marks={marks}
              onPick={(id) => router.push(`/alerts/?seg=${id}`)} />
            <RibbonLegend mode="plan" />{hint}
          </div>
        </section>

        <section style={{ marginTop: 18 }}>
          <h3 style={{ fontFamily: "var(--display)", fontSize: 22, margin: "0 0 12px" }}>The plan, step by step</h3>
          {result.actions.length === 0 ? <div className="card muted">Add crews, budget or shelter places to see a plan.</div> : (
            <div className="act-grid">
              {result.actions.map((a, i) => {
                const s = seg.get(a.id), e = exp.get(a.id), p = prob.get(a.id) ?? 0;
                const geo = a.action === "geobags";
                return (
                  <Link key={a.id} href={`/alerts/?seg=${a.id}`} className="act-card" style={{ ["--accent" as string]: geo ? "#cf4a2f" : "#7356d0" }}>
                    <div className="act-top"><span className="act-num">#{i + 1}</span><span className={`pill ${geo ? "red" : "violet"}`}>{geo ? "Geobag crew" : `Shelter ${nf(a.places ?? 0)}`}</span></div>
                    <h4>{a.id}{watch.has(a.id) && <span className="pill blue" style={{ fontSize: 10.5 }}>watch list</span>}</h4>
                    <div className="act-meta">{s ? `${s.side === "west" ? "West" : "East"} bank · ${latStr(s.centre[1])}` : ""}{e?.nearest_home_m != null && ` · nearest home ${e.nearest_home_m} m`}</div>
                    <div style={{ marginTop: 10 }}><Bar value={p} max={0.5} color={probColor(p * 2)} /></div>
                    <div className="act-foot">
                      <div className="big num">{pct(p)}<small>chance of new land loss</small></div>
                      <div className="big num" style={{ textAlign: "right", color: "#7356d0" }}><PersonGlyph /> {e ? nf(e.people_in_high_zone_est) : "–"}<small>people in the way</small></div>
                    </div>
                  </Link>
                );
              })}
            </div>
          )}
        </section>

        {sites && sites.assignments.length > 0 && (
          <section className="card" style={{ marginTop: 18 }}>
            <h3>Where evacuees go {isDefault ? "" : "(default plan)"}</h3>
            <p className="sub">Nearest schools from OpenStreetMap within {sites.max_km} km walk, {sites.capacity_per_site} people each (average flood-centre capacity in Bangladesh). Computed for the default plan: 5 crews, Tk {pri?.budget_crore} crore, 500 places.</p>
            <div className="table-wrap"><table className="data">
              <thead><tr><th>Stretch</th><th>People</th><th>Go to</th><th>Distance</th><th>No room</th></tr></thead>
              <tbody>{sites.assignments.map((a) => (
                <tr key={a.id}><td><b>{a.id}</b></td><td className="num">{nf(a.places)}</td>
                  <td style={{ whiteSpace: "normal", minWidth: 200 }}>{a.sites.length ? a.sites.map((s) => `${s.site || "School"} (${s.people})`).join(", ") : <span className="muted">no school within {sites.max_km} km</span>}</td>
                  <td className="num">{a.sites.length ? `${a.sites[0].km} km` : "–"}</td>
                  <td className="num">{a.unplaced ? <span className="pill amber">{a.unplaced}</span> : "0"}</td></tr>))}</tbody>
            </table></div>
          </section>
        )}
        <p className="note warn" style={{ marginTop: 16 }}>People = homes × {ex.household_size} (Census 2022 household size). Chances come from a model tested on one monsoon; they rank the bank, read them as relative risk. Geobag cost: {pri?.assumptions?.sources?.geobag_cost ?? "BWDB 2025"}. Tap a card for its alert.</p>
      </main>
      <Footer />
    </>
  );
}
