import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import AgentWorkspace from "./AgentWorkspace";

describe("AgentWorkspace", () => {
  it("shows the explicit branch choices and exact canonical source locator", async () => {
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: Number.POSITIVE_INFINITY } },
    });
    client.setQueryData(["agent-runs", "pkt_test"], {
      packet_id: "pkt_test",
      total: 1,
      items: [{
        id: "run_test",
        status: "AWAITING_REVIEW",
        previous_run_id: null,
        changed_document_ids: [],
        result_hash: "",
        estimated_cost_usd: 0,
        created_at: "2026-08-20T00:00:00Z",
        completed_at: null,
      }],
    });
    client.setQueryData(["agent-run", "pkt_test", "run_test"], {
      id: "run_test",
      packet_id: "pkt_test",
      status: "AWAITING_REVIEW",
      interrupt: { kind: "item_review" },
      findings: [],
      proposals: [{
        id: "proposal_test",
        text: "Reduced latency by 42 percent.",
        citations: [{
          document_id: "doc_review",
          filename: "review.pdf",
          chunk_id: "chk_review",
          line: 1,
          source_locator: { kind: "pdf", page_start: 7, page_end: 7, line_start: 11, line_end: 11 },
          quote: "Reduced latency by 42 percent.",
          evidence_id: "ev_test",
        }],
      }],
      committed_claims: [],
      committed_findings: [],
      zero_findings: true,
      result_hash: "",
      stage_trace: [
        { stage: "planner", outcome: "extract → draft → validate", duration_ms: 0.4 },
      ],
      stage_timings_ms: {},
      estimated_cost_usd: 0,
      unchanged_claim_hashes: {},
      execution_plan: ["extract", "draft", "validate"],
      planning_reason: "source text must be extracted",
      change_manifest: {},
    });

    render(<QueryClientProvider client={client}>
      <AgentWorkspace packetId="pkt_test" persona="reviewer" />
    </QueryClientProvider>);

    expect((await screen.findAllByText("Reduced latency by 42 percent.")).length).toBe(2);
    expect(screen.getByText(/review\.pdf.*page start 7/i)).not.toBeNull();
    expect(screen.getByRole("button", { name: "Approve" }).hasAttribute("disabled")).toBe(false);
    expect(screen.getByRole("button", { name: "Start recovery demo" }).hasAttribute("disabled")).toBe(true);
  });
});
