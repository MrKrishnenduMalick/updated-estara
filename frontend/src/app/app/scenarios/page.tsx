"use client";

import { Fragment, useState } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, Check, Empty, ErrorBox, Loading, Pager, Stat, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, label, when } from "@/lib/format";

type Cat = { target: number; total: number; active: number; pass: number; fail: number; error: number; skip: number; untested: number };
type Report = { total: number; targets_total: number; active: number; unique_signatures: number; duplicate_scenarios: number;
  utterances_reused_in_other_situations: number; executable: number; tested: number; passing: number; failing: number; skipped: number;
  by_category: Record<string, Cat>; last_run: { id: string; started_at: string; total: number } | null };
type Row = { code: string; category: string; subcategory: string; title: string; utterance: string; intent: string; version: number;
  active: boolean; source: string; last_result: string | null; last_run_at: string | null };
type Detail = Row & { alternatives: string[]; context: Record<string, unknown>; conditions: string[]; branches: unknown[];
  required_data: string[]; tools: string[]; expected: Record<string, unknown>; evidence: string[]; crm_updates: string[];
  memory_updates: string[]; fallback: string; test: Record<string, unknown>; signature: string; updated_by: string | null;
  versions: { version: number; changed_by: string; changed_at: string }[]; results: { result: string; detail: Record<string, unknown>; ms: number }[] };
type RunRow = { id: string; actor: string; scope: Record<string, unknown>; total: number; passed: number; failed: number; errored: number;
  duration_ms: number | null; started_at: string; finished_at: string | null };
type Tree = { intents: { intent: string; pattern: string }[]; priority: string[]; outcomes: Record<string, string>;
  branches: { when: string; decides: string }[]; sales_archetypes: Record<string, number> };

const RESULT_TONE: Record<string, string> = { pass: "ok", fail: "bad", error: "bad", skip: "brass" };

function DetailView({ code, admin, done }: { code: string; admin: boolean; done: () => void }) {
  const d = useLoad<Detail>(`/api/admin/scenarios/${code}`);
  const [edit, setEdit] = useState<{ title?: string; utterance?: string; active?: boolean }>({});
  const [msg, setMsg] = useState<string | null>(null);
  if (d.error) return <ErrorBox error={d.error} />;
  if (!d.data) return <Loading rows={3} />;
  const x = d.data;
  async function save() {
    try { await api(`/api/admin/scenarios/${code}`, { method: "PATCH", json: edit }); setEdit({}); setMsg("Saved as a new version."); d.reload(); done(); }
    catch (e) { setMsg((e as Error).message); }
  }
  async function test() {
    try { await api("/api/admin/scenarios/run", { method: "POST", json: { codes: [code] } }); setMsg("Test started; refresh in a moment."); }
    catch (e) { setMsg((e as Error).message); }
  }
  return (
    <div className="stack-s small">
      <div className="kv">
        <span className="muted">Context</span><span><code>{JSON.stringify(x.context)}</code></span>
        <span className="muted">Also phrased as</span><span>{x.alternatives.join(" · ") || "—"}</span>
        <span className="muted">Conditions</span><span>{x.conditions.join("; ")}</span>
        <span className="muted">Tools</span><span>{x.tools.join(", ") || "—"}</span>
        <span className="muted">Expected</span><span><code>{JSON.stringify(x.expected)}</code></span>
        <span className="muted">Evidence</span><span>{x.evidence.join("; ")}</span>
        <span className="muted">CRM / memory</span><span>{[...x.crm_updates, ...x.memory_updates].join("; ") || "—"}</span>
        <span className="muted">Fallback</span><span>{x.fallback}</span>
        <span className="muted">Automated test</span><span><code>{JSON.stringify(x.test)}</code></span>
        <span className="muted">Versions</span><span>{x.versions.map((v) => `v${v.version} by ${v.changed_by} ${ago(v.changed_at)}`).join(" · ")}</span>
      </div>
      {x.results[0] && <details><summary>Last result: {x.results[0].result} ({x.results[0].ms} ms)</summary><pre style={{ maxHeight: 240, overflow: "auto" }}>{JSON.stringify(x.results[0].detail, null, 2)}</pre></details>}
      {admin && (
        <div className="stack-s">
          <div className="grid g2">
            <div className="field"><label htmlFor={`t-${code}`}>Title</label><input id={`t-${code}`} value={edit.title ?? x.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} /></div>
            <div className="field"><label htmlFor={`u-${code}`}>Buyer says</label><input id={`u-${code}`} value={edit.utterance ?? x.utterance} onChange={(e) => setEdit({ ...edit, utterance: e.target.value })} /></div>
          </div>
          <div className="row">
            <label className="row small"><input type="checkbox" checked={edit.active ?? x.active} onChange={(e) => setEdit({ ...edit, active: e.target.checked })} /> Active</label>
            <button className="btn small primary" disabled={!Object.keys(edit).length} onClick={save}>Save new version</button>
            <button className="btn small" onClick={test}>Run its test</button>
            {msg && <span className="muted">{msg}</span>}
          </div>
        </div>
      )}
    </div>
  );
}

