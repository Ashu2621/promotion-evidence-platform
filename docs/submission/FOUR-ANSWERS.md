# Four Submission Answers

## 1. What broke?

The blunt version: the happy path worked, but the state transitions around it
were easier to misunderstand than they should be. I found four provider/product
rough edges and two bugs in my own integration.

### Provider/product rough edges

1. **A quiet async job looked dead.** With deeper processing, polling could
   return no meaningful progress for long enough that I could not tell whether
   the job was working, stalled, or waiting for me. It eventually continued, so
   this was not data loss, but it was confusing. Every async response should
   expose a normalized state, last-progress time, suggested next poll, and a
   clear stalled/terminal distinction.

2. **The account tier did not match my expectation.** I believed the development
   account was Pro; the account-status tool reported a free tier and a
   500-operation monthly allowance. That changed the live-test budget. The
   active key's tier, remaining operations, reset date, and model availability
   should be visible beside key creation without revealing the secret again.

3. **The secure export URL is an easy credential-leak trap.** The export flow
   returns a signed external URL. A naive client that reuses its API client can
   forward the SuperDocs bearer token to that host. I prevented that by using a
   fresh unauthenticated downloader, HTTPS-only URL validation, and redirect
   restrictions. The docs should call this boundary out in the primary export
   example.

4. **Configuration examples made the insecure path too convenient.** Several
   client configurations made it easy to paste a bearer value directly into a
   JSON file or shell command. That works, but it can leave the key in config,
   shell history, screenshots, or logs. Environment/secret-manager injection
   should be the default example; literal-key examples should carry a warning
   and a short rotation checklist.

### Bugs in my integration

5. **I incorrectly assumed one review round.** A mixed approve/reject decision
   correctly produced a revised proposal. My first implementation interpreted
   that as a failed terminal state and stopped early. I replaced the submit-once
   flow with a durable loop: poll, distinguish a change review from a continue
   prompt, persist each item decision, resume, and repeat until an actual
   terminal state. The provider behaved correctly; the missing multi-round
   example made the wrong integration easy to write.

6. **My reviewer-to-employee switch left dead-looking controls.** The role
   indicator changed, but stale query state and genuinely disabled create/upload
   controls made the page appear broken. I fixed role-scoped cache invalidation,
   made the controls actionable role-switch affordances, surfaced switch errors,
   and added a regression test. This was my UI bug, not a provider bug.

Other confusing details were smaller but real: long jobs need visible elapsed
time, every billed intent needs an idempotency key, and continuation prompts
must be rendered differently from proposed document changes. I also learned not
to treat a successful HTTP response as proof that a document edit landed: I
reparse the exported DOCX/PDF and verify claims, citations, and source quotes.

I collected reproducible steps, impact, ownership, workaround, and suggested
fixes in `docs/submission/SUPERDOCS-FEEDBACK.md`. **Reporting status:** the report
is prepared locally; no in-app report or email was sent by automation. I would
submit it through the official channel before final handoff and would not claim
points for a report that was never sent. None of the remaining provider issues
blocks the task, so I would not label the report `urgent`. The manual-send,
attachment-safety, conduct, and automation-disclosure gates are recorded in
`docs/submission/CONDUCT-COMPLIANCE.md`.

## 2. If I ran the company, what one number would I watch every morning?

**Weekly Verified Teams:** the number of distinct customer workspaces that, in
the trailing seven days, approved at least one AI-proposed edit, exported the
document successfully, passed post-export verification, and did not later mark
that edit reverted or in doubt.

I would choose this instead of messages, generated documents, edits proposed,
or total seats. Those can grow while customers receive no trusted outcome.
Weekly Verified Teams combines activation, recurring use, human acceptance,
document correctness, and trust in one event. Counting each workspace once also
stops one power user from hiding weak adoption.

The event must be strict: a chat response does not count; a proposal does not
count; an approval without a verified export does not count. I would inspect
cohort retention, reject/revert rate, time to first verified edit, p95 latency,
and cost per verified edit as diagnostics, but I would keep one headline number
so the company cannot optimize a basket of vanity metrics.

## 3. Five features I would build next, in order

1. **First-class external-call reconciliation and in-doubt recovery.** Persist
   an idempotent intent before every provider mutation, record the provider
   receipt, reconcile ambiguous timeouts, and show the user whether retry is
   safe. This removes the most dangerous failure: an edit may have happened but
   the client does not know. Success is zero duplicate effects in fault-injection
   tests and every timeout resolving to succeeded, failed, or explicitly
   in-doubt.

2. **Stable cross-format anchors and surgical diffs.** Give paragraphs, tables,
   list items, images, headers, footnotes, and Word content controls durable
   identities across upload, edit, and export. Show exactly what changed and
   prove unaffected regions stayed unchanged. Start with DOCX tables and lists,
   where text-only chunking fails first.

3. **A provider-independent document-edit evaluation harness.** Ship versioned
   fixtures, adversarial instructions, expected ranges, mixed-decision loops,
   export-reparse checks, and recovery fault injection. Run it on every model,
   prompt, parser, and provider release. Publish precision of changed ranges,
   citation coverage, unintended-change rate, recovery correctness, latency,
   and cost—not a single opaque quality score.

