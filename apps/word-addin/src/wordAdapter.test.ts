import { describe, expect, it } from "vitest";

import { buildWordApplicationPlan, type ProposedChange } from "./wordAdapter";

const changes: ProposedChange[] = [
  {
    change_id: "change-a", operation: "edit", chunk_id: "chunk-a",
    insert_after_chunk_id: null, old_html: "<p>Old measured result</p>",
    new_html: "<p>New measured result</p>",
  },
  {
    change_id: "change-b", operation: "edit", chunk_id: "chunk-b",
    insert_after_chunk_id: null, old_html: "<p>Keep this</p>",
    new_html: "<p>Unsupported rewrite</p>",
  },
];

describe("exact Word range planning", () => {
  it("plans approved items and makes rejected items a no-op", () => {
    const result = buildWordApplicationPlan(
      changes,
      [
        { change_id: "change-a", decision: "APPROVE" },
        { change_id: "change-b", decision: "REJECT", reason: "Unsupported claim." },
      ],
      [
        { chunkId: "chunk-a", text: "Old measured result" },
        { chunkId: "chunk-b", text: "Keep this" },
      ],
    );
    expect(result).toEqual([{
      changeId: "change-a", targetChunkId: "chunk-a",
      expectedText: "Old measured result", replacementText: "New measured result",
      location: "replace",
    }]);
  });

  it("fails closed for stale, ambiguous, or partially decided targets", () => {
    expect(() => buildWordApplicationPlan(
      changes,
      [{ change_id: "change-a", decision: "APPROVE" }],
      [{ chunkId: "chunk-a", text: "Old measured result" }],
    )).toThrow(/every proposed change/i);
    expect(() => buildWordApplicationPlan(
      [changes[0]],
      [{ change_id: "change-a", decision: "APPROVE" }],
      [{ chunkId: "chunk-a", text: "Human changed this" }],
    )).toThrow(/stale/i);
    expect(() => buildWordApplicationPlan(
      [changes[0]],
      [{ change_id: "change-a", decision: "APPROVE" }],
      [
        { chunkId: "chunk-a", text: "Old measured result" },
        { chunkId: "chunk-a", text: "Old measured result" },
      ],
    )).toThrow(/ambiguous/i);
  });
});