function Library({ admin, cats }: { admin: boolean; cats: string[] }) {
  const [q, setQ] = useState(""); const [cat, setCat] = useState(""); const [res, setRes] = useState(""); const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const params = new URLSearchParams({ page: String(page), page_size: "25" });
  if (q) params.set("q", q); if (cat) params.set("category", cat); if (res) params.set("result", res);
  const list = useLoad<{ items: Row[]; total: number }>(`/api/admin/scenarios?${params}`);
  return (
    <section className="card stack-s">
      <h3>Scenario library</h3>
      <div className="row">
        <input aria-label="Search scenarios" placeholder="Search code, title or words" value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} style={{ flex: 1, minWidth: 200 }} />
        <select aria-label="Category" value={cat} onChange={(e) => { setCat(e.target.value); setPage(1); }}><option value="">All categories</option>{cats.map((c) => <option key={c} value={c}>{label(c)}</option>)}</select>
        <select aria-label="Result" value={res} onChange={(e) => { setRes(e.target.value); setPage(1); }}>
          <option value="">Any result</option><option value="pass">Passing</option><option value="fail">Failing</option><option value="error">Error</option><option value="skip">Skipped</option><option value="untested">Untested</option></select>
      </div>
      {list.error ? <ErrorBox error={list.error} /> : !list.data ? <Loading /> : list.data.items.length === 0 ? <Empty>No scenarios match.</Empty> : (
        <>
          <div className="table-wrap"><table>
            <thead><tr><th>Code</th><th>Scenario</th><th>Category</th><th>Version</th><th>Last result</th><th /></tr></thead>
            <tbody>{list.data.items.map((r) => (<Fragment key={r.code}>
              <tr>
                <td><code>{r.code}</code>{!r.active && <div><Badge>inactive</Badge></div>}</td>
                <td><strong className="small">{r.title}</strong><div className="tiny muted wrap">&ldquo;{r.utterance}&rdquo;</div></td>
                <td className="small">{label(r.category)}</td><td className="num">v{r.version}</td>
                <td>{r.last_result ? <Badge tone={RESULT_TONE[r.last_result]}>{r.last_result}</Badge> : <span className="muted small">untested</span>}<div className="tiny muted">{r.last_run_at ? ago(r.last_run_at) : ""}</div></td>
                <td style={{ textAlign: "right" }}><button className="btn small ghost" onClick={() => setOpen(open === r.code ? null : r.code)}>{open === r.code ? "Close" : "Open"}</button></td>
              </tr>
              {open === r.code && <tr><td colSpan={6}><DetailView code={r.code} admin={admin} done={list.reload} /></td></tr>}
            </Fragment>))}</tbody>
          </table></div>
          <Pager page={page} total={list.data.total} size={25} onPage={setPage} />
        </>
      )}
    </section>
  );
}

function DecisionTree() {
  const t = useLoad<Tree>("/api/admin/decision-tree");
  if (t.error) return <ErrorBox error={t.error} />;
  if (!t.data) return <Loading />;
  return (
    <section className="card stack-s">
      <h3>Decision tree (as the engine runs it)</h3>
      <p className="small muted">The engine decides; Tara speaks. Each branch returns structured facts and an outcome; it never supplies Tara&apos;s words.</p>
      <ol className="small">{t.data.branches.map((b) => <li key={b.when}><strong>{b.when}</strong> → <code>{b.decides}</code></li>)}</ol>
      <details><summary className="small">Intent priority ({t.data.priority.length})</summary><p className="small">{t.data.priority.map(label).join(" › ")}</p></details>
      <details><summary className="small">Outcomes Tara receives ({Object.keys(t.data.outcomes).length})</summary>
        <div className="kv small">{Object.entries(t.data.outcomes).map(([k, v]) => <Fragment key={k}><span className="muted">{k}</span><span>{v}</span></Fragment>)}</div></details>
      <details><summary className="small">Sales situations covered</summary><p className="small">{Object.entries(t.data.sales_archetypes).map(([k, v]) => `${label(k)} (${v})`).join(", ")}</p></details>
    </section>
  );
}

