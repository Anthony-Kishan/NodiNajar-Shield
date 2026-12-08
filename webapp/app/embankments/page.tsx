"use client";
import { useMemo, useState } from "react";
import { Kpi, Loading } from "@/components/Bits";
import { Footer } from "@/components/Shell";
import { useRiver } from "@/lib/data";
import { useJson } from "@/lib/extra";
import { fmtDate, nf } from "@/lib/format";
import type { EmbankmentSection, EmbankmentsFile } from "@/lib/shield";

const COLOR = { red: "#cf4a2f", amber: "#d0901c", green: "#3b8a5f", unknown: "#9aa5a8" } as const;
const ORDER = { red: 0, amber: 1, green: 2, unknown: 3 } as const;
type StatusFilter = "all" | "red" | "amber" | "green";

function SetbackChart({ s, dates }: { s: EmbankmentSection; dates: string[] }) {
  const pts = s.setback_m.map((v, i) => ({ v, i })).filter((p): p is { v: number; i: number } => p.v != null);
  if (pts.length < 2) return <p className="muted">Not enough passes measured here.</p>;
  const W = 520, H = 180, pad = 34;
  const max = Math.max(...pts.map((p) => p.v), 350);
  const x = (i: number) => pad + (i / (dates.length - 1)) * (W - pad * 2);
  const y = (v: number) => H - pad + 6 - (v / max) * (H - pad * 1.5);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto" }} role="img" aria-label={`Setback of section ${s.id} over the season`}>
      <rect x={pad} y={y(100)} width={W - pad * 2} height={y(0) - y(100)} fill="#fcebe5" />
      <rect x={pad} y={y(300)} width={W - pad * 2} height={y(100) - y(300)} fill="#fbf1dc" />
      <line x1={pad} x2={W - pad} y1={y(0)} y2={y(0)} stroke="#cf4a2f" strokeWidth={2} />
      <text x={pad + 4} y={y(0) - 4} fontSize={10} fill="#a8371f">embankment</text>
      <polyline fill="none" stroke="#0f6f78" strokeWidth={2.5} points={pts.map((p) => `${x(p.i)},${y(p.v)}`).join(" ")} />
      {pts.map((p) => <circle key={p.i} cx={x(p.i)} cy={y(p.v)} r={3.5} fill="#0f6f78" />)}
      {dates.map((d, i) => (i % 2 === 0 || i === dates.length - 1) && <text key={d} x={x(i)} y={H - 6} fontSize={10} textAnchor="middle" fill="#7b8a8d">{fmtDate(d)}</text>)}
      <text x={4} y={y(max) + 4} fontSize={10} fill="#7b8a8d">{Math.round(max)} m</text>
    </svg>
  );
}

function MiniMap({ sections, banks, sel, pick }: { sections: EmbankmentSection[]; banks: number[][][]; sel: string | null; pick: (id: string) => void }) {
  const all = [...sections.map((s) => s.centre), ...banks.flat()];
  if (!all.length) return null;
  const lons = all.map((p) => p[0]), lats = all.map((p) => p[1]);
  const [x0, x1, y0, y1] = [Math.min(...lons), Math.max(...lons), Math.min(...lats), Math.max(...lats)];
  const W = 360, H = Math.min(760, Math.max(300, (W * (y1 - y0)) / Math.max(x1 - x0, 1e-6) / 1.1));
  const px = (lon: number) => 10 + ((lon - x0) / Math.max(x1 - x0, 1e-9)) * (W - 20);
  const py = (lat: number) => 10 + ((y1 - lat) / Math.max(y1 - y0, 1e-9)) * (H - 20);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", background: "#f3f7f6", borderRadius: 14 }} role="img" aria-label="Embankment sections and the latest river bank">
      {banks.map((l, i) => <polyline key={i} fill="none" stroke="#7fb6bb" strokeWidth={1.4} points={l.map((p) => `${px(p[0])},${py(p[1])}`).join(" ")} />)}
      {sections.map((s) => (
        <circle key={s.id} cx={px(s.centre[0])} cy={py(s.centre[1])} r={s.id === sel ? 6.5 : 3.6} fill={COLOR[s.status]} stroke={s.id === sel ? "#15282e" : "none"} strokeWidth={2}
          style={{ cursor: "pointer" }} onClick={() => pick(s.id)}><title>{`${s.id} · ${s.status} · ${s.setback_now_m ?? "–"} m`}</title></circle>))}
    </svg>
  );
}

