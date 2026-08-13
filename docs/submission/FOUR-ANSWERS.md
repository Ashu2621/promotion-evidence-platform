# Four Submission Answers - Candidate Draft

Rewrite these in your own voice before submission. Keep only observations you personally saw.

## 1. What broke?

The main integration mistake was assuming one approval round. A mixed approve/reject request returned a
revised proposal, so the first test treated valid ongoing work as failure. The fix was to model review as a
loop: poll -> distinguish change review from continue prompt -> persist exact decisions -> resume -> poll
again until a terminal state. This exposed why a durable state machine matters more than a “submit once”
UI.

The documentation/UI exposed several client configurations, but the most useful production contract was
the official MCP tool catalog itself. I verified the tool list and used upload, async chat, approval and export.
Long-running operations need explicit in-progress language; otherwise a quiet poll window looks like a
crash. The provider export returns a secure URL, which must be downloaded without forwarding the bearer
header to that external URL.

I also initially believed the development account was Pro, but the account-status tool reported a free tier.
The system now keeps live tests opt-in and small and proves core behavior offline.

## 2. What one number would you watch every morning?

**Verified approved edits per active team per week.** An edit counts only when a user approved it, it landed
in the intended location, export verification passed and no later recovery marked it in doubt. This combines
activation, recurring value and trust. Raw chat messages or generated documents can rise while the product
still fails to do useful document work; verified approved edits cannot.

I would segment it by team cohort and pair it with rejection/revert rate as a guardrail, but I would keep one
primary number to prevent optimizing vanity usage.

## 3. Five features next, in order

1. First-class provider reconciliation/in-doubt recovery for timeouts after possible side effects.
2. Stable cross-format chunk mapping for Word tables, list numbering, images and content controls.
3. Provider-independent benchmark fixtures for surgical edit fidelity and approval-loop correctness.
4. Versioned reusable rule/style packs with explainable diffs and rollout controls.
5. Team-level quality/cost console: verified edits, reject/revert causes, p95 stage latency and operations.

I would defer broad integrations and real-time collaboration to make room. I would immediately fix unclear
quiet processing states, any empty diff caused by nested JSON parsing, and any workflow that loses a
decision after reload.

## 4. Development and GTM operations run by agents

I would run bounded loops with durable queues and evidence-based gates. Product signals create ranked
problem briefs. A research agent clusters support/usage evidence; a planner proposes one measurable
experiment; coding agents work in isolated branches; independent verifier agents run tests, security scans
and sibling-case adversarial checks. A human approves the problem, irreversible release and any customer
communication. Production canaries automatically compare verified-edit success, tail latency, error class,
reject/revert rate and cost; regression triggers rollback and an incident document maintained by an agent.

For GTM, agents maintain an approved account/use-case graph from public/licensed sources, draft internal
research and personalize collateral from a reviewed claim library. Humans choose targets and send every
message; agents never impersonate users, astroturf, or contact anyone autonomously. Feedback is linked
back to the feature/experiment that produced it. What breaks first is evaluation quality: if success criteria
are vague, many agents produce volume rather than truth. The control is one owner per loop, declared
budgets/stopping rules, sampled human audits and no promotion to production or outbound without measured
acceptance.