function Scenarios() {
  const me = useMe();
  const admin = can(me, "tools.manage");
  const rep = useLoad<Report>("/api/admin/scenarios/report");
  const runs = useLoad<RunRow[]>("/api/admin/scenarios/runs");
  const [msg, setMsg] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  async function start(json: Record<string, unknown>) {
    try { await api("/api/admin/scenarios/run", { method: "POST", json }); setMsg("Run started in the background. Refresh to see progress."); runs.reload(); }
    catch (e) { setMsg((e as Error).message); }
  }
  const r = rep.data;
  return (
    <>
      {admin && <div className="row" style={{ justifyContent: "flex-end", marginBottom: 12 }}>
        <button className="btn" onClick={() => { setMsg("Syncing the library…"); api<{ created: number; updated: number }>("/api/admin/scenarios/sync", { method: "POST" }).then((x) => { setMsg(`Library synced: ${x.created} added, ${x.updated} updated.`); setTick((n) => n + 1); rep.reload(); }).catch((e: Error) => setMsg(e.message)); }}>Sync library</button>
        <button className="btn primary" onClick={() => start({})}>Run all tests</button></div>}
      {rep.error ? <ErrorBox error={rep.error} retry={rep.reload} /> : !r ? <Loading rows={8} /> : (
        <div className="stack">
          {msg && <p className="notice small">{msg}</p>}
          <div className="grid g4">
            <Stat value={r.total.toLocaleString()} label="Scenarios" hint={`target ${r.targets_total.toLocaleString()}`} />
            <Stat value={r.unique_signatures.toLocaleString()} label="Unique situations" hint={`${r.duplicate_scenarios} duplicates`} />
            <Stat value={r.executable.toLocaleString()} label="Executable" />
            <Stat value={r.tested.toLocaleString()} label="Tested" hint={r.last_run ? `last run ${when(r.last_run.started_at)}` : "never run"} />
            <Stat value={r.passing.toLocaleString()} label="Passing" />
            <Stat value={r.failing.toLocaleString()} label="Failing" />
            <Stat value={r.skipped.toLocaleString()} label="Skipped" hint="required data not loaded" />
            <Stat value={r.utterances_reused_in_other_situations.toLocaleString()} label="Wording reused" hint="same words, different situation and decision" />
          </div>
          <section className="card stack-s">
            <h3>Coverage by category</h3>
            <div className="table-wrap"><table>
              <thead><tr><th>Category</th><th>Target</th><th>Scenarios</th><th>Pass</th><th>Fail</th><th>Skipped</th><th>Untested</th><th /></tr></thead>
              <tbody>{Object.entries(r.by_category).map(([c, x]) => (
                <tr key={c}><td>{label(c)}</td><td className="num">{x.target}</td><td className="num">{x.total}</td><td className="num">{x.pass}</td>
                  <td className="num">{x.fail + x.error}</td><td className="num">{x.skip}</td><td className="num">{x.untested}</td>
                  <td><Check ok={x.untested === x.total ? null : x.fail + x.error === 0} />{admin && <button className="btn small ghost" onClick={() => start({ category: c })}>Run</button>}</td></tr>))}</tbody>
            </table></div>
          </section>
          <Library key={tick} admin={admin} cats={Object.keys(r.by_category)} />
          <DecisionTree />
          <section className="card stack-s"><h3>Test runs</h3>
            {!runs.data ? <Loading /> : runs.data.length === 0 ? <Empty>No runs yet.</Empty> : (
              <div className="table-wrap"><table><thead><tr><th>Started</th><th>By</th><th>Scope</th><th>Total</th><th>Passed</th><th>Failed</th><th>Duration</th></tr></thead>
                <tbody>{runs.data.map((x) => <tr key={x.id}><td className="small">{when(x.started_at)}</td><td className="small">{x.actor}</td>
                  <td className="small"><code>{JSON.stringify(x.scope)}</code></td><td className="num">{x.total}</td><td className="num">{x.passed}</td>
                  <td className="num">{x.failed + x.errored}</td><td className="num">{x.finished_at && x.duration_ms != null ? `${Math.round(x.duration_ms / 1000)} s` : "running"}</td></tr>)}</tbody></table></div>)}
          </section>
        </div>
      )}
    </>
  );
}

export default function ScenariosPage() {
  return <Shell title="Scenarios and decisions"><Scenarios /></Shell>;
}
