import { StrictMode, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

import "./styles.css";
import {
  applyWordPlan,
  synchronizeWordChunks,
  validateWordChanges,
  type ChangeDecision,
  type ProposedChange,
  type WordApplication,
} from "./wordAdapter";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";
const PENDING_PLAN_KEY = "promotion-pending-word-plan";

interface SuperDocsJob {
  id: string; version: number; status: string; changes: ProposedChange[];
}
interface EditorDocument { content_html: string; }

async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, { ...init, credentials: "include" });
  const body = await response.json() as T | { error?: { message?: string } };
  if (!response.ok) {
    const error = body as { error?: { message?: string } };
    throw new Error(error.error?.message ?? `Gateway request failed (${String(response.status)}).`);
  }
  return body as T;
}

function readSetting<T>(key: string): T | null {
  const raw = Office.context.document.settings.get(key) as unknown;
  return typeof raw === "string" ? JSON.parse(raw) as T : null;
}

function saveSetting(key: string, value: unknown): Promise<void> {
  Office.context.document.settings.set(key, JSON.stringify(value));
  return new Promise((resolve, reject) => Office.context.document.settings.saveAsync((result) => {
    if (result.status === Office.AsyncResultStatus.Succeeded) resolve();
    else reject(new Error(result.error.message));
  }));
}

