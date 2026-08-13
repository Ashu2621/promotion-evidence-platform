import { getAccessToken, getApiBaseUrl } from "./auth";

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

export interface Packet {
  id: string;
  title: string;
  target_role: string;
  target_level: string;
  template_id: string;
  rubric_version_id: string;
  status: string;
  version: number;
  created_at: string;
  updated_at: string;
}

export interface PacketPage {
  items: Packet[];
  page: { next_cursor: string | null; has_more: boolean };
}

export interface Artifact {
  id: string;
  packet_id: string;
  version_id: string;
  filename: string;
  type: string;
  status: string;
  size_bytes: number;
  sha256: string;
  processing_job_id: string | null;
  classification: string | null;
  classification_confidence: number | null;
  chunk_count: number;
  error_code: string | null;
  created_at: string;
}

export interface ArtifactPage {
  items: Artifact[];
  page: { next_cursor: string | null; has_more: boolean };
}

export interface EvidenceChunk {
  id: string;
  artifact_id: string;
  artifact_version_id: string;
  ordinal: number;
  content: string;
  source_locator: { kind: string; [key: string]: unknown };
  indexed_at: string | null;
}

export interface EvidenceChunkPage {
  items: EvidenceChunk[];
  has_more: boolean;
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
      const body = (await response.json()) as {
        error?: { code?: string; message?: string };
      };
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

export const listPackets = (signal?: AbortSignal) =>
  requestJson<PacketPage>("/packets?limit=20", {}, signal);

export const createPacket = (input: {
  title: string;
  target_role: string;
  target_level: string;
}) =>
  requestJson<Packet>("/packets", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": `packet-${crypto.randomUUID()}`,
    },
    body: JSON.stringify({
      ...input,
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

export const listEvidenceChunks = (packetId: string, signal?: AbortSignal) =>
  requestJson<EvidenceChunkPage>(
    `/packets/${encodeURIComponent(packetId)}/evidence/chunks?limit=100`,
    {},
    signal,
  );

export const uploadArtifact = (packetId: string, file: File) => {
  const body = new FormData();
  body.set("file", file);
  return requestJson<Artifact>(`/packets/${encodeURIComponent(packetId)}/artifacts`, {
    method: "POST",
    headers: { "Idempotency-Key": `artifact-${crypto.randomUUID()}` },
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
  reason?: string,
) =>
  requestJson<DecisionResult>(
    `/packets/${encodeURIComponent(packetId)}/reviews/${encodeURIComponent(review.id)}/decisions`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "If-Match": `"${String(review.version)}"`,
        "Idempotency-Key": `review-${crypto.randomUUID()}`,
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
export const generateDocument = (packetId: string) =>
  requestJson<ControlledDocument>(`/packets/${encodeURIComponent(packetId)}/documents/generate`, {
    method: "POST", headers: { "Idempotency-Key": `document-${crypto.randomUUID()}` },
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
) => requestJson<EditorDocument>(
  `/packets/${encodeURIComponent(packetId)}/documents/${encodeURIComponent(document.id)}/content`,
  {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "If-Match": `"${String(document.edit_version)}"`,
      "Idempotency-Key": `document-content-${crypto.randomUUID()}`,
    },
    body: JSON.stringify({ content_html: contentHtml, touched_chunk_ids: touchedChunkIds }),
  },
);
export const decideDocumentProposal = (
  packetId: string, proposal: Pick<DocumentProposal, "id" | "version">,
  decision: "APPROVE" | "REJECT",
) => requestJson<{ proposal_id: string; status: string; version: number; document_status: string }>(
  `/packets/${encodeURIComponent(packetId)}/document-proposals/${encodeURIComponent(proposal.id)}/decisions`,
  { method: "POST", headers: { "Content-Type": "application/json",
      "If-Match": `"${String(proposal.version)}"`,
      "Idempotency-Key": `document-decision-${crypto.randomUUID()}` },
    body: JSON.stringify({ decision, reason: decision === "REJECT" ? "Proposal needs revision." : undefined }) },
);
export const createDocumentExport = (packetId: string, format: "DOCX" | "PDF") =>
  requestJson<DocumentExport>(`/packets/${encodeURIComponent(packetId)}/exports`, {
    method: "POST", headers: { "Content-Type": "application/json",
      "Idempotency-Key": `export-${format.toLowerCase()}-${crypto.randomUUID()}` },
    body: JSON.stringify({ format }),
  });

export interface SuperDocsChange {
  change_id: string;
  operation: "edit" | "create" | "delete";
  chunk_id: string | null;
  insert_after_chunk_id: string | null;
  old_html: string | null;
  new_html: string | null;
  explanation: string;
}

export interface SuperDocsJob {
  id: string;
  document_id: string;
  status: string;
  version: number;
  approval_round: number;
  progress: number;
  progress_message: string | null;
  changes: SuperDocsChange[];
  continuation_prompt: Record<string, unknown> | null;
  model_tier: "core" | "turbo" | "pro" | "max";
  thinking_depth: "fast" | "balanced" | "deep";
  retryable: boolean;
  error_code: string | null;
  error_message: string | null;
  expires_at: string;
  started_at: string;
  updated_at: string;
}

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
) => requestJson<SuperDocsJob>(`/packets/${encodeURIComponent(packetId)}/superdocs/jobs`, {
  method: "POST",
  headers: { "Content-Type": "application/json", "Idempotency-Key": `superdocs-${crypto.randomUUID()}` },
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
) => requestJson<SuperDocsJob>(
  `/packets/${encodeURIComponent(packetId)}/superdocs/jobs/${encodeURIComponent(job.id)}/decisions`,
  { method: "POST", headers: { "Content-Type": "application/json", "If-Match": `"${String(job.version)}"`,
      "Idempotency-Key": `superdocs-decision-${crypto.randomUUID()}` },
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
