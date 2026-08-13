import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  continueSuperDocsJob,
  createDocumentExport,
  decideDocumentProposal,
  decideSuperDocsJob,
  generateDocument,
  GatewayError,
  listDocuments,
  listSuperDocsJobs,
  refreshSuperDocsJob,
  startSuperDocsEdit,
  type DocumentProposal,
  type SuperDocsJob,
} from "./api";
import EditorWorkspace from "./EditorWorkspace";

const message = (error: unknown) => error instanceof GatewayError ? error.message
  : "The document operation could not be completed.";
const activeStatuses = new Set(["STARTING", "PENDING", "IN_PROGRESS", "AWAITING_APPROVAL",
  "SUBMITTING_DECISION", "SUBMITTING_CONTINUATION", "CANCELLING"]);
const plainText = (value: string | null) => {
  if (!value) return "No content";
  const wrapper = globalThis.document.createElement("div");
  wrapper.innerHTML = value;
  return wrapper.textContent.replace(/\s+/g, " ").trim();
};

function SuperDocsPanel({ packetId, documentId, documentStatus, persona, configured, onRefresh }: {
  packetId: string; documentId: string; documentStatus: string; persona: string; configured: boolean;
  onRefresh: () => Promise<void>;
}) {
  const client = useQueryClient();
  const [instruction, setInstruction] = useState(
    "Improve clarity and executive tone without changing any factual claim, citation marker, or evidence quote.",
  );
  const [modelTier, setModelTier] = useState<"core" | "pro" | "max">("pro");
  const [reviewDecisions, setReviewDecisions] = useState<Record<string, {
    decision?: "APPROVE" | "REJECT"; reason: string;
  }>>({});
  const jobs = useQuery({ queryKey: ["superdocs-jobs", packetId, documentId],
    queryFn: ({ signal }) => listSuperDocsJobs(packetId, documentId, signal), enabled: configured });
  const job = jobs.data?.items[0];
  const refreshAll = async () => { await Promise.all([
    client.invalidateQueries({ queryKey: ["superdocs-jobs", packetId, documentId] }),
    onRefresh(),
  ]); };
  const start = useMutation({ mutationFn: () => startSuperDocsEdit(
    packetId, documentId, instruction, modelTier,
  ), onSuccess: refreshAll });
  const refresh = useMutation({ mutationFn: (value: SuperDocsJob) =>
    refreshSuperDocsJob(packetId, value.id), onSuccess: refreshAll });
  const decide = useMutation({ mutationFn: ({ value, decisions }: {
    value: SuperDocsJob;
    decisions: { change_id: string; decision: "APPROVE" | "REJECT"; reason?: string }[];
  }) => decideSuperDocsJob(packetId, value, decisions), onSuccess: refreshAll });
  const continuation = useMutation({ mutationFn: ({ value, shouldContinue }: {
    value: SuperDocsJob; shouldContinue: boolean;
  }) => continueSuperDocsJob(packetId, value, shouldContinue), onSuccess: refreshAll });

  useEffect(() => {
    if (!job || !activeStatuses.has(job.status) || job.status === "AWAITING_APPROVAL") return;
    const timer = globalThis.setTimeout(() => refresh.mutate(job), 2500);
    return () => globalThis.clearTimeout(timer);
  }, [job?.id, job?.status, job?.version]);

  const reviewKey = job
    ? `${job.id}:${String(job.approval_round)}:${job.changes.map((item) => item.change_id).join(",")}`
    : "none";
  useEffect(() => setReviewDecisions({}), [reviewKey]);

  const reviewComplete = job !== undefined && job.changes.length > 0 && job.changes.every((change) => {
    const item = reviewDecisions[change.change_id];
    return item?.decision === "APPROVE"
      || (item?.decision === "REJECT" && item.reason.trim().length >= 3);
  });
  const submitReview = () => {
    if (!job || !reviewComplete) return;
    decide.mutate({
      value: job,
      decisions: job.changes.map((change) => {
        const item = reviewDecisions[change.change_id];
        if (!item?.decision) throw new Error("Every change requires an explicit decision.");
        return {
          change_id: change.change_id,
          decision: item.decision,
          ...(item.decision === "REJECT" ? { reason: item.reason.trim() } : {}),
        };
      }),
    });
  };

  const error = jobs.error ?? start.error ?? refresh.error ?? decide.error ?? continuation.error;
  return <section className="superdocsPanel" aria-label="Live SuperDocs review">
    <div className="superdocsHeading"><div><span>Phase 5 · Live provider</span>
      <h4>Evidence-safe document editing</h4></div>
      <strong>{configured ? "Backend connected" : "Credential required"}</strong></div>
    {!configured && <p>Configure the backend development key to enable live editing.</p>}
    {configured && documentStatus === "IN_REVIEW" && persona === "employee" &&
      (!job || !activeStatuses.has(job.status)) &&
      <div className="superdocsComposer"><label>Editing instruction
        <textarea value={instruction} onChange={(event) => setInstruction(event.target.value)}
          maxLength={2000} rows={3} /></label><label>Precision
        <select value={modelTier} onChange={(event) =>
          setModelTier(event.target.value as "core" | "pro" | "max")}>
          <option value="core">Standard</option><option value="pro">High</option>
          <option value="max">Maximum</option></select></label>
        <button type="button" onClick={() => start.mutate()}
          disabled={start.isPending || instruction.trim().length < 10}>
          {start.isPending ? "Starting…" : "Start SuperDocs review"}</button></div>}
    {job && <div className="superdocsJob"><div className="jobStatus"><span>{job.status}</span>
      <span>Round {String(job.approval_round)}</span><span>{String(job.progress)}%</span></div>
      {job.progress_message && <p>{job.progress_message}</p>}
      {job.error_message && <p className="formError">{job.error_message}</p>}
      {job.status === "AWAITING_APPROVAL" && job.changes.length > 0 && <div>
        {job.changes.map((change, index) => <article className="providerDiff" key={change.change_id}>
          <span>{change.operation} · {change.explanation}</span>
          <div><section><small>Before</small><p>{plainText(change.old_html)}</p></section>
            <section><small>After</small><p>{plainText(change.new_html)}</p></section></div>
          {persona === "reviewer" && <fieldset className="changeDecision">
            <legend>Decision for change {String(index + 1)}</legend>
            <label><input type="radio" name={`decision-${change.change_id}`}
              aria-label={`Approve change ${String(index + 1)}`}
              checked={reviewDecisions[change.change_id]?.decision === "APPROVE"}
              onChange={() => setReviewDecisions((current) => ({ ...current,
                [change.change_id]: { decision: "APPROVE", reason: "" },
              }))} /> Approve</label>
            <label><input type="radio" name={`decision-${change.change_id}`}
              aria-label={`Reject change ${String(index + 1)}`}
              checked={reviewDecisions[change.change_id]?.decision === "REJECT"}
              onChange={() => setReviewDecisions((current) => ({ ...current,
                [change.change_id]: { decision: "REJECT",
                  reason: current[change.change_id]?.reason ?? "" },
              }))} /> Reject</label>
            {reviewDecisions[change.change_id]?.decision === "REJECT" &&
              <label className="rejectionReason">Revision feedback
                <textarea rows={2} maxLength={1000}
                  aria-label={`Rejection reason for change ${String(index + 1)}`}
                  value={reviewDecisions[change.change_id]?.reason ?? ""}
                  onChange={(event) => setReviewDecisions((current) => ({ ...current,
                    [change.change_id]: { decision: "REJECT", reason: event.target.value },
                  }))} /></label>}
          </fieldset>}
        </article>)}
        {persona === "reviewer" ? <div className="roleActions">
          <button type="button" onClick={submitReview}
            disabled={decide.isPending || !reviewComplete}>
            {decide.isPending ? "Submitting…" : `Submit ${String(job.changes.length)} decisions`}
          </button></div>
          : <p>Switch to reviewer to make the explicit provider decision.</p>}</div>}
      {job.status === "AWAITING_APPROVAL" && job.continuation_prompt &&
        <div className="continuationCard"><p>A large edit needs a continuation decision.</p>
          {persona === "reviewer" && <div className="roleActions">
            <button type="button" onClick={() => continuation.mutate({ value: job, shouldContinue: true })}>Continue</button>
            <button className="rejectButton" type="button"
              onClick={() => continuation.mutate({ value: job, shouldContinue: false })}>Stop here</button></div>}</div>}
      {activeStatuses.has(job.status) && job.status !== "AWAITING_APPROVAL" &&
        <button type="button" onClick={() => refresh.mutate(job)} disabled={refresh.isPending}>
          {refresh.isPending ? "Checking…" : "Check now"}</button>}
    </div>}
    {error && <p className="formError" role="alert">{message(error)}</p>}
  </section>;
}

