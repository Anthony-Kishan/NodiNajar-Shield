"use client";
import Link from "next/link";
import { ErrorBox, Kpi, Loading } from "@/components/Bits";
import { Footer } from "@/components/Shell";
import { Bar } from "@/components/Visuals";
import { useJson } from "@/lib/extra";
import { fmtDate, nf } from "@/lib/format";
import type { ValidationFile } from "@/lib/shield";

const pc = (v: number) => `${Math.round(v * 100)}%`;
const MODEL_NAME: Record<string, string> = {
  logistic: "Shipped: logistic regression", gboost: "Challenger: boosted trees, 10 signals", base_rate: "Base rate (no skill)",
  lost_so_far: "Rule: land lost so far", trend: "Rule: trend so far",
};
const FEATURE_NAME: Record<string, string> = { lost_so_far_m: "land lost so far", trend_m_per_12d: "trend", neighbours_lost_m: "neighbours' land lost" };

function Chip({ id, tone }: { id: string; tone: "ok" | "miss" | "plain" }) {
  const bg = tone === "ok" ? "var(--ok-soft)" : tone === "miss" ? "var(--erosion-soft)" : "var(--panel-2)";
  return <span className="chip-s" style={{ background: bg, borderColor: "transparent", color: "var(--text)" }}>{id}</span>;
}

