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
  const [startKey, setStartKey] = useState(() => `superdocs-${crypto.randomUUID()}`);
  const [providerDecisionKey, setProviderDecisionKey] = useState(
    () => `superdocs-decision-${crypto.randomUUID()}`,
  );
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
    packetId, documentId, instruction, modelTier, startKey,
  ), onSuccess: async () => {
    setStartKey(`superdocs-${crypto.randomUUID()}`);
    await refreshAll();
  } });
  const refresh = useMutation({ mutationFn: (value: SuperDocsJob) =>
    refreshSuperDocsJob(packetId, value.id), onSuccess: refreshAll });
  const decide = useMutation({ mutationFn: ({ value, decisions, idempotencyKey }: {
    value: SuperDocsJob;
    decisions: { change_id: string; decision: "APPROVE" | "REJECT"; reason?: string }[];
    idempotencyKey: string;
  }) => decideSuperDocsJob(packetId, value, decisions, idempotencyKey), onSuccess: refreshAll });
  const continuation = useMutation({ mutationFn: ({ value, shouldContinue }: {
    value: SuperDocsJob; shouldContinue: boolean;
  }) => continueSuperDocsJob(packetId, value, shouldContinue), onSuccess: refreshAll });

  useEffect(() => {
    if (!job || !activeStatuses.has(job.status) || job.status === "AWAITING_APPROVAL"
      || Date.now() - Date.parse(job.updated_at) > 120_000) return;
    const elapsed = Math.max(0, Date.now() - Date.parse(job.updated_at));
    const timer = globalThis.setTimeout(
      () => refresh.mutate(job), Math.min(15_000, 2500 + elapsed / 10),
    );
    return () => globalThis.clearTimeout(timer);
  }, [job?.id, job?.status, job?.version]);

  const reviewKey = job
    ? `${job.id}:${String(job.approval_round)}:${job.changes.map((item) => item.change_id).join(",")}`
    : "none";
  useEffect(() => {
    setReviewDecisions({});
    setProviderDecisionKey(`superdocs-decision-${crypto.randomUUID()}`);
  }, [reviewKey]);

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
      idempotencyKey: providerDecisionKey,
    });
  };

  const error = jobs.error ?? start.error ?? refresh.error ?? decide.error ?? continuation.error;
  const jobStalled = job !== undefined && activeStatuses.has(job.status)
    && job.status !== "AWAITING_APPROVAL"
    && Date.now() - Date.parse(job.updated_at) > 120_000;
  const conversation = [...(jobs.data?.items ?? [])].reverse();
  return <section className="superdocsPanel" id="superdocs-chat" aria-label="SuperDocs chat">
    <div className="superdocsHeading"><div><span>Phase 5 · Live provider</span>
      <h4>Chat with SuperDocs</h4></div>
      <strong>{configured ? "Backend connected" : "Credential required"}</strong></div>
    <p className="chatIntro">Ask SuperDocs to improve the controlled draft. Every suggested edit remains pending until a reviewer explicitly approves or rejects it.</p>
    {!configured && <p>Configure the backend development key to enable chat. The editor remains available in local verified mode.</p>}
    {configured && jobs.isPending && <p>Loading conversation…</p>}
    {configured && conversation.length === 0 && !jobs.isPending &&
      <p className="emptyConversation">No messages yet. Start with an editing instruction below.</p>}
    {conversation.length > 0 && <div className="chatHistory" aria-label="SuperDocs conversation history">
      {conversation.map((item) => <article className="chatTurn" key={item.id}>
        <div className="chatBubble chatBubbleUser"><strong>You</strong><p>{item.instruction}</p></div>
        <div className="chatBubble chatBubbleAssistant"><strong>SuperDocs · {item.status.replaceAll("_", " ")}</strong>
          <p>{item.error_message ?? item.progress_message ??
            (item.status === "COMPLETED" ? "The approved document changes were applied." :
              `${String(item.changes.length)} proposed change(s) are available.`)}</p></div>
      </article>)}
    </div>}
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
          {start.isPending ? "Sending…" : "Send to SuperDocs"}</button></div>}
    {configured && documentStatus !== "IN_REVIEW" &&
      <p className="chatNotice">Chat is read-only because this document is {documentStatus.replaceAll("_", " ").toLowerCase()}.</p>}
    {configured && documentStatus === "IN_REVIEW" && persona !== "employee" &&
      <p className="chatNotice">Reviewer mode can decide proposed changes. Switch to employee mode to send a new editing instruction.</p>}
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
      {jobStalled && <p className="formError" role="alert">Automatic polling paused because the provider has not advanced for two minutes. Use Check now to retry safely.</p>}
    </div>}
    {error && <p className="formError" role="alert">{message(error)}</p>}
  </section>;
}

