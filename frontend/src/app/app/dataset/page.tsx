"use client";

import { useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Bars, Check, ErrorBox, Loading, Stat, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { label, when } from "@/lib/format";

type Band = { band: string; records: number; target: number; met: boolean };
type Stats = {
  total: number; sale: number; rent: number; unique_codes: number; by_budget_band: Band[];
  by_country: Record<string, number>; by_city: Record<string, number>; by_property_type: Record<string, number>;
  by_availability: Record<string, number>; by_construction_status: Record<string, number>; by_data_source: Record<string, number>;
  incomplete_records: number; incomplete_by_field: Record<string, number>; duplicate_records: number; duplicate_descriptions: number;
  invalid_coordinates: number; invalid_currency: number; demo_records: number; demo_records_unlabelled: number;
  nearby_places: number; nearby_places_by_category: Record<string, number>;
};
type Validation = { ok: boolean; checked_at: string; checked_by: string; checks: { check: string; ok: boolean; detail: string }[] };

const top = (o: Record<string, number>, n = 12): [string, number][] =>
  Object.entries(o).sort((a, b) => b[1] - a[1]).slice(0, n).map(([k, v]) => [label(k), v]);

function Dataset() {
  const me = useMe();
  const d = useLoad<{ stats: Stats; last_validation: Validation | null }>("/api/admin/dataset");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function validate() {
    setBusy(true); setErr(null);
    try { await api("/api/admin/dataset/validate", { method: "POST" }); d.reload(); }
    catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  }
  const s = d.data?.stats;
  const v = d.data?.last_validation;
  return (
    <>
      {can(me, "imports.manage") && <div className="row" style={{ justifyContent: "flex-end", marginBottom: 12 }}>
        <button className="btn primary" disabled={busy} onClick={validate}>{busy ? "Validating…" : "Run validation"}</button></div>}
      {d.error ? <ErrorBox error={d.error} retry={d.reload} /> : !s ? <Loading rows={8} /> : (
        <div className="stack">
          <p className="notice small">Every record counted here is read from the database now. Demo records are synthetic: projects, builders, prices, legal status and nearby places are generated for demonstration and are not verified.</p>
          {err && <ErrorBox error={err} />}
          <div className="grid g4">
            <Stat value={s.total.toLocaleString()} label="Records stored" hint={`${s.sale.toLocaleString()} for sale, ${s.rent} to rent`} />
            <Stat value={s.unique_codes.toLocaleString()} label="Unique property codes" />
            <Stat value={s.incomplete_records} label="Incomplete records" hint={Object.keys(s.incomplete_by_field).join(", ") || "none missing"} />
            <Stat value={s.duplicate_records} label="Duplicate records" hint={`${s.duplicate_descriptions} repeated descriptions`} />
            <Stat value={s.invalid_coordinates} label="Invalid coordinates" />
            <Stat value={s.invalid_currency} label="Invalid currency values" />
            <Stat value={s.demo_records.toLocaleString()} label="Synthetic (demo) records" hint={`${s.demo_records_unlabelled} without the synthetic label`} />
            <Stat value={s.nearby_places.toLocaleString()} label="Nearby places (synthetic)" />
          </div>
          <section className="card stack-s">
            <div className="between"><h3>Validation</h3>{v ? <span className="small muted">{v.ok ? "All checks passed" : "Some checks failed"} · {when(v.checked_at)} by {v.checked_by}</span> : <span className="small muted">Not run yet</span>}</div>
            {v && <div className="table-wrap"><table><tbody>{v.checks.map((c) => (
              <tr key={c.check}><td>{c.check}</td><td><Check ok={c.ok} /></td><td className="small muted">{c.detail}</td></tr>))}</tbody></table></div>}
          </section>
          <section className="card stack-s">
            <h3>Budget bands (sale listings, prices in INR)</h3>
            <div className="table-wrap"><table>
              <thead><tr><th>Band</th><th>Records</th><th>Target</th><th /></tr></thead>
              <tbody>{s.by_budget_band.map((b) => (
                <tr key={b.band}><td>{b.band}</td><td className="num">{b.records}</td><td className="num">{b.target}</td><td><Check ok={b.met} /></td></tr>))}</tbody>
            </table></div>
          </section>
          <div className="grid g2" style={{ alignItems: "start" }}>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Countries</h3><Bars rows={top(s.by_country)} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Cities (top 12 of {Object.keys(s.by_city).length})</h3><Bars rows={top(s.by_city)} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Property types</h3><Bars rows={top(s.by_property_type, 20)} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Construction status</h3><Bars rows={top(s.by_construction_status)} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Availability</h3><Bars rows={top(s.by_availability)} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Nearby places by category</h3><Bars rows={top(s.nearby_places_by_category, 20)} /></section>
          </div>
        </div>
      )}
    </>
  );
}

export default function DatasetPage() {
  return <Shell title="Property dataset"><Dataset /></Shell>;
}