export default function Validation() {
  const v = useJson<ValidationFile>("validation.json");
  if (v === null) return <Loading what="the evidence" />;
  if (!v.model) return <ErrorBox error="validation.json is missing. Run python -m src.pipeline.export_evidence." />;
  const m = v.model.models;
  const ship = m.logistic;
  const w20 = ship.watch.find((w) => w.share === 0.2)!;
  const replay = Object.values(v.season_replay).sort((a, b) => a.date.localeCompare(b.date));
  const first = replay[0];
  const cm = v.bank_noise.common_mode_m;
  const maxCm = Math.max(...Object.values(cm).flat().map(Math.abs), 1);
  const dr = v.decision_replay;
  const strategies = ["nodinajar", "most_people", "latest_visible_loss", "even_spread"];
  const sName: Record<string, string> = { nodinajar: "NodiNajar", most_people: "Most people", latest_visible_loss: "Latest visible loss", even_spread: "Even spread" };

  return (
    <>
      <main className="page">
        <div className="page-head">
          <div>
            <div className="eyebrow">Evidence</div>
            <h2>What holds up, what does not, and how we know</h2>
            <p>Every number here is recomputed by the pipeline from the radar results, the newspaper record and the model outputs ({v.status}). Where a test went against us, it stays on this page.</p>
          </div>
          <span className="pill grey">Generated {fmtDate(v.generated)}</span>
        </div>

        <section className="grid g-4" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))" }}>
          <Kpi label="Radar water vs NASA OPERA" value={v.water.dates.map((d) => d.water_f1.toFixed(2)).join(" / ")} unit="F1"
            foot={`kappa ${v.water.dates.map((d) => d.kappa.toFixed(2)).join(" / ")} on ${v.water.dates.length} cloud-free dates`} accent="#0f6f78" />
          <Kpi label="Smallest real bank change" value={nf(v.bank_noise.detectable_95_m)} unit="m"
            foot={`noise ${v.bank_noise.sigma_m} m per 12 days; alerts start at ${v.bank_noise.threshold_m} m`} accent="#d0901c" />
          <Kpi label="Model on unseen bank" value={ship.auc.toFixed(2)} unit="AUC"
            foot={`95% CI ${v.model.ci.auc_95[0].toFixed(2)}–${v.model.ci.auc_95[1].toFixed(2)} · permutation p = ${v.model.permutation_p}`} accent="#7356d0" />
          <Kpi label={`Watch list on ${fmtDate(first.date)}`} value={`${first.caught.length} of ${first.lost_new_land.length}`}
            foot="stretches that later lost new land were on the top-20% list" accent="#3b8a5f" />
          <Kpi label="Planner vs exact optimum" value={v.planner.worst_greedy_share_of_optimal ? pc(v.planner.worst_greedy_share_of_optimal) : "–"}
            foot="worst case over 55 crew and shelter settings" accent="#cf4a2f" />
        </section>

        <section className="grid g-2" style={{ marginTop: 18 }}>
          <div className="card">
            <h3>1 · Are the radar water maps right?</h3>
            <p className="sub">NISAR water mask vs {v.water.reference} on the same day, cloud-free pixels only ({v.water.grid}).</p>
            <div className="table-wrap"><table className="data" style={{ minWidth: 0 }}>
              <thead><tr><th>Date</th><th>Agreement</th><th>&quot;All land&quot; baseline</th><th>Water IoU</th><th>Water F1</th><th>Kappa</th></tr></thead>
              <tbody>{v.water.dates.map((d) => (
                <tr key={d.date}><td>{fmtDate(d.date)}</td><td className="num">{d.agreement_pct}%</td><td className="num muted">{d.all_land_baseline_pct}%</td>
                  <td className="num">{d.water_iou_pct}%</td><td className="num"><b>{d.water_f1.toFixed(2)}</b></td><td className="num"><b>{d.kappa.toFixed(2)}</b></td></tr>))}</tbody>
            </table></div>
            <p className="note">{v.water.reading} Water precision / recall: {v.water.dates.map((d) => `${d.water_precision_pct}% / ${d.water_recall_pct}%`).join(" and ")}. {nf(v.water.dates.reduce((a, d) => a + d.pixels_compared, 0))} pixels compared; cloud covered the rest.</p>
          </div>

          <div className="card">
            <h3>2 · How noisy is the measured bank?</h3>
            <p className="sub">{v.bank_noise.segments} segments of 500 m on both banks, {nf(v.bank_noise.intervals)} twelve-day intervals.</p>
            <div className="ctrl-title">Bank-wide shift per interval (removed before modelling)</div>
            <div style={{ display: "grid", gap: 6 }}>
              {v.bank_noise.dates.slice(1).map((d, i) => (
                <div key={d} style={{ display: "grid", gridTemplateColumns: "70px 1fr 1fr", gap: 8, alignItems: "center", fontSize: 12.5 }}>
                  <span className="muted">{fmtDate(d)}</span>
                  {(["west", "east"] as const).map((s) => (
                    <div key={s} title={`${s} bank ${cm[s][i]} m`} style={{ display: "flex", alignItems: "center", gap: 6 }}>
                      <div style={{ flex: 1 }}><Bar value={Math.abs(cm[s][i])} max={maxCm} color={Math.abs(cm[s][i]) > v.bank_noise.detectable_95_m ? "#cf4a2f" : "#9aa5a8"} /></div>
                      <span className="num" style={{ width: 52, textAlign: "right" }}>{cm[s][i] > 0 ? "+" : ""}{cm[s][i]} m</span>
                    </div>))}
                </div>))}
              <div style={{ display: "grid", gridTemplateColumns: "70px 1fr 1fr", gap: 8, fontSize: 11.5 }} className="dim"><span /><span>west bank</span><span>east bank</span></div>
            </div>
            <p className="note">On 17 Aug the whole west bank appeared to move {Math.abs(cm.west[3])} m toward the river and back {cm.west[4]} m on the next pass. Land does not do that; water level or the radar threshold does. After removing that shift the noise of one segment is {v.bank_noise.sigma_m} m (was {v.bank_noise.sigma_raw_m} m), so changes under {v.bank_noise.detectable_95_m} m are not called real.</p>
          </div>
        </section>

        <section className="card" style={{ marginTop: 18 }}>
          <h3>3 · Does the model predict new land loss?</h3>
          <p className="sub">{v.model.label}. {v.model.method}. Each 5 km block of bank is predicted by a model that never saw it.</p>
          <div className="table-wrap"><table className="data">
            <thead><tr><th>Model</th><th>AUC</th><th>Avg precision</th><th>Brier</th><th>Top 10% caught</th><th>Top 20% caught</th><th>Top 30% caught</th></tr></thead>
            <tbody>{Object.entries(m).map(([k, s]) => (
              <tr key={k} style={k === "logistic" ? { fontWeight: 700 } : undefined}><td>{MODEL_NAME[k] ?? k}</td><td className="num">{s.auc.toFixed(3)}</td>
                <td className="num">{s.average_precision.toFixed(3)}</td><td className="num">{s.brier == null ? "–" : s.brier.toFixed(4)}</td>
                {s.watch.map((w) => <td key={w.share} className="num">{w.caught} / {w.losses}</td>)}</tr>))}</tbody>
          </table></div>
          <div className="grid g-3" style={{ marginTop: 16 }}>
            <div>
              <div className="ctrl-title">If you can watch only 20% of the bank</div>
              <p style={{ margin: 0 }}>The shipped model puts <b>{w20.caught} of {w20.losses}</b> later losses on the list ({pc(w20.recall)}; 95% CI {pc(v.model.ci.recall_top20_95[0])}–{pc(v.model.ci.recall_top20_95[1])}). Shuffling the labels {""}
                and refitting gives an AUC this high in {(v.model.permutation_p * 100).toFixed(1)}% of tries.</p>
            </div>
            <div>
              <div className="ctrl-title">Signals, chosen by the same test</div>
              {v.model.feature_selection.map((f) => (
                <div key={f.features.join()} style={{ display: "flex", justifyContent: "space-between", fontSize: 13.5, padding: "3px 0", fontWeight: f.chosen ? 700 : 400 }}>
                  <span>{f.features.map((x) => FEATURE_NAME[x] ?? x).join(" + ")}{f.chosen && " ✓"}</span><span className="num">AUC {f.auc.toFixed(3)}</span></div>))}
            </div>
            <div>
              <div className="ctrl-title">Calibration (out of block)</div>
              {v.model.calibration.map((c) => (
                <div key={c.from} style={{ display: "flex", justifyContent: "space-between", fontSize: 13.5, padding: "3px 0" }}>
                  <span>{pc(c.from)}–{pc(c.to)} <span className="dim">({c.n})</span></span><span className="num">said {pc(c.mean_p)} · saw {pc(c.observed)}</span></div>))}
            </div>
          </div>
          <div className="callout" style={{ marginTop: 16 }}>
            <b>What we claimed before, and why we changed it.</b> Version 1 reported AUC {v.model.v1_as_reported.auc} and Brier {v.model.v1_as_reported.brier} (base {v.model.v1_as_reported.base_brier}) on {v.model.v1_as_reported.rows} rows from {v.model.v1_as_reported.stretches} stretches. {v.model.v1_as_reported.why_replaced}
          </div>
          <ul className="note" style={{ paddingLeft: 26, marginTop: 12 }}>{v.model.limits.map((l) => <li key={l}>{l}</li>)}</ul>
        </section>

        <section className="grid g-2" style={{ marginTop: 18 }}>
          <div className="card">
            <h3>4 · Replay: would it have warned in time?</h3>
            <p className="sub">The 2026 season replayed with only what was known on each date. Green: on the watch list and later lost land. Red: lost land but not on the list.</p>
            {replay.map((r) => (
              <div key={r.date} style={{ marginTop: 12 }}>
                <div className="ctrl-title">Watch list issued {fmtDate(r.date)} · {r.watch_ids.length} of {r.n} segments · caught {r.caught.length} of {r.lost_new_land.length}</div>
                <div className="chips">{r.lost_new_land.map((id) => <Chip key={id} id={id} tone={r.caught.includes(id) ? "ok" : "miss"} />)}</div>
              </div>))}
            <div className="ctrl-title" style={{ marginTop: 18 }}>Against dated newspaper reports</div>
            <div className="table-wrap"><table className="data" style={{ minWidth: 0 }}>
              <thead><tr><th>Report</th><th>Stretch</th><th>Radar detected</th><th>Forecast watch list</th></tr></thead>
              <tbody>{v.news_replay.map((n) => (
                <tr key={n.event}><td style={{ whiteSpace: "normal" }}><a href={n.url} target="_blank" rel="noreferrer">{n.source}</a>, {fmtDate(n.event_date)}<div className="dim" style={{ fontSize: 12 }}>{n.place}</div></td>
                  <td>{n.stretch}</td><td className="num">{n.detected_lead_days == null ? "–" : n.detected_lead_days >= 0 ? `${n.detected_lead_days} d before the report` : `${-n.detected_lead_days} d after`}</td>
                  <td>{n.watch_lead_days == null ? <span className="pill amber">not listed</span> : n.watch_lead_days >= 0 ? `${n.watch_lead_days} d early` : `${-n.watch_lead_days} d late`}</td></tr>))}</tbody>
            </table></div>
            <p className="note warn">Two layers, two answers. Radar detection (the measured, confirmed retreat on the map) saw the Chauhali loss before one of the two reports. The forecast watch list did not foresee {v.news_replay[0]?.stretch}: it lost land suddenly, with little loss before, and a model built on &quot;land lost so far&quot; cannot see that kind of event coming. Of {v.news_scorecard ? Object.values(v.news_scorecard.counts).reduce((a, b) => a + b, 0) : "the"} reports, {v.news_scorecard?.on_bank ?? 0} fall on the measured outer bank; the rest are on chars, minor channels or named only to the union. Geolocating them is open work.</p>
          </div>

          <div className="card">
            <h3>5 · Do the plans protect more people?</h3>
            <p className="sub">Crews placed on {fmtDate(dr.issued)} among {dr.stretches_considered} map stretches. Score: people living on stretches that then lost ≥ 30 m of new land ({nf(dr.people_on_stretches_that_lost_land)} people in total).</p>
            <div className="table-wrap"><table className="data" style={{ minWidth: 0 }}>
              <thead><tr><th>Crews</th>{strategies.map((s) => <th key={s}>{sName[s]}</th>)}</tr></thead>
              <tbody>{dr.by_crews.map((r) => {
                const top = Math.max(...strategies.map((s) => r[s]));
                return (<tr key={r.crews}><td className="num">{r.crews}</td>{strategies.map((s) => (
                  <td key={s} className="num" style={r[s] === top && top > 0 ? { fontWeight: 800, color: "var(--monsoon-2)" } : undefined}>{nf(r[s])}</td>))}</tr>);
              })}</tbody>
            </table></div>
            <p className="note warn">One season, eight stretches that lost new land: no strategy wins every row. NodiNajar wins with more crews; with 3 to 5 crews the largest villages happened to sit on eroding banks. The forward-looking comparison on the <Link href="/plan/">Plan page</Link> uses the model&apos;s chances; this replay uses what happened.</p>
            <div className="ctrl-title" style={{ marginTop: 16 }}>Greedy plan vs exact optimum (mixed-integer program)</div>
            <p style={{ margin: 0 }}>Over 55 settings of crews (0–10) and shelter (0–2,000 places), the instant plan in the browser reaches at least <b>{v.planner.worst_greedy_share_of_optimal ? pc(v.planner.worst_greedy_share_of_optimal) : "–"}</b> of the true optimum.</p>
          </div>
        </section>

        <section className="grid g-2" style={{ marginTop: 18 }}>
          <div className="card">
            <h3>Tested and not used</h3>
            <p className="sub">Signals that sounded right but did not predict new land loss on held-out bank.</p>
            {v.rejected_signals.map((r) => (
              <div key={r.signal} className="res-block"><b>{r.signal}</b><div className="muted" style={{ fontSize: 13.5 }}>AUC {r.auc.toFixed(2)} · {r.verdict}</div></div>))}
          </div>
          <div className="card">
            <h3>Next checks</h3>
            <ol className="steps" style={{ marginTop: 12 }}>
              <li><span><b>Second sensor (Sentinel-2)</b><span className="muted">{(() => {
                const m = v.second_sensor?.measure, f = v.second_sensor?.forecast;
                if (!m && !f) return "Optical bank lines before and after the monsoon, and after the last radar pass (tools/s2_bankcheck.py).";
                return <>
                  {m && <>Measurement, {fmtDate(m.before.date)} → {fmtDate(m.after.date)}: where radar measured at least {m.large_losses?.radar_at_least_m} m of loss, Sentinel-2 also saw at least 30 m on {m.large_losses?.optical_also_lost} of {m.large_losses?.segments} segments (median {m.large_losses?.optical_median_m} m); where radar saw under 30 m, the optical median is {m.large_losses?.optical_median_where_radar_under_30_m} m. Over all {m.score.segments} segments the rank agreement is weak (Spearman ρ {m.score.spearman_rho}): the dry-season waterline wanders on low sandy banks and this window is longer than the radar season. </>}
                  {f && <>Forecast after the last radar pass, {fmtDate(f.before.date)} → {fmtDate(f.after.date)}: only {f.score.lost_land} of {f.score.segments} segments lost at least 30 m as the flood receded; {f.score.caught_by_watch_list} of them were on the watch list ({f.score.watch_list_size} segments{f.score.auc != null ? `, AUC ${f.score.auc}` : ""}). So few events cannot establish skill; the 2027 monsoon is the real test.</>}
                </>;
              })()}</span></span></li>
              <li><span><b>Ground truth on site</b><span className="muted">BWDB Sirajganj and union parishads: dated photos at the top 10 stretches; geolocate the {v.news_scorecard?.counts.unscorable ?? 0} reports named only to a union.</span></span></li>
              <li><span><b>More seasons</b><span className="muted">NISAR 2027 and Sentinel-1 back to 2016. The challenger model is re-scored on every pass and promoted only if it wins on unseen bank.</span></span></li>
            </ol>
          </div>
        </section>
      </main>
      <Footer />
    </>
  );
}
