# SuperDocs Product Feedback - Observed During Build

This is a candidate draft. Report reproducible product issues through the in-app bug button or task email;
do not use this file as a substitute for a report.

## Revised proposal after mixed decisions

- Action: submitted one approval and one rejection with feedback in the same provider review.
- Expected: approved change lands; rejected change either terminates or becomes a visible revision.
- Observed: the provider correctly returned another proposed change round. My first integration assumed a
  single review round and therefore stopped too early.
- Impact: integration bug on my side, but the documentation/examples could emphasize repeated review
  rounds with a complete mixed-decision example.
- Reproduction: synthetic two-change document -> reject one -> poll same job.

## Long-running quiet state

- Action: used async chat at a deeper model setting.
- Expected: clear progress or stable processing indication.
- Observed: polling can remain quiet long enough to resemble a stalled operation.
- Impact: confusing but not blocking when the integration treats it as processing and exposes “check now.”
- Suggested improvement: include normalized progress/next-poll hints in every async job response.

## Account-tier expectation mismatch

- Action: changed browser account/key and called the account-status tool.
- Expected: the stated Pro account tier.
- Observed: API reported free tier with a 500-operation monthly allowance.
- Impact: live-test budget planning changed; no functional blocker.
- Suggested improvement: make active API key/account tier and remaining operations prominent beside key
  generation, without ever revealing the full key after creation.

## Configuration ergonomics

- Action: compared Claude Code, direct HTTP MCP, editor JSON and proxy configuration blocks.
- Expected: one canonical secure environment-variable example per client.
- Observed: direct examples are convenient, but copied bearer literals can leak into shell history or config.
- Impact: security risk for inexperienced integrators.
- Suggested improvement: lead with environment/secret injection, place literal-key snippets behind a warning,
  and add a copyable key-rotation checklist.