export default function Embankments() {
  const e = useJson<EmbankmentsFile>("embankments.json");
  const { data } = useRiver();
  const [sel, setSel] = useState<string | null>(null);
  const [filter, setFilter] = useState<StatusFilter>("all");
  const sorted = useMemo(() => [...(e?.sections ?? [])].sort((a, b) => ORDER[a.status] - ORDER[b.status] || (a.days_to_contact ?? 1e9) - (b.days_to_contact ?? 1e9) || (a.setback_now_m ?? 1e9) - (b.setback_now_m ?? 1e9)), [e]);
  const visible = useMemo(() => (filter === "all" ? sorted : sorted.filter((s) => s.status === filter)), [sorted, filter]);
  const banks = useMemo(() => {
    const f = data?.banklines?.features ?? [];
    const last = Math.max(...f.map((x) => x.properties.pass), 0);
    return f.filter((x) => x.properties.pass === last).map((x) => x.geometry.coordinates as number[][]);
  }, [data]);
  if (e === null) return <Loading what="Embankment Guard" />;
  const cur = sorted.find((s) => s.id === sel) ?? visible[0] ?? sorted[0];

  return (
    <>
      <main className="page">
        <div className="page-head">
          <div>
            <div className="eyebrow">Embankment Guard</div>
            <h2>Which embankment sections is the river closing in on?</h2>
            <p>An embankment rarely fails without warning. First the river bank migrates toward it and undercuts the toe; often the crest sinks a few millimetres. NodiNajar measures the first from every NISAR pass today, and the second from radar interferometry.</p>
          </div>
          <span className={`pill ${e.ready ? "green" : "amber"}`}>{e.ready ? `${e.embankments} embankment lines · ${e.sections.length} sections` : "Waiting for embankment lines"}</span>
        </div>

        {e.ready ? (
          <>
            <section className="grid g-4">
              <Kpi label="Red sections" value={e.counts.red ?? 0} foot={e.rules?.red} accent={COLOR.red} />
              <Kpi label="Amber sections" value={e.counts.amber ?? 0} foot={e.rules?.amber} accent={COLOR.amber} />
              <Kpi label="Green sections" value={e.counts.green ?? 0} foot={`${e.section_m} m sections`} accent={COLOR.green} />
              <Kpi label="Smallest real change" value={nf(e.detectable_change_m ?? 0)} unit="m" foot="bank-line noise floor, 95%" accent="#0f6f78" />
            </section>
            <section className="grid g-3" style={{ marginTop: 18 }}>
              <div className="card">
                <h3>Map</h3><p className="sub">Dots: sections by status. Blue: river bank on {fmtDate(e.dates[e.dates.length - 1])}. Tap a dot.</p>
                <MiniMap sections={e.sections} banks={banks} sel={cur?.id ?? null} pick={setSel} />
              </div>
              <div className="card span-2">
                {cur && <>
                  <div className="card-head"><div><h3>{cur.id} · {cur.embankment}</h3><p className="sub">{nf(cur.from_m)}–{nf(cur.to_m)} m along the line · {cur.centre[1].toFixed(4)}° N, {cur.centre[0].toFixed(4)}° E</p></div>
                    <span className={`pill ${cur.status === "unknown" ? "grey" : cur.status}`}>{cur.status}</span></div>
                  <SetbackChart s={cur} dates={e.dates} />
                  <div className="emb-metrics">
                    <div><div className="ctrl-title">River now (2 passes)</div><b className="num" style={{ fontSize: 22 }}>{cur.setback_now_m == null ? "–" : `${nf(cur.setback_now_m)} m`}</b></div>
                    <div><div className="ctrl-title">Closing speed</div><b className="num" style={{ fontSize: 22 }}>{cur.closing_m_per_12d == null ? "–" : `${cur.closing_m_per_12d} m / 12 d`}</b></div>
                    <div><div className="ctrl-title">Contact in</div><b className="num" style={{ fontSize: 22 }}>{cur.days_to_contact == null ? "not closing" : `${nf(cur.days_to_contact)} days`}</b></div>
                  </div>
                  <p className="note">Bank in front: {cur.bank_segment ?? "none within 600 m"}{cur.bank_p != null && ` (chance of new land loss ${Math.round(cur.bank_p * 100)}%)`} · {nf(cur.homes_within_500m)} mapped homes within 500 m (homes are mapped near at-risk bank only){cur.settlement_mm_yr != null && ` · settlement ${cur.settlement_mm_yr} mm/yr (${cur.settlement_status})`}.</p>
                </>}
              </div>
            </section>
            <section className="card" style={{ marginTop: 18 }}>
              <div className="card-head" style={{ flexWrap: "wrap", marginBottom: 12 }}>
                <h3 style={{ margin: 0 }}>All sections, most urgent first</h3>
                <div className="chips" role="group" aria-label="Filter embankment status">
                  {(["all", "red", "amber", "green"] as const).map((k) => (
                    <button key={k} type="button" className="chip" aria-pressed={filter === k} onClick={() => setFilter(k)}>
                      {k === "all" ? `All (${sorted.length})` : `${k[0].toUpperCase()}${k.slice(1)} (${e.counts[k] ?? 0})`}
                    </button>
                  ))}
                </div>
              </div>
              <div className="table-wrap" style={{ maxHeight: 440, overflowY: "auto" }}><table className="data">
                <thead><tr><th>Section</th><th>Status</th><th>River now</th><th>Closing / 12 d</th><th>Contact in</th><th>Bank in front</th><th>Homes ≤ 500 m</th>{e.settlement && <th>Settlement</th>}</tr></thead>
                <tbody>{visible.slice(0, 200).map((s) => (
                  <tr key={s.id} aria-selected={s.id === cur?.id} onClick={() => setSel(s.id)} style={{ cursor: "pointer" }}>
                    <td><b>{s.id}</b> <span className="dim">{s.embankment}</span></td><td><span className={`pill ${s.status === "unknown" ? "grey" : s.status}`}>{s.status}</span></td>
                    <td className="num">{s.setback_now_m == null ? "–" : `${nf(s.setback_now_m)} m`}</td><td className="num">{s.closing_m_per_12d ?? "–"}</td>
                    <td className="num">{s.days_to_contact == null ? "–" : `${nf(s.days_to_contact)} d`}</td><td>{s.bank_segment ?? "–"}{s.bank_p != null && ` · ${Math.round(s.bank_p * 100)}%`}</td>
                    <td className="num">{nf(s.homes_within_500m)}</td>{e.settlement && <td className="num">{s.settlement_mm_yr ?? "–"}</td>}</tr>))}</tbody>
              </table></div>
              <p className="note">{e.rules?.trend}. Source: {e.source?.join(", ")}. Test cases: {e.events}.</p>
            </section>
          </>
        ) : (
          <section className="card tint-clay">
            <h3>The engine is built; it needs the embankment lines</h3>
            <p className="muted">Embankment Guard measures distance from the moving bank to each 250 m of embankment. It runs as soon as the embankment geometry is in the repository. Nothing is drawn until then, so no section is shown with an invented position.</p>
            <ol className="steps" style={{ marginTop: 12 }}>{(e.steps ?? []).map((s) => <li key={s}><span><code>{s}</code></span></li>)}</ol>
            <p className="note">Test cases already in the record: {e.events}.</p>
          </section>
        )}

        <section className="card" style={{ marginTop: 18 }}>
          <h3>What this can and cannot warn about yet</h3>
          <p className="muted" style={{ margin: "6px 0 0" }}>The 2026 embankment collapses reported near our box (Chauhali town protection at Khas Kaulia, Ratankandi in Sirajganj Sadar, Old Meghai in Kazipur) are on revetments built at the water&apos;s edge. There the river is always next to the structure, so &quot;how close is the river&quot; marks them red but cannot say when they will fail. Engine A is the right test for embankments set back from the river; for revetments the test is settlement and toe scour, which Engine B measures from NISAR interferometry once the interferogram stack is processed. Only 3 embankment lines (about 8 km) are mapped in OpenStreetMap here; mapping the rest with BWDB is the next step.</p>
        </section>

        <section className="grid g-2" style={{ marginTop: 18 }}>
          <div className="card">
            <h3>Engine A · River closing in <span className={`pill ${e.ready ? "green" : "blue"}`} style={{ marginLeft: 6 }}>{e.ready ? "running" : "built, tested"}</span></h3>
            <ol className="steps" style={{ marginTop: 12 }}>
              <li><span><b>Setback on every pass</b><span className="muted">Shortest distance from each 250 m section to the outer bank line, on all 8 NISAR passes.</span></span></li>
              <li><span><b>Closing speed and contact date</b><span className="muted">Theil-Sen trend of the setback. A trend counts only if the setback fell by more than the bank-line noise floor over the season.</span></span></li>
              <li><span><b>Bank in front</b><span className="muted">The hazard model&apos;s chance of new land loss for the bank segment facing the section; watch-list banks raise the section to amber.</span></span></li>
            </ol>
          </div>
          <div className="card">
            <h3>Engine B · Settlement from InSAR <span className={`pill ${e.settlement ? "green" : "blue"}`} style={{ marginLeft: 6 }}>{e.settlement ? "running" : "ready for data"}</span></h3>
            <ol className="steps" style={{ marginTop: 12 }}>
              <li><span><b>NISAR interferograms (GUNW)</b><span className="muted">L-band keeps coherence on vegetated earthen embankments. tools/fetch_gunw.py lists, downloads and crops them (Earthdata login).</span></span></li>
              <li><span><b>SBAS time series</b><span className="muted">Least-squares inversion of all interferogram pairs into millimetres per date; low-coherence pixels masked. Tested on synthetic stacks.</span></span></li>
              <li><span><b>Sections sinking faster than their neighbours</b><span className="muted">Red: at least 2× the neighbouring median and 10 mm/yr more. That is how a weak section shows before it breaches.</span></span></li>
            </ol>
          </div>
        </section>
      </main>
      <Footer />
    </>
  );
}
