"use client";

import { useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Bars, ErrorBox, Loading, Stat, useLoad } from "@/components/ui";
import { api } from "@/lib/api";

type Scoring = { model_version: string; weights: Record<string, number>; thresholds: { hot: number; warm: number };
  labels: Record<string, string>; by_category: Record<string, number>; score_history_rows: number;
  funnel: { engaged_prospects: number; serious_buyers_hot: number; conversion: number | null; target_kpi: number; note: string } };

function Scoring() {
  const me = useMe();
  const admin = can(me, "settings.manage");
  const d = useLoad<Scoring>("/api/admin/lead-scoring");
  const [w, setW] = useState<Record<string, number> | null>(null);
  const [t, setT] = useState<{ hot: number; warm: number } | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  if (d.error) return <ErrorBox error={d.error} retry={d.reload} />;
  if (!d.data) return <Loading rows={6} />;
  const x = d.data;
  const weights = w || x.weights;
  const th = t || x.thresholds;
  const total = Object.values(weights).reduce((a, b) => a + b, 0);
  async function save() {
    try { await api("/api/admin/lead-scoring", { method: "PUT", json: { weights, thresholds: th } }); setMsg({ ok: true, text: "Saved. Rescore to apply it to existing leads." }); setW(null); setT(null); d.reload(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  async function rescore() {
    try { const r = await api<{ rescored: number }>("/api/admin/lead-scoring/rescore", { method: "POST" }); setMsg({ ok: true, text: `${r.rescored} leads rescored.` }); d.reload(); }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }); }
  }
  const f = x.funnel;
  return (
    <>
      <div className="stack">
        <div className="grid g4">
          <Stat value={x.by_category.hot || 0} label="Hot" hint={`score ${th.hot} or more`} />
          <Stat value={x.by_category.warm || 0} label="Warm" hint={`${th.warm}–${th.hot - 1}`} />
          <Stat value={x.by_category.cold || 0} label="Cold" hint={`below ${th.warm}`} />
          <Stat value={f.conversion == null ? "—" : `${Math.round(f.conversion * 100)}%`} label="Engaged prospects who are hot" hint={`${f.serious_buyers_hot} of ${f.engaged_prospects}; target ${Math.round(f.target_kpi * 100)}%`} />
        </div>
        <p className="small muted">{f.note}</p>
        <div className="grid g2" style={{ alignItems: "start" }}>
          <section className="card stack-s"><div className="between"><h3>Model ({x.model_version})</h3><span className={`small ${total === 100 ? "muted" : ""}`} style={total === 100 ? {} : { color: "var(--bad)" }}>Total {total} / 100</span></div>
            <div className="table-wrap"><table><tbody>{Object.entries(weights).map(([k, v]) => (
              <tr key={k}><td>{x.labels[k] || k}</td><td style={{ width: 110 }}>{admin ? <input aria-label={x.labels[k]} type="number" min={0} max={100} value={v} onChange={(e) => setW({ ...weights, [k]: Number(e.target.value) })} style={{ width: 80 }} /> : v}</td></tr>))}
              <tr><td><strong>Hot from</strong></td><td>{admin ? <input aria-label="Hot threshold" type="number" value={th.hot} onChange={(e) => setT({ ...th, hot: Number(e.target.value) })} style={{ width: 80 }} /> : th.hot}</td></tr>
              <tr><td><strong>Warm from</strong></td><td>{admin ? <input aria-label="Warm threshold" type="number" value={th.warm} onChange={(e) => setT({ ...th, warm: Number(e.target.value) })} style={{ width: 80 }} /> : th.warm}</td></tr>
            </tbody></table></div>
            {admin && <div className="row"><button className="btn primary" disabled={(!w && !t) || total !== 100} onClick={save}>Save model</button><button className="btn" onClick={rescore}>Rescore all leads</button></div>}
            {msg && <p className={`notice small ${msg.ok ? "" : "bad"}`}>{msg.text}</p>}
            <p className="tiny muted">Each factor is scored from stored evidence (what the buyer said, their preferences, matches, visits and engagement), never from a guess. {x.score_history_rows} score records are kept with the evidence behind them.</p>
          </section>
          <section className="card"><h3 style={{ marginBottom: 12 }}>Distribution</h3>
            <Bars rows={(["hot", "warm", "cold"] as const).map((k) => [k.toUpperCase(), x.by_category[k] || 0])} /></section>
        </div>
      </div>
    </>
  );
}

export default function ScoringPage() {
  return <Shell title="Lead scoring"><Scoring /></Shell>;
}
