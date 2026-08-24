import { getAccessToken, getApiBaseUrl } from "./auth";
import type {
  Artifact,
  ErrorEnvelope,
  EvidenceChunk,
  Packet,
  SuperDocsChange,
  SuperDocsJob,
} from "@promotion/contracts-typescript";

export type { Artifact, EvidenceChunk, Packet, SuperDocsChange, SuperDocsJob };

export interface ServiceHealth {
  status: string;
  version: string;
  time: string;
}

export interface IntegrationStatus {
  provider: string;
  configured: boolean;
  mode: string;
}

export interface DemoSession {
  persona: string;
  display_name: string;
  scopes: string[];
  expires_in_seconds: number;
}

export interface PacketPage {
  items: Packet[];
  page: { next_cursor: string | null; has_more: boolean };
}

export interface ArtifactPage {
  items: Artifact[];
  page: { next_cursor: string | null; has_more: boolean };
}

export interface EvidenceChunkPage {
  items: EvidenceChunk[];
  has_more: boolean;
  next_cursor: string | null;
}

export interface EvidenceProcessingSummary {
  packet_id: string;
  queued: number;
  running: number;
  ready: number;
  manual_review: number;
  failed: number;
  chunks: number;
}

export class GatewayError extends Error {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string, message: string) {
    super(message);
    this.name = "GatewayError";
    this.status = status;
    this.code = code;
  }
}

const baseUrl = getApiBaseUrl();

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  signal?: AbortSignal,
): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  const accessToken = await getAccessToken();
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);
  const options: RequestInit = {
    ...init,
    credentials: "include",
    headers,
  };
  if (signal) options.signal = signal;
  const response = await fetch(`${baseUrl}${path}`, options);
  if (!response.ok) {
    let code = "GATEWAY_REQUEST_FAILED";
    let message = `Gateway returned HTTP ${String(response.status)}`;
    try {
      const body = (await response.json()) as Partial<ErrorEnvelope>;
      code = body.error?.code ?? code;
      message = body.error?.message ?? message;
    } catch {
      // A non-JSON upstream failure retains the safe generic message.
    }
    throw new GatewayError(response.status, code, message);
  }
  return (await response.json()) as T;
}

export const getHealth = (signal?: AbortSignal) =>
  requestJson<ServiceHealth>("/health", {}, signal);

export const getSuperDocsStatus = (signal?: AbortSignal) =>
  requestJson<IntegrationStatus>("/integrations/superdocs/status", {}, signal);

export const getCurrentSession = (signal?: AbortSignal) =>
  requestJson<DemoSession>("/auth/me", {}, signal);

export const startDemoSession = (persona: "employee" | "reviewer") =>
  requestJson<DemoSession>("/auth/demo/session", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ persona }),
  });

export const startEmployeeSession = () => startDemoSession("employee");

export const listPackets = (cursor?: string, signal?: AbortSignal) =>
  requestJson<PacketPage>(`/packets?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`, {}, signal);

export const createPacket = (input: {
  title: string;
  target_role: string;
  target_level: string;
  idempotencyKey: string;
}) =>
  requestJson<Packet>("/packets", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": input.idempotencyKey,
    },
    body: JSON.stringify({
      title: input.title,
      target_role: input.target_role,
      target_level: input.target_level,
      template_id: "tpl_promotion_standard_v1",
      rubric_version_id: "rub_promotion_standard_v1",
    }),
  });

export const listArtifacts = (packetId: string, signal?: AbortSignal) =>
  requestJson<ArtifactPage>(`/packets/${encodeURIComponent(packetId)}/artifacts`, {}, signal);

export const getEvidenceProcessingSummary = (packetId: string, signal?: AbortSignal) =>
  requestJson<EvidenceProcessingSummary>(
    `/packets/${encodeURIComponent(packetId)}/evidence/processing-summary`,
    {},
    signal,
  );

export const listEvidenceChunks = (packetId: string, cursor?: string, signal?: AbortSignal) =>
  requestJson<EvidenceChunkPage>(
    `/packets/${encodeURIComponent(packetId)}/evidence/chunks?limit=10${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ""}`,
    {},
    signal,
  );