4. **Versioned policy, style, and review packs.** Teams should be able to define
   approved terminology, forbidden claims, citation requirements, tone, and
   reviewer routing; test a new version on historical documents; inspect the
   diff; roll it out gradually; and roll it back. Every output should record
   which pack version produced it.

5. **A workspace reliability and value console.** Show Weekly Verified Teams,
   time to first verified edit, rejection/revert reasons, stale evidence,
   in-doubt operations, p95 stage latency, provider operations, and cost per
   verified edit. Link every aggregate back to an auditable run while preserving
   tenant access boundaries.

To make room, I would defer a broad integration marketplace, real-time
multiplayer editing, autonomous outbound actions, and cosmetic generative-design
features. I would fix immediately: quiet processing states; tier/quota
visibility; multi-round review examples; any role switch that leaves stale
permissions; any secret-bearing setup example; any empty or ambiguous diff; and
any workflow that can lose a human decision after reload.

## 4. How I would make development and GTM operations run themselves

I would automate bounded loops, not create one unconstrained company agent.
Every loop would have a named owner, typed inputs and outputs, a budget, a stop
condition, an evaluation set, an audit log, and an escalation path.

### Product and development loops

1. **Signal loop:** PostHog/product events, the in-app bug channel, support
   tickets, Sentry errors, sales-call notes, and provider failures land in a
   warehouse. Agents remove duplicates and secrets, cluster symptoms, attach
   reproduction evidence, estimate affected verified teams, and open ranked
   Linear/Jira problem briefs. A product owner chooses the problem and success
   metric; agents do not set the roadmap from message volume.

2. **Discovery/spec loop:** A research agent assembles permitted customer
   evidence, current behavior, constraints, and prior attempts. A product agent
   proposes a small experiment, event schema, threat model, rollout plan, and
   acceptance tests. A human approves the problem, non-goals, privacy boundary,
   and metric before code starts.

3. **Build loop:** Coding agents work in isolated GitHub branches/worktrees from
   an approved brief. They update code, migrations, documentation, tests, and
   observability together. A separate verifier agent receives only the spec and
   diff, then runs unit/integration/browser tests, static typing, dependency and
   secret scans, container scanning, adversarial document fixtures, and
   fault-injection recovery. CI signs the evidence bundle; the author agent
   cannot grade itself.

4. **Release loop:** Feature flags send the change through shadow, internal,
   1%, 10%, and wider cohorts. Automated canaries compare verified-edit success,
   unintended-change rate, rejects/reverts, p95 latency, errors, and cost with a
   fixed baseline. A regression disables the flag, preserves the incident
   evidence, and opens a rollback PR. A human approves schema-destructive,
   security-sensitive, costly, or customer-visible releases.

5. **Reliability loop:** SLO burn, queue age, stuck reviews, provider drift,
   reconciliation age, and restore drills create bounded repair jobs. Agents can
   restart an idempotent worker, quarantine a document, or roll back a flag; they
   cannot destroy customer data, weaken a security control, or declare an
   in-doubt provider mutation successful. Humans own incident command and the
   final external postmortem.

### GTM loops

1. **Market map:** Agents maintain an account/use-case graph from public or
   licensed sources, record why a workflow fits, and expire stale evidence.
   Humans select segments and target accounts. Scraping behind access controls,
   guessed personal data, and autonomous outreach are prohibited.

2. **Proof and content:** Agents turn approved product evidence into a claim
   library, case-study drafts, security answers, demos, and account-specific
   hypotheses. A verifier rejects any sentence without a current source or with
   an unapproved customer name. Legal/brand owners approve reusable claims.

3. **Outbound preparation:** Agents may draft a brief and a message in the CRM,
   but a human chooses the recipient, edits the claim, and presses Send. Rate,
   consent, suppression, regional rules, and attribution are enforced in code.
   Agents never impersonate a customer or employee and never contact anyone
   autonomously.

4. **Inbound and sales execution:** Agents qualify inbound requests against
   declared criteria, prepare discovery questions, update CRM fields from
   approved call notes, draft follow-ups, and assemble a proof environment.
   Humans run discovery, pricing, negotiation, commitments, and every external
   communication.

5. **Learning loop:** Product usage, trial outcomes, objections, verified value,
   churn reasons, and support cost link back to the original hypothesis. Agents
   recommend continue/change/stop; a weekly human review allocates budget and
   retires loops whose evidence does not improve.

The first thing to break will be **evaluation quality**, not agent capacity. If
the reward is “tickets closed” or “messages sent,” 100 agents will manufacture
activity and correlated errors faster than humans can inspect them. Next come
stale context, excessive permissions, duplicate side effects, model/provider
drift, and runaway cost. The controls are versioned holdout evaluations,
independent verification, least-privilege short-lived credentials, idempotency
and reconciliation, sampled human audits, hard budgets, canaries, and automatic
stopping. Humans stay responsible for strategy, irreversible releases, access
policy, legal claims, pricing, hiring, customer commitments, and outbound Send.
