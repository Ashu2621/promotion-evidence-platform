import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  decideReview,
  GatewayError,
  getPacketCoverage,
  listPacketClaims,
  listPacketReviews,
  type ReviewItem,
} from "./api";

function errorMessage(error: unknown): string {
  return error instanceof GatewayError ? error.message : "The review could not be saved.";
}

export default function ReviewWorkspace({
  packetId,
  canDecide,
}: {
  packetId: string;
  canDecide: boolean;
}) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("Evidence does not satisfy the rubric criterion.");
  const coverage = useQuery({
    queryKey: ["coverage", packetId],
    queryFn: ({ signal }) => getPacketCoverage(packetId, signal),
  });
  const reviews = useQuery({
    queryKey: ["reviews", packetId],
    queryFn: ({ signal }) => listPacketReviews(packetId, signal),
  });
  const claims = useQuery({
    queryKey: ["claims", packetId],
    queryFn: ({ signal }) => listPacketClaims(packetId, signal),
  });
  const decision = useMutation({
    mutationFn: ({ review, value, idempotencyKey }: { review: ReviewItem;
      value: "APPROVE" | "REJECT"; idempotencyKey: string }) =>
      decideReview(packetId, review, value, value === "REJECT" ? reason : undefined,
        idempotencyKey),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["coverage", packetId] }),
        queryClient.invalidateQueries({ queryKey: ["reviews", packetId] }),
        queryClient.invalidateQueries({ queryKey: ["claims", packetId] }),
        queryClient.invalidateQueries({ queryKey: ["packets"] }),
      ]);
    },
  });
  const pending = (reviews.data?.items ?? []).filter((item) => item.status === "PENDING");

  return (
    <section className="reviewWorkspace" aria-label="Rubric coverage and review">
      <div className="reviewHeader">
        <div>
          <p className="eyebrow">Phase 3 · Human-controlled</p>
          <h3>Rubric coverage and grounded claims</h3>
        </div>
        {coverage.data && (
          <div className="coverageTotals" aria-label="Coverage totals">
            <strong>{String(coverage.data.summary.covered)} covered</strong>
            <span>{String(coverage.data.summary.weak)} weak</span>
            <span>{String(coverage.data.summary.missing)} missing</span>
            <span>{String(coverage.data.summary.conflicting)} conflicting</span>
          </div>
        )}
      </div>

      {coverage.isPending && <p>Calculating deterministic coverage…</p>}
      {coverage.isError && <p className="formError" role="alert">{errorMessage(coverage.error)}</p>}
      <div className="criteriaGrid">
        {(coverage.data?.criteria ?? []).map((criterion) => (
          <article className={`criterionCard ${criterion.status.toLowerCase()}`} key={criterion.id}>
            <span className="coverageState">{criterion.status}</span>
            <h4>{criterion.title}</h4>
            <p>{criterion.description}</p>
            <small>
              {String(criterion.approved_count)} approved · {String(criterion.proposed_count)} proposed
            </small>
            {criterion.mappings[0] && <blockquote>{criterion.mappings[0].excerpt}</blockquote>}
          </article>
        ))}
      </div>

      <div className="reviewColumns">
        <div className="reviewQueue">
          <h4>{canDecide ? "Decision queue" : "Pending human decisions"}</h4>
          {canDecide && (
            <label>
              Rejection reason
              <input value={reason} onChange={(event) => setReason(event.target.value)} />
            </label>
          )}
          {pending.length === 0 && <p>No pending review items.</p>}
          {pending.slice(0, 8).map((item) => (
            <article key={item.id}>
              <span>{item.item_type.replaceAll("_", " ")} · v{String(item.version)}</span>
              <strong>{item.criterion_title}</strong>
              <p>{item.content}</p>
              {canDecide && (
                <div>
                  <button
                    type="button"
                    onClick={() => decision.mutate({ review: item, value: "APPROVE",
                      idempotencyKey: `review-${item.id}-${String(item.version)}-approve` })}
                    disabled={decision.isPending}
                  >
                    Approve
                  </button>
                  <button
                    className="rejectButton"
                    type="button"
                    onClick={() => decision.mutate({ review: item, value: "REJECT",
                      idempotencyKey: `review-${item.id}-${String(item.version)}-reject` })}
                    disabled={decision.isPending || reason.trim().length < 3}
                  >
                    Reject
                  </button>
                </div>
              )}
            </article>
          ))}
          {decision.isError && <p className="formError" role="alert">{errorMessage(decision.error)}</p>}
        </div>

        <div className="claimList">
          <h4>Citation-backed claims</h4>
          {(claims.data?.items ?? []).length === 0 && <p>Approve evidence mappings to propose claims.</p>}
          {(claims.data?.items ?? []).map((claim) => (
            <article key={claim.id}>
              <span>{claim.status} · {claim.criterion_title}</span>
              <strong>{claim.content}</strong>
              <blockquote>{claim.citations[0]?.quote}</blockquote>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