export const uploadArtifact = (packetId: string, file: File, idempotencyKey: string) => {
  const body = new FormData();
  body.set("file", file);
  return requestJson<Artifact>(`/packets/${encodeURIComponent(packetId)}/artifacts`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body,
  });
};

export type CoverageStatus = "COVERED" | "WEAK" | "MISSING" | "CONFLICTING";

export interface CriterionMapping {
  id: string;
  chunk_id: string;
  artifact_id: string;
  filename: string;
  score: number;
  stance: "SUPPORTING" | "CONFLICTING";
  rationale: string;
  status: string;
  excerpt: string;
  source_locator: Record<string, unknown>;
  review_id: string | null;
  review_status: string | null;
  review_version: number | null;
}

export interface CriterionCoverage {
  id: string;
  key: string;
  title: string;
  description: string;
  minimum_approved_evidence: number;
  status: CoverageStatus;
  approved_count: number;
  proposed_count: number;
  conflicting_count: number;
  mappings: CriterionMapping[];
}

export interface PacketCoverage {
  packet_id: string;
  summary: Record<"covered" | "weak" | "missing" | "conflicting", number>;
  criteria: CriterionCoverage[];
}

export interface ReviewItem {
  id: string;
  item_type: "EVIDENCE_MAPPING" | "CLAIM";
  status: string;
  version: number;
  criterion_id: string;
  criterion_title: string;
  content: string;
  source_locator: Record<string, unknown>;
  score: number | null;
  stance: string | null;
  created_at: string;
}

export interface ReviewQueue {
  packet_id: string;
  items: ReviewItem[];
}

export interface Citation {
  chunk_id: string;
  quote: string;
  source_locator: Record<string, unknown>;
}

export interface Claim {
  id: string;
  criterion_id: string;
  criterion_title: string;
  content: string;
  status: string;
  version: number;
  review_id: string;
  review_status: string;
  review_version: number;
  citations: Citation[];
}

export interface ClaimPage {
  packet_id: string;
  items: Claim[];
}

export interface DecisionResult {
  decision_id: string;
  review_id: string;
  item_type: string;
  status: string;
  version: number;
  generated_claim_id: string | null;
  packet_status: string;
}

export const getPacketCoverage = (packetId: string, signal?: AbortSignal) =>
  requestJson<PacketCoverage>(`/packets/${encodeURIComponent(packetId)}/coverage`, {}, signal);

export const listPacketReviews = (packetId: string, signal?: AbortSignal) =>
  requestJson<ReviewQueue>(`/packets/${encodeURIComponent(packetId)}/reviews`, {}, signal);

export const listPacketClaims = (packetId: string, signal?: AbortSignal) =>
  requestJson<ClaimPage>(`/packets/${encodeURIComponent(packetId)}/claims`, {}, signal);

export const decideReview = (
  packetId: string,
  review: Pick<ReviewItem, "id" | "version">,
  decision: "APPROVE" | "REJECT",
  reason: string | undefined,
  idempotencyKey: string,
) =>
  requestJson<DecisionResult>(
    `/packets/${encodeURIComponent(packetId)}/reviews/${encodeURIComponent(review.id)}/decisions`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "If-Match": `"${String(review.version)}"`,
        "Idempotency-Key": idempotencyKey,
      },
      body: JSON.stringify({ decision, reason }),
    },
  );

export interface DocumentProposal {
  id: string; ordinal: number; section_key: string; proposed_text: string;
  citation_marker: string; status: string; version: number;
}
export interface DocumentExport {
  id: string; format: "DOCX" | "PDF"; status: string; filename: string | null;
  size_bytes: number | null; verification: Record<string, unknown>;
  warnings: Record<string, unknown>[]; download_url: string | null;
}
export interface ControlledDocument {
  id: string; title: string; version: number; status: string; provider_mode: string;
  provider_configured: boolean; claim_count: number; proposals: DocumentProposal[];
  exports: DocumentExport[]; created_at: string;
}
export interface EditorDocument {
  id: string; status: string; edit_version: number; content_html: string;
  touched_chunk_ids: string[];
}
export interface DocumentPage { packet_id: string; items: ControlledDocument[]; }

