# SuperDocs product feedback observed during the build

This is a report-ready local collection. It separates provider/product behavior
from integrator mistakes. No in-app report or email was sent by automation.

## 1. Quiet long-running async state

- **Ownership:** Provider/product rough edge.
- **Action:** Started async document work with a deeper processing setting and
  polled the returned job.
- **Expected:** A stable state with visible elapsed/progress information or a
  next-poll hint.
- **Observed:** The job could remain quiet long enough to resemble a stalled
  operation, then continue normally.
- **Impact:** A user or integrator may cancel or duplicate work that is still
  progressing.
- **Workaround used:** Bounded backoff, visible elapsed time, manual “check now,”
  and a separate stalled state instead of treating silence as failure.
- **Suggested fix:** Return normalized state, last-progress time, suggested next
  poll, and explicit stalled/terminal semantics on every async response.
- **Blocking level / urgency:** Non-blocking after the bounded-poll workaround;
  `urgent` is not warranted.
- **Reproduction evidence:** `docs/submission/raw/superdocs-live.json` records the
  observed async states and successful completion. The timing observation and
  exact reproduction steps are captured in this report.

## 2. Account-tier expectation mismatch

- **Ownership:** Product/account UX rough edge; the source of the original tier
  expectation was not independently verified.
- **Action:** Switched the development account/key and called account status.
- **Expected:** Pro-tier access.
- **Observed:** The API reported a free tier with a 500-operation monthly
  allowance.
- **Impact:** The live-test plan and model/operation budget had to change.
- **Workaround used:** Kept live tests opt-in and bounded; proved core behavior
  with deterministic offline fixtures.
- **Suggested fix:** Display the active key's tier, remaining operations, reset
  date, and model availability beside key management without revealing the key.
- **Blocking level / urgency:** Non-blocking; it reduced the live-test budget but
  did not prevent completion. `urgent` is not warranted.
- **Reproduction evidence:** `docs/submission/ONE-PAGE-WRITE-UP.md` records the
  bounded-live-test constraint. The account-status response itself is not
  attached because account metadata and secrets should not enter a public
  evidence bundle.

## 3. Signed export URL credential boundary

- **Ownership:** Security documentation footgun, not a demonstrated token leak.
- **Action:** Requested an export and downloaded the returned signed HTTPS URL.
- **Expected:** Provider authentication would be used only for the API call, not
  forwarded to the signed download host.
- **Observed:** A naive reuse of the authenticated HTTP client could forward the
  bearer header across the host boundary.
- **Impact:** Potential credential disclosure by an integrator.
- **Workaround used:** Fresh unauthenticated client, HTTPS-only validation,
  bounded redirects, response-size limit, and no provider header on download.
- **Suggested fix:** Put the trust-boundary warning and a safe downloader in the
  primary export documentation.
- **Blocking level / urgency:** Non-blocking because the integration failed
  closed. `urgent` is not warranted.
- **Reproduction evidence:**
  `tests/test_superdocs_mcp_client.py::test_mcp_export_download_does_not_forward_authorization`
  and the neighboring private-address/DNS-rebinding tests.

## 4. Secret-bearing configuration examples

- **Ownership:** Documentation/ergonomics rough edge.
- **Action:** Compared direct HTTP, editor JSON, and proxy configuration paths.
- **Expected:** One canonical secret-safe configuration per client.
- **Observed:** Literal bearer examples were easier to copy than environment or
  secret-manager injection.
- **Impact:** Keys can persist in configuration, shell history, screenshots, or
  logs.
- **Workaround used:** Ignored `.env`, server-only key access, secret scanning,
  and explicit prefix validation.
- **Suggested fix:** Lead with environment/secret injection, place literal-key
  snippets behind a warning, and provide a key-rotation checklist.
- **Blocking level / urgency:** Non-blocking documentation risk; `urgent` is not
  warranted.
- **Reproduction evidence:** `.gitignore`, `.env.example`, and
  `scripts/check_secrets.py`; no key value is included in this report.

## 5. Revised proposal after mixed decisions

- **Ownership:** Integration bug; provider behavior was valid.
- **Action:** Approved one proposed change and rejected another with feedback in
  the same review round.
- **Expected by my first integration:** Approved work would land and rejection
  would terminate the review.
- **Observed:** The provider returned a revised proposal and another review
  round.
- **Impact:** My first state machine stopped valid ongoing work too early.
- **Fix:** Model review as a repeated durable loop; persist item-level decisions,
  distinguish change review from continuation, resume, and poll to a true
  terminal state.
- **Suggested documentation improvement:** Include one complete mixed-decision,
  revised-proposal example.
- **Reproduction:** Synthetic two-change document, reject one, then poll the same
  job/session.
- **Blocking level / urgency:** The first integration was blocked until fixed,
  but the task is no longer blocked; `urgent` is not warranted.
- **Reproduction evidence:**
  `tests/test_superdocs_client.py::test_mixed_decisions_include_required_top_level_approved`,
  `tests/test_superdocs_mcp_client.py::test_mcp_upload_edit_and_mixed_review_contract`,
  and `tests/integration/test_phase5_superdocs_workflow.py`.

## 6. Reviewer-to-employee switch appeared broken

- **Ownership:** Local application UI bug, not a provider bug.
- **Action:** As reviewer, attempted to use packet creation/evidence upload and
  switch into the employee role.
- **Expected:** Role switch would immediately enable the permitted actions.
- **Observed:** Stale role-scoped query state and genuinely disabled controls
  made the action appear non-clickable.
- **Impact:** A user could not discover how to continue the demo.
- **Fix:** Invalidate role-scoped queries, convert the dead controls into
  actionable role-switch affordances, surface errors, and regression-test the
  transition.
- **Blocking level / urgency:** Initially blocked the local demo path; fixed and
  regression-tested. This is not a provider report and does not use `urgent`.
- **Reproduction evidence:** Candidate-supplied role-switch screenshot and the
  success/failure tests in `apps/web/src/PacketWorkspace.test.tsx`.
  Inspect the screenshot for secrets before attaching it anywhere.

## Reporting status

These findings are collected locally with bounded reproductions. They have not
been sent through the in-app bug button or task email by automation. Before
submission, the candidate should send provider/product items 1-4 and the
documentation suggestion in item 5 through the official channel, then record
the submission date or reference. None of the open provider items currently
blocks the task, so the report subject must not contain `urgent`. Item 6 belongs
in the candidate's own project history, not in a provider bug report. The exact
manual-send and attachment-safety gates are in
`docs/submission/CONDUCT-COMPLIANCE.md`.