export default function DocumentWorkspace({ packetId, persona }: { packetId: string; persona: string }) {
  const client = useQueryClient();
  const [proposalReasons, setProposalReasons] = useState<Record<string, string>>({});
  const documents = useQuery({ queryKey: ["documents", packetId],
    queryFn: ({ signal }) => listDocuments(packetId, signal) });
  const refresh = async () => { await Promise.all([
    client.invalidateQueries({ queryKey: ["documents", packetId] }),
    client.invalidateQueries({ queryKey: ["packets"] }),
  ]); };
  const generate = useMutation({ mutationFn: (idempotencyKey: string) =>
    generateDocument(packetId, idempotencyKey), onSuccess: refresh });
  const decision = useMutation({ mutationFn: ({ proposal, value, reason, idempotencyKey }: {
    proposal: DocumentProposal; value: "APPROVE" | "REJECT"; reason: string | undefined;
    idempotencyKey: string;
  }) => decideDocumentProposal(packetId, proposal, value, reason, idempotencyKey),
  onSuccess: refresh });
  const exportFile = useMutation({ mutationFn: ({ format, idempotencyKey }: {
    format: "DOCX" | "PDF"; idempotencyKey: string;
  }) => createDocumentExport(packetId, format, idempotencyKey), onSuccess: refresh });
  const document = documents.data?.items[0];
  const error = generate.error ?? decision.error ?? exportFile.error;
  return <section className="documentWorkspace" aria-label="Controlled document and export">
    <div className="reviewHeader"><div><p className="eyebrow">Phase 4 · Verified document</p>
      <h3>Controlled draft, proposals and export</h3></div>
      <span className="sessionBadge">{document?.provider_configured ? "SuperDocs ready" : "Local verified mode"}</span></div>
    {!document && <section className="superdocsPanel" id="superdocs-chat" aria-label="SuperDocs chat">
      <div className="superdocsHeading"><div><span>Phase 5 · Live provider</span><h4>Chat with SuperDocs</h4></div>
        <strong>Draft required</strong></div>
      <p>Generate the controlled draft first. Chat will open here and preserve every request and review decision.</p>
      {persona === "employee" && <button type="button"
        onClick={() => generate.mutate(`document-generate-${packetId}-initial`)} disabled={generate.isPending}>
        {generate.isPending ? "Generating…" : "Generate draft and open chat"}</button>}
    </section>}
    {!document && persona !== "employee" && <p>Employee must generate the controlled draft.</p>}
    {document && <><SuperDocsPanel packetId={packetId} documentId={document.id}
      documentStatus={document.status} persona={persona} configured={document.provider_configured}
      onRefresh={refresh} />
      <EditorWorkspace packetId={packetId} documentId={document.id}
        editable={persona === "employee" && document.status === "IN_REVIEW"} />
      {persona === "employee" && document.status === "APPROVED" && <button type="button"
        onClick={() => generate.mutate(`document-generate-${packetId}-${String(document.version)}`)} disabled={generate.isPending}>
        {generate.isPending ? "Creating revision…" : "Create controlled revision"}</button>}
      <div className="documentColumns"><div><h4>{document.title}</h4>
      <p>{document.status} · v{String(document.version)} · {String(document.claim_count)} claim(s)</p>
      {document.proposals.map((proposal) => <article className="proposalCard" key={proposal.id}>
        <span>{proposal.citation_marker} · {proposal.section_key} · {proposal.status}</span>
        <p>{proposal.proposed_text}</p>{persona === "reviewer" && proposal.status === "PENDING" &&
        <div className="proposalDecision"><label>Rejection reason
          <textarea rows={2} minLength={3} maxLength={1000}
            value={proposalReasons[proposal.id] ?? ""}
            onChange={(event) => setProposalReasons((current) => ({ ...current,
              [proposal.id]: event.target.value }))} /></label>
          <div><button type="button" onClick={() => decision.mutate({ proposal, value: "APPROVE", reason: undefined,
            idempotencyKey: `document-decision-${proposal.id}-${String(proposal.version)}-approve` })}>Approve</button>
          <button className="rejectButton" type="button" disabled={(proposalReasons[proposal.id] ?? "").trim().length < 3}
            onClick={() => decision.mutate({ proposal, value: "REJECT",
              reason: proposalReasons[proposal.id]?.trim(),
              idempotencyKey: `document-decision-${proposal.id}-${String(proposal.version)}-reject` })}>Reject</button></div></div>}
      </article>)}</div><div><h4>Verified exports</h4>
      {persona === "employee" && document.status === "APPROVED" && <div className="roleActions">
        <button type="button" onClick={() => exportFile.mutate({ format: "DOCX",
          idempotencyKey: `export-${document.id}-docx` })}>Create DOCX</button>
        <button type="button" onClick={() => exportFile.mutate({ format: "PDF",
          idempotencyKey: `export-${document.id}-pdf` })}>Create PDF</button></div>}
      {document.exports.map((item) => <article className="exportCard" key={item.id}>
        <strong>{item.format} · {item.status}</strong>{item.download_url &&
        <a href={`http://127.0.0.1:8000${item.download_url}`}>Download {item.filename}</a>}</article>)}</div></div></>}
    {error && <p className="formError" role="alert">{message(error)}</p>}
  </section>;
}