function TaskPane() {
  const reviewKey = useRef(`word-review-${crypto.randomUUID()}`);
  const [packetId, setPacketId] = useState("");
  const [documentId, setDocumentId] = useState("");
  const [job, setJob] = useState<SuperDocsJob | null>(null);
  const [decisions, setDecisions] = useState<Record<string, ChangeDecision>>({});
  const [message, setMessage] = useState("Connect a development packet, then map exact ranges.");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pendingPlan, setPendingPlan] = useState<WordApplication[] | null>(() =>
    typeof Office === "undefined" ? null : readSetting<WordApplication[]>(PENDING_PLAN_KEY));

  const connect = async () => {
    setBusy(true); setError("");
    try {
      await api("/auth/demo/session", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ persona: "reviewer" }),
      });
      const page = await api<{ items: SuperDocsJob[] }>(
        `/packets/${encodeURIComponent(packetId)}/superdocs/jobs?document_id=${encodeURIComponent(documentId)}`,
      );
      const active = page.items[0];
      if (!active) throw new Error("No SuperDocs review exists for this document.");
      setJob(active); setDecisions({});
      setMessage(`${String(active.changes.length)} proposed change(s) loaded.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Connection failed."); }
    finally { setBusy(false); }
  };

  const syncDocument = async () => {
    setBusy(true); setError("");
    try {
      const source = await api<EditorDocument>(
        `/packets/${encodeURIComponent(packetId)}/documents/${encodeURIComponent(documentId)}/content`,
      );
      const count = await synchronizeWordChunks(source.content_html);
      setMessage(`${String(count)} exact Word chunks synchronized.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Sync failed."); }
    finally { setBusy(false); }
  };

  const reviewComplete = Boolean(job?.changes.length) && job!.changes.every((change) => {
    const item = decisions[change.change_id];
    return item?.decision === "APPROVE"
      || (item?.decision === "REJECT" && (item.reason?.trim().length ?? 0) >= 3);
  });

  const submit = async () => {
    if (!job || !reviewComplete) return;
    setBusy(true); setError("");
    try {
      const ordered = job.changes.map((change) => decisions[change.change_id]);
      const plan = await validateWordChanges(job.changes, ordered);
      await saveSetting(PENDING_PLAN_KEY, plan);
      setPendingPlan(plan);
      await api(`/packets/${encodeURIComponent(packetId)}/superdocs/jobs/${encodeURIComponent(job.id)}/decisions`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json", "If-Match": `"${String(job.version)}"`,
          "Idempotency-Key": reviewKey.current,
        },
        body: JSON.stringify({ changes: ordered }),
      });
      const applied = await applyWordPlan(plan);
      await saveSetting(PENDING_PLAN_KEY, []);
      setPendingPlan(null); setJob(null);
      reviewKey.current = `word-review-${crypto.randomUUID()}`;
      setMessage(`${String(applied)} approved exact range(s) applied; rejected ranges were untouched.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Review failed closed."); }
    finally { setBusy(false); }
  };

  const resume = async () => {
    if (!pendingPlan) return;
    setBusy(true); setError("");
    try {
      const applied = await applyWordPlan(pendingPlan);
      await saveSetting(PENDING_PLAN_KEY, []);
      setPendingPlan(null); setMessage(`${String(applied)} pending approved range(s) recovered.`);
    } catch (caught) { setError(caught instanceof Error ? caught.message : "Recovery failed closed."); }
    finally { setBusy(false); }
  };

  useEffect(() => {
    if (pendingPlan?.length) setMessage("An approved Word application is waiting to resume.");
  }, [pendingPlan]);

  return <main>
    <p className="eyebrow">Promotion Evidence</p>
    <h1>Approved ranges only.</h1>
    <p className="status" role="status">{message}</p>
    {pendingPlan?.length ? <button type="button" onClick={resume} disabled={busy}>
      Resume {String(pendingPlan.length)} approved write(s)</button> : null}
    <div className="connection">
      <label>Packet ID<input value={packetId} onChange={(event) => setPacketId(event.target.value)} /></label>
      <label>Document ID<input value={documentId} onChange={(event) => setDocumentId(event.target.value)} /></label>
      <button type="button" onClick={connect} disabled={busy || !packetId || !documentId}>Load review</button>
      <button type="button" onClick={syncDocument} disabled={busy || !packetId || !documentId}>Map exact ranges</button>
    </div>
    {job?.changes.map((change, index) => <article key={change.change_id}>
      <span>{change.operation} · change {String(index + 1)}</span>
      <p><strong>Before:</strong> {change.old_html ?? "New insertion"}</p>
      <p><strong>After:</strong> {change.new_html ?? "Delete targeted content"}</p>
      <p className="source">Target source: {change.chunk_id ?? change.insert_after_chunk_id}</p>
      <div className="decisions">
        <label><input type="radio" name={change.change_id}
          checked={decisions[change.change_id]?.decision === "APPROVE"}
          onChange={() => setDecisions((current) => ({ ...current,
            [change.change_id]: { change_id: change.change_id, decision: "APPROVE" },
          }))} /> Approve exact range</label>
        <label><input type="radio" name={change.change_id}
          checked={decisions[change.change_id]?.decision === "REJECT"}
          onChange={() => setDecisions((current) => ({ ...current,
            [change.change_id]: { change_id: change.change_id, decision: "REJECT", reason: "" },
          }))} /> Reject (no document change)</label>
      </div>
      {decisions[change.change_id]?.decision === "REJECT" && <textarea
        aria-label={`Feedback for change ${String(index + 1)}`} placeholder="Required feedback"
        value={decisions[change.change_id]?.reason ?? ""}
        onChange={(event) => setDecisions((current) => ({ ...current,
          [change.change_id]: { change_id: change.change_id, decision: "REJECT",
            reason: event.target.value },
        }))} />}
    </article>)}
    {job && <button className="primary" type="button" onClick={submit}
      disabled={busy || !reviewComplete}>Submit decisions and apply approved ranges</button>}
    <div className="guard"><strong>Fail closed</strong><span>Missing, duplicate or stale targets never trigger an approximate write.</span></div>
    {error && <p className="error" role="alert">{error}</p>}
  </main>;
}

const root = document.getElementById("root");
if (!root) throw new Error("Root element is missing");

const render = () => createRoot(root).render(<StrictMode><TaskPane /></StrictMode>);
if (typeof Office === "undefined") render();
else Office.onReady(render);