export const listDocuments = (packetId: string, signal?: AbortSignal) =>
  requestJson<DocumentPage>(`/packets/${encodeURIComponent(packetId)}/documents`, {}, signal);
export const generateDocument = (packetId: string, idempotencyKey: string) =>
  requestJson<ControlledDocument>(`/packets/${encodeURIComponent(packetId)}/documents/generate`, {
    method: "POST", headers: { "Idempotency-Key": idempotencyKey },
  });
export const getEditorDocument = (
  packetId: string, documentId: string, signal?: AbortSignal,
) => requestJson<EditorDocument>(
  `/packets/${encodeURIComponent(packetId)}/documents/${encodeURIComponent(documentId)}/content`,
  {}, signal,
);
export const saveEditorDocument = (
  packetId: string,
  document: Pick<EditorDocument, "id" | "edit_version">,
  contentHtml: string,
  touchedChunkIds: string[],
  idempotencyKey: string,
) => requestJson<EditorDocument>(
  `/packets/${encodeURIComponent(packetId)}/documents/${encodeURIComponent(document.id)}/content`,
  {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "If-Match": `"${String(document.edit_version)}"`,
      "Idempotency-Key": idempotencyKey,
    },
    body: JSON.stringify({ content_html: contentHtml, touched_chunk_ids: touchedChunkIds }),
  },
);
export const decideDocumentProposal = (
  packetId: string, proposal: Pick<DocumentProposal, "id" | "version">,
  decision: "APPROVE" | "REJECT",
  reason: string | undefined,
  idempotencyKey: string,
) => requestJson<{ proposal_id: string; status: string; version: number; document_status: string }>(
  `/packets/${encodeURIComponent(packetId)}/document-proposals/${encodeURIComponent(proposal.id)}/decisions`,
  { method: "POST", headers: { "Content-Type": "application/json",
      "If-Match": `"${String(proposal.version)}"`,
      "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ decision, reason }) },
);
export const createDocumentExport = (
  packetId: string, format: "DOCX" | "PDF", idempotencyKey: string,
) =>
  requestJson<DocumentExport>(`/packets/${encodeURIComponent(packetId)}/exports`, {
    method: "POST", headers: { "Content-Type": "application/json",
      "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ format }),
  });

export interface SuperDocsJobPage { packet_id: string; items: SuperDocsJob[]; }

export const listSuperDocsJobs = (
  packetId: string,
  documentId: string,
  signal?: AbortSignal,
) => requestJson<SuperDocsJobPage>(
  `/packets/${encodeURIComponent(packetId)}/superdocs/jobs?document_id=${encodeURIComponent(documentId)}`,
  {},
  signal,
);

export const startSuperDocsEdit = (
  packetId: string,
  documentId: string,
  instruction: string,
  modelTier: "core" | "turbo" | "pro" | "max",
  idempotencyKey: string,
) => requestJson<SuperDocsJob>(`/packets/${encodeURIComponent(packetId)}/superdocs/jobs`, {
  method: "POST",
  headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
  body: JSON.stringify({ document_id: documentId, instruction, model_tier: modelTier,
    thinking_depth: modelTier === "max" ? "deep" : "balanced" }),
});

export const refreshSuperDocsJob = (packetId: string, jobId: string) =>
  requestJson<SuperDocsJob>(
    `/packets/${encodeURIComponent(packetId)}/superdocs/jobs/${encodeURIComponent(jobId)}/refresh`,
    { method: "POST" },
  );

export const decideSuperDocsJob = (
  packetId: string,
  job: Pick<SuperDocsJob, "id" | "version" | "changes">,
  decisions: { change_id: string; decision: "APPROVE" | "REJECT"; reason?: string }[],
  idempotencyKey: string,
) => requestJson<SuperDocsJob>(
  `/packets/${encodeURIComponent(packetId)}/superdocs/jobs/${encodeURIComponent(job.id)}/decisions`,
  { method: "POST", headers: { "Content-Type": "application/json", "If-Match": `"${String(job.version)}"`,
      "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ changes: decisions }) },
);

export const continueSuperDocsJob = (
  packetId: string,
  job: Pick<SuperDocsJob, "id" | "version">,
  shouldContinue: boolean,
) => requestJson<SuperDocsJob>(
  `/packets/${encodeURIComponent(packetId)}/superdocs/jobs/${encodeURIComponent(job.id)}/continue`,
  { method: "POST", headers: { "Content-Type": "application/json", "If-Match": `"${String(job.version)}"` },
    body: JSON.stringify({ should_continue: shouldContinue }) },
  );

export interface AgentCitation {
  document_id: string;
  filename: string;
  chunk_id: string | null;
  line: number;
  source_locator: Record<string, unknown>;
  quote: string;
  evidence_id: string;
}

export interface AgentProposal {
  id: string;
  text: string;
  citations: AgentCitation[];
}

export interface AgentFinding {
  id: string;
  code: string;
  severity: string;
  message: string;
  sources: AgentCitation[];
}

export interface AgentRun {
  id: string;
  packet_id: string;
  status: string;
  interrupt: { kind?: string; failed_stage?: string; message?: string } | null;
  findings: AgentFinding[];
  proposals: AgentProposal[];
  committed_claims: AgentProposal[];
  committed_findings: AgentFinding[];
  zero_findings: boolean;
  result_hash: string;
  stage_trace: { stage: string; outcome: string; duration_ms: number }[];
  stage_timings_ms: Record<string, number>;
  estimated_cost_usd: number;
  unchanged_claim_hashes: Record<string, string>;
  execution_plan: string[];
  planning_reason: string;
  change_manifest: Record<string, unknown>;
}

export interface AgentRunSummary {
  id: string;
  status: string;
  previous_run_id: string | null;
  changed_document_ids: string[];
  result_hash: string;
  estimated_cost_usd: number;
  created_at: string;
  completed_at: string | null;
}

export interface AgentRunPage { packet_id: string; items: AgentRunSummary[]; total: number; }

export const listAgentRuns = (packetId: string, signal?: AbortSignal) =>
  requestJson<AgentRunPage>(
    `/packets/${encodeURIComponent(packetId)}/agent/runs?limit=25`, {}, signal,
  );

export const getAgentRun = (packetId: string, runId: string, signal?: AbortSignal) =>
  requestJson<AgentRun>(
    `/packets/${encodeURIComponent(packetId)}/agent/runs/${encodeURIComponent(runId)}`,
    {},
    signal,
  );

const defaultAgentRulePack = {
  id: "rules_promotion_ui",
  version: 1,
  title: "Promotion evidence review",
  rules: [
    {
      id: "rule_measured_impact",
      title: "Measured impact should be present",
      kind: "required_term",
      pattern: "\\b(reduced|improved|increased|saved|delivered)\\b",
      severity: "warning",
    },
  ],
  style_guide: "Use concise source-grounded statements; preserve exact source language; surface conflicts for explicit review.",
};

export const startAgentRun = (
  packetId: string,
  idempotencyKey: string,
  demonstrateRecovery = false,
) => requestJson<AgentRun>(`/packets/${encodeURIComponent(packetId)}/agent/runs`, {
  method: "POST",
  headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
  body: JSON.stringify({
    rule_pack: defaultAgentRulePack,
    failure_budget: demonstrateRecovery ? { extract: 1 } : {},
  }),
});

export const decideAgentBranch = (
  packetId: string,
  runId: string,
  decision: "retry" | "skip" | "escalate",
  idempotencyKey: string,
) => requestJson<AgentRun>(
  `/packets/${encodeURIComponent(packetId)}/agent/runs/${encodeURIComponent(runId)}/branches`,
  {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({ decision }),
  },
);

export const reviewAgentRun = (
  packetId: string,
  runId: string,
  decisions: { proposal_id: string; approved: boolean; feedback?: string }[],
  findingDecisions: { finding_id: string; approved: boolean; feedback?: string }[],
  idempotencyKey: string,
) => requestJson<AgentRun>(
  `/packets/${encodeURIComponent(packetId)}/agent/runs/${encodeURIComponent(runId)}/reviews`,
  {
    method: "POST",
    headers: { "Content-Type": "application/json", "Idempotency-Key": idempotencyKey },
    body: JSON.stringify({
      acknowledged_findings: true,
      decisions,
      finding_decisions: findingDecisions,
    }),
  },
);
