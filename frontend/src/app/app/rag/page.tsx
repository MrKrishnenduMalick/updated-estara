"use client";

import { useState, type FormEvent } from "react";
import Shell, { can, useMe } from "@/components/Shell";
import { Badge, Bars, Empty, ErrorBox, Loading, Stat, useLoad } from "@/components/ui";
import { api } from "@/lib/api";
import { ago, label, when } from "@/lib/format";

type Status = {
  model: { name: string; dims: number; trained_on_chunks: number; trained_at: string } | null; vector_index: string;
  chunks: number; embedded: number; documents_by_status: Record<string, number>; decisions: Record<string, number>;
  metrics: { retrieval_relevance: number | null; evidence_faithfulness: number | null; answered_when_answerable: number | null;
    unsupported_answer_rate: number | null; conflicts_detected: number | null; cases: number } | null;
};
type Passage = { document: string; section: string; text: string; relevance?: number; why?: string[]; freshness_warnings?: string[] };
type Answer = { status: string; confidence: number; passages?: Passage[]; rewritten?: string | null; dynamic_topics?: string[];
  parts?: { question: string; decision: string; confidence: number }[]; conflicts?: unknown[]; reason?: string;
  retrieval?: Record<string, string> };
type Evidence = { question: string; decision: string; confidence: number; passages: Passage[]; problems: string[]; call: string | null; at: string };

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 1000) / 10}%`);
const TONE: Record<string, string> = { verified: "ok", partial: "brass", conflict: "bad", not_found: "", refused: "" };

function Rag() {
  const me = useMe();
  const st = useLoad<Status>("/api/admin/rag");
  const ev = useLoad<Evidence[]>("/api/admin/rag/evidence");
  const [q, setQ] = useState("What is the token amount and is it refundable?");
  const [ans, setAns] = useState<Answer | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  async function ask(e: FormEvent) {
    e.preventDefault(); setBusy(true); setErr(null);
    try { setAns(await api<Answer>("/api/admin/rag/ask", { method: "POST", json: { question: q } })); ev.reload(); }
    catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  async function rebuild() {
    setBusy(true);
    try { await api("/api/admin/rag/rebuild", { method: "POST" }); st.reload(); } catch (x) { setErr((x as Error).message); } finally { setBusy(false); }
  }
  const s = st.data;
  return (
    <>
      {can(me, "knowledge.manage") && <div className="row" style={{ justifyContent: "flex-end", marginBottom: 12 }}>
        <button className="btn" disabled={busy} onClick={rebuild}>Rebuild embeddings</button></div>}
      {st.error ? <ErrorBox error={st.error} retry={st.reload} /> : !s ? <Loading rows={6} /> : (
        <div className="stack">
          <p className="small muted">Hybrid retrieval: keyword (BM25) and vector search fused, reranked, with query rewriting, decomposition, de-duplication and contradiction checks. Only verified documents are used; when evidence is weak or sources disagree, Tara is told so instead of being given an answer.</p>
          <div className="grid g4">
            <Stat value={pct(s.metrics?.retrieval_relevance)} label="Retrieval relevance" hint="right section found (knowledge scenarios)" />
            <Stat value={pct(s.metrics?.evidence_faithfulness)} label="Answer faithfulness" hint="key facts present in the evidence" />
            <Stat value={pct(s.metrics?.unsupported_answer_rate)} label="Unsupported answers" hint="answered when it should have withheld" />
            <Stat value={pct(s.metrics?.conflicts_detected)} label="Contradictions caught" hint={s.metrics ? `${s.metrics.cases} test cases` : "run the knowledge scenarios"} />
          </div>
          <div className="grid g2" style={{ alignItems: "start" }}>
            <section className="card stack-s"><h3>Index</h3>
              <div className="kv small">
                <span className="muted">Embedding model</span><span>{s.model ? `${s.model.name} (${s.model.dims} dimensions, trained on ${s.model.trained_on_chunks} passages ${ago(s.model.trained_at)})` : "Not built"}</span>
                <span className="muted">Vector search</span><span>{s.vector_index}</span>
                <span className="muted">Passages</span><span>{s.embedded} of {s.chunks} embedded</span>
                <span className="muted">Documents</span><span>{Object.entries(s.documents_by_status).map(([k, v]) => `${v} ${k}`).join(", ") || "none"}</span>
              </div>
              <p className="tiny muted">The embedding model is a local TF-IDF + SVD (LSA) model trained on these documents, not a large pretrained model; it needs no external service.</p>
            </section>
            <section className="card"><h3 style={{ marginBottom: 12 }}>Decisions logged</h3>
              {Object.keys(s.decisions).length ? <Bars rows={Object.entries(s.decisions).map(([k, v]) => [label(k), v])} /> : <Empty>No questions answered yet.</Empty>}</section>
          </div>
          <section className="card stack-s"><h3>Ask the knowledge base</h3>
            <form onSubmit={ask} className="row"><input aria-label="Question" value={q} onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} />
              <button className="btn primary" disabled={busy || !q.trim()}>{busy ? "Searching…" : "Ask"}</button></form>
            {err && <ErrorBox error={err} />}
            {ans && (
              <div className="stack-s small">
                <div className="row"><Badge tone={TONE[ans.status]}>{ans.status.replace(/_/g, " ")}</Badge><span>confidence {Math.round((ans.confidence || 0) * 100)}%</span>
                  {ans.reason && <span className="muted">{ans.reason}</span>}</div>
                {ans.rewritten && <div className="muted">Searched as: {ans.rewritten}</div>}
                {ans.parts && ans.parts.length > 0 && <div className="stack-s">{ans.parts.map((x) => (
                  <div key={x.question} className="row"><Badge tone={x.decision === "answered" ? "ok" : x.decision === "conflict" ? "bad" : ""}>{x.decision}</Badge>
                    <span>{x.question}</span><span className="muted">({Math.round(x.confidence * 100)}%)</span></div>))}</div>}
                {ans.dynamic_topics && ans.dynamic_topics.length > 0 && <div className="muted">Live values not answered from documents: {ans.dynamic_topics.join(", ")}</div>}
                {(ans.passages || []).map((p, i) => <div key={i} className="notice tiny"><strong>{p.document} › {p.section}</strong>{p.relevance != null && ` (relevance ${p.relevance.toFixed(2)})`}<div>{p.text}</div>
                  {p.freshness_warnings && p.freshness_warnings.length > 0 && <div style={{ color: "var(--bad)" }}>{p.freshness_warnings.join("; ")}</div>}</div>)}
                {ans.retrieval && <div className="tiny muted">{Object.entries(ans.retrieval).map(([k, v]) => `${k}: ${v}`).join(" · ")}</div>}
              </div>
            )}
          </section>
          <section className="card stack-s"><h3>Evidence log</h3>
            {!ev.data ? <Loading /> : ev.data.length === 0 ? <Empty>Nothing logged yet.</Empty> : (
              <div className="table-wrap"><table><thead><tr><th>Question</th><th>Decision</th><th>Confidence</th><th>Sources</th><th>When</th></tr></thead>
                <tbody>{ev.data.map((x, i) => <tr key={i}><td className="small">{x.question}</td><td><Badge tone={TONE[x.decision]}>{x.decision.replace(/_/g, " ")}</Badge></td>
                  <td className="num">{Math.round(x.confidence * 100)}%</td><td className="tiny">{x.passages.slice(0, 3).map((p) => `${p.document} › ${p.section}`).join("; ")}</td>
                  <td className="tiny">{when(x.at)}{x.call ? <div className="muted">{x.call.slice(0, 14)}</div> : null}</td></tr>)}</tbody></table></div>)}
          </section>
        </div>
      )}
    </>
  );
}

export default function RagPage() {
  return <Shell title="Knowledge retrieval (RAG)"><Rag /></Shell>;
}
