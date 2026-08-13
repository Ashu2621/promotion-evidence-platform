from collections.abc import Iterable

from review_fsm.errors import ReviewTransitionError
from review_fsm.models import (
    TERMINAL_STATES,
    Command,
    CommandType,
    ReviewEvent,
    ReviewEventType,
    ReviewSnapshot,
    ReviewState,
    TransitionResult,
)


def _command(event: ReviewEvent, command_type: CommandType) -> Command:
    return Command(
        type=command_type,
        idempotency_key=f"{event.batch_id}:{event.event_id}:{command_type.value}",
        payload=event.payload,
    )


def _transition(
    snapshot: ReviewSnapshot,
    event: ReviewEvent,
    next_state: ReviewState,
    command_types: Iterable[CommandType] = (),
) -> TransitionResult:
    next_snapshot = snapshot.model_copy(
        update={
            "state": next_state,
            "version": snapshot.version + 1,
            "processed_event_ids": snapshot.processed_event_ids | {event.event_id},
        }
    )
    return TransitionResult(
        snapshot=next_snapshot,
        commands=tuple(_command(event, command_type) for command_type in command_types),
        audit_facts={
            "event_id": event.event_id,
            "event_type": event.type.value,
            "from_state": snapshot.state.value,
            "to_state": next_state.value,
        },
    )


def reduce(snapshot: ReviewSnapshot, event: ReviewEvent) -> TransitionResult:
    """Apply one event without I/O, clocks or randomness."""

    if event.batch_id != snapshot.batch_id:
        raise ReviewTransitionError(
            code="BATCH_CONTEXT_MISMATCH",
            message="The event belongs to a different review batch.",
        )
    if event.event_id in snapshot.processed_event_ids:
        return TransitionResult(snapshot=snapshot, duplicate=True)
    if event.expected_version != snapshot.version:
        raise ReviewTransitionError(
            code="BATCH_VERSION_CONFLICT",
            message="The review batch version is stale.",
        )
    if snapshot.state in TERMINAL_STATES:
        raise ReviewTransitionError(
            code="TERMINAL_STATE",
            message="A terminal review state cannot transition.",
        )

    state = snapshot.state
    event_type = event.type

    if event_type is ReviewEventType.CANCEL:
        return _transition(snapshot, event, ReviewState.CANCELLED, (CommandType.CANCEL_JOB,))
    if event_type is ReviewEventType.RECOVERY_NEEDED:
        return _transition(
            snapshot,
            event,
            ReviewState.RECOVERY_REQUIRED,
            (CommandType.RECONCILE_JOB,),
        )
    if event_type is ReviewEventType.PROVIDER_FAILED and state in {
        ReviewState.SUBMITTED,
        ReviewState.WORKING,
        ReviewState.RESUMING,
        ReviewState.RECOVERY_REQUIRED,
    }:
        return _transition(snapshot, event, ReviewState.FAILED, (CommandType.PUBLISH_STATE,))

    transition = (state, event_type)
    if transition == (ReviewState.IDLE, ReviewEventType.SUBMIT):
        return _transition(snapshot, event, ReviewState.SUBMITTED, (CommandType.START_JOB,))
    if transition == (ReviewState.SUBMITTED, ReviewEventType.PROVIDER_STARTED):
        return _transition(snapshot, event, ReviewState.WORKING, (CommandType.POLL_JOB,))
    if transition in {
        (ReviewState.WORKING, ReviewEventType.POLL_TICK),
        (ReviewState.RESUMING, ReviewEventType.POLL_TICK),
    }:
        return _transition(snapshot, event, state, (CommandType.POLL_JOB,))
    if transition in {
        (ReviewState.WORKING, ReviewEventType.PROPOSALS_READY),
        (ReviewState.RESUMING, ReviewEventType.PROPOSALS_READY),
    }:
        return _transition(
            snapshot,
            event,
            ReviewState.AWAITING_REVIEW,
            (CommandType.PERSIST_PROPOSALS, CommandType.PUBLISH_STATE),
        )
    if transition in {
        (ReviewState.WORKING, ReviewEventType.CONTINUE_REQUIRED),
        (ReviewState.RESUMING, ReviewEventType.CONTINUE_REQUIRED),
    }:
        return _transition(
            snapshot,
            event,
            ReviewState.AWAITING_CONTINUE,
            (CommandType.PUBLISH_STATE,),
        )
    if transition in {
        (ReviewState.AWAITING_REVIEW, ReviewEventType.DECISIONS_RECORDED),
        (ReviewState.PARTIALLY_DECIDED, ReviewEventType.DECISIONS_RECORDED),
    }:
        remaining_count = event.payload.get("remaining_count", 0)
        if not isinstance(remaining_count, int) or remaining_count < 0:
            raise ReviewTransitionError(
                code="INVALID_REMAINING_COUNT",
                message="remaining_count must be a non-negative integer.",
            )
        next_state = (
            ReviewState.PARTIALLY_DECIDED if remaining_count > 0 else ReviewState.RESUMING
        )
        return _transition(
            snapshot,
            event,
            next_state,
            (CommandType.SUBMIT_DECISIONS, CommandType.PUBLISH_STATE),
        )
    if transition == (ReviewState.PARTIALLY_DECIDED, ReviewEventType.PROVIDER_RESUMED):
        return _transition(snapshot, event, ReviewState.RESUMING, (CommandType.POLL_JOB,))
    if transition == (ReviewState.AWAITING_CONTINUE, ReviewEventType.CONTINUE):
        return _transition(
            snapshot,
            event,
            ReviewState.RESUMING,
            (CommandType.SUBMIT_CONTINUE,),
        )
    if transition == (ReviewState.AWAITING_CONTINUE, ReviewEventType.STOP):
        return _transition(
            snapshot,
            event,
            ReviewState.PARTIAL_STOPPED,
            (CommandType.SUBMIT_STOP, CommandType.PUBLISH_STATE),
        )
    if transition == (ReviewState.RECOVERY_REQUIRED, ReviewEventType.RECONCILED):
        recovered_state = event.payload.get("recovered_state")
        try:
            next_state = ReviewState(str(recovered_state))
        except ValueError as exc:
            raise ReviewTransitionError(
                code="INVALID_RECOVERED_STATE",
                message="The reconciliation result contains an invalid state.",
            ) from exc
        if next_state in {ReviewState.IDLE, ReviewState.SUBMITTED}:
            raise ReviewTransitionError(
                code="UNSAFE_RECOVERED_STATE",
                message="Reconciliation cannot move backward to an initial state.",
            )
        return _transition(snapshot, event, next_state, (CommandType.PUBLISH_STATE,))
    if event_type is ReviewEventType.PROVIDER_COMPLETED and state in {
        ReviewState.WORKING,
        ReviewState.RESUMING,
    }:
        return _transition(
            snapshot,
            event,
            ReviewState.FINISHED,
            (CommandType.PUBLISH_STATE,),
        )

    raise ReviewTransitionError(
        code="INVALID_TRANSITION",
        message=f"{event_type.value} is invalid from {state.value}.",
    )