export default function DocumentWorkspace({ packetId, persona }: { packetId: string; persona: string }) {
  const client = useQueryClient();
  const documents = useQuery({ queryKey: ["documents", packetId],
    queryFn: ({ signal }) => listDocuments(packetId, signal) });
  const refresh = async () => { await Promise.all([
    client.invalidateQueries({ queryKey: ["documents", packetId] }),
    client.invalidateQueries({ queryKey: ["packets"] }),
  ]); };
  const generate = useMutation({ mutationFn: () => generateDocument(packetId), onSuccess: refresh });
  const decision = useMutation({ mutationFn: ({ proposal, value }: { proposal: DocumentProposal; value: "APPROVE" | "REJECT" }) =>
    decideDocumentProposal(packetId, proposal, value), onSuccess: refresh });
  const exportFile = useMutation({ mutationFn: (format: "DOCX" | "PDF") =>
    createDocumentExport(packetId, format), onSuccess: refresh });
  const document = documents.data?.items[0];
  const error = generate.error ?? decision.error ?? exportFile.error;
  return <section className="documentWorkspace" aria-label="Controlled document and export">
    <div className="reviewHeader"><div><p className="eyebrow">Phase 4 · Verified document</p>
      <h3>Controlled draft, proposals and export</h3></div>
      <span className="sessionBadge">{document?.provider_configured ? "SuperDocs ready" : "Local verified mode"}</span></div>
    {!document && persona === "employee" && <button type="button" onClick={() => generate.mutate()} disabled={generate.isPending}>
      {generate.isPending ? "Generating…" : "Generate from approved claims"}</button>}
    {!document && persona !== "employee" && <p>Employee must generate the controlled draft.</p>}
    {document && <><SuperDocsPanel packetId={packetId} documentId={document.id}
      documentStatus={document.status} persona={persona} configured={document.provider_configured}
      onRefresh={refresh} />
      <EditorWorkspace packetId={packetId} documentId={document.id}
        editable={persona === "employee" && document.status === "IN_REVIEW"} />
      {persona === "employee" && document.status === "APPROVED" && <button type="button"
        onClick={() => generate.mutate()} disabled={generate.isPending}>
        {generate.isPending ? "Creating revision…" : "Create controlled revision"}</button>}
      <div className="documentColumns"><div><h4>{document.title}</h4>
      <p>{document.status} · v{String(document.version)} · {String(document.claim_count)} claim(s)</p>
      {document.proposals.map((proposal) => <article className="proposalCard" key={proposal.id}>
        <span>{proposal.citation_marker} · {proposal.section_key} · {proposal.status}</span>
        <p>{proposal.proposed_text}</p>{persona === "reviewer" && proposal.status === "PENDING" &&
        <div><button type="button" onClick={() => decision.mutate({ proposal, value: "APPROVE" })}>Approve</button>
          <button className="rejectButton" type="button" onClick={() => decision.mutate({ proposal, value: "REJECT" })}>Reject</button></div>}
      </article>)}</div><div><h4>Verified exports</h4>
      {persona === "employee" && document.status === "APPROVED" && <div className="roleActions">
        <button type="button" onClick={() => exportFile.mutate("DOCX")}>Create DOCX</button>
        <button type="button" onClick={() => exportFile.mutate("PDF")}>Create PDF</button></div>}
      {document.exports.map((item) => <article className="exportCard" key={item.id}>
        <strong>{item.format} · {item.status}</strong>{item.download_url &&
        <a href={`http://127.0.0.1:8000${item.download_url}`}>Download {item.filename}</a>}</article>)}</div></div></>}
    {error && <p className="formError" role="alert">{message(error)}</p>}
  </section>;
}
