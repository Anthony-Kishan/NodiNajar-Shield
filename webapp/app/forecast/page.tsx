"use client";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { Area, CartesianGrid, ComposedChart, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { ErrorBox, Loading } from "@/components/Bits";
import { Footer } from "@/components/Shell";
import { Bar, Dial, PersonGlyph, RibbonLegend, Ring, RiverRibbon, probColor } from "@/components/Visuals";
import { useRiver } from "@/lib/data";
import { useJson } from "@/lib/extra";
import { fmtDate, nf } from "@/lib/format";
import { MODEL_NAMES, pct, type ExposureFile, type HazardFile, type OutlookFile, type PrioritiesFile } from "@/lib/shield";

const axis = { stroke: "#7d8b8e", tick: { fill: "#7d8b8e", fontSize: 11.5 }, tickLine: false, axisLine: { stroke: "#ebe4d7" } };
const tip = { contentStyle: { background: "#fff", border: "1px solid #e7e0d3", borderRadius: 14, color: "#15282e", fontSize: 12.5, boxShadow: "0 12px 32px rgba(21,40,46,.12)" } };
const SHORT: Record<string, string> = {
  lost_so_far_m: "Land lost so far", neighbours_lost_m: "Neighbours eroding",
  last_change_m: "Moved last pass", prev_change_m: "Moved before that", position_m: "Total movement", trend_m_per_12d: "Steady trend",
  water_km2: "River size", water_change_km2: "River change", rain_mm: "Recent rain", east_bank: "Bank side", river_rising_next: "River rising",
};
type Scen = "river_rising" | "river_not_rising";
type FilterMode = "all" | "watch" | "red";
interface Eval { models: Record<string, { auc: number; watch: { share: number; caught: number; losses: number }[] }>; ci: { auc_95: [number, number] } }

function RiverCard({ o }: { o: OutlookFile | null }) {
  if (!o) return (
    <div className="card tint-river"><h3>River outlook</h3><p className="muted">Not fetched in this build. Run <code>python tools/fetch_outlook.py</code>.</p></div>
  );
  const g = o.gauges[0];
  const rows = g.days.map((d) => ({ date: d.date, q: d.q, band: d.clim_p50 !== null && d.clim_p90 !== null ? [d.clim_p50, d.clim_p90] : null, p50: d.clim_p50 }));
  return (
    <div className="card tint-river">
      <div className="card-head">
        <div><h3>The river, next 30 days</h3><p className="sub">{g.name} · Copernicus GloFAS v4 · fetched {fmtDate(o.fetched_utc.slice(0, 10))}</p></div>
        <span className="pill blue">MODEL FORECAST</span>
      </div>
      <div className="river-grid">
        <div style={{ textAlign: "center" }}>
          <Dial pct={g.today.pct} size={190} />
          <div style={{ fontFamily: "var(--display)", fontSize: 24, fontWeight: 600, textTransform: "capitalize", marginTop: -4 }}>{g.today.band}</div>
          <div className="muted" style={{ fontSize: 12.5 }}>{g.trend_7d.trend} next 7 days</div>
        </div>
        <ResponsiveContainer width="100%" height={210} minWidth={0}>
          <ComposedChart data={rows} margin={{ top: 8, right: 8, left: -8, bottom: 0 }}>
            <defs>
              <linearGradient id="qfill" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#0f7c8c" stopOpacity={0.35} /><stop offset="1" stopColor="#0f7c8c" stopOpacity={0.02} /></linearGradient>
            </defs>
            <CartesianGrid stroke="#ebe4d7" strokeDasharray="3 4" vertical={false} />
            <XAxis dataKey="date" {...axis} tickFormatter={(d: string) => fmtDate(d)} minTickGap={34} />
            <YAxis {...axis} width={52} tickFormatter={(v: number) => `${Math.round(v / 1000)}k`} />
            <Tooltip {...tip} labelFormatter={(d) => fmtDate(String(d), true)}
              formatter={((v: number | number[], n: string) => [Array.isArray(v) ? `${nf(v[0])}–${nf(v[1])} m³/s` : `${nf(v)} m³/s`, n]) as never} />
            <Area dataKey="band" name="usual range, past years" fill="#d0901c" fillOpacity={0.12} stroke="none" />
            <Line dataKey="p50" name="median, past years" stroke="#b9a98a" strokeDasharray="4 4" dot={false} strokeWidth={1.5} />
            <Area dataKey="q" name="GloFAS discharge" stroke="#0f7c8c" strokeWidth={2.6} fill="url(#qfill)" />
            <ReferenceLine x={g.today.date} stroke="#15282e" strokeDasharray="3 3" label={{ value: "today", fill: "#5d6e72", fontSize: 11, position: "insideTopRight" }} />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      {o.basin_rain.median_mm !== null && (
        <p className="note">Rain upstream next {o.basin_rain.days} days (NOAA GFS): typical {o.basin_rain.median_mm} mm, wettest {o.basin_rain.wettest} {o.basin_rain.max_mm} mm.</p>
      )}
    </div>
  );
}

export default function Forecast() {
  const router = useRouter();
  const { data, error } = useRiver();
  const hz = useJson<HazardFile>("hazard.json");
  const ex = useJson<ExposureFile>("exposure.json");
  const pri = useJson<PrioritiesFile>("priorities.json");
  const ol = useJson<OutlookFile>("outlook.json");
  const [showAll, setShowAll] = useState(false);
  const [filter, setFilter] = useState<FilterMode>("all");
  const active: Scen = "river_not_rising"; // v2 does not take the river outlook as an input; the outlook escalates alert levels

  const rows = useMemo(() => {
    if (!hz) return [];
    const exp = new Map((ex?.stretches ?? []).map((e) => [e.id, e]));
    const pr = new Map((pri?.stretches ?? []).map((e) => [e.id, e]));
    return hz.stretches.filter((s) => s.scenarios).map((s) => ({
      id: s.id, level: s.level, p: s.scenarios![active].p,
      driver: s.scenarios![active].drivers[0], exp: exp.get(s.id), pri: pr.get(s.id),
    })).sort((a, b) => b.p - a.p || (a.id < b.id ? -1 : 1));
  }, [hz, ex, pri, active]);
  const prob = useMemo(() => new Map(rows.map((r) => [r.id, r.p])), [rows]);
  const people = useMemo(() => new Map((ex?.stretches ?? []).map((e) => [e.id, e.people_in_high_zone_est || e.people_est])), [ex]);

  if (error) return <ErrorBox error={error} />;
  if (!data || !hz) return <Loading what="the forecast" />;
  const segs = data.segments.features.map((f) => f.properties);
  const ev = (hz as unknown as { evaluation?: Eval }).evaluation;
  const best = ev?.models[hz.model];
  const w20 = best?.watch.find((w) => w.share === 0.2);
  const watchAll = (hz.segments ?? []).filter((x) => x.watch);
  const watchIds = new Set(watchAll.map((x) => x.id));
  const likely = rows.filter((r) => watchIds.has(r.id)).length;
  const filteredRows = rows.filter((r) => (filter === "watch" ? watchIds.has(r.id) : filter === "red" ? r.level === "red" : true));
  const shown = showAll ? filteredRows : filteredRows.slice(0, 12);
  const models = ev ? Object.entries(ev.models).sort((a, b) => b[1].auc - a[1].auc) : [];
  const pMax = Math.max(0.5, ...rows.map((r) => r.p));

  return (
    <>
      <main className="page">
        <div className="page-head">
          <div>
            <div className="eyebrow">AI model forecast · new land loss</div>
            <h2>Which stretches lose land next</h2>
            <p>A statistical model, tested on stretches of bank it never saw, gives each 500 m of bank the chance of losing at least 30 m of new land in the coming weeks. It ranks the bank; the top of the list is the watch list.</p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <span className="pill violet">MODEL FORECAST</span>
            <Link className="pill blue" href="/validation/">How it was tested →</Link>
          </div>
        </div>

        <section className="grid g-3">
          <div className="card lift ring-card">
            <Ring value={likely} total={rows.length} color="#cf4a2f" label={<><b>{likely}</b><span>of {rows.length}</span></>} />
            <div><h3>On the watch list</h3><p className="muted" style={{ margin: 0, fontSize: 13.5 }}>Map stretches in the top 20% of all {hz.n_segments ?? ""} bank segments ({watchAll.length} segments in total).</p></div>
          </div>
          <div className="card lift ring-card">
            <Ring value={(best?.auc ?? 0.5) - 0.5} total={0.5} color="#7356d0" label={<><b>{best ? best.auc.toFixed(2) : "–"}</b><span>AUC</span></>} />
            <div><h3>Tested on unseen bank</h3><p className="muted" style={{ margin: 0, fontSize: 13.5 }}>{w20 ? <>Watching the top 20% would have caught {w20.caught} of {w20.losses} later losses. 95% CI of AUC {ev!.ci.auc_95[0].toFixed(2)}–{ev!.ci.auc_95[1].toFixed(2)}.</> : "…"}</p></div>
          </div>
          <div className="card lift ring-card">
            <Ring value={ex?.totals.people_in_high_zone_est ?? 0} total={ex?.totals.people_est ?? 1} color="#7356d0"
              label={<><b>{ex ? nf(ex.totals.people_in_high_zone_est) : "–"}</b><span>people</span></>} />
            <div><h3>In the way</h3><p className="muted" style={{ margin: 0, fontSize: 13.5 }}>Live where the high-end forecast reaches within 36 days, out of {ex ? nf(ex.totals.people_est) : "–"} near the moving banks.</p></div>
          </div>
        </section>

        <section className="card" style={{ marginTop: 18 }}>
          <div className="card-head" style={{ flexWrap: "wrap" }}>
            <div><h3>Risk along the river</h3><p className="sub">Each dot is a 500 m stretch. Colour is the chance of new land loss; size is people in the way. Hover or tap a dot.</p></div>
            <Link className="btn sm" href="/plan/">Turn this into a plan →</Link>
          </div>
          <div className="ribbon-wrap light">
            <RiverRibbon banklines={data.banklines} segs={segs.filter((s) => prob.has(s.id))} bbox={data.manifest.aoi_bbox} prob={prob} people={people}
              onPick={(id) => router.push(`/map/?seg=${id}`)} />
            <RibbonLegend mode="prob" />
            <div className="ribbon-hint">← swipe to see the whole river →</div>
          </div>
        </section>

        <section className="grid g-3" style={{ marginTop: 18 }}>
          <div className="card span-2">
            <div className="card-head" style={{ flexWrap: "wrap", marginBottom: 12 }}>
              <div><h3 style={{ marginBottom: 2 }}>Ranked by chance of new land loss</h3><p className="sub" style={{ marginBottom: 0 }}>From the last radar pass ({fmtDate(hz.from_pass, true)}). The chip shows what pushed the forecast most.</p></div>
              <div className="chips" role="group" aria-label="Filter stretches">
                <button type="button" className="chip" aria-pressed={filter === "all"} onClick={() => setFilter("all")}>All ({rows.length})</button>
                <button type="button" className="chip" aria-pressed={filter === "watch"} onClick={() => setFilter("watch")}>Watch list ({likely})</button>
                <button type="button" className="chip" aria-pressed={filter === "red"} onClick={() => setFilter("red")}>High risk ({rows.filter((r) => r.level === "red").length})</button>
              </div>
            </div>
            <div className="prob-list">
              {shown.map((r) => (
                <Link key={r.id} href={`/map/?seg=${r.id}`} className="prob-row">
                  <span className="prob-id"><span className={`lvl-dot ${r.level}`} />{r.id}{watchIds.has(r.id) && <span className="dim" title="watch list"> ●</span>}</span>
                  <Bar value={r.p} max={pMax} color={probColor(r.p / pMax)} />
                  <span className="prob-pct num">{pct(r.p)}</span>
                  <span className="prob-driver"><span className="chip-s" title={r.driver?.label}>{r.driver ? `${r.driver.effect >= 0 ? "▲" : "▼"} ${SHORT[r.driver.feature] ?? r.driver.label}` : "–"}</span></span>
                  <span className="prob-people people-chip num"><PersonGlyph /> {r.exp ? nf(r.exp.people_in_high_zone_est) : "–"}</span>
                </Link>
              ))}
            </div>
            {filteredRows.length > 12 && (
              <button type="button" className="btn sm" style={{ marginTop: 12 }} onClick={() => setShowAll(!showAll)}>
                {showAll ? "Show top 12" : `Show all ${filteredRows.length}`}
              </button>
            )}
          </div>
          <div className="card">
            <h3>How good is it?</h3>
            <p className="sub">AUC on 5 km blocks of bank each model never saw. Longer bar = better; 0.5 is a coin toss.</p>
            <div className="skill">
              {models.map(([k, mm]) => (
                <div key={k} className={`skill-row${k === hz.model ? " best" : ""}`}>
                  <span>{MODEL_NAMES[k] ?? k.replace(/_/g, " ")}{k === hz.model && " ★"}</span>
                  <Bar value={Math.max(mm.auc - 0.5, 0)} max={0.5} color={k === hz.model ? "#7356d0" : "#cfc6b4"} />
                  <span className="num" style={{ textAlign: "right" }}>{mm.auc.toFixed(2)}</span>
                </div>
              ))}
            </div>
            <p className="note">★ is the model in use. The 10-signal boosted model is kept as a challenger and promoted only if it wins on unseen bank. Full test: <Link href="/validation/">Evidence</Link>.</p>
            <details className="more-info">
              <summary>Limits</summary>
              <ul className="muted" style={{ fontSize: 13, paddingLeft: 18 }}>{(hz.limits ?? []).map((l) => <li key={l}>{l}</li>)}</ul>
            </details>
          </div>
        </section>

        <section style={{ marginTop: 18 }}><RiverCard o={ol} /></section>
      </main>
      <Footer />
    </>
  );
}
