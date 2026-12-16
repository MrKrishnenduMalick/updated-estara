"use client";

import { useState, type FormEvent } from "react";
import Shell from "@/components/Shell";
import { Badge, Bars, Empty, ErrorBox, Loading, Stat, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { label } from "@/lib/format";

type Status = { postgis: boolean; places: number; by_category: Record<string, number>; by_city: Record<string, number>;
  properties_with_coordinates: number; synthetic_note: string; categories: Record<string, string> };
type Place = { place_id: string; name: string; category_label: string; locality: string | null; city: string; distance_km: number; synthetic: boolean };
type Nearby = { property_id?: string; property?: string; near?: { name: string; city: string }; places: Place[];
  nearest_outside_radius?: Place | null; disclosure?: string | null; method?: string; error?: string };
type Distance = { ok: boolean; from: string; to: string; straight_line_km: number; error?: string;
  facility_comparison: { category: string; [k: string]: unknown }[]; synthetic_data: boolean };

export default function GeoPage() {
  const st = useLoad<Status>("/api/admin/geo");
  const [form, setForm] = useState({ where: "EST-IN-KOL-0001", what: "hospital", radius: "3" });
  const [res, setRes] = useState<Nearby | null>(null);
  const [pair, setPair] = useState({ a: "EST-IN-KOL-0001", b: "EST-IN-KOL-0002" });
  const [dist, setDist] = useState<Distance | null>(null);
  const [err, setErr] = useState<string | null>(null);
  async function search(e: FormEvent) {
    e.preventDefault(); setErr(null); setRes(null);
    const isCode = /^EST-/i.test(form.where.trim());
    const q = new URLSearchParams({ what: form.what, radius_km: form.radius, limit: "15", [isCode ? "property_id" : "place"]: form.where.trim().toUpperCase().startsWith("EST-") ? form.where.trim().toUpperCase() : form.where.trim() });
    try { setRes(await api<Nearby>(`/api/admin/geo/nearby?${q}`)); } catch (x) { setErr((x as Error).message); }
  }
  async function measure(e: FormEvent) {
    e.preventDefault(); setErr(null); setDist(null);
    try { setDist(await api<Distance>(`/api/admin/geo/distance?a=${encodeURIComponent(pair.a.trim().toUpperCase())}&b=${encodeURIComponent(pair.b.trim().toUpperCase())}`)); }
    catch (x) { setErr((x as Error).message); }
  }
  const s = st.data;
  return (
    <Shell title="GPS and nearby places">
      {st.error ? <ErrorBox error={st.error} retry={st.reload} /> : !s ? <Loading rows={6} /> : (
        <div className="stack">
          <p className="notice small">{s.synthetic_note} Distances are straight-line ({s.postgis ? "PostGIS geography" : "haversine formula"}), not travel distances.</p>
          <div className="grid g4">
            <Stat value={s.places.toLocaleString()} label="Places" hint={`${Object.keys(s.by_category).length} categories`} />
            <Stat value={Object.keys(s.by_city).length} label="Cities with places" />
            <Stat value={s.properties_with_coordinates.toLocaleString()} label="Properties with a position" />
            <Stat value={s.postgis ? "PostGIS" : "Fallback"} label="Spatial engine" />
          </div>
          {err && <ErrorBox error={err} />}
          <section className="card stack-s"><h3>Find places near a property or an area</h3>
            <form onSubmit={search} className="row">
              <div className="field"><label htmlFor="gw">Property code or area</label><input id="gw" value={form.where} onChange={(e) => setForm({ ...form, where: e.target.value })} /></div>
              <div className="field"><label htmlFor="gc">What</label><input id="gc" value={form.what} onChange={(e) => setForm({ ...form, what: e.target.value })} placeholder="hospital, school, metro…" /></div>
              <div className="field"><label htmlFor="gr">Radius (km)</label><input id="gr" type="number" min="0.5" max="50" step="0.5" value={form.radius} onChange={(e) => setForm({ ...form, radius: e.target.value })} style={{ width: 90 }} /></div>
              <button className="btn primary" style={{ alignSelf: "end" }}>Search</button>
            </form>
            {res && (res.places.length === 0 ? <Empty>Nothing of that kind within {form.radius} km{res.nearest_outside_radius ? `; the nearest is ${res.nearest_outside_radius.name}, ${res.nearest_outside_radius.distance_km} km away` : ""}.</Empty> : (
              <div className="table-wrap"><table><thead><tr><th>Place</th><th>Category</th><th>Area</th><th>Distance</th><th /></tr></thead>
                <tbody>{res.places.map((p) => <tr key={p.place_id}><td>{p.name}<div className="tiny muted">{p.place_id}</div></td><td className="small">{p.category_label}</td>
                  <td className="small">{[p.locality, p.city].filter(Boolean).join(", ")}</td><td className="num">{p.distance_km} km</td><td>{p.synthetic && <Badge>synthetic</Badge>}</td></tr>)}</tbody></table></div>))}
            {res?.disclosure && <p className="tiny muted">{res.disclosure}</p>}
          </section>
          <section className="card stack-s"><h3>Distance between two properties</h3>
            <form onSubmit={measure} className="row">
              <input aria-label="First property" value={pair.a} onChange={(e) => setPair({ ...pair, a: e.target.value })} />
              <input aria-label="Second property" value={pair.b} onChange={(e) => setPair({ ...pair, b: e.target.value })} />
              <button className="btn">Measure</button>
            </form>
            {dist && (dist.ok ? <div className="small"><strong>{dist.straight_line_km} km</strong> in a straight line between {dist.from} and {dist.to}.
              {dist.facility_comparison.length > 0 && <pre style={{ maxHeight: 220, overflow: "auto" }}>{JSON.stringify(dist.facility_comparison, null, 2)}</pre>}</div> : <ErrorBox error={dist.error || "Not measurable"} />)}
          </section>
          <div className="grid g2" style={{ alignItems: "start" }}>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Places by category</h3><Bars rows={Object.entries(s.by_category).map(([k, v]) => [s.categories[k] || label(k), v])} /></section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Places by city (top 15)</h3><Bars rows={Object.entries(s.by_city).slice(0, 15)} /></section>
          </div>
        </div>
      )}
    </Shell>
  );
}
