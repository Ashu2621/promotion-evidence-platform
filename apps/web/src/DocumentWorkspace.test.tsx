import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import DocumentWorkspace from "./DocumentWorkspace";

afterEach(() => vi.restoreAllMocks());

describe("SuperDocs item review", () => {
  it("submits one explicit mixed decision for every pending change", async () => {
    const requests: Request[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation((input, init) => {
      const request = new Request(input, init);
      requests.push(request.clone());
      const url = request.url;
      const body = url.includes("/superdocs/jobs/") && url.endsWith("/decisions")
        ? {
            id: "sdj_123456", document_id: "doc_123456", status: "IN_PROGRESS",
            version: 3, approval_round: 1, progress: 30, progress_message: null, changes: [],
            continuation_prompt: null, model_tier: "pro", thinking_depth: "balanced",
            retryable: false, error_code: null, error_message: null,
            expires_at: "2026-08-14T10:00:00Z", started_at: "2026-08-14T09:00:00Z",
            updated_at: "2026-08-14T09:01:00Z",
          }
        : url.includes("/superdocs/jobs")
          ? {
              packet_id: "pkt_123456", items: [{
                id: "sdj_123456", document_id: "doc_123456",
                status: "AWAITING_APPROVAL", version: 2, approval_round: 0, progress: 25,
                progress_message: null,
                changes: [
                  { change_id: "change-a", operation: "edit", chunk_id: "a",
                    insert_after_chunk_id: null, old_html: "<p>Old A</p>",
                    new_html: "<p>New A</p>", explanation: "Clarify A" },
                  { change_id: "change-b", operation: "edit", chunk_id: "b",
                    insert_after_chunk_id: null, old_html: "<p>Old B</p>",
                    new_html: "<p>New B</p>", explanation: "Clarify B" },
                ],
                continuation_prompt: null, model_tier: "pro", thinking_depth: "balanced",
                retryable: false, error_code: null, error_message: null,
                expires_at: "2026-08-14T10:00:00Z", started_at: "2026-08-14T09:00:00Z",
                updated_at: "2026-08-14T09:01:00Z",
              }],
            }
          : {
              packet_id: "pkt_123456", items: [{
                id: "doc_123456", title: "Packet", version: 1, status: "IN_REVIEW",
                provider_mode: "LOCAL", provider_configured: true, claim_count: 1,
                proposals: [], exports: [], created_at: "2026-08-14T09:00:00Z",
              }],
            };
      return Promise.resolve(new Response(JSON.stringify(body), {
        status: 200, headers: { "Content-Type": "application/json" },
      }));
    });
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={client}>
      <DocumentWorkspace packetId="pkt_123456" persona="reviewer" />
    </QueryClientProvider>);

    fireEvent.click(await screen.findByLabelText("Approve change 1"));
    fireEvent.click(screen.getByLabelText("Reject change 2"));
    fireEvent.change(screen.getByLabelText("Rejection reason for change 2"), {
      target: { value: "Keep the original measured outcome." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Submit 2 decisions" }));

    await waitFor(() => expect(requests.some((request) =>
      request.url.endsWith("/decisions"))).toBe(true));
    const decisionRequest = requests.find((request) => request.url.endsWith("/decisions"));
    expect(decisionRequest).toBeDefined();
    if (!decisionRequest) throw new Error("Decision request was not sent.");
    const payload = await decisionRequest.json() as { changes: unknown[] };
    expect(payload.changes).toEqual([
      { change_id: "change-a", decision: "APPROVE" },
      { change_id: "change-b", decision: "REJECT",
        reason: "Keep the original measured outcome." },
    ]);
  });
});
