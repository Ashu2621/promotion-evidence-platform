import pytest
from pydantic import JsonValue

from review_fsm import (
    CommandType,
    InMemoryReviewPersistence,
    ReviewEvent,
    ReviewEventType,
    ReviewRuntime,
    ReviewSnapshot,
    ReviewState,
    ReviewTransitionError,
    mermaid_state_diagram,
    reduce,
)


def event(
    snapshot: ReviewSnapshot,
    event_id: str,
    event_type: ReviewEventType,
    **payload: JsonValue,
) -> ReviewEvent:
    return ReviewEvent(
        event_id=event_id,
        batch_id=snapshot.batch_id,
        expected_version=snapshot.version,
        type=event_type,
        payload=payload,
    )


def test_happy_path_with_multiple_review_rounds() -> None:
    snapshot = ReviewSnapshot(batch_id="batch-1")
    cases = [
        (ReviewEventType.SUBMIT, ReviewState.SUBMITTED),
        (ReviewEventType.PROVIDER_STARTED, ReviewState.WORKING),
        (ReviewEventType.PROPOSALS_READY, ReviewState.AWAITING_REVIEW),
        (ReviewEventType.DECISIONS_RECORDED, ReviewState.RESUMING),
        (ReviewEventType.PROPOSALS_READY, ReviewState.AWAITING_REVIEW),
        (ReviewEventType.DECISIONS_RECORDED, ReviewState.RESUMING),
        (ReviewEventType.PROVIDER_COMPLETED, ReviewState.FINISHED),
    ]

    for index, (event_type, expected_state) in enumerate(cases, start=1):
        payload = {"remaining_count": 0} if event_type is ReviewEventType.DECISIONS_RECORDED else {}
        result = reduce(snapshot, event(snapshot, f"event-{index}", event_type, **payload))
        snapshot = result.snapshot
        assert snapshot.state is expected_state

    assert snapshot.version == 8
    assert len(snapshot.processed_event_ids) == 7


def test_partial_decisions_remain_pending() -> None:
    snapshot = ReviewSnapshot(
        batch_id="batch-1",
        state=ReviewState.AWAITING_REVIEW,
        version=4,
    )

    result = reduce(
        snapshot,
        event(snapshot, "decision-1", ReviewEventType.DECISIONS_RECORDED, remaining_count=2),
    )

    assert result.snapshot.state is ReviewState.PARTIALLY_DECIDED
    assert result.commands[0].type is CommandType.SUBMIT_DECISIONS


def test_duplicate_event_is_noop() -> None:
    snapshot = ReviewSnapshot(
        batch_id="batch-1",
        state=ReviewState.WORKING,
        version=3,
        processed_event_ids=frozenset({"poll-1"}),
    )
    duplicate = ReviewEvent(
        event_id="poll-1",
        batch_id="batch-1",
        expected_version=1,
        type=ReviewEventType.POLL_TICK,
    )

    result = reduce(snapshot, duplicate)

    assert result.duplicate is True
    assert result.snapshot is snapshot
    assert result.commands == ()


def test_stale_version_fails_closed() -> None:
    snapshot = ReviewSnapshot(batch_id="batch-1", version=4)
    stale = ReviewEvent(
        event_id="submit-1",
        batch_id="batch-1",
        expected_version=3,
        type=ReviewEventType.SUBMIT,
    )

    with pytest.raises(ReviewTransitionError, match="BATCH_VERSION_CONFLICT"):
        reduce(snapshot, stale)


def test_continue_action_is_invalid_for_proposal_review() -> None:
    snapshot = ReviewSnapshot(
        batch_id="batch-1",
        state=ReviewState.AWAITING_REVIEW,
        version=4,
    )

    with pytest.raises(ReviewTransitionError, match="INVALID_TRANSITION"):
        reduce(snapshot, event(snapshot, "continue-1", ReviewEventType.CONTINUE))


def test_terminal_state_cannot_move_backward() -> None:
    snapshot = ReviewSnapshot(
        batch_id="batch-1",
        state=ReviewState.FINISHED,
        version=7,
    )

    with pytest.raises(ReviewTransitionError, match="TERMINAL_STATE"):
        reduce(snapshot, event(snapshot, "poll-late", ReviewEventType.POLL_TICK))


@pytest.mark.asyncio
async def test_runtime_persists_before_commands_and_reloads_mid_review() -> None:
    persistence = InMemoryReviewPersistence()
    committed_versions: list[int] = []
    first = ReviewRuntime(
        persistence,
        after_commit=lambda result: committed_versions.append(result.snapshot.version),
    )
    snapshot = await first.create("durable-batch")
    for index, event_type in enumerate(
        (
            ReviewEventType.SUBMIT,
            ReviewEventType.PROVIDER_STARTED,
            ReviewEventType.PROPOSALS_READY,
        ),
        1,
    ):
        result = await first.dispatch(event(snapshot, f"durable-{index}", event_type))
        snapshot = result.snapshot
    assert snapshot.state is ReviewState.AWAITING_REVIEW

    restored = ReviewRuntime(persistence)
    decision = await restored.dispatch(
        event(snapshot, "durable-decision", ReviewEventType.DECISIONS_RECORDED,
              remaining_count=0)
    )
    assert decision.snapshot.state is ReviewState.RESUMING
    assert (await persistence.load("durable-batch")) == decision.snapshot
    assert committed_versions == [2, 3, 4]
    assert len(await persistence.commands()) == 6


@pytest.mark.asyncio
async def test_runtime_concurrent_versions_fail_closed() -> None:
    persistence = InMemoryReviewPersistence()
    runtime = ReviewRuntime(persistence)
    snapshot = await runtime.create("concurrent-batch")
    one = event(snapshot, "event-one", ReviewEventType.SUBMIT)
    two = event(snapshot, "event-two", ReviewEventType.SUBMIT)
    await runtime.dispatch(one)
    with pytest.raises(ReviewTransitionError, match="BATCH_VERSION_CONFLICT"):
        await runtime.dispatch(two)


def test_state_diagram_is_generated_from_declared_transitions() -> None:
    diagram = mermaid_state_diagram()
    assert diagram.startswith("stateDiagram-v2")
    assert "PARTIALLY_DECIDED --> RESUMING: DECISIONS_RECORDED" in diagram
    assert "AWAITING_CONTINUE --> RESUMING: CONTINUE" in diagram
    assert "RECOVERY_REQUIRED" in diagram
