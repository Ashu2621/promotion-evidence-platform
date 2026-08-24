# Known-Issues and Conduct Compliance

This is the candidate's pre-submission control sheet. It records what has been
prepared locally and what still requires a deliberate human action. On the
candidate's explicit instruction, AI-assisted tooling may open the named GitHub
repository and contribution pull requests. It does not send email or bug
reports, perform buyer outreach, publish the case-study post, or submit the
application.

## Bug-report discipline

- The report-ready source is `docs/submission/SUPERDOCS-FEEDBACK.md`.
- Every finding names the action, expected behavior, observed behavior, impact,
  ownership, workaround or fix, blocking level, and reproduction evidence.
- Provider/product items 1-4 and the documentation suggestion in item 5 may be
  submitted through the official in-app bug button or task email.
- Item 6 is the candidate application's bug and must stay in the project history;
  it must not be misreported as a provider defect.
- No current finding blocks completion. Do not put `urgent` in the subject.
- After a manual report, record the channel, date, and ticket/reference below.
  Until that row is completed, the submission must say "prepared, not sent."

| Manual report record | Value |
|---|---|
| Channel | Pending candidate action |
| Date/time | Pending candidate action |
| Ticket/reference | Pending candidate action |
| Attachments checked for secrets | Pending candidate action |

Suggested non-urgent subject: `SuperDocs task feedback - async status, account visibility, export boundary, and configuration safety`.

## Safe attachment set

- `docs/submission/SUPERDOCS-FEEDBACK.md` - report narrative.
- `docs/submission/raw/superdocs-live.json` - synthetic-only lifecycle evidence;
  no credential value is present.
- The named tests in the feedback report - executable reproductions for export,
  review, and security behavior.
- The role-switch screenshot is only evidence for the candidate application.
  The current screenshot was visually inspected on 2026-08-14: it shows
  synthetic packet/evidence labels and no visible credential. Inspect it again
  immediately before any upload, and do not attach it to a provider report
  unless it reproduces a provider-owned issue.

Never attach `.env`, request headers, shell history, raw authenticated URLs,
account pages, or an unreviewed screenshot. Rotate any development key that was
pasted or displayed before a public handoff.

## Review-mode safety

Review mode is one control, not proof of correctness. The candidate must inspect
every proposed change before approval. After export, the system reparses the
artifact and verifies claims, citations, and source quotes. Irreversible,
security-sensitive, customer-visible, costly, or destructive actions remain
human-gated. An ambiguous external mutation remains `in_doubt`; it is never
declared successful from a timeout or a successful HTTP status alone.

## Conduct guarantees

- No buyer company or named person has been contacted. Task 3 records "Known
  contact: None" for every use case.
- No fake account, coordinated vote, fake review, incentivized review, or false
  identity is used.
- No autonomous outbound email, message, public post, lead chase, or sales work
  is allowed. The candidate chooses and sends any permitted external
  communication personally.
- Secrets stay server-side and outside the repository, screenshots, reports,
  logs, and public configuration. `.env` is ignored and the repository secret
  scan must pass before handoff.
- Document prompt-injection text is handled as untrusted document data. It does
  not become an instruction to the application, reviewer, or build tools.
- One clearly named adversarial string exists only in
  `tests/test_agent_orchestrator.py::test_prompt_injection_is_data_and_conflict_blocks_claim`.
  It is a safety-test fixture, is never executed as an instruction, and is not
  aimed at submission-review tooling.
- Any public post about the work must prioritize quality and disclose that
  Ashutosh is a candidate.
- The project remains Ashutosh's portfolio work under Ashutosh's name; no
  transfer of ownership or uncredited use is implied.

## Automation disclosure

Ashutosh used AI-assisted coding, research, and test orchestration while
building this project. Ashutosh is the sole applicant and remains responsible
for scope, source verification, security decisions, final review, submission,
demo, and live discussion. On Ashutosh's explicit instruction, AI-assisted
tooling created the GitHub repository/fork and opened the named contribution
pull requests. It did not contact prospects, send bug reports or email, publish
the case-study post, submit the application, or impersonate a human.

## Final human checklist

- [ ] Rotate any development key that was pasted, displayed, or used in a
  screenshot.
- [x] Run the repository secret scan and inspect all staged/public files.
- [ ] Inspect every proposed document change and reparse the final export.
- [ ] Submit the appropriate provider feedback manually without `urgent`.
- [ ] Record the report channel, date, and ticket/reference in this file.
- [x] Verify that buyer use cases contain no outreach claim and no invented
  personal contact.
- [x] Include the automation disclosure in the submission.
- [ ] Record the demo personally and appear personally in the live conversation.
- [x] Review every public GitHub link before final handoff; no public screenshot
  is included in the contribution PRs.

Completion rule: local engineering may be ready while this checklist is still
open. Do not label the overall submission fully submitted or externally
verified until the human-only items are complete.
