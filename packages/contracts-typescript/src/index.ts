export type ReviewState =
  | "IDLE" | "SUBMITTED" | "WORKING" | "AWAITING_REVIEW"
  | "PARTIALLY_DECIDED" | "RESUMING" | "AWAITING_CONTINUE"
  | "PARTIAL_STOPPED" | "FINISHED" | "FAILED" | "CANCELLED"
  | "RECOVERY_REQUIRED";

export type ErrorEnvelope = {
  error: {
    code: string;
    message: string;
    retryable: boolean;
    suggested_action?: string;
    request_id: string;
    details: Record<string, string | number | boolean | null>;
  };
};

export type PacketStatus =
  | "DRAFT" | "EVIDENCE_PROCESSING" | "EVIDENCE_REVIEW" | "CLAIM_REVIEW"
  | "DOCUMENT_REVIEW" | "EXPORTING" | "VERIFYING" | "MANUAL_REVIEW"
  | "RECOVERY_REQUIRED" | "COMPLETE" | "ARCHIVED";

export interface Packet {
  id: string;
  title: string;
  target_role: string;
  target_level: string;
  template_id: string;
  rubric_version_id: string;
  status: PacketStatus;
  version: number;
  coverage: Record<"covered" | "weak" | "missing" | "conflicting", number>;
  pending_reviews: number;
  current_document_id: string | null;
  created_at: string;
  updated_at: string;
}

export type ArtifactType = "PDF" | "DOCX" | "MARKDOWN" | "TEXT" | "KPI_CSV";

export interface Artifact {
  id: string;
  packet_id: string;
  version_id: string;
  filename: string;
  type: ArtifactType;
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

export interface EvidenceChunk {
  id: string;
  artifact_id: string;
  artifact_version_id: string;
  ordinal: number;
  content: string;
  source_locator: { kind: string; [key: string]: unknown };
  indexed_at: string | null;
}

export type CoverageStatus = "COVERED" | "WEAK" | "MISSING" | "CONFLICTING";
export type MappingStance = "SUPPORTING" | "CONFLICTING";
export type ReviewItemType = "EVIDENCE_MAPPING" | "CLAIM";
export type ReviewDecision = "APPROVE" | "REJECT";

export interface CriterionEvidenceMapping {
  id: string;
  chunk_id: string;
  artifact_id: string;
  filename: string;
  score: number;
  stance: MappingStance;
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
  mappings: CriterionEvidenceMapping[];
}

export interface PacketCoverage {
  packet_id: string;
  summary: Record<"covered" | "weak" | "missing" | "conflicting", number>;
  criteria: CriterionCoverage[];
}

export interface ReviewQueueItem {
  id: string;
  item_type: ReviewItemType;
  status: string;
  version: number;
  criterion_id: string;
  criterion_title: string;
  content: string;
  source_locator: Record<string, unknown>;
  score: number | null;
  stance: MappingStance | null;
  created_at: string;
}

export interface ClaimCitation {
  chunk_id: string;
  quote: string;
  source_locator: Record<string, unknown>;
}

export interface CitationBackedClaim {
  id: string;
  criterion_id: string;
  criterion_title: string;
  content: string;
  status: string;
  version: number;
  review_id: string;
  review_status: string;
  review_version: number;
  citations: ClaimCitation[];
}

export interface ReviewDecisionResult {
  decision_id: string;
  review_id: string;
  item_type: ReviewItemType;
  status: string;
  version: number;
  generated_claim_id: string | null;
  packet_status: PacketStatus;
}

export interface DocumentProposal {
  id: string;
  ordinal: number;
  section_key: string;
  proposed_text: string;
  citation_marker: string;
  status: string;
  version: number;
}

export interface VerifiedDocumentExport {
  id: string;
  format: "DOCX" | "PDF";
  status: string;
  filename: string | null;
  size_bytes: number | null;
  verification: Record<string, unknown>;
  warnings: Record<string, unknown>[];
  download_url: string | null;
}

export interface ControlledDocument {
  id: string;
  title: string;
  version: number;
  status: string;
  provider_mode: "LOCAL" | "SUPERDOCS";
  provider_configured: boolean;
  claim_count: number;
  proposals: DocumentProposal[];
  exports: VerifiedDocumentExport[];
  created_at: string;
}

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
  instruction: string;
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
