from review_fsm.models import ReviewEventType, ReviewState

TRANSITION_EDGES: tuple[tuple[ReviewState, ReviewEventType, ReviewState], ...] = (
    (ReviewState.IDLE, ReviewEventType.SUBMIT, ReviewState.SUBMITTED),
    (ReviewState.SUBMITTED, ReviewEventType.PROVIDER_STARTED, ReviewState.WORKING),
    (ReviewState.WORKING, ReviewEventType.POLL_TICK, ReviewState.WORKING),
    (ReviewState.RESUMING, ReviewEventType.POLL_TICK, ReviewState.RESUMING),
    (ReviewState.WORKING, ReviewEventType.PROPOSALS_READY, ReviewState.AWAITING_REVIEW),
    (ReviewState.RESUMING, ReviewEventType.PROPOSALS_READY, ReviewState.AWAITING_REVIEW),
    (ReviewState.WORKING, ReviewEventType.CONTINUE_REQUIRED, ReviewState.AWAITING_CONTINUE),
    (ReviewState.RESUMING, ReviewEventType.CONTINUE_REQUIRED, ReviewState.AWAITING_CONTINUE),
    (
        ReviewState.AWAITING_REVIEW,
        ReviewEventType.DECISIONS_RECORDED,
        ReviewState.PARTIALLY_DECIDED,
    ),
    (
        ReviewState.AWAITING_REVIEW,
        ReviewEventType.DECISIONS_RECORDED,
        ReviewState.RESUMING,
    ),
    (
        ReviewState.PARTIALLY_DECIDED,
        ReviewEventType.DECISIONS_RECORDED,
        ReviewState.PARTIALLY_DECIDED,
    ),
    (
        ReviewState.PARTIALLY_DECIDED,
        ReviewEventType.DECISIONS_RECORDED,
        ReviewState.RESUMING,
    ),
    (
        ReviewState.PARTIALLY_DECIDED,
        ReviewEventType.PROVIDER_RESUMED,
        ReviewState.RESUMING,
    ),
    (ReviewState.AWAITING_CONTINUE, ReviewEventType.CONTINUE, ReviewState.RESUMING),
    (ReviewState.AWAITING_CONTINUE, ReviewEventType.STOP, ReviewState.PARTIAL_STOPPED),
    (ReviewState.WORKING, ReviewEventType.PROVIDER_COMPLETED, ReviewState.FINISHED),
    (ReviewState.RESUMING, ReviewEventType.PROVIDER_COMPLETED, ReviewState.FINISHED),
    (ReviewState.RECOVERY_REQUIRED, ReviewEventType.RECONCILED, ReviewState.WORKING),
    (ReviewState.RECOVERY_REQUIRED, ReviewEventType.RECONCILED, ReviewState.AWAITING_REVIEW),
    (ReviewState.RECOVERY_REQUIRED, ReviewEventType.RECONCILED, ReviewState.RESUMING),
)


def mermaid_state_diagram() -> str:
    lines = ["stateDiagram-v2"]
    for source, event, target in TRANSITION_EDGES:
        lines.append(f"    {source.value} --> {target.value}: {event.value}")
    lines.append("    note right of RECOVERY_REQUIRED: Reconcile provider and durable store")
    return "\n".join(lines)
